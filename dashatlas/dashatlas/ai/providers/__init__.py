"""Assistant providers: what turns a request into canvas operations.

Every provider implements :class:`Provider`. It gets the tools (one per canvas op, from
``ai.tools``) and an ``execute(name, args) -> (ok, text)`` callback that runs a validated op on the
dashboard of the current turn, and returns the reply text. Switching AI vendor means one new
module here and a line in :func:`make`; nothing else imports a vendor SDK.

* ``copilot.CopilotProvider``: GitHub Copilot SDK (the only module that imports ``copilot``)
* ``scripted.ScriptedProvider``: an offline stand-in (keywords -> find -> first candidate), for
  tests and demos without a model
"""

from __future__ import annotations

from typing import Callable

from ..config import AiSettings
from ..tools import ToolSpec

Execute = Callable[[str, dict], tuple[bool, str]]


class ProviderUnavailable(Exception):
    """The provider cannot run here; the message says what is missing."""


class Provider:
    name = "base"

    def __init__(self, settings: AiSettings):
        self.settings = settings

    @property
    def label(self) -> str:
        return self.name

    def turn(self, prompt: str, system: str, tools: list[ToolSpec], execute: Execute) -> str:
        """Answer one request (blocking); tool calls go through `execute`."""
        raise NotImplementedError

    def reset(self) -> None:
        """Forget the conversation."""

    def close(self) -> None:
        """Release everything."""


def make(settings: AiSettings) -> Provider | None:
    """The provider the settings choose, or None when the assistant is off / not available."""
    mode = settings.mode
    if mode == "off":
        return None
    if mode == "scripted":
        from .scripted import ScriptedProvider

        return ScriptedProvider(settings)
    if mode in ("copilot", "auto"):
        if mode == "auto" and not settings.runtime and not settings.byok_url:
            return None
        from .copilot import CopilotProvider

        return CopilotProvider(settings)
    raise ProviderUnavailable(f"DASHATLAS_AI={mode!r}: one of off, auto, copilot, scripted")
