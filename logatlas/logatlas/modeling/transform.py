"""The transformation sequence between property values and normal scores.

Gaussian algorithms need a stationary, standard-normal variable. Real
properties are neither, so the blocked data are transformed first and the
simulated field is transformed back ("Data analysis" in Petrel, the
"transformation sequence" in RMS). Forward, in this fixed order::

    value --truncate--> --log10--> w            (working variable)
    r = w - vertical_trend(layer) - lateral_trend(column)      (residual)
    y = normal_score(r)                                         (simulated)

and exactly the inverse on the way back, followed by a clip to the output
range. Everything is estimated per interval (and per facies) from the blocked
cells of that interval.

* **Trends** are deterministic and additive in the working variable. The
  vertical trend is one value per layer (weighted layer means of the blocked
  cells, smoothed across layers; or a straight line; or user supplied). The
  lateral trend is a polynomial surface of order 1 or 2 in simbox map
  coordinates fitted to what the vertical trend leaves, and it is not
  extrapolated beyond the values it takes at the wells. Trend estimation
  always uses the declustering weights, so one lateral does not outvote the
  vertical wells of its layer.
* **Normal scores.** One monotone table maps the residual to N(0, 1) and back
  (GSLIB ``nscore`` / ``backtr``). The table is built from the *target
  distribution*: the blocked cells (equal weights), the blocked cells with
  declustering weights, the raw log samples behind the blocked cells (keeps
  the log-scale variability the cell averages have lost), or a parametric
  normal / lognormal law. Because the same table is used both ways, well
  cells are reproduced exactly whatever the choice, and the back-transformed
  field has the target histogram wherever the field itself is N(0, 1).
  Tails: the back-transform interpolates linearly in probability between
  table quantiles and stops at the smallest and largest table value.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.special import ndtr, ndtri

from ..analysis.kriging import n_terms, poly_terms
from .simbox import SimBox
from .variogram import ModelingError

DISTRIBUTIONS = ("blocked", "declustered", "logs", "normal", "lognormal")
VERTICAL_TRENDS = ("none", "data", "linear", "user")
FRACTION_FAMILIES = ("porosity", "sw", "vsh", "netflag")  # volume fractions: [0, 1]
POSITIVE_FAMILIES = ("perm",)  # > 0, no upper bound


def physical_bounds(family: str | None, values: np.ndarray) -> tuple[float | None, float | None]:
    """Physical range of a property from its curve family: [0, 1] for porosity, saturation,
    shale volume and net-to-gross (when the data are fractions), (0, inf) for permeability;
    ``(None, None)`` when the family sets no bound."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if family in FRACTION_FAMILIES and (v.size == 0 or (v.min() >= 0 and v.max() <= 1)):
        return 0.0, 1.0
    if family in POSITIVE_FAMILIES and (v.size == 0 or v.min() >= 0):
        return 0.0, None
    return None, None


def _check_output_range(spec: "TransformSpec", bounds: tuple | None, values: np.ndarray) -> None:
    """Refuse an output range that cannot hold the property, naming the parameter (UX-24): min not
    below max, outside the physical range (porosity, saturation... in [0, 1]; permeability > 0),
    or entirely beyond the data (the model would be one constant value)."""
    lo, hi = spec.out_min, spec.out_max
    if lo is None and hi is None:
        return
    if lo is not None and hi is not None and lo >= hi:
        raise ModelingError(f"Output range: min ({lo:g}) must be below max ({hi:g}).")
    blo, bhi = tuple(bounds) if bounds is not None else (None, None)
    rng = f"{blo:g} - {bhi:g}" if blo is not None and bhi is not None else f"> {blo:g}" if blo is not None else None
    for name, v in (("min", lo), ("max", hi)):
        if v is None:
            continue
        if (blo is not None and v < blo) or (bhi is not None and v > bhi):
            raise ModelingError(f"Output range {name} {v:g} is outside the physical range of the property ({rng}).")
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size:
        if lo is not None and lo >= v.max():
            raise ModelingError(f"Output range min {lo:g} is above every value of the data (max {v.max():g}): "
                                "the model would be a single value.")
        if hi is not None and hi <= v.min():
            raise ModelingError(f"Output range max {hi:g} is below every value of the data (min {v.min():g}): "
                                "the model would be a single value.")


