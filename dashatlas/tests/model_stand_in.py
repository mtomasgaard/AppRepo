"""An OpenAI-compatible chat endpoint on 127.0.0.1 that answers from a fixed script. FOR TESTS ONLY, never started by the app.

With it the real Copilot SDK and the real runtime run end to end without a language model: the runtime is given this address as a
company endpoint, so everything but the model's choices is the real thing. The script: a heading and a `find` at once, then the first
candidate and a wrong palette, then the right palette and `validate`, then an answer. `#fail` in the request answers with an error,
`#slow` waits. csharp/DashAtlas.Tests/ModelStandIn.cs is the same in C#.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def next_step(messages: list[dict]) -> tuple[list[tuple[str, dict]], str]:
    """(tool calls, answer) after these messages"""
    last = max(i for i, m in enumerate(messages) if m["role"] == "user")
    results = [m["content"] for m in messages[last:] if m["role"] == "tool"]
    if not results:
        return [("add_heading", {"text": "Field review"}), ("find", {"need": "oil rate per well over time"})], ""
    if len(results) == 2:
        found = next(json.loads(r) for r in results if "2_template" in r)
        first = (found["1_reuse"] or found["2_template"])[0]["call"]
        return [(first["op"], first["args"]), ("set_theme", {"palette": "nope"})], ""
    if len(results) == 4:
        return [("set_theme", {"palette": "jewel"}), ("validate", {})], ""
    return [], f"Done after {len(results)} calls; {sum(1 for r in results if json.loads(r).get('error'))} refused."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code: int, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._json(200, {"object": "list", "data": [{"id": "stand-in", "object": "model", "owned_by": "tests"}]})

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append({"body": body, "key": self.headers.get("Authorization")})
        asked = [m["content"] for m in body["messages"] if m["role"] == "user"][-1]
        if "#fail" in str(asked):
            return self._json(400, {"error": {"message": "the stand-in was told to fail", "type": "invalid_request_error"}})
        if "#slow" in str(asked):
            time.sleep(6)
        calls, text = next_step(body["messages"])
        self.server.n += 1
        tool_calls = [{"index": i, "id": f"call_{self.server.n}_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
        delta = {"role": "assistant", "content": text or None, **({"tool_calls": tool_calls} if calls else {})}
        head = {"id": "x", "created": int(time.time()), "model": body.get("model")}
        end, usage = "tool_calls" if calls else "stop", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if not body.get("stream"):
            return self._json(200, {**head, "object": "chat.completion", "usage": usage, "choices": [{"index": 0, "message": delta, "finish_reason": end}]})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for part in ({"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}, {"choices": [{"index": 0, "delta": {}, "finish_reason": end}]}, {"choices": [], "usage": usage}):
                self.wfile.write(f"data: {json.dumps({**head, 'object': 'chat.completion.chunk', **part})}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # a caller that gave up on "#slow" has closed its end


def start() -> ThreadingHTTPServer:
    srv = Server(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    srv.requests, srv.n, srv.url = [], 0, f"http://127.0.0.1:{srv.server_address[1]}/v1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
