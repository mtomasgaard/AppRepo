"""Scale-up of well logs to grid cells ("blocked wells") and declustering weights.

Samples always come from ``Project.samples(curves, Filter)`` so that every
selection rule of the app (wells, cutoffs, inclination / position-uncertainty
limits, manual exclude-intervals) applies to modelling unchanged, and they are
placed in cells by :func:`logatlas.grid.wells.locate` - the same point-in-cell
test the Grid QC view uses.

Method notes
------------
* **Points or lines.** A sample is assigned to the cell that contains its
  point. With ``weighting='length'`` (default) it counts with the along-hole
  length it represents (``DMD``), which is the "treat log as lines" answer to
  within one sample spacing; ``'equal'`` counts samples ("as points").
* **Averaging.** arithmetic (additive properties: porosity, N/G, saturation
  x porosity), harmonic and geometric (permeability across / without layering),
  median, rms, minimum, maximum; discrete logs take the code with the largest
  length ("most of").
* **Bias to a discrete log.** With ``biasCurve`` (normally the facies log) the
  cell first gets its most-of code and the continuous average then uses only
  the samples of that code, so a sand cell is not diluted by its shale streaks.
* **Zone match.** With ``zoneMatch`` a sample is used only when its zone log
  agrees with the grid zone of the cell it falls in. Where well picks and grid
  horizons disagree - structural uncertainty, and above all the vertical
  position uncertainty of horizontal wells - this stops rock from one zone
  conditioning another.
* **Coverage.** ``minSamples`` and ``minCoverage`` (along-hole length in the
  cell / cell thickness) drop cells the well merely clips.

Horizontal wells put many cells in one layer. Their blocked values are honest
conditioning data, but they are clustered and often placed preferentially in
good rock; :func:`decluster_weights` gives the weights that stop them from
dominating the target histogram and the vertical trend.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from ..model import NO_ZONE, Filter
from .simbox import SimBox
from .variogram import ModelingError

CONTINUOUS_METHODS = ("arithmetic", "harmonic", "geometric", "median", "rms", "minimum", "maximum")
WEIGHTINGS = ("length", "equal")


@dataclass(frozen=True)
class ScaleUpSpec:
    method: str = "arithmetic"
    weighting: str = "length"
    min_samples: int = 1
    min_coverage: float = 0.0
    bias_curve: str | None = None
    zone_match: bool = True

    @classmethod
    def from_dict(cls, d: dict | None) -> "ScaleUpSpec":
        d = d or {}
        spec = cls(
            method=str(d.get("method") or "arithmetic"),
            weighting=str(d.get("weighting") or "length"),
            min_samples=int(d.get("minSamples") or 1),
            min_coverage=float(d.get("minCoverage") or 0.0),
            bias_curve=d.get("biasCurve") or None,
            zone_match=d.get("zoneMatch", True) is not False,
        )
        if spec.method not in CONTINUOUS_METHODS:
            raise ModelingError(f"Unknown scale-up method {spec.method!r}; use one of {', '.join(CONTINUOUS_METHODS)}.")
        if spec.weighting not in WEIGHTINGS:
            raise ModelingError("Scale-up weighting must be 'length' (logs as lines) or 'equal' (logs as points).")
        if spec.min_samples < 1 or spec.min_coverage < 0:
            raise ModelingError("minSamples must be at least 1 and minCoverage must not be negative.")
        return spec

    def to_dict(self) -> dict:
        return {
            "method": self.method, "weighting": self.weighting, "minSamples": self.min_samples,
            "minCoverage": self.min_coverage, "biasCurve": self.bias_curve, "zoneMatch": self.zone_match,
        }


# ------------------------------------------------------------------- location
def locate_all(model, project) -> pd.DataFrame:
    """Cell of every log sample of every well: ``WELL, MD, I, J, K`` (0-based; -1 outside).

    Location depends only on the well paths and the grid, so it is computed
    once and joined to whatever samples a filter lets through.
    """
    from ..grid.wells import locate

    s = project.samples([], Filter(apply_exclusions=False))
    ijk = locate(model, s["X"].to_numpy(), s["Y"].to_numpy(), s["TVDSS"].to_numpy())
    out = pd.DataFrame({"WELL": s["WELL"].astype(str).to_numpy(), "MD": s["MD"].to_numpy(), "I": ijk[:, 0], "J": ijk[:, 1], "K": ijk[:, 2]})
    return out.drop_duplicates(["WELL", "MD"])


def located_samples(model, project, curves: list[str], flt: Filter, location: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Samples passing ``flt`` (its zone criterion aside) that fall in active cells.

    The filter's zone selection is dropped on purpose: the interval being
    modelled is chosen by grid layers, and the zone log is used by the
    ``zoneMatch`` rule of the scale-up instead. Returns the samples with
    ``I, J, K`` columns and the location statistics.
    """
    s = project.samples(curves, replace(flt, zones=None))
    s["WELL"] = s["WELL"].astype(str)
    s = s.merge(location, on=["WELL", "MD"], how="left")
    s["WELL"] = pd.Categorical(s["WELL"], categories=list(project.wells))
    ijk = s[["I", "J", "K"]].to_numpy(dtype=float)
    inside = np.isfinite(ijk).all(axis=1) & (ijk >= 0).all(axis=1)
    idx = np.where(inside[:, None], ijk, 0).astype(np.int64)
    active = inside & model.active[idx[:, 0], idx[:, 1], idx[:, 2]]
    no_xyz = ~np.isfinite(s[["X", "Y", "TVDSS"]].to_numpy(dtype=float)).all(axis=1)
    stats = {
        "nSamples": int(len(s)),
        "nActive": int(active.sum()),
        "nInactive": int((inside & ~active).sum()),
        "nOutside": int((~inside & ~no_xyz).sum()),
        "nNoCoordinates": int(no_xyz.sum()),
    }
    s = s.loc[active].reset_index(drop=True)
    for c in ("I", "J", "K"):
        s[c] = s[c].astype(np.int64)
    return s, stats


