# Copyright 2026 Chukwudifu Okoroafor
# Licensed under the Apache License, Version 2.0 (see LICENSE).
"""PLE agent harness: survey -> plan -> draft-early work -> independent check -> fix.

Phases per task (all through the competition protocol, see taskbridge.py):
  0. Setup (no model): install the ple_toolkit engineering library in the task
     container, connect the task's MCP apps, survey the task folders and
     tooling, and pull the deliverable paths out of the instruction.
  1. Plan (read-only, <= PLAN_SHARE of the time): deliverables + schemas,
     governing vs superseded documents, inputs, method, checks, risks.
  2. Work: one tool loop with a draft-early checkpoint and a completion guard
     that re-validates every deliverable before the agent may stop.
  3. Verify (fresh context, read-only): an independent checking engineer
     recomputes key numbers and lists defects; up to MAX_FIX_ROUNDS fixes.
  4. Final message: the worker's summary plus the validated deliverable list.
"""

from __future__ import annotations

import taskbridge

from ple_harness import deliverables, prompts
from ple_harness.agent import Agent
from ple_harness.config import Config
from ple_harness.mcp import Registry
from ple_harness.model import Model
from ple_harness.tools import State, ToolBox
from ple_harness.workspace import Workspace


def _passed(verdict: str) -> bool:
  return verdict.strip("*_. \r\n\t`").upper() in ("", "PASS")


async def solve(session: taskbridge.Session, model_client=None, cfg: Config | None = None) -> str:
  cfg = cfg or Config.from_env()
  total = session.time_left()

  def until(share: float) -> float:
    return 0.0 if total is None else total * share

  def time_for(wrap_up: float) -> bool:
    left = session.time_left()
    return left is None or left - wrap_up >= cfg.min_step_sec

  ws = Workspace(session)
  toolkit = await ws.install_toolkit()
  await session.log(f"toolkit: {toolkit or 'unavailable'}")
  mcp = Registry(session)
  mcp_text = await mcp.connect()
  survey = await ws.survey(session.instruction)
  state = State(deliverables=deliverables.extract(session.instruction, ws.workdir))
  model = Model(session, cfg, client=model_client)
  toolbox = ToolBox(session, ws, mcp, state, cfg)
  agent = Agent(session, model, toolbox, cfg)

  names = deliverables.bare_names(session.instruction)
  context = (
      f"## Automatic survey of the task folders and container\n{survey}\n\n"
      "## Deliverable paths detected in the instruction (verify against the brief)\n"
      + ("\n".join(f"- {p}" for p in state.deliverables) or "- (none detected: find them in the brief)")
      + ("\n- files named without a folder: " + ", ".join(names) if names else "")
  )
  task = session.instruction

  # 1. plan
  plan = ""
  if cfg.plan:
    budget = min(until(cfg.plan_share), cfg.plan_max_sec) if total else 0
    plan = await agent.run(
        "planner",
        [{"role": "system", "content": prompts.render(prompts.PLANNER, ws.workdir, toolkit) + mcp_text},
         {"role": "user", "content": f"{task}\n\n{context}"}],
        until=(total - budget) if total else 0,
    )
    await session.log(f"plan: {plan[:1500]}")

  # 2. work
  reminded = {"draft": False}

  async def guard():
    report, unresolved = await ws.deliverable_status(state.deliverables, task)
    if not report and not unresolved:
      return None
    return deliverables.nudge(report, unresolved)

  async def reminder():
    if reminded["draft"] or total is None or not state.deliverables:
      return None
    used = 1 - session.time_left() / total
    if used < cfg.draft_share:
      return None
    reminded["draft"] = True
    report = await ws.validate(state.deliverables)
    missing = [r["path"] for r in report if r.get("status") == "missing"]
    if not missing:
      return None
    return prompts.DRAFT_REMINDER.format(used=100 * used, missing=", ".join(missing))

  minutes = str(int(total / 60)) if total else "unlimited"
  work = [
      {"role": "system", "content": prompts.render(prompts.WORKER, ws.workdir, toolkit, minutes) + mcp_text},
      {"role": "user", "content": f"{task}\n\n{context}" + (f"\n\n## Plan (from the planning pass)\n{plan}" if plan else "")},
  ]
  summary = await agent.run("worker", work, until(cfg.check_share), final=True, guard=guard, reminder=reminder)

  # 3. verify and fix
  if cfg.verify:
    for round_no in range(cfg.max_fix_rounds):
      if not time_for(until(cfg.check_share / 2)):
        break
      report, _ = await ws.deliverable_status(state.deliverables, task)
      _, status = deliverables.summarize(report)
      notes = "\n".join(f"- {n}" for n in state.notes[-40:]) or "(none)"
      review = (f"## Task\n{task}\n\n## Plan\n{plan or '(no plan pass)'}\n\n## Engineer's notes\n{notes}\n\n"
                f"## Deliverable file check\n{status}\n\n## Engineer's summary\n{summary}")
      try:
        verdict = await agent.run(
            "verifier",
            [{"role": "system", "content": prompts.render(prompts.VERIFIER, ws.workdir, toolkit)},
             {"role": "user", "content": review}],
            until(cfg.check_share / 2),
        )
      except Exception as exc:  # a failed review must not lose the work
        await session.log(f"verifier failed: {type(exc).__name__}: {exc}")
        break
      await session.log(f"verifier round {round_no + 1}: {verdict[:1500]}")
      if _passed(verdict) or not time_for(cfg.wrap_up_sec):
        break
      work.append({"role": "user", "content": (
          f"An independent checking engineer reviewed your deliverables and found:\n{verdict}\n\n"
          "Fix every real defect (re-run your scripts, re-check the files), then reply with your updated final summary.")})
      try:
        summary = await agent.run("worker", work, cfg.wrap_up_sec, final=True, guard=guard) or summary
      except Exception as exc:
        await session.log(f"fix round failed: {type(exc).__name__}: {exc}")
        break

  # 4. final message
  report, unresolved = await ws.deliverable_status(state.deliverables, task)
  _, status = deliverables.summarize(report)
  u = model.usage
  await session.log(f"usage: calls={u.calls} in={u.input_tokens} out={u.output_tokens} cached={u.cached_tokens}")
  final = (summary or session.final_message or "Work completed; see the deliverables.").strip()
  if report:
    final += "\n\n---\nDeliverables on disk (automatic check):\n" + status
  if unresolved:
    final += "\n- not located: " + ", ".join(unresolved)
  session.final_message = final
  return final