@dataclass(frozen=True)
class TransformSpec:
    trunc_min: float | None = None
    trunc_max: float | None = None
    log: bool = False
    vertical: str = "none"
    vertical_smooth: int = 2
    vertical_values: tuple | None = None
    lateral_order: int = 0
    distribution: str = "blocked"
    mean: float | None = None
    std: float | None = None
    out_min: float | None = None
    out_max: float | None = None
    decluster_cell: float | None = None

    @classmethod
    def from_dict(cls, d: dict | None) -> "TransformSpec":
        d = d or {}
        trunc = d.get("truncate") or {}
        vt = d.get("verticalTrend") or {}
        lt = d.get("lateralTrend") or {}
        dist = d.get("distribution") or {}
        out = d.get("outputRange") or {}

        def num(v):
            return None if v is None else float(v)

        try:
            spec = cls(
                trunc_min=num(trunc.get("min")), trunc_max=num(trunc.get("max")),
                log=bool(d.get("log", False)),
                vertical=str(vt.get("mode") or "none"),
                vertical_smooth=int(vt.get("smooth") if vt.get("smooth") is not None else 2),
                vertical_values=tuple(float(v) for v in vt["values"]) if vt.get("values") else None,
                lateral_order=int(lt.get("order") or 0),
                distribution=str(dist.get("source") or "blocked"),
                mean=num(dist.get("mean")), std=num(dist.get("std")),
                out_min=num(out.get("min")), out_max=num(out.get("max")),
                decluster_cell=num(dist.get("declusterCell")),
            )
        except (TypeError, ValueError) as exc:
            raise ModelingError(f"Bad transform parameters: {exc}") from exc
        if spec.vertical not in VERTICAL_TRENDS:
            raise ModelingError(f"verticalTrend.mode must be one of {', '.join(VERTICAL_TRENDS)}.")
        if spec.vertical == "user" and (spec.vertical_values is None or len(spec.vertical_values) < 2):
            raise ModelingError("A user vertical trend needs at least two values (top to base of the interval).")
        if spec.lateral_order not in (0, 1, 2):
            raise ModelingError("lateralTrend.order must be 0 (none), 1 or 2.")
        if spec.distribution not in DISTRIBUTIONS:
            raise ModelingError(f"distribution.source must be one of {', '.join(DISTRIBUTIONS)}.")
        if spec.std is not None and spec.std <= 0:
            raise ModelingError("distribution.std must be positive.")
        if spec.distribution == "lognormal" and spec.mean is not None and spec.mean <= 0:
            raise ModelingError("A lognormal distribution needs a positive mean.")
        if spec.trunc_min is not None and spec.trunc_max is not None and spec.trunc_min >= spec.trunc_max:
            raise ModelingError("Input truncation needs min < max.")
        if spec.decluster_cell is not None and spec.decluster_cell <= 0:
            raise ModelingError("distribution.declusterCell must be positive (metres).")
        return spec

    @property
    def use_log(self) -> bool:
        return self.log or self.distribution == "lognormal"


