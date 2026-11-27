"""The optional AI assistant (``pip install "logatlas[assistant]"`` for the Copilot SDK backend).

Off the start-up path: nothing here runs, and nothing of the Copilot SDK (or pydantic / httpx)
is imported, until an ``assistant_*`` endpoint is first called. The service, its loop thread and
the runtime process are created on first use. Handover document: ``docs/assistant.md``.
"""

from __future__ import annotations

import threading

_LOCK = threading.Lock()
_ATTR = "_assistant_service"  # on the Api object, not in api.state (opening a large project clears that)


def get_service(api):
    """The app's one assistant (created on first use)."""
    svc = getattr(api, _ATTR, None)
    if svc is None:
        with _LOCK:
            svc = getattr(api, _ATTR, None)
            if svc is None:
                from .service import AssistantService

                svc = AssistantService(api)
                setattr(api, _ATTR, svc)
    return svc


def peek_service(api):
    """The assistant if it exists, without creating it."""
    return getattr(api, _ATTR, None)
