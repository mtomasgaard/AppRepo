"""Map view: pillar geometry per layer, per-column values at a step, colour ranges, cell inspection."""

from __future__ import annotations

import numpy as np

from ..analysis import maps, props
from ..encoding import nd
from ..grid import affine_fit
from ..store import StoreError
from .core import ApiError, endpoint


def _run(p, run_id):
    if run_id is None:
        return None
    try:
        return p.run(run_id)
    except StoreError as exc:
        raise ApiError(str(exc)) from None


def _step(run, step):
    if run is None:
        return 0
    n = run.nsteps
    s = int(step)
    if s < 0:
        s += n
    if not 0 <= s < n:
        raise ApiError(f"step {step} outside 0..{n - 1}")
    return s


def matching_step(run_a, step_a: int, run_b) -> int:
    """Report step of run B at (or just before) the date of run A's step."""
    d = run_a.dates[step_a]
    idx = [i for i, x in enumerate(run_b.dates) if x <= d]
    return idx[-1] if idx else 0


@endpoint(cache=True)
def map_geometry(api, k: int | None = None):
    """Pillar positions (ny+1, nx+1, 2) at layer k's depth; ``affine`` when they form a regular lattice."""
    p = api.require_project()
    g = p.grid
    kk = None if g.pillars_vertical or k is None else int(min(max(k, 0), g.nz - 1))
    px = g.pillar_xy(kk)
    origin = origin_of(p)
    return {"nx": g.nx, "ny": g.ny, "origin": origin, "pillars": nd(px - np.array(origin), "f4"),
            "affine": affine_fit(px)}


def origin_of(p) -> list[float]:
    """A round local origin: the UI works in float32 offsets from it (world = origin + local)."""
    b = p.grid.bbox
    return [float(np.floor(b["xmin"] / 1000.0) * 1000.0), float(np.floor(b["ymin"] / 1000.0) * 1000.0)]


def _map_values(api, run, prop, step, k0, k1, agg, diff, runB, refStep):
    p = api.require_project()
    r = _run(p, run)
    s = _step(r, step)
    try:
        vals, used = maps.layer_map(p, r, prop, s, k0, k1, agg)
        if diff == "step" and r is not None:
            ref, _ = maps.layer_map(p, r, prop, _step(r, refStep or 0), k0, k1, used)
            vals = vals - ref
        elif diff == "run" and r is not None and runB:
            rb = _run(p, runB)
            ref, _ = maps.layer_map(p, rb, prop, matching_step(r, s, rb), k0, k1, used)
            vals = vals - ref
    except StoreError as exc:
        raise ApiError(str(exc)) from None
    return vals, used, s


@endpoint(cache=True)
def map_values(api, prop: str, k0: int, k1: int, run: str | None = None, step: int = 0, agg: str | None = None,
               diff: str | None = None, runB: str | None = None, refStep: int | None = None):
    """Per-column values (ny, nx) for a layer range at a report step (NaN: no active cell)."""
    p = api.require_project()
    g = p.grid
    vals, used, s = _map_values(api, run, prop, step, k0, k1, agg, diff, runB, refStep)
    r = _run(p, run)
    return {"values": nd(vals.reshape(g.ny, g.nx), "f4"), "agg": used, "step": s,
            "date": r.dates[s] if r is not None else None, "stats": maps.stats(vals),
            "unit": props.unit_of(p, prop), "integer": props.is_integer(p, prop)}


@endpoint(cache=True)
def map_range(api, prop: str, k0: int, k1: int, run: str | None = None, agg: str | None = None,
              diff: str | None = None, runB: str | None = None, refStep: int | None = None):
    """A colour range that holds over time: robust 1-99 % range over a sample of report steps."""
    p = api.require_project()
    r = _run(p, run)
    steps = [0]
    if r is not None and props.is_dynamic(p, r, prop):
        n = r.nsteps
        steps = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
        if diff == "step":
            steps = [x for x in steps if x != (refStep or 0)] or [n - 1]
    chunks = []
    for s in steps:
        v, _, _ = _map_values(api, run, prop, s, k0, k1, agg, diff, runB, refStep)
        chunks.append(v[np.isfinite(v)])
    allv = np.concatenate(chunks) if chunks else np.zeros(0)
    rng = maps.robust_range(allv)
    if rng is None:
        return {"min": None, "max": None, "symmetric": bool(diff)}
    lo, hi = rng
    if diff:
        m = max(abs(lo), abs(hi)) or 1.0
        lo, hi = -m, m
    return {"min": lo, "max": hi, "symmetric": bool(diff)}


