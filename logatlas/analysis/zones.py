"""Per-well, per-zone summaries - the bridge from log samples to map-able values.

Everything that plots or interpolates "one value per well per zone" (bubble
maps, kriged property maps, trend surfaces, horizontal variograms of zone
averages, the zone table) goes through :func:`well_zone_table`, so the numbers
agree everywhere in the app.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np
import pandas as pd

from ..model import MAX_THICKNESS_INCLINATION, NO_ZONE, Cutoff, Filter, Project

GEOMETRY_COLUMNS = [
    "well", "zone", "zone_code", "x", "y", "top_md", "base_md", "top_tvdss", "base_tvdss",
    "md_thickness", "tvd_thickness", "n_runs", "open_top", "open_base", "complete",
    "top_x", "top_y", "base_x", "base_y", "entry_md", "exit_md",
    "thickness_status", "offset", "apparent_incl", "thickness_x", "thickness_y",
]
CURVE_STATS = ("mean", "std", "min", "max", "n", "coverage")
# Which (well, zone) status explains a missing thickness best, when several runs disagree.
_STATUS_PRIORITY = ("multiple_crossings", "high_angle", "open_top", "open_base", "partial")


def stat_column(curve: str, stat: str) -> str:
    """Name of the column holding ``stat`` of ``curve`` in the zone table."""
    return f"{curve}__{stat}"


def _first_crossing(side_in, md_in, z_in, x_in, y_in, side_out, md_out, z_out, x_out, y_out, boundary: str):
    """(md, tvdss, x, y) of the first crossing of the zone's ``boundary`` ("top"/"base") in MD order.

    The arguments are one group's run columns; candidates are taken run by run, entry before
    exit, and the first one with the smallest MD wins (as a scan in that order would).
    """
    n = md_in.size
    side = np.empty(2 * n, dtype=object)
    side[0::2], side[1::2] = side_in, side_out
    md = np.empty(2 * n)
    md[0::2], md[1::2] = md_in, md_out
    hit = np.flatnonzero(side == boundary)
    if hit.size == 0:
        return (np.nan, np.nan, np.nan, np.nan)
    j = int(hit[np.argmin(md[hit])])
    r, out = divmod(j, 2)
    if out:
        return (float(md_out[r]), float(z_out[r]), float(x_out[r]), float(y_out[r]))
    return (float(md_in[r]), float(z_in[r]), float(x_in[r]), float(y_in[r]))


def _zone_geometry(project: Project, flt: Filter, max_inclination: float = MAX_THICKNESS_INCLINATION) -> pd.DataFrame:
    """Aggregate zone runs to one geometry row per (well, zone).

    Geometry depends only on the wells' data and zonation, not on the filter's cutoffs, so
    the table for all wells and zones is computed once per project state (see
    :meth:`Project.derived`) and the filter's wells and zones select rows from it - the
    same rows, in the same order, as aggregating the selected runs would give.
    """
    full = project.derived(("zone_geometry", float(max_inclination)), lambda: _zone_geometry_all(project, max_inclination))
    if full.empty:
        return pd.DataFrame(columns=GEOMETRY_COLUMNS)
    keep = np.ones(len(full), dtype=bool)
    if flt.wells is not None:
        keep &= full["well"].isin(list(flt.wells)).to_numpy()
    codes = project.zone_codes(flt.zones)
    if codes is not None:
        keep &= full["zone_code"].isin(codes).to_numpy()
    if not keep.any():
        return pd.DataFrame(columns=GEOMETRY_COLUMNS)
    return full[keep].reset_index(drop=True)


def _zone_geometry_all(project: Project, max_inclination: float) -> pd.DataFrame:
    runs = project.zone_intervals(max_inclination=max_inclination)
    if runs.empty:
        return pd.DataFrame(columns=GEOMETRY_COLUMNS)
    col = {c: runs[c].to_numpy() for c in runs.columns}
    gid, _ = pd.MultiIndex.from_arrays([runs["well"], runs["zone_code"]]).factorize()
    order = np.argsort(gid, kind="stable")  # rows of each group, in run order; groups by first appearance
    bounds = np.r_[0, np.flatnonzero(np.diff(gid[order])) + 1, order.size]
    status_all, crossing_all, mdt_all = col["thickness_status"], col["crossing"], col["md_thickness"].astype(float)
    rows = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        ix = order[a:b]
        w = mdt_all[ix]
        wsum = w.sum()
        weights = w / wsum if wsum > 0 else np.full(ix.size, 1 / ix.size)
        first, last = ix[0], ix[-1]
        st = status_all[ix]
        valid = ix[st == "ok"]
        full = ix[crossing_all[ix] != "partial"]
        if valid.size == 1:
            status, rep = "ok", valid[0]
        elif valid.size > 1:
            status, rep = "multiple_crossings", valid[0]
        elif full.size:
            status, rep = "high_angle", full[0]
        else:
            status = next(s_ for s_ in _STATUS_PRIORITY if (st == s_).any())
            sub = ix[st == status]
            rep = sub[np.argsort(mdt_all[sub], kind="quicksort")[-1]]  # as DataFrame.sort_values(...).iloc[-1]
        ok = status == "ok"
        crossing = [col[k][ix] for k in ("entry_side", "top_md", "entry_tvdss", "entry_x", "entry_y",
                                          "exit_side", "base_md", "exit_tvdss", "exit_x", "exit_y")]
        t_md, t_z, t_x, t_y = _first_crossing(*crossing, "top")
        b_md, b_z, b_x, b_y = _first_crossing(*crossing, "base")
        rows.append(
            {
                "well": col["well"][first],
                "zone": col["zone"][first],
                "zone_code": int(col["zone_code"][first]),
                # thickness-weighted midpoint of the runs: where this well "sees" the zone
                "x": float(np.dot(weights, col["x"][ix])),
                "y": float(np.dot(weights, col["y"][ix])),
                "top_md": t_md, "top_tvdss": t_z, "top_x": t_x, "top_y": t_y,
                "base_md": b_md, "base_tvdss": b_z, "base_x": b_x, "base_y": b_y,
                "entry_md": float(col["top_md"][first]),
                "exit_md": float(col["base_md"][last]),
                "md_thickness": float(wsum),
                "tvd_thickness": float(col["tvd_thickness"][rep]) if ok else np.nan,
                "n_runs": int(ix.size),
                # the well's data starts inside the zone / ends inside the zone
                "open_top": bool(col["open_top"][first]),
                "open_base": bool(col["open_base"][last]),
                "complete": ok,
                "thickness_status": status,
                "offset": float(col["offset"][rep]),
                "apparent_incl": float(col["apparent_incl"][rep]),
                "thickness_x": float(col["x"][rep]) if ok else np.nan,
                "thickness_y": float(col["y"][rep]) if ok else np.nan,
            }
        )
    return pd.DataFrame(rows, columns=GEOMETRY_COLUMNS)


def well_zone_table(
    project: Project,
    curves: Iterable[str] = (),
    flt: Filter | None = None,
    net: Iterable[Cutoff] | None = None,
    max_inclination: float = MAX_THICKNESS_INCLINATION,
) -> pd.DataFrame:
    """One row per (well, zone) penetrated, with zone geometry and curve statistics.

    Geometry (``GEOMETRY_COLUMNS``) describes the gross zone in the well and
    ignores cutoffs. It is built from the zone runs of
    :meth:`Project.zone_intervals`, which classify how the well crosses the
    zone (top to base, base to top, or partially):

    * ``tvd_thickness`` - the zone's vertical thickness, measured only where
      the well makes **one** full crossing (zone above -> zone below or back)
      with an apparent inclination (entry -> exit) of at most
      ``max_inclination`` degrees (default ``MAX_THICKNESS_INCLINATION`` =
      60); NaN otherwise. Vertical spans of laterals and re-entries are never
      summed. It is vertical thickness along the well path, not corrected for
      dip: the error is about ``offset x tan(dip)``.
    * ``complete`` - True when ``tvd_thickness`` exists. ``thickness_status``
      says why not: "ok", "open_top" / "open_base" (data start / end inside
      the zone, or an unknown neighbour), "partial" (entered and left through
      the same boundary - a lateral), "high_angle" (full crossing too
      oblique), "multiple_crossings" (several valid crossings - ambiguous).
      ``offset`` / ``apparent_incl`` are the horizontal entry-exit distance
      (m) and apparent inclination (deg) of the crossing used, else of the
      run that explains the status; ``thickness_x, thickness_y`` is the
      midpoint of the valid crossing (where a thickness value is posted).
    * ``top_md, top_tvdss, top_x, top_y`` - where the well first crosses the
      zone **top** (NaN if it never does); ``base_*`` likewise for the base.
      These are the top / base depth values and their map positions.
    * ``entry_md`` / ``exit_md`` - first entry into / last exit from the zone.
    * ``md_thickness`` - along-hole length inside the zone, summed over the
      ``n_runs`` runs (a length of hole, not a thickness of rock).
    * ``open_top`` / ``open_base`` - the well's data starts / ends inside the zone.
    * ``x, y`` - the md-thickness-weighted midpoint of the runs (where curve
      statistics are posted).

    For each curve ``c`` the columns ``c__mean, c__std, c__min, c__max, c__n,
    c__coverage`` are computed from the samples passing the *whole* filter
    (cutoffs, discrete codes, depth ranges, manual exclusions). Mean and std
    use the filter's sample weighting (along-hole length by default; vertical
    thickness or equal weights on request). ``coverage`` is the valid
    along-hole length as a fraction of ``md_thickness``.

    With ``net`` cutoffs (e.g. VSH <= 0.4 and PHIT >= 0.1) the table also has
    ``ntg`` (net / evaluated along-hole length, over the filtered samples where
    all net curves are valid), ``net_coverage`` (that evaluated length as a
    fraction of ``md_thickness``), ``net_md_thickness`` (net along-hole length)
    and ``net_tvd_thickness`` = ``ntg x tvd_thickness`` - the N/G applied to
    the valid gross thickness, so a filter or missing values change the N/G
    estimate but never shrink the net thickness by themselves - plus
    ``c__mean_net`` (mean over net samples).

    Rows follow project well order, then stratigraphic zone order.
    """
    flt = flt or Filter()
    curves = list(dict.fromkeys(curves))
    net = list(net or [])
    net_curves = list(dict.fromkeys(c.curve for c in net))
    table = _zone_geometry(project, flt, max_inclination)

    stat_cols = [stat_column(c, s) for c in curves for s in CURVE_STATS]
    net_cols = (["net_md_thickness", "net_tvd_thickness", "ntg", "net_coverage"]
                + [stat_column(c, "mean_net") for c in curves]) if net else []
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
            defined = eval_md > 0
            ntg = np.where(defined, net_md / eval_md, np.nan)
            table["net_md_thickness"] = np.where(defined, net_md, np.nan)
            table["ntg"] = ntg
            table["net_tvd_thickness"] = ntg * table["tvd_thickness"].to_numpy(dtype=float)
            table["net_coverage"] = np.where(md_thick > 0, eval_md / md_thick, np.nan)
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

    * ``"mean"`` / ``"mean_net"`` / ``"std"`` / ``"min"`` / ``"max"`` - statistic of ``curve`` in the zone,
      posted at the zone midpoint in the well
    * ``"thickness"`` - vertical thickness of the valid crossing (``tvd_thickness``),
      posted at the crossing's midpoint
    * ``"md_thickness"`` - along-hole length in the zone
    * ``"net_thickness"`` - N/G x valid vertical thickness, ``"ntg"`` - net-to-gross (need ``net``)
    * ``"top_depth"`` / ``"base_depth"`` - TVDSS where the well first crosses the zone top / base
      (positive down), posted at that crossing's x, y

    Thickness and top / base depth exist only where they were measured (see
    :func:`well_zone_table`): a lateral that never reaches the base, or crosses
    at a high angle, has no thickness whatever ``require_complete`` says. With
    ``require_complete`` (default) the length-type variables ``md_thickness``
    and ``ntg`` are also limited to wells with a valid thickness. Wells with
    no valid value are dropped.
    """
    flt = Filter(**{**(flt or Filter()).__dict__, "zones": [zone]})
    curve_stats = {"mean", "mean_net", "std", "min", "max"}
    if variable in curve_stats and not curve:
        raise ValueError(f"variable {variable!r} needs a curve")
    table = well_zone_table(project, [curve] if (curve and variable in curve_stats) else [], flt, net)
    out = table[["well", "x", "y", "complete"]].copy()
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
        position = {"thickness": "thickness", "net_thickness": "thickness", "top_depth": "top",
                    "base_depth": "base"}.get(variable)
        if position:
            out["x"] = table[f"{position}_x"]
            out["y"] = table[f"{position}_y"]
        elif require_complete:
            out = out[out["complete"].astype(bool)]
    out = out[np.isfinite(out["value"].to_numpy(dtype=float)) & np.isfinite(out["x"].to_numpy(dtype=float))]
    return out[["well", "x", "y", "value", "n", "complete"]].reset_index(drop=True)


