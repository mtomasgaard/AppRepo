"""3D-grid endpoints: load a corner-point grid, map layers, 3D shell, blocked wells
and logs-vs-grid comparison. Wire types: frontend/src/lib/api/types.grid.ts.

xtgeo is optional. This module never imports it at import time; every endpoint
fails with a clear message when it is missing (see logatlas.grid.model).

Indices on the wire are 1-based (I, J, K as in RMS / Eclipse); K ranges are
1-based inclusive pairs ``[k0, k1]``. Depths are TVDSS in metres, positive down.
Map / mesh coordinates are float32 offsets from the grid ``origin`` [x0, y0].
"""

from __future__ import annotations

import functools
import json
import os

import numpy as np

from ..encoding import nd
from ..grid.model import XTGEO_MISSING, GridError, GridModel, load_grid, xtgeo_available
from ..model import Filter
from .core import ApiError, endpoint


def _grid_errors(fn):
    """Turn expected grid problems into user-facing ApiErrors; require xtgeo first
    (checked without importing it; the import happens where it is used)."""

    @functools.wraps(fn)
    def wrapper(api, **params):
        if not xtgeo_available():
            raise ApiError(XTGEO_MISSING)
        try:
            return fn(api, **params)
        except GridError as exc:
            raise ApiError(str(exc)) from exc

    return wrapper


def _grid(api) -> GridModel:
    project = api.require_project()
    if project.grid is None:
        raise ApiError("No 3D grid is loaded. Load one first (grid_load).")
    return project.grid


def _resolve(path: str | None, base: str | None) -> str | None:
    if not path:
        return path
    path = os.path.expanduser(str(path))
    if not os.path.isabs(path) and base:
        path = os.path.join(base, path)
    return os.path.abspath(path)


def _k_pair(k0: int, k1: int) -> list[int]:
    return [k0 + 1, k1]


def _codes(model: GridModel, name: str | None) -> list[dict]:
    if not name:
        return []
    p = model.prop(name)
    return [{"code": c, "name": n} for c, n in sorted(p.codes.items())] if p.discrete else []


# ------------------------------------------------------------------- loading
_PREFETCH = "gridPrefetch"  # api.state key: (project, spec key, GridModel) read ahead by grid_prefetch


def _load_spec(api, geometry=None, properties=None, zones=None, name=None) -> dict:
    """The grid to load: the arguments, else what the project manifest declares, with paths
    resolved against the project folder."""
    project = api.require_project()
    if geometry is None:
        spec = dict(project.meta.get("grid") or {})
        if not spec.get("geometry"):
            raise ApiError("This project declares no 3D grid; give a grid geometry file to load.")
        if properties is not None:
            spec["properties"] = properties
        if zones is not None:
            spec["zones"] = zones
    else:
        spec = {"geometry": geometry, "properties": properties or [], "zones": zones}
    if name:
        spec["name"] = name
    base = project.path if project.path and os.path.isdir(project.path) else (
        os.path.dirname(project.path) if project.path else None
    )
    spec["geometry"] = _resolve(spec["geometry"], base)
    spec["properties"] = [
        {**p, "file": _resolve(p.get("file"), base)} for p in (spec.get("properties") or [])
        if isinstance(p, dict)
    ]
    return spec


def _spec_key(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, default=str)


@endpoint
@_grid_errors
def grid_prefetch(api):
    """Read the project's declared grid ahead of ``grid_load`` without changing the project.

    Not state-changing, so it runs beside the other (reading) calls instead of holding them
    back: the UI starts it when a project with a declared grid opens, then ``grid_load``
    (state-changing, a moment) attaches what was read. Returns ``{"ready": true}``, or
    ``{"ready": false, "reason"}`` when the project declares no grid or one is loaded already.
    """
    project = api.require_project()
    if project.grid is not None:
        return {"ready": False, "reason": "loaded"}
    if not (project.meta.get("grid") or {}).get("geometry"):
        return {"ready": False, "reason": "no grid declared"}
    spec = _load_spec(api)
    key = _spec_key(spec)
    hit = api.state.get(_PREFETCH)
    if not (hit and hit[0] is project and hit[1] == key):
        api.state[_PREFETCH] = (project, key, load_grid(spec, project))
    return {"ready": True}


