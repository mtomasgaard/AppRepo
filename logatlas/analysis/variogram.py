"""Variogram numerics: models, experimental variograms, model fitting, anisotropy.

Pure numpy/scipy on arrays - no project or API objects. Data preparation from
well logs (vertical resampling, pseudo-blocking) lives in :mod:`.spatial`.

Conventions
-----------
* ``sill`` is the TOTAL sill (nugget + partial sill); ``gamma(inf) = sill``.
* ``range`` is the *practical* range for every model: the distance at which
  the model reaches 95 % of the partial sill for exponential and gaussian
  (``1 - exp(-3 h/a)``, ``1 - exp(-3 h^2/a^2)``), and the true range for the
  spherical model. Ranges from different model types are therefore directly
  comparable.
* ``gamma(0) = 0``; the nugget is the discontinuity at the origin.
* Azimuths are degrees clockwise from north (y axis) in map coordinates.
* Geometric anisotropy: ``range`` is the range along ``azimuth`` (major
  direction) and ``ratio`` = minor range / major range (<= 1).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import optimize, stats

MODEL_TYPES = ("spherical", "exponential", "gaussian")


# --------------------------------------------------------------------- models
def structure(model_type: str, h: np.ndarray, range_: float) -> np.ndarray:
    """Normalised structure function (0 at h=0, -> 1 at large h) with practical range."""
    h = np.abs(np.asarray(h, dtype=float))
    if range_ <= 0:
        return np.where(h > 0, 1.0, 0.0)
    r = h / range_
    if model_type == "spherical":
        return np.where(r < 1, 1.5 * r - 0.5 * r**3, 1.0)
    if model_type == "exponential":
        return 1.0 - np.exp(-3.0 * r)
    if model_type == "gaussian":
        return 1.0 - np.exp(-3.0 * r * r)
    raise ValueError(f"unknown variogram model type {model_type!r}; use one of {MODEL_TYPES}")


@dataclass
class VariogramModel:
    """A single-structure variogram model with optional geometric anisotropy."""

    type: str
    nugget: float
    sill: float  # total sill (nugget + partial sill)
    range: float  # practical range (major direction when anisotropic)
    azimuth: float = 0.0  # major direction, degrees clockwise from north
    ratio: float = 1.0  # minor range / major range

    @classmethod
    def from_dict(cls, d: dict) -> "VariogramModel":
        try:
            m = cls(
                type=str(d.get("type", "spherical")),
                nugget=float(d.get("nugget", 0.0) or 0.0),
                sill=float(d["sill"]),
                range=float(d["range"]),
                azimuth=float(d.get("azimuth", 0.0) or 0.0),
                ratio=float(d.get("ratio", 1.0) or 1.0),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError("a variogram model needs {type, nugget, sill, range}") from exc
        if m.type not in MODEL_TYPES:
            raise ValueError(f"unknown variogram model type {m.type!r}; use one of {MODEL_TYPES}")
        if m.nugget < 0 or m.sill <= 0 or m.nugget > m.sill or m.range <= 0 or not 0 < m.ratio <= 1:
            raise ValueError("variogram model needs 0 <= nugget <= sill, sill > 0, range > 0, 0 < ratio <= 1")
        return m

    def to_dict(self) -> dict:
        return {
            "type": self.type, "nugget": self.nugget, "sill": self.sill, "range": self.range,
            "azimuth": self.azimuth, "ratio": self.ratio,
        }

    @property
    def partial_sill(self) -> float:
        return self.sill - self.nugget

    def gamma(self, h) -> np.ndarray:
        """Variogram at (already anisotropy-reduced) distance ``h``."""
        h = np.abs(np.asarray(h, dtype=float))
        g = self.nugget + self.partial_sill * structure(self.type, h, self.range)
        return np.where(h == 0, 0.0, g)

    def covariance(self, h) -> np.ndarray:
        """C(h) = sill - gamma(h); C(0) = sill."""
        return self.sill - self.gamma(h)

    def reduced_distance(self, dx, dy) -> np.ndarray:
        """Isotropic-equivalent distance of map offsets under the geometric anisotropy."""
        dx = np.asarray(dx, dtype=float)
        dy = np.asarray(dy, dtype=float)
        if self.ratio >= 1:
            return np.hypot(dx, dy)
        az = math.radians(self.azimuth)
        along = dx * math.sin(az) + dy * math.cos(az)
        across = dx * math.cos(az) - dy * math.sin(az)
        return np.hypot(along, across / self.ratio)


# -------------------------------------------------------------- transforms
def normal_score(values: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Weighted normal-score transform (NaN stays NaN).

    Each value maps to the standard-normal quantile of the mid-point of its
    cumulative weight, so the result has mean ~0 and variance ~1.
    """
    v = np.asarray(values, dtype=float)
    out = np.full(v.shape, np.nan)
    ok = np.isfinite(v)
    if not ok.any():
        return out
    w = np.ones(v.shape) if weights is None else np.asarray(weights, dtype=float)
    w = np.where(ok & (w > 0), w, 0.0)
    idx = np.flatnonzero(ok)
    order = idx[np.argsort(v[idx], kind="stable")]
    cw = np.cumsum(w[order])
    total = cw[-1]
    if total <= 0:
        return out
    p = (cw - w[order] / 2) / total
    p = np.clip(p, 0.5 / max(len(order), 1) / 10, 1 - 0.5 / max(len(order), 1) / 10)
    out[order] = stats.norm.ppf(p)
    return out


