"""GitHub Copilot SDK provider. THE ONLY MODULE THAT IMPORTS ``copilot`` (SDK 2.0.x, as used by
LogAtlas's ``assistant/backends/copilot_sdk.py``): a vendor change costs this file.

* ``CopilotClient(mode="empty")``: nothing of the coding agent is on; the runtime gets its own
  folder (``<home>/ai/copilot-home``), never ``~/.copilot``; telemetry off; no automatic download.
* Transport: the runtime as a child process over stdio. Never TCP: no port.
* Our system message only ("replace"); our tools (the canvas ops) plus the runtime's built-in
  ``skill`` tool reading ``ai/skills`` - no shell, no file tools.
* Canvas ops run without permission prompts: each is validated, and the whole turn lands in the
  editor as ONE undo step the user can take back.
* The model: GitHub Copilot (the signed-in user or a token) or a company endpoint (BYOK; its key
  comes from the environment variable named in the settings).

An asyncio loop runs in a background thread; :meth:`turn` blocks until the model is idle.
"""

from __future__ import annotations

import asyncio
import os
import threading

from . import Execute, Provider, ProviderUnavailable
from ..tools import ToolSpec
from .. import config
from ... import dashboards

SKILLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")


class CopilotProvider(Provider):
    name = "copilot"

    def __init__(self, settings: config.AiSettings):
        super().__init__(settings)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.thread: threading.Thread | None = None
        self.client = None
        self.session = None
        self._execute: Execute | None = None
        self._reply: list[str] = []
        self._done: asyncio.Event | None = None  # idle, or an error
        self._idle: asyncio.Event | None = None
        self._error: str | None = None
        self._tool_names: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        s = self.settings
        model = s.model or "default model"
        return f"Company model endpoint ({s.byok_type}, {model})" if s.provider == "byok" else f"GitHub Copilot ({model})"

    # ------------------------------------------------------------------ loop
    def _run(self, coro, timeout: float | None = None):
        if self.loop is None:
            self.loop = asyncio.new_event_loop()
            self.thread = threading.Thread(target=self.loop.run_forever, name="dashatlas-copilot", daemon=True)
            self.thread.start()
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    async def _start(self) -> None:
        try:
            from copilot import CopilotClient, RuntimeConnection
        except ImportError as exc:
            raise ProviderUnavailable(f"the Copilot SDK does not import ({exc}): pip install microsoft-copilot-sdk") from exc
        s = self.settings
        if not s.runtime:
            raise ProviderUnavailable(f"the Copilot runtime is not on this machine (looked at {s.looked_at}); "
                                      "set DASHATLAS_COPILOT_CLI to its path")
        home = dashboards.home() / "ai" / "copilot-home"
        home.mkdir(parents=True, exist_ok=True)
        os.environ["COPILOT_SKIP_CLI_DOWNLOAD"] = "1"
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN", "COPILOT_GITHUB_TOKEN")}
        env.update(COPILOT_TELEMETRY_DISABLED="true", COPILOT_SKIP_CLI_DOWNLOAD="1")
        conn = RuntimeConnection.for_spawned_stdio(path=s.runtime, env=env, working_directory=str(home), base_directory=str(home))
        github = None
        if s.provider == "github":
            token = os.environ.get("COPILOT_GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
            github = {"token": token} if token else None
        else:
            github = {"use_logged_in_user": False}
        self.client = CopilotClient(mode="empty", runtime=conn, github=github)
        try:
            await self.client.start()
        except Exception as exc:  # noqa: BLE001 - said to the user as-is
            self.client = None
            raise ProviderUnavailable(f"the Copilot runtime did not start: {type(exc).__name__}: {exc}") from exc

    def _tools(self, tools: list[ToolSpec]):
        from copilot.tools import Tool, ToolResult

        def handler(name: str):
            async def run(inv):
                ex = self._execute
                if ex is None:
                    return ToolResult(text_result_for_llm='{"error": "no dashboard is open"}', result_type="failure")
                ok, text = await asyncio.get_running_loop().run_in_executor(None, ex, name, inv.arguments or {})
                return ToolResult(text_result_for_llm=text, result_type="success" if ok else "failure", session_log=f"{name}: {'ok' if ok else 'refused'}")

            return run

        return [Tool(name=t.name, description=t.description, parameters=t.parameters, handler=handler(t.name), skip_permission=True) for t in tools]

    async def _session(self, system: str, tools: list[ToolSpec]):
        if self.session is not None and self._tool_names == tuple(t.name for t in tools):
            return
        if self.client is None:
            await self._start()
        s = self.settings
        opts: dict = {
            "system_message": {"mode": "replace", "content": system},
            "tools": {"definitions": self._tools(tools), "available_tools": ["custom:*", "builtin:skill"]},
            "skills": {"enabled": True, "directories": [SKILLS]},
            "permissions": {"on_request": self._on_permission},
            "events": {"streaming": False},
            "working_directory": str(dashboards.home() / "ai" / "copilot-home"),
            "client_name": "DashAtlas",
            "github": {"telemetry_enabled": False},
        }
        if s.provider == "byok":
            opts["github"]["capi"] = {"enabled": False}
            prov: dict = {"name": "byok", "type": "openai" if s.byok_type == "ollama" else s.byok_type, "base_url": s.byok_url}
            key = s.byok_key()
            if s.byok_key_env and not key:
                raise ProviderUnavailable(f"the environment variable {s.byok_key_env}, which should hold the model key, is not set")
            if key:
                prov["api_key"] = key
            if s.byok_type == "azure" and s.azure_version:
                prov["azure"] = {"api_version": s.azure_version}
            opts["inference"] = {"default_provider": "byok", "providers": [prov]}
        if s.model:
            opts["model"] = s.model
        self.session = await self.client.create_session(**opts)
        self.session.on(self._on_event)
        self._tool_names = tuple(t.name for t in tools)

    async def _on_permission(self, request, invocation):
        from copilot.rpc import PermissionDecisionApproveOnce, PermissionDecisionReject
        from copilot.session_events import PermissionRequestCustomTool

        if isinstance(request, PermissionRequestCustomTool):
            return PermissionDecisionApproveOnce()
        return PermissionDecisionReject(feedback="Only the dashboard tools are available in DashAtlas.")

    def _on_event(self, ev) -> None:
        if getattr(ev, "agent_id", None):
            return
        t = getattr(ev.type, "value", ev.type)
        d = ev.data
        if t == "assistant.message" and getattr(d, "content", None):
            self._reply.append(d.content)
        elif t == "session.error":
            self._error = f"{getattr(d, 'error_type', '')}: {getattr(d, 'message', d)}"
            if self._done is not None:
                self.loop.call_soon_threadsafe(self._done.set)
        elif t == "session.idle" and self._done is not None:
            self.loop.call_soon_threadsafe(self._idle.set)
            self.loop.call_soon_threadsafe(self._done.set)

    async def _quiet(self) -> None:
        """Wait until the session says it is idle after a turn that was stopped or failed. That word would otherwise reach the next
        request and end it before it has begun. A session that does not say so is given up; the next request starts a new one."""
        try:
            await asyncio.wait_for(self._idle.wait(), 5)
        except asyncio.TimeoutError:
            s, self.session = self.session, None
            try:
                await asyncio.wait_for(s.disconnect(), 20)
            except Exception:  # noqa: BLE001 - a new session starts either way
                pass

    async def _turn(self, prompt: str, system: str, tools: list[ToolSpec]) -> str:
        await self._session(system, tools)
        self._reply, self._error = [], None
        self._done, self._idle = asyncio.Event(), asyncio.Event()
        try:
            await self.session.send(prompt)
            await asyncio.wait_for(self._done.wait(), self.settings.timeout)
            if self._error:
                await self._quiet()
        except asyncio.TimeoutError as exc:
            try:  # stop the model too: it must not go on calling tools for a turn that is over
                await asyncio.wait_for(self.session.abort(), 5)
            except Exception:  # noqa: BLE001 - it has stopped already
                pass
            await self._quiet()
            raise ProviderUnavailable(f"the model did not finish within {self.settings.timeout:g} seconds") from exc
        finally:
            self._done = None
        if self._error and not self._reply:
            raise ProviderUnavailable(f"the model answered with an error: {self._error}")
        return self._reply[-1] if self._reply else ""

    # ------------------------------------------------------------------ API
    def turn(self, prompt: str, system: str, tools: list[ToolSpec], execute: Execute) -> str:
        self._execute = execute
        try:
            return self._run(self._turn(prompt, system, tools), self.settings.timeout + 30)
        finally:
            self._execute = None

    def reset(self) -> None:
        s, self.session = self.session, None
        if s is not None and self.loop is not None:
            try:
                self._run(s.disconnect(), 20)
            except Exception:  # noqa: BLE001 - a new session starts either way
                pass

    def close(self) -> None:
        self.reset()
        c, self.client = self.client, None
        if c is not None and self.loop is not None:
            try:
                self._run(c.stop(), 20)
            except Exception:  # noqa: BLE001
                pass
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.loop = None
