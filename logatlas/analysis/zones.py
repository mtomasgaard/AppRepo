"""Per-well, per-zone summaries - the bridge from log samples to map-able values.

Everything that plots or interpolates "one value per well per zone" (bubble
maps, kriged property maps, trend surfaces, horizontal variograms of zone
averages, the zone table) goes through :func:`well_zone_table`, so the numbers
agree everywhere in the app.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd

from ..model import Cutoff, Filter, Project

GEOMETRY_COLUMNS = [
    "well", "zone", "zone_code", "x", "y", "top_md", "base_md", "top_tvdss", "base_tvdss",
    "md_thickness", "tvd_thickness", "n_runs", "open_top", "open_base", "complete",
]
CURVE_STATS = ("mean", "std", "min", "max", "n", "coverage")


def stat_column(curve: str, stat: str) -> str:
    """Name of the column holding ``stat`` of ``curve`` in the zone table."""
    return f"{curve}__{stat}"


def _zone_geometry(project: Project, flt: Filter) -> pd.DataFrame:
    """Aggregate zone runs to one geometry row per (well, zone)."""
    runs = project.zone_intervals(wells=flt.wells)
    codes = project.zone_codes(flt.zones)
    if codes is not None:
        runs = runs[runs["zone_code"].isin(codes)]
    if runs.empty:
        return pd.DataFrame(columns=GEOMETRY_COLUMNS)
    rows = []
    for (well, code), g in runs.groupby(["well", "zone_code"], sort=False):
        w = g["md_thickness"].to_numpy()
        wsum = w.sum()
        weights = w / wsum if wsum > 0 else np.full(len(g), 1 / len(g))
        first, last = g.iloc[0], g.iloc[-1]
        rows.append(
            {
                "well": well,
                "zone": first["zone"],
                "zone_code": int(code),
                # thickness-weighted midpoint of the runs: where this well "sees" the zone
                "x": float(np.dot(weights, g["x"])),
                "y": float(np.dot(weights, g["y"])),
                "top_md": float(first["top_md"]),
                "base_md": float(last["base_md"]),
                "top_tvdss": float(first["top_tvdss"]),
                "base_tvdss": float(last["base_tvdss"]),
                "md_thickness": float(wsum),
                "tvd_thickness": float(g["tvd_thickness"].sum()),
                "n_runs": int(len(g)),
                # the well's data starts inside the zone / ends inside the zone
                "open_top": bool(first["open_top"]),
                "open_base": bool(last["open_base"]),
                # fully penetrated: thickness is the real thing, not a minimum
                "complete": bool(not first["open_top"] and not last["open_base"]),
            }
        )
    return pd.DataFrame(rows, columns=GEOMETRY_COLUMNS)


def well_zone_table(
    project: Project,
    curves: Iterable[str] = (),
    flt: Filter | None = None,
    net: Iterable[Cutoff] | None = None,
) -> pd.DataFrame:
    """One row per (well, zone) penetrated, with zone geometry and curve statistics.

    Geometry (``GEOMETRY_COLUMNS``) describes the gross zone interval in the
    well and ignores cutoffs: ``top_*`` is the first entry, ``base_*`` the last
    exit, thicknesses sum over re-entries (``n_runs``); ``open_top`` /
    ``open_base`` flag a well whose data starts / ends inside the zone and
    ``complete`` is True when neither applies (otherwise thickness is a minimum);
    ``x, y`` is the thickness-weighted midpoint of the zone in the well.
    ``tvd_thickness`` is vertical thickness along the path (not corrected for dip).

    For each curve ``c`` the columns ``c__mean, c__std, c__min, c__max, c__n,
    c__coverage`` are computed from the samples passing the *whole* filter
    (cutoffs, discrete codes, depth ranges, manual exclusions). Mean and std
    use the filter's sample weighting (along-hole length by default, so
    irregular sampling does not bias them; vertical thickness or equal weights
    on request). ``coverage`` is the valid along-hole length as a fraction of
    ``md_thickness``.

    With ``net`` cutoffs (e.g. VSH <= 0.4 and PHIT >= 0.1) the table also has
    ``net_md_thickness``, ``net_tvd_thickness`` (scaled by the interval's
    tvd/md ratio), ``ntg`` (net / thickness where all net curves are valid) and
    ``c__mean_net`` (mean over net samples). Net is evaluated on the filtered
    samples too.

    Rows follow project well order, then stratigraphic zone order.
    """
    flt = flt or Filter()
    curves = list(dict.fromkeys(curves))
    net = list(net or [])
    net_curves = list(dict.fromkeys(c.curve for c in net))
    table = _zone_geometry(project, flt)

    stat_cols = [stat_column(c, s) for c in curves for s in CURVE_STATS]
    net_cols = (["net_md_thickness", "net_tvd_thickness", "ntg"] + [stat_column(c, "mean_net") for c in curves]) if net else []
    if table.empty:
        return table.reindex(columns=GEOMETRY_COLUMNS + net_cols + stat_cols)

    needed = list(dict.fromkeys(curves + net_curves))
    s = project.samples(needed, flt)
    s = s[s["ZONE"] >= 0]
    dmd = s["DMD"].to_numpy(dtype=float)  # along-hole length: thickness, coverage, net
    wgt = s["W"].to_numpy(dtype=float)  # statistical weight (filter.weighting): means and std

    # group id of each sample = row of `table` for its (well, zone); every zoned sample has one
    row_of = {(w, int(c)): i for i, (w, c) in enumerate(zip(table["well"], table["zone_code"]))}
    pairs = pd.MultiIndex.from_arrays([s["WELL"].astype(str).to_numpy(), s["ZONE"].to_numpy(dtype=int)])
    codes, uniques = pairs.factorize()
    gid = np.array([row_of.get(u, -1) for u in uniques], dtype=int)[codes] if len(s) else np.zeros(0, dtype=int)
    keep = gid >= 0
    n_rows = len(table)

    def total(weights: np.ndarray, mask: np.ndarray | None = None) -> np.ndarray:
        m = keep if mask is None else (keep & mask)
        return np.bincount(gid[m], weights=weights[m], minlength=n_rows)

    md_thick = table["md_thickness"].to_numpy(dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        if net:
            evaluated = np.ones(len(s), dtype=bool)
            is_net = np.ones(len(s), dtype=bool)
            for cut in net:
                v = s[cut.curve].to_numpy(dtype=float)
                ok = ~np.isnan(v)
                evaluated &= ok
                if cut.min is not None:
                    ok &= v >= cut.min
                if cut.max is not None:
                    ok &= v <= cut.max
                is_net &= ok
            net_md = total(dmd, is_net)
            eval_md = total(dmd, evaluated)
            ratio = np.where(md_thick > 0, table["tvd_thickness"].to_numpy(dtype=float) / md_thick, np.nan)
            defined = eval_md > 0
            table["net_md_thickness"] = np.where(defined, net_md, np.nan)
            table["net_tvd_thickness"] = np.where(defined, net_md * ratio, np.nan)
            table["ntg"] = np.where(defined, net_md / eval_md, np.nan)
        for c in curves:
            v = s[c].to_numpy(dtype=float)
            valid = ~np.isnan(v)
            v0 = np.where(valid, v, 0.0)
            w = total(wgt, valid)
            n = total(np.ones(len(s)), valid)
            has = (n > 0) & (w > 0)
            mean = total(wgt * v0, valid) / w
            # second pass around the group mean: stable where sum(w v^2)/W - mean^2 would cancel
            dev = v0 - np.where(keep, np.nan_to_num(mean)[np.clip(gid, 0, None)], 0.0)
            var = total(wgt * dev * dev, valid) / w
            vmin = np.full(n_rows, np.inf)
            vmax = np.full(n_rows, -np.inf)
            m = keep & valid
            np.minimum.at(vmin, gid[m], v[m])
            np.maximum.at(vmax, gid[m], v[m])
            table[stat_column(c, "mean")] = np.where(has, mean, np.nan)
            table[stat_column(c, "std")] = np.where(has, np.sqrt(np.clip(var, 0, None)), np.nan)
            table[stat_column(c, "min")] = np.where(has, vmin, np.nan)
            table[stat_column(c, "max")] = np.where(has, vmax, np.nan)
            table[stat_column(c, "n")] = n.astype(int)
            table[stat_column(c, "coverage")] = np.where(md_thick > 0, total(dmd, valid) / md_thick, np.nan)
            if net:
                wn = total(wgt, valid & is_net)
                table[stat_column(c, "mean_net")] = np.where(wn > 0, total(wgt * v0, valid & is_net) / wn, np.nan)

    well_order = {w: i for i, w in enumerate(project.wells)}
    zone_order = {z.code: i for i, z in enumerate(project.zones)}
    order = np.lexsort((table["zone_code"].map(zone_order).to_numpy(), table["well"].map(well_order).to_numpy()))
    return table.iloc[order].reset_index(drop=True)[GEOMETRY_COLUMNS + net_cols + stat_cols]


def zone_values(
    project: Project,
    zone: str,
    variable: str,
    curve: str | None = None,
    flt: Filter | None = None,
    net: Iterable[Cutoff] | None = None,
    require_complete: bool = True,
) -> pd.DataFrame:
    """One map-able value per well for ``zone``: columns ``well, x, y, value, n, complete``.

    ``variable`` is one of

    * ``"mean"`` / ``"mean_net"`` / ``"std"`` / ``"min"`` / ``"max"`` - statistic of ``curve`` in the zone
    * ``"thickness"`` - vertical thickness (``tvd_thickness``)
    * ``"md_thickness"`` - along-hole thickness
    * ``"net_thickness"`` - net vertical thickness, ``"ntg"`` - net-to-gross (need ``net``)
    * ``"top_depth"`` / ``"base_depth"`` - TVDSS of the zone top / base (positive down)

    With ``require_complete`` (default) partially penetrated zones are dropped
    where they would mislead: thickness-type variables need a complete
    penetration, ``top_depth`` needs a real entry (not ``open_top``) and
    ``base_depth`` a real exit (not ``open_base``). Wells with no valid value
    are dropped. For top/base depth ``x, y`` is still the zone midpoint in the
    well (adequate for near-vertical wells; the pick's own position is on
    ``Well.tops``).
    """
    flt = Filter(**{**(flt or Filter()).__dict__, "zones": [zone]})
    curve_stats = {"mean", "mean_net", "std", "min", "max"}
    if variable in curve_stats and not curve:
        raise ValueError(f"variable {variable!r} needs a curve")
    table = well_zone_table(project, [curve] if (curve and variable in curve_stats) else [], flt, net)
    out = table[["well", "x", "y", "complete", "open_top", "open_base"]].copy()
    if variable in curve_stats:
        out["value"] = table[stat_column(curve, variable)] if stat_column(curve, variable) in table else np.nan
        out["n"] = table[stat_column(curve, "n")]
    else:
        column = {
            "thickness": "tvd_thickness",
            "md_thickness": "md_thickness",
            "net_thickness": "net_tvd_thickness",
            "ntg": "ntg",
            "top_depth": "top_tvdss",
            "base_depth": "base_tvdss",
        }.get(variable)
        if column is None:
            raise ValueError(f"unknown zone variable {variable!r}")
        if column not in table:
            raise ValueError(f"variable {variable!r} needs net cutoffs")
        out["value"] = table[column]
        out["n"] = 1
        if require_complete:
            if variable == "top_depth":
                out = out[~out["open_top"].astype(bool)]
            elif variable == "base_depth":
                out = out[~out["open_base"].astype(bool)]
            else:
                out = out[out["complete"].astype(bool)]
    out = out[np.isfinite(out["value"].to_numpy(dtype=float))]
    return out[["well", "x", "y", "value", "n", "complete"]].reset_index(drop=True)
