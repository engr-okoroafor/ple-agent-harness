"""Document extraction (library and stdlib fallbacks) and deliverable checks."""

import builtins
import io
import json
import os
import zipfile

import docx
import ezdxf
import openpyxl
import pytest
from reportlab.pdfgen import canvas

from ple_toolkit import docs, inventory, linalg, validate


@pytest.fixture
def no_libs(monkeypatch):
  """Simulate a bare container: optional libraries fail to import."""
  real = builtins.__import__
  blocked = {"openpyxl", "fitz", "ezdxf", "ifcopenshell", "numpy", "pypdf", "PyPDF2"}

  def fake(name, *a, **k):
    if name.split(".")[0] in blocked:
      raise ImportError(name)
    return real(name, *a, **k)

  monkeypatch.setattr(builtins, "__import__", fake)


def make_docx(path, words=60):
  d = docx.Document()
  d.add_heading("Verification Memo", 1)
  d.add_paragraph("Settlement check per the governing geotechnical report. " * (words // 8))
  t = d.add_table(rows=2, cols=2)
  t.cell(0, 0).text, t.cell(0, 1).text = "Item", "Settlement (mm)"
  t.cell(1, 0).text, t.cell(1, 1).text = "Footing F1", "18.5"
  d.save(path)


def make_xlsx(path, cached=True):
  wb = openpyxl.Workbook()
  ws = wb.active
  ws.title = "Calc"
  ws.append(["Load", "kW"])
  ws.append(["A", 10])
  ws.append(["B", 15])
  ws["B4"] = "=SUM(B2:B3)"
  wb.save(path)
  if cached:  # emulate a recalculated workbook: add <v> to the formula cell
    with zipfile.ZipFile(path) as z:
      items = {n: z.read(n) for n in z.namelist()}
    sheet = items["xl/worksheets/sheet1.xml"].decode()
    sheet = sheet.replace("<f>SUM(B2:B3)</f><v></v>", "<f>SUM(B2:B3)</f><v>25</v>")
    sheet = sheet.replace("<f>SUM(B2:B3)</f></c>", "<f>SUM(B2:B3)</f><v>25</v></c>")
    items["xl/worksheets/sheet1.xml"] = sheet.encode()
    with zipfile.ZipFile(path, "w") as z:
      for n, b in items.items():
        z.writestr(n, b)


def test_docx_extraction_paragraphs_and_tables(tmp_path):
  p = tmp_path / "memo.docx"
  make_docx(p)
  text = docs.extract(str(p))
  assert "## Verification Memo" in text
  assert "Footing F1 | 18.5" in text


def test_xlsx_extraction_with_and_without_openpyxl(tmp_path, monkeypatch):
  p = tmp_path / "calc.xlsx"
  make_xlsx(p)
  text = docs.extract(str(p))
  assert "=== sheet Calc" in text and "{=SUM(B2:B3)}" in text
  real = builtins.__import__
  monkeypatch.setattr(builtins, "__import__",
                      lambda n, *a, **k: (_ for _ in ()).throw(ImportError(n)) if n == "openpyxl" else real(n, *a, **k))
  text2 = docs.extract(str(p))
  assert "A | 10" in text2 and "{=SUM(B2:B3)}" in text2


def test_pdf_extraction(tmp_path):
  p = tmp_path / "sheet.pdf"
  c = canvas.Canvas(str(p))
  c.drawString(72, 720, "E-601 ONE-LINE DIAGRAM 13.8 kV")
  c.showPage()
  c.drawString(72, 720, "PAGE TWO NOTES")
  c.save()
  text = docs.extract(str(p))
  assert "13.8 kV" in text and "=== page 2 ===" in text
  assert "PAGE TWO" in docs.extract(str(p), pages="2") and "13.8" not in docs.extract(str(p), pages="2")


def test_dxf_extraction_stdlib_fallback(tmp_path, request):
  p = tmp_path / "plan.dxf"
  doc = ezdxf.new()
  msp = doc.modelspace()
  msp.add_text("PANEL LP-2A 208Y/120V", dxfattribs={"layer": "E-ANNO"})
  msp.add_line((0, 0), (10, 0))
  doc.saveas(p)
  request.getfixturevalue("no_libs")  # now block optional libraries
  text = docs.extract(str(p))  # ezdxf blocked -> stdlib group-code fallback
  assert "PANEL LP-2A 208Y/120V" in text


def test_dxf_extraction_with_ezdxf(tmp_path):
  p = tmp_path / "plan.dxf"
  doc = ezdxf.new()
  doc.modelspace().add_text("FDR-3 4#500 kcmil", dxfattribs={"layer": "E-FDR", "insert": (5, 5)})
  doc.saveas(p)
  text = docs.extract(str(p))
  assert "[E-FDR] FDR-3 4#500 kcmil" in text and "TEXT" in text


def test_ifc_and_eml_and_zip(tmp_path, no_libs):
  ifc = tmp_path / "m.ifc"
  ifc.write_text("ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n#1=IFCWALL('x');\n#2=IFCWALL('y');\nENDSEC;\nEND-ISO-10303-21;\n")
  assert "('IFCWALL', 2)" in docs.extract(str(ifc))
  eml = tmp_path / "m.eml"
  eml.write_text("From: a@x.com\nTo: b@y.com\nSubject: Runtime basis\n\nUse 48 cores.\n")
  assert "Subject: Runtime basis" in docs.extract(str(eml)) and "48 cores" in docs.extract(str(eml))
  z = tmp_path / "s.zip"
  with zipfile.ZipFile(z, "w") as f:
    f.writestr("calc.csv", "a,b\n1,2\n")
  assert "calc.csv" in docs.extract(str(z))


def test_validate_good_bundle(tmp_path):
  d = tmp_path / "memo.docx"
  make_docx(d)
  x = tmp_path / "calc.xlsx"
  make_xlsx(x, cached=True)
  z = tmp_path / "submission.zip"
  with zipfile.ZipFile(z, "w") as f:
    f.write(d, "memo.docx")
    f.write(x, "calc.xlsx")
    f.writestr("schedule.csv", "id,size\n1,500kcmil\n")
    f.writestr("result.json", json.dumps({"ok": True}))
  r = validate.check_path(str(z))
  assert r["status"] == "ok", r
  assert set(r["info"]["members"]) == {"memo.docx", "calc.xlsx", "schedule.csv", "result.json"}


def test_validate_flags_problems(tmp_path):
  x = tmp_path / "calc.xlsx"
  make_xlsx(x, cached=False)
  r = validate.check_path(str(x))
  assert r["status"] == "warn" and "no cached value" in r["issues"][0]
  bad = tmp_path / "broken.docx"
  bad.write_bytes(b"not a zip")
  assert validate.check_path(str(bad))["status"] == "fail"
  empty = tmp_path / "e.md"
  empty.write_text("")
  assert validate.check_path(str(empty))["status"] == "fail"
  ph = tmp_path / "memo.md"
  ph.write_text("Result: TBD\n")
  assert validate.check_path(str(ph))["status"] == "warn"
  assert validate.check_path(str(tmp_path / "nope.pdf"))["status"] == "missing"
  ifc = tmp_path / "trunc.ifc"
  ifc.write_text("ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('IFC4'));\n#1=IFCWALL();")
  r = validate.check_path(str(ifc))
  assert r["status"] == "warn" and any("footer" in s for s in r["issues"])
  py = tmp_path / "solution.py"
  py.write_text("def f(:\n")
  assert validate.check_path(str(py))["status"] == "fail"
  csvf = tmp_path / "t.csv"
  csvf.write_text("a,b\n1,2,3\n")
  assert validate.check_path(str(csvf))["status"] == "warn"


def test_validate_pdf_and_cli(tmp_path, capsys):
  p = tmp_path / "r.pdf"
  c = canvas.Canvas(str(p))
  c.drawString(72, 720, "report")
  c.save()
  assert validate.check_path(str(p))["status"] == "ok"
  code = validate.main([str(p), str(tmp_path / "missing.docx"), "--json"])
  out = json.loads(capsys.readouterr().out)
  assert code == 1 and [o["status"] for o in out] == ["ok", "missing"]


def test_inventory_flags_superseded(tmp_path):
  (tmp_path / "project" / "drawings").mkdir(parents=True)
  (tmp_path / "task.md").write_text("brief")
  (tmp_path / "project" / "drawings" / "E-601_one_line_REV_A_SUPERSEDED.pdf").write_text("x")
  (tmp_path / "project" / "drawings" / "E-601_one_line.dxf").write_text("x")
  text = inventory.survey(str(tmp_path))
  assert "read first: task.md" in text
  assert "SUPERSEDED" in text.split("names suggesting")[1]
  assert "python libs available" in inventory.environment()


def test_pure_python_fallbacks(no_libs):
  roots = sorted(linalg.poly_roots([1, 6, 11, 6]), key=lambda z: z.real)
  assert [round(r.real, 6) for r in roots] == [-3, -2, -1]
  assert linalg.solve([[2, 1], [1, 3]], [3, 5]) == pytest.approx([0.8, 1.4])
  with pytest.raises(ValueError):
    linalg.solve([[1, 2], [2, 4]], [1, 2])