# -------------------------------------------------------- experimental (points)
def point_pairs(x, y, v, groups=None, max_dist: float = math.inf) -> dict[str, np.ndarray]:
    """All pairs of points sharing a group label (e.g. the same zone layer).

    Returns arrays ``i, j`` (point indices), ``dx, dy, d`` and
    ``sq = (v_i - v_j)^2 / 2`` for pairs with ``d <= max_dist``. Vectorised per
    group (O(m^2) memory per group).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    v = np.asarray(v, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(v)
    g = np.zeros(len(x), dtype=np.int64) if groups is None else np.asarray(groups)
    parts: dict[str, list] = {"i": [], "j": [], "dx": [], "dy": [], "d": [], "sq": []}
    for label in np.unique(g[ok]):
        idx = np.flatnonzero(ok & (g == label))
        if idx.size < 2:
            continue
        i, j = np.triu_indices(idx.size, 1)
        a, b = idx[i], idx[j]
        dx = x[b] - x[a]
        dy = y[b] - y[a]
        d = np.hypot(dx, dy)
        keep = d <= max_dist
        parts["i"].append(a[keep])
        parts["j"].append(b[keep])
        parts["dx"].append(dx[keep])
        parts["dy"].append(dy[keep])
        parts["d"].append(d[keep])
        parts["sq"].append(0.5 * (v[b] - v[a])[keep] ** 2)
    out = {k: (np.concatenate(p) if p else np.zeros(0)) for k, p in parts.items()}
    out["i"] = out["i"].astype(np.int64)
    out["j"] = out["j"].astype(np.int64)
    return out


def direction_mask(dx, dy, azimuth: float | None, tolerance: float = 22.5, bandwidth: float | None = None):
    """Pairs whose (undirected) separation vector lies within ``tolerance`` degrees
    of ``azimuth`` and within ``bandwidth`` metres of the direction line.
    Coincident pairs (d = 0) are kept. ``azimuth=None`` keeps everything."""
    dx = np.asarray(dx, dtype=float)
    dy = np.asarray(dy, dtype=float)
    if azimuth is None:
        return np.ones(dx.shape, dtype=bool)
    az = math.radians(azimuth)
    ux, uy = math.sin(az), math.cos(az)
    along = np.abs(dx * ux + dy * uy)
    across = np.abs(dx * uy - dy * ux)
    d = np.hypot(dx, dy)
    keep = along >= d * math.cos(math.radians(min(max(tolerance, 0.0), 90.0))) - 1e-9
    if bandwidth is not None and math.isfinite(bandwidth):
        keep &= across <= bandwidth
    return keep


def bin_pairs(d, sq, edges, group=None, n_groups: int = 0):
    """Bin pair distances into lag classes ``[edges[k], edges[k+1])``.

    Returns ``h`` (mean pair separation per lag, NaN when empty), ``gamma``
    (NaN when empty) and ``n_pairs``. With ``group`` (int labels < n_groups)
    also returns per-group arrays shaped (n_groups, n_lags).
    """
    edges = np.asarray(edges, dtype=float)
    nb = len(edges) - 1
    d = np.asarray(d, dtype=float)
    k = np.searchsorted(edges, d, side="right") - 1
    ok = (k >= 0) & (k < nb)
    k = k[ok]
    n = np.bincount(k, minlength=nb).astype(np.int64)
    sh = np.bincount(k, weights=d[ok], minlength=nb)
    sg = np.bincount(k, weights=np.asarray(sq)[ok], minlength=nb)
    with np.errstate(invalid="ignore", divide="ignore"):
        h = np.where(n > 0, sh / n, np.nan)
        gamma = np.where(n > 0, sg / n, np.nan)
    if group is None:
        return h, gamma, n
    gi = np.asarray(group)[ok] * nb + k
    gn = np.bincount(gi, minlength=n_groups * nb).reshape(n_groups, nb)
    gh = np.bincount(gi, weights=d[ok], minlength=n_groups * nb).reshape(n_groups, nb)
    gg = np.bincount(gi, weights=np.asarray(sq)[ok], minlength=n_groups * nb).reshape(n_groups, nb)
    with np.errstate(invalid="ignore", divide="ignore"):
        return h, gamma, n, np.where(gn > 0, gh / gn, np.nan), np.where(gn > 0, gg / gn, np.nan), gn


def variogram_map_bins(dx, dy, sq, lag: float, n_lags: int):
    """2D variogram surface on a (2n+1)^2 grid of offsets centred on multiples of ``lag``.

    Every pair contributes at (dx, dy) and (-dx, -dy), so the surface is
    point-symmetric. Returns ``gamma`` (NaN where empty) and ``n_pairs`` shaped
    ``(ny, nx)``; row 0 is dy = -n*lag (south), column 0 is dx = -n*lag (west).
    """
    size = 2 * n_lags + 1
    ix = np.rint(np.asarray(dx) / lag).astype(np.int64)
    iy = np.rint(np.asarray(dy) / lag).astype(np.int64)
    ix = np.concatenate([ix, -ix])
    iy = np.concatenate([iy, -iy])
    sq2 = np.concatenate([sq, sq])
    ok = (np.abs(ix) <= n_lags) & (np.abs(iy) <= n_lags)
    cell = (iy[ok] + n_lags) * size + (ix[ok] + n_lags)
    n = np.bincount(cell, minlength=size * size).reshape(size, size)
    s = np.bincount(cell, weights=sq2[ok], minlength=size * size).reshape(size, size)
    with np.errstate(invalid="ignore", divide="ignore"):
        gamma = np.where(n > 0, s / n, np.nan)
    return gamma, n


# ------------------------------------------------------- experimental (series)
def series_variogram(values, xs, ys, starts, step: float, edges, bandwidth: float | None = None, group=None, n_groups: int = 0):
    """Variogram of regularly spaced 1D series by shifted differences.

    ``values`` (NaN = gap), ``xs, ys`` (horizontal position of each node) are
    the concatenation of independent series; ``starts`` gives the index where
    each series begins (pairs never cross series). Node spacing is ``step``.
    Pairs whose horizontal offset exceeds ``bandwidth`` are dropped.
    Cost is O(n_nodes * max_lag / step) - no pair loop. With ``group`` (int
    label per node, e.g. well) also returns per-group (n_groups, n_lags) arrays.
    """
    v = np.asarray(values, dtype=float)
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    edges = np.asarray(edges, dtype=float)
    nb = len(edges) - 1
    kmax = int(math.floor(edges[-1] / step + 1e-9))
    starts = np.asarray(starts, dtype=np.int64)
    # lay the series out with kmax NaN nodes between them so shifts never pair across series
    bounds = np.r_[starts, v.size]
    lengths = np.diff(bounds)
    new_start = np.r_[0, np.cumsum(lengths + kmax)[:-1]]
    total = int(new_start[-1] + lengths[-1]) if lengths.size else 0
    pos = np.repeat(new_start - bounds[:-1], lengths) + np.arange(v.size)
    pv = np.full(total, np.nan)
    pv[pos] = v
    check_bw = False
    if bandwidth is not None and math.isfinite(bandwidth) and v.size:
        sid = np.repeat(np.arange(lengths.size), lengths)
        ok = np.isfinite(v)
        span = np.zeros(lengths.size)
        if ok.any():
            xmin = np.full(lengths.size, np.inf); xmax = np.full(lengths.size, -np.inf)
            ymin = np.full(lengths.size, np.inf); ymax = np.full(lengths.size, -np.inf)
            np.minimum.at(xmin, sid[ok], xs[ok]); np.maximum.at(xmax, sid[ok], xs[ok])
            np.minimum.at(ymin, sid[ok], ys[ok]); np.maximum.at(ymax, sid[ok], ys[ok])
            span = np.nan_to_num(np.hypot(xmax - xmin, ymax - ymin), nan=0.0, posinf=0.0, neginf=0.0)
        check_bw = bool(np.any(span > bandwidth))
        if check_bw:
            px = np.zeros(total)
            py = np.zeros(total)
            px[pos] = xs
            py[pos] = ys
            bw2 = bandwidth * bandwidth
    if group is not None:
        pg = np.zeros(total, dtype=np.int64)
        pg[pos] = np.asarray(group)
        gcnt = np.zeros((n_groups, nb), dtype=np.int64)
        gsh = np.zeros((n_groups, nb))
        gsg = np.zeros((n_groups, nb))
    cnt = np.zeros(nb, dtype=np.int64)
    sh = np.zeros(nb)
    sg = np.zeros(nb)
    for k in range(1, min(kmax, total - 1) + 1):
        h = k * step
        b = int(np.searchsorted(edges, h, side="right") - 1)
        if b < 0 or b >= nb:
            continue
        d = pv[k:] - pv[:-k]
        sq = 0.5 * d * d
        if check_bw:
            far = (px[k:] - px[:-k]) ** 2 + (py[k:] - py[:-k]) ** 2 > bw2
            sq[far] = np.nan
        ok = ~np.isnan(sq)
        m = int(np.count_nonzero(ok))
        if not m:
            continue
        cnt[b] += m
        sh[b] += h * m
        sg[b] += float(np.sum(sq, where=ok))
        if group is not None:
            gi = pg[:-k][ok]
            c = np.bincount(gi, minlength=n_groups)
            gcnt[:, b] += c
            gsg[:, b] += np.bincount(gi, weights=sq[ok], minlength=n_groups)
            gsh[:, b] += h * c
    with np.errstate(invalid="ignore", divide="ignore"):
        out = (np.where(cnt > 0, sh / cnt, np.nan), np.where(cnt > 0, sg / cnt, np.nan), cnt)
        if group is None:
            return out
        return (*out, np.where(gcnt > 0, gsh / gcnt, np.nan), np.where(gcnt > 0, gsg / gcnt, np.nan), gcnt)


# ---------------------------------------------------------------- fitting
@dataclass
class FitResult:
    model: VariogramModel
    wsse: float  # weighted SSE / sum of weights
    rmse: float  # unweighted RMS misfit over fitted lags
    r2: float  # weighted coefficient of determination
    n_lags: int  # lags used in the fit
    at_range_bound: bool
    max_h: float

    def quality(self) -> dict:
        return {"wsse": self.wsse, "rmse": self.rmse, "r2": self.r2, "nLagsUsed": self.n_lags}


def fit_weights(h, n_pairs):
    """Weighted-least-squares weights N_j / h_j^2 (gstat fit.method 7): favours
    well-populated short lags, which control the behaviour near the origin."""
    h = np.maximum(np.asarray(h, dtype=float), 1e-12)
    return np.asarray(n_pairs, dtype=float) / h**2


def _fit_selection(h, gamma, n_pairs, min_pairs, max_h):
    h = np.asarray(h, dtype=float)
    gamma = np.asarray(gamma, dtype=float)
    n_pairs = np.asarray(n_pairs)
    sel = np.isfinite(h) & np.isfinite(gamma) & (h > 0) & (n_pairs >= min_pairs)
    if max_h is not None:
        sel &= h <= max_h
    return sel


def fit_variogram(
    h, gamma, n_pairs, model_type: str = "spherical", min_pairs: int = 10, max_h: float | None = None,
    sill_hint: float | None = None,
) -> FitResult | None:
    """Fit nugget, sill and range of one model type by weighted least squares.

    Parametrised as (total sill s, nugget fraction f, range a) with box bounds
    so that 0 <= nugget <= sill holds by construction. Several starting ranges
    are tried. Returns None when fewer than 3 lags qualify.
    """
    sel = _fit_selection(h, gamma, n_pairs, min_pairs, max_h)
    if sel.sum() < 3:
        return None
    hs, gs, ns = np.asarray(h, float)[sel], np.asarray(gamma, float)[sel], np.asarray(n_pairs)[sel]
    w = fit_weights(hs, ns)
    sw = np.sqrt(w / w.sum())
    hmax = float(hs.max())
    gmax = float(gs.max())
    s_hi = 2.5 * max(gmax, sill_hint or 0.0, 1e-12)
    a_lo, a_hi = 0.25 * float(hs.min()), 3.0 * hmax

    def resid(p):
        s, f, a = p
        model = s * f + s * (1 - f) * structure(model_type, hs, a)
        return sw * (model - gs)

    tail = float(np.mean(gs[-max(1, len(gs) // 3):]))
    best = None
    for a0 in (0.2 * hmax, 0.5 * hmax, hmax):
        for f0 in (0.05, 0.4):
            p0 = [min(max(tail, 1e-12), s_hi * 0.99), f0, min(max(a0, a_lo * 1.01), a_hi * 0.99)]
            try:
                res = optimize.least_squares(resid, p0, bounds=([0, 0, a_lo], [s_hi, 1, a_hi]), method="trf")
            except ValueError:
                continue
            if best is None or res.cost < best.cost:
                best = res
    if best is None:
        return None
    s, f, a = (float(v) for v in best.x)
    model = VariogramModel(model_type, nugget=s * f, sill=s, range=a)
    pred = model.gamma(hs)
    wn = w / w.sum()
    wsse = float(np.sum(wn * (pred - gs) ** 2))
    gbar = float(np.sum(wn * gs))
    sst = float(np.sum(wn * (gs - gbar) ** 2))
    return FitResult(
        model=model,
        wsse=wsse,
        rmse=float(np.sqrt(np.mean((pred - gs) ** 2))),
        r2=float(1 - wsse / sst) if sst > 0 else math.nan,
        n_lags=int(sel.sum()),
        at_range_bound=a >= a_hi * 0.98,
        max_h=hmax,
    )


def fit_best(h, gamma, n_pairs, model_type: str = "best", **kw) -> tuple[FitResult | None, list[FitResult]]:
    """Fit one type, or all types and keep the lowest weighted SSE (``"best"``)."""
    types = MODEL_TYPES if model_type == "best" else (model_type,)
    fits = [f for f in (fit_variogram(h, gamma, n_pairs, t, **kw) for t in types) if f is not None]
    if not fits:
        return None, []
    return min(fits, key=lambda f: f.wsse), fits


def evaluate_model(model: VariogramModel, h, gamma, n_pairs, min_pairs: int = 1, max_h=None) -> dict:
    """Fit-quality numbers for a fixed model against an experimental variogram."""
    sel = _fit_selection(h, gamma, n_pairs, min_pairs, max_h)
    if not sel.any():
        return {"wsse": None, "rmse": None, "r2": None, "nLagsUsed": 0}
    hs, gs = np.asarray(h, float)[sel], np.asarray(gamma, float)[sel]
    w = fit_weights(hs, np.asarray(n_pairs)[sel])
    wn = w / w.sum()
    pred = model.gamma(hs)
    wsse = float(np.sum(wn * (pred - gs) ** 2))
    sst = float(np.sum(wn * (gs - np.sum(wn * gs)) ** 2))
    return {
        "wsse": wsse,
        "rmse": float(np.sqrt(np.mean((pred - gs) ** 2))),
        "r2": float(1 - wsse / sst) if sst > 0 else None,
        "nLagsUsed": int(sel.sum()),
    }


def model_curve(model: VariogramModel, h_max: float, n: int = 100) -> dict:
    """The model sampled on ``n`` points from 0 to ``h_max`` (first point is h=0, gamma=0)."""
    h = np.linspace(0.0, max(h_max, 1e-9), n)
    return {"h": h.tolist(), "gamma": model.gamma(h).tolist()}


# ------------------------------------------------------------- anisotropy
def fit_directional(
    curves: list[tuple[np.ndarray, np.ndarray, np.ndarray]], model_type: str = "spherical",
    min_pairs: int = 10, max_h: float | None = None, sill_hint: float | None = None,
):
    """Joint fit of directional variograms: common nugget and sill, one range each.

    ``curves`` is a list of (h, gamma, n_pairs). Directions with fewer than 2
    usable lags get range NaN. Returns (nugget, sill, ranges, at_bound flags,
    wsse) or None when nothing can be fitted.
    """
    sels = [_fit_selection(h, g, n, min_pairs, max_h) for h, g, n in curves]
    usable = [i for i, s in enumerate(sels) if s.sum() >= 2]
    if not usable or sum(int(sels[i].sum()) for i in usable) < 2 + len(usable):
        return None
    hs = [np.asarray(curves[i][0], float)[sels[i]] for i in usable]
    gs = [np.asarray(curves[i][1], float)[sels[i]] for i in usable]
    ws = [fit_weights(hs[k], np.asarray(curves[i][2])[sels[i]]) for k, i in enumerate(usable)]
    wtot = sum(w.sum() for w in ws)
    sws = [np.sqrt(w / wtot) for w in ws]
    hmax = max(float(h.max()) for h in hs)
    hmin = min(float(h.min()) for h in hs)
    gmax = max(float(g.max()) for g in gs)
    s_hi = 2.5 * max(gmax, sill_hint or 0.0, 1e-12)
    a_lo, a_hi = 0.25 * hmin, 3.0 * hmax
    k = len(usable)

    def resid(p):
        s, f = p[0], p[1]
        return np.concatenate(
            [sws[j] * (s * f + s * (1 - f) * structure(model_type, hs[j], p[2 + j]) - gs[j]) for j in range(k)]
        )

    tail = float(np.mean(np.concatenate([g[-max(1, len(g) // 3):] for g in gs])))
    best = None
    for a0 in (0.3 * hmax, 0.7 * hmax):
        p0 = [min(max(tail, 1e-12), s_hi * 0.99), 0.1] + [min(max(a0, a_lo * 1.01), a_hi * 0.99)] * k
        res = optimize.least_squares(
            resid, p0, bounds=([0, 0] + [a_lo] * k, [s_hi, 1] + [a_hi] * k), method="trf"
        )
        if best is None or res.cost < best.cost:
            best = res
    s, f = float(best.x[0]), float(best.x[1])
    ranges = np.full(len(curves), np.nan)
    at_bound = np.zeros(len(curves), dtype=bool)
    for j, i in enumerate(usable):
        ranges[i] = best.x[2 + j]
        at_bound[i] = best.x[2 + j] >= a_hi * 0.98 or best.x[2 + j] <= a_lo * 1.02
    return s * f, s, ranges, at_bound, float(2 * best.cost)


def ellipse_range(azimuth_deg, major_azimuth_deg: float, major_range: float, ratio: float):
    """Range of a geometric-anisotropy ellipse in direction ``azimuth_deg``."""
    t = np.radians(np.asarray(azimuth_deg, dtype=float) - major_azimuth_deg)
    return major_range / np.sqrt(np.cos(t) ** 2 + (np.sin(t) / ratio) ** 2)


def fit_anisotropic(
    curves: list[tuple[np.ndarray, np.ndarray, np.ndarray]], azimuths_deg, model_type: str = "spherical",
    min_pairs: int = 10, sill_hint: float | None = None, start_azimuths=(),
):
    """Fit ONE geometric-anisotropy model (nugget, sill, major range, ratio, major
    azimuth) to all directional variograms at once: direction k is modelled
    with the ellipse range in its azimuth. More robust than fitting an ellipse
    through independently fitted ranges, because poorly informed directions
    are constrained by the others.

    Returns ``(VariogramModel, wsse)`` or None. ``azimuth`` is in [0, 180).
    """
    az = np.asarray(azimuths_deg, dtype=float)
    sels = [_fit_selection(h, g, n, min_pairs, None) for h, g, n in curves]
    use = [k for k, sel in enumerate(sels) if sel.sum() >= 2]
    if len(use) < 3:
        return None
    hs = [np.asarray(curves[k][0], float)[sels[k]] for k in use]
    gs = [np.asarray(curves[k][1], float)[sels[k]] for k in use]
    ws = [fit_weights(hs[i], np.asarray(curves[k][2])[sels[k]]) for i, k in enumerate(use)]
    wtot = sum(w.sum() for w in ws)
    sws = [np.sqrt(w / wtot) for w in ws]
    hmax = max(float(h.max()) for h in hs)
    hmin = min(float(h.min()) for h in hs)
    gmax = max(float(g.max()) for g in gs)
    s_hi = 2.5 * max(gmax, sill_hint or 0.0, 1e-12)
    a_lo, a_hi = 0.25 * hmin, 3.0 * hmax
    az_use = az[use]

    def resid(p):
        s, f, a, ratio, phi = p
        r = ellipse_range(az_use, phi, a, ratio)
        return np.concatenate(
            [sws[i] * (s * f + s * (1 - f) * structure(model_type, hs[i], r[i]) - gs[i]) for i in range(len(use))]
        )

    tail = float(np.mean(np.concatenate([g[-max(1, len(g) // 3):] for g in gs])))
    starts = list(dict.fromkeys([round(float(a) % 180, 6) for a in start_azimuths] + [0.0, 90.0]))[:4]
    best = None
    for phi0 in starts:
        p0 = [min(max(tail, 1e-12), s_hi * 0.99), 0.1, min(max(0.6 * hmax, a_lo * 1.01), a_hi * 0.99), 0.5, phi0]
        res = optimize.least_squares(
            resid, p0, bounds=([0, 0, a_lo, 0.02, phi0 - 90], [s_hi, 1, a_hi, 1, phi0 + 90]), method="trf",
            ftol=1e-6, xtol=1e-6, max_nfev=200,
        )
        if best is None or res.cost < best.cost:
            best = res
    s, f, a, ratio, phi = (float(v) for v in best.x)
    model = VariogramModel(model_type, s * f, s, a, azimuth=phi % 180.0, ratio=ratio)
    return model, float(2 * best.cost), a >= a_hi * 0.98


# ------------------------------------------------------------------ lags
def lag_edges(lag: float, n_lags: int) -> np.ndarray:
    """Lag classes ``[k*lag, (k+1)*lag)`` for k = 0..n_lags-1."""
    return lag * np.arange(n_lags + 1, dtype=float)


def few_pairs_warning(n_pairs, threshold: int = 30) -> str | None:
    n_pairs = np.asarray(n_pairs)
    few = int(np.sum(n_pairs < threshold))
    if few:
        return f"fewer than {threshold} pairs in {few} of {len(n_pairs)} lags"
    return None
