"""The task container as the harness sees it: toolkit install, survey, checks."""

from __future__ import annotations

import json
import os
import pathlib
import posixpath
import re
import shlex

import taskbridge

from . import deliverables

TOOLKIT_SRC = pathlib.Path(__file__).resolve().parent.parent / "ple_toolkit"
CANDIDATE_DIRS = ("/tmp/.ple", "$HOME/.ple", "/var/tmp/.ple")


class Workspace:
  """Helpers that act on the task container through the session."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.workdir = session.workdir or "/"
    self.toolkit: str | None = None  # directory holding ple_toolkit/
    self.python = "python3"
    self.roots: list[str] = [self.workdir]

  async def sh(self, command: str, timeout: int = 120) -> tuple[int, str]:
    try:
      r = await self.session.exec(command, timeout_sec=timeout)
    except taskbridge.TaskError as exc:
      return 1, f"error: {exc}"
    return int(r.get("exit_code", 1)), str(r.get("output", ""))

  async def install_toolkit(self) -> str | None:
    """Copies ple_toolkit into a writable container dir; returns that dir."""
    code, out = await self.sh("command -v python3 || command -v python", 30)
    if code != 0 or not out.strip():
      return None
    self.python = out.strip().splitlines()[0]
    env_dirs = os.environ.get("PLE_TOOLKIT_DIRS")
    for cand in (env_dirs.split(":") if env_dirs else CANDIDATE_DIRS):
      code, out = await self.sh(
          f'd="{cand}"; mkdir -p "$d/ple_toolkit" && test -w "$d/ple_toolkit"'
          ' && echo "$d"', 30
      )
      if code == 0 and out.strip():
        target = out.strip().splitlines()[-1]
        try:
          for f in sorted(TOOLKIT_SRC.glob("*.py")):
            await self.session.write_file(
                f"{target}/ple_toolkit/{f.name}", f.read_bytes()
            )
        except taskbridge.TaskError:
          continue
        code, out = await self.sh(
            f"cd {shlex.quote(target)} && {self.python} -c"
            " 'import ple_toolkit.units, ple_toolkit.validate; print(\"ok\")'",
            60,
        )
        if code == 0 and "ok" in out:
          self.toolkit = target
          return target
    return None

  def find_roots(self, instruction: str) -> list[str]:
    """Task folders: workdir plus directories the instruction points into."""
    roots = [self.workdir]
    for m in re.finditer(r"(/[\w.\-]+(?:/[\w.\-]+)*)", instruction):
      p = m.group(1).rstrip(".")
      if p.count("/") < 1 or p.startswith(("/tmp", "/proc", "/usr", "/etc")):
        continue
      if re.search(r"\.\w{2,5}$", p):
        p = posixpath.dirname(p)
      # keep the task folder, not deep output dirs
      parts = p.split("/")
      p = "/".join(parts[:3]) if len(parts) > 3 else p
      if p and p not in roots and p != "/":
        roots.append(p)
    return roots[:6]

  async def survey(self, instruction: str) -> str:
    """Inventory of the task folders and container tooling (text)."""
    self.roots = self.find_roots(instruction)
    existing = []
    for r in self.roots:
      code, _ = await self.sh(f"test -d {shlex.quote(r)}", 20)
      if code == 0:
        existing.append(r)
    self.roots = existing or [self.workdir]
    outs = []
    for r in self.roots[:3]:
      if self.toolkit:
        _, out = await self.sh(
            f"cd {shlex.quote(self.toolkit)} && {self.python} -m"
            f" ple_toolkit.inventory {shlex.quote(r)} --max-files 250",
            120,
        )
      else:
        _, out = await self.sh(
            f"find {shlex.quote(r)} -maxdepth 5 -type f -printf '%s\\t%p\\n'"
            " 2>/dev/null | head -250",
            60,
        )
      outs.append(out.strip())
    return "\n\n".join(outs)[:30000]

  async def validate(self, paths: list[str]) -> list[dict]:
    """Runs ple_toolkit.validate on paths (absolute or workdir-relative)."""
    if not paths:
      return []
    abs_paths = [
        p if p.startswith("/") else posixpath.join(self.workdir, p) for p in paths
    ]
    quoted = " ".join(shlex.quote(p) for p in abs_paths)
    if self.toolkit:
      code, out = await self.sh(
          f"cd {shlex.quote(self.toolkit)} && {self.python} -m"
          f" ple_toolkit.validate --json {quoted}",
          180,
      )
      for line in reversed(out.strip().splitlines()):
        if line.startswith("["):
          try:
            return json.loads(line)
          except ValueError:
            break
    report = []
    for p in abs_paths:
      code, out = await self.sh(f"test -s {shlex.quote(p)} && echo yes", 20)
      report.append({
          "path": p,
          "status": "ok" if "yes" in out else "missing",
          "issues": [] if "yes" in out else ["file does not exist or is empty"],
      })
    return report

  async def locate(self, names: list[str]) -> dict[str, list[str]]:
    """Finds files by bare name under the task roots."""
    found = {}
    roots = " ".join(shlex.quote(r) for r in self.roots)
    for n in names:
      _, out = await self.sh(
          f"find {roots} -name {shlex.quote(n)} -type f 2>/dev/null | head -5", 60
      )
      found[n] = [l for l in out.strip().splitlines() if l.startswith("/")]
    return found

  async def deliverable_status(self, declared, instruction):
    """(report, unresolved bare names) for every known deliverable."""
    paths = deliverables.merge(
        deliverables.extract(instruction, self.workdir), declared
    )
    report = await self.validate(paths)
    # a relative path the task gave may be relative to a task folder, not the
    # workdir: look for it by suffix before calling it missing
    for k, r in enumerate(report):
      rel = deliverables.relative_of(r.get("path", ""))
      if r.get("status") == "missing" and rel:
        roots = " ".join(shlex.quote(x) for x in self.roots)
        _, out = await self.sh(
            f"find {roots} -path {shlex.quote('*/' + rel)} 2>/dev/null | head -3", 60)
        hits = [l for l in out.strip().splitlines() if l.startswith("/")]
        if hits:
          report[k] = (await self.validate(hits[:1]))[0]
    names = [
        n for n in deliverables.bare_names(instruction)
        if not any(posixpath.basename(p) == n for p in paths)
    ]
    unresolved = []
    if names:
      loc = await self.locate(names)
      for n, hits in loc.items():
        if hits:
          report += await self.validate(hits[:1])
        else:
          unresolved.append(n)
    return report, unresolved
