"""The GitHub Copilot SDK backend. THE ONLY MODULE THAT IMPORTS ``copilot`` (SDK
``microsoft-copilot-sdk`` 2.0.x): the next rename of the SDK costs this file.

How the session is set up (``docs/assistant.md`` explains each choice):

* ``CopilotClient(mode="empty")``: nothing of the coding agent is switched on; the runtime gets
  its own folder (``<cache>/assistant/copilot-home``), never ``~/.copilot``; telemetry off;
* transport: a spawned child process over stdio (default; a runtime crash cannot take the app
  down), or in-process (FFI) as a setting. Never TCP: no port;
* ``system_message`` mode "replace" (our system message and nothing else), our tools as custom
  tools, plus only the runtime's built-in ``skill`` and ``ask_user`` (and ``web_fetch`` when the web
  setting is on) - no shell, no file tools;
* read / view tools ``skip_permission=True``; change tools raise the runtime's permission request,
  answered by the USER through the panel (``service.authorize``), and checked again when the tool
  runs;
* the model: GitHub Copilot (a token or the signed-in user) or a company endpoint (BYOK).
"""

from __future__ import annotations

import asyncio
import os

from . import Backend, BackendUnavailable
from ..policy import CHANGE
from ..prompt import system_message
from ..skills import SKILLS_DIR
from ..tools import catalogue

BUILTIN = ["builtin:skill", "builtin:ask_user"]
WEB = ["builtin:web_fetch"]


def model_row(m) -> dict:
    """One model of the service's listing with what choosing one needs (docs/assistant.md,
    decision D5): can it call tools, how large is its context window, what does a request cost
    relative to the others (``multiplier``), and has the organisation enabled it (``policy``:
    'enabled' | 'disabled' | 'unconfigured'). Missing facts are None."""
    cap = getattr(m, "capabilities", None)
    sup, lim = getattr(cap, "supports", None), getattr(cap, "limits", None)
    state = getattr(getattr(m, "policy", None), "state", None)
    return {"id": getattr(m, "id", None), "name": getattr(m, "name", None) or getattr(m, "id", None),
            "toolCalls": getattr(sup, "tool_calls", None), "vision": getattr(sup, "vision", None),
            "reasoningEffort": getattr(sup, "reasoning_effort", None),
            "contextWindow": getattr(lim, "max_context_window_tokens", None),
            "maxPrompt": getattr(lim, "max_prompt_tokens", None),
            "maxOutput": getattr(lim, "max_output_tokens", None),
            "multiplier": getattr(getattr(m, "billing", None), "multiplier", None),
            "policy": getattr(state, "value", state)}


