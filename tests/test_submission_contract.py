"""The entry layout and submission.yaml rules from the competition's AGENTS.md."""

import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(os.path.dirname(ROOT), "ple-kit")
SPONSORED = {"gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-4-argon", "gemini-3.8-flash",
             "gemini-3.1-pro-preview", "claude-opus-5-5", "gpt-oss-120b", "qwen3-coder-480b", "qwen3-next-80b",
             "deepseek-v3.2", "kimi-k2-thinking", "minimax-m2", "glm-5.2", "gemma-4-26b", "llama-4-maverick"}


def load_yaml():
  text = open(os.path.join(ROOT, "submission.yaml")).read()
  assert len(text.encode()) <= 16 * 1024
  data, key = {}, None
  for line in text.splitlines():
    if not line.strip() or line.lstrip().startswith("#"):
      continue
    if not line.startswith(" "):
      key, _, val = line.partition(":")
      data[key] = val.strip()
    else:
      data[key] = (data[key] + " " + line.strip()).strip()
  return text, data


def test_required_files_present():
  for f in ("submission.yaml", "serve.py", "harness.py", "taskbridge.py", "requirements.txt", "LICENSE", "README.md"):
    assert os.path.isfile(os.path.join(ROOT, f)), f
  assert "Apache License" in open(os.path.join(ROOT, "LICENSE")).read()
  assert not os.path.exists(os.path.join(ROOT, ".env"))  # public repo: no keys


def test_submission_yaml_rules():
  text, d = load_yaml()
  assert set(d) <= {"name", "model_api", "model_base_url", "install", "serve", "env"}
  assert re.fullmatch(r"[a-z0-9][a-z0-9-]{1,38}", d["name"])
  provider, _, model = d["model_api"].partition("/")
  assert provider == "google-cloud" and model in SPONSORED
  assert "{src}/serve.py" in d["serve"] and d["serve"].count("'") % 2 == 0
  for line in text.split("env:", 1)[1].splitlines():
    if line.strip():
      assert re.fullmatch(r'\s+[A-Z_][A-Z0-9_]*: "[^"]*"', line), line
  reserved = {"PORT", "HOME", "USER", "HTTP_PROXY", "HTTPS_PROXY", "MODEL_API", "MODEL_NAME", "MODEL_BASE_URL",
              "MODEL_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"}
  assert not any(re.search(rf"^\s+{r}:", text, re.M) for r in reserved)


def test_no_banned_names_or_secrets():
  for d, _, files in os.walk(ROOT):
    if any(part in d for part in (".git", "__pycache__", ".pytest_cache")):
      continue
    for f in files:
      assert "olad" not in f.lower() and "olad" not in d.lower()
      p = os.path.join(d, f)
      if f.endswith((".py", ".md", ".yaml", ".txt")):
        text = open(p, errors="replace").read()
        assert not re.search(r"sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,}|sk-ant-[A-Za-z0-9]{10,}", text), p


def test_requirements_pinned():
  for line in open(os.path.join(ROOT, "requirements.txt")):
    if line.strip() and not line.startswith("#"):
      assert "==" in line, line


@pytest.mark.skipif(not (os.path.isdir(KIT) and shutil.which("uv")), reason="competition kit not cloned")
def test_official_kit_validate():
  r = subprocess.run(["uv", "run", "python", "-m", "kit", "validate", ROOT], cwd=KIT, capture_output=True,
                     text=True, timeout=300)
  assert r.returncode == 0 and r.stdout.startswith("ok:"), r.stdout + r.stderr
