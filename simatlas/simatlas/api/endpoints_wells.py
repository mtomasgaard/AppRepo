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
