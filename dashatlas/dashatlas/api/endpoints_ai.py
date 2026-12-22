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
        out = _svc(api).ask(prompt, doc, int(page or 0))
    except ProviderUnavailable as exc:
        raise ApiError(f"The assistant is not available: {exc}") from exc
    return _open_sources(api, out)


def _open_sources(api, out: dict) -> dict:
    """the agent knows sources from their listings; open those the dashboard uses in the engine, so their datasets draw"""
    for s in out["doc"].get("sources", []):
        if s.get("app") == "file":
            continue
        try:
            api.invoke("source_open", app=s.get("app"), sample=s.get("sample"), path=s.get("path"))
        except Exception as exc:  # noqa: BLE001 - the editor shows the tiles' own messages
            out.setdefault("problems", []).append(f"source {s} could not be opened: {exc}")
    return out


@endpoint(lock=False)
def canvas_ops(api, doc: dict, ops: list, page: int = 0, keep_going: bool = False):
    """Run validated canvas operations ([{op, args}]) on a dashboard document: {doc, page, ok, results}. All or nothing
    unless keep_going. What a script, a test or another agent uses instead of ai_ask."""
    from ..ai.sources import canvas_for
    from ..ai.tools import run_ops

    cv = canvas_for(api, doc, int(page or 0))
    results, failed = run_ops(cv, ops, keep_going)
    if failed is not None and not keep_going:
        return {"doc": doc, "page": page, "ok": False, "results": results}
    return _open_sources(api, {"doc": cv.doc, "page": cv.page, "ok": failed is None, "results": results})


@endpoint(lock=False)
def ai_reset(api):
    """Forget the conversation."""
    return _svc(api).reset()