# ----------------------------------------------------------------- aggregation
def _groups(key: np.ndarray) -> tuple[np.ndarray, np.ndarray, int]:
    uniq, first, inv = np.unique(key, return_index=True, return_inverse=True)
    return first, inv.ravel(), int(uniq.size)


def _mode(v: np.ndarray, w: np.ndarray, g: np.ndarray, ng: int) -> np.ndarray:
    """Code with the largest total weight per group; ties -> smallest code."""
    best = np.full(ng, np.nan)
    best_w = np.zeros(ng)
    ok = np.isfinite(v) & (w > 0)
    for c in np.unique(v[ok]):
        m = ok & (v == c)
        cw = np.bincount(g[m], w[m], ng)
        better = cw > best_w
        best[better] = c
        best_w[better] = cw[better]
    return best


def _weighted_median(v: np.ndarray, w: np.ndarray, g: np.ndarray, ng: int) -> np.ndarray:
    order = np.lexsort((v, g))
    gs, vs, ws = g[order], v[order], w[order]
    cw = np.cumsum(ws)
    total = np.bincount(gs, ws, ng)
    start = np.r_[0.0, np.cumsum(total)[:-1]]
    within = cw - start[gs]
    hit = within >= 0.5 * total[gs] - 1e-12
    first = np.flatnonzero(hit & ~np.r_[False, hit[:-1] & (gs[1:] == gs[:-1])])  # first hit of each group
    out = np.full(ng, np.nan)
    out[gs[first]] = vs[first]
    return out


def average(method: str, v: np.ndarray, w: np.ndarray, g: np.ndarray, ng: int) -> np.ndarray:
    """Weighted average of ``v`` per group ``g`` by ``method`` (NaN for an empty group).

    Harmonic and geometric means ignore non-positive values (they are undefined there).
    """
    ok = np.isfinite(v) & (w > 0)
    if method in ("harmonic", "geometric"):
        ok &= v > 0
    v, w, g = v[ok], w[ok], g[ok]
    den = np.bincount(g, w, ng)
    with np.errstate(invalid="ignore", divide="ignore"):
        if method == "arithmetic":
            out = np.bincount(g, w * v, ng) / den
        elif method == "harmonic":
            out = den / np.bincount(g, w / v, ng)
        elif method == "geometric":
            out = np.exp(np.bincount(g, w * np.log(v), ng) / den)
        elif method == "rms":
            out = np.sqrt(np.bincount(g, w * v * v, ng) / den)
        elif method == "median":
            out = _weighted_median(v, w, g, ng)
        elif method in ("minimum", "maximum"):
            out = np.full(ng, np.inf if method == "minimum" else -np.inf)
            (np.minimum if method == "minimum" else np.maximum).at(out, g, v)
        else:
            raise ModelingError(f"Unknown scale-up method {method!r}.")
    return np.where(den > 0, out, np.nan)


