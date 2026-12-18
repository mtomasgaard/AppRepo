"""Quality-control numbers for a modelling result (plain dicts with numpy arrays;
the endpoint layer wraps the arrays for transport)."""

from __future__ import annotations

import numpy as np

from ..analysis.variogram import bin_pairs
from ..grid.wells import histogram, wstats
from .gaussian import lattice_variogram
from .simbox import SimBox
from .variogram import Variogram

MAX_VARIOGRAM_DATA = 2500
_AXES = ("i", "j", "k")


def distribution(result: np.ndarray, blocked: np.ndarray, raw: np.ndarray, raw_w: np.ndarray, log: bool, bins: int = 40) -> dict:
    """Histogram / CDF on shared bin edges and summary statistics of the three populations
    that should agree: raw log samples (weighted), blocked cells, modelled cells."""
    pops = {"logs": (raw, raw_w), "blocked": (blocked, None), "result": (result, None)}
    finite = np.concatenate([p[0][np.isfinite(p[0])] for p in pops.values()])
    if finite.size == 0:
        return {"edges": np.zeros(0), "scale": "linear", "populations": {}}
    log = bool(log and finite.min() > 0)
    lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        hi = lo + (abs(lo) * 1e-6 or 1e-6)
    edges = np.geomspace(lo, hi, bins + 1) if log else np.linspace(lo, hi, bins + 1)
    return {
        "edges": edges,
        "scale": "log" if log else "linear",
        "populations": {k: {"stats": wstats(v, w), **histogram(v, w, edges)} for k, (v, w) in pops.items()},
    }


def model_curves(vario: Variogram, box: SimBox, n: int = 60) -> dict:
    """The variogram model along its principal directions: h (m) and gamma."""
    s = vario.structures[0]
    a, d = np.radians(s.azimuth), np.radians(s.dip)
    major = np.array([np.sin(a) * np.cos(d), np.cos(a) * np.cos(d), np.sin(d)])
    minor = np.array([np.cos(a), -np.sin(a), 0.0])
    vertical = np.array([-np.sin(a) * np.sin(d), -np.cos(a) * np.sin(d), np.cos(d)])
    out = {}
    reach = max(st.major for st in vario.structures), max(st.minor for st in vario.structures), max(st.vertical for st in vario.structures)
    for name, u, r in (("major", major, reach[0]), ("minor", minor, reach[1]), ("vertical", vertical, reach[2])):
        h = np.linspace(0.0, 1.5 * r, n)
        out[name] = {"h": h, "gamma": vario.gamma(h[:, None] * u[None, :])}
    return out


