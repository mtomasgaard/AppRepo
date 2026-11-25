"""Vertical trends of log properties: within a zone, and against depth.

* :func:`vertical_trend` - the per-layer profile of a property inside one
  zone (vertical trend / vertical proportion curve), the usual input for a
  geomodel's vertical trend or facies VPC.
* :func:`depth_trend` - property against TVDSS over all filtered samples, with
  a linear fit and an exponential compaction fit for porosity.

Positions inside a zone are measured vertically (TVDSS), which approximates
stratigraphic position for gently dipping beds. Weights are the ``W`` column
of the samples (the filter's ``weighting``; along-hole length by default)
unless ``weighted=False`` - the same convention as ``analysis/stats.py``.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..model import Filter, Project
from .stats import (
    curve_meta,
    describe,
    discrete_codes,
    fit_line,
    is_discrete,
    is_log_curve,
    stratified_subsample,
    weighted_quantiles,
    zone_group_strata,
)

REFERENCES = ("proportional", "top", "base")
MIN_RUN_TVD = 1.0  # m: thinner (in TVD) zone runs give no usable vertical position
POROSITY_FAMILIES = ("porosity",)


def nice_step(raw: float) -> float:
    """Round a positive step up to 1, 2, 2.5 or 5 x 10^k."""
    if not raw > 0 or not math.isfinite(raw):
        return 1.0
    exp = math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * 10**exp >= raw * 0.999:
            return m * 10**exp
    return 10 ** (exp + 1)


def zone_positions(project: Project, zone: str, s: pd.DataFrame, reference: str) -> tuple[np.ndarray, pd.DataFrame]:
    """Vertical position of each sample of ``s`` inside its run of ``zone``.

    Returns ``(pos, runs)``: ``pos`` is NaN for samples whose zone run cannot
    define the position, else the fraction 0 (top) .. 1 (base) for
    ``proportional``, metres below the zone top for ``top`` or metres above
    the base for ``base`` (all along TVDSS). ``runs`` lists each zone run met
    with its ``usable`` flag and ``reason`` when not usable.

    The zone top/base of a run are its shallower/deeper TVDSS ends, so a well
    climbing up through the zone is handled too. A run needs a real boundary
    on the side(s) the reference uses: a well that reached TD inside the zone
    has no known base, a log that starts inside it has no known top.
    """
    z = project.zone_by_name(zone)
    pos = np.full(len(s), np.nan)
    runs = project.zone_intervals(wells=list(s["WELL"].astype(str).unique()))
    runs = runs[runs["zone_code"] == z.code].reset_index(drop=True)
    usable, reasons = [], []
    for r in runs.itertuples():
        down = r.base_tvdss >= r.top_tvdss
        shallow, deep = (r.top_tvdss, r.base_tvdss) if down else (r.base_tvdss, r.top_tvdss)
        open_shallow, open_deep = (r.open_top, r.open_base) if down else (r.open_base, r.open_top)
        reason = None
        if reference in ("proportional", "base") and open_deep:
            reason = "no zone base (log ends inside the zone)"
        elif reference in ("proportional", "top") and open_shallow:
            reason = "no zone top (log starts inside the zone)"
        elif reference == "proportional" and deep - shallow < MIN_RUN_TVD:
            reason = f"zone run thinner than {MIN_RUN_TVD:g} m TVD (near-horizontal)"
        usable.append(reason is None)
        reasons.append(reason)
        if reason is not None:
            continue
        sel = np.flatnonzero(
            (s["WELL"].to_numpy() == r.well)
            & (s["MD"].to_numpy() >= r.top_md)
            & (s["MD"].to_numpy() <= r.base_md)
            & (s["ZONE"].to_numpy() == z.code)
        )
        tvd = s["TVDSS"].to_numpy(dtype=float)[sel]
        if reference == "proportional":
            pos[sel] = np.clip((tvd - shallow) / (deep - shallow), 0.0, 1.0)
        elif reference == "top":
            pos[sel] = np.clip(tvd - shallow, 0.0, None)
        else:
            pos[sel] = np.clip(deep - tvd, 0.0, None)
    runs["usable"] = usable
    runs["reason"] = reasons
    return pos, runs


def vertical_trend(
    project: Project,
    curve: str,
    zone: str,
    flt: Filter | None = None,
    n_layers: int = 20,
    reference: str = "proportional",
    layer_thickness: float | None = None,
    weighted: bool = True,
) -> dict:
    """Per-layer statistics (continuous) or code proportions (discrete) of ``curve`` in ``zone``."""
    if reference not in REFERENCES:
        raise ValueError(f"reference must be one of {', '.join(REFERENCES)}.")
    if project.zone_by_name(zone) is None:
        raise ValueError(f"Unknown zone {zone!r}.")
    meta = curve_meta(project, curve)
    flt = Filter(**{**(flt or Filter()).__dict__, "zones": [zone]})
    s = project.samples([curve], flt)
    pos, runs = zone_positions(project, zone, s, reference)

    # wells excluded because none of their runs of the zone is usable
    wells_with_data = set(s["WELL"].astype(str))
    by_well = runs[runs["well"].isin(wells_with_data)].groupby("well", sort=False)
    excluded = []
    for well, g in by_well:
        if not g["usable"].any():
            excluded.append({"well": well, "reason": next(r for r in g["reason"] if r)})
    excluded.sort(key=lambda e: list(project.wells).index(e["well"]))

    if reference == "proportional":
        n_layers = int(np.clip(n_layers or 20, 1, 200))
        edges = np.linspace(0.0, 1.0, n_layers + 1)
        step = 1.0 / n_layers
    else:
        complete = runs[~runs["open_top"] & ~runs["open_base"]]
        thick = complete["tvd_thickness"].to_numpy() if len(complete) else runs["tvd_thickness"].to_numpy()
        if layer_thickness:
            step = float(layer_thickness)
            if not step > 0:
                raise ValueError("layerThickness must be positive.")
        else:
            med = float(np.median(thick)) if thick.size else 10.0
            step = nice_step(max(med / max(n_layers or 20, 1), 0.1))
        extent = float(np.nanmax(pos)) if np.isfinite(pos).any() else step
        n_layers = int(min(max(math.ceil(extent / step + 1e-9), 1), 500))
        edges = np.arange(n_layers + 1) * step

    ok = np.isfinite(pos)
    v = s[curve].to_numpy(dtype=float)
    w = s["W"].to_numpy(dtype=float) if weighted else np.ones(len(s))
    layer = np.clip(np.floor(pos[ok] / step).astype(int), 0, n_layers - 1)
    lv, lw = v[ok], w[ok]
    lwell = s["WELL"].cat.codes.to_numpy(dtype=np.int64)[ok]
    well_names = list(project.wells)
    contributing = sorted(set(lwell[np.isfinite(lv)].tolist()))
    wrow = {wi: i for i, wi in enumerate(contributing)}

    out: dict = {
        "curve": curve, "unit": meta.unit, "zone": zone, "reference": reference,
        "kind": meta.kind, "weighted": weighted,
        "layerTop": edges[:-1].tolist(), "layerBase": edges[1:].tolist(),
        "layerCentre": ((edges[:-1] + edges[1:]) / 2).tolist(),
        "layerThickness": step if reference != "proportional" else None,
        "nSamples": int(np.isfinite(lv).sum()),
        "nSamplesUnpositioned": int((~ok & np.isfinite(v)).sum()),
        "wells": [well_names[i] for i in contributing],
        "excludedWells": excluded,
        "nWellsExcluded": len(excluded),
    }

    if is_discrete(meta):
        codes = discrete_codes(meta, v)
        code_vals = np.array([c["code"] for c in codes], dtype=float)
        valid = np.isfinite(lv)
        props = np.full((len(codes), n_layers), np.nan)
        per_well = np.full((len(contributing), len(codes), n_layers), np.nan, dtype=float)
        n = np.zeros(n_layers, dtype=int)
        nw = np.zeros(n_layers, dtype=int)
        for k in range(n_layers):
            m = valid & (layer == k)
            n[k] = int(m.sum())
            if not m.any():
                continue
            nw[k] = len(set(lwell[m].tolist()))
            tot = lw[m].sum()
            for ci, c in enumerate(code_vals):
                props[ci, k] = lw[m & (lv == c)].sum() / tot if tot > 0 else np.nan
            for wi in set(lwell[m].tolist()):
                mm = m & (lwell == wi)
                tw = lw[mm].sum()
                for ci, c in enumerate(code_vals):
                    per_well[wrow[wi], ci, k] = lw[mm & (lv == c)].sum() / tw if tw > 0 else np.nan
        tot = lw[valid].sum()
        out.update({
            "codes": codes, "proportions": props, "n": n.tolist(), "nWells": nw.tolist(),
            "globalProportions": [float(lw[valid & (lv == c)].sum() / tot) if tot > 0 else None for c in code_vals],
            "perWell": per_well,
        })
        return out

    log = is_log_curve(meta)
    valid = np.isfinite(lv)
    keys = ["mean", "p10", "p50", "p90"] + (["geomean"] if log else [])
    stats = {k: np.full(n_layers, np.nan) for k in keys}
    n = np.zeros(n_layers, dtype=int)
    nw = np.zeros(n_layers, dtype=int)
    per_well = np.full((len(contributing), n_layers), np.nan)
    for k in range(n_layers):
        m = valid & (layer == k)
        n[k] = int(m.sum())
        if not m.any():
            continue
        nw[k] = len(set(lwell[m].tolist()))
        d = describe(lv[m], lw[m], log=log)
        for key in keys:
            stats[key][k] = d[key]
        for wi in set(lwell[m].tolist()):
            mm = m & (lwell == wi)
            per_well[wrow[wi], k] = np.dot(lw[mm], lv[mm]) / lw[mm].sum() if lw[mm].sum() > 0 else lv[mm].mean()
    out.update({**{k: v.tolist() for k, v in stats.items()}, "n": n.tolist(), "nWells": nw.tolist(),
                "perWell": per_well, "overall": describe(lv, lw if weighted else None, log=log)})
    return out


def depth_trend(
    project: Project,
    curve: str,
    flt: Filter | None = None,
    bin_size: float | None = None,
    fit: str = "auto",
    weighted: bool = True,
    max_points: int = 5000,
    seed: int = 0,
) -> dict:
    """``curve`` against TVDSS: binned statistics, per-well means, fits and a decimated scatter.

    Fits (on all samples, thickness-weighted unless ``weighted=False``):

    * ``linear``: value = a + b * TVDSS (in log10(value) for log-scale curves).
    * ``exponential``: phi = phi0 * exp(-c * TVDSS) - Athy-type compaction,
      fitted as a weighted straight line through ln(value) vs TVDSS (positive
      values only). ``phi0`` is the extrapolated value at sea level (TVDSS 0),
      not at the sea bed - over a short depth window it can be far outside the
      data, so ``phiRef`` (the fitted value at ``zRef``, the weighted mean
      depth of the data) is reported too; ``r2`` is reported in value space.

    ``fit`` = ``auto`` (linear, plus exponential for porosity curves) |
    ``linear`` | ``exponential`` | ``both`` | ``none``.
    """
    meta = curve_meta(project, curve)
    if is_discrete(meta):
        raise ValueError("Depth trend needs a continuous curve.")
    if fit not in ("auto", "linear", "exponential", "both", "none"):
        raise ValueError("fit must be auto, linear, exponential, both or none.")
    log = is_log_curve(meta)
    s = project.samples([curve], flt or Filter(), dropna="any")
    s = s[np.isfinite(s["TVDSS"].to_numpy(dtype=float))].reset_index(drop=True)
    v = s[curve].to_numpy(dtype=float)
    z = s["TVDSS"].to_numpy(dtype=float)
    w = s["W"].to_numpy(dtype=float) if weighted else np.ones(len(s))
    well_idx = s["WELL"].cat.codes.to_numpy(dtype=np.int64)
    well_names = list(project.wells)

    out: dict = {"curve": curve, "unit": meta.unit, "log": log, "weighted": weighted, "nTotal": int(v.size)}
    if v.size == 0:
        out.update({"binSize": bin_size, "bins": {"top": [], "base": [], "centre": [], "mean": [], "p10": [],
                    "p50": [], "p90": [], "n": [], "nWells": []},
                    "perWell": [], "fits": {}, "scatter": {"tvdss": np.zeros(0), "value": np.zeros(0),
                                                           "well": np.zeros(0, int)},
                    "nShown": 0, "decimated": False, "wells": well_names})
        return out

    zmin, zmax = float(z.min()), float(z.max())
    step = float(bin_size) if bin_size else nice_step(max((zmax - zmin) / 40, 1.0))
    if not step > 0:
        raise ValueError("binSize must be positive.")
    start = math.floor(zmin / step) * step
    nb = max(int(math.ceil((zmax - start) / step + 1e-9)), 1)
    if nb > 2000:
        raise ValueError(f"binSize {step:g} m gives {nb} depth bins; use a larger bin size.")
    b = np.clip(((z - start) // step).astype(int), 0, nb - 1)
    keys = ["mean", "p10", "p50", "p90"] + (["geomean"] if log else [])
    bins = {k: [None] * nb for k in keys}
    n = np.bincount(b, minlength=nb)
    nw = np.zeros(nb, dtype=int)
    order = np.argsort(b, kind="stable")
    bounds = np.searchsorted(b[order], np.arange(nb + 1))
    for k in range(nb):
        idx = order[bounds[k]:bounds[k + 1]]
        if idx.size == 0:
            continue
        nw[k] = np.unique(well_idx[idx]).size
        d = describe(v[idx], w[idx], log=log)
        for key in keys:
            bins[key][k] = d[key]
    top = start + np.arange(nb) * step
    out["binSize"] = step
    out["bins"] = {"top": top.tolist(), "base": (top + step).tolist(), "centre": (top + step / 2).tolist(),
                   **bins, "n": n.tolist(), "nWells": nw.tolist()}

    per_well = []
    for wi in np.unique(well_idx):
        m = well_idx == wi
        ww = w[m]
        per_well.append({"well": well_names[wi], "tvdss": float(np.dot(ww, z[m]) / ww.sum()),
                         "mean": float(np.dot(ww, v[m]) / ww.sum()),
                         "p50": float(weighted_quantiles(v[m], ww, [0.5])[0]), "n": int(m.sum())})
    out["perWell"] = per_well

    fits: dict = {}
    want_lin = fit in ("auto", "linear", "both")
    want_exp = fit in ("exponential", "both") or (fit == "auto" and meta.family in POROSITY_FAMILIES)
    wf = w if weighted else None
    if want_lin:
        pos = v > 0 if log else np.ones(v.size, bool)
        yv = np.log10(v[pos]) if log else v
        f = fit_line(z[pos], yv, None if wf is None else wf[pos], "linear")
        name = f"log10({curve})" if log else curve
        f["transform"] = "log10" if log else None
        f["equation"] = (f"{name} = {f['slope']:.4g}*TVDSS {'-' if f['intercept'] < 0 else '+'} {abs(f['intercept']):.4g}"
                         if math.isfinite(f["slope"]) else "")
        fits["linear"] = f
    if want_exp:
        pos = v > 0
        lf = fit_line(z[pos], np.log(v[pos]), None if wf is None else wf[pos], "linear")
        if math.isfinite(lf["slope"]):
            phi0, c = math.exp(lf["intercept"]), -lf["slope"]
            pred = phi0 * np.exp(-c * z[pos])
            ww = np.ones(pos.sum()) if wf is None else wf[pos]
            vm = np.dot(ww, v[pos]) / ww.sum()
            ss_res, ss_tot = np.dot(ww, (v[pos] - pred) ** 2), np.dot(ww, (v[pos] - vm) ** 2)
            r2 = float(1 - ss_res / ss_tot) if ss_tot > 0 else math.nan
            z_ref = float(np.dot(ww, z[pos]) / ww.sum())
            fits["exponential"] = {"phi0": phi0, "c": c, "r2": r2, "n": int(pos.sum()),
                                   "zRef": z_ref, "phiRef": phi0 * math.exp(-c * z_ref),
                                   "equation": f"{curve} = {phi0:.4g}*exp({-c:.4g}*TVDSS)"}
        else:
            fits["exponential"] = {"phi0": math.nan, "c": math.nan, "r2": math.nan, "n": int(pos.sum()),
                                   "zRef": math.nan, "phiRef": math.nan, "equation": ""}
    out["fits"] = fits

    keep = stratified_subsample(zone_group_strata(s, len(project.zones)), max(int(max_points), 1), seed)
    out.update({"scatter": {"tvdss": z[keep], "value": v[keep], "well": well_idx[keep]},
                "nShown": int(keep.size), "decimated": bool(keep.size < v.size), "wells": well_names})
    return out
