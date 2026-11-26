"""Univariate and bivariate statistics of log samples.

Conventions used throughout (the API types repeat them for the UI):

* **Weights.** Sample statistics are weighted by the ``W`` column of
  :meth:`Project.samples` unless ``weighted=False``. ``W`` follows the filter's
  ``weighting``: along-hole sample length by default (a 0.5 ft sampled well and
  a 0.5 m sampled well then count per metre of hole, not per sample, and
  irregular sampling does not bias the result; a sample beside a gap in the
  log represents at most half the local sampling step on that side, see
  ``model.sample_thickness``), vertical thickness (long laterals stop
  dominating) or equal. Along-hole weighting lets a long lateral carry most of
  the weight of a pooled statistic - ``filter_summary`` reports that share.
  The raw sample count ``n`` is always reported alongside.
* **Percentiles** are plain statistical percentiles (p10 < p50 < p90), *not*
  the oil-industry exceedance convention. They are read from the (weighted)
  empirical CDF with each sample placed at the middle of its weight
  (Hazen / Hyndman-Fan type 5, linearly interpolated, clamped to min/max).
  Unweighted, this equals ``numpy.percentile(..., method="hazen")``.
* **Standard deviation** is the population (ddof=0) value, weighted like the
  mean - the same definition as the zone table (``analysis/zones.py``).
* **Log-scale curves** (permeability, resistivity, or any curve whose display
  scale is ``log``) additionally get a geometric mean; permeability also gets
  a harmonic mean. Both use only positive values (``nNonPositive`` reports the
  rest).

Functions here are pure: they take a :class:`Project` plus arrays or a sample
table and return plain dicts / arrays whose keys are already the camelCase wire
names, so endpoints only add the ``nd()`` wrapping.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable

import numpy as np
import pandas as pd

from ..model import CurveMeta, Project

PERCENTILES = (10, 25, 50, 75, 90)
LOG_FAMILIES = ("perm", "resistivity")
GROUP_MODES = ("none", "zone", "well", "well_zone")
MIN_BINS, MAX_BINS = 10, 80
# position columns of the sample table that may stand in for a curve on a crossplot axis
# (a "depth plot": a curve against TVDSS or MD)
DEPTH_AXES = {
    "TVDSS": CurveMeta("TVDSS", family="depth", unit="m", description="True vertical depth below mean sea level"),
    "MD": CurveMeta("MD", family="depth", unit="m", description="Measured depth along hole"),
}


# ---------------------------------------------------------------- curve kinds
def curve_meta(project: Project, curve: str) -> CurveMeta:
    """Metadata for ``curve``; raises ``KeyError`` with a readable message when unknown."""
    meta = project.curves.get(curve) or DEPTH_AXES.get(curve)
    if meta is None:
        raise KeyError(f"Unknown curve {curve!r}.")
    return meta


def is_log_curve(meta: CurveMeta) -> bool:
    """Curves whose values span decades and are naturally analysed in log10."""
    return meta.scale == "log" or meta.family in LOG_FAMILIES


def is_discrete(meta: CurveMeta) -> bool:
    return meta.kind == "discrete"


def discrete_codes(meta: CurveMeta, values: np.ndarray | None = None) -> list[dict]:
    """``[{code, name}]`` for a discrete curve: declared codes plus any extra observed ones."""
    codes = {int(c): str(n) for c, n in meta.codes.items()}
    if values is not None:
        v = values[np.isfinite(values)]
        for c in np.unique(v.astype(np.int64)):
            codes.setdefault(int(c), str(int(c)))
    return [{"code": c, "name": codes[c]} for c in sorted(codes)]


# --------------------------------------------------------- weighted moments
def weighted_quantiles(values: np.ndarray, weights: np.ndarray | None, q: Iterable[float]) -> np.ndarray:
    """Quantiles (``q`` in 0..1) of finite ``values`` with non-negative ``weights``.

    Each sorted sample sits at cumulative-weight position ``(C_i - w_i/2) / W``
    and the CDF is linearly interpolated between samples (Hazen, type 5);
    quantiles beyond the first/last position clamp to min/max. With equal
    weights this is ``np.percentile(values, 100*q, method="hazen")``.
    """
    q = np.asarray(list(q), dtype=float)
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return np.full(q.shape, np.nan)
    w = np.ones_like(v) if weights is None else np.asarray(weights, dtype=float)
    order = np.argsort(v)
    v, w = v[order], w[order]
    total = w.sum()
    if not total > 0:
        w = np.ones_like(v)
        total = float(v.size)
    pos = (np.cumsum(w) - w / 2) / total
    return np.interp(q, pos, v)


def describe(
    values: np.ndarray,
    weights: np.ndarray | None = None,
    *,
    log: bool = False,
    harmonic: bool = False,
) -> dict:
    """Summary statistics of one sample set (NaNs are counted as missing).

    Returns ``n, nMissing, weight, mean, std, min, p10, p25, p50, p75, p90, max``
    and, with ``log``, ``geomean`` and ``nNonPositive``; with ``harmonic`` also
    ``harmean``. ``weight`` is the summed weight of the valid samples when
    weighted, else ``n``. When weights are given but sum to zero (e.g. ``tvd``
    weighting of a purely horizontal subset) the weighted statistics are
    undefined: ``weight`` is 0 and mean, std and percentiles are NaN (``min`` /
    ``max`` still describe the values). Geometric and harmonic means use the
    positive values only; zeros would make the harmonic mean 0, so dropping them
    biases it high - check ``nNonPositive``.
    """
    v = np.asarray(values, dtype=float)
    valid = np.isfinite(v)
    out: dict = {"n": int(valid.sum()), "nMissing": int((~valid).sum())}
    v = v[valid]
    w = None if weights is None else np.asarray(weights, dtype=float)[valid]
    keys = ["weight", "mean", "std", "min", *(f"p{p}" for p in PERCENTILES), "max"]
    if log:
        keys += ["geomean", "nNonPositive"]
    if harmonic:
        keys.append("harmean")
    if v.size == 0:
        out.update({k: (0 if k == "nNonPositive" else math.nan) for k in keys})
        out["weight"] = 0.0
        return out
    if w is not None and not w.sum() > 0:
        out.update({k: (0 if k == "nNonPositive" else math.nan) for k in keys})
        out.update({"weight": 0.0, "min": float(v.min()), "max": float(v.max())})
        if log:
            out["nNonPositive"] = int((v <= 0).sum())
        return out
    ww = np.ones_like(v) if w is None else w
    wsum = float(ww.sum())
    mean = float(np.dot(ww, v) / wsum)
    out["weight"] = wsum if w is not None else float(v.size)
    out["mean"] = mean
    out["std"] = float(math.sqrt(max(float(np.dot(ww, (v - mean) ** 2) / wsum), 0.0)))
    out["min"] = float(v.min())
    qs = weighted_quantiles(v, ww, [p / 100 for p in PERCENTILES])
    for p, val in zip(PERCENTILES, qs):
        out[f"p{p}"] = float(val)
    out["max"] = float(v.max())
    if log or harmonic:
        pos = v > 0
        wp = ww[pos]
        if log:
            out["nNonPositive"] = int((~pos).sum())
            out["geomean"] = float(np.exp(np.dot(wp, np.log(v[pos])) / wp.sum())) if pos.any() else math.nan
        if harmonic:
            out["harmean"] = float(wp.sum() / np.dot(wp, 1.0 / v[pos])) if pos.any() else math.nan
    return out


def weighted_pearson(x: np.ndarray, y: np.ndarray, w: np.ndarray | None = None) -> float:
    """Pearson correlation of finite paired arrays, optionally weighted."""
    if x.size < 3:
        return math.nan
    w = np.ones_like(x) if w is None else w
    W = w.sum()
    mx, my = np.dot(w, x) / W, np.dot(w, y) / W
    dx, dy = x - mx, y - my
    sxx, syy, sxy = np.dot(w, dx * dx), np.dot(w, dy * dy), np.dot(w, dx * dy)
    if sxx <= 0 or syy <= 0:
        return math.nan
    return float(np.clip(sxy / math.sqrt(sxx * syy), -1.0, 1.0))


def average_ranks(x: np.ndarray) -> np.ndarray:
    """1-based ranks, ties sharing their average rank (as ``scipy.stats.rankdata``)."""
    order = np.argsort(x)
    xs = x[order]
    starts = np.flatnonzero(np.r_[True, xs[1:] != xs[:-1]])
    ends = np.r_[starts[1:], xs.size]
    ranks = np.empty(x.size)
    ranks[order] = np.repeat((starts + ends + 1) / 2, ends - starts)
    return ranks


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    """Spearman rank correlation (unweighted; ties get average ranks)."""
    if x.size < 3:
        return math.nan
    return weighted_pearson(average_ranks(x), average_ranks(y))


# ------------------------------------------------------------------- groups
@dataclass
class Group:
    """One group of samples. ``index`` holds row positions into the sample table."""

    key: str
    label: str
    index: np.ndarray
    well: str | None = None
    zone: str | None = None
    code: int | None = None

    def info(self) -> dict:
        d: dict = {"key": self.key, "label": self.label}
        if self.well is not None:
            d["well"] = self.well
        if self.zone is not None:
            d["zone"] = self.zone
        if self.code is not None:
            d["code"] = self.code
        return d


@dataclass
class Grouping:
    mode: str  # none | zone | well | well_zone | discrete
    groups: list[Group] = field(default_factory=list)
    n_ungrouped: int = 0  # samples whose group key is missing (no zone / no code)
    curve: str | None = None  # the discrete curve for mode 'discrete'


def group_curve(project: Project, group_by: str | None) -> str | None:
    """The extra sample column a ``groupBy`` needs (a discrete curve), if any."""
    if group_by in (None, *GROUP_MODES):
        return None
    meta = project.curves.get(group_by)
    if meta is None or not is_discrete(meta):
        raise ValueError(
            f"groupBy must be one of {', '.join(GROUP_MODES)} or a discrete curve; got {group_by!r}."
        )
    return group_by


def _runs(keys: np.ndarray) -> dict:
    """Row positions per distinct key."""
    order = np.argsort(keys, kind="stable")
    sk = keys[order]
    starts = np.flatnonzero(np.r_[True, sk[1:] != sk[:-1]]) if sk.size else np.zeros(0, int)
    ends = np.r_[starts[1:], sk.size]
    return {sk[a].item(): order[a:b] for a, b in zip(starts, ends)}


def group_samples(
    project: Project, s: pd.DataFrame, group_by: str | None, values: list[str] | None = None
) -> Grouping:
    """Split the sample table ``s`` (from ``Project.samples``) into ordered groups.

    Zones come in stratigraphic order, wells in project order, discrete groups
    by code. Samples without a zone (``ZONE == -1``) or without a code are left
    out of the groups and counted in ``n_ungrouped``; empty groups are omitted.
    With ``values`` (curve names) a group must also hold at least one valid
    value of one of them - a well with a path but no logs is not a group.
    """
    grouping = _group_rows(project, s, group_by)
    if values and grouping.groups:
        has = np.zeros(len(s), dtype=bool)
        for c in values:
            if c in s.columns:
                has |= np.isfinite(s[c].to_numpy(dtype=float))
        grouping.groups = [g for g in grouping.groups if has[g.index].any()]
    return grouping


def _group_rows(project: Project, s: pd.DataFrame, group_by: str | None) -> Grouping:
    mode = group_by or "none"
    n = len(s)
    if mode == "none":
        return Grouping("none")
    zones = s["ZONE"].to_numpy(dtype=np.int64) if n else np.zeros(0, np.int64)
    well_idx = s["WELL"].cat.codes.to_numpy(dtype=np.int64) if n else np.zeros(0, np.int64)
    wells = list(project.wells)
    zone_pos = {z.code: i for i, z in enumerate(project.zones)}
    zone_name = {z.code: z.name for z in project.zones}
    if mode == "zone":
        runs = _runs(zones)
        groups = [
            Group(zone_name[z.code], z.name, runs[z.code], zone=z.name)
            for z in project.zones
            if z.code in runs
        ]
        return Grouping(mode, groups, int(n - sum(g.index.size for g in groups)))
    if mode == "well":
        runs = _runs(well_idx)
        groups = [Group(wells[i], wells[i], runs[i], well=wells[i]) for i in sorted(runs)]
        return Grouping(mode, groups, 0)
    if mode == "well_zone":
        zr = pd.Series(zones).map(zone_pos).fillna(-1).to_numpy(dtype=np.int64)
        keep = zr >= 0
        combo = np.where(keep, well_idx * (len(project.zones) + 1) + zr, -1)
        runs = _runs(combo)
        groups = []
        for k in sorted(k for k in runs if k >= 0):
            wi, zi = divmod(k, len(project.zones) + 1)
            z = project.zones[zi]
            groups.append(
                Group(f"{wells[wi]}|{z.name}", f"{wells[wi]} · {z.name}", runs[k], well=wells[wi], zone=z.name)
            )
        return Grouping(mode, groups, int((~keep).sum()))
    curve = group_curve(project, mode)
    vals = s[curve].to_numpy(dtype=float)
    ok = np.isfinite(vals)
    codes = np.where(ok, vals, -(2**31)).astype(np.int64)
    runs = _runs(codes)
    labels = {c["code"]: c["name"] for c in discrete_codes(project.curves[curve], vals)}
    groups = [
        Group(str(c), labels.get(c, str(c)), runs[c], code=int(c)) for c in sorted(runs) if c != -(2**31)
    ]
    return Grouping("discrete", groups, int((~ok).sum()), curve=curve)


# --------------------------------------------------------------- statistics
def statistics(
    project: Project,
    s: pd.DataFrame,
    curves: list[str],
    group_by: str | None = "none",
    weighted: bool = True,
) -> dict:
    """Per group x curve summary statistics over the sample table ``s``.

    Returns ``{"groups": [info + {"stats": {curve: describe()}}], "overall":
    {"stats": ...}, "nUngrouped": int}``.
    """
    grouping = group_samples(project, s, group_by, values=curves)
    w_all = s["W"].to_numpy(dtype=float) if weighted else None
    opts = {}
    for c in curves:
        meta = curve_meta(project, c)
        opts[c] = {"log": is_log_curve(meta), "harmonic": meta.family == "perm"}
    values = {c: s[c].to_numpy(dtype=float) for c in curves}

    def block(index: np.ndarray | None) -> dict:
        out = {}
        for c in curves:
            v = values[c] if index is None else values[c][index]
            w = None if w_all is None else (w_all if index is None else w_all[index])
            out[c] = describe(v, w, **opts[c])
        return out

    return {
        "groups": [{**g.info(), "stats": block(g.index)} for g in grouping.groups],
        "overall": {"key": "all", "label": "All", "stats": block(None)},
        "nUngrouped": grouping.n_ungrouped,
    }


# ---------------------------------------------------------------- histogram
def freedman_diaconis_bins(t: np.ndarray, lo: float, hi: float) -> int:
    """Number of bins over [lo, hi] from the Freedman-Diaconis rule, capped to 10..80."""
    if t.size < 2 or not hi > lo:
        return MIN_BINS
    q25, q75 = np.percentile(t, [25, 75])
    iqr = q75 - q25
    if not iqr > 0:
        return MIN_BINS
    width = 2 * iqr / t.size ** (1 / 3)
    return int(np.clip(math.ceil((hi - lo) / width), MIN_BINS, MAX_BINS))


def robust_range(t: np.ndarray) -> tuple[float, float]:
    """Display range of transformed values ``t``: min..max unless a tail is an extreme outlier.

    A tail is trimmed to the 0.1 / 99.9 percentile when the extreme value lies
    more than half the central (p0.1..p99.9) width beyond it - so one spike
    (e.g. GR = 1000 API) does not squash the whole histogram into one bar.
    """
    lo, hi = float(t.min()), float(t.max())
    if t.size < 50:
        return lo, hi
    p_lo, p_hi = np.percentile(t, [0.1, 99.9])
    width = p_hi - p_lo
    if width > 0:
        if hi > p_hi + 0.5 * width:
            hi = float(p_hi)
        if lo < p_lo - 0.5 * width:
            lo = float(p_lo)
    return lo, hi


def ecdf_points(values: np.ndarray, weights: np.ndarray | None, max_points: int = 200) -> tuple[np.ndarray, np.ndarray]:
    """Empirical (weighted) CDF as at most ``max_points`` ``(value, cumulative fraction)`` pairs."""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return np.zeros(0), np.zeros(0)
    if v.size <= max_points:
        order = np.argsort(v, kind="stable")
        w = np.ones(v.size) if weights is None else np.asarray(weights, dtype=float)[order]
        f = np.cumsum(w) / w.sum() if w.sum() > 0 else np.arange(1, v.size + 1) / v.size
        return v[order], f
    f = np.linspace(0, 1, max_points)
    return weighted_quantiles(v, weights, f), f


def _hist_block(t: np.ndarray, w: np.ndarray, edges_t: np.ndarray, raw: np.ndarray, raw_w, n_nonpos: int, opts: dict) -> dict:
    counts, _ = np.histogram(t, bins=edges_t)
    wsum, _ = np.histogram(t, bins=edges_t, weights=w)
    total = float(w.sum())
    below = float(w[t < edges_t[0]].sum())
    above = float(w[t > edges_t[-1]].sum())
    fin = np.isfinite(raw)
    cx, cf = ecdf_points(raw[fin], None if raw_w is None else raw_w[fin])
    return {
        "counts": counts.astype(int).tolist(),
        "weights": wsum.tolist(),
        "fraction": (wsum / total).tolist() if total > 0 else [0.0] * counts.size,
        "fractionBelow": below / total if total > 0 else 0.0,
        "fractionAbove": above / total if total > 0 else 0.0,
        "nNonPositive": n_nonpos,
        "cdf": {"x": cx, "f": cf},
        "stats": describe(raw, raw_w, **opts),
    }


def histogram(
    project: Project,
    s: pd.DataFrame,
    curve: str,
    group_by: str | None = "none",
    bins: int | None = None,
    value_range: tuple[float, float] | None = None,
    log: bool | None = None,
    weighted: bool = True,
) -> dict:
    """Histogram of a continuous curve (shared bin edges across groups) or proportions of a discrete one."""
    meta = curve_meta(project, curve)
    grouping = group_samples(project, s, group_by, values=[curve])
    v_all = s[curve].to_numpy(dtype=float)
    w_all = s["W"].to_numpy(dtype=float) if weighted else np.ones(len(s))
    common = {"curve": curve, "unit": meta.unit, "groupBy": group_by or "none", "weighted": weighted,
              "nUngrouped": grouping.n_ungrouped}
    index_sets = [(None, None)] + [(g, g.index) for g in grouping.groups]

    if is_discrete(meta):
        codes = discrete_codes(meta, v_all)
        code_arr = np.array([c["code"] for c in codes], dtype=float)

        def prop(idx):
            v = v_all if idx is None else v_all[idx]
            w = w_all if idx is None else w_all[idx]
            ok = np.isfinite(v)
            n = np.array([int(np.sum(v[ok] == c)) for c in code_arr], dtype=int)
            ws = np.array([float(w[ok][v[ok] == c].sum()) for c in code_arr])
            tot = ws.sum()
            return {"n": n.tolist(), "weights": ws.tolist(),
                    "fraction": (ws / tot).tolist() if tot > 0 else [0.0] * len(codes),
                    "nTotal": int(ok.sum()), "nMissing": int((~ok).sum())}

        blocks = [prop(idx) for _, idx in index_sets]
        return {**common, "kind": "discrete", "codes": codes, "overall": {"key": "all", "label": "All", **blocks[0]},
                "groups": [{**g.info(), **b} for (g, _), b in zip(index_sets[1:], blocks[1:])]}

    use_log = is_log_curve(meta) if log is None else bool(log)
    finite = np.isfinite(v_all)
    usable = finite & (v_all > 0) if use_log else finite
    t_all = np.full(v_all.shape, np.nan)
    t_all[usable] = np.log10(v_all[usable]) if use_log else v_all[usable]
    t_ok = t_all[usable]
    if value_range is not None:
        lo, hi = float(value_range[0]), float(value_range[1])
        if use_log:
            if lo <= 0 or hi <= 0:
                raise ValueError("A log-scale histogram range must be positive.")
            lo, hi = math.log10(lo), math.log10(hi)
        if not hi > lo:
            raise ValueError("range must be [min, max] with min < max.")
    elif t_ok.size:
        lo, hi = robust_range(t_ok)
    else:
        lo, hi = 0.0, 1.0
    if hi <= lo:  # constant data
        pad = abs(lo) * 0.05 or 0.5
        lo, hi = lo - pad, hi + pad
    in_range = t_ok[(t_ok >= lo) & (t_ok <= hi)]
    nb = int(np.clip(bins, 1, 500)) if bins else freedman_diaconis_bins(in_range, lo, hi)
    edges_t = np.linspace(lo, hi, nb + 1)
    edges = 10**edges_t if use_log else edges_t
    opts = {"log": is_log_curve(meta), "harmonic": meta.family == "perm"}

    def block(idx):
        sel = np.arange(len(s)) if idx is None else idx
        u = usable[sel]
        raw_w = w_all[sel] if weighted else None
        n_nonpos = int((finite[sel] & ~u).sum()) if use_log else 0
        return _hist_block(t_all[sel][u], w_all[sel][u], edges_t, v_all[sel], raw_w, n_nonpos, opts)

    blocks = [block(idx) for _, idx in index_sets]
    return {
        **common,
        "kind": "continuous",
        "log": use_log,
        "edges": edges.tolist(),
        "overall": {"key": "all", "label": "All", **blocks[0]},
        "groups": [{**g.info(), **b} for (g, _), b in zip(index_sets[1:], blocks[1:])],
    }


# ------------------------------------------------------------------ raincloud
def kernel_density(
    t: np.ndarray, w: np.ndarray, lo: float, hi: float, n_grid: int = 160
) -> tuple[np.ndarray | None, float]:
    """Weighted Gaussian kernel density of ``t`` on ``n_grid`` points spanning ``[lo, hi]``.

    Bandwidth by Silverman's rule of thumb, ``0.9 * min(std, IQR / 1.34) * n_eff ** -0.2``,
    with the weighted standard deviation and the effective sample size
    ``n_eff = (sum w)^2 / sum w^2`` so that thickness weighting neither sharpens
    nor blurs the curve. Computed by binning onto a fine lattice and smoothing,
    which is exact enough for display and independent of the sample count.
    The density integrates to the fraction of the weight lying inside
    ``[lo, hi]`` (1 when the range covers the data). Returns ``(None, nan)``
    when there are fewer than 3 values or no spread.
    """
    ok = np.isfinite(t) & np.isfinite(w) & (w > 0)
    t, w = t[ok], w[ok]
    if t.size < 3 or not hi > lo:
        return None, math.nan
    wsum = float(w.sum())
    mean = float(np.dot(w, t) / wsum)
    std = math.sqrt(max(float(np.dot(w, (t - mean) ** 2) / wsum), 0.0))
    q25, q75 = weighted_quantiles(t, w, [0.25, 0.75])
    spread = min(std, (q75 - q25) / 1.34) if q75 > q25 else std
    if not spread > 0:
        return None, math.nan
    n_eff = wsum**2 / float(np.dot(w, w))
    h = 0.9 * spread * n_eff ** (-0.2)
    # fine lattice padded by 4 bandwidths so mass near the edges is not folded back in
    pad = 4 * h
    fine = 2048
    a, b = lo - pad, hi + pad
    step = (b - a) / fine
    counts, _ = np.histogram(t, bins=fine, range=(a, b), weights=w)
    radius = int(math.ceil(4 * h / step))
    k = np.exp(-0.5 * (np.arange(-radius, radius + 1) * step / h) ** 2)
    k /= k.sum()
    dens = np.convolve(counts, k, mode="same") / (wsum * step)
    centres = a + (np.arange(fine) + 0.5) * step
    grid = np.linspace(lo, hi, n_grid)
    return np.interp(grid, centres, dens), float(h)


def raincloud(
    project: Project,
    s: pd.DataFrame,
    curve: str,
    group_by: str | None = "none",
    log: bool | None = None,
    weighted: bool = True,
    max_points: int = 500,
    value_range: tuple[float, float] | None = None,
    n_grid: int = 160,
    seed: int = 0,
) -> dict:
    """The three layers of a raincloud plot per group of a continuous curve.

    * **cloud** - a kernel density estimate on a grid shared by all groups
      (:func:`kernel_density`; on a log10 axis for log-scale curves), so shapes
      are comparable and bimodality is visible where a box plot hides it;
    * **box** - the summary statistics of :func:`describe` (p10 ... p90, mean);
    * **rain** - a reproducible random subsample of at most ``max_points`` raw
      values per group, stratified by well so short wells stay visible, each
      with a fixed jitter in [0, 1) so the drawing does not shuffle on refetch.

    The density is in units of 1 / (axis unit) - per log10 unit on a log axis.
    """
    meta = curve_meta(project, curve)
    if is_discrete(meta):
        raise ValueError(f"A raincloud needs a continuous curve; {curve} is discrete (use the proportions view).")
    grouping = group_samples(project, s, group_by, values=[curve])
    v_all = s[curve].to_numpy(dtype=float)
    w_all = s["W"].to_numpy(dtype=float) if weighted else np.ones(len(s))
    md_all = s["MD"].to_numpy(dtype=float)
    well_all = s["WELL"].cat.codes.to_numpy(dtype=np.int64) if len(s) else np.zeros(0, np.int64)
    use_log = is_log_curve(meta) if log is None else bool(log)
    finite = np.isfinite(v_all)
    usable = finite & (v_all > 0) if use_log else finite
    t_all = np.full(v_all.shape, np.nan)
    t_all[usable] = np.log10(v_all[usable]) if use_log else v_all[usable]
    t_ok = t_all[usable]
    if value_range is not None:
        lo, hi = float(value_range[0]), float(value_range[1])
        if use_log:
            if lo <= 0 or hi <= 0:
                raise ValueError("A log-scale range must be positive.")
            lo, hi = math.log10(lo), math.log10(hi)
        if not hi > lo:
            raise ValueError("range must be [min, max] with min < max.")
    elif t_ok.size:
        lo, hi = robust_range(t_ok)
    else:
        lo, hi = 0.0, 1.0
    if hi <= lo:  # constant data
        pad = abs(lo) * 0.05 or 0.5
        lo, hi = lo - pad, hi + pad
    grid_t = np.linspace(lo, hi, n_grid)
    opts = {"log": is_log_curve(meta), "harmonic": meta.family == "perm"}
    rng = np.random.default_rng(seed)

    def block(idx: np.ndarray | None) -> dict:
        sel = np.arange(len(s)) if idx is None else idx
        u = usable[sel]
        rows = sel[u]
        density, h = kernel_density(t_all[rows], w_all[rows], lo, hi, n_grid)
        picks = rows[stratified_subsample(well_all[rows], max_points, seed=seed, min_per_stratum=5)] if rows.size else rows
        return {
            "stats": describe(v_all[sel], w_all[sel] if weighted else None, **opts),
            "density": density,
            "densityMax": float(density.max()) if density is not None else None,
            "bandwidth": h,
            "nNonPositive": int((finite[sel] & ~u).sum()) if use_log else 0,
            "nOutOfRange": int(((t_all[rows] < lo) | (t_all[rows] > hi)).sum()),
            "points": {
                "value": v_all[picks],
                "well": well_all[picks],
                "md": md_all[picks],
                "jitter": rng.random(picks.size),
            },
            "nShown": int(picks.size),
            "decimated": bool(picks.size < rows.size),
        }

    return {
        "curve": curve,
        "unit": meta.unit,
        "groupBy": group_by or "none",
        "weighted": weighted,
        "log": use_log,
        "range": [float(10**lo) if use_log else lo, float(10**hi) if use_log else hi],
        "grid": 10**grid_t if use_log else grid_t,
        "wells": list(project.wells),
        "nUngrouped": grouping.n_ungrouped,
        "overall": {"key": "all", "label": "All", **block(None)},
        "groups": [{**g.info(), **block(g.index)} for g in grouping.groups],
    }


# ---------------------------------------------------------------- line fits
def fit_line(
    x: np.ndarray, y: np.ndarray, w: np.ndarray | None = None, method: str = "linear"
) -> dict:
    """Straight-line fit of y on x: ``linear`` (OLS of y on x) or ``rma`` (reduced major axis).

    * OLS, slope ``r * sy / sx``, *predicts y from x*: it is the conditional
      mean of y given x, which is what a transform used to fill a model (e.g.
      log10(k) from porosity) should be. Its slope is attenuated when x itself
      is noisy.
    * RMA (geometric-mean regression), slope ``sign(r) * sy / sx``, is
      symmetric in x and y: it *describes the relation* when both carry error
      and reproduces the spread of y, but it is not a predictor.

    Both pass through the (weighted) means. Fitted in log10(y), the
    back-transform ``10**fit`` is the conditional median (geometric mean) of
    y, not its arithmetic mean (Jensen et al., Statistics for Petroleum
    Engineers and Geoscientists, regression chapters). Returns slope,
    intercept, r, r2, n.
    """
    n = int(x.size)
    nan = {"slope": math.nan, "intercept": math.nan, "r": math.nan, "r2": math.nan, "n": n}
    if n < 3:
        return nan
    w = np.ones_like(x) if w is None else w
    W = w.sum()
    mx, my = np.dot(w, x) / W, np.dot(w, y) / W
    sx = math.sqrt(np.dot(w, (x - mx) ** 2) / W)
    sy = math.sqrt(np.dot(w, (y - my) ** 2) / W)
    if sx == 0 or sy == 0:
        return nan
    r = float(np.clip(np.dot(w, (x - mx) * (y - my)) / W / (sx * sy), -1, 1))
    slope = r * sy / sx if method == "linear" else math.copysign(sy / sx, r)
    return {"slope": float(slope), "intercept": float(my - slope * mx), "r": r, "r2": r * r, "n": n}


def _fmt(v: float) -> str:
    return f"{v:.4g}"


def equation_text(fit: dict, xname: str, yname: str, log_x: bool = False, log_y: bool = False) -> str:
    """Human-readable fitted line, e.g. ``log10(KLOGH) = 14.2*PHIT - 1.1``."""
    if not math.isfinite(fit.get("slope", math.nan)):
        return ""
    xs = f"log10({xname})" if log_x else xname
    ys = f"log10({yname})" if log_y else yname
    b = fit["intercept"]
    sign = "-" if b < 0 else "+"
    return f"{ys} = {_fmt(fit['slope'])}*{xs} {sign} {_fmt(abs(b))}"


# ------------------------------------------------------------- subsampling
def stratified_subsample(strata: np.ndarray, max_points: int, seed: int = 0, min_per_stratum: int = 25) -> np.ndarray:
    """Sorted row positions of a reproducible random subsample of at most ``max_points``.

    Every stratum (e.g. a well-zone pair) keeps a share proportional to its
    size but at least ``min_per_stratum`` samples (or all of them if fewer),
    so thin zones and short wells stay visible in a decimated cloud.
    """
    n = strata.size
    if n <= max_points:
        return np.arange(n)
    rng = np.random.default_rng(seed)
    runs = _runs(strata)
    sizes = np.array([idx.size for idx in runs.values()])
    floor_n = min(min_per_stratum, max_points // max(len(runs), 1))

    def take(f: float) -> np.ndarray:
        return np.minimum(sizes, np.maximum(floor_n, np.floor(sizes * f).astype(int)))

    lo, hi = 0.0, 1.0
    for _ in range(40):  # bisection on the sampling fraction
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if take(mid).sum() <= max_points else (lo, mid)
    k = take(lo)
    picks = [rng.choice(idx, size=kk, replace=False) for idx, kk in zip(runs.values(), k) if kk > 0]
    return np.sort(np.concatenate(picks)) if picks else np.zeros(0, dtype=int)


def density_grid(tx: np.ndarray, ty: np.ndarray, nx: int = 60, ny: int = 60) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """2D sample-count histogram ``counts[ny, nx]`` over the data extent (transformed space)."""
    if tx.size == 0:
        return np.zeros(nx + 1), np.zeros(ny + 1), np.zeros((ny, nx))
    xe = np.linspace(tx.min(), tx.max() if tx.max() > tx.min() else tx.min() + 1, nx + 1)
    ye = np.linspace(ty.min(), ty.max() if ty.max() > ty.min() else ty.min() + 1, ny + 1)
    counts, _, _ = np.histogram2d(ty, tx, bins=[ye, xe])
    return xe, ye, counts


# --------------------------------------------------------------- crossplot
def crossplot(
    project: Project,
    s: pd.DataFrame,
    x: str,
    y: str,
    color: str | None = None,
    group_by: str | None = "none",
    max_points: int = 8000,
    log_x: bool | None = None,
    log_y: bool | None = None,
    fit: str = "none",
    weighted: bool = True,
    seed: int = 0,
) -> dict:
    """Scatter of two curves with optional colour, per-group line fits and a density grid.

    Fits, correlations and the density grid use *all* qualifying samples; only
    the returned points are decimated (stratified by well and zone).
    """
    mx, my = curve_meta(project, x), curve_meta(project, y)
    if is_discrete(mx) or is_discrete(my):
        raise ValueError("Crossplot axes must be continuous curves; use a discrete curve as colour or groupBy.")
    if fit not in ("none", "linear", "rma"):
        raise ValueError("fit must be 'none', 'linear' or 'rma'.")
    lx = is_log_curve(mx) if log_x is None else bool(log_x)
    ly = is_log_curve(my) if log_y is None else bool(log_y)
    xv, yv = s[x].to_numpy(dtype=float), s[y].to_numpy(dtype=float)
    both = np.isfinite(xv) & np.isfinite(yv)
    ok = both.copy()
    if lx:
        ok &= xv > 0
    if ly:
        ok &= yv > 0
    n_nonpos = int((both & ~ok).sum())
    sub = s.loc[ok].reset_index(drop=True)
    xv, yv = xv[ok], yv[ok]
    tx = np.log10(xv) if lx else xv
    ty = np.log10(yv) if ly else yv
    w = sub["W"].to_numpy(dtype=float) if weighted else None
    well_idx = sub["WELL"].cat.codes.to_numpy(dtype=np.int64)
    zone = sub["ZONE"].to_numpy(dtype=np.int64)

    grouping = group_samples(project, sub, group_by)

    def fit_for(idx):
        if fit == "none":
            return None
        xx, yy = (tx, ty) if idx is None else (tx[idx], ty[idx])
        ww = None if w is None else (w if idx is None else w[idx])
        f = fit_line(xx, yy, ww, fit)
        f["method"] = fit
        f["equation"] = equation_text(f, x, y, lx, ly)
        if xx.size and math.isfinite(f["slope"]):
            ends_t = np.array([xx.min(), xx.max()])
            yt = f["intercept"] + f["slope"] * ends_t
            f["line"] = {"x": (10**ends_t if lx else ends_t).tolist(), "y": (10**yt if ly else yt).tolist()}
        else:
            f["line"] = None
        return f

    strata = zone_group_strata(sub, len(project.zones))
    keep = stratified_subsample(strata, max(int(max_points), 1), seed)
    xe, ye, dens = density_grid(tx, ty)

    color_info = None
    color_values = None
    if color:
        if color == "zone":
            color_info = {"name": "zone", "kind": "discrete",
                          "codes": [{"code": z.code, "name": z.name} for z in project.zones]}
            color_values = zone.astype(float)
        elif color == "well":
            color_info = {"name": "well", "kind": "discrete",
                          "codes": [{"code": i, "name": n} for i, n in enumerate(project.wells)]}
            color_values = well_idx.astype(float)
        else:
            cm = curve_meta(project, color)
            color_values = sub[color].to_numpy(dtype=float)
            color_info = {"name": color, "kind": cm.kind, "unit": cm.unit, "log": is_log_curve(cm)}
            if is_discrete(cm):
                color_info["codes"] = discrete_codes(cm, color_values)

    group_of = np.full(len(sub), -1, dtype=np.int64)
    for gi, g in enumerate(grouping.groups):
        group_of[g.index] = gi

    return {
        "x": {"curve": x, "unit": mx.unit, "log": lx},
        "y": {"curve": y, "unit": my.unit, "log": ly},
        "nTotal": int(len(sub)),
        "nShown": int(keep.size),
        "decimated": bool(keep.size < len(sub)),
        "nNonPositive": n_nonpos,
        "weighted": weighted,
        "wells": list(project.wells),
        "points": {
            "x": xv[keep], "y": yv[keep], "well": well_idx[keep], "zone": zone[keep],
            "md": sub["MD"].to_numpy(dtype=float)[keep], "group": group_of[keep],
            "color": None if color_values is None else color_values[keep],
        },
        "color": color_info,
        "groupBy": group_by or "none",
        "groups": [{**g.info(), "n": int(g.index.size), "fit": fit_for(g.index)} for g in grouping.groups],
        "fit": fit_for(None),
        "pearson": weighted_pearson(tx, ty, w),
        "spearman": spearman(tx, ty),
        "density": {
            "xEdges": (10**xe if lx else xe).tolist(),
            "yEdges": (10**ye if ly else ye).tolist(),
            "counts": dens,
        },
    }


# ------------------------------------------------------- correlation matrix
def correlation_matrix(
    s: pd.DataFrame,
    curves: list[str],
    method: str = "pearson",
    log: Iterable[str] = (),
    weighted: bool = True,
) -> dict:
    """Pairwise-complete correlation matrix; ``log`` curves are log10-transformed first
    (non-positive values treated as missing). Spearman is unweighted (rank based)."""
    if method not in ("pearson", "spearman"):
        raise ValueError("coefficient must be 'pearson' or 'spearman'.")
    log = set(log)
    cols = {}
    for c in curves:
        v = s[c].to_numpy(dtype=float)
        if c in log:
            v = np.where(v > 0, np.log10(np.where(v > 0, v, 1.0)), np.nan)
        cols[c] = v
    w_all = s["W"].to_numpy(dtype=float) if weighted else None
    k = len(curves)
    r = np.full((k, k), np.nan)
    n = np.zeros((k, k), dtype=int)
    for i in range(k):
        vi = cols[curves[i]]
        for j in range(i, k):
            vj = cols[curves[j]]
            ok = np.isfinite(vi) & np.isfinite(vj)
            n[i, j] = n[j, i] = int(ok.sum())
            if i == j:
                r[i, i] = 1.0 if ok.sum() >= 3 and np.nanstd(vi[ok]) > 0 else math.nan
                continue
            if method == "spearman":
                val = spearman(vi[ok], vj[ok])
            else:
                val = weighted_pearson(vi[ok], vj[ok], None if w_all is None else w_all[ok])
            r[i, j] = r[j, i] = val
    return {"curves": list(curves), "coefficient": method, "log": [c for c in curves if c in log],
            "weighted": weighted and method == "pearson", "matrix": r.tolist(), "n": n.tolist()}


def zone_group_strata(s: pd.DataFrame, n_zones: int) -> np.ndarray:
    """Integer stratum id per sample combining well and zone (for stratified subsampling)."""
    return s["WELL"].cat.codes.to_numpy(dtype=np.int64) * (n_zones + 2) + (s["ZONE"].to_numpy(dtype=np.int64) + 1)