class NormalScoreTable:
    """Monotone table between a variable and standard-normal scores.

    Built from values with weights: sorted value ``z_(i)`` gets the cumulative
    probability at the middle of its weight, ``p_i = (cw_i - w_i / 2) / W``.
    Equal values (a spike of zeros, an all-net cell fraction of 1) are ranked
    in a fixed random order - GSLIB's random despiking - so that the scores
    inside a spike carry no spatial pattern inherited from the order of the
    cells; all of them still map back to the one tied value.
    """

    def __init__(self, values: np.ndarray, weights: np.ndarray | None = None):
        v = np.asarray(values, dtype=float)
        w = np.ones(v.size) if weights is None else np.asarray(weights, dtype=float)
        w = np.maximum(w, 1e-12 * max(float(w.max()), 1.0)) if v.size else w
        order = np.lexsort((np.random.default_rng(271828).random(v.size), v))
        self.z = v[order]
        ws = w[order]
        cw = np.cumsum(ws)
        self.p = (cw - ws / 2) / cw[-1]
        scores = np.empty(v.size)
        scores[order] = ndtri(self.p)
        self.own_scores = scores  # the scores of the table's own values, in input order
        self.uz, inv = np.unique(self.z, return_inverse=True)
        self.up = np.bincount(inv.ravel(), self.p) / np.bincount(inv.ravel())
        self._p_ext = np.concatenate([[0.0], self.p, [1.0]])
        self._z_ext = np.concatenate([[self.z[0]], self.z, [self.z[-1]]])

    def forward(self, v: np.ndarray) -> np.ndarray:
        """Scores of arbitrary values (values outside the table get its extreme scores)."""
        return ndtri(np.interp(np.asarray(v, dtype=float), self.uz, self.up))

    def backward(self, y: np.ndarray) -> np.ndarray:
        return np.interp(ndtr(np.asarray(y, dtype=float)), self._p_ext, self._z_ext)

    def moments(self) -> tuple[float, float]:
        """Mean and standard deviation of the table's distribution."""
        dp = np.diff(np.concatenate([[0.0], (self.p[1:] + self.p[:-1]) / 2, [1.0]]))
        m = float(dp @ self.z)
        return m, float(math.sqrt(max(float(dp @ (self.z - m) ** 2), 0.0)))


