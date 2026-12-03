"""Extract readable text from engineering project files.

    python3 -m ple_toolkit.docs FILE [--max-chars N] [--pages 1-5] [--sheet NAME]

Handles pdf, docx, xlsx/xlsm, csv, dxf, ifc, eml, json/txt/md, and zip
listings. Each format tries the best library present (fitz, pdfplumber, pypdf,
python-docx, openpyxl, ezdxf, ifcopenshell) and falls back to the standard
library (zipfile XML parsing, `pdftotext`) so it works in a bare container.
"""

from __future__ import annotations

import csv
import email
import email.policy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from xml.etree import ElementTree as ET

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _pages(spec, n):
  if not spec:
    return list(range(n))
  out = []
  for part in str(spec).split(","):
    if "-" in part:
      a, b = part.split("-", 1)
      out += list(range(int(a) - 1, min(int(b), n)))
    else:
      out.append(int(part) - 1)
  return [p for p in out if 0 <= p < n]


def pdf_text(path, pages=None):
  """Text of a PDF, page by page, with '=== page N ===' separators."""
  try:
    import fitz  # pylint: disable=import-outside-toplevel
    doc = fitz.open(path)
    return "\n".join(
        f"=== page {p + 1} ===\n{doc[p].get_text()}"
        for p in _pages(pages, len(doc))
    )
  except ImportError:
    pass
  if shutil.which("pdftotext"):
    args = ["pdftotext", "-layout"]
    if pages and re.fullmatch(r"\d+(-\d+)?", str(pages)):
      a, _, b = str(pages).partition("-")
      args += ["-f", a, "-l", b or a]
    out = subprocess.run(
        args + [path, "-"], capture_output=True, text=True, check=False
    ).stdout
    return "\n".join(
        f"=== page {k + 1} ===\n{t}" for k, t in enumerate(out.split("\f")) if t
    )
  for mod in ("pypdf", "PyPDF2"):
    try:
      lib = __import__(mod)
      reader = lib.PdfReader(path)
      return "\n".join(
          f"=== page {p + 1} ===\n{reader.pages[p].extract_text() or ''}"
          for p in _pages(pages, len(reader.pages))
      )
    except ImportError:
      continue
  return "(no PDF text extractor available: install-free options exhausted)"


def docx_text(path):
  """Paragraphs and tables of a .docx in document order (stdlib parser)."""
  with zipfile.ZipFile(path) as z:
    root = ET.fromstring(z.read("word/document.xml"))
  body = root.find(f"{W_NS}body")
  lines = []

  def para(p):
    return "".join(t.text or "" for t in p.iter(f"{W_NS}t"))

  for el in list(body) if body is not None else []:
    if el.tag == f"{W_NS}p":
      style = el.find(f"{W_NS}pPr/{W_NS}pStyle")
      text = para(el)
      if style is not None and "Heading" in (style.get(f"{W_NS}val") or ""):
        text = "## " + text
      lines.append(text)
    elif el.tag == f"{W_NS}tbl":
      lines.append("[table]")
      for row in el.iter(f"{W_NS}tr"):
        cells = [
            " ".join(para(p) for p in tc.iter(f"{W_NS}p"))
            for tc in row.iter(f"{W_NS}tc")
        ]
        lines.append(" | ".join(cells))
      lines.append("[/table]")
  return "\n".join(lines)


def _col_index(ref):
  letters = re.match(r"[A-Z]+", ref).group(0)
  n = 0
  for ch in letters:
    n = n * 26 + ord(ch) - 64
  return n - 1


