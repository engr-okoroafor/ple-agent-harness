"""Tools the model calls, executed in the task container via the protocol."""

from __future__ import annotations

import base64
import dataclasses
import json
import posixpath
import shlex
from typing import Any

import taskbridge

from . import deliverables
from .mcp import Registry
from .workspace import Workspace

IMAGE_MAX_BYTES = 3_500_000


def fn(tool_name, description, required, **props):
  return {
      "type": "function",
      "function": {
          "name": tool_name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": props,
              "required": list(required),
          },
      },
  }


S = {"type": "string"}
I = {"type": "integer"}
ARR = {"type": "array", "items": {"type": "string"}}

BASH = fn("bash", "Run a bash command in the task container (it starts in the workdir; only files persist between"
          " calls). Returns exit code and combined output (long output keeps its head and tail).",
          ["command"], command=S,
          timeout_sec={"type": "integer", "description": "default 300, max 600"})
READ = fn("read_file", "Read a text file (optionally a line range). For pdf/docx/xlsx/dxf/ifc use extract_text.",
          ["path"], path=S, offset={"type": "integer", "description": "first line, 1-based"},
          limit={"type": "integer", "description": "number of lines"})
WRITE = fn("write_file", "Create or overwrite a text file; parent folders are created. For office formats write a"
           " script and run it.", ["path", "content"], path=S, content=S)
EDIT = fn("edit_file", "Replace one exact, unique occurrence of old_text with new_text in a text file.",
          ["path", "old_text", "new_text"], path=S, old_text=S, new_text=S)
EXTRACT = fn("extract_text", "Readable text of a pdf/docx/xlsx(with formulas)/dxf/ifc/eml/zip/csv file. Use pages"
             " (e.g. '3-5') or sheet for big files.", ["path"], path=S, pages=S, sheet=S,
             max_chars={"type": "integer", "description": "default 40000"})
VIEW = fn("view_image", "Look at an image (png/jpg) or a rendered PDF page, e.g. a drawing sheet, to read callouts,"
          " tables and geometry that text extraction misses.", ["path"], path=S,
          page={"type": "integer", "description": "PDF page number, 1-based (default 1)"},
          dpi={"type": "integer", "description": "PDF render resolution, default 110"})
CHECK = fn("check_deliverables", "Validate deliverable files (exists, opens, format, placeholders). With no paths,"
           " checks every known deliverable.", [], paths=ARR)
SETD = fn("set_deliverables", "Declare output paths the task requires (absolute or workdir-relative), so they are"
          " tracked and checked before finishing.", ["paths"], paths=ARR)
NOTE = fn("note", "Save a durable working note (key input + source, decision, file state). Notes survive context"
          " resets and are shown to reviewers.", ["text"], text=S)
MCP_FIND = fn("mcp_find", "Search the task's app tools by name/keywords; returns descriptions and parameter schemas.",
              ["query"], query=S)
MCP_CALL = fn("mcp_call", "Call one of the task's app tools by its full name with JSON arguments.",
              ["name", "arguments"], name=S, arguments={"type": "object"})


@dataclasses.dataclass
class State:
  deliverables: list[str] = dataclasses.field(default_factory=list)
  notes: list[str] = dataclasses.field(default_factory=list)
  writes: int = 0


