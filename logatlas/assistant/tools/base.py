"""Tool definitions shared by both backends: name, a description written for a language model,
a JSON schema, the handler, its kind (read / view / change) and the endpoints it reaches."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from ..policy import CHANGE, READ, VIEW, change_sentence  # noqa: F401 - re-exported
from ..reduce import decode_nd


class ToolError(Exception):
    """An expected failure: its message goes to the model (and the activity line) as is."""


@dataclass
class Output:
    """What a handler returns: the result for the model (reduced and capped by the service),
    and one short line for the activity log."""

    result: Any
    summary: str = ""


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[["ToolContext", dict], Any]
    kind: str = READ
    # endpoints this tool can call (coverage test); "*read" / "*change" = every one of that kind
    endpoints: tuple = ()
    # change tools: the approval sentence for these arguments (default: from the endpoint)
    sentence: Callable[["ToolContext", dict], str] | None = None
    # change tools: what "allow for this conversation" remembers (default: the tool name)
    grant_key: Callable[[dict], str] | None = None
    # change tools: the app state to refresh after success (default: from the endpoints)
    refresh: Callable[[dict], list] | None = None
    # the Copilot runtime has this tool built in (skill, ask_user): the SDK backend does not
    # register ours, the simulated backend runs ours with the same name and schema
    sdk_builtin: bool = False

    def key_for(self, args: dict) -> str:
        return self.grant_key(args) if self.grant_key else self.name

    def schema(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def obj(properties: dict | None = None, required: list | None = None) -> dict:
    s: dict = {"type": "object", "properties": properties or {}}
    if required:
        s["required"] = required
    return s


STR = {"type": "string"}
NUM = {"type": "number"}
INT = {"type": "integer"}
BOOL = {"type": "boolean"}


def arr(items: dict | None = None, description: str | None = None) -> dict:
    s: dict = {"type": "array", "items": items or STR}
    if description:
        s["description"] = description
    return s


def d(schema: dict, description: str) -> dict:
    return {**schema, "description": description}


FILTER_ARGS = {
    "zones": arr(STR, "Zone names to restrict to (replaces the zones of the user's filter). Omit to keep the user's filter."),
    "wells": arr(STR, "Well names to restrict to (replaces the wells of the user's filter). Omit to keep the user's filter."),
    "filter": d({"type": "object"}, "A complete app filter object replacing the user's filter: {wells, zones, cutoffs:[{curve,min,max}], "
                "discrete, tvdssRange, mdRange, weighting:'md'|'tvd'|'equal', applyExclusions, selections}. Rarely needed."),
}


@dataclass
class ToolContext:
    """What a handler sees: the app (through the same entry point as the UI), the UI context
    sent with the user's message, the settings, and the event log."""

    api: Any
    settings: Any
    ui: dict = field(default_factory=dict)
    emit: Callable[..., Any] = lambda *a, **k: None
    turn_id: str = ""
    call_id: str = ""
    service: Any = None

    # ------------------------------------------------------------- app calls
    def call_raw(self, method: str, params: dict | None = None) -> Any:
        """Call an endpoint through ``Api.call`` - the UI's own entry point, so the state lock,
        the cache and its invalidation behave exactly as for a click. Returns the result as the
        UI gets it (``$nd`` payloads still encoded); an error raises :class:`ToolError`."""
        env = json.loads(self.api.call(method, json.dumps(params or {})))
        if not env.get("ok"):
            err = env.get("error") or {}
            msg = err.get("message") or "unknown error"
            if err.get("kind") == "internal":
                msg = f"internal error in {method}: {msg}"
            raise ToolError(msg)
        return env.get("result")

    def call(self, method: str, params: dict | None = None) -> Any:
        """:meth:`call_raw` with the binary arrays decoded to numpy (for tool code only)."""
        return decode_nd(self.call_raw(method, params))

    # ----------------------------------------------------------------- filter
    def user_filter(self) -> dict:
        f = self.ui.get("filter")
        return dict(f) if isinstance(f, dict) else {}

    def filter(self, args: dict) -> dict:
        """The filter a data tool uses: the user's filter in force (so numbers match the views),
        with ``zones`` / ``wells`` replaced when given, or ``filter`` instead of it."""
        if isinstance(args.get("filter"), dict):
            f = dict(args["filter"])
        else:
            f = self.user_filter()
            f.pop("rev", None)
            if args.get("zones") is not None:
                f["zones"] = list(args["zones"]) or None
                if f["zones"] is None:
                    f.pop("zones")
            if args.get("wells") is not None:
                f["wells"] = list(args["wells"]) or None
                if f["wells"] is None:
                    f.pop("wells")
        f.pop("rev", None)
        return f

    def project(self):
        p = self.api.project
        if p is None:
            raise ToolError("No project is open. Ask the user to open one (or open a sample with their approval).")
        return p


def describe_filter(f: dict | None) -> str:
    """The filter in a few words, as the filter bar would say it."""
    f = f or {}
    bits = []
    if f.get("zones"):
        bits.append("zones " + ", ".join(map(str, f["zones"])))
    if f.get("wells"):
        w = list(f["wells"])
        bits.append(f"{len(w)} wells" if len(w) > 4 else "wells " + ", ".join(w))
    for c in f.get("cutoffs") or []:
        lo, hi = c.get("min"), c.get("max")
        if lo is not None and hi is not None:
            bits.append(f"{lo} <= {c['curve']} <= {hi}")
        elif lo is not None:
            bits.append(f"{c['curve']} >= {lo}")
        elif hi is not None:
            bits.append(f"{c['curve']} <= {hi}")
    for k, codes in (f.get("discrete") or {}).items():
        bits.append(f"{k} in {codes}")
    if f.get("tvdssRange"):
        bits.append(f"TVDSS {f['tvdssRange'][0]}-{f['tvdssRange'][1]} m")
    if f.get("mdRange"):
        bits.append(f"MD {f['mdRange'][0]}-{f['mdRange'][1]} m")
    if f.get("weighting") and f["weighting"] != "md":
        bits.append(f"weighting {f['weighting']}")
    if f.get("applyExclusions") is False:
        bits.append("manual exclusions ignored")
    if f.get("selections"):
        bits.append(f"{len(f['selections'])} marking rule(s)")
    return "; ".join(bits) if bits else "no filter (all samples)"
