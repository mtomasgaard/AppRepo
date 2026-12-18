"""Ensembles: realisations of one model (runs tagged with ``ensemble`` and ``realization``).

Petroleum convention for the percentiles: P10 is the high case (exceeded with 10 % probability,
the 90th percentile), P90 the low case (10th percentile).
"""

from __future__ import annotations

import numpy as np

from ..analysis import maps, props
from ..analysis import summary as sm
from ..encoding import nd
from .core import ApiError, endpoint
from .endpoints_compare import run_kpis

STATS = ("mean", "p10", "p50", "p90", "spread", "std")
STAT_LABELS = {"mean": "mean", "p10": "P10 (high)", "p50": "P50", "p90": "P90 (low)", "spread": "P10 − P90",
               "std": "std dev"}


def _members(p, ensemble: str) -> list:
    ids = p.ensembles().get(ensemble)
    if not ids:
        raise ApiError(f"no ensemble {ensemble!r} (have {', '.join(p.ensembles()) or 'none'})")
    return [p.run(i) for i in ids]


def _percentiles(a: np.ndarray, qs) -> np.ndarray:
    """``np.nanpercentile(a, qs, axis=0)`` (linear) by one sort: NaNs sort last, so each column's
    finite values are its first ``n``. ``nanpercentile`` is ~30x slower when columns are all NaN."""
    s = np.sort(a, axis=0)
    n = (~np.isnan(a)).sum(axis=0)
    out = np.full((len(qs), a.shape[1]), np.nan)
    ok = n > 0
    top = np.maximum(n - 1, 0)
    for i, q in enumerate(qs):
        pos = (q / 100.0) * top
        lo = np.floor(pos).astype(np.intp)
        hi = np.minimum(lo + 1, top)
        vlo = np.take_along_axis(s, lo[None], 0)[0]
        vhi = np.take_along_axis(s, hi[None], 0)[0]
        out[i] = np.where(ok, vlo + (vhi - vlo) * (pos - lo), np.nan)
    return out


def _quantiles(a: np.ndarray) -> dict[str, np.ndarray]:
    """Per column of ``a`` (members x n): P10 (high), P50, P90 (low), mean, min, max; NaN-aware."""
    import warnings

    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        q = _percentiles(a, (90, 50, 10)) if a.size else np.full((3, a.shape[1]), np.nan)
        return {"p10": q[0], "p50": q[1], "p90": q[2], "mean": np.nanmean(a, axis=0),
                "min": np.nanmin(a, axis=0), "max": np.nanmax(a, axis=0), "std": np.nanstd(a, axis=0)}


@endpoint(cache=True)
def ensemble_series(api, ensemble: str, vectors: list[str], maxPoints: int = 400, members: bool = True):
    """Fan of each vector over the realisations on the first member's time axis: P10 / P50 / P90 /
    mean / min / max, the members (decimated to ``maxPoints``) and the history vector."""
    p = api.require_project()
    runs = _members(p, ensemble)
    t = sm.epoch_ms(runs[0])
    keep = np.unique(np.linspace(0, t.size - 1, min(t.size, max(8, int(maxPoints)))).astype(np.int64)) if t.size else t
    out = {}
    hist = {}
    for v in vectors:
        a = np.full((len(runs), t.size), np.nan, dtype=np.float64)
        for n, r in enumerate(runs):
            if r.has_vector(v):
                tr = sm.epoch_ms(r)
                a[n] = np.interp(t, tr, r.vector(v).astype(np.float64), left=np.nan, right=np.nan)
        if not np.isfinite(a).any():
            continue
        q = _quantiles(a)
        out[v] = {k: nd(x[keep], "f4") for k, x in q.items() if k != "std"}
        if members:
            out[v]["members"] = nd(a[:, keep], "f4")
        h = sm.history_name(v)
        if h and runs[0].has_vector(h):
            hy = runs[0].vector(h).astype(np.float32)
            if np.any(hy != 0):
                hist[v] = {"t": nd(t, "f8"), "v": nd(hy, "f4")}
    units = runs[0].units
    return {"ensemble": ensemble, "members": [r.id for r in runs], "t": nd(t[keep], "f8"), "vectors": out,
            "history": hist, "units": {v: units.get(v, "") for v in vectors},
            "labels": {v: sm.label(sm.split(v)[0]) for v in vectors}}