class ToolBox:
  """Builds per-role tool lists and runs tool calls."""

  def __init__(self, session: taskbridge.Session, ws: Workspace, mcp: Registry,
               state: State, cfg):
    self.session, self.ws, self.mcp, self.state, self.cfg = session, ws, mcp, state, cfg

  def schemas(self, role: str) -> list[dict[str, Any]]:
    tools = [BASH, READ]
    if role == "worker":
      tools += [WRITE, EDIT]
    if self.ws.toolkit:
      tools.append(EXTRACT)
    if self.cfg.vision:
      tools.append(VIEW)
    tools += [CHECK, NOTE]
    if role in ("planner", "worker"):
      tools.append(SETD)
    if self.mcp.tools:
      tools += self.mcp.functions() if self.mcp.direct else [MCP_FIND, MCP_CALL]
    return tools

  def clip(self, text: str) -> str:
    n = self.cfg.tool_result_chars
    if len(text) <= n:
      return text
    half = n // 2
    return f"{text[:half]}\n[... {len(text) - n} characters cut ...]\n{text[-half:]}"

  def _abs(self, path: str) -> str:
    return path if path.startswith("/") else posixpath.join(self.ws.workdir, path)

  async def run(self, name: str, args: dict[str, Any], role: str) -> tuple[str, list[dict]]:
    """Returns (text result, image content parts to show the model)."""
    try:
      return await self._run(name, args, role)
    except taskbridge.Cancelled:
      raise
    except (taskbridge.TaskError, KeyError, ValueError, TypeError) as exc:
      return f"error: {type(exc).__name__}: {exc}", []

  async def _run(self, name, args, role):
    s = self.session
    if name == "bash":
      t = int(args.get("timeout_sec") or 300)
      r = await s.exec(str(args["command"]), timeout_sec=max(1, min(t, 600)))
      extra = " (timed out)" if r.get("timed_out") else ""
      return self.clip(f"exit code {r.get('exit_code')}{extra}\n{r.get('output', '')}"), []
    if name == "read_file":
      data = (await s.read_file(self._abs(args["path"]))).decode("utf-8", "replace")
      off, lim = args.get("offset"), args.get("limit")
      if off or lim:
        lines = data.splitlines()
        start = max(int(off or 1), 1) - 1
        end = start + int(lim) if lim else len(lines)
        data = "\n".join(f"{k + 1}: {l}" for k, l in enumerate(lines[start:end], start))
      return self.clip(data), []
    if name == "write_file":
      if role != "worker":
        return "error: this role may not write files", []
      size = await s.write_file(self._abs(args["path"]), str(args["content"]))
      self.state.writes += 1
      return f"wrote {size} bytes to {self._abs(args['path'])}", []
    if name == "edit_file":
      if role != "worker":
        return "error: this role may not write files", []
      path = self._abs(args["path"])
      text = (await s.read_file(path)).decode("utf-8")
      old = str(args["old_text"])
      n = text.count(old)
      if n != 1:
        return f"error: old_text occurs {n} times in {path}; it must occur exactly once", []
      await s.write_file(path, text.replace(old, str(args["new_text"]), 1))
      self.state.writes += 1
      return f"edited {path}", []
    if name == "extract_text":
      cmd = (
          f"cd {shlex.quote(self.ws.toolkit)} && {self.ws.python} -m ple_toolkit.docs"
          f" {shlex.quote(self._abs(args['path']))} --max-chars {int(args.get('max_chars') or 40000)}"
      )
      if args.get("pages"):
        cmd += f" --pages {shlex.quote(str(args['pages']))}"
      if args.get("sheet"):
        cmd += f" --sheet {shlex.quote(str(args['sheet']))}"
      r = await s.exec(cmd, timeout_sec=300)
      return self.clip(f"exit code {r.get('exit_code')}\n{r.get('output', '')}"), []
    if name == "view_image":
      return await self._view(args)
    if name == "check_deliverables":
      paths = args.get("paths") or []
      if paths:
        report, unresolved = await self.ws.validate(list(paths)), []
      else:
        report, unresolved = await self.ws.deliverable_status(
            self.state.deliverables, s.instruction
        )
      _, text = deliverables.summarize(report)
      if unresolved:
        text += f"\n- not found anywhere yet: {', '.join(unresolved)}"
      return text, []
    if name == "set_deliverables":
      for p in args.get("paths") or []:
        p = self._abs(str(p))
        if p not in self.state.deliverables:
          self.state.deliverables.append(p)
      return "tracking: " + ", ".join(self.state.deliverables), []
    if name == "note":
      self.state.notes.append(str(args["text"])[:4000])
      return f"noted ({len(self.state.notes)} notes)", []
    if name == "mcp_find":
      return self.mcp.find(str(args["query"])), []
    if name == "mcp_call":
      a = args.get("arguments") or {}
      if isinstance(a, str):
        a = json.loads(a)
      return self.clip(await self.mcp.call(str(args["name"]), a)), []
    if name in self.mcp.tools:
      return self.clip(await self.mcp.call(name, args)), []
    return f"error: there is no tool named {name}", []

  async def _view(self, args):
    path = self._abs(args["path"])
    low = path.lower()
    if low.endswith(".pdf"):
      page = int(args.get("page") or 1)
      dpi = int(args.get("dpi") or 110)
      out = f"/tmp/.ple_view_{page}.png"
      cmd = (
          f"pdftoppm -png -r {dpi} -f {page} -l {page} -singlefile {shlex.quote(path)} {out[:-4]} 2>&1"
          f" || {self.ws.python} -c \"import fitz,sys; d=fitz.open(sys.argv[1]);"
          f" d[{page - 1}].get_pixmap(dpi={dpi}).save(sys.argv[2])\" {shlex.quote(path)} {out}"
      )
      r = await self.session.exec(cmd, timeout_sec=120)
      if r.get("exit_code") not in (0, None):
        return f"error: could not render page {page}: {r.get('output', '')[:500]}", []
      path, mime = out, "image/png"
    elif low.endswith((".png",)):
      mime = "image/png"
    elif low.endswith((".jpg", ".jpeg")):
      mime = "image/jpeg"
    else:
      return "error: view_image takes png, jpg or pdf", []
    data = await self.session.read_file(path)
    if len(data) > IMAGE_MAX_BYTES:
      small = "/tmp/.ple_view_small.jpg"
      await self.session.exec(
          f"{self.ws.python} -c \"from PIL import Image; im=Image.open('{path}');"
          f" im.thumbnail((2000,2000)); im.convert('RGB').save('{small}', quality=80)\" 2>/dev/null"
          f" || convert {shlex.quote(path)} -resize 2000x2000 -quality 80 {small}",
          timeout_sec=120,
      )
      try:
        data, mime = await self.session.read_file(small), "image/jpeg"
      except taskbridge.TaskError:
        pass
      if len(data) > IMAGE_MAX_BYTES:
        return "error: image too large to show; crop it with a script first", []
    url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    return (
        f"showing {args['path']} ({len(data)} bytes) in the next message",
        [{"type": "image_url", "image_url": {"url": url}}],
    )
