"""The in-app assistant: one request -> validated canvas ops on the open dashboard -> the new
document, the ops it ran and a short reply. The editor applies the document as one undo step.

The provider (``ai/providers``) is chosen by the settings (``ai/config.py``); the tools are the
canvas ops (``ai/tools.py``); the same order rule as the skill holds: reuse an app's visual, else a
library plot as a template, else a new custom plot.
"""

from __future__ import annotations

import threading
from pathlib import Path

from . import config
from .providers import Provider, ProviderUnavailable, make
from .sources import canvas_for
from .tools import call, catalogue

SKILL = Path(__file__).resolve().parent / "skills" / "dashatlas-canvas" / "SKILL.md"

SYSTEM = """You are the assistant of DashAtlas, a dashboard app for subsurface data (wells, logs, production, simulation results).
You build and change the user's open dashboard ONLY through your tools: validated canvas operations. A refused call says why and lists
the valid choices; correct it and try again. Never invent columns: read them with describe_dataset or find.

For every visual you add, follow this order and use `find` to search it:
1. reuse a ready-made visual of an app (add_app_visual),
2. else a library plot as a template, bound to the right columns (add_widget kind plot),
3. else, only when neither shows what is needed, a new custom plot from a spec (add_custom_plot; spec_help explains specs).

Keep text minimal: short tile titles, one heading per page, live values in text where a number matters. Lay tiles out on the 24-column
grid in tidy rows of equal height. Finish with validate. Then answer in one or two short sentences: what you changed, and anything you
could not do. The skill dashatlas-canvas has the details (its CLI ops are your tools, with the same names and arguments)."""


class AiService:
    def __init__(self, api):
        self.api = api
        self.settings = config.settings()
        self._provider: Provider | None = None
        self._made = False
        self._error: str | None = None
        self._lock = threading.Lock()

    def provider(self) -> Provider | None:
        if not self._made:
            self._made = True
            try:
                self._provider = make(self.settings)
            except ProviderUnavailable as exc:
                self._error = str(exc)
        return self._provider

    def status(self) -> dict:
        p = self.provider()
        return {"enabled": p is not None, "mode": self.settings.mode, "provider": p.name if p else None, "label": p.label if p else None,
                "error": self._error, "model": self.settings.model,
                "hint": None if p else "Set DASHATLAS_AI=copilot (with the Copilot runtime: DASHATLAS_COPILOT_CLI) or DASHATLAS_AI=scripted."}

    def ask(self, prompt: str, doc: dict, page: int = 0) -> dict:
        p = self.provider()
        if p is None:
            raise ProviderUnavailable(self._error or self.status()["hint"])
        with self._lock:
            cv = canvas_for(self.api, doc, page)
            tools = catalogue()

            def execute(name: str, args: dict) -> tuple[bool, str]:
                spec = tools.get(name)
                if spec is None:
                    return False, f'{{"error": "no tool {name!r}"}}'
                return call(cv, spec, args)

            text = f"[Dashboard now]\n{cv.summary()}\n\n[Request]\n{prompt}"
            reply = p.turn(text, SYSTEM, list(tools.values()), execute)
            return {"doc": cv.doc, "ops": cv.log, "reply": reply, "page": cv.page}

    def reset(self) -> dict:
        if self._provider is not None:
            self._provider.reset()
        return {"reset": True}
