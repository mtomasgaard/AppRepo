"""Statistics endpoints: zone table, summary statistics, histograms, crossplots,
correlation matrix, vertical (in-zone) trends and depth trends.

Thin wrappers over ``analysis/zones.py``, ``analysis/stats.py`` and
``analysis/trends.py``: parse/validate params, build the :class:`Filter`, wrap
long arrays with ``nd()``. Wire types: ``frontend/src/lib/api/types.stats.ts``.
"""

from __future__ import annotations


from ..analysis import stats as st
from ..analysis import trends
from ..analysis.zones import CURVE_STATS, GEOMETRY_COLUMNS, stat_column, unzoned_stretches, well_zone_table
from ..encoding import nd
from ..model import MAX_THICKNESS_INCLINATION, Cutoff, Filter, Project
from .core import ApiError, endpoint

GEOMETRY_KEYS = {
    "well": "well", "zone": "zone", "zone_code": "zoneCode", "x": "x", "y": "y",
    "top_md": "topMd", "base_md": "baseMd", "top_tvdss": "topTvdss", "base_tvdss": "baseTvdss",
    "md_thickness": "mdThickness", "tvd_thickness": "tvdThickness", "n_runs": "nRuns",
    "open_top": "openTop", "open_base": "openBase", "complete": "complete",
    "top_x": "topX", "top_y": "topY", "base_x": "baseX", "base_y": "baseY",
    "entry_md": "entryMd", "exit_md": "exitMd", "thickness_status": "thicknessStatus",
    "offset": "offset", "apparent_incl": "apparentIncl", "thickness_x": "thicknessX", "thickness_y": "thicknessY",
    "net_md_thickness": "netMdThickness", "net_tvd_thickness": "netTvdThickness", "ntg": "ntg",
    "net_coverage": "netCoverage",
}
GEOMETRY_LABELS = {
    "well": ("Well", ""), "zone": ("Zone", ""), "zoneCode": ("Zone code", ""), "x": ("X", "m"), "y": ("Y", "m"),
    "topMd": ("Top MD", "m"), "baseMd": ("Base MD", "m"), "topTvdss": ("Top TVDSS", "m"),
    "baseTvdss": ("Base TVDSS", "m"), "mdThickness": ("Along-hole length", "m"),
    "tvdThickness": ("TVD thickness", "m"), "nRuns": ("Entries", ""), "openTop": ("Open top", ""),
    "openBase": ("Open base", ""), "complete": ("Thickness valid", ""),
    "topX": ("Top X", "m"), "topY": ("Top Y", "m"), "baseX": ("Base X", "m"), "baseY": ("Base Y", "m"),
    "entryMd": ("Entry MD", "m"), "exitMd": ("Exit MD", "m"), "thicknessStatus": ("Thickness status", ""),
    "offset": ("Entry-exit offset", "m"), "apparentIncl": ("Apparent inclination", "deg"),
    "thicknessX": ("Thickness X", "m"), "thicknessY": ("Thickness Y", "m"),
    "netMdThickness": ("Net along-hole length", "m"),
    "netTvdThickness": ("Net TVD thickness", "m"), "ntg": ("Net-to-gross", "fraction"),
    "netCoverage": ("Net evaluated fraction", "fraction"),
}
STAT_KEYS = {"mean": "mean", "std": "std", "min": "min", "max": "max", "n": "n", "coverage": "coverage",
             "mean_net": "meanNet"}
STAT_LABELS = {"mean": "mean", "std": "std", "min": "min", "max": "max", "n": "n", "coverage": "coverage",
               "meanNet": "net mean"}


# ------------------------------------------------------------------ helpers
def _filter(filter: dict | None) -> Filter:
    try:
        return Filter.from_dict(filter)
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(f"Invalid filter: {exc}") from exc


def _check_curves(project: Project, curves, what: str = "curve") -> list[str]:
    if isinstance(curves, str):
        curves = [curves]
    curves = list(dict.fromkeys(curves or []))
    unknown = [c for c in curves if c not in project.curves]
    if unknown:
        raise ApiError(f"Unknown {what}(s): {', '.join(unknown)}. Available: {', '.join(project.curves)}.")
    return curves


