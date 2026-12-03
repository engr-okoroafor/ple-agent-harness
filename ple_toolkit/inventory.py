"""Survey a task folder and the container's tooling in one command.

    python3 -m ple_toolkit.inventory [DIR] [--max-files N]

Prints the file tree with sizes, counts by type, files whose names suggest
they are superseded/reference-only (to be weighed, not blindly used), the
task brief files to read first, and which Python libraries and CLI tools exist.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "proc", "sys"}
STALE = re.compile(
    r"supersed|cancel|obsolete|void|draft|old|archive|prelim|rev[\s_-]?[a-c]\b"
    r"|record[\s_-]?print|not[\s_-]?for[\s_-]?constr|withdrawn|outdated|bak\b",
    re.I,
)
BRIEF = re.compile(r"^(task|readme|instructions?|brief|scope)\b.*\.(md|txt|pdf)$", re.I)
LIBS = (
    "numpy scipy pandas sympy matplotlib openpyxl xlsxwriter docx pptx fitz "
    "pdfplumber pypdf PyPDF2 reportlab ezdxf ifcopenshell shapely networkx "
    "pulp ortools cv2 PIL pytesseract yaml lxml requests"
).split()
TOOLS = "pdftotext pdftoppm pdfinfo soffice libreoffice tesseract convert unzip zip jq sqlite3 git node".split()


def human(n):
  for unit in ("B", "K", "M", "G"):
    if n < 1024:
      return f"{n:.0f}{unit}"
    n /= 1024.0
  return f"{n:.1f}T"


def survey(root, max_files=400):
  lines, exts, stale, briefs, total = [], {}, [], [], 0
  root = os.path.abspath(root)
  for d, dirs, files in os.walk(root):
    dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
    for f in sorted(files):
      p = os.path.join(d, f)
      rel = os.path.relpath(p, root)
      try:
        size = os.path.getsize(p)
      except OSError:
        continue
      total += 1
      ext = os.path.splitext(f)[1].lower() or "(none)"
      exts[ext] = exts.get(ext, 0) + 1
      if STALE.search(rel):
        stale.append(rel)
      if BRIEF.match(f):
        briefs.append(rel)
      if total <= max_files:
        lines.append(f"{human(size):>6}  {rel}")
  out = [f"# {root}: {total} files"]
  out += lines
  if total > max_files:
    out.append(f"... {total - max_files} more files not listed")
  out.append("\n# by type: " + ", ".join(f"{k}={v}" for k, v in sorted(exts.items(), key=lambda kv: -kv[1])))
  if briefs:
    out.append("# read first: " + ", ".join(briefs))
  if stale:
    out.append(
        "# names suggesting superseded/draft/reference-only material (verify"
        " which edition governs before using): " + ", ".join(stale[:60])
    )
  return "\n".join(out)


def environment():
  have = [m for m in LIBS if importlib.util.find_spec(m) is not None]
  missing = [m for m in LIBS if m not in have]
  tools = [t for t in TOOLS if shutil.which(t)]
  return (
      f"# python {sys.version.split()[0]} at {sys.executable}\n"
      f"# python libs available: {' '.join(have)}\n"
      f"# python libs missing: {' '.join(missing)}\n"
      f"# cli tools available: {' '.join(tools)}"
  )


def main(argv=None):
  argv = list(sys.argv[1:] if argv is None else argv)
  max_files = 400
  if "--max-files" in argv:
    k = argv.index("--max-files")
    max_files = int(argv[k + 1])
    del argv[k:k + 2]
  root = argv[0] if argv else "."
  print(survey(root, max_files))
  print(environment())


if __name__ == "__main__":
  main()
