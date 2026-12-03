"""End-to-end: harness <-> real WebSocket protocol <-> local task container,
with a scripted OpenAI-compatible model server and an MCP app.

Covers the kit's listen/smoke stages (serve.py as a subprocess), the full
plan -> work -> guard -> verify -> fix flow, MCP app calls, image viewing,
retry on 429, and clean `done` after `cancel`.
"""

import asyncio
import base64
import json
import math
import os
import re
import subprocess
import sys
import time

import pytest

import harness
import taskbridge
from fake_env import FakeEvaluator, FakeMCP, ModelServer, free_port, reply

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

TASK = """# Feeder check for panel MDP-2

Read task.md in the workspace. Compute the line current and the voltage drop of the feeder.
Write the results to `output/calc.json` (keys: current_a, vd_v, vd_pct) and a short memo to `output/memo.md`.
"""


def sys_text(req):
  c = req["messages"][0]["content"]
  return c if isinstance(c, str) else "".join(p.get("text", "") for p in c)


def text_of(m):
  c = m.get("content")
  return c if isinstance(c, str) else "".join(p.get("text", "") for p in c or [] if isinstance(p, dict))


def role_of(req):
  s = sys_text(req)
  last = req["messages"][-1]
  last_text = text_of(last)
  if "earlier turns will now be removed" in last_text:
    return "compact"
  if "lead engineer planning" in s:
    return "planner"
  if "independent checking engineer" in s:
    return "verifier"
  return "worker"


class Engineer:
  """Scripted model: behaves like a competent agent following the harness."""

  def __init__(self, fail_first=0):
    self.fail_first = fail_first
    self.seen = {"planner": 0, "worker": 0, "verifier": 0, "compact": 0}
    self.notes = {}

  def __call__(self, req):
    if self.fail_first:
      self.fail_first -= 1
      return 429, {"error": {"message": "rate limited", "type": "rate_limit"}}
    role = role_of(req)
    n = self.seen[role]
    self.seen[role] += 1
    return 200, getattr(self, role)(req, n)

  def planner(self, req, n):
    self.notes["planner_tools"] = [t["function"]["name"] for t in req.get("tools", [])]
    self.notes["survey_in_prompt"] = "Automatic survey" in text_of(req["messages"][1])
    if n == 0:
      return reply(calls=[("bash", {"command": "cat task.md"})])
    if n == 1:
      return reply(calls=[("set_deliverables", {"paths": ["output/calc.json", "output/memo.md"]})])
    return reply("## Deliverables\n- output/calc.json\n- output/memo.md\n## Method\nI = P/(sqrt3 V pf); VD per IEEE.")

  def worker(self, req, n):
    msgs = req["messages"]
    if n == 0:
      self.notes["worker_tools"] = [t["function"]["name"] for t in req.get("tools", [])]
      self.notes["plan_in_prompt"] = "Plan (from the planning pass)" in text_of(msgs[1])
      self.notes["effort"] = req.get("reasoning_effort")
      self.notes["cache_marked"] = isinstance(msgs[0]["content"], list) and "cache_control" in msgs[0]["content"][0]
      m = re.search(r"installed in the container at (\S+) ", sys_text(req))
      self.notes["toolkit"] = m.group(1) if m else None
      return reply(calls=[("view_image", {"path": "drawings/sld.png"})])
    if n == 1:
      self.notes["image_sent"] = any(
          isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"])
          for m in msgs)
      return reply("All done.")  # premature: nothing written yet
    if n == 2:
      self.notes["guard_message"] = text_of(msgs[-1])
      script = f"""
import json, sys
sys.path.insert(0, {self.notes['toolkit']!r})
from ple_toolkit import electrical as el
from ple_toolkit.units import Q
p = Q(150, "kW").to("W")
i = el.current_3ph(p, 480, 0.9)
vd = el.voltage_drop(i, 0.250, 0.0626, 0.041, pf=0.9)
import os
os.makedirs("output", exist_ok=True)
json.dump({{"current_a": round(i, 2), "vd_v": round(vd, 3), "vd_pct": round(el.percent(vd, 480), 3)}},
          open("output/calc.json", "w"))
open("output/memo.md", "w").write("Feeder MDP-2: line current %.1f A, voltage drop %.2f V.\\n" % (i, vd))
"""
      return reply(calls=[("write_file", {"path": "/tmp/work/calc.py", "content": script})])
    if n == 3:
      return reply(calls=[("bash", {"command": "mkdir -p output && python3 /tmp/work/calc.py && cat output/calc.json"})])
    if n == 4:
      self.notes["calc_output"] = text_of(msgs[-1])
      return reply(calls=[("check_deliverables", {}), ("note", {"text": "I=200.5 A from P=150 kW, 480 V, pf 0.9 (task.md)"})])
    if n == 5:
      self.notes["check_output"] = text_of(msgs[-2])
      return reply("Delivered output/calc.json and output/memo.md. I = 200.5 A, VD = 1.73%.")
    if n == 6:
      self.notes["review_message"] = text_of(msgs[-1])
      return reply(calls=[("edit_file", {"path": "output/memo.md", "old_text": "V.\n",
                                         "new_text": "V (1.73 % of 480 V, within the 3 % feeder limit).\n"})])
    return reply("Final: output/calc.json and output/memo.md; I = 200.5 A, VD = 6.9 V (1.73 %).")

  def verifier(self, req, n):
    self.notes.setdefault("verifier_prompts", []).append(text_of(req["messages"][1]))
    self.notes["verifier_tools"] = [t["function"]["name"] for t in req.get("tools", [])]
    if n == 0:
      return reply(calls=[("bash", {"command": "cat output/memo.md"})])
    if n == 1:
      return reply("1. memo.md does not state the voltage drop as a percentage or compare it with the limit.")
    return reply("PASS")

  def compact(self, req, n):
    return reply("notes")


