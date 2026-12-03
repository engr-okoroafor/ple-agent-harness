"""Runtime settings, all overridable through `env:` in submission.yaml.

No secrets live here: the evaluator injects MODEL_BASE_URL / MODEL_API_KEY
(and OPENAI_* twins) for every model.
"""

from __future__ import annotations

import dataclasses
import os

MAX_EFFORT_MODELS = ("claude", "glm", "gpt-6", "deepseek-v4")
VISION_MODELS = ("claude", "gemini", "gpt-5", "gpt-6", "gemma-4", "llama-4")


def _f(name, default):
  try:
    return float(os.environ.get(name, default))
  except ValueError:
    return float(default)


def _i(name, default):
  return int(_f(name, default))


def _b(name, default):
  v = os.environ.get(name)
  if v is None or v == "":
    return default
  return v.strip().lower() in ("1", "true", "yes", "on")


@dataclasses.dataclass
class Config:
  model: str = ""
  effort: str = "high"
  max_output_tokens: int = 32000
  compact_at_tokens: int = 160000
  vision: bool = True
  plan: bool = True
  verify: bool = True
  max_fix_rounds: int = 2
  plan_share: float = 0.08  # of total time, capped by plan_max_sec
  plan_max_sec: float = 1500
  check_share: float = 0.22  # worker wraps up with this share left
  draft_share: float = 0.30  # first deliverable expected by this share used
  wrap_up_sec: float = 240
  min_step_sec: float = 120
  max_turns: int = 0  # 0 = unlimited model calls per task
  token_budget: int = 0  # 0 = unlimited total tokens per task
  tool_result_chars: int = 24000
  max_guard_nudges: int = 3
  keep_images: int = 3
  call_timeout_sec: float = 1800

  @classmethod
  def from_env(cls) -> "Config":
    model = os.environ.get("MODEL_NAME", "")
    low = model.lower()
    effort = os.environ.get("REASONING_EFFORT") or (
        "max" if any(m in low for m in MAX_EFFORT_MODELS) else "high"
    )
    return cls(
        model=model,
        effort=effort,
        max_output_tokens=_i("MAX_OUTPUT_TOKENS", 32000),
        compact_at_tokens=_i("COMPACT_AT_TOKENS", 160000),
        vision=_b("VISION", any(m in low for m in VISION_MODELS)),
        plan=_b("PLAN", True),
        verify=_b("VERIFY", True),
        max_fix_rounds=_i("MAX_FIX_ROUNDS", 2),
        plan_share=_f("PLAN_SHARE", 0.08),
        plan_max_sec=_f("PLAN_MAX_SEC", 1500),
        check_share=_f("CHECK_SHARE", 0.22),
        draft_share=_f("DRAFT_SHARE", 0.30),
        max_turns=_i("MAX_TURNS", 0),
        token_budget=_i("TOKEN_BUDGET", 0),
        tool_result_chars=_i("TOOL_RESULT_CHARS", 24000),
    )