def _check_filter(project: Project, flt: Filter) -> None:
    unknown = [c for c in flt.extra_columns if c not in project.curves]
    if unknown:
        raise ApiError(f"Filter uses unknown curve(s): {', '.join(unknown)}.")


def _group_by(project: Project, group_by: str | None) -> str:
    group_by = group_by or "none"
    try:
        st.group_curve(project, group_by)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    return group_by


def _samples(project: Project, curves: list[str], flt: Filter, group_by: str):
    extra = st.group_curve(project, group_by)
    return project.samples(list(dict.fromkeys(curves + ([extra] if extra else []))), flt)


def _continuous(project: Project) -> list[str]:
    """Default curve set: the continuous logs (derived geometry curves only on request)."""
    return [c for c, m in project.curves.items() if not st.is_discrete(m) and m.family != "geometry"]


def _run(fn, *args, **kwargs):
    """Turn analysis-layer ValueError/KeyError (bad user input) into ApiError."""
    try:
        return fn(*args, **kwargs)
    except (ValueError, KeyError) as exc:
        raise ApiError(exc.args[0] if exc.args else str(exc)) from exc


def _curve_ref(project: Project, c: str) -> dict:
    m = project.curves[c]
    return {"name": c, "unit": m.unit, "family": m.family, "kind": m.kind, "log": st.is_log_curve(m)}


# ------------------------------------------------------------------ zone table
@endpoint(cache=True)
def zone_table(api, curves: list[str] | None = None, filter: dict | None = None, net: list[dict] | None = None):
    """One row per (well, zone): zone geometry plus thickness-weighted curve statistics.

    A thickness is given only where the well crosses the zone once, top to base (or back), at an
    apparent inclination of at most ``maxInclination``; ``thicknessStatus`` says why not otherwise.
    ``unzoned`` lists logged stretches below a well's first zone that belong to no zone."""
    project = api.require_project()
    flt = _filter(filter)
    _check_filter(project, flt)
    curves = _check_curves(project, curves) if curves is not None else _continuous(project)
    discrete = [c for c in curves if st.is_discrete(project.curves[c])]
    if discrete:
        raise ApiError(f"zone_table averages continuous curves only; drop {', '.join(discrete)}.")
    cuts = []
    for c in net or []:
        if not isinstance(c, dict) or not c.get("curve"):
            raise ApiError("net cutoffs must look like {curve, min?, max?}.")
        if c.get("min") is None and c.get("max") is None:
            continue
        cuts.append(Cutoff(c["curve"], c.get("min"), c.get("max")))
    _check_curves(project, [c.curve for c in cuts], "net cutoff curve")
    table = well_zone_table(project, curves, flt, cuts or None)

    has_net = bool(cuts)
    geo = GEOMETRY_COLUMNS + (["net_md_thickness", "net_tvd_thickness", "ntg", "net_coverage"] if has_net else [])
    stats = list(CURVE_STATS) + (["mean_net"] if has_net else [])
    records = []
    for row in table.to_dict(orient="records"):
        rec = {GEOMETRY_KEYS[k]: row[k] for k in geo}
        rec["zoneCode"] = int(rec["zoneCode"])
        rec["nRuns"] = int(rec["nRuns"])
        for k in ("openTop", "openBase", "complete"):
            rec[k] = bool(rec[k])
        rec["curves"] = {
            c: {STAT_KEYS[s]: (int(row[stat_column(c, s)]) if s == "n" else row[stat_column(c, s)]) for s in stats}
            for c in curves
        }
        records.append(rec)
    columns = [{"key": GEOMETRY_KEYS[k], "label": GEOMETRY_LABELS[GEOMETRY_KEYS[k]][0],
                "unit": GEOMETRY_LABELS[GEOMETRY_KEYS[k]][1], "group": "net" if k.startswith("net") or k == "ntg" else "geometry"}
               for k in geo]
    for c in curves:
        unit = project.curves[c].unit
        for s in stats:
            key = STAT_KEYS[s]
            columns.append({"key": f"curves.{c}.{key}", "label": f"{c} {STAT_LABELS[key]}",
                            "unit": "" if key == "n" else ("fraction" if key == "coverage" else unit),
                            "group": "curve", "curve": c, "stat": key})
    return {"rows": records, "columns": columns, "curves": [_curve_ref(project, c) for c in curves],
            "net": [{"curve": c.curve, "min": c.min, "max": c.max} for c in cuts], "n": len(records),
            "maxInclination": MAX_THICKNESS_INCLINATION, "unzoned": unzoned_stretches(project, flt.wells)}


