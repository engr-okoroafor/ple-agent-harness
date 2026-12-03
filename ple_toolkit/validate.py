"""Check deliverable files before they are graded.

    python3 -m ple_toolkit.validate FILE [FILE ...] [--json]

For each path: exists, non-empty, and a format check (zip integrity and its
members, docx/xlsx/pptx structure, xlsx error values and formulas with no
cached values, PDF header/pages, IFC header/schema/footer, JSON/CSV parse,
Python syntax), plus a scan for placeholder text (TODO, TBD, lorem ipsum,
[insert ...]). Exit code 1 when any file fails.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import os
import re
import sys
import zipfile

PLACEHOLDER = re.compile(
    r"\bTODO\b|\bTBD\b|\bFIXME\b|lorem ipsum|\[insert[^\]]*\]|\bXX+\b|<placeholder>",
    re.I,
)
XL_ERRORS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!")


def _placeholders(text):
  found = sorted({m.group(0) for m in PLACEHOLDER.finditer(text)})
  return [f"placeholder text: {', '.join(found[:6])}"] if found else []


def check_docx(data):
  from . import docs  # pylint: disable=import-outside-toplevel
  issues, info = [], {}
  with zipfile.ZipFile(io.BytesIO(data)) as z:
    if "word/document.xml" not in z.namelist():
      return ["not a Word document (no word/document.xml)"], info
  tmp = io.BytesIO(data)
  tmp.name = "x.docx"
  text = docs.docx_text(tmp)
  info["words"] = len(text.split())
  if info["words"] < 30:
    issues.append(f"only {info['words']} words")
  issues += _placeholders(text)
  return issues, info


def check_xlsx(data):
  issues, info = [], {}
  with zipfile.ZipFile(io.BytesIO(data)) as z:
    names = z.namelist()
    if "xl/workbook.xml" not in names:
      return ["not an Excel workbook (no xl/workbook.xml)"], info
    sheets = [n for n in names if n.startswith("xl/worksheets/sheet")]
    info["sheets"] = len(sheets)
    uncached, errors, cells = 0, set(), 0
    for s in sheets:
      xml = z.read(s).decode("utf-8", "replace")
      cells += xml.count("<c ")
      for m in re.finditer(r"<c [^>]*>(.*?)</c>", xml, re.S):
        body = m.group(1)
        if "<f" in body and not re.search(r"<v(?: [^>]*)?>[^<]+</v>", body):
          uncached += 1
        for e in XL_ERRORS:
          if f"<v>{e}</v>" in body:
            errors.add(e)
    info["cells"] = cells
    if uncached:
      issues.append(
          f"{uncached} formula cells have no cached value (a grader reading"
          " values sees blanks): recalculate, e.g. soffice --headless"
          " --convert-to xlsx, or also write the computed values"
      )
    if errors:
      issues.append(f"error values in cells: {sorted(errors)}")
    if cells == 0:
      issues.append("workbook has no cells")
  return issues, info


def check_pdf(data):
  issues, info = [], {}
  if not data.startswith(b"%PDF"):
    return ["not a PDF (missing %PDF header)"], info
  info["pages"] = len(re.findall(rb"/Type\s*/Page[^s]", data))
  if b"%%EOF" not in data[-2048:]:
    issues.append("PDF has no %%EOF trailer (truncated?)")
  return issues, info


def check_ifc(data):
  issues, info = [], {}
  head = data[:4096].decode("utf-8", "replace")
  if "ISO-10303-21" not in head:
    issues.append("missing ISO-10303-21 header")
  m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", head)
  info["schema"] = m.group(1) if m else None
  if not m:
    issues.append("no FILE_SCHEMA")
  if b"END-ISO-10303-21" not in data[-4096:]:
    issues.append("missing END-ISO-10303-21 footer (truncated?)")
  info["entities"] = data.count(b"\n#")
  return issues, info


def check_json(data):
  try:
    obj = json.loads(data.decode("utf-8"))
  except (ValueError, UnicodeDecodeError) as exc:
    return [f"invalid JSON: {exc}"], {}
  return [], {"type": type(obj).__name__}


def check_csv(data):
  text = data.decode("utf-8-sig", "replace")
  rows = list(csv.reader(io.StringIO(text)))
  widths = {len(r) for r in rows if r}
  issues = []
  if len(widths) > 1:
    issues.append(f"rows have differing column counts: {sorted(widths)}")
  return issues + _placeholders(text), {"rows": len(rows)}


def check_py(data):
  try:
    ast.parse(data.decode("utf-8"))
  except SyntaxError as exc:
    return [f"Python syntax error: {exc}"], {}
  return [], {"lines": data.count(b"\n") + 1}


def check_bytes(name, data, depth=0):
  """Returns (status, issues, info) for file `name` with content `data`."""
  ext = os.path.splitext(name)[1].lower()
  if not data:
    return "fail", ["file is empty"], {}
  issues, info = [], {"bytes": len(data)}
  try:
    if ext in (".docx", ".xlsx", ".xlsm", ".pptx", ".zip"):
      if not zipfile.is_zipfile(io.BytesIO(data)):
        return "fail", [f"{ext} file is not a valid zip container"], info
    if ext == ".zip":
      with zipfile.ZipFile(io.BytesIO(data)) as z:
        bad = z.testzip()
        if bad:
          return "fail", [f"corrupt member {bad}"], info
        members = [i for i in z.infolist() if not i.is_dir()]
        info["members"] = [m.filename for m in members][:200]
        if not members:
          issues.append("zip is empty")
        if depth < 2:
          for m in members:
            st, sub, _ = check_bytes(m.filename, z.read(m), depth + 1)
            issues += [f"{m.filename}: {s}" for s in sub]
            if st == "fail":
              info.setdefault("failed_members", []).append(m.filename)
    elif ext == ".docx":
      i, f = check_docx(data); issues += i; info.update(f)
    elif ext in (".xlsx", ".xlsm"):
      i, f = check_xlsx(data); issues += i; info.update(f)
    elif ext == ".pdf":
      i, f = check_pdf(data); issues += i; info.update(f)
    elif ext == ".ifc":
      i, f = check_ifc(data); issues += i; info.update(f)
    elif ext == ".json":
      i, f = check_json(data); issues += i; info.update(f)
    elif ext == ".csv":
      i, f = check_csv(data); issues += i; info.update(f)
    elif ext == ".py":
      i, f = check_py(data); issues += i; info.update(f)
    elif ext in (".md", ".txt"):
      issues += _placeholders(data.decode("utf-8", "replace"))
  except Exception as exc:  # pylint: disable=broad-exception-caught
    return "fail", [f"could not parse as {ext}: {type(exc).__name__}: {exc}"], info
  hard = [
      s for s in issues
      if any(k in s for k in ("not a", "invalid", "corrupt", "syntax error",
                              "missing ISO", "empty", "could not parse"))
  ]
  status = "fail" if hard or info.get("failed_members") else ("warn" if issues else "ok")
  return status, issues, info


def check_path(path):
  if not os.path.exists(path):
    return {"path": path, "status": "missing", "issues": ["file does not exist"]}
  if os.path.isdir(path):
    n = sum(len(f) for _, _, f in os.walk(path))
    return {"path": path, "status": "ok" if n else "fail",
            "issues": [] if n else ["directory is empty"], "info": {"files": n}}
  with open(path, "rb") as fh:
    data = fh.read()
  status, issues, info = check_bytes(path, data)
  return {"path": path, "status": status, "issues": issues, "info": info}


def main(argv=None):
  argv = list(sys.argv[1:] if argv is None else argv)
  as_json = "--json" in argv
  paths = [a for a in argv if a != "--json"]
  results = [check_path(p) for p in paths]
  if as_json:
    print(json.dumps(results))
  else:
    for r in results:
      print(f"[{r['status'].upper()}] {r['path']} {json.dumps(r.get('info', {}))[:300]}")
      for s in r["issues"]:
        print(f"    - {s}")
  return 1 if any(r["status"] in ("fail", "missing") for r in results) else 0


if __name__ == "__main__":
  sys.exit(main())