@dataclass
class Scaled:
    """Blocked cells of one interval.

    ``cells``: one row per cell - ``bi, bj, bk`` (box indices), ``I, J, K``
    (grid indices, 0-based), ``VALUE``, ``N`` (samples), ``LENGTH`` (along-hole
    metres), ``COVERAGE``, ``WELL`` (index into ``wells`` of the well with most
    length), ``BIAS`` (most-of code of the bias curve, NaN without one),
    ``X, Y, TVDSS, MD`` (length-weighted sample means).
    ``samples``: the log samples behind those cells (``bi, bj, bk, VALUE, W,
    WELL``) - the "raw logs" population of the same data.
    """

    cells: pd.DataFrame
    samples: pd.DataFrame
    counts: dict
    wells: list[str]
    discrete: bool


def scale_up(
    samples: pd.DataFrame, value: np.ndarray, box: SimBox, cell_dz: np.ndarray, spec: ScaleUpSpec,
    wells: list[str], zone_code: int | None = None, discrete: bool = False,
) -> Scaled:
    """Scale the per-sample ``value`` up to the cells of ``box``.

    ``samples`` are located samples (:func:`located_samples`); ``value`` is the
    quantity to average, one per sample (NaN = missing). ``cell_dz`` is the
    grid's cell-thickness array. ``zone_code`` is the project zone code of the
    interval (None when the grid interval has no project zone).
    """
    bi, bj, bk = box.to_box(samples["I"].to_numpy(), samples["J"].to_numpy(), samples["K"].to_numpy())
    ni, nj, nk = box.shape
    in_box = (bi >= 0) & (bi < ni) & (bj >= 0) & (bj < nj) & (bk >= 0) & (bk < nk)
    value = np.asarray(value, dtype=float)
    valid = in_box & np.isfinite(value)
    counts = {"nSamples": int(in_box.sum()), "nMissing": int((in_box & ~np.isfinite(value)).sum())}
    keep = valid.copy()
    counts["nZoneMismatch"] = 0
    if spec.zone_match and zone_code is not None:
        mismatch = valid & (samples["ZONE"].to_numpy() != zone_code)
        counts["nZoneMismatch"] = int(mismatch.sum())
        keep &= ~mismatch
    length = samples["DMD"].to_numpy(dtype=float)
    w = np.maximum(length, 1e-9) if spec.weighting == "length" else np.ones(len(samples))
    key = (bi * nj + bj) * nk + bk

    counts["nBiasDropped"] = 0
    bias_code = None
    if spec.bias_curve:
        if spec.bias_curve not in samples.columns:
            raise ModelingError(f"Bias curve {spec.bias_curve!r} is not available.")
        b = samples[spec.bias_curve].to_numpy(dtype=float)
        sel = np.flatnonzero(keep)
        _, g, ng = _groups(key[sel])
        code = _mode(b[sel], w[sel], g, ng)[g]
        off = np.isfinite(code) & (b[sel] != code)  # cells without any bias-log sample keep all samples
        counts["nBiasDropped"] = int(off.sum())
        keep[sel[off]] = False
        bias_code = np.full(len(samples), np.nan)
        bias_code[sel] = code

    sel = np.flatnonzero(keep)
    counts["nUsed"] = int(sel.size)
    first, g, ng = _groups(key[sel])
    v, ws, ln = value[sel], w[sel], length[sel]
    cell_value = _mode(v, ws, g, ng) if discrete else average(spec.method, v, ws, g, ng)
    n = np.bincount(g, minlength=ng)
    total_len = np.bincount(g, ln, ng)
    ci, cj, ck = bi[sel][first], bj[sel][first], bk[sel][first]
    gi, gj, gk = ci + box.offset[0], cj + box.offset[1], ck + box.offset[2]
    dz = cell_dz[gi, gj, gk].astype(float) if ng else np.zeros(0)
    with np.errstate(divide="ignore", invalid="ignore"):
        coverage = np.where(dz > 0, np.minimum(total_len / dz, 1.0), 1.0)
    # the well contributing most length to each cell
    well_code = samples["WELL"].cat.codes.to_numpy()[sel]
    pair = pd.DataFrame({"g": g, "well": well_code, "len": ln}).groupby(["g", "well"], sort=False)["len"].sum().reset_index()
    pair = pair.sort_values("len", ascending=False, kind="stable").drop_duplicates("g").set_index("g")
    dominant = pair["well"].reindex(np.arange(ng)).to_numpy(dtype=np.int64) if ng else np.zeros(0, np.int64)
    lw = np.maximum(ln, 1e-9)
    den = np.bincount(g, lw, ng)

    def wmean(col: str) -> np.ndarray:
        return np.bincount(g, lw * samples[col].to_numpy(dtype=float)[sel], ng) / den

    cells = pd.DataFrame(
        {
            "bi": ci, "bj": cj, "bk": ck, "I": gi, "J": gj, "K": gk,
            "VALUE": cell_value, "N": n, "LENGTH": total_len, "COVERAGE": coverage, "WELL": dominant,
            "BIAS": bias_code[sel][first] if bias_code is not None else np.nan,
            "X": wmean("X") if ng else [], "Y": wmean("Y") if ng else [],
            "TVDSS": wmean("TVDSS") if ng else [], "MD": wmean("MD") if ng else [],
        }
    )
    ok = np.isfinite(cells["VALUE"].to_numpy()) & (n >= spec.min_samples) & (coverage >= spec.min_coverage - 1e-12)
    counts["nCellsDropped"] = int((~ok).sum())
    used = ok[g]
    cells = cells.loc[ok].reset_index(drop=True)
    counts["nCells"] = int(len(cells))
    counts["nWells"] = int(cells["WELL"].nunique())
    raw = pd.DataFrame(
        {"bi": bi[sel][used], "bj": bj[sel][used], "bk": bk[sel][used], "VALUE": v[used],
         "W": samples["W"].to_numpy(dtype=float)[sel][used], "WELL": well_code[used]}
    )
    return Scaled(cells, raw, counts, list(wells), discrete)


