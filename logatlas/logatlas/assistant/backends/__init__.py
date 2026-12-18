"""Assistant backends: what produces the model's choices.

Both implement :class:`Backend` and drive the SAME tool / approval / question loop through the
service (``service.execute_tool``, ``service.authorize``, ``service.ask_question``), so they emit
the same normalised events:

* ``copilot_sdk.CopilotBackend`` - the GitHub Copilot SDK and its native runtime (the only module
  that imports ``copilot``);
* ``simulated.SimulatedBackend`` - the scripted stand-in for a language model
  (``logatlas.assistant.simulated``), in process, no SDK and no runtime.

Answering an approval or a question is the service's job (``assistant_respond``), not the
backend's: the backend only awaits ``service.authorize`` / ``service.ask_question``.
"""

from __future__ import annotations


class BackendUnavailable(Exception):
    """The backend cannot run here; ``missing`` says what to install / configure."""

    def __init__(self, message: str, missing: list[str] | None = None):
        super().__init__(message)
        self.missing = missing or []


class Backend:
    name = "base"
    label = ""

    def __init__(self, service):
        self.service = service

    async def start(self) -> None:
        """Make the backend ready (for the SDK: start the runtime, check authentication)."""

    async def run_turn(self, turn: dict) -> None:
        """Answer one user message: returns when the model is idle again (or cancelled)."""
        raise NotImplementedError

    async def cancel(self) -> None:
        """Stop the turn in progress."""

    async def reset(self) -> None:
        """Forget the conversation (a new session)."""

    async def list_models(self) -> list[dict]:
        return []

    async def stop(self) -> None:
        """Release everything (for the SDK: stop the runtime process)."""

    def status(self) -> dict:
        return {"backend": self.name, "label": self.label}