class CopilotBackend(Backend):
    name = "copilot"

    def __init__(self, service, resolved: dict):
        super().__init__(service)
        self.resolved = resolved
        self.client = None
        self.session = None
        self.turn: dict | None = None
        self._done: asyncio.Event | None = None
        self._unsub = None
        self.auth: dict | None = None
        self.sdk_version = resolved.get("sdkVersion")
        self.last_error: str | None = None
        self._builtin_calls: dict[str, str] = {}

    # ------------------------------------------------------------------ label
    @property
    def label(self) -> str:  # type: ignore[override]
        s = self.service.settings
        model = s.model or "default model"
        if s.provider == "byok":
            return f"Company model endpoint ({s.byok_type}, {model})"
        return f"GitHub Copilot ({model})"

    def status(self) -> dict:
        s = self.service.settings
        return {"backend": self.name, "label": self.label, "simulated": False, "transport": s.transport,
                "auth": self.auth, "sessionId": getattr(self.session, "session_id", None),
                "lastError": self.last_error}

    # ------------------------------------------------------------------ start
    async def start(self) -> None:
        try:
            from copilot import CopilotClient, RuntimeConnection
        except ImportError as exc:
            raise BackendUnavailable(f"The Copilot SDK does not import: {exc}",
                                     ['pip install "logatlas[assistant]"']) from exc
        s = self.service.settings
        home = s.home_dir()
        home.mkdir(parents=True, exist_ok=True)
        rt = self.resolved.get("runtimePath")
        if rt is None:
            raise BackendUnavailable("The Copilot runtime is not on this machine.",
                                     [f"looked at {self.resolved.get('runtimeLookedAt')}: run "
                                      "python -m logatlas assistant-check --download (or set LOGATLAS_ASSISTANT_RUNTIME)"])
        # never download 250 MB behind the user's back; telemetry of the runtime off
        os.environ["COPILOT_SKIP_CLI_DOWNLOAD"] = "1"
        os.environ.setdefault("COPILOT_TELEMETRY_DISABLED", "true")
        if s.transport == "inprocess":
            conn = RuntimeConnection.for_inprocess(base_directory=str(home))
        else:
            # the runtime gets the app's environment WITHOUT the GitHub token variables: the token
            # the settings chose goes to it explicitly (github["token"] below), so a GH_TOKEN /
            # GITHUB_TOKEN set for git or CI is never picked up by the runtime on its own
            from ..config import RUNTIME_TOKEN_VARS

            env = {k: v for k, v in os.environ.items() if k not in RUNTIME_TOKEN_VARS}
            env.update(COPILOT_TELEMETRY_DISABLED="true", COPILOT_SKIP_CLI_DOWNLOAD="1")
            conn = RuntimeConnection.for_spawned_stdio(path=rt, env=env, working_directory=str(home),
                                                       base_directory=str(home))
        github: dict = {}
        if s.provider == "github":
            token, var = s.github_token()
            if token:
                github["token"] = token
        else:
            github["use_logged_in_user"] = False
        self.client = CopilotClient(mode="empty", runtime=conn, github=github or None)
        try:
            await self.client.start()
        except Exception as exc:  # noqa: BLE001 - reported with what to do
            self.client = None
            raise BackendUnavailable(f"The Copilot runtime did not start: {type(exc).__name__}: {exc}",
                                     ["run python -m logatlas assistant-check for details"]) from exc
        if s.provider == "github":
            try:
                a = await self.client.get_auth_status()
                self.auth = {"authenticated": a.is_authenticated, "type": a.auth_type, "host": a.host,
                             "login": a.login, "message": a.status_message}
            except Exception as exc:  # noqa: BLE001
                self.auth = {"authenticated": None, "message": f"{type(exc).__name__}: {exc}"}
            if self.auth.get("authenticated") is False:
                await self.stop()
                raise BackendUnavailable("Not signed in to GitHub Copilot: " + (self.auth.get("message") or ""),
                                         ["sign in (GitHub Copilot CLI / editor sign-in on this machine) or set a token "
                                          "in " + "/".join(s.token_env_names())])
        else:
            self.auth = {"authenticated": None, "type": "byok", "host": s.byok_base_url}

    # ---------------------------------------------------------------- session
    def _tools(self):
        from copilot.tools import Tool

        out = []
        for spec in catalogue().values():
            if spec.sdk_builtin:
                continue
            out.append(Tool(name=spec.name, description=spec.description, parameters=spec.parameters,
                            handler=self._handler(spec.name), skip_permission=spec.kind != CHANGE))
        return out

    def _handler(self, name: str):
        from copilot.tools import ToolResult

        async def run(inv):
            turn = self.turn or {"id": "?", "ui": {}, "cancelled": False}
            status, text = await self.service.execute_tool(turn, name, inv.arguments, inv.tool_call_id)
            kind = {"ok": "success", "error": "failure", "denied": "denied"}[status]
            return ToolResult(text_result_for_llm=text, result_type=kind, session_log=f"{name}: {status}")

        return run

    def _session_options(self) -> dict:
        s = self.service.settings
        opts: dict = {
            "system_message": {"mode": "replace", "content": system_message()},
            "tools": {"definitions": self._tools(), "available_tools": ["custom:*"] + BUILTIN + (WEB if s.web else [])},
            "skills": {"enabled": True, "directories": [str(SKILLS_DIR)]},
            "permissions": {"on_request": self._on_permission},
            "interaction": {"on_user_input_request": self._on_input},
            "events": {"streaming": True},
            "working_directory": str(s.home_dir()),
            "client_name": "LogAtlas",
        }
        github: dict = {"telemetry_enabled": False}
        inference: dict = {}
        if s.provider == "byok":
            github["capi"] = {"enabled": False}
            prov: dict = {"name": "byok", "type": "openai" if s.byok_type == "ollama" else s.byok_type,
                          "base_url": s.byok_base_url}
            key = s.byok_key()
            if key:
                prov["api_key"] = key
            if s.byok_wire_api:
                prov["wire_api"] = s.byok_wire_api
            if s.byok_type == "azure" and s.azure_api_version:
                prov["azure"] = {"api_version": s.azure_api_version}
            inference.update(default_provider="byok", providers=[prov])
        if s.reasoning_effort:
            inference["reasoning_effort"] = s.reasoning_effort
        opts["github"] = github
        if inference:
            opts["inference"] = inference
        if s.model:
            opts["model"] = s.model
        return opts

    async def _ensure_session(self):
        if self.session is not None:
            return
        self.session = await self.client.create_session(**self._session_options())
        self._unsub = self.session.on(self._on_event)

    # ----------------------------------------------------------------- events
    def _on_event(self, ev) -> None:
        if getattr(ev, "agent_id", None):
            return  # sub-agents are not used; never mix their events in
        t = getattr(ev.type, "value", ev.type)
        d = ev.data
        turn = self.turn
        tid = turn["id"] if turn else None
        svc = self.service
        if t == "assistant.message_delta":
            if getattr(d, "delta_content", None):
                svc.emit("message_delta", turnId=tid, text=d.delta_content)
        elif t == "assistant.message":
            if getattr(d, "content", None):
                svc.emit("message", turnId=tid, text=d.content)
        elif t == "tool.execution_start":
            name = getattr(d, "tool_name", "")
            if name in ("skill", "ask_user", "web_fetch") and turn is not None:
                self._builtin_calls[d.tool_call_id] = name
                svc._start_event(turn, name, d.arguments if isinstance(d.arguments, dict) else {}, d.tool_call_id, "read")
        elif t == "tool.execution_complete":
            name = self._builtin_calls.pop(getattr(d, "tool_call_id", None), None)
            if name:
                res = getattr(d, "result", None)
                text = getattr(res, "content", "") if res is not None else str(getattr(d, "error", "") or "")
                svc.emit("tool_end", turnId=tid, callId=d.tool_call_id, tool=name, status="ok" if d.success else "error",
                         summary=f"{name} (built into the runtime)", sent=text, bytes=len((text or "").encode()),
                         truncated=False, ms=None)
        elif t == "assistant.usage":  # one per call to the model: what the question cost
            dur = getattr(d, "duration", None)
            svc.emit("usage", turnId=tid, model=getattr(d, "model", None),
                     inputTokens=getattr(d, "input_tokens", None), outputTokens=getattr(d, "output_tokens", None),
                     cacheReadTokens=getattr(d, "cache_read_tokens", None),
                     reasoningTokens=getattr(d, "reasoning_tokens", None), cost=getattr(d, "cost", None),
                     requestBytes=getattr(d, "request_body_bytes", None),
                     ms=None if dur is None else round(dur.total_seconds() * 1000))
        elif t == "session.usage_info":  # how full the model's context window is
            svc.emit("context", turnId=tid, tokens=getattr(d, "current_tokens", None),
                     limit=getattr(d, "token_limit", None), messages=getattr(d, "messages_length", None),
                     systemTokens=getattr(d, "system_tokens", None),
                     toolDefinitionsTokens=getattr(d, "tool_definitions_tokens", None),
                     conversationTokens=getattr(d, "conversation_tokens", None))
        elif t == "session.error":
            self.last_error = f"{getattr(d, 'error_type', '')}: {getattr(d, 'message', '')}"
            svc.emit("error", turnId=tid, kind="model", message=getattr(d, "message", str(d)),
                     errorType=getattr(d, "error_type", None), errorCode=getattr(d, "error_code", None))
            if self._done is not None:
                self._done.set()
        elif t == "session.idle":
            if self._done is not None:
                self._done.set()

    # ----------------------------------------------------------- permissions
    async def _on_permission(self, request, invocation):
        from copilot.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject, PermissionDecisionUserNotAvailable
        from copilot.session_events import PermissionRequestCustomTool

        turn = self.turn or {"id": "?", "ui": {}, "cancelled": False}
        if isinstance(request, PermissionRequestCustomTool):
            call_id = request.tool_call_id or self.service.next_id("perm")
            decision = await self.service.authorize(turn, request.tool_name, request.args or {}, call_id)
        else:
            kind = getattr(request, "kind", type(request).__name__)
            url = getattr(request, "url", None)
            if self.service.settings.web and kind == "url" and url:
                from urllib.parse import urlparse

                decision = await self.service.ask_approval(
                    turn, "web_fetch", {"url": url}, self.service.next_id("web"),
                    f"Fetch {url} from the internet (the address leaves this machine).",
                    f"web:{urlparse(url).netloc}")
            else:
                return PermissionDecisionReject(feedback=f"Not allowed in LogAtlas ({kind}).")
        if self.service.approved(decision):
            return PermissionDecisionApproveOnce()
        if decision in ("timeout", "cancelled"):
            return PermissionDecisionUserNotAvailable()
        return PermissionDecisionReject(feedback="The user declined: nothing was changed. Do not retry the same change.")

    async def _on_input(self, request, invocation):
        turn = self.turn or {"id": "?", "ui": {}, "cancelled": False}
        choices = list(request.get("choices") or [])
        answer = await self.service.ask_question(turn, request.get("question", ""), choices,
                                                 bool(request.get("allowFreeform", True)))
        if answer is None:
            return {"answer": "(the user did not answer)", "wasFreeform": True}
        return {"answer": answer, "wasFreeform": answer not in choices}

    # ------------------------------------------------------------------- turns
    async def run_turn(self, turn: dict) -> None:
        self.turn = turn
        await self._ensure_session()
        self._done = asyncio.Event()
        try:
            await self.session.send(f"{turn['block']}\n\n{turn['text']}")
            await self._done.wait()
        finally:
            self._done = None

    async def cancel(self) -> None:
        if self.session is None:
            return
        try:
            await self.session.abort()
        except Exception:  # noqa: BLE001 - the turn ends either way
            pass
        done = self._done
        if done is not None:
            try:
                await asyncio.wait_for(done.wait(), 10)
            except asyncio.TimeoutError:
                done.set()

    async def reset(self) -> None:
        s, self.session = self.session, None
        if s is not None:
            try:
                await s.disconnect()
            except Exception:  # noqa: BLE001
                pass

    async def list_models(self) -> list[dict]:
        m = self.service.settings.model
        if self.service.settings.provider == "byok":  # the runtime lists only Copilot's models
            return [{"id": m, "name": m, "note": "the configured model of the company endpoint"}] if m else []
        try:
            models = await self.client.list_models()
        except Exception as exc:  # noqa: BLE001 - BYOK endpoints often have no listing
            m = self.service.settings.model
            return [{"id": m, "name": m, "note": f"listing failed: {exc}"}] if m else []
        return [model_row(m) for m in models]

    async def stop(self) -> None:
        await self.reset()
        c, self.client = self.client, None
        if c is not None:
            try:
                await asyncio.wait_for(c.stop(), 20)
            except Exception:  # noqa: BLE001
                try:
                    await c.force_stop()
                except Exception:  # noqa: BLE001
                    pass