# ---------------------------------------------------------------- declustering
def decluster_weights(
    bi: np.ndarray, bj: np.ndarray, bk: np.ndarray, cell_i: float, cell_j: float, cell_k: float = 1.0,
    n_offsets: int = 4,
) -> np.ndarray:
    """Cell-declustering weights (Journel 1983; GSLIB ``declus``) for blocked cells, mean 1.

    A coarse declustering lattice of ``cell_i x cell_j`` grid cells laterally
    and ``cell_k`` layers vertically is laid over the simbox; every occupied
    declustering cell gets the same total weight, shared equally by the blocked
    cells inside it. Results are averaged over ``n_offsets`` origin shifts.
    With ``cell_k = 1`` each layer is declustered on its own: a vertical well
    keeps one unit per layer while the many cells a lateral places in one
    layer share roughly one unit per declustering cell they cross.
    """
    n = len(bi)
    if n == 0:
        return np.zeros(0)
    size = np.maximum([cell_i, cell_j, cell_k], 1.0)
    acc = np.zeros(n)
    for o in range(n_offsets):
        shift = size * o / n_offsets
        key = np.column_stack(
            [np.floor((np.asarray(c, dtype=float) + s) / z) for c, s, z in zip((bi, bj, bk), shift, size)]
        ).astype(np.int64)
        _, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
        inv = inv.ravel()
        acc += 1.0 / cnt[inv] / cnt.size
    return acc / acc.sum() * n


def default_decluster_cell(box: SimBox, n_wells: int) -> float:
    """Default lateral declustering cell size (m): the average well spacing,
    sqrt(footprint area / number of wells)."""
    columns = int(box.active.any(axis=2).sum())
    return float(np.sqrt(columns * box.dx * box.dy / max(n_wells, 1)))


def zone_code_of(model, project, k0: int, k1: int) -> int | None:
    """Project zone code shared by all layers of ``[k0, k1)``, or None."""
    lz = model.layer_zone[k0:k1]
    if lz.size == 0 or lz[0] < 0 or (lz != lz[0]).any():
        return None
    code = model.zones[int(lz[0])].code
    return None if code is None or code == NO_ZONE else int(code)
