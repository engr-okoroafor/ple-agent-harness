"""The tool-calling loop shared by the planner, worker and verifier roles."""

from __future__ import annotations

import json
from typing import Awaitable, Callable

import taskbridge

from . import prompts
from .model import BudgetExhausted, Model, OutOfTime
from .tools import ToolBox

CUT_KEEP = 1000
MAX_NUDGES = 3


def shorten(messages: list[dict]) -> bool:
  """Cuts the older half of long tool results; True if anything changed."""
  long = [n for n, m in enumerate(messages)
          if m.get("role") == "tool" and len(m.get("content") or "") > 2 * CUT_KEEP]
  if not long:
    return False
  for n in long[: max(1, len(long) // 2)]:
    messages[n]["content"] = (messages[n]["content"][:CUT_KEEP]
                              + "\n[... cut to save context; run the tool again if needed]")
  return True


def strip_images(messages: list[dict]) -> bool:
  changed = False
  for m in messages:
    c = m.get("content")
    if m.get("role") == "user" and isinstance(c, list):
      kept = [p for p in c if p.get("type") != "image_url"]
      if len(kept) != len(c):
        changed = True
        m["content"] = "\n".join(p.get("text", "") for p in kept) + "\n[image removed]"
  return changed


def prune_images(messages: list[dict], keep: int) -> None:
  idx = [n for n, m in enumerate(messages)
         if m.get("role") == "user" and isinstance(m.get("content"), list)
         and any(p.get("type") == "image_url" for p in m["content"])]
  for n in idx[:-keep] if keep else idx:
    messages[n]["content"] = "[earlier image removed to save context; view it again if needed]"


class Agent:
  """Runs one role's conversation until it answers without a tool call."""

  def __init__(self, session: taskbridge.Session, model: Model, toolbox: ToolBox, cfg):
    self.session, self.model, self.toolbox, self.cfg = session, model, toolbox, cfg

  async def compact(self, messages: list[dict], role: str) -> list[dict]:
    ask = messages + [{"role": "user", "content": prompts.COMPACT}]
    left = self.session.time_left()
    try:
      choice = await self.model.complete(
          ask, None, None if left is None else max(left - 600, 30), shorten=shorten,
          strip_images=strip_images)
      notes = choice.message.content or ""
    except (OutOfTime, BudgetExhausted):
      notes = ""
    if not notes.strip():
      shorten(messages)
      return messages
    st = self.toolbox.state
    durable = "\n".join(f"- {n}" for n in st.notes[-60:])
    first = messages[1]["content"] if isinstance(messages[1].get("content"), str) else ""
    await self.session.log(f"{role}: compacted context ({len(messages)} messages)")
    return [
        messages[0],
        {"role": "user", "content": (
            f"{first}\n\n## Working notes written before a context reset\n{notes}\n\n"
            f"## Durable notes\n{durable or '(none)'}\n\n## Tracked deliverables\n"
            + "\n".join(st.deliverables) + "\n\nContinue the task from where the notes leave off.")},
    ]

  async def run(self, role: str, messages: list[dict], until: float, final: bool = False,
                guard: Callable[[], Awaitable[str | None]] | None = None,
                reminder: Callable[[], Awaitable[str | None]] | None = None) -> str:
    """Loops until an answer; wraps up once fewer than `until` seconds remain."""
    tools = self.toolbox.schemas(role)
    nudges, guards, head, last = 0, 0, "", ""
    while True:
      left = self.session.time_left()
      wrap = left is not None and left < until
      if wrap and messages[-1].get("content") != prompts.WRAP_UP:
        messages.append({"role": "user", "content": prompts.WRAP_UP})
      deadline_left = until
      if wrap:
        deadline_left = max(left - self.cfg.wrap_up_sec, min(2.0, left / 4))
      try:
        choice = await self.model.complete(
            messages, tools, deadline_left, "none" if wrap else "auto",
            shorten=shorten, strip_images=strip_images)
      except OutOfTime:
        if wrap:
          return head or last
        continue
      except BudgetExhausted as exc:
        await self.session.log(f"{role}: {exc} exhausted")
        return head or last
      msg, cut = choice.message, choice.finish_reason == "length"
      text = head + (msg.content or "")
      if text.strip():
        last = text
        if final:
          self.session.final_message = text
      turn = msg.model_dump(exclude_none=True)
      if wrap or not msg.tool_calls:
        turn.pop("tool_calls", None)
        if msg.content:
          messages.append(turn)
        if wrap:
          return text or last
        if cut and nudges < MAX_NUDGES:
          nudges, head = nudges + 1, text
          messages.append({"role": "user", "content": (
              "Your reply was cut off at the output limit. Continue where it stopped; put long content"
              " in files rather than in a reply.")})
          continue
        if not text.strip() and nudges < MAX_NUDGES:
          nudges += 1
          messages.append({"role": "user", "content": "Continue the task, and finish with your answer."})
          continue
        if guard and guards < self.cfg.max_guard_nudges:
          problem = await guard()
          if problem:
            guards += 1
            await self.session.log(f"{role}: guard: {problem[:300]}")
            if not msg.content:
              messages.append({"role": "assistant", "content": text or "(done)"})
            messages.append({"role": "user", "content": problem})
            continue
        return text
      nudges, head = 0, ""
      messages.append(turn)
      images = []
      for call in turn["tool_calls"]:
        f = call["function"]
        try:
          args = json.loads(f.get("arguments") or "{}")
          if not isinstance(args, dict):
            raise ValueError("not a JSON object")
          f["arguments"] = json.dumps(args, allow_nan=False)
          await self.session.log(f"{role}: {f['name']} {f['arguments'][:200]}")
          result, imgs = await self.toolbox.run(f["name"], args, role)
        except ValueError as exc:
          f["arguments"] = "{}"
          result, imgs = f"error: arguments are not a JSON object ({exc}); send the call again", []
        images += imgs
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
      left = self.session.time_left()
      if left is not None:
        messages[-1]["content"] += f"\n[{int((left - until) // 60)} minutes left for this step]"
      if reminder:
        r = await reminder()
        if r:
          messages[-1]["content"] += "\n" + r
      if images and self.cfg.vision:
        messages.append({"role": "user", "content": [{"type": "text", "text": "The image(s) you asked to view:"}] + images})
        prune_images(messages, self.cfg.keep_images)
      if self.model.usage.last_prompt_tokens > self.cfg.compact_at_tokens:
        messages[:] = await self.compact(messages, role)
        self.model.usage.last_prompt_tokens = 0
