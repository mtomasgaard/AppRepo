"""Map view numbers: one value per grid column for a layer or a layer range at a report step.

Active cells are in natural order, so layers k0..k1 are one contiguous slice of the active index and
only that slice is read from the memory-mapped arrays. Within a layer every column occurs at most
once, so a per-layer loop with fancy indexing aggregates in O(cells) without sorting.
"""

from __future__ import annotations

import numpy as np

from ..store import Project, Run
from . import props

AGGS = ("mean", "sum", "max", "min", "top", "bottom")


def column_values(project: Project, cell_values: np.ndarray, k0: int, k1: int, agg: str = "mean",
                  weights: np.ndarray | None = None, offset: int | None = None) -> np.ndarray:
    """(ny*nx,) f4 per-column aggregate of ``cell_values`` over layers k0..k1 (NaN where no cell).

    ``cell_values`` covers the active-index range of layers k0..k1 (``offset`` = its first index,
    default ``layer_offsets[k0]``); ``weights`` (same range) weight the mean (pore volume).
    """
    g = project.grid
    ncol = g.nx * g.ny
    base = int(g.layer_offsets[k0]) if offset is None else offset
    col = g.column
    if agg not in AGGS:
        raise ValueError(f"agg must be one of {AGGS}")
    if agg in ("mean", "sum"):
        acc = np.zeros(ncol, dtype=np.float64)
        cnt = np.zeros(ncol, dtype=np.float64)
        for k in range(k0, k1 + 1):
            s = g.layer_slice(k)
            if s.stop == s.start:
                continue
            c = col[s]
            v = np.asarray(cell_values[s.start - base:s.stop - base], dtype=np.float64)
            ok = np.isfinite(v)
            w = np.asarray(weights[s.start - base:s.stop - base], dtype=np.float64) if weights is not None else 1.0
            w = np.where(ok, w, 0.0)
            acc[c] += np.where(ok, v, 0.0) * (w if agg == "mean" else 1.0)
            cnt[c] += w if agg == "mean" else ok
        with np.errstate(invalid="ignore", divide="ignore"):
            out = acc / cnt if agg == "mean" else np.where(cnt > 0, acc, np.nan)
        return out.astype(np.float32)
    out = np.full(ncol, np.nan, dtype=np.float32)
    ks = range(k0, k1 + 1) if agg != "bottom" else range(k1, k0 - 1, -1)
    for k in ks:
        s = g.layer_slice(k)
        if s.stop == s.start:
            continue
        c = col[s]
        v = np.asarray(cell_values[s.start - base:s.stop - base], dtype=np.float32)
        if agg == "max":
            out[c] = np.fmax(out[c], v)
        elif agg == "min":
            out[c] = np.fmin(out[c], v)
        else:  # top / bottom: first finite value met
            cur = out[c]
            out[c] = np.where(np.isnan(cur), v, cur)
    return out


def layer_map(project: Project, run: Run | None, name: str, step: int, k0: int, k1: int, agg: str | None = None):
    g = project.grid
    k0, k1 = max(0, min(k0, k1)), min(g.nz - 1, max(k0, k1))
    agg = agg or props.default_agg(name)
    sl = g.layer_range(k0, k1)
    v = props.values(project, run, name, step, sl)
    w = None
    if agg == "mean" and not props.is_integer(project, name) and "PORV" in project.static_names():
        w = np.asarray(project.static("PORV")[sl])
    if props.is_integer(project, name) and agg == "mean":
        agg = "top"
    return column_values(project, v, k0, k1, agg, w), agg


def robust_range(a: np.ndarray, lo: float = 1.0, hi: float = 99.0) -> tuple[float, float] | None:
    a = a[np.isfinite(a)]
    if a.size == 0:
        return None
    if a.size > 400_000:
        a = a[:: a.size // 200_000]
    p0, p1 = np.percentile(a, [lo, hi])
    if p1 <= p0:
        p0, p1 = float(a.min()), float(a.max())
    return float(p0), float(p1)


def stats(a: np.ndarray) -> dict:
    f = a[np.isfinite(a)]
    if f.size == 0:
        return {"count": 0, "min": None, "max": None, "mean": None}
    return {"count": int(f.size), "min": float(f.min()), "max": float(f.max()), "mean": float(f.mean())}
