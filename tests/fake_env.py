"""Local stand-ins for the evaluator, the task container, the model and MCP.

FakeEvaluator speaks the competition protocol (docs/protocol.md) over a real
WebSocket and executes exec/read_file/write_file against a local directory
(the "task container"); http requests go to an in-process MCP app. The model
is a real HTTP server implementing POST /v1/chat/completions, driven by a
scripted policy, so the openai SDK path is exercised end to end.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import websockets


def free_port() -> int:
  s = socket.socket()
  s.bind(("127.0.0.1", 0))
  port = s.getsockname()[1]
  s.close()
  return port


# --------------------------------------------------------------- model server
def reply(content=None, calls=None, finish=None, prompt_tokens=1000, completion_tokens=50):
  msg = {"role": "assistant", "content": content}
  if calls:
    msg["tool_calls"] = [
        {"id": f"call_{n}_{name}", "type": "function",
         "function": {"name": name, "arguments": json.dumps(args)}}
        for n, (name, args) in enumerate(calls)
    ]
  return {
      "id": "chatcmpl-test", "object": "chat.completion", "created": 0, "model": "test",
      "choices": [{"index": 0, "message": msg,
                   "finish_reason": finish or ("tool_calls" if calls else "stop")}],
      "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "prompt_tokens_details": {"cached_tokens": prompt_tokens // 2}},
  }


class ModelServer:
  """Threaded HTTP server; `policy(request_dict) -> (status, body_dict)`."""

  def __init__(self, policy):
    self.policy, self.requests = policy, []
    outer = self

    class Handler(BaseHTTPRequestHandler):
      def log_message(self, *a):
        pass

      def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n))
        outer.requests.append(req)
        status, body = outer.policy(req)
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    self.port = free_port()
    self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
    self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

  def __enter__(self):
    self.thread.start()
    return self

  def __exit__(self, *exc):
    self.httpd.shutdown()

  @property
  def base_url(self):
    return f"http://127.0.0.1:{self.port}/v1"


# ------------------------------------------------------------------- MCP app
class FakeMCP:
  """A tiny document-store app speaking Streamable-HTTP MCP JSON-RPC."""

  TOOLS = [
      {"name": "file_document", "description": "File a document into a folder of the document store.",
       "inputSchema": {"type": "object", "properties": {"folder": {"type": "string"}, "name": {"type": "string"},
                                                         "source_path": {"type": "string"}},
                       "required": ["folder", "name", "source_path"]}},
      {"name": "list_folder", "description": "List documents in a folder.",
       "inputSchema": {"type": "object", "properties": {"folder": {"type": "string"}}, "required": ["folder"]}},
  ]

  def __init__(self):
    self.store, self.calls = {}, []

  def handle(self, body: bytes) -> tuple[int, dict, bytes]:
    msg = json.loads(body)
    if "id" not in msg:
      return 202, {}, b""
    method, params = msg["method"], msg.get("params") or {}
    if method == "initialize":
      result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                "serverInfo": {"name": "docstore", "version": "1"}}
    elif method == "tools/list":
      result = {"tools": self.TOOLS}
    elif method == "tools/call":
      self.calls.append(params)
      a = params.get("arguments") or {}
      if params["name"] == "file_document":
        self.store.setdefault(a["folder"], []).append(a["name"])
        result = {"content": [{"type": "text", "text": f"filed {a['name']} in {a['folder']}"}]}
      else:
        result = {"content": [{"type": "text", "text": json.dumps(self.store.get(a.get("folder"), []))}]}
    else:
      return 200, {}, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "no"}}).encode()
    # answer as SSE, like many real servers
    data = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
    return 200, {"content-type": "text/event-stream", "mcp-session-id": "sess-1"}, f"event: message\ndata: {data}\n\n".encode()


# ----------------------------------------------------------------- evaluator
class FakeEvaluator:
  """Drives one task over the protocol against a local workdir."""

  def __init__(self, workdir, instruction, timeout_sec=600, mcp=None, cancel_after=None):
    self.workdir, self.instruction, self.timeout = workdir, instruction, timeout_sec
    self.mcp, self.cancel_after = mcp, cancel_after
    self.logs, self.usage, self.requests, self.done, self.error = [], [], [], None, None
    self.malformed = 0

  def task(self):
    t = {"type": "task", "protocol": 1, "session": "test", "instruction": self.instruction,
         "workdir": self.workdir,
         "limits": {"agent_timeout_sec": self.timeout, "exec_timeout_sec": 600,
                    "max_output_bytes": 100000, "max_write_bytes": 10000000},
         "mcp_servers": []}
    if self.mcp:
      t["mcp_servers"] = [{"name": "docstore", "url": "http://127.0.0.1:8000/mcp/", "transport": "streamable-http"}]
    return t

  def _path(self, p):
    return p if p.startswith("/") else os.path.join(self.workdir, p)

  async def _exec(self, req):
    t = min(int(req.get("timeout_sec", 120)), 600)
    proc = await asyncio.create_subprocess_exec(
        "bash", "-c", req["command"], cwd=self.workdir,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
      out, _ = await asyncio.wait_for(proc.communicate(), t)
      return {"exit_code": proc.returncode, "output": out.decode("utf-8", "replace")[-100000:],
              "truncated": False, "timed_out": False}
    except asyncio.TimeoutError:
      proc.kill()
      return {"exit_code": 124, "output": "", "truncated": False, "timed_out": True}

  async def handle(self, req):
    kind = req.get("type")
    if kind == "exec":
      return await self._exec(req)
    if kind == "read_file":
      p = self._path(req["path"])
      try:
        data = open(p, "rb").read()
      except OSError as exc:
        return {"ok": False, "error": str(exc)}
      return {"ok": True, "content_b64": base64.b64encode(data).decode(), "size": len(data), "truncated": False}
    if kind == "write_file":
      p = self._path(req["path"])
      os.makedirs(os.path.dirname(p), exist_ok=True)
      with open(p, "ab" if req.get("append") else "wb") as fh:
        fh.write(base64.b64decode(req["content_b64"]))
      return {"ok": True, "size": os.path.getsize(p)}
    if kind == "http":
      if not self.mcp:
        return {"ok": False, "error": "no MCP servers"}
      status, headers, body = self.mcp.handle(base64.b64decode(req.get("body_b64") or ""))
      return {"ok": True, "status": status, "headers": headers, "body_b64": base64.b64encode(body).decode(),
              "truncated": False}
    self.malformed += 1
    return {"ok": False, "error": f"unknown type {kind}"}

  async def run(self, port, overall_timeout=120):
    async with websockets.connect(f"ws://127.0.0.1:{port}", max_size=16 << 20) as ws:
      await ws.send(json.dumps(self.task()))
      canceller = None
      if self.cancel_after is not None:
        async def cancel():
          await asyncio.sleep(self.cancel_after)
          self.cancel_sent = asyncio.get_running_loop().time()
          await ws.send(json.dumps({"type": "cancel", "reason": "timeout"}))
        canceller = asyncio.create_task(cancel())
      pending = set()

      async def answer(req):
        res = await self.handle(req)
        await ws.send(json.dumps({"type": "result", "id": req["id"], **res}))

      try:
        async with asyncio.timeout(overall_timeout):
          async for frame in ws:
            msg = json.loads(frame)
            t = msg.get("type")
            if t == "log":
              self.logs.append(msg["text"])
            elif t == "usage":
              self.usage.append(msg)
            elif t == "done":
              self.done = msg
              self.done_at = asyncio.get_running_loop().time()
              break
            elif t == "error":
              self.error = msg
              break
            else:
              self.requests.append(msg)
              task = asyncio.create_task(answer(msg))
              pending.add(task)
              task.add_done_callback(pending.discard)
      finally:
        if canceller:
          canceller.cancel()
        for p in pending:
          p.cancel()
    return self