# ------------------------------------------------------------------ statistics
@endpoint(cache=True)
def statistics(api, curves: list[str], filter: dict | None = None, groupBy: str = "none", weighted: bool = True):
    """Summary statistics (n, mean, std, percentiles, ...) per group and curve."""
    project = api.require_project()
    curves = _check_curves(project, curves)
    if not curves:
        raise ApiError("Choose at least one curve.")
    discrete = [c for c in curves if st.is_discrete(project.curves[c])]
    if discrete:
        raise ApiError(f"{', '.join(discrete)} is discrete; use the histogram for code proportions.")
    flt = _filter(filter)
    _check_filter(project, flt)
    group_by = _group_by(project, groupBy)
    s = _samples(project, curves, flt, group_by)
    res = _run(st.statistics, project, s, curves, group_by, bool(weighted))
    return {"curves": [_curve_ref(project, c) for c in curves], "groupBy": group_by,
            "groupCurve": st.group_curve(project, group_by), "weighted": bool(weighted), "nSamples": len(s), **res}


# ------------------------------------------------------------------- histogram
@endpoint(cache=True)
def histogram(api, curve: str, filter: dict | None = None, groupBy: str = "none", bins: int | None = None,
              range: list[float] | None = None, log: bool | None = None, weighted: bool = True):
    """Histogram + CDF + summary per group with shared bins; code proportions for discrete curves."""
    project = api.require_project()
    (curve,) = _check_curves(project, [curve])
    flt = _filter(filter)
    _check_filter(project, flt)
    group_by = _group_by(project, groupBy)
    if range is not None and (not isinstance(range, (list, tuple)) or len(range) != 2):
        raise ApiError("range must be [min, max].")
    s = _samples(project, [curve], flt, group_by)
    res = _run(st.histogram, project, s, curve, group_by, bins, tuple(range) if range else None, log, bool(weighted))
    if res["kind"] == "continuous":
        for block in [res["overall"], *res["groups"]]:
            block["cdf"] = {"x": nd(block["cdf"]["x"], "f4"), "f": nd(block["cdf"]["f"], "f4")}
    res["groupCurve"] = st.group_curve(project, group_by)
    return res


# ------------------------------------------------------------------- raincloud
@endpoint(cache=True)
def raincloud(api, curve: str, filter: dict | None = None, groupBy: str = "none", log: bool | None = None,
              weighted: bool = True, maxPoints: int = 500, range: list[float] | None = None):
    """Raincloud layers per group: kernel density (cloud), box statistics, and a reproducible
    subsample of raw values (rain). Continuous curves only."""
    project = api.require_project()
    (curve,) = _check_curves(project, [curve])
    flt = _filter(filter)
    _check_filter(project, flt)
    group_by = _group_by(project, groupBy)
    if range is not None and (not isinstance(range, (list, tuple)) or len(range) != 2):
        raise ApiError("range must be [min, max].")
    if not 1 <= int(maxPoints) <= 5000:
        raise ApiError("maxPoints must be between 1 and 5000.")
    s = _samples(project, [curve], flt, group_by)
    res = _run(st.raincloud, project, s, curve, group_by, log, bool(weighted), int(maxPoints),
               tuple(range) if range else None)
    res["grid"] = nd(res["grid"], "f4")
    for block in [res["overall"], *res["groups"]]:
        block["density"] = nd(block["density"], "f4") if block["density"] is not None else None
        pts = block["points"]
        block["points"] = {"value": nd(pts["value"], "f4"), "well": nd(pts["well"], "i2"),
                           "md": nd(pts["md"], "f4"), "jitter": nd(pts["jitter"], "f4")}
    res["groupCurve"] = st.group_curve(project, group_by)
    return res