def _weighted_moments(v: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    w = w / w.sum()
    m = float(w @ v)
    return m, float(math.sqrt(max(float(w @ (v - m) ** 2), 0.0)))


def _layer_trend(bk: np.ndarray, v: np.ndarray, w: np.ndarray, nk: int, smooth: int) -> np.ndarray:
    """Vertical trend from weighted layer means.

    A straight line is fitted first and the layer means of what it leaves are
    smoothed with a triangular window of half-width ``smooth`` layers (which
    also fills layers without data). Smoothing the departures from a line,
    rather than the means themselves, keeps a steady gradient unbiased at the
    top and base of the interval where the window is one-sided.
    """
    k = np.arange(nk)
    line = np.full(nk, float(np.sum(w * v) / np.sum(w)))
    if np.unique(bk).size >= 2:
        slope, icpt = np.polyfit(bk, v, 1, w=np.sqrt(w))
        line = icpt + slope * k
    dev = v - line[bk]
    sw = np.bincount(bk, w, nk)
    swv = np.bincount(bk, w * dev, nk)
    if smooth > 0:
        kernel = np.r_[np.arange(1, smooth + 2), np.arange(smooth, 0, -1)].astype(float)
        sw, swv = np.convolve(sw, kernel, "same"), np.convolve(swv, kernel, "same")
    have = sw > 0
    return line + (np.interp(k, k[have], swv[have] / sw[have]) if have.any() else 0.0)


class Transform:
    """The fitted transform of one data set (an interval, or one facies of it).

    Parameters: ``box``; blocked cells ``bi, bj, bk`` with property ``values``
    and declustering ``weights``; optionally the raw samples behind them
    (``raw`` = dict with ``bi, bj, bk, value, W`` - ``W`` the filter weight,
    optionally ``well``) for the 'logs' distribution; optionally ``wells`` (well
    id of every blocked cell) and ``well_names`` to report each well's share of
    the target distribution.

    After construction: ``valid`` flags the cells that survive the transform
    (a log transform drops non-positive values) and ``y`` holds their normal
    scores (NaN where invalid).
    """

    def __init__(self, spec: TransformSpec, box: SimBox, bi, bj, bk, values, weights, raw: dict | None = None,
                 wells=None, well_names=None, bounds: tuple | None = None):
        self.spec = spec
        self.box = box
        ni, nj, nk = box.shape
        bi, bj, bk = (np.asarray(a, dtype=np.int64) for a in (bi, bj, bk))
        values = np.asarray(values, dtype=float)
        weights = np.asarray(weights, dtype=float)
        _check_output_range(spec, bounds, values)
        work = self.working(values)
        self.valid = np.isfinite(work)
        self.n_clipped = int(np.sum(self._clipped(values)))
        self.n_dropped = int((~self.valid).sum())
        if not self.valid.any():
            raise ModelingError("No usable blocked values (a log transform needs positive values).")
        v = self.valid
        self.n = int(v.sum())
        w = weights[v]
        self.naive = _weighted_moments(work[v], np.ones(self.n))
        self.declustered = _weighted_moments(work[v], w)

        # ---- trends (working units)
        self.vertical = np.zeros(nk)
        if spec.vertical == "data":
            self.vertical = _layer_trend(bk[v], work[v], w, nk, spec.vertical_smooth)
        elif spec.vertical == "linear":
            if np.unique(bk[v]).size < 2:
                raise ModelingError("A linear vertical trend needs data in at least two layers.")
            slope, icpt = np.polyfit(bk[v], work[v], 1, w=np.sqrt(w))
            self.vertical = icpt + slope * np.arange(nk)
        elif spec.vertical == "user":
            vals = self.working(np.asarray(spec.vertical_values, dtype=float))
            if not np.isfinite(vals).all():
                raise ModelingError("The user vertical trend has values the log transform cannot take.")
            self.vertical = np.interp(np.linspace(0, 1, nk), np.linspace(0, 1, vals.size), vals)
        resid = work - self.vertical[bk]
        self.lateral = np.zeros((ni, nj))
        self.lateral_coef = None
        if spec.lateral_order:
            n_cols = np.unique(bi[v] * nj + bj[v]).size
            need = n_terms(spec.lateral_order)
            if n_cols < need + 1:
                raise ModelingError(
                    f"A lateral trend of order {spec.lateral_order} needs data in at least {need + 1} grid "
                    f"columns (have {n_cols})."
                )
            a = poly_terms(*self._uv(bi[v], bj[v]), spec.lateral_order)
            sq = np.sqrt(w)
            coef, *_ = np.linalg.lstsq(a * sq[:, None], resid[v] * sq, rcond=None)
            at_data = a @ coef
            ii, jj = np.indices((ni, nj))
            surface = (poly_terms(*self._uv(ii.ravel(), jj.ravel()), spec.lateral_order) @ coef).reshape(ni, nj)
            self.lateral = np.clip(surface, at_data.min(), at_data.max())
            self.lateral_coef = coef
            resid = resid - self.lateral[bi, bj]
        self._trend = (self.vertical[None, None, :] + self.lateral[:, :, None]).astype(np.float32)
        active_trend = self._trend[box.active]
        trend_mean = float(active_trend.mean()) if active_trend.size else 0.0
        trend_var = float(active_trend.var()) if active_trend.size else 0.0

        # ---- normal scores
        self.table: NormalScoreTable | None = None
        self.shift, self.scale = 0.0, 1.0
        y = np.full(values.size, np.nan)
        target_values, target_weights = resid[v], np.ones(self.n)
        cell_wells = None if wells is None else np.asarray(wells)
        target_wells = None if cell_wells is None else cell_wells[v]
        dist = spec.distribution
        if dist in ("blocked", "declustered"):
            if dist == "declustered":
                target_weights = w
            self.table = NormalScoreTable(target_values, target_weights)
            y[v] = self.table.own_scores
        elif dist == "logs":
            if raw is None or not len(raw["value"]):
                raise ModelingError("The raw-log target distribution needs the log samples behind the blocked cells.")
            rw = self.working(np.asarray(raw["value"], dtype=float))
            rb = [np.asarray(raw[c], dtype=np.int64) for c in ("bi", "bj", "bk")]
            # blocked cell of every raw sample
            cell_key = (bi * nj + bj) * nk + bk
            raw_key = (rb[0] * nj + rb[1]) * nk + rb[2]
            order = np.argsort(cell_key, kind="stable")
            pos = np.clip(np.searchsorted(cell_key[order], raw_key), 0, max(len(cell_key) - 1, 0))
            cell = order[pos]
            ok = np.isfinite(rw) & (cell_key[cell] == raw_key)
            sample_w = np.asarray(raw["W"] if "W" in raw else raw["w"], dtype=float)[ok]
            cell = cell[ok]
            # Per-cell normalisation: the samples of a cell share that cell's declustering weight,
            # w_s = w_cell * W_s / sum(W in cell). Without it a cell weighs as much as the length of
            # hole inside it, and one horizontal well (a lateral cell holds ~75 m of hole, a
            # vertical-well cell ~1 m) would dominate the target distribution.
            per_cell = np.bincount(cell, sample_w, len(cell_key))
            target_weights = weights[cell] * sample_w / np.maximum(per_cell[cell], 1e-300)
            target_values = rw[ok] - self._trend[rb[0][ok], rb[1][ok], rb[2][ok]]
            if cell_wells is not None:
                target_wells = np.asarray(raw["well"])[ok] if "well" in raw else cell_wells[cell]
            self.table = NormalScoreTable(target_values, target_weights)
            y[v] = self.table.forward(resid[v])
        else:  # parametric
            mean, std = spec.mean, spec.std
            if dist == "lognormal" and mean is not None and std is not None:
                s2 = math.log(1.0 + (std / mean) ** 2)  # arithmetic moments -> log10 moments
                mean, std = (math.log(mean) - s2 / 2) / math.log(10), math.sqrt(s2) / math.log(10)
            elif dist == "lognormal" and (mean is not None or std is not None):
                raise ModelingError("A lognormal distribution needs both mean and std (or neither, to use the data).")
            data_mean, data_std = _weighted_moments(resid[v], w)
            self.shift = data_mean if mean is None else mean - trend_mean
            if std is None:
                self.scale = data_std
            else:
                # the trend carries part of the requested variance; the residual takes the rest
                self.scale = math.sqrt(max(std * std - trend_var, (0.1 * std) ** 2))
            if not self.scale > 0:
                raise ModelingError("The data have no variability; give the distribution a standard deviation.")
            y[v] = (resid[v] - self.shift) / self.scale
        self.y = y
        self.well_shares = None
        if target_wells is not None:
            share_w = target_weights
            if self.table is None:  # parametric: the data enter only through the declustered moments
                share_w = w if (spec.mean is None or spec.std is None) else None
            if share_w is not None and share_w.sum() > 0:
                ids, inv = np.unique(target_wells, return_inverse=True)
                tot = np.bincount(inv.ravel(), share_w) / share_w.sum()
                names = list(well_names) if well_names is not None else None
                self.well_shares = sorted(
                    ({"well": names[int(i)] if names is not None else str(i), "share": float(t)} for i, t in zip(ids, tot)),
                    key=lambda e: -e["share"],
                )
        self.target_n = int(target_values.size)
        self.target_moments = (
            _weighted_moments(target_values, target_weights) if self.table is not None else (self.shift, self.scale)
        )

        # ---- output range (property units)
        pool = values[v] if raw is None or dist != "logs" else np.concatenate([values[v], np.asarray(raw["value"], float)])
        pool = self._clip(pool[np.isfinite(pool)])
        lo, hi = float(pool.min()), float(pool.max())
        self.bounds = tuple(bounds) if bounds is not None else (None, None)
        if self.table is None:
            # A parametric law is truncated to the output range, which by default is the physical
            # range of the property (porosity, saturation, Vsh, N/G in [0, 1]; permeability > 0
            # with no upper bound) and the data range where the property has no physical bound.
            blo, bhi = self.bounds
            lo = blo if blo is not None else lo
            hi = bhi if bhi is not None else (math.inf if blo is not None else hi)
        else:  # a table cannot reach beyond its data; trends could, so clip to the data range
            if self.bounds[0] is not None:
                lo = max(lo, self.bounds[0])
            if self.bounds[1] is not None:
                hi = min(hi, self.bounds[1])
        if spec.trunc_min is not None:
            lo = max(lo, spec.trunc_min)
        if spec.trunc_max is not None:
            hi = min(hi, spec.trunc_max)
        self.out_min = lo if spec.out_min is None else spec.out_min
        self.out_max = hi if spec.out_max is None else spec.out_max
        if self.out_min >= self.out_max:
            self.out_min, self.out_max = min(self.out_min, self.out_max), max(self.out_min, self.out_max) + 1e-12
        if self.table is None:
            # scores of the blocked data under the TRUNCATED law (the same mapping is used both
            # ways, so the well cells stay exact)
            y[v] = self._truncated_forward(resid[v], self._trend[bi[v], bj[v], bk[v]])
            self.y = y

    # ----------------------------------------------------------------- pieces
    def _uv(self, bi, bj):
        ni, nj, _ = self.box.shape
        return 2.0 * (np.asarray(bi, float) + 0.5) / ni - 1.0, 2.0 * (np.asarray(bj, float) + 0.5) / nj - 1.0

    def _clipped(self, v: np.ndarray) -> np.ndarray:
        out = np.zeros(v.shape, dtype=bool)
        if self.spec.trunc_min is not None:
            out |= v < self.spec.trunc_min
        if self.spec.trunc_max is not None:
            out |= v > self.spec.trunc_max
        return out

    def _clip(self, v: np.ndarray) -> np.ndarray:
        if self.spec.trunc_min is None and self.spec.trunc_max is None:
            return v
        return np.clip(v, self.spec.trunc_min, self.spec.trunc_max)

    def working(self, values: np.ndarray) -> np.ndarray:
        """Truncate and (optionally) log10-transform property values; NaN where undefined."""
        v = self._clip(np.asarray(values, dtype=float))
        if self.spec.use_log:
            with np.errstate(invalid="ignore", divide="ignore"):
                v = np.where(v > 0, np.log10(np.where(v > 0, v, 1.0)), np.nan)
        return v

    def unwork(self, w: np.ndarray) -> np.ndarray:
        if not self.spec.use_log:
            return w
        return np.power(10.0, np.minimum(w, 38.0))  # 1e38: stays within float32

    # ------------------------------------------------- truncated parametric law
    def _standard_bounds(self, trend) -> tuple[np.ndarray, np.ndarray]:
        """The output range as standardised residuals ``(a, b)`` at cells with ``trend``."""
        def work(x: float) -> float:
            if not math.isfinite(x):
                return x
            with np.errstate(divide="ignore", invalid="ignore"):
                w = float(self.working(np.array([x]))[0])
            return w if math.isfinite(w) else -math.inf  # log10 of a bound <= 0: no lower bound

        wlo, whi = work(self.out_min), work(self.out_max)
        trend = np.asarray(trend, dtype=float)
        return (wlo - trend - self.shift) / self.scale, (whi - trend - self.shift) / self.scale

    def _truncated_forward(self, resid: np.ndarray, trend) -> np.ndarray:
        """Scores of residuals under the parametric law truncated to the output range."""
        a, b = self._standard_bounds(trend)
        fa, fb = ndtr(a), ndtr(b)
        u = ndtr((np.asarray(resid, float) - self.shift) / self.scale)
        return ndtri(np.clip((u - fa) / np.maximum(fb - fa, 1e-300), 1e-12, 1 - 1e-12))

    # ---------------------------------------------------------------- backward
    def _back(self, y: np.ndarray, trend: np.ndarray) -> np.ndarray:
        if self.table is not None:
            r = self.table.backward(y)
        else:
            # quantile of N(shift, scale) truncated to the output range at this cell:
            # r = shift + scale * G^-1( G(a) + G(y) (G(b) - G(a)) )
            a, b = self._standard_bounds(trend)
            fa, fb = ndtr(a), ndtr(b)
            q = fa + ndtr(np.asarray(y, float)) * (fb - fa)
            r = self.shift + self.scale * ndtri(np.clip(q, 1e-15, 1 - 1e-15))
        return np.clip(self.unwork(r + trend), self.out_min, self.out_max).astype(np.float32)

    def law_moments(self, n_cells: int = 4000, n_nodes: int = 60) -> tuple[float, float]:
        """Mean and standard deviation of the property this transform makes of a standard
        normal field over the active cells (trends included, output range applied): what an
        unconditioned model shows. Gauss-Hermite quadrature over the score (``n_nodes``, exact
        for a lognormal tail) on up to ``n_cells`` cells."""
        trend = self._trend[self.box.active].astype(float)
        if trend.size > n_cells:
            trend = trend[np.random.default_rng(0).choice(trend.size, n_cells, replace=False)]
        if trend.size == 0:
            trend = np.zeros(1)
        y, gw = np.polynomial.hermite_e.hermegauss(n_nodes)
        gw = gw / gw.sum()
        v = self._back(np.broadcast_to(y[None, :], (trend.size, n_nodes)), trend[:, None]).astype(float)
        m1 = float((v @ gw).mean())
        m2 = float(((v * v) @ gw).mean())
        return m1, math.sqrt(max(m2 - m1 * m1, 0.0))

    def backward(self, y: np.ndarray, sl: tuple = (slice(None), slice(None), slice(None))) -> np.ndarray:
        """Property values from normal scores ``y`` covering the box region ``sl``."""
        return self._back(y, self._trend[sl])

    def backward_at(self, y: np.ndarray, bi, bj, bk) -> np.ndarray:
        return self._back(y, self._trend[bi, bj, bk])

    # ----------------------------------------------------------------- summary
    def _expected(self) -> dict | None:
        """Parametric laws: the moments the truncated law actually gives (property units)."""
        if self.table is not None:
            return None
        mean, std = self.law_moments()
        return {"mean": mean, "std": std}

    def describe(self) -> dict:
        """JSON summary (``TransformInfo`` in types.modeling.ts)."""
        spec = self.spec
        yv = self.y[self.valid]
        table = None
        if self.table is not None:
            take = np.unique(np.linspace(0, self.table.z.size - 1, min(200, self.table.z.size)).astype(int))
            table = {"residual": self.table.z[take].tolist(), "p": self.table.p[take].tolist()}
        return {
            "log": spec.use_log,
            "truncate": {"min": spec.trunc_min, "max": spec.trunc_max, "nClipped": self.n_clipped},
            "nData": self.n,
            "nDropped": self.n_dropped,
            "workingMoments": {
                "naive": {"mean": self.naive[0], "std": self.naive[1]},
                "declustered": {"mean": self.declustered[0], "std": self.declustered[1]},
            },
            "verticalTrend": {
                "mode": spec.vertical,
                "k": (np.arange(self.box.shape[2]) + self.box.offset[2] + 1).tolist(),
                "values": self.unwork(self.vertical).tolist() if spec.vertical != "none" else None,
            },
            "lateralTrend": {
                "order": spec.lateral_order,
                "min": float(self.lateral.min()), "max": float(self.lateral.max()),
            },
            "distribution": {
                "source": spec.distribution,
                "n": self.target_n,
                "residualMean": self.target_moments[0],
                "residualStd": self.target_moments[1],
                "table": table,
                "wellShares": self.well_shares,
                "expected": self._expected(),
            },
            "normalScores": {
                "mean": float(yv.mean()), "std": float(yv.std()),
                "min": float(yv.min()), "max": float(yv.max()),
            },
            "outputRange": {
                "min": self.out_min if math.isfinite(self.out_min) else None,
                "max": self.out_max if math.isfinite(self.out_max) else None,
            },
        }