def run_task(tmp_path, monkeypatch, policy, instruction=TASK, timeout=600, mcp=None, cancel_after=None,
             overall=90):
  work = tmp_path / "task"
  (work / "drawings").mkdir(parents=True)
  (work / "task.md").write_text("Panel MDP-2: 150 kW, 480 V 3-phase, pf 0.9. Feeder 250 ft, R=0.0626, X=0.041 ohm/kft.\n")
  (work / "drawings" / "sld.png").write_bytes(PNG_1PX)
  monkeypatch.setenv("PLE_TOOLKIT_DIRS", str(tmp_path / "tk"))
  monkeypatch.setenv("MODEL_NAME", "claude-opus-5-5")
  monkeypatch.setenv("OPENAI_API_KEY", "test-key")
  with ModelServer(policy) as server:
    monkeypatch.setenv("OPENAI_BASE_URL", server.base_url)
    port = free_port()

    async def main():
      srv = asyncio.create_task(taskbridge.serve_forever(harness.solve, port))
      await asyncio.sleep(0.3)
      try:
        ev = FakeEvaluator(str(work), instruction, timeout, mcp=mcp, cancel_after=cancel_after)
        return await ev.run(port, overall)
      finally:
        srv.cancel()

    ev = asyncio.run(main())
    return ev, server, work


def test_full_flow_plan_guard_verify_fix(tmp_path, monkeypatch):
  eng = Engineer(fail_first=1)
  ev, server, work = run_task(tmp_path, monkeypatch, eng)
  assert ev.error is None and ev.done is not None, ev.logs[-5:]
  # deliverables written with correct engineering numbers
  calc = json.loads((work / "output" / "calc.json").read_text())
  i = 150e3 / (math.sqrt(3) * 480 * 0.9)
  vd = math.sqrt(3) * i * 0.25 * (0.0626 * 0.9 + 0.041 * math.sin(math.acos(0.9)))
  assert calc["current_a"] == pytest.approx(i, abs=0.01)
  assert calc["vd_v"] == pytest.approx(vd, abs=0.001)
  assert calc["vd_pct"] == pytest.approx(100 * vd / 480, abs=0.001)
  assert "1.73 % of 480 V" in (work / "output" / "memo.md").read_text()  # the fix round applied
  # phase structure
  assert eng.seen["planner"] == 3 and eng.seen["verifier"] == 3 and eng.seen["worker"] == 8
  assert eng.notes["survey_in_prompt"] and eng.notes["plan_in_prompt"]
  assert "write_file" not in eng.notes["planner_tools"] and "write_file" not in eng.notes["verifier_tools"]
  assert {"bash", "write_file", "edit_file", "extract_text", "view_image", "check_deliverables",
          "set_deliverables", "note"} <= set(eng.notes["worker_tools"])
  # toolkit installed in the container and usable
  assert eng.notes["toolkit"] == str(tmp_path / "tk")
  assert '"current_a": 200.47' in eng.notes["calc_output"]
  # the completion guard caught the premature finish
  assert "deliverable check found problems" in eng.notes["guard_message"]
  assert "[missing]" in eng.notes["guard_message"] and "output/calc.json" in eng.notes["guard_message"]
  assert "[ok]" in eng.notes["check_output"]
  # vision, effort, prompt caching
  assert eng.notes["image_sent"] and eng.notes["effort"] == "max" and eng.notes["cache_marked"]
  # verifier got the notes and the file check; worker got its findings
  assert "I=200.5 A" in eng.notes["verifier_prompts"][0] and "[ok]" in eng.notes["verifier_prompts"][0]
  assert "independent checking engineer reviewed" in eng.notes["review_message"]
  # final message: summary + validated deliverables
  fm = ev.done["final_message"]
  assert fm.startswith("Final: output/calc.json") and "Deliverables on disk" in fm and "[ok]" in fm
  # protocol hygiene
  assert ev.usage and all(u["input_tokens"] >= 0 for u in ev.usage)
  assert ev.malformed == 0
  assert any("verifier round 1" in l for l in ev.logs) and any("guard" in l for l in ev.logs)
  assert len(server.requests) == eng.seen["planner"] + eng.seen["worker"] + eng.seen["verifier"] + 1  # +1 the 429