@endpoint(mutates=True)
@_grid_errors
def grid_load(api, geometry: str | None = None, properties: list | None = None, zones: list | None = None,
              name: str | None = None):
    """Load a 3D grid into the open project and return its GridSummary.

    Without arguments, loads what the project manifest declares
    (``project.meta["grid"]``). Relative paths resolve against the project folder. A grid
    read ahead by ``grid_prefetch`` for the same files is attached without reading them again.
    """
    project = api.require_project()
    spec = _load_spec(api, geometry, properties, zones, name)
    hit = api.state.pop(_PREFETCH, None)
    if hit and hit[0] is project and hit[1] == _spec_key(spec):
        model = hit[2]
    else:
        model = load_grid(spec, project)
    project.grid = model
    api.invalidate()
    _prelocate_in_background(model, project)
    return model.summary()


def _prelocate_in_background(model, project) -> None:
    """Locate every sample in the new grid in a background thread (``grid/wells.py: prelocate``),
    so Grid QC and modelling do not wait for it; a request that comes first waits for it instead
    of locating the same samples again."""
    import logging
    import threading

    from ..grid.wells import prelocate

    def run():
        try:
            prelocate(model, project)
        except Exception as exc:  # noqa: BLE001 - an optimisation: the request locates instead
            logging.getLogger(__name__).info("background cell location failed: %s", exc)

    threading.Thread(target=run, name="logatlas-prelocate", daemon=True).start()


@endpoint(mutates=True)
@_grid_errors
def grid_unload(api):
    """Remove the 3D grid from the project."""
    project = api.require_project()
    project.grid = None
    api.invalidate()
    return {"unloaded": True}


@endpoint(mutates=True)
@_grid_errors
def grid_property_remove(api, name: str):
    """Forget a grid property (files on disk are not touched). Returns the GridSummary."""
    from ..workflow.chain import forget_properties

    model = _grid(api)
    model.remove_property(name)
    forget_properties(api, [name])
    api.invalidate()
    return model.summary()


