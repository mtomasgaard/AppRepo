"""The assistant (``dashatlas.ai.service``): ask in plain words, get the changed dashboard back.

None of these hold the state lock: a model turn takes seconds to minutes and must not stall the
app; the canvas ops validate against the engine's metadata through ordinary API calls."""

from __future__ import annotations

from .core import ApiError, endpoint


def _svc(api):
    svc = api.state.get("ai")
    if svc is None:
        from ..ai.service import AiService

        svc = api.state["ai"] = AiService(api)
    return svc


@endpoint(lock=False)
def ai_status(api):
    """Whether the assistant is on, which provider and model, or what to set to turn it on."""
    return _svc(api).status()


@endpoint(lock=False)
def ai_ask(api, prompt: str, doc: dict, page: int = 0):
    """Run a request on the dashboard: returns {doc, ops, reply, page}. The editor applies doc as one undo step."""
    from ..ai.providers import ProviderUnavailable

    if not (prompt or "").strip():
        raise ApiError("Ask something, e.g. 'add the field oil rate by run next to the map'.")
    try:
        return _svc(api).ask(prompt, doc, int(page or 0))
    except ProviderUnavailable as exc:
        raise ApiError(f"The assistant is not available: {exc}") from exc


@endpoint(lock=False)
def ai_reset(api):
    """Forget the conversation."""
    return _svc(api).reset()