@endpoint
def cell_info(api, i: int, j: int, k: int | None = None, run: str | None = None, step: int = 0,
              k0: int | None = None, k1: int | None = None):
    """Values of one cell (or the top active cell of the column in k0..k1) and its history."""
    p = api.require_project()
    g = p.grid
    if not (0 <= i < g.nx and 0 <= j < g.ny):
        raise ApiError("outside the grid")
    ai = g.active_index
    if k is None:
        ks = range(k0 or 0, (g.nz - 1 if k1 is None else k1) + 1)
        k = next((kk for kk in ks if ai[(kk * g.ny + j) * g.nx + i] >= 0), None)
        if k is None:
            return {"i": i, "j": j, "k": None, "active": False}
    a = int(ai[(k * g.ny + j) * g.nx + i])
    if a < 0:
        return {"i": i, "j": j, "k": k, "active": False}
    r = _run(p, run)
    s = _step(r, step)
    static = {n: float(p.static(n)[a]) for n in p.static_names()}
    dyn, hist = {}, {}
    if r is not None:
        for n in r.dynamic_names():
            col = np.asarray(r.dynamic_array(n)[:, a], dtype=np.float32)
            dyn[n] = float(col[s])
            hist[n] = nd(col, "f4")
    c = g.centres[a]
    return {"i": i, "j": j, "k": k, "active": True, "index": a, "xyz": [float(c[0]), float(c[1]), float(c[2])],
            "date": r.dates[s] if r is not None else None,
            "static": static, "dynamic": dyn, "history": hist, "step": s}


@endpoint(cache=True)
def column_history(api, i: int, j: int, prop: str, k0: int, k1: int, run: str | None = None, agg: str | None = None,
                   runB: str | None = None):
    """The map value of one column (i, j) at every report step (and run B's, when given)."""
    p = api.require_project()
    g = p.grid
    if not (0 <= i < g.nx and 0 <= j < g.ny):
        raise ApiError("outside the grid")
    ai = g.active_index
    cells = [int(ai[(k * g.ny + j) * g.nx + i]) for k in range(max(0, k0), min(g.nz - 1, k1) + 1)]
    cells = [c for c in cells if c >= 0]
    used = agg or props.default_agg(prop)
    if props.is_integer(p, prop) and used == "mean":
        used = "top"
    w = np.asarray(p.static("PORV")[cells], dtype=np.float64) if cells and "PORV" in p.static_names() else None

    def series(r):
        if not cells:
            return np.zeros(0, np.float32)
        n = r.nsteps if props.is_dynamic(p, r, prop) else 1
        out = np.full(n, np.nan, dtype=np.float32)
        for s in range(n):
            v = np.array([props.values(p, r, prop, s, slice(c, c + 1))[0] for c in cells], dtype=np.float64)
            ok = np.isfinite(v)
            if not ok.any():
                continue
            if used == "mean":
                ww = w[ok] if w is not None else np.ones(ok.sum())
                out[s] = float((v[ok] * ww).sum() / max(ww.sum(), 1e-12))
            elif used == "sum":
                out[s] = float(v[ok].sum())
            elif used == "max":
                out[s] = float(v[ok].max())
            elif used == "min":
                out[s] = float(v[ok].min())
            elif used == "bottom":
                out[s] = float(v[ok][-1])
            else:
                out[s] = float(v[ok][0])
        return out

    from ..analysis.summary import report_ms

    ra = _run(p, run) or p.run()
    res = {"i": i, "j": j, "cells": len(cells), "agg": used, "unit": props.unit_of(p, prop),
           "a": {"t": nd(report_ms(ra), "f8"), "v": nd(series(ra), "f4")}}
    if runB:
        rb = _run(p, runB)
        res["b"] = {"t": nd(report_ms(rb), "f8"), "v": nd(series(rb), "f4")}
    return res
