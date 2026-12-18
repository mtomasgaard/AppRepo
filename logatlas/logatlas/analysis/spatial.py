"""Project-level spatial data preparation and diagnostics.

* :func:`vertical_nodes` - logs resampled to a regular vertical step per well
  zone run (input to the vertical variogram).
* :func:`pseudo_blocks` - per well, per stratigraphic layer, per horizontal
  chunk averages (input to horizontal variograms / variogram maps).
* :func:`morans_i`, :func:`cell_declustering`, :func:`nearest_neighbour_distances`.

No API imports; functions take a :class:`~logatlas.model.Project` and a
:class:`~logatlas.model.Filter` or plain arrays.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from ..model import Filter, Project
from .kriging import (
    LARGE_WEIGHT, GridSpec, Kriging, cv_summary, fit_trend, hull_area, idw, loo_generic, make_grid, map_mask,
    merge_coincident, n_terms, nearest, poly_terms,
)
from .variogram import (
    GAUSSIAN_MIN_NUGGET, MODEL_TYPES, VariogramModel, bin_pairs, direction_mask, evaluate_model, few_pairs_warning, fit_best,
    fit_anisotropic, fit_directional, lag_edges, model_curve, normal_score, point_pairs, series_variogram,
    sill_reached, tail_misfit, variogram_map_bins,
)
from .zones import well_zone_table, zone_values

TRANSFORMS = ("none", "nscore", "log")


# ---------------------------------------------------------------- samples
@dataclass
class PreparedSamples:
    """Filtered samples of one curve with run bookkeeping and the transform applied."""

    frame: pd.DataFrame  # WELL, MD, X, Y, TVDSS, ZONE, DMD, VALUE, RUN (global run id)
    runs: pd.DataFrame  # one row per run id: well, zone_code, top_tvdss, base_tvdss, md_thickness, tvd_thickness, complete
    n_raw: int
    warnings: list[str] = field(default_factory=list)


def _anchor(iv) -> dict:
    """The first boundary a run crosses (zone top preferred) and where: a pick that ties the
    local stratigraphic frame of a high-angle run (see :func:`stratigraphic_position`)."""
    if iv is not None:
        for side in ("top", "base"):
            for s, x, y, z in ((iv.entry_side, iv.entry_x, iv.entry_y, iv.entry_tvdss),
                               (iv.exit_side, iv.exit_x, iv.exit_y, iv.exit_tvdss)):
                if s == side:
                    return {"anchor_side": side, "anchor_x": float(x), "anchor_y": float(y), "anchor_tvdss": float(z)}
    return {"anchor_side": None, "anchor_x": np.nan, "anchor_y": np.nan, "anchor_tvdss": np.nan}


def prepare_samples(project: Project, curve: str, flt: Filter, transform: str = "none", zoned_only: bool = False) -> PreparedSamples:
    """Filtered, valid samples of ``curve`` tagged with their contiguous zone run.

    ``transform``: ``"log"`` is applied here, to the samples (log10,
    non-positive values dropped). ``"nscore"`` is NOT applied here: the
    normal-score transform must make the ANALYSED data (resampled nodes or
    pseudo-blocks) standard normal, so the workflows apply
    :func:`analysed_normal_score` after blocking. Runs are contiguous stretches of one ZONE code in the
    *unfiltered* well data; ``-1`` (unzoned) stretches count as runs unless
    ``zoned_only``.
    """
    if transform not in TRANSFORMS:
        raise ValueError(f"unknown transform {transform!r}; use one of {TRANSFORMS}")
    s = project.samples([curve], flt, dropna="any")
    if zoned_only:
        s = s[s["ZONE"] >= 0]
    warnings: list[str] = []
    n_raw = len(s)
    run_rows = []
    run_ids = np.full(len(s), -1, dtype=np.int64)
    if n_raw:
        codes = s["WELL"].cat.codes.to_numpy()
        categories = list(s["WELL"].cat.categories)
        present = [categories[c] for c in np.unique(codes)]
        intervals = project.zone_intervals(wells=present)
        by_start = {(r.well, int(r.i0)): r for r in intervals.itertuples(index=False)}
        md_s = s["MD"].to_numpy(dtype=float)
        next_id = 0
        for code in np.unique(codes):
            wn = categories[code]
            sel = np.flatnonzero(codes == code)
            data = project.wells[wn].data
            zone = data["ZONE"].to_numpy()
            md = data["MD"].to_numpy(dtype=float)
            tvd = data["TVDSS"].to_numpy(dtype=float)
            starts = np.flatnonzero(np.r_[True, zone[1:] != zone[:-1]])
            ends = np.r_[starts[1:], zone.size]
            local = np.searchsorted(starts, np.searchsorted(md, md_s[sel]), side="right") - 1
            used = np.unique(local)
            mapping = np.full(starts.size, -1, dtype=np.int64)
            for r in used:
                i0, i1 = int(starts[r]), int(ends[r])
                iv = by_start.get((wn, i0))
                if iv is not None:
                    # `complete` = a valid low-angle top<->base crossing (Project.zone_intervals); its
                    # top_/base_tvdss are then the zone top and base, also for a well climbing through
                    up = iv.crossing == "base_to_top"
                    row = {
                        "well": wn, "zone_code": int(iv.zone_code),
                        "top_tvdss": iv.base_tvdss if up else iv.top_tvdss,
                        "base_tvdss": iv.top_tvdss if up else iv.base_tvdss, "md_thickness": iv.md_thickness,
                        "tvd_thickness": iv.tvd_thickness, "complete": iv.thickness_status == "ok",
                        **_anchor(iv),
                    }
                else:
                    row = {
                        "well": wn, "zone_code": int(zone[i0]), "top_tvdss": float(tvd[i0]),
                        "base_tvdss": float(tvd[i1 - 1]), "md_thickness": float(md[i1 - 1] - md[i0]),
                        "tvd_thickness": float(abs(tvd[i1 - 1] - tvd[i0])), "complete": False,
                        **_anchor(None),
                    }
                mapping[r] = next_id
                run_rows.append(row)
                next_id += 1
            run_ids[sel] = mapping[local]
    runs = pd.DataFrame(
        run_rows, columns=["well", "zone_code", "top_tvdss", "base_tvdss", "md_thickness", "tvd_thickness", "complete",
                           "anchor_side", "anchor_x", "anchor_y", "anchor_tvdss"]
    )
    v = s[curve].to_numpy(dtype=float)
    if transform == "log":
        bad = ~(v > 0)
        if bad.any():
            warnings.append(f"log transform: dropped {int(bad.sum())} non-positive values")
        with np.errstate(invalid="ignore", divide="ignore"):
            v = np.where(bad, np.nan, np.log10(np.where(bad, 1.0, v)))
    frame = pd.DataFrame(
        {
            "WELL": pd.Categorical(s["WELL"]), "MD": s["MD"].to_numpy(float), "X": s["X"].to_numpy(float),
            "Y": s["Y"].to_numpy(float), "TVDSS": s["TVDSS"].to_numpy(float), "ZONE": s["ZONE"].to_numpy(int),
            "DMD": s["DMD"].to_numpy(float), "VALUE": v, "RUN": run_ids,
        }
    )
    frame = frame[np.isfinite(frame["VALUE"].to_numpy()) & np.isfinite(frame["X"].to_numpy())
                  & np.isfinite(frame["Y"].to_numpy()) & np.isfinite(frame["TVDSS"].to_numpy())]
    return PreparedSamples(frame.reset_index(drop=True), runs, n_raw, warnings)


#: one well providing more than this share of the analysed nodes / blocks is reported
DOMINANT_WELL_SHARE = 0.5


def analysed_normal_score(values: np.ndarray, transform: str) -> np.ndarray:
    """Normal-score transform of the ANALYSED population (resampled nodes or
    pseudo-blocks), each counted once - the same equal weighting the
    experimental variogram and its reported ``variance`` use - so the analysed
    data are N(0, 1) and the variogram sill is ~1, as SGS needs (GSLIB nscore /
    sgsim: transform the data that are modelled). Identity for other transforms.

    The former transform of the pooled log samples weighted by measured depth
    let horizontal wells dominate the reference distribution (Drogon: one well
    79 % of the weight), so the analysed nodes had variance 0.8-2.3."""
    if transform != "nscore":
        return values
    return normal_score(values)


def dominance_warning(wells: np.ndarray, what: str) -> str | None:
    """Warn when one well provides most of the analysed values (nodes / blocks)."""
    wells = np.asarray(wells)
    if wells.size == 0:
        return None
    names, counts = np.unique(wells, return_counts=True)
    k = int(np.argmax(counts))
    share = counts[k] / wells.size
    if share <= DOMINANT_WELL_SHARE:
        return None
    return (
        f"well {names[k]} provides {share:.0%} of the analysed {what}: the variogram (and a normal-score "
        "reference distribution) mostly describe that well"
    )


# ---------------------------------------------------------- vertical nodes
def vertical_coordinate(prep: PreparedSamples, coordinate: str = "tvdss") -> np.ndarray:
    """Vertical position used as the lag axis of a vertical variogram.

    ``"tvdss"``: TVDSS itself. ``"stratigraphic"``: proportional position in
    the zone run x mean thickness of that zone (complete runs), which removes
    thickness variation between wells. Runs that are not fully penetrated or
    thinner than 0.5 m keep plain TVDSS offsets below their top.
    """
    f = prep.frame
    tvd = f["TVDSS"].to_numpy(float)
    if coordinate == "tvdss":
        return tvd
    if coordinate != "stratigraphic":
        raise ValueError("coordinate must be 'tvdss' or 'stratigraphic'")
    runs = prep.runs
    complete = runs[runs["complete"] & (runs["zone_code"] >= 0) & (runs["tvd_thickness"] > 0.5)]
    mean_thk = complete.groupby("zone_code")["tvd_thickness"].mean().to_dict()
    run = f["RUN"].to_numpy()
    top = runs["top_tvdss"].to_numpy(float)[run]
    base = runs["base_tvdss"].to_numpy(float)[run]
    zc = runs["zone_code"].to_numpy()[run]
    ok = runs["complete"].to_numpy(bool)[run] & (np.abs(base - top) > 0.5)
    scale = np.array([mean_thk.get(int(z), np.nan) for z in zc]) if len(zc) else np.zeros(0)
    ok &= np.isfinite(scale)
    with np.errstate(invalid="ignore", divide="ignore"):
        strat = (tvd - top) / (base - top) * scale
    return np.where(ok, strat, tvd - top)


@dataclass
class VerticalNodes:
    values: np.ndarray  # block-averaged value per node (NaN = empty / rejected)
    x: np.ndarray  # mean X of the node's samples, relative to x_ref
    y: np.ndarray
    starts: np.ndarray  # first node of each run
    well_index: np.ndarray  # per node, index into wells
    wells: list[str]
    step: float
    n_rejected_spread: int  # nodes dropped because their samples spread laterally (high-angle hole)


def vertical_nodes(prep: PreparedSamples, coord: np.ndarray, step: float, max_spread: float | None) -> VerticalNodes:
    """Resample each run to nodes ``step`` apart along ``coord`` by thickness-weighted
    (DMD) block averaging. Nodes whose samples spread laterally by more than
    ``max_spread`` (RMS radius x 2) are rejected: there the hole runs at high
    angle and the node is not a vertical sample."""
    f = prep.frame
    run = f["RUN"].to_numpy()
    if not len(run):
        empty = np.zeros(0)
        return VerticalNodes(empty, empty, empty, np.zeros(0, int), np.zeros(0, int), [], step, 0)
    nrun = int(run.max()) + 1
    cmin = np.full(nrun, np.inf)
    cmax = np.full(nrun, -np.inf)
    np.minimum.at(cmin, run, coord)
    np.maximum.at(cmax, run, coord)
    used = np.isfinite(cmin)
    nb = np.zeros(nrun, dtype=np.int64)
    nb[used] = np.floor((cmax[used] - cmin[used]) / step).astype(np.int64) + 1
    offsets = np.r_[0, np.cumsum(nb)[:-1]]
    b = np.floor((coord - cmin[run]) / step).astype(np.int64)
    node = offsets[run] + b
    total = int(nb.sum())
    w = f["DMD"].to_numpy(float)
    w = np.where(w > 0, w, 1e-6)
    x_ref, y_ref = float(f["X"].mean()), float(f["Y"].mean())
    xs = f["X"].to_numpy(float) - x_ref
    ys = f["Y"].to_numpy(float) - y_ref
    v = f["VALUE"].to_numpy(float)
    W = np.bincount(node, w, total)
    with np.errstate(invalid="ignore", divide="ignore"):
        val = np.bincount(node, w * v, total) / W
        mx = np.bincount(node, w * xs, total) / W
        my = np.bincount(node, w * ys, total) / W
        var = np.bincount(node, w * xs * xs, total) / W - mx**2 + np.bincount(node, w * ys * ys, total) / W - my**2
    val[W <= 0] = np.nan
    rejected = 0
    if max_spread is not None and math.isfinite(max_spread):
        spread = 2 * np.sqrt(np.clip(np.nan_to_num(var), 0, None))
        bad = (W > 0) & (spread > max_spread)
        rejected = int(bad.sum())
        val[bad] = np.nan
    run_well = prep.runs["well"].to_numpy()
    wells = list(dict.fromkeys(run_well.tolist()))
    widx = {wn: i for i, wn in enumerate(wells)}
    node_well = np.repeat(np.array([widx[w] for w in run_well], dtype=np.int64), nb)
    starts = offsets[nb > 0]
    return VerticalNodes(val, mx, my, starts, node_well, wells, step, rejected)


# ---------------------------------------------------------- pseudo-blocks
def _idw_surface(px, py, pv, qx, qy, power: float = 2.0) -> np.ndarray:
    d = np.hypot(qx[:, None] - px[None, :], qy[:, None] - py[None, :])
    w = 1.0 / np.maximum(d, 1.0) ** power
    return (w @ pv) / w.sum(axis=1)


IDW_MATRIX_BYTES = 2e9  # larger weight matrices are processed in row chunks (see _idw_surfaces)


def _idw_surfaces(px, py, values, qx, qy, power: float = 2.0) -> list[np.ndarray]:
    """:func:`_idw_surface` of several value sets at the same query points, with the distance
    weights computed once - the same weight matrix and products, so the same numbers.

    The matrix is query points x reference wells (hundreds of thousands of lateral samples
    x thousands of wells on a large field: several GB). Above ``IDW_MATRIX_BYTES`` it is
    processed in chunks of rows; the matrix-vector product then rounds differently in the
    last bits (relative differences ~1e-16), which only happens where one matrix would
    not fit in memory.
    """
    n, m = len(qx), len(px)
    rows = n if n * m * 8 <= IDW_MATRIX_BYTES else max(1, int(IDW_MATRIX_BYTES // 4 // (8 * max(m, 1))))
    out = [np.empty(n) for _ in values]
    from .. import kernels

    kern = kernels.get("idw") if power == 2.0 else None
    if kern is not None:  # the same weights and sums, compiled and row-parallel (kernels/idw.py)
        qx, qy, px, py = (np.ascontiguousarray(v, dtype=np.float64) for v in (qx, qy, px, py))
    for a in range(0, n, rows):
        sl = slice(a, a + rows)
        if kern is not None:
            w = np.empty((len(qx[sl]), m))
            ws = np.empty(len(qx[sl]))
            kern["weights"](qx[sl], qy[sl], px, py, w, ws)
        else:
            d = np.hypot(qx[sl, None] - px[None, :], qy[sl, None] - py[None, :])
            w = 1.0 / np.maximum(d, 1.0) ** power
            ws = w.sum(axis=1)
        for o, pv in zip(out, values):
            o[sl] = (w @ pv) / ws
    return out


def stratigraphic_position(prep: PreparedSamples) -> tuple[np.ndarray, int]:
    """Proportional position (0 = zone top, 1 = zone base) of each sample, and the
    number of samples that got no defensible position.

    Runs that cross the zone once from top to base (or back) at a low apparent
    inclination (``runs.complete``, see ``Project.zone_intervals``) use their
    own top and base crossings. Other runs (laterals, high-angle crossings,
    runs cut by the data) take the zone top/base TVDSS interpolated (inverse
    distance) from those reference runs of the same zone at the sample's X,Y,
    shifted so the frame passes through the boundary crossing the run itself
    makes (``anchor_*``: its entry or exit pick) - a local stratigraphic frame
    for horizontal wells. Samples that still fall more than 2 % outside [0, 1],
    and samples of runs with neither a reference nor an anchor, get NaN: they
    are not forced into the top or bottom layer.
    """
    f = prep.frame
    runs = prep.runs
    run = f["RUN"].to_numpy()
    tvd = f["TVDSS"].to_numpy(float)
    top = runs["top_tvdss"].to_numpy(float)[run].copy()
    base = runs["base_tvdss"].to_numpy(float)[run].copy()
    steep_run = runs["complete"].to_numpy(bool) & (np.abs(runs["base_tvdss"] - runs["top_tvdss"]).to_numpy(float) > 0.1)
    steep = steep_run[run] if len(run) else np.zeros(0, bool)
    # reference points: the valid crossings, located at the mean X,Y of their samples
    ref = f[steep].groupby("RUN").agg(x=("X", "mean"), y=("Y", "mean"))
    ref = ref.join(runs[["zone_code", "top_tvdss", "base_tvdss"]], how="left")
    zc_sample = runs["zone_code"].to_numpy()[run] if len(run) else np.zeros(0, int)
    for zc in np.unique(zc_sample[~steep]) if (~steep).any() else []:
        sel = np.flatnonzero(~steep & (zc_sample == zc))
        r = ref[ref["zone_code"] == zc]
        if not len(r):
            top[sel] = base[sel] = np.nan
            continue
        rx, ry = r["x"].to_numpy(), r["y"].to_numpy()
        qx, qy = f["X"].to_numpy(float)[sel], f["Y"].to_numpy(float)[sel]
        top[sel], base[sel] = _idw_surfaces(rx, ry, [r["top_tvdss"].to_numpy(), r["base_tvdss"].to_numpy()], qx, qy)
        # tie each run's frame to its own boundary crossing (constant shift, isochore kept)
        for rid in np.unique(run[sel]):
            a = runs.iloc[rid]
            if a["anchor_side"] not in ("top", "base"):
                continue
            ax, ay = np.array([a["anchor_x"]]), np.array([a["anchor_y"]])
            surface = r["top_tvdss" if a["anchor_side"] == "top" else "base_tvdss"].to_numpy()
            shift = float(a["anchor_tvdss"]) - float(_idw_surface(rx, ry, surface, ax, ay)[0])
            if np.isfinite(shift):
                m = sel[run[sel] == rid]
                top[m] += shift
                base[m] += shift
    with np.errstate(invalid="ignore", divide="ignore"):
        p = (tvd - top) / (base - top)
    bad = ~np.isfinite(p) | (p < -0.02) | (p > 1.02)
    p = np.where(bad, np.nan, np.clip(p, 0.0, 1.0 - 1e-9))
    return p, int(bad.sum())


def pseudo_blocks(prep: PreparedSamples, n_layers: int = 10, horizontal_step: float = 50.0) -> pd.DataFrame:
    """Pseudo-blocked data for horizontal variograms.

    Each zone run is split into ``n_layers`` proportional layers; within a run
    and layer the samples (in MD order) are cut every ``horizontal_step``
    metres of lateral travel, so a vertical well yields one block per layer and
    a horizontal well a string of laterally distinct blocks. Block value =
    DMD-weighted mean, position = mean X,Y of its samples.

    Columns: ``well, zone_code, layer, group (= zone_code * n_layers + layer),
    x, y, value, thickness (sum of DMD), n``. ``attrs["nClipped"]`` counts the
    zoned samples left out because they have no defensible stratigraphic position
    (see :func:`stratigraphic_position`), ``attrs["nZoned"]`` the zoned samples.
    """
    f = prep.frame
    cols = ["well", "zone_code", "layer", "group", "x", "y", "value", "thickness", "n"]
    f = f[f["ZONE"] >= 0]
    if f.empty:
        return pd.DataFrame(columns=cols)
    sub = PreparedSamples(f.reset_index(drop=True), prep.runs, prep.n_raw)
    position, n_clipped = stratigraphic_position(sub)
    n_zoned = len(sub.frame)
    if n_layers == 1:  # one layer per zone: the position inside the zone does not matter
        position, n_clipped = np.where(np.isfinite(position), position, 0.5), 0
    keep = np.isfinite(position)
    f = sub.frame[keep].reset_index(drop=True)
    position = position[keep]
    if f.empty:
        out = pd.DataFrame(columns=cols)
        out.attrs.update({"nClipped": n_clipped, "nZoned": n_zoned})
        return out
    layer = np.minimum((position * n_layers).astype(np.int64), n_layers - 1)
    run = f["RUN"].to_numpy()
    md = f["MD"].to_numpy(float)
    order = np.lexsort((md, layer, run))
    run_o, layer_o = run[order], layer[order]
    x_o, y_o = f["X"].to_numpy(float)[order], f["Y"].to_numpy(float)[order]
    new_group = np.r_[True, (run_o[1:] != run_o[:-1]) | (layer_o[1:] != layer_o[:-1])]
    step_len = np.r_[0.0, np.hypot(np.diff(x_o), np.diff(y_o))]
    step_len[new_group] = 0.0
    cum = np.cumsum(step_len)
    group_start = np.maximum.accumulate(np.where(new_group, np.arange(len(cum)), 0))
    lateral = cum - cum[group_start]
    chunk = np.floor(lateral / max(horizontal_step, 1e-9)).astype(np.int64)
    key = pd.DataFrame({"run": run_o, "layer": layer_o, "chunk": chunk})
    block, _ = pd.factorize(pd.MultiIndex.from_frame(key))
    w = np.maximum(f["DMD"].to_numpy(float)[order], 1e-6)
    v = f["VALUE"].to_numpy(float)[order]
    nb = int(block.max()) + 1
    W = np.bincount(block, w, nb)
    first = np.unique(block, return_index=True)[1]
    zc = prep.runs["zone_code"].to_numpy()[run_o[first]]
    lay = layer_o[first]
    out = pd.DataFrame(
        {
            "well": prep.runs["well"].to_numpy()[run_o[first]],
            "zone_code": zc.astype(int),
            "layer": lay.astype(int),
            "group": (zc * n_layers + lay).astype(np.int64),
            "x": np.bincount(block, w * x_o, nb) / W,
            "y": np.bincount(block, w * y_o, nb) / W,
            "value": np.bincount(block, w * v, nb) / W,
            "thickness": W,
            "n": np.bincount(block, minlength=nb),
        },
        columns=cols,
    )
    out.attrs.update({"nClipped": n_clipped, "nZoned": n_zoned})
    return out


# ------------------------------------------------------------- Moran's I
def _moran_weights(x, y, weights: str, k: int) -> np.ndarray:
    n = x.size
    d = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])
    if weights == "knn":
        kk = min(int(k), n - 1)
        nn = np.argsort(d + np.diag(np.full(n, np.inf)), axis=1)[:, :kk]
        wm = np.zeros((n, n))
        wm[np.repeat(np.arange(n), kk), nn.ravel()] = 1.0
        return (wm + wm.T) / 2
    if weights == "idw":
        off = d[np.triu_indices(n, 1)]
        floor = max(0.01 * float(np.median(off)), 1e-6)
        wm = 1.0 / np.maximum(d, floor)
        np.fill_diagonal(wm, 0.0)
        return wm
    raise ValueError("weights must be 'idw' or 'knn'")


def morans_i(
    x, y, v, weights: str = "idw", k: int = 6, n_perm: int = 999, seed: int = 0, design: np.ndarray | None = None,
) -> dict | None:
    """Global Moran's I with a one-sided test for positive spatial autocorrelation.

    ``weights``: ``"idw"`` (1/d, distances floored at 1 % of the median
    separation so coincident wells do not dominate) or ``"knn"`` (binary k
    nearest neighbours, symmetrised).

    Raw values (``design=None``): E[I] = -1/(n-1) and a permutation test,
    p = (1 + #{I_perm >= I}) / (1 + n_perm).

    Regression residuals (``design`` = the n x p trend design matrix X; ``v`` =
    the OLS residuals): residuals are NOT exchangeable - they are M e with
    M = I - X (X'X)^-1 X', negatively correlated by construction - so a
    permutation null is centred too high and the test almost never rejects
    (0 % size at 5 % with 9 wells). Instead the null is that of Cliff & Ord
    (1981, sect. 8.3): E[I] = (n/S0) tr(MW) / (n-p) and
    Var[I] = (n/S0)^2 [tr(MWMW') + tr((MW)^2) + tr(MW)^2] / ((n-p)(n-p+2)) - E[I]^2,
    and the p-value comes from ``n_perm`` Monte Carlo draws of the exact null
    distribution: iid normal errors e, residuals M e, their I (I is scale
    invariant, so this is exact for normal errors whatever their variance).
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    v = np.asarray(v, float)
    n = v.size
    if n < 4 or np.std(v) == 0:
        return None
    wm = _moran_weights(x, y, weights, k)
    s0 = wm.sum()
    rng = np.random.default_rng(seed)
    if design is None:
        z = v - v.mean()
        i_obs = float(n / s0 * (z @ wm @ z) / float(z @ z))
        zp = rng.permuted(np.tile(z, (n_perm, 1)), axis=1)
        i_null = n / s0 * np.einsum("ij,jk,ik->i", zp, wm, zp) / float(z @ z)
        expected, variance, null = -1.0 / (n - 1), None, "permutation"
    else:
        xd = np.asarray(design, float)
        p = xd.shape[1]
        if n - p < 2:
            return None
        m = np.eye(n) - xd @ np.linalg.pinv(xd)
        z = m @ v  # = v for OLS residuals; guards against a non-residual input
        i_obs = float(n / s0 * (z @ wm @ z) / float(z @ z))
        mw = m @ wm
        tr = float(np.trace(mw))
        expected = n / s0 * tr / (n - p)
        variance = (n / s0) ** 2 * (
            float(np.trace(mw @ m @ wm.T)) + float(np.trace(mw @ mw)) + tr * tr
        ) / ((n - p) * (n - p + 2)) - expected**2
        e = rng.standard_normal((n_perm, n)) @ m
        i_null = n / s0 * np.einsum("ij,jk,ik->i", e, wm, e) / np.einsum("ij,ij->i", e, e)
        null = "regression residuals"
    return {
        "i": i_obs,
        "expected": float(expected),
        "variance": None if variance is None else float(variance),
        "pValue": float((1 + np.sum(i_null >= i_obs - 1e-12)) / (1 + n_perm)),
        "nPermutations": int(n_perm),
        "null": null,
        "weights": weights,
        "k": int(k) if weights == "knn" else None,
        "n": int(n),
    }


# ---------------------------------------------------------- declustering
def cell_declustering(x, y, v, base_weight, cell_sizes, n_offsets: int = 5):
    """Cell declustering (Journel 1983; GSLIB declus) on square cells.

    Every occupied cell receives equal total weight, shared between its
    points in proportion to ``base_weight``; results are averaged over
    ``n_offsets`` diagonal shifts of the cell origin. Returns
    ``(means, weights)`` where ``means[k]`` is the declustered mean for
    ``cell_sizes[k]`` and ``weights[k]`` the point weights (sum 1).
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    v = np.asarray(v, float)
    bw = np.asarray(base_weight, float)
    xmin, ymin = x.min(), y.min()
    means, weights = [], []
    for size in cell_sizes:
        wsum = np.zeros(x.size)
        for o in range(n_offsets):
            shift = size * o / n_offsets
            ix = np.floor((x - xmin + shift) / size).astype(np.int64)
            iy = np.floor((y - ymin + shift) / size).astype(np.int64)
            _, inv = np.unique(np.column_stack([ix, iy]), axis=0, return_inverse=True)
            inv = inv.ravel()
            cell_w = np.bincount(inv, bw)
            ncell = cell_w.size
            wsum += bw / cell_w[inv] / ncell
        w = wsum / n_offsets
        w /= w.sum()
        weights.append(w)
        means.append(float(w @ v))
    return np.array(means), weights


def weighted_moments(v, w) -> tuple[float, float]:
    w = np.asarray(w, float) / np.sum(w)
    m = float(w @ v)
    return m, float(np.sqrt(max(float(w @ (np.asarray(v) - m) ** 2), 0.0)))


# ------------------------------------------------------------- spacing
def nearest_neighbour_distances(x, y) -> np.ndarray:
    """Distance from each point to its nearest other point (NaN for a single point)."""
    pts = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
    if len(pts) < 2:
        return np.full(len(pts), np.nan)
    d, _ = cKDTree(pts).query(pts, k=2)
    return d[:, 1]


def percentiles(values) -> dict:
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if not v.size:
        return {"n": 0, "min": None, "p10": None, "median": None, "mean": None, "p90": None, "max": None}
    p = np.percentile(v, [10, 50, 90])
    return {"n": int(v.size), "min": float(v.min()), "p10": float(p[0]), "median": float(p[1]),
            "mean": float(v.mean()), "p90": float(p[2]), "max": float(v.max())}


# =====================================================================
# Workflows: project + options -> result dicts (numpy arrays inside; the
# endpoint layer wraps large arrays for transport). ValueError = user error.
# =====================================================================


def _lag_setup(max_lag: float, lag: float | None, n_lags: int | None, default_n: int) -> tuple[float, int]:
    """Resolve (lag, nLags): both given -> as is; one given -> the other from ``max_lag``."""
    if lag is not None and lag <= 0:
        raise ValueError("lag must be positive")
    if n_lags is not None and n_lags < 1:
        raise ValueError("nLags must be at least 1")
    if lag and n_lags:
        return float(lag), int(n_lags)
    if lag:
        return float(lag), int(min(max(math.ceil(max_lag / lag), 1), 200))
    n = int(n_lags or default_n)
    if not max_lag > 0:
        raise ValueError("cannot choose a lag: the data have no spatial extent; give 'lag' explicitly")
    return max_lag / n, n


def _finish(
    h, gamma, n_pairs, edges, variance: float, standardize: bool, model: dict | None, fit: str,
    model_type: str, min_pairs: int, warnings: list[str],
) -> dict:
    """Common tail of every variogram: scaling, fitting / evaluating the model, warnings."""
    gamma = np.asarray(gamma, float)
    if standardize:
        if variance > 0:
            gamma = gamma / variance
        else:
            warnings.append("data variance is zero; cannot standardise")
    sill_ref = 1.0 if (standardize and variance > 0) else variance
    out_model, quality, curve, candidates, source = None, None, None, [], None
    h_top = float(edges[-1])
    if model is not None:
        out_model = VariogramModel.from_dict(model)
        quality = evaluate_model(out_model, h, gamma, n_pairs, min_pairs=1)
        source = "given"
        if out_model.type == "gaussian" and out_model.nugget < GAUSSIAN_MIN_NUGGET * out_model.sill:
            warnings.append(
                f"gaussian model with a nugget below {GAUSSIAN_MIN_NUGGET:.0%} of the sill: kriging with it is numerically "
                "unstable, so the map raises the nugget to that level"
            )
    elif fit == "auto":
        if model_type not in (*MODEL_TYPES, "best"):
            raise ValueError(f"modelType must be one of {(*MODEL_TYPES, 'best')}")
        best, fits = fit_best(h, gamma, n_pairs, model_type, min_pairs=min_pairs, sill_hint=sill_ref)
        candidates = [
            {"type": f.model.type, "nugget": f.model.nugget, "sill": f.model.sill, "range": f.model.range, **f.quality()}
            for f in fits
        ]
        if best is None:
            warnings.append(f"not enough lags with >= {min_pairs} pairs to fit a model (need 3)")
        else:
            out_model, quality, source = best.model, best.quality(), "fitted"
            if best.at_range_bound:
                warnings.append("fitted range ran into its upper limit: no clear sill within the lags (trend or too short lags?)")
    elif fit != "none":
        raise ValueError("fit must be 'auto' or 'none'")
    fit_pairs = min_pairs if source == "fitted" else 1
    reached = sill_reached(h, gamma, n_pairs, fit_pairs)
    if reached is False:
        warnings.append(
            f"the experimental variogram is still rising at the last lags: no sill reached within {h_top:.3g} m - "
            "the model's sill and range describe only the part seen (longer lags, or a trend?)"
        )
    if out_model is not None:
        curve = model_curve(out_model, h_top)
        miss = tail_misfit(out_model, h, gamma, n_pairs, fit_pairs)
        if miss is not None and abs(miss) > 0.15:
            warnings.append(
                f"the model is {abs(miss):.0%} {'below' if miss > 0 else 'above'} the experimental variogram over the "
                "last third of the lags"
            )
    w = few_pairs_warning(n_pairs)
    if w:
        warnings.append(w)
    return {
        "lags": {"h": np.asarray(h, float), "gamma": gamma, "nPairs": np.asarray(n_pairs, np.int64)},
        "edges": np.asarray(edges, float),
        "variance": variance,
        "theoreticalSill": sill_ref,
        "model": None if out_model is None else {
            "type": out_model.type, "nugget": out_model.nugget, "sill": out_model.sill, "range": out_model.range,
        },
        "modelSource": source,
        "sillReached": reached,
        "fitQuality": quality,
        "candidates": candidates,
        "modelCurve": curve,
        "warnings": warnings,
    }


def model_units(transform: str, standardize: bool) -> str:
    """Units of a variogram model fitted here, carried with the model so that
    interpolate_map can tell when it is applied to data in other units."""
    if standardize:
        return "standardized"
    return {"none": "raw", "nscore": "nscore", "log": "log"}[transform]


def _zone_filter(flt: Filter, zone: str | None) -> Filter:
    if zone is None:
        return flt
    return Filter(**{**flt.__dict__, "zones": [zone]})


def _pilot_vertical_max_lag(
    prep, coord, native: float, max_lag: float, bandwidth: float | None, transform: str = "none",
) -> float:
    """Data-driven default maximum lag for a vertical variogram.

    A fine pilot variogram (one class per resampling step) finds the first
    separation where gamma reaches 90 % of the data variance; the default
    maximum lag is 3x that, so the structure fills the plot. Falls back to
    ``max_lag`` (half the typical run length) when no sill is reached.
    """
    step = max(native, max_lag / 200)
    bw = bandwidth if bandwidth is not None else max(5.0, 0.1 * max_lag)
    nodes = vertical_nodes(prep, coord, step, bw)
    nodes.values = analysed_normal_score(nodes.values, transform)
    k = int(max_lag / step)
    if k < 4:
        return max_lag
    edges = lag_edges(step, k)
    _, g, n = series_variogram(nodes.values, nodes.x, nodes.y, nodes.starts, step, edges, bw)
    vals = nodes.values[np.isfinite(nodes.values)]
    var = float(np.var(vals)) if vals.size > 1 else 0.0
    if var <= 0:
        return max_lag
    g = pd.Series(np.where(n > 0, g, np.nan)).rolling(3, center=True, min_periods=1).mean().to_numpy()
    reach = np.flatnonzero(g >= 0.9 * var)
    if not reach.size:
        return max_lag
    return float(min(max_lag, max(3.0 * (reach[0] + 0.5) * step, 10 * native)))


def vertical_variogram(
    project: Project, curve: str, flt: Filter, zone: str | None = None, coordinate: str = "tvdss",
    transform: str = "none", standardize: bool = False, lag: float | None = None, n_lags: int | None = None,
    step: float | None = None, bandwidth: float | None = None, model: dict | None = None, fit: str = "auto",
    model_type: str = "best", per_well: bool = False, min_pairs: int = 30,
) -> dict:
    """Experimental + model variogram along wells (pairs within one zone run)."""
    prep = prepare_samples(project, curve, _zone_filter(flt, zone), transform, zoned_only=coordinate == "stratigraphic")
    warnings = list(prep.warnings)
    if prep.frame.empty:
        raise ValueError(f"no valid {curve} samples in the selection")
    coord = vertical_coordinate(prep, coordinate)
    if coordinate == "stratigraphic":
        runs = prep.runs
        usable = runs["complete"].to_numpy(bool) & (np.abs(runs["base_tvdss"] - runs["top_tvdss"]).to_numpy() > 0.5)
        if not usable.all():
            warnings.append(
                f"stratigraphic coordinate: {int((~usable).sum())} of {len(runs)} zone runs are not fully penetrated "
                "(or too thin); plain TVDSS below their top is used for them"
            )
    spans = pd.Series(coord).groupby(prep.frame["RUN"].to_numpy()).agg(lambda c: c.max() - c.min()).to_numpy()
    native = float(np.median(prep.frame["DMD"].to_numpy()))
    # half the run length at the median of the data (span-weighted median), so short
    # unzoned fragments do not drive the lag
    order = np.argsort(spans)
    cum = np.cumsum(spans[order])
    max_lag = 0.5 * float(spans[order][np.searchsorted(cum, 0.5 * cum[-1])]) if spans.size and cum[-1] > 0 else 0.0
    max_lag = max(max_lag, 4 * native)
    auto_lag = lag is None
    if auto_lag:
        max_lag = _pilot_vertical_max_lag(prep, coord, native, max_lag, bandwidth, transform)
    lag, n_lags = _lag_setup(max_lag, lag, n_lags, 25)
    step_given = step
    # fine enough not to smooth the short-scale structure, coarse enough to stay fast
    step = float(step_given) if step_given else max(native, lag / 5, lag * n_lags / 200)
    bandwidth = float(bandwidth) if bandwidth is not None else max(5.0, 2 * lag)
    edges = lag_edges(lag, n_lags)
    nodes = vertical_nodes(prep, coord, step, bandwidth)
    if auto_lag:
        # pairs end where the runs (or the bandwidth along deviated runs) end: shrink the automatic
        # maximum lag to the last lag class that has pairs, so no trailing lag classes stay empty
        _, _, n0 = series_variogram(nodes.values, nodes.x, nodes.y, nodes.starts, step, edges, bandwidth)
        filled = np.flatnonzero(n0 > 0)
        if filled.size and filled[-1] < n_lags - 1:
            lag = float(edges[filled[-1] + 1]) / n_lags
            step = float(step_given) if step_given else max(native, lag / 5, lag * n_lags / 200)
            edges = lag_edges(lag, n_lags)
            nodes = vertical_nodes(prep, coord, step, bandwidth)
    if step > lag:
        warnings.append(f"resampling step {step:.3g} m exceeds the lag {lag:.3g} m; some lags will be empty")
    if nodes.n_rejected_spread:
        warnings.append(f"{nodes.n_rejected_spread} resampled nodes dropped: high-angle hole (lateral spread > bandwidth)")
    nodes.values = analysed_normal_score(nodes.values, transform)
    valid = np.isfinite(nodes.values)
    dom = dominance_warning(np.asarray(nodes.wells, dtype=object)[nodes.well_index[valid]] if nodes.wells else [], "nodes")
    if dom:
        warnings.append(dom)
    nw = len(nodes.wells)
    if per_well:
        h, gamma, n, wh, wg, wn = series_variogram(
            nodes.values, nodes.x, nodes.y, nodes.starts, step, edges, bandwidth, group=nodes.well_index, n_groups=max(nw, 1)
        )
        has_pairs = wn.sum(axis=1) > 0
    else:
        h, gamma, n = series_variogram(nodes.values, nodes.x, nodes.y, nodes.starts, step, edges, bandwidth)
        # a well contributes when one of its runs has two valid nodes (pairs at the first lags)
        run_of_node = np.repeat(np.arange(nodes.starts.size), np.diff(np.r_[nodes.starts, nodes.values.size]))
        valid_per_run = np.bincount(run_of_node, np.isfinite(nodes.values), nodes.starts.size)
        has_pairs = np.zeros(max(nw, 1), bool)
        has_pairs[nodes.well_index[nodes.starts[valid_per_run >= 2]]] = True
    contributing = [nodes.wells[i] for i in range(nw) if has_pairs[i]]
    vals = nodes.values[np.isfinite(nodes.values)]
    variance = float(np.var(vals)) if vals.size > 1 else 0.0
    if not contributing:
        warnings.append("no vertical pairs: check the bandwidth (high-angle wells) and the lag")
    out = _finish(h, gamma, n, edges, variance, standardize, model, fit, model_type, min_pairs, warnings)
    if out["model"] is not None:
        out["model"]["units"] = model_units(transform, standardize)
    scale = variance if (standardize and variance > 0) else 1.0
    out.update(
        {
            "direction": "vertical", "curve": curve, "zone": zone, "transform": transform, "standardize": bool(standardize),
            "coordinate": coordinate, "lag": lag, "nLags": n_lags, "autoLag": auto_lag, "step": step, "bandwidth": bandwidth,
            "n": int(vals.size), "nSamples": int(len(prep.frame)), "nWells": len(contributing), "wells": contributing,
            "perWell": [
                {"well": nodes.wells[i], "h": wh[i], "gamma": wg[i] / scale, "nPairs": wn[i]}
                for i in range(nw) if has_pairs[i]
            ] if per_well else None,
        }
    )
    return out


def _blocks(project, curve, flt, zone, transform, n_layers, horizontal_step):
    """Prepared samples and pseudo-blocks of a zone (see :func:`_compute_blocks`).

    The spatial view asks for the same blocks three times at once (variogram map, horizontal
    variogram, anisotropy); they are remembered per project state and arguments (a few at a
    time) and handed out as copies.
    """
    import copy
    import pickle

    key = ("blocks", pickle.dumps((curve, flt, zone, transform, int(n_layers), float(horizontal_step))))
    prep, blocks = project.memo(key, lambda: _compute_blocks(project, curve, flt, zone, transform, n_layers, horizontal_step))
    prep = copy.copy(prep)
    prep.warnings = list(prep.warnings)
    return prep, blocks.copy()


def _compute_blocks(project, curve, flt, zone, transform, n_layers, horizontal_step):
    if n_layers < 1:
        raise ValueError("nLayers must be at least 1")
    prep = prepare_samples(project, curve, _zone_filter(flt, zone), transform, zoned_only=True)
    if prep.frame.empty:
        raise ValueError(f"no valid zoned {curve} samples in the selection")
    blocks = pseudo_blocks(prep, int(n_layers), float(horizontal_step))
    clipped = int(blocks.attrs.get("nClipped", 0))
    if clipped:
        zoned = int(blocks.attrs.get("nZoned", clipped))
        prep.warnings.append(
            f"{clipped} of {zoned} samples ({clipped / max(zoned, 1):.0%}) of high-angle or partial runs have no "
            "defensible stratigraphic position (outside the zone frame tied to the run's own boundary crossing, or "
            "no low-angle reference well in the zone) and were left out of the layered blocks"
        )
    if blocks.empty:
        raise ValueError(f"no {curve} sample in the selection has a defensible stratigraphic position for layering")
    blocks["value"] = analysed_normal_score(blocks["value"].to_numpy(float), transform)
    dom = dominance_warning(blocks["well"].to_numpy(), "blocks")
    if dom:
        prep.warnings.append(dom)
    return prep, blocks


def _horizontal_pairs(blocks: pd.DataFrame):
    return point_pairs(blocks["x"].to_numpy(), blocks["y"].to_numpy(), blocks["value"].to_numpy(), blocks["group"].to_numpy())


def horizontal_variogram(
    project: Project, curve: str, flt: Filter, zone: str | None = None, transform: str = "none",
    standardize: bool = False, lag: float | None = None, n_lags: int | None = None, n_layers: int = 10,
    horizontal_step: float = 50.0, azimuth: float | None = None, azimuth_tolerance: float = 22.5,
    bandwidth: float | None = None, model: dict | None = None, fit: str = "auto", model_type: str = "best",
    min_pairs: int = 10,
) -> dict:
    """Lateral variogram of pseudo-blocked data, pairs within one zone layer only."""
    prep, blocks = _blocks(project, curve, flt, zone, transform, n_layers, horizontal_step)
    warnings = list(prep.warnings)
    pairs = _horizontal_pairs(blocks)
    max_sep = float(pairs["d"].max()) if pairs["d"].size else 0.0
    auto_lag = lag is None
    lag, n_lags = _lag_setup(0.5 * max_sep, lag, n_lags, 12)
    edges = lag_edges(lag, n_lags)
    keep = direction_mask(pairs["dx"], pairs["dy"], azimuth, azimuth_tolerance, bandwidth) & (pairs["d"] < edges[-1])
    h, gamma, n = bin_pairs(pairs["d"][keep], pairs["sq"][keep], edges)
    used = np.unique(np.concatenate([pairs["i"][keep], pairs["j"][keep]]))
    wells_used = sorted(set(blocks["well"].to_numpy()[used].tolist()), key=list(project.wells).index)
    if len(wells_used) < 10:
        warnings.append(f"only {len(wells_used)} wells contribute pairs: the horizontal variogram is noisy")
    vals = blocks["value"].to_numpy()
    variance = float(np.var(vals)) if vals.size > 1 else 0.0
    out = _finish(h, gamma, n, edges, variance, standardize, model, fit, model_type, min_pairs, warnings)
    if out["model"] is not None:
        out["model"]["units"] = model_units(transform, standardize)
    out.update(
        {
            "direction": "horizontal", "curve": curve, "zone": zone, "transform": transform, "standardize": bool(standardize),
            "lag": lag, "nLags": n_lags, "autoLag": auto_lag, "nLayers": int(n_layers),
            "horizontalStep": float(horizontal_step), "azimuth": azimuth, "azimuthTolerance": float(azimuth_tolerance) if azimuth is not None else None,
            "bandwidth": bandwidth, "maxSeparation": max_sep,
            "n": int(len(blocks)), "nSamples": int(len(prep.frame)), "nWells": len(wells_used), "wells": wells_used,
            "perWell": None,
        }
    )
    return out


def variogram_surface(
    project: Project, curve: str, flt: Filter, zone: str | None = None, n_layers: int = 10,
    horizontal_step: float = 50.0, lag: float | None = None, n_lags: int | None = None, transform: str = "none",
    standardize: bool = False,
) -> dict:
    """2D variogram map of the pseudo-blocked data (for spotting anisotropy)."""
    prep, blocks = _blocks(project, curve, flt, zone, transform, n_layers, horizontal_step)
    pairs = _horizontal_pairs(blocks)
    max_sep = float(pairs["d"].max()) if pairs["d"].size else 0.0
    lag, n_lags = _lag_setup(0.5 * max_sep, lag, n_lags, 10)
    gamma, n = variogram_map_bins(pairs["dx"], pairs["dy"], pairs["sq"], lag, n_lags)
    vals = blocks["value"].to_numpy()
    variance = float(np.var(vals)) if vals.size > 1 else 0.0
    if standardize and variance > 0:
        gamma = gamma / variance
    warnings = list(prep.warnings)
    few = int(np.sum((n > 0) & (n < 10)))
    if few:
        warnings.append(f"{few} of {int(np.sum(n > 0))} non-empty map cells have fewer than 10 pairs")
    return {
        "curve": curve, "zone": zone, "transform": transform, "standardize": bool(standardize),
        "lag": lag, "nLags": n_lags, "nLayers": int(n_layers), "horizontalStep": float(horizontal_step),
        "gamma": gamma, "nPairs": n,
        "grid": {"x0": -n_lags * lag, "y0": -n_lags * lag, "dx": lag, "dy": lag, "nx": 2 * n_lags + 1, "ny": 2 * n_lags + 1},
        "variance": variance, "theoreticalSill": 1.0 if (standardize and variance > 0) else variance,
        "n": int(len(blocks)), "nPairsTotal": int(pairs["d"].size), "warnings": warnings,
    }


def anisotropy(
    project: Project, curve: str, flt: Filter, zone: str | None = None, azimuths=None,
    azimuth_tolerance: float = 22.5, bandwidth: float | None = None, lag: float | None = None,
    n_lags: int | None = None, n_layers: int = 10, horizontal_step: float = 50.0, transform: str = "none",
    standardize: bool = False, model_type: str = "spherical", min_pairs: int = 10,
) -> dict:
    """Directional variograms with a common nugget/sill and one range per direction,
    plus the anisotropy ellipse through those ranges."""
    if model_type not in MODEL_TYPES:
        raise ValueError(f"modelType must be one of {MODEL_TYPES}")
    azimuths = [float(a) % 180.0 for a in (azimuths if azimuths is not None else np.arange(0, 180, 22.5))]
    if len(azimuths) < 3:
        raise ValueError("give at least 3 azimuths")
    prep, blocks = _blocks(project, curve, flt, zone, transform, n_layers, horizontal_step)
    pairs = _horizontal_pairs(blocks)
    max_sep = float(pairs["d"].max()) if pairs["d"].size else 0.0
    lag, n_lags = _lag_setup(0.5 * max_sep, lag, n_lags, 10)
    edges = lag_edges(lag, n_lags)
    vals = blocks["value"].to_numpy()
    variance = float(np.var(vals)) if vals.size > 1 else 0.0
    scale = variance if (standardize and variance > 0) else 1.0
    within = pairs["d"] < edges[-1]
    curves = []
    for az in azimuths:
        keep = within & direction_mask(pairs["dx"], pairs["dy"], az, azimuth_tolerance, bandwidth)
        h, g, n = bin_pairs(pairs["d"][keep], pairs["sq"][keep], edges)
        curves.append((h, g / scale, n))
    reasons: list[str] = []
    fitted = fit_directional(curves, model_type, min_pairs=min_pairs, sill_hint=variance / scale if scale else None)
    directions = []
    ellipse = None
    nugget = sill = None
    if fitted is None:
        reasons.append(f"too few lags with >= {min_pairs} pairs to fit directional models")
        ranges = np.full(len(azimuths), np.nan)
        at_bound = np.zeros(len(azimuths), bool)
    else:
        nugget, sill, ranges, at_bound, _ = fitted
    for k, az in enumerate(azimuths):
        h, g, n = curves[k]
        r = float(ranges[k]) if np.isfinite(ranges[k]) else None
        m = VariogramModel(model_type, nugget, sill, r) if (r is not None and sill) else None
        well_supported = int(np.sum(n >= 30))
        directions.append(
            {
                "azimuth": az, "lags": {"h": h, "gamma": g, "nPairs": n}, "range": r,
                "rangeAtBound": bool(at_bound[k]), "nPairs": int(n.sum()), "nLagsWith30Pairs": well_supported,
                "modelCurve": model_curve(m, float(edges[-1])) if m else None,
            }
        )
    supported = [k for k, d in enumerate(directions) if d["nLagsWith30Pairs"] >= 3]
    if len(supported) < 3:
        reasons.append(f"only {len(supported)} directions have >= 3 lags with 30+ pairs (need 3)")
    order = np.argsort(-np.nan_to_num(ranges, nan=-1.0))
    aniso = fit_anisotropic(
        curves, azimuths, model_type, min_pairs=min_pairs, sill_hint=variance / scale if scale else None,
        start_azimuths=[azimuths[k] for k in order[:2]],
    )
    if aniso is None:
        reasons.append("too few directions with usable lags to fit an anisotropic model")
    else:
        am, _, major_at_bound = aniso
        ellipse = {
            "majorAzimuth": am.azimuth, "majorRange": am.range, "minorRange": am.range * am.ratio, "ratio": am.ratio,
            "nugget": am.nugget, "sill": am.sill, "type": am.type,
        }
        if major_at_bound:
            reasons.append("major range hit its fitting limit: continuity exceeds the lags analysed")
    bounded = [directions[k]["azimuth"] for k in range(len(directions)) if directions[k]["rangeAtBound"]]
    if bounded:
        reasons.append("range not resolved (hit fitting limit) at azimuth(s) " + ", ".join(f"{a:g}" for a in bounded))
    wells = blocks["well"].nunique()
    if wells < 15:
        reasons.append(f"only {wells} wells: directional pair counts are thin")
    return {
        "curve": curve, "zone": zone, "transform": transform, "standardize": bool(standardize),
        "modelType": model_type, "nugget": nugget, "sill": sill, "lag": lag, "nLags": n_lags,
        "azimuthTolerance": float(azimuth_tolerance), "bandwidth": bandwidth, "nLayers": int(n_layers),
        "horizontalStep": float(horizontal_step), "directions": directions, "ellipse": ellipse, "reliable": not reasons and ellipse is not None,
        "reasons": reasons, "variance": variance, "n": int(len(blocks)), "nWells": int(wells),
    }


# --------------------------------------------------------- per-well values
def well_values(project, zone, variable, curve, flt, net, require_complete=True) -> pd.DataFrame:
    vals = zone_values(project, zone, variable, curve, flt, net, require_complete=require_complete)
    if vals.empty:
        raise ValueError(f"no well has a valid {variable}{' of ' + curve if curve else ''} in zone {zone!r}")
    return vals


def point_variance(z, p: int = 1) -> float:
    """Unbiased variance of per-well values (``p = 1``) or of the residuals of an
    OLS trend with ``p`` coefficients: sum of squared deviations / (n - p)."""
    z = np.asarray(z, float)
    n = z.size
    if n <= p:
        return 0.0
    r = z - z.mean() if p == 1 else z  # OLS residuals with an intercept already have mean 0
    return float(r @ r / (n - p))


#: fewer per-well values than this: an automatically fitted map variogram is flagged as poorly
#: constrained (true range 2 km, 9 wells: fitted ranges P10-P90 0.7-3.1 km; 20 wells: 1.2-3.9 km)
FEW_POINTS_FOR_FIT = 20


def _fit_model_to_points(x, y, z, p: int = 1, model_type: str = "spherical") -> tuple[VariogramModel, str, str]:
    """Variogram model for kriging from per-well values (or trend residuals with ``p``
    trend coefficients), with a fallback when it cannot be fitted.

    The fallback is an ASSUMPTION, not a result: spherical, nugget 0, sill = the
    unbiased variance (ddof = p), range = half the maximum well separation.
    """
    n = len(z)
    var = point_variance(z, p) if n > p else 0.0
    sill = var if var > 0 else 1.0
    pairs = point_pairs(x, y, z)
    max_sep = float(pairs["d"].max()) if pairs["d"].size else 0.0
    fallback_range = 0.5 * max_sep if max_sep > 0 else 1000.0
    fallback = VariogramModel("spherical", 0.0, sill, fallback_range)
    what = "trend residuals" if p > 1 else "values"
    note = (
        f"spherical, nugget 0, sill = variance of the {what} ({sill:.3g}), range = half the maximum well "
        f"separation ({fallback_range:.0f} m)"
    )
    if n < 8 or var <= 0:
        return fallback, "fallback", f"{n} points are too few to fit a variogram; assumed model: {note}"
    n_lags = int(min(10, max(4, n // 3)))
    edges = lag_edges(0.5 * max_sep / n_lags, n_lags)
    h, g, cnt = bin_pairs(pairs["d"], pairs["sq"], edges)
    best, _ = fit_best(h, g, cnt, model_type, min_pairs=3, sill_hint=var)
    if best is None or best.at_range_bound or not (best.r2 > 0):
        return fallback, "fallback", f"the per-well variogram could not be fitted reliably; assumed model: {note}"
    return best.model, "fitted", f"{best.model.type} fitted to the experimental variogram of the {n} per-well {what}"


#: curve families whose values are fractions in [0, 1]
_FRACTION_FAMILIES = {"porosity", "sw", "vsh", "netflag"}
#: curve families that cannot be negative
_NONNEGATIVE_FAMILIES = {"perm", "resistivity", "gr"}


def physical_bounds(project: Project, variable: str, curve: str | None) -> tuple[float | None, float | None, str] | None:
    """Physical limits of a per-well zone variable: ``(min, max, what)`` or None when unbounded.

    Thicknesses and standard deviations cannot be negative, net-to-gross lies in
    [0, 1]; statistics of a curve inherit the curve's limits (fractions such as
    porosity, Sw, Vsh: [0, 1]; permeability, resistivity, GR: >= 0). Depths are unbounded.
    """
    if variable in ("thickness", "md_thickness", "net_thickness"):
        return 0.0, None, "a thickness"
    if variable == "ntg":
        return 0.0, 1.0, "net-to-gross"
    if variable == "std":
        return 0.0, None, "a standard deviation"
    if variable in ("mean", "mean_net", "min", "max") and curve:
        meta = project.curves.get(curve)
        family = getattr(meta, "family", None)
        if family in _FRACTION_FAMILIES:
            return 0.0, 1.0, f"{curve} (a fraction)"
        if family in _NONNEGATIVE_FAMILIES:
            return 0.0, None, f"{curve}"
    return None


def msse_message(msse: float | None) -> str | None:
    """Plain-language reading of the cross-validation mean squared standardised error.

    MSSE ~ 1 means the kriging standard deviation matches the actual leave-one-out
    errors; the std is off by a factor of about sqrt(MSSE). Outside [0.5, 2] the
    factor exceeds ~1.4 and is reported.
    """
    if msse is None or not math.isfinite(msse) or msse <= 0:
        return None
    f = math.sqrt(msse)
    if msse > 2:
        return (
            f"cross-validation MSSE {msse:.2g}: the kriging standard deviation is about {f:.1f} times too small "
            "(the map is less certain than it shows)"
        )
    if msse < 0.5:
        return f"cross-validation MSSE {msse:.2g}: the kriging standard deviation is about {1 / f:.1f} times too large"
    return None


def interpolate(
    project: Project, zone: str, variable: str, flt: Filter, curve: str | None = None, net=None,
    method: str = "kriging", model: dict | None = None, grid: dict | None = None, power: float = 2.0,
    neighbours: int | None = None, trend_order: int = 0, cross_validate: bool = True,
    max_distance: float | None = None, hull_margin: float | None = None, merge_distance: float | None = None,
    require_complete: bool = True, clip: bool = False, calibrate_std: bool = False,
) -> dict:
    """One value per well -> regular map grid, with leave-one-out cross-validation.

    Kriging safeguards and diagnostics: a gaussian model is kriged with a nugget of
    at least 1 % of the sill; a numerically singular system is refused; an assumed
    (fallback) model, a poorly constrained fit, a model whose sill does not match
    the mapped values, and a cross-validation MSSE outside [0.5, 2] are reported in
    ``warnings``. ``clip`` truncates the estimate to the variable's physical limits
    (see :func:`physical_bounds`); without it values outside them are only counted
    and reported. ``calibrate_std`` multiplies the model's nugget and sill by the
    cross-validation MSSE, which scales the kriging standard deviation by sqrt(MSSE)
    (the estimate is unchanged: kriging weights do not depend on a common scale).
    """
    if method not in ("kriging", "idw", "nearest", "trend"):
        raise ValueError("method must be 'kriging', 'idw', 'nearest' or 'trend'")
    if trend_order not in (0, 1, 2):
        raise ValueError("trendOrder must be 0, 1 or 2")
    vals = well_values(project, zone, variable, curve, flt, net, require_complete)
    x, y, z = (vals[c].to_numpy(float) for c in ("x", "y", "value"))
    names = vals["well"].astype(str).tolist()
    warnings: list[str] = []
    extent = max(float(np.ptp(x)), float(np.ptp(y)), 0.0)
    tol = float(merge_distance) if merge_distance is not None else max(1.0, 1e-4 * extent)
    mx, my, mz, groups = merge_coincident(x, y, z, tol)
    merged = [
        {"wells": [names[i] for i in g], "x": float(mx[k]), "y": float(my[k]), "value": float(mz[k]),
         "values": [float(z[i]) for i in g]}
        for k, g in enumerate(groups) if len(g) > 1
    ]
    if merged:
        warnings.append(f"{sum(len(m['wells']) for m in merged)} wells at {len(merged)} shared locations (within {tol:g} m) were averaged")
    labels = [" + ".join(names[i] for i in g) for g in groups]
    g = grid or {}
    spec: GridSpec = make_grid(
        x, y, nx=g.get("nx"), ny=g.get("ny"), cell_size=g.get("cellSize"), padding=g.get("padding"),
    )
    gx, gy = spec.nodes()
    n = len(mz)
    std = None
    cv_pred = cv_std = None
    used_model = None
    model_source = model_note = None
    std_calibrated = std_note = None
    diagnostics = None
    calibration = None
    if method == "kriging":
        p = n_terms(trend_order)
        if n < p:
            raise ValueError(f"kriging with trendOrder {trend_order} needs at least {p} wells (have {n})")
        resid = mz - fit_trend(mx, my, mz, trend_order).fitted if (trend_order and n > p) else mz
        if model is not None:
            used_model = VariogramModel.from_dict(model)
            model_source, model_note = "given", "variogram model supplied by the caller"
            units = (model.get("units") or "raw") if isinstance(model, dict) else "raw"
            if units != "raw":
                warnings.append(
                    f"the supplied variogram model is in {units} units, but the map is of raw per-well values: the "
                    "kriging weights are unaffected by a common scale, the kriging standard deviation is not"
                )
            target = point_variance(resid, p if trend_order else 1)
            if target > 0 and not 0.5 <= used_model.sill / target <= 2:
                warnings.append(
                    f"the supplied model's sill ({used_model.sill:.3g}) is {used_model.sill / target:.2g} times the "
                    f"variance of the mapped per-well {'trend residuals' if trend_order else 'values'} ({target:.3g}): "
                    "it was probably fitted on other data or support (log samples, standardised or normal-score "
                    "units). The estimate is unaffected by a common scale, the kriging standard deviation is not"
                )
        else:
            # with a trend the model describes the residuals of the polynomial trend (the note says so)
            used_model, model_source, model_note = _fit_model_to_points(mx, my, resid, p if trend_order else 1)
            if model_source == "fallback":
                warnings.append(
                    "no variogram could be fitted: the map uses an ASSUMED model, " + model_note.split(": ", 1)[-1]
                    + ". Its kriging standard deviation is not calibrated to the data"
                )
            elif n < FEW_POINTS_FOR_FIT:
                warnings.append(
                    f"the variogram is fitted to only {n} per-well values: its range and nugget are poorly constrained"
                )
        kr = Kriging(mx, my, mz, used_model, trend_order)  # ValueError when numerically singular
        warnings.extend(kr.notes)
        used_model = kr.model
        est, std = kr.predict(gx, gy)
        diagnostics = {"condition": kr.condition, "maxAbsWeight": kr.max_abs_weight}
        if kr.max_abs_weight > LARGE_WEIGHT:
            warnings.append(
                f"kriging weights reach {kr.max_abs_weight:.2g} (well-behaved systems stay near 1): the estimate "
                "overshoots the data in places - consider a larger nugget or a shorter range"
            )
        msse = None
        if cross_validate and n > p:
            cv_pred, cv_std = kr.leave_one_out()
            msse = cv_summary(mz, cv_pred, cv_std)["msse"]
            if calibrate_std and msse is not None and msse > 0:
                factor = math.sqrt(msse)
                std = std * factor
                cv_std = cv_std * factor
                used_model = VariogramModel(
                    used_model.type, used_model.nugget * msse, used_model.sill * msse, used_model.range,
                    used_model.azimuth, used_model.ratio,
                )
                calibration = {"msseBefore": msse, "stdFactor": factor}
                warnings.append(
                    f"kriging standard deviation multiplied by {factor:.2g} (nugget and sill by {msse:.2g}) so that the "
                    "cross-validation MSSE is 1 (calibrateStd)"
                )
        elif calibrate_std:
            warnings.append("calibrateStd needs cross-validation: the standard deviation was not rescaled")
        msse_ok = msse is not None and 0.5 <= msse <= 2
        std_calibrated = calibration is not None or (model_source != "fallback" and msse_ok)
        if calibration is not None:
            std_note = f"scaled by {calibration['stdFactor']:.2g} to match the cross-validation errors (MSSE 1)"
        elif model_source == "fallback":
            std_note = "not calibrated: computed from an assumed variogram model, not from the data"
        elif not std_calibrated:
            std_note = "not calibrated: cross-validation MSSE is outside 0.5-2 (or unavailable)"
        else:
            std_note = "consistent with the cross-validation errors (MSSE within 0.5-2)"
    elif method == "idw":
        est = idw(mx, my, mz, gx, gy, power, neighbours)
        if cross_validate:
            cv_pred = loo_generic(mx, my, mz, lambda a, b, c, d, e: idw(a, b, c, d, e, power, neighbours))
    elif method == "nearest":
        est = nearest(mx, my, mz, gx, gy)
        if cross_validate:
            cv_pred = loo_generic(mx, my, mz, nearest)
    else:
        order = trend_order or 1
        tf = fit_trend(mx, my, mz, order)
        est = tf.predict(gx, gy)
        if cross_validate and n > n_terms(order):
            cv_pred = loo_generic(mx, my, mz, lambda a, b, c, d, e: fit_trend(a, b, c, order).predict(d, e))
        trend_order = order
    est = est.reshape(spec.ny, spec.nx)
    if std is not None:
        std = std.reshape(spec.ny, spec.nx)
    mask = map_mask(spec, mx, my, max_distance, hull_margin)
    est = np.where(mask, np.nan, est)
    if std is not None:
        std = np.where(mask, np.nan, std)
    limits = physical_bounds(project, variable, curve)
    bounds = None
    if limits is not None:
        lo, hi, what = limits
        finite = np.isfinite(est)
        below = finite & (est < lo) if lo is not None else np.zeros(est.shape, bool)
        above = finite & (est > hi) if hi is not None else np.zeros(est.shape, bool)
        n_out = int(below.sum() + above.sum())
        bounds = {"min": lo, "max": hi, "nOutside": n_out, "clipped": bool(clip and n_out)}
        if n_out:
            frac = n_out / max(int(finite.sum()), 1)
            parts = []
            if below.any():
                parts.append(f"below {lo:g} (down to {float(est[below].min()):.3g})")
            if above.any():
                parts.append(f"above {hi:g} (up to {float(est[above].max()):.3g})")
            if clip:
                est = np.clip(est, lo if lo is not None else -np.inf, hi if hi is not None else np.inf)
                warnings.append(
                    f"{n_out} map cells ({frac:.1%}) were {' and '.join(parts)}, outside the physical limits of "
                    f"{what}; they were clipped to the limit"
                )
            else:
                warnings.append(
                    f"{n_out} map cells ({frac:.1%}) are {' and '.join(parts)}, outside the physical limits of {what} "
                    "(kriging / trends extrapolate); use clipping to truncate them"
                )
    cross = None
    if cv_pred is not None:
        err = cv_pred - mz
        cross = {
            "points": [
                {
                    "well": labels[k], "x": float(mx[k]), "y": float(my[k]), "observed": float(mz[k]),
                    "predicted": float(cv_pred[k]), "error": float(err[k]),
                    "std": float(cv_std[k]) if cv_std is not None else None,
                    "standardizedError": float(err[k] / cv_std[k]) if (cv_std is not None and cv_std[k] > 0) else None,
                }
                for k in range(n)
            ],
            "summary": cv_summary(mz, cv_pred, cv_std),
        }
        summary = cross["summary"]
        summary["stdRatio"] = math.sqrt(summary["msse"]) if summary.get("msse") else None
        if method == "kriging":
            msg = msse_message(summary.get("msse"))
            if msg:
                warnings.append(msg)
        r = summary.get("r")
        if n >= 5 and (r is None or r < 0.3):
            warnings.append(
                f"cross-validation correlation r = {'n/a' if r is None else f'{r:.2f}'}: the wells hardly predict each "
                "other, so the map is little better than the mean of the wells"
            )
    elif cross_validate:
        warnings.append("too few wells for cross-validation")
    shown = est[np.isfinite(est)]
    return {
        "variable": variable, "zone": zone, "curve": curve, "algorithm": method, "grid": spec.to_dict(),
        "estimate": est, "std": std,
        "points": [
            {"well": w, "x": float(a), "y": float(b), "value": float(c), "n": int(k)}
            for w, a, b, c, k in zip(names, x, y, z, vals["n"].to_numpy())
        ],
        "n": int(len(z)), "nLocations": n, "merged": merged, "mergeDistance": tol,
        "model": None if used_model is None else used_model.to_dict(), "modelSource": model_source, "modelNote": model_note,
        "stdCalibrated": std_calibrated, "stdNote": std_note, "calibration": calibration,
        "krigingDiagnostics": diagnostics, "bounds": bounds,
        "trendOrder": trend_order, "power": power if method == "idw" else None,
        "neighbours": neighbours if method == "idw" else None,
        "crossValidation": cross,
        "mask": {"maxDistance": max_distance, "hullMargin": hull_margin, "nMasked": int(mask.sum())},
        "range": {"min": float(shown.min()) if shown.size else None, "max": float(shown.max()) if shown.size else None,
                  "mean": float(shown.mean()) if shown.size else None},
        "warnings": warnings,
    }


#: below this many wells the trend F-test p-value is labelled indicative (see lateral_trend)
FEW_WELLS_FOR_F_TEST = 30

TERM_NAMES = {1: ["1", "u", "v"], 2: ["1", "u", "v", "u^2", "uv", "v^2"]}


def lateral_trend(
    project: Project, zone: str, variable: str, flt: Filter, curve: str | None = None, net=None, order: int = 1,
    grid: dict | None = None, weights: str = "idw", k: int = 6, n_permutations: int = 999, require_complete: bool = True,
) -> dict:
    """Polynomial trend surface of per-well values plus Moran's I diagnostics."""
    if order not in (1, 2):
        raise ValueError("order must be 1 or 2")
    vals = well_values(project, zone, variable, curve, flt, net, require_complete)
    x, y, z = (vals[c].to_numpy(float) for c in ("x", "y", "value"))
    p = n_terms(order)
    if len(z) <= p:
        raise ValueError(f"a trend of order {order} needs more than {p} wells (have {len(z)})")
    tf = fit_trend(x, y, z, order)
    g = grid or {}
    spec = make_grid(x, y, nx=g.get("nx"), ny=g.get("ny"), cell_size=g.get("cellSize"), padding=g.get("padding", 0.0))
    gx, gy = spec.nodes()
    surface = tf.predict(gx, gy).reshape(spec.ny, spec.nx)
    gradient = None
    grad = tf.gradient()
    if grad is not None:
        gxv, gyv = grad
        gradient = {
            "azimuth": math.degrees(math.atan2(gxv, gyv)) % 360.0,
            "perKm": math.hypot(gxv, gyv) * 1000.0,
            "dzdx": gxv, "dzdy": gyv,
        }
    warnings = []
    if len(z) < 3 * p:
        warnings.append(f"only {len(z)} wells for {p} trend coefficients: treat the trend with caution")
    moran_values = morans_i(x, y, z, weights, k, n_permutations)
    moran_resid = morans_i(x, y, tf.residuals, weights, k, n_permutations, design=poly_terms(*tf.scaler(x, y), order))
    # The F-test assumes independent residuals. Spatially continuous properties violate that and
    # make it anti-conservative: with 9 wells in 5 km and NO trend it rejects at 5 % in 7 / 22 / 40 %
    # of stationary fields with ranges 1 / 3 / 6 km (geostatistics review F6). With few wells the
    # residual Moran test cannot rule correlation out (power ~0.1-0.3), so the p-value is indicative.
    resid_correlated = moran_resid is not None and moran_resid["pValue"] <= 0.05
    indicative = len(z) < FEW_WELLS_FOR_F_TEST or resid_correlated
    p_note = "assumes independent residuals; spatially correlated residuals make it too small (optimistic)"
    if resid_correlated:
        p_note += " - and the residuals ARE spatially correlated here (Moran's I)"
    elif len(z) < FEW_WELLS_FOR_F_TEST:
        p_note += f" - with {len(z)} wells that cannot be ruled out: indicative only"
    p_note += ". Compare kriging with and without the trend by cross-validation instead."
    return {
        "variable": variable, "zone": zone, "curve": curve, "order": order, "n": int(len(z)),
        "coefficients": [{"term": t, "value": float(c)} for t, c in zip(TERM_NAMES[order], tf.coef)],
        "centre": {"x": tf.scaler.cx, "y": tf.scaler.cy}, "scale": tf.scaler.s,
        "r2": tf.r2, "r2Adjusted": tf.r2_adj, "fStatistic": tf.f_stat, "pValue": tf.p_value,
        "pValueIndicative": bool(indicative), "pValueNote": p_note,
        "residualStd": float(np.std(tf.residuals, ddof=min(p, len(z) - 1))) if len(z) > p else None,
        "gradient": gradient,
        "grid": spec.to_dict(), "surface": surface,
        "wells": [
            {"well": str(w), "x": float(a), "y": float(b), "value": float(c), "fitted": float(f), "residual": float(r)}
            for w, a, b, c, f, r in zip(vals["well"], x, y, z, tf.fitted, tf.residuals)
        ],
        "moranValues": moran_values,
        "moranResiduals": moran_resid,
        "warnings": warnings,
    }


#: fewer data locations than this: the declustered mean is reported as indistinguishable from noise
FEW_LOCATIONS_FOR_DECLUSTERING = 20

#: percentile of the nearest-other-well distances taken as the nominal spacing of the sparse area
SPACING_PERCENTILE = 90


def sparse_spacing(x, y, well) -> float:
    """Nominal data spacing of the sparsely sampled area: the ``SPACING_PERCENTILE``
    percentile of the distance from each location to the nearest location of
    ANOTHER well (so points along one horizontal well do not count as neighbours)."""
    x, y, well = np.asarray(x, float), np.asarray(y, float), np.asarray(well)
    d = np.full(x.size, np.nan)
    pts = np.column_stack([x, y])
    for w in np.unique(well):
        mine = well == w
        if mine.all():
            continue
        dist, _ = cKDTree(pts[~mine]).query(pts[mine])
        d[mine] = dist
    d = d[np.isfinite(d)]
    return float(np.percentile(d, SPACING_PERCENTILE)) if d.size else math.nan


def declustering(
    project: Project, curve: str, flt: Filter, zone: str | None = None, cell_sizes=None, level: str | None = None,
    n_offsets: int = 5, bins: int = 30, cell_choice: str = "spacing",
) -> dict:
    """Naive vs cell-declustered mean over a range of cell sizes.

    Choice of the cell size (``cell_choice``):

    * ``"spacing"`` (default): the nominal spacing of the sparsely sampled area,
      :func:`sparse_spacing` (Deutsch 1989; Pyrcz & Deutsch, CCG guidebook on
      declustering). It depends on the well positions only, not on the noisy
      declustered-mean curve. On 200 synthetic clustered configurations it removes
      ~2/3 of the clustering bias (mean error 0.087 vs naive 0.26); on 9 unclustered
      wells it moves the mean by 0.06 standard deviations of the data where picking
      the curve's extreme moves it by 0.16 - pure noise, i.e. over-correction.
    * ``"extreme"``: the classic rule - the cell size of the minimum declustered
      mean when the curve lies below the naive mean (high values clustered), else
      the maximum. Use only when preferential sampling is evident.

    With exactly one cell size given, that size is used.
    """
    level = level or ("well" if zone else "sample")
    if level not in ("well", "sample"):
        raise ValueError("level must be 'well' or 'sample'")
    if cell_choice not in ("spacing", "extreme"):
        raise ValueError("cellChoice must be 'spacing' or 'extreme'")
    warnings: list[str] = []
    if level == "well":
        if zone is None:
            raise ValueError("level 'well' needs a zone (one mean per well per zone)")
        vals = well_values(project, zone, "mean", curve, flt, None, True)
        px, py, pv = (vals[c].to_numpy(float) for c in ("x", "y", "value"))
        pw = np.ones(len(pv))
        point_well = vals["well"].astype(str).to_numpy()
        hist_v, hist_point = pv, np.arange(len(pv))
        n_samples = int(vals["n"].sum())
    else:
        s = project.samples([curve], _zone_filter(flt, zone), dropna="any")
        s = s[np.isfinite(s["X"]) & np.isfinite(s["Y"])]
        if s.empty:
            raise ValueError(f"no valid {curve} samples in the selection")
        sv = s[curve].to_numpy(float)
        sw = np.maximum(s["W"].to_numpy(float), 1e-6)
        xs, ys = s["X"].to_numpy(float), s["Y"].to_numpy(float)
        ext = max(float(np.ptp(xs)), float(np.ptp(ys)), 1.0)
        q = ext / 2000.0  # pre-aggregate samples on a fine lateral lattice: exact enough, fast
        key = pd.DataFrame({"w": s["WELL"].astype(str).to_numpy(), "i": np.floor(xs / q), "j": np.floor(ys / q)})
        pid, uniq = pd.factorize(pd.MultiIndex.from_frame(key))
        npnt = len(uniq)
        pw = np.bincount(pid, sw, npnt)
        px = np.bincount(pid, sw * xs, npnt) / pw
        py = np.bincount(pid, sw * ys, npnt) / pw
        pv = np.bincount(pid, sw * sv, npnt) / pw
        point_well = np.array([u[0] for u in uniq])
        hist_v, hist_point = sv, pid
        n_samples = int(len(s))
    ext = max(float(np.ptp(px)), float(np.ptp(py)))
    if cell_sizes is None:
        if ext <= 0:
            raise ValueError("all data are at one location; nothing to decluster")
        cell_sizes = np.linspace(ext / 40, ext, 25)
    cell_sizes = np.asarray([c for c in cell_sizes if c > 0], float)
    if not cell_sizes.size:
        raise ValueError("cellSizes must contain positive values")
    naive_w = pw / pw.sum()
    naive_mean, naive_std = weighted_moments(pv, naive_w)
    if level == "sample":  # std from the samples themselves
        naive_mean, naive_std = weighted_moments(hist_v, np.maximum(s["W"].to_numpy(float), 1e-6))
    means, weights = cell_declustering(px, py, pv, pw, cell_sizes, n_offsets)
    if cell_sizes.size == 1:
        choice, chosen, w = "given", float(cell_sizes[0]), weights[0]
    elif cell_choice == "extreme":
        choice = "min" if float(np.mean(means)) < naive_mean else "max"
        k = int(np.argmin(means) if choice == "min" else np.argmax(means))
        chosen, w = float(cell_sizes[k]), weights[k]
    else:
        choice = "spacing"
        chosen = sparse_spacing(px, py, point_well)
        if not chosen > 0:  # one well only
            chosen = float(cell_sizes[len(cell_sizes) // 2])
        w = cell_declustering(px, py, pv, pw, [chosen], n_offsets)[1][0]
    point_sample_w = w / pw  # per unit of base weight
    sample_w = (point_sample_w[hist_point] * (np.maximum(s["W"].to_numpy(float), 1e-6) if level == "sample" else 1.0))
    dec_mean, dec_std = weighted_moments(hist_v, sample_w)
    wells = pd.DataFrame({"well": point_well, "naive": naive_w, "decl": w}).groupby("well", sort=False).sum()
    lo, hi = float(np.min(hist_v)), float(np.max(hist_v))
    edges = np.linspace(lo, hi if hi > lo else lo + 1.0, int(bins) + 1)
    hn, _ = np.histogram(hist_v, edges, weights=(np.maximum(s["W"].to_numpy(float), 1e-6) if level == "sample" else None))
    hd, _ = np.histogram(hist_v, edges, weights=sample_w)
    if len(px) < 5:
        warnings.append(f"only {len(px)} data locations: declustering is not meaningful")
    elif len(px) < FEW_LOCATIONS_FOR_DECLUSTERING:
        warnings.append(
            f"only {len(px)} data locations: the declustered mean ({dec_mean:.4g}) cannot be told apart from the naive "
            f"mean ({naive_mean:.4g}) unless the clustering is strong - over the cell sizes tried it ranges "
            f"{float(np.min(means)):.4g} to {float(np.max(means)):.4g}"
        )
    return {
        "curve": curve, "zone": zone, "level": level, "n": int(len(hist_v)), "nSamples": n_samples,
        "nLocations": int(len(px)), "nWells": int(wells.shape[0]),
        "cellSizes": cell_sizes, "declusteredMeans": means, "nOffsets": int(n_offsets),
        "choice": choice, "chosenCellSize": chosen,
        "meanSpread": {"min": float(np.min(means)), "max": float(np.max(means))},
        "naive": {"mean": naive_mean, "std": naive_std},
        "declustered": {"mean": dec_mean, "std": dec_std},
        "wells": [
            {"well": str(wn), "naiveFraction": float(r.naive), "declusteredFraction": float(r.decl),
             "weightFactor": float(r.decl / r.naive) if r.naive > 0 else None}
            for wn, r in wells.iterrows()
        ],
        "histogram": {"edges": edges, "naive": hn / hn.sum(), "declustered": hd / hd.sum()},
        "warnings": warnings,
    }


def well_spacing(project: Project, flt: Filter, zone: str | None = None, bins: int = 20) -> dict:
    """Nearest-neighbour and pairwise well distances at zone level."""
    table = well_zone_table(project, [], _zone_filter(flt, zone))
    if not table.empty:
        t = table.assign(w=np.maximum(table["md_thickness"].to_numpy(float), 1e-6))
        loc = t.groupby("well", sort=False).apply(
            lambda g: pd.Series({"x": np.average(g["x"], weights=g["w"]), "y": np.average(g["y"], weights=g["w"])}),
            include_groups=False,
        )
        basis = "zone midpoint" if zone else "thickness-weighted midpoint of the selected zones"
    else:
        s = project.samples([], flt)
        if s.empty:
            raise ValueError("no wells in the selection")
        loc = s.groupby("WELL", observed=True)[["X", "Y"]].mean().rename(columns={"X": "x", "Y": "y"})
        basis = "mean position of the selected samples"
    loc = loc[np.isfinite(loc["x"]) & np.isfinite(loc["y"])]
    x, y = loc["x"].to_numpy(float), loc["y"].to_numpy(float)
    nn = nearest_neighbour_distances(x, y)
    n = len(x)
    d = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])[np.triu_indices(n, 1)] if n > 1 else np.zeros(0)
    if d.size:
        edges = np.linspace(0.0, float(d.max()) if d.max() > 0 else 1.0, int(bins) + 1)
        counts, _ = np.histogram(d, edges)
    else:
        edges, counts = np.zeros(0), np.zeros(0, int)
    area_km2 = hull_area(x, y) / 1e6
    return {
        "zone": zone, "basis": basis, "n": int(n),
        "wells": [
            {"well": str(w), "x": float(a), "y": float(b), "nearestDistance": float(c) if np.isfinite(c) else None}
            for w, a, b, c in zip(loc.index, x, y, nn)
        ],
        "nearest": percentiles(nn),
        "pairwise": {"edges": edges, "counts": counts, "nPairs": int(d.size), "max": float(d.max()) if d.size else None},
        "hullAreaKm2": area_km2, "wellsPerKm2": (n / area_km2) if area_km2 > 0 else None,
    }
