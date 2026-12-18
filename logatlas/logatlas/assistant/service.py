"""The assistant service: one per app (``Api``), created on first use.

* owns a background asyncio loop thread (started with the first message, never at app start);
* holds the conversation, the normalised event log, pending approvals / questions, cancel;
* runs every tool call (both backends): policy check, the handler in a worker thread through
  ``Api.call`` (so a state-changing endpoint takes the write lock exactly as for a click), result
  reduction and cap, the events the panel needs (activity, refresh, ui actions, charts...);
* is thread-safe against the UI polling while a tool runs: the panel's endpoints never wait on
  the project lock (``lock=False``) and never block for long.
"""

from __future__ import annotations

import asyncio
import atexit
import itertools
import json
import threading
import time
import traceback
from concurrent.futures import Future
from typing import Any

from . import config as cfg
from .events import EventLog
from .policy import CHANGE, Grants, session_allowed
from .reduce import to_text
from .tools import ToolContext, ToolError, catalogue
from .tools.base import Output

STATES = ("off", "unavailable", "idle", "starting", "running", "waiting", "error")
_CANCELLED = object()  # what a pending approval / question resolves to when its turn is cancelled


def _fingerprint(name: str, args: Any) -> str:
    """What exactly the user was asked about: the tool and its arguments."""
    return name + "\n" + json.dumps(args, sort_keys=True, default=str)


class _LoopThread:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self._ready = threading.Event()

    def ensure(self) -> asyncio.AbstractEventLoop:
        if self.loop is None:
            def run():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self.loop = loop
                self._ready.set()
                loop.run_forever()

            self.thread = threading.Thread(target=run, name="logatlas-assistant", daemon=True)
            self.thread.start()
            self._ready.wait()
        return self.loop

    def submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self.ensure())

    def stop(self) -> None:
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.loop.stop)
            if self.thread is not None:
                self.thread.join(timeout=5)
            self.loop = None


