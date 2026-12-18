"""Introspection endpoints (transport smoke tests, developer tooling)."""

from __future__ import annotations

from .. import __version__
from .core import endpoint, list_endpoints


@endpoint
def ping(api, echo=None):
    """Round-trip check for a transport."""
    return {"pong": True, "echo": echo, "version": __version__}


@endpoint
def api_methods(api):
    """List every registered API method with its parameters."""
    return list_endpoints()
