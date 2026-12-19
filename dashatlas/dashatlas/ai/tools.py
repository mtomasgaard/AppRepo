"""Provider-neutral tool definitions: one tool per canvas operation (``Canvas`` public methods).

A provider (Copilot SDK, a scripted stand-in, a future one) turns each :class:`ToolSpec` into its
own tool type; the handler runs the validated op and answers with JSON text for the model:
the result, or the refusal with the valid choices, so the model can correct itself.
"""

from __future__ import annotations

import inspect
import json
import types
import typing
from dataclasses import dataclass
from typing import Any, Callable

from .canvas import Canvas, OpError

READ_ONLY = {"list_datasets", "describe_dataset", "list_plots", "describe_plot", "describe_widget", "get_dashboard", "summary",
             "list_app_sources", "list_app_visuals", "find", "spec_help", "validate", "peek"}
SKIP = {"columns", "check_spec", "know_source"}


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    mutates: bool
    run: Callable[[Canvas, dict], Any]


def _schema(ann: Any, name: str = "") -> dict:
    if name == "where":  # a tile's own filters: {"run": "base"} or a list of filters
        return {"anyOf": [{"type": "object"}, {"type": "array", "items": {"type": "object"}}]}
    if name == "spec":
        return {"type": "object"}
    if ann is inspect.Parameter.empty or ann is Any:
        return {}
    if isinstance(ann, str):
        ann = {"str": str, "int": int, "float": float, "bool": bool, "dict": dict, "list": list}.get(ann.split("|")[0].strip().split("[")[0], Any)
        return _schema(ann)
    origin = typing.get_origin(ann)
    if origin in (typing.Union, types.UnionType):
        opts = [a for a in typing.get_args(ann) if a is not type(None)]
        if len(opts) == 1:
            return _schema(opts[0])
        return {"anyOf": [_schema(a) for a in opts]}
    if origin in (list, tuple):
        args = typing.get_args(ann)
        return {"type": "array", **({"items": _schema(args[0])} if args else {})}
    if origin is dict or ann is dict:
        return {"type": "object"}
    return {str: {"type": "string"}, int: {"type": "integer"}, float: {"type": "number"}, bool: {"type": "boolean"},
            list: {"type": "array"}}.get(ann, {})


def catalogue() -> dict[str, ToolSpec]:
    hints_cache: dict[str, Any] = {}
    out: dict[str, ToolSpec] = {}
    for name, fn in inspect.getmembers(Canvas, inspect.isfunction):
        if name.startswith("_") or name in SKIP:
            continue
        try:
            hints_cache = typing.get_type_hints(fn)
        except Exception:  # noqa: BLE001 - fall back to the raw annotations
            hints_cache = {}
        props, required = {}, []
        for p in list(inspect.signature(fn).parameters.values())[1:]:
            s = _schema(hints_cache.get(p.name, p.annotation), p.name)
            props[p.name] = s
            if p.default is inspect.Parameter.empty:
                required.append(p.name)
        doc = inspect.getdoc(fn) or name.replace("_", " ")

        def run(cv: Canvas, args: dict, _name: str = name) -> Any:
            r = getattr(cv, _name)(**args)
            return {"spec": r[0], "fields": r[1]} if isinstance(r, tuple) else r

        out[name] = ToolSpec(name=name, description=doc, parameters={"type": "object", "properties": props, "required": required},
                             mutates=name not in READ_ONLY, run=run)
    return out


def call(cv: Canvas, spec: ToolSpec, args: dict | None) -> tuple[bool, str]:
    """Run a tool; (ok, JSON text for the model)."""
    try:
        r = spec.run(cv, dict(args or {}))
        return True, json.dumps(r, ensure_ascii=False, default=str)[:60_000]
    except OpError as exc:
        return False, json.dumps({"error": str(exc)})
    except TypeError as exc:
        return False, json.dumps({"error": f"{spec.name}: {exc}"})