class AssistantService:
    def __init__(self, api, settings: cfg.Settings | None = None):
        self.api = api
        self.settings = settings or cfg.load()
        self.log = EventLog()
        self.grants = Grants()
        self.charts: dict[str, dict] = {}
        self.reports: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self._lock = threading.RLock()
        self._loop = _LoopThread()
        self.backend = None
        self.backend_error: dict | None = None
        self.state = "idle"
        self.turn: dict | None = None
        self.turn_future: Future | None = None
        self.pending: dict[str, dict] = {}
        # callId -> (fingerprint of the tool and arguments, the decision): the runtime asks for
        # permission and then runs the tool under the same call id. A decision is good for
        # exactly that call - same arguments, used once, forgotten when the turn ends - because
        # call ids come from the model's service and may repeat.
        self._decisions: dict[str, tuple[str, str]] = {}
        self._started: set[str] = set()  # callIds with a tool_start event
        self.models: list[dict] | None = None
        self._atexit = False

    # ================================================================ helpers
    def next_id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"

    def emit(self, type: str, **fields) -> dict:
        return self.log.emit(type, **fields)

    def _set_state(self, state: str) -> None:
        with self._lock:
            changed = state != self.state
            self.state = state
        if changed:
            st = self.backend_status()
            self.emit("status", state=state, backend=st["backend"], label=st["label"])

    # ======================================================= backend choice
    def resolve(self) -> dict:
        """Which backend the settings select here, and what is missing - without importing the
        SDK (``sdkprobe``). Kept for a second: the panel polls several times a second."""
        key = (self.settings.mode, self.settings.provider, self.settings.model, self.settings.runtime_path)
        hit = getattr(self, "_resolved", None)
        if hit is not None and hit[0] == key and time.monotonic() - hit[1] < 1.0:
            return hit[2]
        out = self._resolve_backend()
        self._resolved = (key, time.monotonic(), out)
        return out

    def _resolve_backend(self) -> dict:
        from . import sdkprobe

        s = self.settings
        out: dict[str, Any] = {"mode": s.mode, "backend": None, "missing": [], "sdkVersion": sdkprobe.sdk_version(),
                               "runtimeVersion": sdkprobe.runtime_version()}
        rt, where = sdkprobe.runtime_path(s.runtime_path)
        out["runtimePath"], out["runtimeLookedAt"] = rt, where
        if s.mode == "off":
            return out
        if s.mode == "simulated":
            out["backend"] = "simulated"
            return out
        missing = []
        if out["sdkVersion"] is None:
            missing.append('the Copilot SDK: pip install "logatlas[assistant]"')
        elif rt is None:
            missing.append(f"the Copilot runtime (looked at {where}): python -m logatlas assistant-check --download")
        auth = self.auth_configured()
        if not auth["configured"]:
            missing.append(auth["hint"])
        out["auth"] = auth
        if s.mode == "copilot" or not missing:
            out["backend"] = "copilot"
        out["missing"] = missing
        return out

    def auth_configured(self) -> dict:
        s = self.settings
        if s.provider == "byok":
            ok = bool(s.byok_base_url) and s.model is not None
            return {"configured": ok, "how": f"byok {s.byok_type} at {s.byok_base_url}",
                    "hint": "BYOK needs byokBaseUrl and model (and byokKeyEnv naming the key's variable)"}
        token, var = s.github_token()
        if token:
            return {"configured": True, "how": f"GitHub token from {var}", "hint": ""}
        if s.sources.get("provider") in ("env", "file", "panel"):
            return {"configured": True, "how": "the signed-in Copilot user (checked when the runtime starts)", "hint": ""}
        return {"configured": False, "how": None,
                "hint": "authentication: set LOGATLAS_ASSISTANT_PROVIDER=github to use your Copilot sign-in, or a "
                        "token in " + "/".join(s.token_env_names()) + ", or a company model endpoint (BYOK)"}

    def _make_backend(self):
        r = self.resolve()
        if r["backend"] == "simulated":
            from .backends.simulated import SimulatedBackend

            return SimulatedBackend(self)
        if r["backend"] == "copilot":
            from .backends.copilot_sdk import CopilotBackend

            return CopilotBackend(self, r)
        return None

    def backend_status(self) -> dict:
        b = self.backend
        if b is not None:
            return b.status()
        r = self.resolve()
        if r["backend"] == "simulated":
            return {"backend": "simulated", "label": "Simulated - no language model"}
        if r["backend"] == "copilot":
            return {"backend": "copilot", "label": "GitHub Copilot (not started)"}
        return {"backend": None, "label": "Assistant off" if r["mode"] == "off" else "Assistant not available"}

    def status(self) -> dict:
        r = self.resolve()
        st = self.backend_status()
        state = self.state
        if r["mode"] == "off":
            state = "off"
        elif r["backend"] is None:
            state = "unavailable"
        elif self.backend_error and state == "idle":
            state = "unavailable"
        with self._lock:
            pending = [{k: v for k, v in p.items() if k not in ("future", "loop")} for p in self.pending.values()]
        return {"state": state, **st, "mode": r["mode"], "missing": r["missing"] + (self.backend_error or {}).get("missing", []),
                "error": (self.backend_error or {}).get("message"), "sdkVersion": r["sdkVersion"],
                "runtimeVersion": r["runtimeVersion"], "runtimePath": r["runtimePath"], "auth": r.get("auth"),
                "transport": self.settings.transport, "model": self.settings.model, "web": self.settings.web,
                "turn": None if self.turn is None else {"turnId": self.turn["id"], "text": self.turn["text"]},
                "pending": pending, "seq": self.log.seq, "grants": self.grants.list(), "models": self.models,
                "loopStarted": self._loop.loop is not None}

    # ============================================================ panel API
    def send(self, text: str, context: dict | None = None) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Empty message.")
        r = self.resolve()
        if r["backend"] is None:
            raise ValueError("The assistant is not available: " + ("; ".join(r["missing"]) or "it is switched off"))
        with self._lock:
            if self.turn is not None:
                raise ValueError("The assistant is still answering; wait or cancel it first.")
            from .prompt import context_block

            turn = {"id": self.next_id("t"), "text": text, "ui": dict(context or {}), "cancelled": False,
                    "block": context_block(self.api, context)}
            self.turn = turn
        self.emit("turn_start", turnId=turn["id"], text=text, context=turn["block"])
        self._set_state("running")
        self.turn_future = self._loop.submit(self._run_turn(turn))
        if not self._atexit:
            atexit.register(self.shutdown)
            self._atexit = True
        return {"turnId": turn["id"], "seq": self.log.seq}

    def poll(self, after: int = 0, wait_ms: int = 0) -> dict:
        events, gap = self.log.since(int(after or 0), min(max(0, int(wait_ms or 0)), 1000) / 1000.0)
        st = self.status()
        return {"events": events, "seq": events[-1]["seq"] if events else max(int(after or 0), 0), "gap": gap,
                "state": st["state"], "label": st["label"], "backend": st["backend"], "pending": st["pending"]}

    def respond(self, id: str, decision: str | None = None, answer: str | None = None) -> dict:
        with self._lock:
            p = self.pending.get(id)
        if p is None:
            raise ValueError(f"Nothing is waiting for an answer with id {id!r} (answered, timed out or cancelled).")
        if p["kind"] == "approval":
            if decision not in ("once", "session", "deny"):
                raise ValueError("decision is 'once', 'session' or 'deny'.")
            value = "once" if decision == "session" and not p.get("sessionAllowed", True) else decision
        else:
            value = None if answer is None else str(answer)
        self._resolve(id, value)
        return {"ok": True, "id": id}

    def _resolve(self, id: str, value) -> None:
        with self._lock:
            p = self.pending.pop(id, None)
        if p is None:
            return
        fut, loop = p["future"], p["loop"]

        def setit():
            if not fut.done():
                fut.set_result(value)

        loop.call_soon_threadsafe(setit)

    def cancel(self) -> dict:
        with self._lock:
            turn = self.turn
            if turn is None:
                return {"cancelled": False}
            turn["cancelled"] = True
            ids = list(self.pending)
        for i in ids:
            self._resolve(i, _CANCELLED)
        if self.backend is not None:
            self._loop.submit(self.backend.cancel())
        return {"cancelled": True, "turnId": turn["id"]}

    def reset(self) -> dict:
        self.cancel()
        f = self.turn_future
        if f is not None:
            try:
                f.result(timeout=15)
            except Exception:  # noqa: BLE001 - the turn reports its own error
                pass
        if self.backend is not None:
            try:
                self._loop.submit(self.backend.reset()).result(timeout=30)
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            self.grants.clear()
            self.charts.clear()
            self.reports.clear()
            self._decisions.clear()
            self._started.clear()
        self.log.clear()
        self.emit("status", state=self.status()["state"], **{k: self.backend_status()[k] for k in ("backend", "label")})
        return {"reset": True, "seq": self.log.seq}

    def update_settings(self, patch: dict) -> dict:
        changed = cfg.apply_patch(self.settings, patch or {})
        self._resolved = None
        if {"mode", "model", "web"} & set(changed):  # the session is built with these: start afresh
            self.shutdown_backend()
        return {"changed": changed, "settings": self.settings.public(), "status": self.status()}

    def list_models(self) -> list[dict]:
        self._ensure_backend_sync()
        self.models = self._loop.submit(self.backend.list_models()).result(timeout=60)
        return self.models

    def shutdown_backend(self) -> None:
        if self.turn is not None:
            self.cancel()
            f = self.turn_future
            if f is not None:
                try:
                    f.result(timeout=15)
                except Exception:  # noqa: BLE001 - the turn reports its own error
                    pass
        b, self.backend = self.backend, None
        self.backend_error = None
        if b is not None and self._loop.loop is not None:
            try:
                self._loop.submit(b.stop()).result(timeout=20)
            except Exception:  # noqa: BLE001
                pass
        self.state = "idle"

    def shutdown(self) -> None:
        """Stop the backend (the runtime process) and the loop thread. Idempotent."""
        self.shutdown_backend()
        self._loop.stop()

    # ====================================================== the turn itself
    def _ensure_backend_sync(self) -> None:
        if self.backend is None:
            self._loop.submit(self._ensure_backend()).result(timeout=120)

    async def _ensure_backend(self) -> None:
        from .backends import BackendUnavailable

        if self.backend is not None:
            return
        b = self._make_backend()
        if b is None:
            raise BackendUnavailable("The assistant is not available.", self.resolve()["missing"])
        self._set_state("starting")
        try:
            await b.start()
        except BackendUnavailable as exc:
            self.backend_error = {"message": str(exc), "missing": exc.missing}
            raise
        self.backend = b
        self.backend_error = None

    async def _run_turn(self, turn: dict) -> None:
        from .backends import BackendUnavailable

        status = "done"
        try:
            await self._ensure_backend()
            self._set_state("running")
            await asyncio.wait_for(self.backend.run_turn(turn), self.settings.turn_timeout)
            if turn["cancelled"]:
                status = "cancelled"
        except asyncio.TimeoutError:
            status = "timeout"
            self.emit("error", turnId=turn["id"], kind="timeout",
                      message=f"No answer within {self.settings.turn_timeout:.0f} s; the turn was stopped.")
            if self.backend is not None:
                await self.backend.cancel()
        except BackendUnavailable as exc:
            status = "error"
            self.emit("error", turnId=turn["id"], kind="unavailable", message=str(exc), missing=exc.missing)
        except asyncio.CancelledError:
            status = "cancelled"
        except Exception as exc:  # noqa: BLE001 - reported to the panel, never raised into the app
            status = "cancelled" if turn["cancelled"] else "error"
            if status == "error":
                self.emit("error", turnId=turn["id"], kind="internal", message=f"{type(exc).__name__}: {exc}",
                          trace=traceback.format_exc()[-4000:])
        finally:
            with self._lock:
                for pid in [k for k, p in self.pending.items() if p.get("turnId") == turn["id"]]:
                    self._resolve(pid, _CANCELLED)
                self._decisions.clear()  # an approval never outlives its turn
                self._started.clear()
                self.turn = None
            self.emit("turn_end", turnId=turn["id"], status=status)
            self._set_state("unavailable" if self.backend_error else "idle")

    # ======================================================== tool execution
    def ctx(self, turn: dict, call_id: str) -> ToolContext:
        return ToolContext(api=self.api, settings=self.settings, ui=turn.get("ui") or {}, emit=self.emit,
                           turn_id=turn["id"], call_id=call_id, service=self)

    def _start_event(self, turn, spec_name, args, call_id, kind) -> None:
        with self._lock:
            if call_id in self._started:
                return
            self._started.add(call_id)
        self.emit("tool_start", turnId=turn["id"], callId=call_id, tool=spec_name, args=args, kind=kind)

    def tool_kind(self, name: str, args: dict) -> str:
        spec = catalogue().get(name)
        return spec.kind if spec else "read"

    async def authorize(self, turn: dict, name: str, args: dict, call_id: str) -> str:
        """The user's decision on a change: 'granted' (an earlier 'for this conversation'),
        'once', 'session', 'deny', 'timeout' or 'cancelled'. Asked once per call id."""
        hit = self._decided(call_id, name, args)
        if hit is not None:
            return hit
        spec = catalogue().get(name)
        if spec is None or spec.kind != CHANGE:
            return "granted"
        ctx = self.ctx(turn, call_id)
        try:
            sentence = await asyncio.to_thread(spec.sentence, ctx, args) if spec.sentence else f"Run {name}."
        except ToolError as exc:
            sentence = f"Run {name} ({exc})."
        except Exception as exc:  # noqa: BLE001 - never lose the approval because the sentence failed
            sentence = f"Run {name} (the description failed: {exc})."
        return await self.ask_approval(turn, name, args, call_id, sentence, spec.key_for(args), spec.kind)

    async def ask_approval(self, turn: dict, name: str, args: dict, call_id: str, sentence: str, key: str,
                           kind: str = CHANGE) -> str:
        """Ask the user (or use a grant 'for this conversation'); emits the approval events and,
        when not approved, the call's tool_end 'denied'."""
        hit = self._decided(call_id, name, args)
        if hit is not None:
            return hit
        self._start_event(turn, name, args, call_id, kind)
        may_grant = session_allowed(key)
        if may_grant and self.grants.has(key):
            decision = "granted"
        elif turn.get("cancelled"):
            decision = "cancelled"
        else:
            aid = self.next_id("a")
            loop = asyncio.get_running_loop()
            fut = loop.create_future()
            req = {"kind": "approval", "id": aid, "approvalId": aid, "turnId": turn["id"], "callId": call_id, "tool": name,
                   "args": args, "sentence": sentence, "grantKey": key, "sessionAllowed": may_grant,
                   "future": fut, "loop": loop, "expiresIn": self.settings.approval_timeout}
            with self._lock:
                self.pending[aid] = req
            self.emit("approval_request", turnId=turn["id"], approvalId=aid, callId=call_id, tool=name, args=args,
                      sentence=sentence, grantKey=key, sessionAllowed=may_grant,
                      timeout=self.settings.approval_timeout)
            self._set_state("waiting")
            try:
                decision = await asyncio.wait_for(fut, self.settings.approval_timeout)
            except asyncio.TimeoutError:
                decision = "timeout"
                with self._lock:
                    self.pending.pop(aid, None)
            if decision is _CANCELLED:
                decision = "cancelled"
            self.emit("approval_result", approvalId=aid, decision=decision)
            if decision == "session" and may_grant:
                self.grants.add(key)
            self._set_state("running")
        with self._lock:
            self._decisions[call_id] = (_fingerprint(name, args), decision)
        if not self.approved(decision):
            why = {"deny": "The user declined", "timeout": "No answer from the user (treated as declined)",
                   "cancelled": "The turn was cancelled"}.get(decision, "Not approved")
            self.emit("tool_end", turnId=turn["id"], callId=call_id, tool=name, status="denied", summary=why,
                      sent=f"{why}: nothing was changed.", bytes=len(f"{why}: nothing was changed."), truncated=False,
                      ms=0)
        return decision

    def _decided(self, call_id: str, name: str, args: Any) -> str | None:
        """The decision already taken for this very call (same id, same tool, same arguments)."""
        with self._lock:
            hit = self._decisions.get(call_id)
        return hit[1] if hit is not None and hit[0] == _fingerprint(name, args) else None

    @staticmethod
    def approved(decision: str) -> bool:
        return decision in ("granted", "once", "session")

    async def execute_tool(self, turn: dict, name: str, args: Any, call_id: str) -> tuple[str, str]:
        """Run one tool call. Returns (status 'ok' | 'error' | 'denied', the text for the model)."""
        args = args if isinstance(args, dict) else {}
        spec = catalogue().get(name)
        if spec is None:
            self._start_event(turn, name, args, call_id, "read")
            text = f"Unknown tool {name!r}."
            self.emit("tool_end", turnId=turn["id"], callId=call_id, tool=name, status="error", summary=text,
                      sent=text, bytes=len(text), truncated=False, ms=0)
            return "error", text
        if spec.kind == CHANGE:
            decision = await self.authorize(turn, name, args, call_id)  # also when the runtime already asked
            with self._lock:
                self._decisions.pop(call_id, None)  # used: the same id never runs a second change
            if not self.approved(decision):
                sent = "The user declined: nothing was changed." if decision == "deny" else \
                    f"Not approved ({decision}): nothing was changed."
                return "denied", sent
        self._start_event(turn, name, args, call_id, spec.kind)
        t0 = time.perf_counter()
        ctx = self.ctx(turn, call_id)
        status = "ok"
        gen0 = self.api.generation
        try:
            out = await asyncio.to_thread(spec.handler, ctx, args)
            if not isinstance(out, Output):
                out = Output(out, name)
            text, info = to_text(out.result, self.settings.result_bytes, self.settings.table_rows)
            summary = out.summary
        except ToolError as exc:
            status, text, summary, info = "error", f"Error: {exc}", str(exc), {"bytes": 0, "truncated": False}
        except Exception as exc:  # noqa: BLE001 - a tool bug is the model's information, not a crash
            status = "error"
            text = f"Internal error in tool {name}: {type(exc).__name__}: {exc}"
            summary, info = text, {"bytes": 0, "truncated": False}
            self.emit("error", turnId=turn["id"], kind="tool", message=text, trace=traceback.format_exc()[-4000:])
        ms = round((time.perf_counter() - t0) * 1000, 1)
        self.emit("tool_end", turnId=turn["id"], callId=call_id, tool=name, status=status, summary=summary, sent=text,
                  bytes=len(text.encode()), truncated=bool(info.get("truncated")), ms=ms)
        if status == "ok" and spec.kind == CHANGE:
            scopes = spec.refresh(args) if spec.refresh else []
            self.emit("refresh", turnId=turn["id"], callId=call_id, scopes=scopes, generation=self.api.generation,
                      changedGeneration=self.api.generation != gen0, method=args.get("method") or name)
        return status, text

    # ============================================================ questions
    async def ask_question(self, turn: dict, question: str, choices: list | None = None,
                           allow_freeform: bool = True) -> str | None:
        qid = self.next_id("q")
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        req = {"kind": "question", "id": qid, "questionId": qid, "turnId": turn["id"], "question": question,
               "choices": list(choices or []), "allowFreeform": allow_freeform, "future": fut, "loop": loop}
        with self._lock:
            self.pending[qid] = req
        self.emit("question", turnId=turn["id"], questionId=qid, question=question, choices=list(choices or []),
                  allowFreeform=allow_freeform)
        self._set_state("waiting")
        try:
            answer = await asyncio.wait_for(fut, self.settings.approval_timeout)
        except asyncio.TimeoutError:
            answer = None
            with self._lock:
                self.pending.pop(qid, None)
        if answer is _CANCELLED:
            answer = None
        self.emit("question_answer", questionId=qid, answer=answer)
        self._set_state("running")
        return answer

    def ask_blocking(self, ctx: ToolContext, question: str, choices: list, allow_freeform: bool) -> str | None:
        """From a tool handler's worker thread (the simulated ``ask_user``)."""
        turn = self.turn or {"id": ctx.turn_id}
        return asyncio.run_coroutine_threadsafe(self.ask_question(turn, question, choices, allow_freeform),
                                                self._loop.ensure()).result()