def xlsx_text(path, sheet=None, formulas=True):
  """Every sheet as pipe-separated rows; formulas shown as `value {=FORMULA}`."""
  try:
    import openpyxl  # pylint: disable=import-outside-toplevel
    wb_v = openpyxl.load_workbook(path, data_only=True, read_only=False)
    wb_f = openpyxl.load_workbook(path, data_only=False) if formulas else None
    out = []
    for ws in wb_v.worksheets:
      if sheet and ws.title != sheet:
        continue
      out.append(f"=== sheet {ws.title} ({ws.max_row}x{ws.max_column}) ===")
      wf = wb_f[ws.title] if wb_f else None
      for r, row in enumerate(ws.iter_rows(), start=1):
        cells = []
        for c, cell in enumerate(row, start=1):
          v = cell.value
          f = wf.cell(r, c).value if wf else None
          s = "" if v is None else str(v)
          if isinstance(f, str) and f.startswith("="):
            s = f"{s} {{{f}}}"
          cells.append(s)
        if any(cells):
          out.append(f"{r}: " + " | ".join(cells).rstrip(" |"))
    return "\n".join(out)
  except ImportError:
    pass
  with zipfile.ZipFile(path) as z:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
      for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{S_NS}si"):
        shared.append("".join(t.text or "" for t in si.iter(f"{S_NS}t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [s.get("name") for s in wb.iter(f"{S_NS}sheet")]
    sheets = sorted(
        (n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml", n)),
        key=lambda n: int(re.findall(r"\d+", n)[-1]),
    )
    out = []
    for name, part in zip(names, sheets):
      if sheet and name != sheet:
        continue
      out.append(f"=== sheet {name} ===")
      for row in ET.fromstring(z.read(part)).iter(f"{S_NS}row"):
        vals = {}
        for c in row.iter(f"{S_NS}c"):
          v = c.find(f"{S_NS}v")
          f = c.find(f"{S_NS}f")
          s = v.text if v is not None else ""
          if c.get("t") == "s" and s:
            s = shared[int(s)]
          elif c.get("t") == "inlineStr":
            s = "".join(t.text or "" for t in c.iter(f"{S_NS}t"))
          if f is not None and f.text:
            s = f"{s} {{={f.text}}}"
          vals[_col_index(c.get("r"))] = s
        if vals:
          cells = [vals.get(k, "") for k in range(max(vals) + 1)]
          out.append(f"{row.get('r')}: " + " | ".join(cells))
    return "\n".join(out)


def dxf_text(path, limit=4000):
  """Layers, text/mtext/dimension content and entity counts of a DXF."""
  try:
    import ezdxf  # pylint: disable=import-outside-toplevel
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    counts, texts = {}, []
    for e in msp:
      t = e.dxftype()
      counts[t] = counts.get(t, 0) + 1
      if t in ("TEXT", "MTEXT", "ATTRIB"):
        txt = e.plain_text() if t == "MTEXT" else e.dxf.text
        ins = getattr(e.dxf, "insert", None)
        pos = f"@({ins[0]:.1f},{ins[1]:.1f})" if ins is not None else ""
        texts.append(f"[{e.dxf.layer}] {txt} {pos}")
      elif t == "INSERT":
        for a in e.attribs:
          texts.append(f"[{e.dxf.layer}] {e.dxf.name}.{a.dxf.tag}={a.dxf.text}")
      elif t == "DIMENSION":
        try:
          texts.append(f"[{e.dxf.layer}] DIM {e.get_measurement():.3f} {e.dxf.text}")
        except Exception:  # pylint: disable=broad-exception-caught
          pass
    layers = [l.dxf.name for l in doc.layers]
    head = (
        f"layers: {', '.join(layers)}\nentities: {json.dumps(counts)}\n"
        f"units ($INSUNITS): {doc.header.get('$INSUNITS')}\n"
    )
    return head + "\n".join(texts[:limit])
  except ImportError:
    pass
  # stdlib fallback: group-code pairs, pick text entities
  with open(path, errors="replace") as fh:
    lines = [l.rstrip("\r\n") for l in fh]
  texts = [
      lines[k + 1].strip()
      for k in range(0, len(lines) - 1)
      if lines[k].strip() in ("1", "3") and lines[k + 1].strip()
  ]
  return "\n".join(texts[:limit])


def ifc_text(path, limit=300):
  """Schema, entity counts and a sample of named products of an IFC file."""
  try:
    import ifcopenshell  # pylint: disable=import-outside-toplevel
    f = ifcopenshell.open(path)
    counts = {}
    for e in f:
      counts[e.is_a()] = counts.get(e.is_a(), 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:60]
    prods = [
        f"{p.is_a()} {p.GlobalId} {getattr(p, 'Name', '')}"
        for p in f.by_type("IfcProduct")[:limit]
    ]
    return f"schema: {f.schema}\ncounts: {top}\n" + "\n".join(prods)
  except ImportError:
    pass
  counts = {}
  schema = ""
  with open(path, errors="replace") as fh:
    for line in fh:
      m = re.match(r"#\d+\s*=\s*(IFC\w+)\(", line)
      if m:
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
      elif "FILE_SCHEMA" in line:
        schema = line.strip()
  return f"{schema}\ncounts: {sorted(counts.items(), key=lambda kv: -kv[1])[:60]}"


def eml_text(path):
  with open(path, "rb") as fh:
    msg = email.message_from_binary_file(fh, policy=email.policy.default)
  head = "\n".join(
      f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h]
  )
  body = msg.get_body(preferencelist=("plain", "html"))
  text = body.get_content() if body else ""
  atts = [p.get_filename() for p in msg.iter_attachments()]
  return f"{head}\nattachments: {atts}\n\n{text}"


def zip_listing(path):
  with zipfile.ZipFile(path) as z:
    return "\n".join(f"{i.file_size:>10}  {i.filename}" for i in z.infolist())


def extract(path, pages=None, sheet=None):
  """Dispatches on extension and returns text."""
  ext = os.path.splitext(path)[1].lower()
  if ext == ".pdf":
    return pdf_text(path, pages)
  if ext == ".docx":
    return docx_text(path)
  if ext in (".xlsx", ".xlsm"):
    return xlsx_text(path, sheet)
  if ext == ".dxf":
    return dxf_text(path)
  if ext == ".ifc":
    return ifc_text(path)
  if ext == ".eml":
    return eml_text(path)
  if ext == ".zip":
    return zip_listing(path)
  if ext == ".csv":
    with open(path, newline="", errors="replace") as fh:
      return "\n".join(" | ".join(r) for r in csv.reader(fh))
  with open(path, errors="replace") as fh:
    return fh.read()


def main(argv=None):
  import argparse  # pylint: disable=import-outside-toplevel
  ap = argparse.ArgumentParser(description=__doc__)
  ap.add_argument("path")
  ap.add_argument("--max-chars", type=int, default=60000)
  ap.add_argument("--pages")
  ap.add_argument("--sheet")
  a = ap.parse_args(argv)
  text = extract(a.path, a.pages, a.sheet)
  if len(text) > a.max_chars:
    half = a.max_chars // 2
    text = (
        text[:half]
        + f"\n[... {len(text) - a.max_chars} chars cut; use --pages/--sheet"
        " or grep ...]\n"
        + text[-half:]
    )
  sys.stdout.write(text + "\n")


if __name__ == "__main__":
  main()
