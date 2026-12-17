"""Cross sections: geometry along a map polyline, a grid row / column or a chain of wells; values at a step."""

from __future__ import annotations

import json
from collections import OrderedDict

import numpy as np

from ..analysis import maps, props, section
from ..analysis.wells import well_table
from ..encoding import nd
from ..store import StoreError
from .core import ApiError, endpoint
from .endpoints_map import _run, _step, matching_step, origin_of

_GEOM: OrderedDict = OrderedDict()


def _geometry(api, mode: str, points, axis, index, wells, run):
    """Section geometry (world coordinates), memoised per project generation and path."""
    key = (str(api.require_project().path), api.generation, mode, json.dumps(points), axis, index, json.dumps(wells), run)
    hit = _GEOM.get(key)
    if hit is not None:
        _GEOM.move_to_end(key)
        return hit
    p = api.require_project()
    g = p.grid
    ox, oy = origin_of(p)
    try:
        if mode == "index":
            if axis not in ("i", "j"):
                raise ApiError("axis is 'i' or 'j'")
            geo = section.along_index(g, axis, int(index or 0))
        elif mode == "wells":
            r = _run(p, run) or p.run()
            table = {w["name"]: w for w in well_table(p, r)}
            missing = [w for w in (wells or []) if w not in table]
            if missing:
                raise ApiError(f"unknown wells: {', '.join(missing)}")
            if len(wells or []) < 2:
                raise ApiError("pick at least two wells")
            pts = []
            for name in wells:
                w = table[name]
                xy = w["path"][:, :2] if w["path"].shape[0] else np.array([w["head"][:2]])
                # a horizontal well contributes its heel and toe, a vertical one its head
                pts.extend([xy[0], xy[-1]] if w["kind"] == "horizontal" and len(xy) > 1 else [xy.mean(0)])
            geo = section.polyline(g, np.array(pts))
        else:
            pts = np.asarray(points or [], dtype=np.float64).reshape(-1, 2) + np.array([ox, oy])
            geo = section.polyline(g, pts)
    except ValueError as exc:
        raise ApiError(str(exc)) from None
    _GEOM[key] = geo
    while len(_GEOM) > 16:
        _GEOM.popitem(last=False)
    return geo


@endpoint(cache=True)
def section_geometry(api, mode: str = "line", points: list | None = None, axis: str | None = None,
                     index: int | None = None, wells: list[str] | None = None, run: str | None = None):
    """Trapezoids (segments S x layers nz) along the section: distances d0/d1 (S), top and bottom depths
    at entry / exit zt0, zt1, zb0, zb1 (nz x S), column I/J; the path on the map (local) and the wells
    near it as (distance, depth) points."""
    p = api.require_project()
    geo = _geometry(api, mode, points, axis, index, wells, run)
    ox, oy = origin_of(p)
    r = _run(p, run) or p.run()
    tol = 1.5 * section.Locator(p.grid.pillar_xy(p.grid.nz // 2)).cell
    near = section.project_wells(geo["path"], well_table(p, r), tol) if geo["S"] else []
    f4 = lambda a: nd(np.asarray(a, dtype=np.float32), "f4")  # noqa: E731
    active = (geo["cells"] >= 0).astype(np.uint8)
    return {
        "S": geo["S"], "nz": geo["nz"], "length": geo["length"], "zmin": geo["zmin"], "zmax": geo["zmax"],
        "path": f4(np.asarray(geo["path"]) - np.array([ox, oy])), "vertices": f4(geo["vertices"]),
        "d0": f4(geo["d0"]), "d1": f4(geo["d1"]), "I": nd(geo["I"], "i4"), "J": nd(geo["J"], "i4"),
        "zt0": f4(geo["zt0"]), "zt1": f4(geo["zt1"]), "zb0": f4(geo["zb0"]), "zb1": f4(geo["zb1"]),
        "active": nd(active, "u1"), "zones": p.manifest.get("zones") or [],
        "wells": [{"name": w["name"], "type": w["type"], "kind": w["kind"], "d": f4(w["d"]), "z": f4(w["z"]),
                   "near": nd(w["near"], "u1"), "minOff": w["minOff"]} for w in near],
    }


def _cell_values(api, geo, prop, run, step, diff, runB, refStep):
    p = api.require_project()
    cells = geo["cells"]
    act = cells >= 0
    out = np.full(cells.shape, np.nan, dtype=np.float32)
    if not act.any():
        return out
    idx, inv = np.unique(cells[act], return_inverse=True)
    r = _run(p, run)
    s = _step(r, step)

    def at(rr, ss):
        return np.asarray(props.values(p, rr, prop, ss, idx), dtype=np.float32)

    try:
        v = at(r, s)
        if diff == "step" and r is not None:
            v = v - at(r, _step(r, refStep or 0))
        elif diff == "run" and r is not None and runB:
            rb = _run(p, runB)
            v = v - at(rb, matching_step(r, s, rb))
    except StoreError as exc:
        raise ApiError(str(exc)) from None
    out[act] = v[inv]
    return out


@endpoint(cache=True)
def section_values(api, prop: str, mode: str = "line", points: list | None = None, axis: str | None = None,
                   index: int | None = None, wells: list[str] | None = None, run: str | None = None,
                   step: int = 0, diff: str | None = None, runB: str | None = None, refStep: int | None = None):
    """Cell values (nz x S, NaN: no active cell) along the section at a report step."""
    p = api.require_project()
    geo = _geometry(api, mode, points, axis, index, wells, run)
    v = _cell_values(api, geo, prop, run, step, diff, runB, refStep)
    r = _run(p, run)
    s = _step(r, step)
    return {"values": nd(v, "f4"), "step": s, "date": r.dates[s] if r is not None else None,
            "unit": props.unit_of(p, prop), "integer": props.is_integer(p, prop), "stats": maps.stats(v.ravel())}


@endpoint(cache=True)
def section_range(api, prop: str, mode: str = "line", points: list | None = None, axis: str | None = None,
                  index: int | None = None, wells: list[str] | None = None, run: str | None = None,
                  diff: str | None = None, runB: str | None = None, refStep: int | None = None):
    """A colour range for the section that holds over time (robust 1-99 % over sampled steps)."""
    p = api.require_project()
    geo = _geometry(api, mode, points, axis, index, wells, run)
    r = _run(p, run)
    steps = [0]
    if r is not None and props.is_dynamic(p, r, prop):
        n = r.nsteps
        steps = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
        if diff == "step":
            steps = [x for x in steps if x != (refStep or 0)] or [n - 1]
    chunks = [v[np.isfinite(v)] for v in (_cell_values(api, geo, prop, run, s, diff, runB, refStep).ravel()
                                          for s in steps)]
    allv = np.concatenate(chunks) if chunks else np.zeros(0)
    rng = maps.robust_range(allv)
    if rng is None:
        return {"min": None, "max": None, "symmetric": bool(diff)}
    lo, hi = rng
    if diff:
        m = max(abs(lo), abs(hi)) or 1.0
        lo, hi = -m, m
    return {"min": lo, "max": hi, "symmetric": bool(diff)}
