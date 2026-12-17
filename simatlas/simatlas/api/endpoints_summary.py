"""Time series: vector catalogue, series for several runs, history-match misfit."""

from __future__ import annotations

import numpy as np

from ..analysis import summary as sm
from ..encoding import nd
from ..store import StoreError
from .core import ApiError, endpoint


@endpoint(cache=True)
def vector_catalogue(api, run: str | None = None):
    p = api.require_project()
    r = p.run(run) if run else p.run()
    return sm.catalogue(r)


@endpoint(cache=True)
def series(api, vectors: list[str], runs: list[str] | None = None, history: bool = True, maxPoints: int | None = None):
    """Vectors for several runs. Per run: ``t`` (epoch ms) and per vector ``v``; history vectors
    (``...H``) are added once (from the first run that has them) when ``history``."""
    p = api.require_project()
    runs = runs or [next(iter(p.runs))]
    out_runs = {}
    hist = {}
    for rid in runs:
        try:
            r = p.run(rid)
        except StoreError as exc:
            raise ApiError(str(exc)) from None
        t = sm.epoch_ms(r)
        vals = {}
        for v in vectors:
            if r.has_vector(v):
                y = r.vector(v).astype(np.float32)
                if maxPoints:
                    tt, y = sm.downsample(t, y, maxPoints)
                    vals[v] = {"t": nd(tt, "f8"), "v": nd(y, "f4")}
                else:
                    vals[v] = {"v": nd(y, "f4")}
            if history:
                h = sm.history_name(v)
                if h and h not in hist and r.has_vector(h):
                    hy = r.vector(h).astype(np.float32)
                    if np.any(hy != 0):
                        hist[v] = {"t": nd(t, "f8"), "v": nd(hy, "f4"), "name": h}
        out_runs[rid] = {"t": nd(t, "f8"), "vectors": vals, "reportMs": nd(sm.report_ms(r), "f8")}
    units = p.run(runs[0]).units
    return {"runs": out_runs, "history": hist, "units": {v: units.get(v, "") for v in vectors},
            "labels": {v: sm.label(sm.split(v)[0]) for v in vectors}}


@endpoint(cache=True)
def hm_misfit(api, run: str | None = None, keywords: list[str] | None = None):
    p = api.require_project()
    r = p.run(run) if run else p.run()
    kws = keywords or ["WOPR", "WWPR", "WGPR", "WBHP", "WWIR"]
    m = sm.misfit(r, kws)
    return {"wells": m["wells"], "keywords": kws, "nrms": nd(m["nrms"], "f4"), "bias": nd(m["bias"], "f4"),
            "historyEndMs": m["historyEndMs"]}