def unzoned_stretches(project: Project, wells: Iterable[str] | None = None) -> list[dict]:
    """Per well, the logged stretches below its first zone that belong to no zone.

    Typical cause: a "<zone> Base" pick with no top below it (e.g. a lateral
    dipping out of the reservoir into an unnamed unit). Those samples drop out
    of every zone-filtered result, so they are reported. Unzoned rock above
    the first zone, and below the deepest zone of the project at TD, is
    normal and not listed.

    Returns ``[{well, metres, intervals: [{mdTop, mdBase, metres, below}]}]``
    for wells with any such stretch; ``below`` names the zone the stretch lies
    under when the zonation knows it (else None).
    """
    every = project.derived(("unzoned_stretches",), lambda: _unzoned_stretches(project))
    wanted = None if wells is None else set(wells)
    return [{**d, "intervals": [dict(i) for i in d["intervals"]]} for d in every if wanted is None or d["well"] in wanted]


def _unzoned_stretches(project: Project) -> list[dict]:
    names = [z.name for z in project.zones]
    store = project.sample_store()
    out = []
    for wn, well in project.wells.items():
        df = well.data
        if df.empty:
            continue
        zone = df["ZONE"].to_numpy()
        zoned = np.flatnonzero(zone != NO_ZONE)
        if zoned.size == 0:
            continue
        md = df["MD"].to_numpy(dtype=float)
        k = store.slot[wn]
        dmd = store.column("DMD")[store.offsets[k]:store.offsets[k + 1]]  # = sample_thickness(md), computed once
        rank = project.stratigraphic_rank(well)
        un = zone == NO_ZONE
        un[: zoned[0]] = False
        starts = np.flatnonzero(un & ~np.r_[False, un[:-1]])
        ends = np.flatnonzero(un & ~np.r_[un[1:], False]) + 1
        intervals = []
        for a, b in zip(starts, ends):
            r = float(rank[a])
            k = math.floor(r) if math.isfinite(r) else -1
            below = names[k] if math.isfinite(r) and r - k == 0.5 and 0 <= k < len(names) else None
            if b == zone.size and math.isfinite(r) and r > len(names) - 1:
                continue  # TD below the deepest zone of the project: normal, not a gap in the zonation
            intervals.append({"mdTop": float(md[a]), "mdBase": float(md[b - 1]), "metres": float(dmd[a:b].sum()),
                              "below": below})
        if intervals:
            out.append({"well": wn, "metres": float(sum(i["metres"] for i in intervals)), "intervals": intervals})
    return out