@endpoint
@_grid_errors
def grid_property_export(api, name: str, path: str, format: str | None = None):
    """Write a property to ``path`` as ROFF (RMS / Petrel) or GRDECL (Eclipse keyword include).

    ``format`` is 'roff' or 'grdecl'; by default taken from the file extension (.roff, else
    grdecl). A relative path is written inside the project folder.
    """
    project = api.require_project()
    model = _grid(api)
    if not path:
        raise ApiError("Choose a file to export to.")
    if not os.path.isabs(path) and project.path:
        path = os.path.join(project.path, path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return {"path": model.export_property(name, path, format), "format": (format or ("roff" if path.lower().endswith(".roff") else "grdecl")).lower()}


@endpoint
@_grid_errors
def grid_summary(api):
    """GridSummary of the loaded grid, or null when none is loaded."""
    project = api.require_project()
    return project.grid.summary() if project.grid is not None else None


# --------------------------------------------------------------- map / 3D
@endpoint(cache=True)
@_grid_errors
def grid_layer(api, property: str | None = None, k: int | None = None, kRange: list | None = None,
               zone: str | None = None, stat: str = "mean"):
    """Map layer: one quad per grid column (top face) with a value.

    ``stat``: mean (cell value for a single layer; dz-weighted mean, or most
    frequent code for discrete, over a range), isochore (m), top (TVDSS, m).
    """
    from ..grid.geometry import layer_map

    model = _grid(api)
    k0, k1 = model.k_range(zone, kRange, k)
    prop = model.prop(property) if property else None
    res = layer_map(model, prop if stat == "mean" else None, k0, k1, stat)
    n = int(res["values"].size)
    return {
        "property": property if stat == "mean" else None,
        "stat": stat,
        "kRange": _k_pair(k0, k1),
        "zone": zone,
        "origin": list(model.origin),
        "n": n,
        "quads": nd(res["quads"], "f4"),
        "values": nd(res["values"], "f4"),
        "ij": nd(res["ij"], "i4"),
        "kind": "discrete" if res["discrete"] else "continuous",
        "codes": _codes(model, property) if stat == "mean" else [],
        "valueRange": res["valueRange"],
    }


@endpoint(cache=True)
@_grid_errors
def grid_mesh(api, property: str | None = None, zone: str | None = None, kRange: list | None = None,
              iRange: list | None = None, jRange: list | None = None, valueRange: list | None = None,
              codes: list | None = None, maxTriangles: int = 1_500_000):
    """3D shell: outer faces of the selected active cells as a triangle mesh.

    Selection = active cells in the zone / K range and the I, J ranges, and with
    the property inside ``valueRange`` (continuous) or ``codes`` (discrete).
    Refuses (user error) above ``maxTriangles``.
    """
    from ..grid.geometry import selection_mask, shell_mesh

    model = _grid(api)
    kr = model.k_range(zone, kRange)
    ir = model.index_range(0, iRange)
    jr = model.index_range(1, jRange)
    prop = model.prop(property) if property else None
    if (valueRange is not None or codes is not None) and prop is None:
        raise ApiError("A value range or code selection needs a property.")
    vr = None
    if valueRange is not None:
        if len(valueRange) != 2:
            raise ApiError("valueRange must be [min, max] (either may be null).")
        vr = (valueRange[0], valueRange[1])
    sel = selection_mask(model, kr, ir, jr, prop, vr, codes)
    m = shell_mesh(model, sel, prop, max_triangles=int(min(maxTriangles, 5_000_000)))
    return {
        "property": property,
        "origin": list(model.origin),
        "kRange": _k_pair(*kr), "iRange": _k_pair(*ir), "jRange": _k_pair(*jr),
        "nCells": m["nCells"],
        "nFaces": m["nFaces"],
        "nTriangles": m["nTriangles"],
        "vertices": nd(m["vertices"], "f4"),
        "indices": nd(m["indices"], "u4"),
        "values": nd(m["values"], "f4") if m["values"] is not None else None,
        "faceCell": nd(m["faceCell"], "u4"),
        "faceKind": nd(m["faceKind"], "u1"),
        "kind": "discrete" if prop is not None and prop.discrete else "continuous",
        "codes": _codes(model, property),
        "valueRange": m["valueRange"],
    }


@endpoint(cache=True)
@_grid_errors
def grid_outline(api, zone: str | None = None, kRange: list | None = None):
    """Map-view boundary rings of the active grid (absolute X/Y), for the well map."""
    from ..grid.geometry import outline

    model = _grid(api)
    k0, k1 = model.k_range(zone, kRange)
    rings = outline(model, k0, k1)
    return {
        "kRange": _k_pair(k0, k1),
        "rings": [{"xy": nd(r["xy"], "f8"), "hole": bool(r["hole"])} for r in rings],
    }


# --------------------------------------------------------------- logs vs grid
def _methods(methods) -> dict | None:
    if methods is None:
        return None
    if not isinstance(methods, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in methods.items()):
        raise ApiError('methods must look like {"KLOGH": "geometric"}.')
    return methods


@endpoint(cache=True)
@_grid_errors
def grid_vertical_profile(api, property: str, zone: str | None = None, kRange: list | None = None,
                          blocked: bool = True, filter: dict | None = None, methods: dict | None = None):
    """Per-layer statistics of a property (mean/p10/p50/p90 or code proportions),
    with the blocked-well counterpart when the property is linked to a log curve.

    The blocked side uses the samples passing ``filter`` (wells, cutoffs such as INCL / TVDUNC,
    exclusions, weighting-independent) and the per-curve averaging ``methods``."""
    from ..grid.wells import vertical_profile

    model = _grid(api)
    k0, k1 = model.k_range(zone, kRange)
    prop = model.prop(property)
    v = vertical_profile(model, prop, k0, k1, api.project, blocked=blocked, flt=Filter.from_dict(filter),
                         methods=_methods(methods))
    out = {
        "property": prop.name,
        "kind": v["kind"],
        "kRange": _k_pair(k0, k1),
        "k": nd(v["k"], "i4"),
        "zone": v["zone"],
        "tvdss": nd(v["tvdss"], "f4"),
        "n": nd(v["n"], "i4"),
    }
    if prop.discrete:
        out["codes"] = v["codes"]
        out["fraction"] = nd(v["fraction"], "f4")
    else:
        out.update({key: nd(v[key], "f4") for key in ("mean", "p10", "p50", "p90")})
    b = v.get("blocked")
    if b is not None:
        out["blocked"] = {
            "curve": b["curve"],
            "n": nd(b["n"], "i4"),
            **({"fraction": nd(b["fraction"], "f4")} if prop.discrete
               else {"mean": nd(b["mean"], "f4"), "method": b["method"]}),
        }
    else:
        out["blocked"] = None
    return out


@endpoint(cache=True)
@_grid_errors
def grid_blocked_wells(api, curves: list | None = None, filter: dict | None = None, methods: dict | None = None):
    """Blocked wells: log curves upscaled into the penetrated cells, with the grid
    property values of those cells and the well-zone vs grid-zone agreement.

    ``curves`` defaults to the log curves linked to grid properties. ``methods`` maps a
    continuous curve to its averaging ("arithmetic" | "geometric" | "harmonic"); the default
    is geometric for log-scale curves, arithmetic otherwise. ``methods`` in the result
    reports what was used per curve.
    """
    from ..grid.wells import BLOCKING_METHOD, block_wells

    model = _grid(api)
    project = api.project
    if curves is None:
        curves = [p.curve for p in model.props.values() if p.curve in project.curves]
    unknown = [c for c in curves if c not in project.curves]
    if unknown:
        raise ApiError(f"Unknown curve(s): {', '.join(unknown)}.")
    b = block_wells(model, project, list(curves), Filter.from_dict(filter), _methods(methods))
    c = b.cells
    ii, jj, kk = (c[a].to_numpy(dtype=np.int64) for a in ("I", "J", "K"))
    return {
        "wells": list(project.wells),
        "curves": list(dict.fromkeys(curves)),
        "properties": list(model.props),
        "method": BLOCKING_METHOD,
        "methods": b.methods,
        "location": b.location,
        "zoneAgreement": b.zone_agreement,
        "nCells": int(len(c)),
        "cells": {
            "well": nd(c["WELL"].cat.codes.to_numpy(), "i2"),
            "i": nd(ii + 1, "i4"), "j": nd(jj + 1, "i4"), "k": nd(kk + 1, "i4"),
            "md": nd(c["MD"].to_numpy(), "f4"),
            "mdTop": nd(c["MD_TOP"].to_numpy(), "f4"),
            "mdBase": nd(c["MD_BASE"].to_numpy(), "f4"),
            "x": nd(c["X"].to_numpy(), "f8"),
            "y": nd(c["Y"].to_numpy(), "f8"),
            "tvdss": nd(c["TVDSS"].to_numpy(), "f4"),
            "nSamples": nd(c["N"].to_numpy(), "i4"),
            "logZone": nd(c["LOG_ZONE"].to_numpy(), "i2"),
            "gridZone": nd(c["GRID_ZONE"].to_numpy(), "i2"),
        },
        "logs": {cv: nd(c[cv].to_numpy(), "f4") for cv in dict.fromkeys(curves)},
        "grid": {name: nd(p.values[ii, jj, kk], "f4") for name, p in model.props.items()},
    }


@endpoint(cache=True)
@_grid_errors
def grid_compare(api, property: str, curve: str | None = None, filter: dict | None = None, bins: int = 40,
                 methods: dict | None = None):
    """Logs vs blocked logs vs grid property: histograms/CDFs on shared edges (or code
    proportions), summary statistics, per-zone means and blocked-vs-grid pairs.

    ``curve`` defaults to the property's linked log curve. Zones come from
    ``filter.zones`` (logs by the zone log, blocked cells and grid cells by grid zone).
    """
    from ..grid.wells import compare

    model = _grid(api)
    prop = model.prop(property)
    curve = curve or prop.curve
    if not curve:
        raise ApiError(f"Property {property} is not linked to a log curve; choose the curve to compare with.")
    bins = int(min(max(bins, 5), 200))
    r = compare(model, api.project, curve, prop, Filter.from_dict(filter), bins=bins, methods=_methods(methods))
    if r["kind"] == "continuous":
        pairs = r["pairs"]
        r["pairs"] = {**pairs, "x": nd(pairs["x"], "f4"), "y": nd(pairs["y"], "f4"), "well": nd(pairs["well"], "i2")}
    return r
