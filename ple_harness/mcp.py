"""Task MCP servers exposed to the model (directly, or via find/call)."""

from __future__ import annotations

import json
import re
from typing import Any

import taskbridge

DIRECT_MCP_CHARS = 40000
MAX_TOOLS = 120


class Server(taskbridge.MCPClient):

  def __init__(self, session, spec):
    super().__init__(session, spec["url"], client="ple-agent-harness")
    self.name = spec["name"]
    self.tools: list[dict[str, Any]] = []

  async def start(self):
    await self.initialize()
    self.tools = await self.list_tools()

  async def call(self, name, arguments, limit=24000) -> str:
    result = await self.call_tool(name, arguments)
    parts = []
    for item in result.get("content") or []:
      kind = item.get("type") if isinstance(item, dict) else None
      if kind == "text":
        parts.append(str(item.get("text", "")))
      elif kind in ("resource", "resource_link"):
        parts.append(json.dumps(item)[:limit])
      else:
        parts.append(f"[{kind or 'unknown'} content not shown]")
    if not parts and result.get("structuredContent") is not None:
      parts.append(json.dumps(result["structuredContent"]))
    text = "\n".join(parts) or "(no content)"
    return f"error: {text}" if result.get("isError") else text


class Registry:
  """All MCP tools of a task, keyed by `<server>__<tool>`."""

  def __init__(self, session: taskbridge.Session):
    self.session = session
    self.tools: dict[str, tuple[Server, dict[str, Any]]] = {}
    self.direct = False

  async def connect(self) -> str:
    """Connects every server; returns a system-prompt section (or "")."""
    for spec in self.session.mcp_servers:
      server = Server(self.session, spec)
      try:
        await server.start()
      except (taskbridge.TaskError, RuntimeError, ValueError) as exc:
        await self.session.log(f"MCP {server.name} unavailable: {exc}")
        continue
      for t in server.tools:
        name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{t['name']}")[:64]
        while name in self.tools:
          name = name[:60] + "_x"
        self.tools[name] = (server, t)
      await self.session.log(f"MCP {server.name}: {len(server.tools)} tools")
    if not self.tools:
      return ""
    functions = self.functions()
    self.direct = (
        len(json.dumps(functions)) <= DIRECT_MCP_CHARS
        and len(functions) <= MAX_TOOLS
    )
    if self.direct:
      return (
          "\n\nThe task also provides app tools (functions named"
          " <server>__<tool>). Actions the task asks for in those apps are"
          " graded: perform them and read back to confirm."
      )
    by_server: dict[str, list[str]] = {}
    for name, (s, _) in self.tools.items():
      by_server.setdefault(s.name, []).append(name)
    catalog = "\n".join(f"{s}: {', '.join(n)}" for s, n in by_server.items())
    return (
        "\n\nThe task also provides app tools, listed by server below. Call"
        " mcp_find to see a tool's parameters, then mcp_call to run it."
        " Actions the task asks for in those apps are graded: perform them"
        f" and read back to confirm.\n{catalog[:20000]}"
    )

  def functions(self) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": (t.get("description") or t["name"])[:1024],
                "parameters": {
                    k: v for k, v in (t.get("inputSchema") or {}).items()
                    if k != "$schema"
                } or {"type": "object", "properties": {}},
            },
        }
        for name, (_, t) in self.tools.items()
    ]

  def find(self, query: str, limit_chars=24000) -> str:
    words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

    def score(item):
      name, (_, t) = item
      text = f"{name} {t.get('description') or ''}".lower()
      return (query == name) * 100 + sum(w in name.lower() for w in words) * 3 + sum(
          w in text for w in words
      )

    best = [i for i in sorted(self.tools.items(), key=score, reverse=True)[:8] if score(i) > 0]
    if not best:
      return f"no app tool matches {query!r}"
    found = [
        f"{n}: {(t.get('description') or '')[:400]}\nparameters: {json.dumps(t.get('inputSchema') or {})}"
        for n, (_, t) in best
    ]
    while len(found) > 1 and len("\n\n".join(found)) > limit_chars:
      found.pop()
    return "\n\n".join(found)

  async def call(self, name: str, arguments: dict[str, Any]) -> str:
    if name not in self.tools:
      return f"error: no app tool named {name}; use mcp_find"
    server, t = self.tools[name]
    try:
      return await server.call(t["name"], arguments)
    except (taskbridge.TaskError, taskbridge.MCPError, RuntimeError, ValueError) as exc:
      return f"error: {type(exc).__name__}: {exc}"
