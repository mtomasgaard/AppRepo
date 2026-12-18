"""An OpenAI-compatible chat-completions endpoint on 127.0.0.1 answering with the scripted policy.
FOR TESTS AND ``assistant-check --simulated-model`` ONLY - never started by the app.

It lets the REAL Copilot SDK and the REAL runtime run end to end here, where no language model is
reachable: the runtime is configured with a BYOK provider pointing at this server, so everything
except the model's choices is the real thing (the request the runtime builds, tool calls,
permissions, skills, streaming, events).

    python -m logatlas.assistant.simulated.server [--port 0] [--log requests.jsonl]

prints ``listening <port>`` and serves until killed. A user message containing ``#slow`` makes
every answer of that turn take ``SLOW_SECONDS`` (to test cancelling mid-turn).
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import policy

MODEL_ID = "scripted-stand-in"
SLOW_SECONDS = 6.0


class _Handler(BaseHTTPRequestHandler):
    server_version = "scripted-model/1"

    def log_message(self, *a):  # quiet
        pass

    def _json(self, code: int, obj) -> None:
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self.server.record({"GET": self.path})
        if self.path.rstrip("/").endswith("/models"):
            self._json(200, {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "scripted"}]})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(400, {"error": {"message": "bad json"}})
        self.server.record({"POST": self.path, "body": body,
                            "headers": {k: v for k, v in self.headers.items() if k.lower() != "authorization"}})
        if not self.path.rstrip("/").endswith("/chat/completions"):
            return self._json(404, {"error": {"message": f"only chat completions here, not {self.path}"}})
        msgs = body.get("messages") or []
        tools = [t.get("function", {}).get("name") for t in body.get("tools") or []]
        step = policy.next_step(msgs, tools)
        h = policy.parse(msgs, tools)
        if "#slow" in h.text:
            time.sleep(SLOW_SECONDS)
        calls = [{"id": f"call_{self.server.next_id()}", "type": "function",
                  "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                 for c in step.get("tool_calls") or []]
        text = step.get("content")
        created = int(time.time())
        usage = {"prompt_tokens": sum(len(json.dumps(m)) for m in msgs) // 4, "completion_tokens": len(text or "") // 4 + 1}
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        if not body.get("stream"):
            msg = {"role": "assistant", "content": text}
            if calls:
                msg["tool_calls"] = calls
            return self._json(200, {"id": "chatcmpl-scripted", "object": "chat.completion", "created": created,
                                    "model": body.get("model"), "usage": usage,
                                    "choices": [{"index": 0, "message": msg,
                                                 "finish_reason": "tool_calls" if calls else "stop"}]})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def chunk(delta, finish=None, extra=None):
            d = {"id": "chatcmpl-scripted", "object": "chat.completion.chunk", "created": created, "model": body.get("model"),
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}] if extra is None else []}
            if extra:
                d.update(extra)
            self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())
            self.wfile.flush()

        try:
            chunk({"role": "assistant"})
            if calls:
                for i, c in enumerate(calls):
                    chunk({"tool_calls": [{"index": i, "id": c["id"], "type": "function",
                                           "function": {"name": c["function"]["name"], "arguments": ""}}]})
                    chunk({"tool_calls": [{"index": i, "function": {"arguments": c["function"]["arguments"]}}]})
                chunk({}, "tool_calls")
            else:
                words = (text or "").split(" ")
                for i, w in enumerate(words):
                    chunk({"content": (" " if i else "") + w})
                chunk({}, "stop")
            chunk({}, extra={"usage": usage})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class ScriptedModelServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0, log: str | None = None):
        super().__init__(("127.0.0.1", port), _Handler)
        self.log_path = log
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._n = 0

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def next_id(self) -> int:
        with self._lock:
            self._n += 1
            return self._n

    def record(self, entry: dict) -> None:
        with self._lock:
            self.requests.append(entry)
            if self.log_path:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")

    def chat_requests(self) -> list[dict]:
        with self._lock:
            return [r["body"] for r in self.requests if "body" in r]


def start(port: int = 0, log: str | None = None) -> ScriptedModelServer:
    """Serve in a daemon thread (tests); ``server.shutdown()`` stops it."""
    srv = ScriptedModelServer(port, log)
    threading.Thread(target=srv.serve_forever, name="scripted-model", daemon=True).start()
    return srv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--log", default=None, help="append every request (JSON lines) to this file")
    a = ap.parse_args(argv)
    srv = ScriptedModelServer(a.port, a.log)
    print(f"listening {srv.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