# ------------------------------------------------------------------- crossplot
@endpoint(cache=True)
def crossplot(api, x: str, y: str, color: str | None = None, filter: dict | None = None, groupBy: str = "none",
              maxPoints: int = 8000, logX: bool | None = None, logY: bool | None = None, fit: str = "none",
              weighted: bool = True):
    """Scatter points (decimated for display), fits per group on all samples, correlations, density grid.

    An axis may also be ``"TVDSS"`` or ``"MD"`` (a depth plot: a curve against depth)."""
    project = api.require_project()
    _check_curves(project, [c for c in (x, y) if c not in st.DEPTH_AXES])
    if color and color not in ("zone", "well"):
        _check_curves(project, [color], "colour curve")
    flt = _filter(filter)
    _check_filter(project, flt)
    group_by = _group_by(project, groupBy)
    # depth axes are position columns every sample table already has
    curves = [c for c in (x, y) if c not in st.DEPTH_AXES] + ([color] if color and color not in ("zone", "well") else [])
    s = _samples(project, curves, flt, group_by)
    res = _run(st.crossplot, project, s, x, y, color, group_by, maxPoints, logX, logY, fit or "none", bool(weighted))
    p = res["points"]
    res["points"] = {
        "x": nd(p["x"], "f4"), "y": nd(p["y"], "f4"), "well": nd(p["well"], "i2"), "zone": nd(p["zone"], "i2"),
        "md": nd(p["md"], "f4"), "group": nd(p["group"], "i2"),
        "color": None if p["color"] is None else nd(p["color"], "f4"),
    }
    res["density"]["counts"] = nd(res["density"]["counts"], "f4")
    res["groupCurve"] = st.group_curve(project, group_by)
    return res


# ----------------------------------------------------------- correlation matrix
@endpoint(cache=True)
def correlation_matrix(api, curves: list[str], filter: dict | None = None, coefficient: str = "pearson",
                       log: list[str] | None = None, weighted: bool = True):
    """Pairwise-complete correlation matrix of continuous curves, curve order as given.

    ``coefficient`` is "pearson" or "spearman" (the param cannot be called ``method``:
    ``Api.invoke`` takes the method name as its own ``method`` argument)."""
    project = api.require_project()
    curves = _check_curves(project, curves)
    if len(curves) < 2:
        raise ApiError("Choose at least two curves.")
    discrete = [c for c in curves if st.is_discrete(project.curves[c])]
    if discrete:
        raise ApiError(f"Correlation needs continuous curves; drop {', '.join(discrete)}.")
    log = _check_curves(project, log or [])
    flt = _filter(filter)
    _check_filter(project, flt)
    s = project.samples(curves, flt)
    res = _run(st.correlation_matrix, s, curves, coefficient, log, bool(weighted))
    res["nSamples"] = len(s)
    return res


# -------------------------------------------------------------- vertical trend
@endpoint(cache=True)
def vertical_trend(api, curve: str, zone: str, filter: dict | None = None, nLayers: int = 20,
                   reference: str = "proportional", layerThickness: float | None = None, weighted: bool = True):
    """Per-layer profile (or facies proportions) of a curve inside one zone."""
    project = api.require_project()
    (curve,) = _check_curves(project, [curve])
    flt = _filter(filter)
    _check_filter(project, flt)
    res = _run(trends.vertical_trend, project, curve, zone, flt, nLayers, reference, layerThickness, bool(weighted))
    if res["kind"] == "discrete":
        res["proportions"] = nd(res["proportions"], "f4")
    res["perWell"] = nd(res["perWell"], "f4")
    return res


# ----------------------------------------------------------------- depth trend
@endpoint(cache=True)
def depth_trend(api, curve: str, filter: dict | None = None, binSize: float | None = None, fit: str = "auto",
                weighted: bool = True, maxPoints: int = 5000):
    """Curve vs TVDSS: binned stats, per-well means, linear/exponential fits and a decimated scatter."""
    project = api.require_project()
    (curve,) = _check_curves(project, [curve])
    flt = _filter(filter)
    _check_filter(project, flt)
    res = _run(trends.depth_trend, project, curve, flt, binSize, fit, bool(weighted), maxPoints)
    sc = res["scatter"]
    res["scatter"] = {"tvdss": nd(sc["tvdss"], "f4"), "value": nd(sc["value"], "f4"), "well": nd(sc["well"], "i2")}
    return res
