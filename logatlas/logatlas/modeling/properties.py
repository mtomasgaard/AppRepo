"""Bookkeeping of modelling results held as grid properties.

A modelling result is an ordinary ``GridProp`` (origin 'computed') whose
``meta`` records how it was made::

    {"source": "modeling", "kind": "continuous" | "facies",
     "role": "property" | "realization" | "mean" | "std" | "p10" | "p50" | "p90"
             | "probability" | "mode" | "krigingStd",
     "set": <realisation-set name> | None, "realization": <0-based index> | None,
     "curve": <log curve> | None,
     "intervals": {<interval label>: {kRange, algorithm, seed, created, params}}}

A *realisation set* is every property with the same ``meta.set``; other parts
of the app (and other agents) can therefore list a set's members without
knowing any naming convention.
"""

from __future__ import annotations

import os

from .variogram import ModelingError


def is_modeling(prop) -> bool:
    return prop.origin == "computed" and prop.meta.get("source") == "modeling"


def set_members(model, set_name: str) -> list:
    return [p for p in model.props.values() if is_modeling(p) and p.meta.get("set") == set_name]


def listing(model, qc_names=()) -> dict:
    """``{properties, sets}`` of the modelling results on the grid."""
    props, sets = [], {}
    for p in model.props.values():
        if not is_modeling(p):
            continue
        m = p.meta
        props.append({
            "name": p.name, "kind": "facies" if p.discrete else "continuous", "role": m.get("role"),
            "set": m.get("set"), "realization": m.get("realization"), "curve": m.get("curve"),
            "derivedFrom": m.get("derivedFrom"),
            "label": m.get("label"),
            "isSummary": bool(m.get("summary")),
            "intervals": [
                {"interval": label, "kRange": v.get("kRange"), "algorithm": v.get("algorithm"), "seed": v.get("seed"),
                 "created": v.get("created"), "nRealizations": v.get("nRealizations")}
                for label, v in (m.get("intervals") or {}).items()
            ],
            "hasQc": p.name in qc_names,
        })
        if m.get("set"):
            s = sets.setdefault(m["set"], {"name": m["set"], "kind": None, "summaries": {}, "realizations": []})
            if m.get("role") == "realization":
                s["realizations"].append(p.name)
                s["kind"] = "facies" if p.discrete else "continuous"
            else:
                s["summaries"][p.name[len(m["set"]) + 1:] if p.name.startswith(m["set"] + "_") else m.get("role")] = p.name
    for s in sets.values():
        s["realizations"].sort()
        if s["kind"] is None:
            s["kind"] = "facies" if "mode" in s["summaries"] else "continuous"
    return {"properties": props, "sets": list(sets.values())}


def _targets(model, name: str) -> list:
    """The property ``name``, or every member of the realisation set ``name``."""
    members = set_members(model, name)
    if members:
        return members
    prop = model.props.get(name)
    if prop is None:
        raise ModelingError(f"The grid has no modelling result or realisation set named {name!r}.")
    if not is_modeling(prop):
        raise ModelingError(f"{name!r} was not made by the modelling engine; use the grid property tools for it.")
    return [prop]


def remove(model, name: str, qc: dict) -> list[str]:
    """Remove a modelling result, or a whole realisation set. Returns the removed names."""
    names = [p.name for p in _targets(model, name)]
    for n in names:
        model.remove_property(n)
        qc.pop(n, None)
    return names


def rename(model, name: str, new_name: str, qc: dict) -> dict[str, str]:
    """Rename a modelling result; for a realisation set the common prefix of all members."""
    new_name = str(new_name or "").strip()
    if not new_name:
        raise ModelingError("The new name is empty.")
    targets = _targets(model, name)
    is_set = bool(set_members(model, name))
    mapping = {p.name: (new_name + p.name[len(name):] if is_set and p.name.startswith(name) else new_name) for p in targets}
    clash = [n for n in mapping.values() if n in model.props and n not in mapping]
    if clash or len(set(mapping.values())) != len(mapping):
        raise ModelingError(f"A property named {', '.join(clash) or new_name} already exists.")
    for p in targets:
        meta = dict(p.meta)
        if is_set:
            meta["set"] = new_name
        model.remove_property(p.name)
        model.add_property(mapping[p.name], p.values, discrete=p.discrete, codes=p.codes, curve=p.curve, meta=meta)
        if p.name in qc:
            qc[mapping[p.name]] = qc.pop(p.name)
    return mapping


def export(model, names: list[str], directory: str, fmt: str = "roff") -> list[dict]:
    """Write properties (or all members of realisation sets) to ``directory`` as ROFF or
    GRDECL files named after the properties."""
    fmt = str(fmt or "roff").lower()
    if fmt not in ("roff", "grdecl"):
        raise ModelingError("Export format must be 'roff' or 'grdecl'.")
    if not names:
        raise ModelingError("Choose the properties to export.")
    out_names: list[str] = []
    for n in names:
        members = set_members(model, n)
        if members:
            out_names += [p.name for p in members]
        elif n in model.props:
            out_names.append(n)
        else:
            raise ModelingError(f"The grid has no property or realisation set named {n!r}.")
    os.makedirs(directory, exist_ok=True)
    files = []
    for n in dict.fromkeys(out_names):
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in n)
        path = os.path.join(directory, f"{safe}.{fmt}")
        files.append({"property": n, "path": model.export_property(n, path, fmt)})
    return files