def _member_maps(p, runs, prop, step_ms, k0, k1, agg):
    g = p.grid
    a = np.full((len(runs), g.nx * g.ny), np.nan, dtype=np.float32)
    used = agg
    for n, r in enumerate(runs):
        rep = sm.report_ms(r)
        s = int(max(0, np.searchsorted(rep, step_ms + 43_200_000, side="right") - 1))
        a[n], used = maps.layer_map(p, r, prop, s, k0, k1, agg)
    return a, used


def _stat(a: np.ndarray, stat: str) -> np.ndarray:
    if stat not in STATS:
        raise ApiError(f"stat must be one of {', '.join(STATS)}")
    q = _quantiles(a.astype(np.float64))
    if stat == "spread":
        return (q["p10"] - q["p90"]).astype(np.float32)
    return q[stat].astype(np.float32)


@endpoint(cache=True)
def ensemble_map(api, ensemble: str, prop: str, k0: int, k1: int, step: int = 0, agg: str | None = None,
                 stat: str = "mean"):
    """Per-column statistic over the realisations at the date of the first member's report ``step``."""
    p = api.require_project()
    g = p.grid
    runs = _members(p, ensemble)
    rep = sm.report_ms(runs[0])
    s = max(0, min(int(step), rep.size - 1))
    a, used = _member_maps(p, runs, prop, float(rep[s]), k0, k1, agg)
    v = _stat(a, stat)
    return {"values": nd(v.reshape(g.ny, g.nx), "f4"), "agg": used, "step": s, "date": runs[0].dates[s],
            "stats": maps.stats(v), "unit": props.unit_of(p, prop), "integer": False, "stat": stat,
            "statLabel": STAT_LABELS[stat], "members": len(runs)}


@endpoint(cache=True)
def ensemble_map_range(api, ensemble: str, prop: str, k0: int, k1: int, agg: str | None = None, stat: str = "mean"):
    """A colour range for the statistic that holds over time (robust range over a few report steps)."""
    p = api.require_project()
    runs = _members(p, ensemble)
    rep = sm.report_ms(runs[0])
    n = rep.size
    steps = sorted({0, n // 3, (2 * n) // 3, n - 1}) if props.is_dynamic(p, runs[0], prop) else [0]
    if stat in ("spread", "std"):
        steps = [x for x in steps if x > 0] or [n - 1]
    chunks = []
    for s in steps:
        a, _ = _member_maps(p, runs, prop, float(rep[s]), k0, k1, agg)
        v = _stat(a, stat)
        chunks.append(v[np.isfinite(v)])
    rng = maps.robust_range(np.concatenate(chunks) if chunks else np.zeros(0))
    if rng is None:
        return {"min": None, "max": None, "symmetric": False}
    lo, hi = rng
    if stat in ("spread", "std"):
        lo = 0.0
    return {"min": lo, "max": hi, "symmetric": False}


@endpoint(cache=True)
def ensemble_kpis(api, ensemble: str):
    """The key figures of every realisation with P10 / P50 / P90 per figure."""
    p = api.require_project()
    runs = _members(p, ensemble)
    k = run_kpis(api, runs=[r.id for r in runs])
    keys = list(k["runs"][0]["kpis"].keys()) if k["runs"] else []
    table = {}
    for key in keys:
        vals = np.array([np.nan if r["kpis"].get(key) is None else float(r["kpis"][key]) for r in k["runs"]], np.float64)
        if not np.isfinite(vals).any():
            continue
        q = _quantiles(vals[:, None])
        table[key] = {"values": nd(vals.astype(np.float32), "f4"),
                      **{s: float(q[s][0]) for s in ("p10", "p50", "p90", "mean", "min", "max")}}
    return {"ensemble": ensemble, "members": [r.id for r in runs], "names": [r.name for r in runs],
            "kpis": table, "units": k["units"]}
