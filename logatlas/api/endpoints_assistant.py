"""The assistant panel's endpoints (``docs/assistant.md``, "Wire contract"; wire types in
``frontend/src/lib/api/types.assistant.ts``).

All are registered ``lock=False``: they never touch the project, and they must answer while a
change the assistant started holds the project's write lock (the panel polls its progress).
None blocks for long: ``assistant_send`` returns at once (the turn runs in the assistant's own
thread); ``assistant_poll`` waits at most ``waitMs`` (capped at 1000 ms) for a new event.
Nothing here imports the Copilot SDK; the service does, on the first message, when the
settings select it.
"""

from __future__ import annotations

from pathlib import Path

from .core import ApiError, endpoint


def _svc(api):
    from ..assistant import get_service

    return get_service(api)


def _user_errors(fn):
    import functools

    @functools.wraps(fn)
    def wrapper(api, *a, **kw):
        try:
            return fn(api, *a, **kw)
        except ValueError as exc:
            raise ApiError(str(exc)) from exc

    return wrapper


@endpoint(lock=False)
def assistant_status(api):
    """State of the assistant: backend ('copilot' | 'simulated' | null) and its label, state
    ('off' | 'unavailable' | 'idle' | 'starting' | 'running' | 'waiting' | 'error'), what is
    missing to run it, SDK / runtime versions, authentication, pending approvals / questions."""
    return _svc(api).status()


@endpoint(lock=False)
@_user_errors
def assistant_send(api, text: str, context: dict | None = None):
    """Send a user message with the UI context ``{view, filter, marking:{active,label,totals},
    selection:{well,zone,curve}, theme}``. Returns ``{turnId, seq}`` at once; the answer
    arrives as events (``assistant_poll``)."""
    return _svc(api).send(text, context)


@endpoint(lock=False)
def assistant_poll(api, after: int = 0, waitMs: int = 0):
    """Events with ``seq > after`` (``{events, seq, gap, state, label, backend, pending}``),
    waiting up to ``waitMs`` (at most 1000) for one. ``gap`` true = events were dropped from the
    log since ``after`` (reload with after=0)."""
    return _svc(api).poll(after, waitMs)


@endpoint(lock=False)
@_user_errors
def assistant_respond(api, id: str, decision: str | None = None, answer: str | None = None):
    """The user's answer to a pending approval (``decision``: 'once' | 'session' | 'deny') or
    question (``answer``: text; null = no answer)."""
    return _svc(api).respond(id, decision, answer)


@endpoint(lock=False)
def assistant_cancel(api):
    """Stop the turn in progress (pending approvals become 'cancelled')."""
    return _svc(api).cancel()


@endpoint(lock=False)
def assistant_reset(api):
    """Forget the conversation: a new session, approvals 'for this conversation' dropped, the
    event log cleared."""
    return _svc(api).reset()


@endpoint(lock=False)
@_user_errors
def assistant_settings(api, patch: dict | None = None):
    """The settings (no secret values) and, with ``patch`` (camelCase keys, e.g. ``{mode:
    'simulated'}``), change the run-time settable ones."""
    svc = _svc(api)
    if patch:
        return svc.update_settings(patch)
    return {"settings": svc.settings.public(), "status": svc.status()}


@endpoint(lock=False)
@_user_errors
def assistant_models(api):
    """Models the backend offers (starts the backend if needed)."""
    return {"models": _svc(api).list_models()}


@endpoint(lock=False)
def assistant_tools(api):
    """The tool catalogue (name, kind read / view / change, one line) and the skills."""
    from ..assistant import skills
    from ..assistant.tools import catalogue_table

    return {"tools": catalogue_table(), "skills": skills.listing()}


@endpoint(lock=False)
def assistant_system(api):
    """Exactly the system message the model gets (the activity view shows it)."""
    from ..assistant.prompt import system_message

    return {"text": system_message()}


@endpoint(lock=False)
@_user_errors
def assistant_chart(api, chartId: str, theme: str = "app"):
    """A chart drawn in this conversation: ``{chartId, title, svg, provenance}`` (theme 'app'
    follows the app's CSS variables, 'file' is fixed light)."""
    c = _svc(api).charts.get(chartId)
    if c is None:
        raise ValueError(f"No chart {chartId!r} in this conversation.")
    return {"chartId": chartId, "title": c["title"], "svg": c["svgFile"] if theme == "file" else c["svg"],
            "provenance": c["provenance"], "spec": c["spec"]}


@endpoint(lock=False)
@_user_errors
def assistant_report(api, reportId: str):
    """A drafted report: ``{reportId, title, path, html}``."""
    r = _svc(api).reports.get(reportId)
    if r is None:
        raise ValueError(f"No report {reportId!r} in this conversation.")
    return {**r, "html": Path(r["path"]).read_text(encoding="utf-8")}


@endpoint(lock=False)
@_user_errors
def assistant_report_save(api, reportId: str, path: str | None = None):
    """THE USER saves a drafted report where they choose: ``path`` from the panel, else a save
    dialog (desktop), else the Downloads folder. Not reachable by the assistant."""
    from ..assistant.reports import safe_filename

    r = _svc(api).reports.get(reportId)
    if r is None:
        raise ValueError(f"No report {reportId!r} in this conversation.")
    text = Path(r["path"]).read_text(encoding="utf-8")
    target = path
    if not target:
        from .endpoints_project import _downloads_dir, pick_path

        picked = pick_path(api, kind="save", title="Save report", fileTypes=["HTML (*.html)"],
                           defaultName=safe_filename(r["title"]) + ".html").get("paths") or []
        if picked:
            target = picked[0]
        elif api.window is not None:
            return {"saved": False, "path": None}  # the user cancelled the dialog
        else:
            target = str(_downloads_dir() / (safe_filename(r["title"]) + ".html"))
    p = Path(target).expanduser()
    if p.suffix.lower() not in (".html", ".htm"):
        p = p.with_suffix(".html")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return {"saved": True, "path": str(p)}
