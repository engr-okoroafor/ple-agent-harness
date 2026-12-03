"""Model calls over the evaluator's OpenAI-compatible endpoint.

Non-streaming Chat Completions with a long timeout (the egress proxy's idle
limit is 30 minutes), exponential backoff on 429/5xx/network errors, no retry
on other 400s (they count against the entry), Claude prompt-cache marks, and
self-repair for requests an endpoint refuses (images, reasoning_effort, too
large a context).
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from typing import Any, Callable

import openai

import taskbridge

RETRY_WAITS = (5, 15, 30, 60, 120, 240)
CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many tokens|prompt is too long"
    r"|maximum prompt length|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
IMAGE_REFUSED = re.compile(r"image|vision|multimodal|image_url|content type", re.I)
EFFORT_REFUSED = re.compile(r"reasoning_effort|reasoning effort|thinking", re.I)


class OutOfTime(Exception):
  """The call could not finish before the step's deadline."""


class BudgetExhausted(Exception):
  """The configured turn or token budget is used up."""


@dataclasses.dataclass
class Usage:
  calls: int = 0
  input_tokens: int = 0
  output_tokens: int = 0
  cached_tokens: int = 0
  last_prompt_tokens: int = 0


class Model:

  def __init__(self, session: taskbridge.Session, cfg, client: Any = None):
    self.session, self.cfg = session, cfg
    self.client = client or openai.AsyncOpenAI(max_retries=2, timeout=cfg.call_timeout_sec)
    self.usage = Usage()
    self.send_effort = True
    self.cache_mark = "claude" in cfg.model.lower()

  def marked(self, messages):
    if not self.cache_mark:
      return messages
    out = list(messages)
    for i in sorted({0, len(out) - 1}):
      m, content = out[i], out[i].get("content")
      if isinstance(content, str) and content:
        out[i] = {**m, "content": [{"type": "text", "text": content,
                                    "cache_control": {"type": "ephemeral"}}]}
      elif isinstance(content, list) and content:
        parts = list(content)
        parts[-1] = {**parts[-1], "cache_control": {"type": "ephemeral"}}
        out[i] = {**m, "content": parts}
    return out

  def _check_budget(self):
    if self.cfg.max_turns and self.usage.calls >= self.cfg.max_turns:
      raise BudgetExhausted("turn budget")
    if self.cfg.token_budget and (
        self.usage.input_tokens + self.usage.output_tokens
    ) >= self.cfg.token_budget:
      raise BudgetExhausted("token budget")

  async def complete(self, messages: list[dict], tools: list[dict] | None,
                     deadline_left: float | None, tool_choice: str = "auto",
                     shorten: Callable[[list[dict]], bool] | None = None,
                     strip_images: Callable[[list[dict]], bool] | None = None):
    """One chat completion. Returns the choice (message, finish_reason)."""
    self._check_budget()
    waits = iter(RETRY_WAITS)
    while True:
      left = self.session.time_left()
      timeout = None
      if left is not None and deadline_left is not None:
        timeout = left - deadline_left
        if timeout <= 1:
          raise OutOfTime()
      kwargs = dict(model=self.cfg.model, messages=self.marked(messages),
                    max_completion_tokens=self.cfg.max_output_tokens)
      if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = tool_choice
      if self.send_effort and self.cfg.effort:
        kwargs["reasoning_effort"] = self.cfg.effort
      try:
        reply = await asyncio.wait_for(self.client.chat.completions.create(**kwargs), timeout)
      except asyncio.TimeoutError as exc:
        raise OutOfTime() from exc
      except openai.APIError as exc:
        status = getattr(exc, "status_code", None)
        text = str(exc)
        if status == 400:
          if CONTEXT_FULL.search(text) and shorten and shorten(messages):
            await self.session.log("context full: shortened old tool results")
            continue
          if IMAGE_REFUSED.search(text) and strip_images and strip_images(messages):
            self.cfg.vision = False
            await self.session.log("endpoint refused images: vision disabled")
            continue
          if EFFORT_REFUSED.search(text) and self.send_effort:
            self.send_effort = False
            await self.session.log("endpoint refused reasoning_effort: dropped")
            continue
          raise
        wait = next(waits, None)
        if wait is None or not (status is None or status in (408, 409, 429) or status >= 500):
          raise
        if left is not None and deadline_left is not None:
          wait = min(wait, max(1.0, left - deadline_left - 5))
        await self.session.log(f"model call failed ({text[:200]}); retry in {wait:.0f}s")
        await asyncio.sleep(wait)
        continue
      await self._account(reply)
      return reply.choices[0]

  async def _account(self, reply):
    self.usage.calls += 1
    u = getattr(reply, "usage", None)
    if not u:
      return
    details = getattr(u, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    self.usage.input_tokens += u.prompt_tokens or 0
    self.usage.output_tokens += u.completion_tokens or 0
    self.usage.cached_tokens += cached
    self.usage.last_prompt_tokens = u.prompt_tokens or 0
    await self.session.usage(
        self.cfg.model, u.prompt_tokens or 0, u.completion_tokens or 0, cached
    )
