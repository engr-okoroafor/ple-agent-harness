"""Model-call recovery and context management, end to end over the protocol."""

import json

import pytest

from fake_env import reply
from test_e2e_protocol import Engineer, run_task, sys_text, text_of

from ple_harness import agent as ag
from ple_harness.config import Config


class Base(Engineer):
  def planner(self, req, n):
    return reply("plan")

  def verifier(self, req, n):
    return reply("PASS")


def test_context_full_400_shortens_and_retries(tmp_path, monkeypatch):
  class Big(Base):
    def __call__(self, req):
      if role_is_worker(req) and self.seen["worker"] == 1 and not self.notes.get("refused"):
        self.notes["refused"] = True
        return 400, {"error": {"message": "prompt is too long: 250000 tokens > 200000 maximum",
                               "type": "invalid_request_error"}}
      return super().__call__(req)

    def worker(self, req, n):
      if n == 0:
        return reply(calls=[("bash", {"command": "python3 -c \"print('x'*30000)\"; mkdir -p output; "
                                                 "echo '{}' > output/calc.json; echo '# m' > output/memo.md"})])
      self.notes["tool_len"] = max(len(text_of(m)) for m in req["messages"] if m["role"] == "tool")
      return reply("done")

  eng = Big()
  ev, _, _ = run_task(tmp_path, monkeypatch, eng)
  assert ev.done is not None and eng.notes["refused"]
  assert eng.notes["tool_len"] < 2000  # the long result was cut before the retry
  assert any("context full" in l for l in ev.logs)


def role_is_worker(req):
  return "expert licensed engineer" in sys_text(req)


def test_image_refused_disables_vision(tmp_path, monkeypatch):
  class NoVision(Base):
    def __call__(self, req):
      has_img = any(isinstance(m.get("content"), list) and any(p.get("type") == "image_url" for p in m["content"])
                    for m in req["messages"])
      if has_img:
        self.notes["refusals"] = self.notes.get("refusals", 0) + 1
        return 400, {"error": {"message": "image input is not supported for this model", "type": "invalid_request_error"}}
      return super().__call__(req)

    def worker(self, req, n):
      if n == 0:
        return reply(calls=[("view_image", {"path": "drawings/sld.png"})])
      if n == 1:
        self.notes["tools_after"] = [t["function"]["name"] for t in req["tools"]]
        return reply(calls=[("bash", {"command": "mkdir -p output; echo '{}' > output/calc.json; echo '# m' > output/memo.md"})])
      return reply("done")

  eng = NoVision()
  ev, _, _ = run_task(tmp_path, monkeypatch, eng)
  assert ev.done is not None and eng.notes["refusals"] == 1
  assert any("vision disabled" in l for l in ev.logs)


def test_compaction_resets_context_with_notes(tmp_path, monkeypatch):
  monkeypatch.setenv("COMPACT_AT_TOKENS", "5000")

  class Long(Base):
    def worker(self, req, n):
      first = text_of(req["messages"][1])
      if "Working notes written before a context reset" in first:
        self.notes["after_reset"] = first
        return reply("Finished after reset.")
      if n == 0:
        return reply(calls=[("note", {"text": "Feeder I = 200.5 A (task.md)"}),
                            ("bash", {"command": "mkdir -p output; echo '{}' > output/calc.json; echo '# m' > output/memo.md"})],
                     prompt_tokens=9000)
      return reply("unreachable")

    def compact(self, req, n):
      return reply("NOTES: deliverables written; I = 200.5 A.")

  eng = Long()
  ev, _, _ = run_task(tmp_path, monkeypatch, eng)
  assert ev.done is not None
  assert "NOTES: deliverables written" in eng.notes["after_reset"]
  assert "Feeder I = 200.5 A (task.md)" in eng.notes["after_reset"]  # durable note survived
  assert "output/calc.json" in eng.notes["after_reset"]  # tracked deliverables survived


def test_turn_budget_stops_cleanly(tmp_path, monkeypatch):
  monkeypatch.setenv("MAX_TURNS", "4")
  monkeypatch.setenv("PLAN", "0")

  class Loop(Base):
    def worker(self, req, n):
      return reply(calls=[("bash", {"command": "mkdir -p output; date >> output/memo.md"})])

  eng = Loop()
  ev, server, _ = run_task(tmp_path, monkeypatch, eng)
  assert ev.done is not None and len(server.requests) == 4
  assert any("turn budget exhausted" in l for l in ev.logs)


def test_helpers():
  msgs = [{"role": "system", "content": "s"}] + [
      {"role": "tool", "tool_call_id": str(k), "content": "y" * 5000} for k in range(4)]
  assert ag.shorten(msgs)
  assert [len(m["content"]) < 2000 for m in msgs[1:]] == [True, True, False, False]
  img = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}
  msgs = [{"role": "user", "content": [{"type": "text", "text": "a"}, img]} for _ in range(5)]
  ag.prune_images(msgs, 2)
  assert sum(isinstance(m["content"], list) for m in msgs) == 2
  assert ag.strip_images(msgs) and all(isinstance(m["content"], str) for m in msgs)


def test_config_from_env(monkeypatch):
  monkeypatch.setenv("MODEL_NAME", "gpt-oss-120b")
  monkeypatch.delenv("REASONING_EFFORT", raising=False)
  monkeypatch.delenv("VISION", raising=False)
  c = Config.from_env()
  assert c.effort == "high" and c.vision is False
  monkeypatch.setenv("MODEL_NAME", "glm-5.2")
  assert Config.from_env().effort == "max"
  monkeypatch.setenv("MODEL_NAME", "gemini-4-argon")
  monkeypatch.setenv("MAX_FIX_ROUNDS", "5")
  monkeypatch.setenv("VERIFY", "false")
  c = Config.from_env()
  assert c.vision and c.max_fix_rounds == 5 and c.verify is False and c.effort == "high"
