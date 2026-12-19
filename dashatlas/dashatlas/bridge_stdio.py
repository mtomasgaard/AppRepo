"""Newline-delimited JSON bridge over stdin/stdout - no sockets involved.

Used by the end-to-end tests (a headless browser loads ``web/index.html`` from
``file://`` and forwards calls to this process) and handy for scripting::

    $ python -m dashatlas --stdio
    {"id": 1, "method": "app_info", "params": {}}
    {"id":1,"ok":true,"ms":0.4,"result":{...}}

One request per line; one response per line, carrying the request ``id``.
Read-only requests are answered concurrently, so their responses may arrive
out of order. A state-changing request (open a project, load a grid, edit
exclusions...) waits for everything before it and is finished before anything
after it starts - so a script can pipe ``open_sample`` followed by queries.
"""

from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, wait

from .api import Api, is_mutating, warm_up


def serve(api: Api | None = None, stdin=None, stdout=None) -> None:
    api = api or Api()
    stdin = stdin or sys.stdin
    out = stdout or sys.stdout
    # Anything endpoint code prints must not corrupt the protocol stream.
    if stdout is None:
        sys.stdout = sys.stderr
    warm_up()
    write_lock = threading.Lock()

    def respond(req_id, envelope: str) -> None:
        # envelope is a JSON object string; splice the id in without re-parsing it
        line = f'{{"id":{json.dumps(req_id)},{envelope[1:]}\n'
        with write_lock:
            out.write(line)
            out.flush()

    def handle(line: str) -> None:
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            params = req.get("params")
            params_json = params if isinstance(params, str) else json.dumps(params or {})
            respond(req_id, api.call(req["method"], params_json))
        except Exception as exc:  # malformed request line
            respond(
                req_id,
                json.dumps({"ok": False, "error": {"kind": "protocol", "message": str(exc), "trace": None}}),
            )

    def mutating(line: str) -> bool:
        try:
            return is_mutating(json.loads(line).get("method", ""))
        except (ValueError, AttributeError):
            return False

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="dashatlas") as pool:
        pending: list = []
        for raw in stdin:
            raw = raw.strip()
            if not raw:
                continue
            if mutating(raw):
                wait(pending)
                pending.clear()
                handle(raw)
            else:
                pending = [f for f in pending if not f.done()]
                pending.append(pool.submit(handle, raw))
