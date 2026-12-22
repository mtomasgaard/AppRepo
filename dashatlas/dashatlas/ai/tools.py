"""Provider-neutral tool definitions: one tool per canvas operation (``Canvas`` public methods).

A provider (Copilot SDK, a scripted stand-in, a future one) turns each :class:`ToolSpec` into its
own tool type; the handler runs the validated op and answers with JSON text for the model:
the result, or the refusal with the valid choices, so the model can correct itself.
"""

from __future__ import annotations

import inspect
import json
import re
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
            hint = hints_cache.get(p.name, p.annotation)
            s = _schema(hint, p.name)
            if p.default is inspect.Parameter.empty:
                required.append(p.name)
                if type(None) in typing.get_args(hint):  # must be given, and null means something (an automatic colour)
                    s = {"anyOf": [s, {"type": "null"}]}
            props[p.name] = s
        doc = inspect.getdoc(fn) or name.replace("_", " ")

        def run(cv: Canvas, args: dict, _name: str = name) -> Any:
            r = getattr(cv, _name)(**args)
            return {"spec": r[0], "fields": r[1]} if isinstance(r, tuple) else r

        out[name] = ToolSpec(name=name, description=doc, parameters={"type": "object", "properties": props, "required": required},
                             mutates=name not in READ_ONLY, run=run)
    return out


WORDS = {"integer": "a whole number", "number": "a number", "boolean": "true or false", "string": "text", "array": "a list", "object": "an object"}


def _is(v: Any, t: str) -> bool:
    if t in ("integer", "number"):
        return isinstance(v, int if t == "integer" else (int, float)) and not isinstance(v, bool)
    return isinstance(v, {"boolean": bool, "string": str, "array": list, "object": dict}.get(t, type(None)))


def _coerce(where: str, name: str, schema: dict, v: Any) -> Any:
    """v as the schema wants it; what a model plainly meant ("12" for 12, one name for a list of one) is taken"""
    options = schema.get("anyOf") or [schema]
    kinds = [s["type"] for s in options if "type" in s]
    hit = next((s for s in options if "type" in s and _is(v, s["type"])), None)
    if hit is not None:
        return [_coerce(where, name, hit["items"], x) for x in v] if hit["type"] == "array" and hit.get("items") else v
    if not kinds or name in ("where", "spec"):  # those two also come as JSON text, and say themselves what they take
        return v
    for t in kinds:
        if t == "integer" and isinstance(v, float) and v.is_integer() or t == "integer" and isinstance(v, str) and re.fullmatch(r"-?[0-9]{1,9}", v.strip()):
            return int(v)
        if t == "number" and isinstance(v, str) and re.fullmatch(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?", v.strip()):
            return float(v)
        if t == "boolean" and str(v).lower() in ("true", "false", "0", "1"):
            return str(v).lower() in ("true", "1")
        if t == "string" and _is(v, "number"):
            return json.dumps(v)
        if t in ("array", "object") and isinstance(v, str) and v.lstrip().startswith("[" if t == "array" else "{"):
            try:
                return _coerce(where, name, schema, json.loads(v))
            except json.JSONDecodeError:
                break
        if t == "array" and isinstance(v, (str, int, float)) and not isinstance(v, bool):
            return _coerce(where, name, schema, [v])
    raise OpError(f"{where}: {name} takes {' or '.join(WORDS[t] for t in kinds if t in WORDS)}, not {v!r}")


def check_args(spec: ToolSpec, args: dict | None) -> dict:
    """The arguments as the op takes them, or an OpError that names the wrong one."""
    if not isinstance(args or {}, dict):
        raise OpError(f"{spec.name}: the arguments are an object, e.g. {{\"need\": \"...\"}}")
    props, required = spec.parameters["properties"], spec.parameters["required"]
    unknown = [k for k in args or {} if k not in props]
    if unknown:
        raise OpError(f"{spec.name}: unknown argument(s) {unknown}; it takes {list(props)}")
    out = {}
    for k, v in (args or {}).items():
        if v is not None:
            out[k] = _coerce(spec.name, k, props[k], v)
        elif {"type": "null"} in props[k].get("anyOf", []):
            out[k] = None
    missing = [k for k in required if k not in out]
    if missing:
        raise OpError(f"{spec.name}: missing argument(s) {missing}; it takes {list(props)}")
    return out


def run_op(cv: Canvas, tools: dict[str, ToolSpec], op: Any, args: dict | None) -> Any:
    """One op by name, its arguments checked. Raises OpError."""
    if op not in tools:
        raise OpError(f"unknown op {op!r}; ops: {list(tools)}")
    return tools[op].run(cv, check_args(tools[op], args))


def call(cv: Canvas, tools: dict[str, ToolSpec], op: str, args: dict | None) -> tuple[bool, str]:
    """Run a tool; (ok, JSON text for the model)."""
    try:
        return True, json.dumps(run_op(cv, tools, op, args), ensure_ascii=False, default=str)[:60_000]
    except OpError as exc:
        return False, json.dumps({"error": str(exc)}, ensure_ascii=False)


def run_ops(cv: Canvas, steps: list, keep_going: bool = False) -> tuple[list[dict], int | None]:
    """Several ops in a row: (one result per step, the index of the first that failed). Stops there unless keep_going."""
    tools = catalogue()
    out, failed = [], None
    for i, st in enumerate(steps):
        op = st.get("op") if isinstance(st, dict) else None
        try:
            if op is None:
                raise OpError('each step is {"op": "...", "args": {...}}')
            out.append({"op": op, "ok": True, "result": run_op(cv, tools, op, st.get("args"))})
        except OpError as exc:
            out.append({"op": op, "ok": False, "error": str(exc)})
            failed = i if failed is None else failed
            if not keep_going:
                break
    return out, failed
