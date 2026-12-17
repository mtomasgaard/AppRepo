"""Wells: positions, paths, types, status; per-well values at a time (map bubbles)."""

from __future__ import annotations

import numpy as np

from ..analysis import summary as sm
from ..analysis.wells import well_table
from ..encoding import nd
from .core import endpoint
from .endpoints_map import origin_of


@endpoint(cache=True)
def wells(api, run: str | None = None):
    p = api.require_project()
    r = p.run(run) if run else p.run()
    o = np.array(origin_of(p) + [0.0])
    out = []
    for w in well_table(p, r):
        out.append({**w, "open": nd(w["open"], "u1"), "exists": nd(w["exists"], "u1"),
                    "path": nd(w["path"] - o, "f4"), "head": (np.array(w["head"]) - o).tolist()})
    return {"wells": out, "origin": o[:2].tolist()}


@endpoint(cache=True)
def well_values(api, vector: str, step: int, run: str | None = None):
    """Value of a well keyword (``WOPR``, ``WOPT``, ``WWCT`` ...) for every well at a report step."""
    p = api.require_project()
    r = p.run(run) if run else p.run()
    s = step if step >= 0 else r.nsteps + step
    ms = float(sm.report_ms(r)[s])
    names = r.well_names()
    vals = np.array([np.nan if (x := sm.value_at(r, f"{vector}:{n}", ms)) is None else x for n in names], np.float32)
    f = vals[np.isfinite(vals)]
    return {"wells": names, "values": nd(vals, "f4"), "max": float(f.max()) if f.size else None,
            "unit": r.units.get(f"{vector}:{names[0]}", "") if names else ""}


@endpoint(cache=True)
def well_completions(api, well: str, run: str | None = None):
    """Connections of a well per report step and layer: 0 none, 1 open, 2 shut (matrix nsteps x nz),
    plus the cell count per layer (laterals have several connections in one layer)."""
    p = api.require_project()
    r = p.run(run) if run else p.run()
    c = r.connections
    nz = p.grid.nz
    m = np.zeros((r.nsteps, nz), dtype=np.uint8)
    n = np.zeros(nz, dtype=np.int32)
    if not c.empty:
        d = c[c["well"] == well]
        if len(d):
            st = d["step"].to_numpy()
            k = d["k"].to_numpy()
            op = d["open"].to_numpy()
            m[st[~op], k[~op]] = np.maximum(m[st[~op], k[~op]], 2)
            m[st[op], k[op]] = 1
            last = d[d["step"] == d["step"].max()]
            n = np.bincount(last["k"].to_numpy(), minlength=nz).astype(np.int32)
    from ..analysis.summary import report_ms

    return {"status": nd(m, "u1"), "cellsPerLayer": n.tolist(), "t": nd(report_ms(r), "f8"), "nz": nz,
            "zones": p.manifest.get("zones") or []}
