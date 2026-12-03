"""Deliverable detection from instruction prose (synthetic phrasings)."""

from ple_harness import deliverables as D


def test_absolute_output_path_and_relative_duplicate():
  ins = ("You are working in `/filesystem/job42`. Write the final deliverable to "
         "`/filesystem/job42/output/submission.zip`.\nWrite a first COMPLETE version of `output/submission.zip` early.")
  assert D.extract(ins, "/app") == ["/filesystem/job42/output/submission.zip"]


def test_inputs_are_not_deliverables():
  ins = "Read /filesystem/job42/project/criteria/UFC_3-501-01.pdf first. Save the memo to /filesystem/Memo_2026.docx."
  assert D.extract(ins, "/app") == ["/filesystem/Memo_2026.docx"]


def test_relative_paths_join_workdir_and_optional_files_skipped():
  ins = ("## Expected output\nOne self-contained Python script at `output/solution.py` that writes one IFC4 file "
         "(default `output/model.ifc`).\nYou may write `output/notes.json` as an optional side file.")
  got = D.extract(ins, "/app/files")
  assert got == ["/app/files/output/solution.py", "/app/files/output/model.ifc"]
  assert D.relative_of("/app/files/output/solution.py") == "output/solution.py"


def test_output_directory_only():
  ins = "Save the files that make up your answer under `output/` in this workspace."
  assert D.extract(ins, "/app/files") == ["/app/files/output"]


def test_bare_names_and_no_false_positive_fragments():
  ins = ("Return your work as a single Word document named Municipal_Package.docx, filed in the document store. "
         "See Correspondence/Client/Memo_to_Client.docx for the format.")
  assert D.bare_names(ins) == ["Municipal_Package.docx"]
  assert all(not p.startswith("/Client") for p in D.extract(ins, "/app"))


def test_nudge_logic():
  ok = [{"path": "/o/a.zip", "status": "ok", "issues": []}]
  assert D.nudge(ok, []) is None
  missing = [{"path": "/o/a.zip", "status": "missing", "issues": ["file does not exist"]}]
  msg = D.nudge(missing, [])
  assert "[missing] /o/a.zip" in msg and "Fix these" in msg
  warn = [{"path": "/o/c.xlsx", "status": "warn", "issues": ["3 formula cells have no cached value"]}]
  assert "Only warnings remain" in D.nudge(warn, [])
  assert "Municipal_Package.docx" in D.nudge(ok, ["Municipal_Package.docx"])
  assert D.merge(["a", "b"], ["b", "c"]) == ["a", "b", "c"]
