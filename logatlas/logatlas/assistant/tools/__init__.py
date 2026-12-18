"""The assistant's tool catalogue (both backends use the same list).

A tool is a :class:`~.base.ToolSpec`: name, description for a model, JSON schema, handler, kind
(read / view / change) and the endpoints it reaches. ``tests/test_assistant_tools.py`` fails when
an endpoint exists that no tool can reach (outside ``policy.EXCLUDED``), or when an endpoint that
changes state is reachable through a tool that does not ask.
"""

from __future__ import annotations

from functools import lru_cache

from .base import CHANGE, READ, VIEW, Output, ToolContext, ToolError, ToolSpec, describe_filter  # noqa: F401


@lru_cache(maxsize=1)
def catalogue() -> dict[str, ToolSpec]:
    from . import change, data, knowledge, view, visual

    out: dict[str, ToolSpec] = {}
    for mod in (knowledge, data, view, visual, change):
        for t in mod.TOOLS:
            if t.name in out:
                raise RuntimeError(f"tool {t.name} defined twice")
            out[t.name] = t
    return out


def reachable_endpoints() -> dict[str, set[str]]:
    """endpoint -> the kinds of the tools that reach it."""
    from ..policy import endpoint_kind
    from ...api.core import list_endpoints

    eps = list_endpoints()
    out: dict[str, set[str]] = {}
    for t in catalogue().values():
        for e in t.endpoints:
            if e in ("*read", "*change"):
                want = READ if e == "*read" else CHANGE
                for name in eps:
                    if endpoint_kind(name) == want:
                        out.setdefault(name, set()).add(t.kind)
            else:
                out.setdefault(e, set()).add(t.kind)
    return out


def catalogue_table() -> list[dict]:
    """For the docs and the panel: one row per tool."""
    return [{"name": t.name, "kind": t.kind, "builtinInCopilot": t.sdk_builtin,
             "description": t.description.split(". ")[0] + ".", "endpoints": list(t.endpoints)}
            for t in catalogue().values()]