def test_mcp_app_actions(tmp_path, monkeypatch):
  mcp = FakeMCP()

  class AppEngineer(Engineer):
    def worker(self, req, n):
      if n == 0:
        self.notes["tools"] = [t["function"]["name"] for t in req["tools"]]
        self.notes["sys"] = sys_text(req)
        return reply(calls=[("bash", {"command": "mkdir -p output && echo '# Memo' > output/memo.md && "
                                                 "echo '{\"current_a\": 1}' > output/calc.json"})])
      if n == 1:
        return reply(calls=[("docstore__file_document", {"folder": "Commissioning", "name": "memo.md",
                                                          "source_path": "output/memo.md"})])
      if n == 2:
        return reply(calls=[("docstore__list_folder", {"folder": "Commissioning"})])
      if n == 3:
        self.notes["readback"] = text_of(req["messages"][-1])
      return reply("Filed memo.md in Commissioning and confirmed.")

    def verifier(self, req, n):
      return reply("PASS")

  eng = AppEngineer()
  ev, _, _ = run_task(tmp_path, monkeypatch, eng, mcp=mcp)
  assert ev.done is not None
  assert "docstore__file_document" in eng.notes["tools"] and "app tools" in eng.notes["sys"]
  assert mcp.store == {"Commissioning": ["memo.md"]}
  assert "memo.md" in eng.notes["readback"]


def test_cancel_sends_done_promptly(tmp_path, monkeypatch):
  def slow(req):
    time.sleep(8)  # a long model call in flight when the evaluator cancels
    return 200, reply("late")

  ev, _, _ = run_task(tmp_path, monkeypatch, slow, cancel_after=3, overall=30)
  assert ev.done is not None and ev.error is None
  assert ev.done_at - ev.cancel_sent < 10  # evaluator closes the socket 10 s after cancel


def test_400_is_not_retried_and_task_still_closes(tmp_path, monkeypatch):
  calls = {"n": 0}

  def bad(req):
    calls["n"] += 1
    return 400, {"error": {"message": "invalid request: bad field", "type": "invalid_request_error"}}

  ev, _, _ = run_task(tmp_path, monkeypatch, bad, overall=30)
  assert calls["n"] == 1  # never retried
  assert ev.error is not None or ev.done is not None  # the session ends cleanly either way


def test_short_time_limit_wraps_up(tmp_path, monkeypatch):
  class Busy(Engineer):
    def worker(self, req, n):
      if req.get("tool_choice") == "none":
        self.notes["wrapped"] = True
        return reply("Wrapped up with partial results in output/.")
      time.sleep(0.5)
      return reply(calls=[("bash", {"command": "mkdir -p output && date >> output/memo.md"})])

    def planner(self, req, n):
      return reply("plan")

    def verifier(self, req, n):
      return reply("PASS")

  eng = Busy()
  ev, _, _ = run_task(tmp_path, monkeypatch, eng, timeout=25, overall=40)
  assert ev.done is not None and eng.notes.get("wrapped")
  assert "Wrapped up" in ev.done["final_message"]


def test_serve_py_listens_and_runs_smoke_task(tmp_path):
  """The kit's listen + smoke stages, with serve.py as a real process."""
  work = tmp_path / "app"
  work.mkdir()

  def smoke(req):
    msgs = req["messages"]
    if not any(m["role"] == "tool" for m in msgs):
      if "lead engineer planning" in sys_text(req):
        return 200, reply("Plan: write hello.txt")
      return 200, reply(calls=[("write_file", {"path": "/app/hello.txt".replace("/app", str(work)), "content": "hello\n"})])
    return 200, reply("Wrote hello.txt") if "independent" not in sys_text(req) else reply("PASS")

  with ModelServer(smoke) as server:
    port = free_port()
    env = dict(os.environ, PORT=str(port), MODEL_NAME="gemini-3.8-flash", OPENAI_BASE_URL=server.base_url,
               OPENAI_API_KEY="k", PLE_TOOLKIT_DIRS=str(tmp_path / "tk"))
    proc = subprocess.Popen([sys.executable, "serve.py"], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    try:
      t0 = time.time()
      line = proc.stdout.readline()
      assert f"listening on {port}" in line and time.time() - t0 < 120
      ev = FakeEvaluator(str(work), f"Write the word hello to {work}/hello.txt and finish.", 300)
      asyncio.run(ev.run(port, 60))
    finally:
      proc.terminate()
      proc.wait(10)
  assert (work / "hello.txt").read_text() == "hello\n"
  assert ev.done is not None and "hello.txt" in ev.done["final_message"]
  assert server.requests[0]["reasoning_effort"] == "high"  # Gemini: high, not max
  assert not isinstance(server.requests[0]["messages"][0]["content"], list)  # no Claude cache marks
