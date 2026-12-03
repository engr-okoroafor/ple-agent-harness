"""Find the deliverables a task asks for, and judge their state.

The instruction is the contract: graders open the exact paths it names. This
module pulls candidate output paths out of the prose (absolute paths, paths
under output/ or submission/, and file names introduced by "named", "save
as", ...), merges them with paths the agent declares, and turns a validation
report into a nudge when something is missing or broken.
"""

from __future__ import annotations

import posixpath
import re

EXT = (
    r"(?:docx|xlsx|xlsm|csv|json|md|txt|pdf|zip|ifc|dxf|py|xml|yaml|yml|html"
    r"|pptx|png|svg|eml|ics|geojson|dwg|step|stp|stl)"
)
ABS_PATH = re.compile(rf"(?<![\w.\-/])(/[\w.\-/]*?[\w\-]\.{EXT})\b")
REL_PATH = re.compile(rf"`([\w.\-/]+\.{EXT})`")
OUT_REL = re.compile(rf"(?<![\w.\-/])((?:output|outputs|submission|deliverables?)/[\w.\-/]+\.{EXT})\b")
NAMED = re.compile(
    rf"(?:named|called|save[sd]? (?:it )?as|file name|filename|write (?:it )?to"
    rf"|return (?:your work )?as[^.]*?named)\s+[`\"']?([\w.\-]+\.{EXT})",
    re.I,
)
WRITE_VERB = re.compile(
    r"\b(write|save|deliver|produce|create|generate|output|export|submit|file"
    r"|return|issue|place|put)\b",
    re.I,
)
OUT_DIR = re.compile(r"(?:under|into|in)\s+`?((?:output|outputs|submission|deliverables?)/)`?", re.I)
OPTIONAL = re.compile(r"\boptional\b|\byou may (also )?write\b|\bif you (wish|like)\b", re.I)
INPUT_HINT = re.compile(r"(^|/)(project|input|inputs|criteria|standards|drawings|reference)/", re.I)


def _sentences(text):
  return re.split(r"(?<=[.!?])\s+|\n", text)


def extract(instruction: str, workdir: str = "/app") -> list[str]:
  """Returns candidate deliverable paths named by the instruction (ordered).

  Absolute paths are kept as written. A relative path (e.g. output/x.zip) is
  dropped when an absolute path already ends with it, otherwise joined to the
  workdir; `relative_of` remembers the original so a missing file can be
  searched for by suffix. A bare "save under output/" adds that directory.
  """
  absolute: list[str] = []
  rel: list[str] = []
  for sent in _sentences(instruction):
    if OPTIONAL.search(sent):
      continue
    writes = bool(WRITE_VERB.search(sent))
    for m in ABS_PATH.finditer(sent):
      p = m.group(1).rstrip(".,;:)")
      if (writes or "output" in p or "submission" in p) and not INPUT_HINT.search(p):
        if p not in absolute:
          absolute.append(p)
    for m in OUT_REL.finditer(sent):
      rel.append(m.group(1).rstrip(".,;:)"))
    for m in REL_PATH.finditer(sent):
      p = m.group(1)
      if writes and not INPUT_HINT.search(p) and "/" in p and not p.startswith("/"):
        rel.append(p)
  found = list(absolute)
  for r in rel:
    if any(a.endswith("/" + r) for a in absolute):
      continue
    p = posixpath.normpath(posixpath.join(workdir, r))
    if p not in found:
      found.append(p)
      RELATIVE[p] = r
  if not found:
    m = OUT_DIR.search(instruction)
    if m:
      p = posixpath.normpath(posixpath.join(workdir, m.group(1)))
      found.append(p)
  return found


RELATIVE: dict[str, str] = {}


def relative_of(path: str) -> str | None:
  return RELATIVE.get(path)


def bare_names(instruction: str) -> list[str]:
  """File names the task asks for without a directory (location in prose)."""
  names = []
  for m in NAMED.finditer(instruction):
    n = m.group(1)
    if "/" not in n and n not in names:
      names.append(n)
  return names


def merge(*lists) -> list[str]:
  out = []
  for lst in lists:
    for p in lst or []:
      if p and p not in out:
        out.append(p)
  return out


def summarize(report: list[dict]) -> tuple[bool, str]:
  """(all_good, human-readable status) for a validate.py JSON report."""
  lines, ok = [], True
  for r in report:
    st = r.get("status", "missing")
    if st in ("missing", "fail"):
      ok = False
    issues = "; ".join(r.get("issues") or [])[:400]
    lines.append(f"- [{st}] {r.get('path')}" + (f": {issues}" if issues else ""))
  return ok, "\n".join(lines) if lines else "(no deliverable paths known)"


def nudge(report: list[dict], unresolved_names: list[str]) -> str | None:
  """A message telling the agent what is still wrong, or None if all good."""
  ok, status = summarize(report)
  warn = [r for r in report if r.get("status") == "warn"]
  if ok and not unresolved_names and not warn:
    return None
  parts = ["Before you finish, the deliverable check found problems:", status]
  if unresolved_names:
    parts.append(
        "These requested files were not found anywhere under the task folders"
        f" or declared: {', '.join(unresolved_names)}. Create them where the"
        " task says (or in the document store / app the task names) and"
        " declare their paths with set_deliverables."
    )
  if ok and warn and not unresolved_names:
    parts.append(
        "Only warnings remain. Fix them if they are real problems; if they"
        " are intended, reply with your final summary again."
    )
  else:
    parts.append("Fix these, re-check, then reply with your final summary.")
  return "\n".join(parts)