def result_variograms(y: np.ndarray, mask: np.ndarray, box: SimBox, vario: Variogram | None, expected=None) -> dict:
    """Experimental variograms of the simulated normal-score field along the simbox I, J, K
    axes, with the model the field is expected to follow evaluated along the same axes
    (directly comparable). ``expected(axis, lags)`` overrides the model curve (co-simulation:
    the variogram the residual decomposition actually gives); ``entered`` is then the entered
    model along the axis."""
    lm = box.lag_matrix()
    steps = (box.dx, box.dy, box.dz)
    out = {}
    for ax, name in enumerate(_AXES):
        n = box.shape[ax]
        max_lag = max(min(n - 1, 40), 0)
        if vario is not None:
            cells = vario.axis_ranges(box)[name] / steps[ax]
            max_lag = int(min(n - 1, max(2.0 * cells, 8)))
            max_lag = max(min(max_lag, n // 2 if n > 16 else n - 1), 0)
        gamma, count = lattice_variogram(y, mask, ax, max_lag)
        lags = np.arange(1, max_lag + 1)
        h = lags * steps[ax]
        entry = {"h": h, "gamma": gamma, "nPairs": count, "lagCells": lags}
        if vario is not None:
            entered = vario.gamma(lags[:, None] * lm[:, ax][None, :])
            entry["model"] = entered if expected is None else expected(ax, lags)
            entry["range"] = vario.axis_ranges(box)[name]
            if expected is not None:
                entry["entered"] = entered
        out[name] = entry
    return out


def data_variograms(idx: np.ndarray, y: np.ndarray, well: np.ndarray, box: SimBox, vario: Variogram | None, seed: int = 0) -> dict:
    """Experimental variograms of the blocked normal scores in the simbox.

    * ``vertical`` - pairs in the same well and the same or an adjacent grid
      column, lag = layers x dz.
    * ``lateral`` - pairs in the same layer from DIFFERENT wells only, binned by
      simbox map distance. Same-well pairs are left out on purpose: the cells
      of one horizontal well would otherwise define the lateral variogram from
      a single line through the reservoir (``nSameWellPairs`` says how many
      pairs that removed).
    """
    n = len(y)
    decimated = n > MAX_VARIOGRAM_DATA
    if decimated:
        take = np.sort(np.random.default_rng(seed).choice(n, MAX_VARIOGRAM_DATA, replace=False))
        idx, y, well = idx[take], y[take], well[take]
    ni, nj, nk = box.shape
    out: dict = {"n": int(len(y)), "decimated": bool(decimated), "vertical": None, "lateral": None, "nSameWellPairs": 0}
    if len(y) < 2:
        return out
    a, b = np.triu_indices(len(y), 1)
    d = idx[b] - idx[a]
    sq = 0.5 * (y[b] - y[a]) ** 2
    same_well = well[a] == well[b]
    vert = same_well & (np.abs(d[:, 0]) <= 1) & (np.abs(d[:, 1]) <= 1) & (d[:, 2] != 0)
    if vert.any():
        lag = np.abs(d[vert, 2])
        max_lag = int(min(nk - 1, max(lag.max(), 1)))
        if vario is not None:
            max_lag = int(min(max_lag, max(3 * vario.axis_ranges(box)["k"] / box.dz, 10)))
        edges = np.arange(max_lag + 1) + 0.5
        h, g, cnt = bin_pairs(lag.astype(float), sq[vert], edges)
        out["vertical"] = {"h": h * box.dz, "gamma": g, "nPairs": cnt}
    in_layer = d[:, 2] == 0
    out["nSameWellPairs"] = int((in_layer & same_well).sum())
    lat = in_layer & ~same_well
    if lat.any():
        e = d[lat, 0] * box.dx * box.ui[0] + d[lat, 1] * box.dy * box.uj[0]
        nth = d[lat, 0] * box.dx * box.ui[1] + d[lat, 1] * box.dy * box.uj[1]
        dist = np.hypot(e, nth)
        top = 0.5 * float(np.hypot(ni * box.dx, nj * box.dy))
        if vario is not None:
            top = min(top, max(2.5 * vario.structures[0].major, 10 * max(box.dx, box.dy)))
        edges = np.linspace(0.0, top, 13)
        h, g, cnt = bin_pairs(dist, sq[lat], edges)
        out["lateral"] = {"h": h, "gamma": g, "nPairs": cnt}
    return out


def vertical_profile(values: np.ndarray, mask: np.ndarray, bk: np.ndarray, blocked: np.ndarray, weights: np.ndarray, box: SimBox) -> dict:
    """Per-layer mean of the result against the (declustered) mean of the blocked cells."""
    nk = box.shape[2]
    v = np.where(mask, values, np.nan).reshape(-1, nk)
    n = np.isfinite(v).sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(n > 0, np.nansum(v, axis=0) / n, np.nan)
        bw = np.bincount(bk, weights, nk)
        bmean = np.where(bw > 0, np.bincount(bk, weights * blocked, nk) / bw, np.nan)
    return {
        "k": np.arange(nk) + box.offset[2] + 1,
        "result": mean, "n": n,
        "blocked": bmean, "nBlocked": np.bincount(bk, minlength=nk),
    }


def conditioning(simulated: np.ndarray, data: np.ndarray) -> dict:
    """How well the back-transformed field reproduced the blocked values BEFORE they were
    written into the well cells (they are always written, so the final match is exact)."""
    if not len(data):
        return {"n": 0, "maxAbsError": None, "rmsError": None}
    err = np.asarray(simulated, float) - np.asarray(data, float)
    return {"n": int(len(data)), "maxAbsError": float(np.abs(err).max()), "rmsError": float(np.sqrt(np.mean(err**2)))}


def proportions(index: np.ndarray, mask: np.ndarray, n_codes: int) -> tuple[np.ndarray, np.ndarray]:
    """Global and per-layer facies fractions of an index field over ``mask``."""
    nk = index.shape[2]
    per_layer = np.zeros((nk, n_codes))
    for c in range(n_codes):
        per_layer[:, c] = ((index == c) & mask).reshape(-1, nk).sum(axis=0)
    n = per_layer.sum(axis=1, keepdims=True)
    glob = per_layer.sum(axis=0) / max(float(per_layer.sum()), 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return glob, np.where(n > 0, per_layer / n, np.nan)
