"""Project and data-access endpoints: app info, opening projects/samples, the project
summary, per-well logs, trajectories, one curve along all wells, file import,
zonation switching, native dialogs and CSV export.

Wire shapes: frontend/src/lib/api/types.ts.
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from .. import __version__
from ..encoding import nd
from ..io import apply_zonation, import_files, load_project
from ..io.trajectory import simplification_levels
from ..model import GEOMETRY_CURVES, NO_ZONE, RESERVED_COLUMNS, Filter, Project, Well
from ..samples import get_sample, list_samples
from .core import ApiError, endpoint

DEFAULT_MAX_LOG_SAMPLES = 6000
DEFAULT_MAX_TRAJ_POINTS = 1500
DEFAULT_MAX_CURVE_POINTS = 2000
HIGH_ANGLE_DEG = 60.0  # filter_summary: weight share from hole steeper than this
DOMINANCE_WARNING = 0.5  # ... and the share above which the UI warns


# ===================================================================== helpers
def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _tops_info(well: Well, md_range: tuple[float, float] | None = None) -> list[dict]:
    out = []
    for t in sorted(well.tops, key=lambda t: t.md):
        if md_range and not (md_range[0] <= t.md <= md_range[1]):
            continue
        out.append({"name": t.name, "md": t.md, "tvdss": _num(t.tvdss), "x": _num(t.x), "y": _num(t.y)})
    return out


def _zone_curves(project: Project) -> list[str]:
    """Discrete zone logs read from files (family 'zone'): zonation sources, not log curves."""
    return [c for c, m in project.curves.items() if m.family == "zone"]


def _float_curves(project: Project, curves) -> bool:
    """Whether every well holds these curves as float64 (as loaders make them), so the sample
    store's columns (NaN where a well lacks one) give the same counts as the wells' frames."""
    held = project.__dict__.get("_columns")
    rest = [c for c in curves if held is None or c not in held.cols]
    return not rest or all(dt == np.float64 for w in project.wells.values()
                           for c, dt in w.data.dtypes.items() if c in set(rest))


def _wells_info(project: Project) -> list[dict]:
    """Summary of every well (see :func:`_well_info_now`); computed once per project state (well
    data, zonation), over the sample store's columns in one pass instead of well by well."""
    return project.derived(("wells_info",), lambda: _wells_info_now(project))


def _wells_info_now(project: Project) -> list[dict]:
    store = project.sample_store()
    hidden = set(_zone_curves(project))
    candidates: dict[str, None] = {}
    for w in project.wells.values():
        candidates.update(dict.fromkeys(c for c in w.data.columns if c not in RESERVED_COLUMNS and c not in GEOMETRY_CURVES))
    if not _float_curves(project, candidates) or not store.n:  # a curve that is not float64 (built in code): well by well
        return [_well_info_now(project, w) for w in project.wells.values()]
    starts = store.offsets[:-1]
    counts: dict[str, np.ndarray] = {}
    logged = np.zeros(store.n, dtype=bool)
    for c in candidates:
        ok = ~np.isnan(store.column(c))
        counts[c] = np.add.reduceat(ok, starts)
        if c not in hidden:
            logged |= ok
    n_logged = np.add.reduceat(logged, starts)
    md, tvd = store.column("MD"), store.column("TVDSS")
    md_min, md_max = np.fmin.reduceat(md, starts), np.fmax.reduceat(md, starts)
    with np.errstate(invalid="ignore"):
        tv_min, tv_max = np.fmin.reduceat(tvd, starts), np.fmax.reduceat(tvd, starts)
    zone = store.column("ZONE").astype(np.int64) + 1  # >= 0 (-1 = no zone)
    base = int(zone.max()) + 1 if zone.size else 1
    present: dict[int, set[int]] = {}
    for v in np.unique(store.well.astype(np.int64) * base + zone).tolist():
        present.setdefault(v // base, set()).add(v % base - 1)
    category = {n: i for i, n in enumerate(store.categories)}
    out = []
    for w in project.wells.values():
        k = store.slot.get(w.name)
        if k is None:
            out.append(_well_info_now(project, w))
            continue
        curves = [c for c in w.data.columns if c in counts and c not in hidden and counts[c][k] > 0]
        info = _well_info_now(project, w, summary={
            "mdMin": _num(md_min[k]), "mdMax": _num(md_max[k]), "tvdssMin": _num(tv_min[k]), "tvdssMax": _num(tv_max[k]),
            "nSamples": int(n_logged[k]) if curves else 0, "curves": curves,
            "curveSamples": {c: int(counts[c][k]) for c in curves},
            "zones": [z.name for z in project.zones if z.code in present.get(category[w.name], set())],
        })
        out.append(info)
    return out


def _well_info_now(project: Project, well: Well, summary: dict | None = None) -> dict:
    """Summary of one well; ``summary``: its sample counts and depth ranges, already computed."""
    df = well.data
    hidden = set(_zone_curves(project))
    curves = summary["curves"] if summary else [c for c in well.curve_names if c not in hidden]
    if summary:
        md_min, md_max, tv_min, tv_max = (summary[k] for k in ("mdMin", "mdMax", "tvdssMin", "tvdssMax"))
        n, zones = summary["nSamples"], summary["zones"]
    elif df.empty:
        md_min = md_max = tv_min = tv_max = None
        n = 0
        zones: list[str] = []
    else:
        md_min, md_max = _num(df["MD"].min()), _num(df["MD"].max())
        tv_min, tv_max = _num(df["TVDSS"].min()), _num(df["TVDSS"].max())
        n = int(df[curves].notna().any(axis=1).sum()) if curves else 0
        present = set(np.unique(df["ZONE"].to_numpy()).tolist())
        zones = [z.name for z in project.zones if z.code in present]
    traj = (project.meta.get("trajectories") or {}).get(well.name)
    meta = {k: str(v) for k, v in well.meta.items() if not k.startswith("_") and v is not None}
    return {
        "name": well.name, "x": _num(well.x), "y": _num(well.y), "kb": _num(well.kb),
        "mdMin": md_min, "mdMax": md_max, "tvdssMin": tv_min, "tvdssMax": tv_max,
        "nSamples": n, "curves": curves,
        "curveSamples": summary["curveSamples"] if summary else {c: int(df[c].notna().sum()) for c in curves},
        "zones": zones,
        "tops": _tops_info(well),
        "maxInclination": traj.max_inclination() if traj is not None else None,
        "meta": meta,
    }


def _curve_info(project: Project, name: str) -> dict:
    """Summary of one curve over all wells; the value statistics are computed once per project state."""
    meta = project.curves[name]
    stats = project.derived(("curve_values", name), lambda: _curve_values(project, name))
    return {
        "name": name, "family": meta.family, "unit": meta.unit, "kind": meta.kind,
        "scale": meta.scale, "displayMin": meta.display_min, "displayMax": meta.display_max,
        "description": meta.description,
        "codes": [{"code": int(k), "name": v} for k, v in sorted(meta.codes.items())],
        **stats,
    }


def _curve_values(project: Project, name: str) -> dict:
    store = project.sample_store()
    if store.n and _float_curves(project, [name]):
        col = store.column(name)  # the wells in project order, NaN where a well lacks the curve
        ok = np.isfinite(col)
        n_wells = int(np.count_nonzero(np.add.reduceat(ok, store.offsets[:-1])))
        allv = col[ok]
    else:
        vals = []
        n_wells = 0
        for w in project.wells.values():
            if name in w.data.columns:
                v = w.data[name].to_numpy(dtype=float)
                v = v[np.isfinite(v)]
                if v.size:
                    n_wells += 1
                    vals.append(v)
        allv = np.concatenate(vals) if vals else np.zeros(0)
    return {
        "nWells": n_wells, "nSamples": int(allv.size),
        "min": _num(allv.min()) if allv.size else None,
        "max": _num(allv.max()) if allv.size else None,
        "mean": _num(allv.mean()) if allv.size else None,
    }


def _primary_zone(project: Project) -> str | None:
    """See :func:`_primary_zone_now`; computed once per project state."""
    return project.derived(("primary_zone", tuple(project.meta.get("focusZones") or [])), lambda: _primary_zone_now(project))


def _primary_zone_now(project: Project) -> str | None:
    """The zone a view should open on: the focus zone (else any zone) holding the most
    valid porosity samples - the reservoir, rather than whatever happens to be shallowest.
    Falls back to the most logged samples of any curve, then to the first candidate."""
    candidates = list(project.meta.get("focusZones") or []) or [z.name for z in project.zones]
    candidates = [c for c in candidates if project.zone_by_name(c) is not None]
    if not candidates:
        return None
    hidden = set(_zone_curves(project))
    logs = [c for c, m in project.curves.items() if c not in hidden and m.family != "geometry" and m.kind == "continuous"]
    porosity = [c for c in logs if project.curves[c].family == "porosity"]
    codes = {project.zone_by_name(c).code: c for c in candidates}
    for curves in (porosity, logs):
        if not curves:
            continue
        counts = {name: 0 for name in candidates}
        store = project.sample_store()
        if _float_curves(project, curves):
            valid = np.zeros(store.n, dtype=bool)
            for c in curves:
                if store.has(c):
                    valid |= ~np.isnan(store.column(c))
            zone = store.column("ZONE")[valid]
            for code, name in codes.items():
                counts[name] += int(np.count_nonzero(zone == code))
        else:
            for w in project.wells.values():
                have = [c for c in curves if c in w.data.columns]
                if w.data.empty or not have:
                    continue
                valid = w.data[have].notna().any(axis=1).to_numpy()
                zone = w.data["ZONE"].to_numpy()
                for code, name in codes.items():
                    counts[name] += int((valid & (zone == code)).sum())
        best = max(candidates, key=lambda n: counts[n])
        if counts[best] > 0:
            return best
    return candidates[0]


SUMMARY_KEYS = ("wells_info", "curve_values", "primary_zone")


def summary_results(project: Project) -> list[tuple[tuple, Any]]:
    """The per-project results behind the project summary - (key, value) pairs of
    ``Project.derived`` - computed now. A columnar project folder stores them, so opening it
    answers the summary without reading the samples (``logatlas.io.columnar``)."""
    project_summary_dict(project)
    store = project.sample_store()
    with store._lock:
        return [(k, v) for k, v in store.derived.items() if k and k[0] in SUMMARY_KEYS]


def project_summary_dict(project: Project) -> dict:
    zone_wells = {z.code: 0 for z in project.zones}
    for w in project.wells.values():
        if w.data.empty:
            continue
        for code in np.unique(w.data["ZONE"].to_numpy()):
            if int(code) in zone_wells:
                zone_wells[int(code)] += 1
    b = project.bounds()
    grid = None
    if project.grid is not None:
        grid = project.grid.summary()
    return {
        "name": project.name,
        "path": project.path,
        "description": project.meta.get("description") or "",
        "attribution": project.meta.get("attribution") or "",
        "crs": project.meta.get("crs"),
        "wells": _wells_info(project),
        "curves": [_curve_info(project, c) for c in project.curves if c not in _zone_curves(project)],
        "zoneCurves": _zone_curves(project),
        "zones": [{"code": z.code, "name": z.name, "color": z.color, "nWells": zone_wells.get(z.code, 0)} for z in project.zones],
        "focusZones": list(project.meta.get("focusZones") or []),
        "primaryZone": _primary_zone(project),
        "zonation": project.meta.get("zonation"),
        "bounds": {k: _num(v) for k, v in b.items()},
        "polylines": [
            {"name": p["name"], "closed": bool(p["closed"]), "x": nd(p["x"], "f8"), "y": nd(p["y"], "f8")}
            for p in project.meta.get("polylines") or []
        ],
        "grid": grid,
        "gridDeclared": bool(project.meta.get("grid")),
        "warnings": list(project.meta.get("warnings") or []),
    }


def _require_well(project: Project, name: str) -> Well:
    w = project.wells.get(name)
    if w is None:
        raise ApiError(f"Well {name!r} is not in the project.")
    return w


def _minmax_decimate(n: int, max_samples: int) -> tuple[np.ndarray, np.ndarray] | None:
    """Bucket layout for min/max decimation: (first index, last index) per bucket, or None."""
    if max_samples is None or n <= max_samples or max_samples < 4:
        return None
    nb = max(1, max_samples // 2)
    size = int(math.ceil(n / nb))
    first = np.arange(0, n, size)
    last = np.minimum(first + size, n) - 1
    return first, last


def _bucket_minmax(v: np.ndarray, first: np.ndarray, last: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per bucket, the min and max of ``v`` in order of occurrence -> (value at row A, value at row B)."""
    n = v.size
    size = int(first[1] - first[0]) if first.size > 1 else n
    pad = first.size * size - n
    a = np.r_[v, np.full(pad, np.nan)].reshape(first.size, size)
    allnan = ~np.isfinite(a).any(axis=1)
    lo = np.where(np.isfinite(a), a, np.inf)
    hi = np.where(np.isfinite(a), a, -np.inf)
    imin, imax = lo.argmin(axis=1), hi.argmax(axis=1)
    vmin = lo[np.arange(first.size), imin]
    vmax = hi[np.arange(first.size), imax]
    first_is_min = imin <= imax
    va = np.where(first_is_min, vmin, vmax)
    vb = np.where(first_is_min, vmax, vmin)
    va[allnan] = np.nan
    vb[allnan] = np.nan
    return va, vb


# =================================================================== endpoints
@endpoint
def app_info(api):
    """Version, bundled samples, capabilities, startup request and the open project."""
    from ..grid import xtgeo_available

    return {
        "version": __version__,
        "samples": [{k: s[k] for k in ("id", "name", "description", "available", "hasGrid")} for s in list_samples()],
        "capabilities": {"grid": xtgeo_available(), "dialogs": api.window is not None},
        "startup": api.state.get("startup"),
        "project": project_summary_dict(api.project) if api.project is not None else None,
    }


@endpoint(mutates=True)
def open_sample(api, id: str):
    """Open a bundled sample project by id ('volve', 'drogon')."""
    s = get_sample(id)
    if s is None:
        raise ApiError(f"Unknown sample {id!r}.")
    if not s["available"]:
        raise ApiError(f"The {s['name']} sample files are not present at {s['path']}.")
    return _open(api, s["path"])


@endpoint(mutates=True)
def open_project(api, path: str):
    """Open a project folder (or the folder of a project.json)."""
    p = Path(path).expanduser()
    if p.is_file():
        p = p.parent
    if not p.is_dir():
        raise ApiError(f"Folder not found: {p}")
    return _open(api, str(p))


# Above this many samples the open project is closed before another one is read: two large
# fields side by side do not fit in memory (2,500 wells / 40 M samples hold about 7 GB). A
# failed open then leaves no project open; the error says so.
CLOSE_BEFORE_OPEN_SAMPLES = 5_000_000


def _open(api, path: str) -> dict:
    old = api.project
    closed = False
    if old is not None and sum(len(w.data) for w in old.wells.values()) > CLOSE_BEFORE_OPEN_SAMPLES:
        from .core import release_memory

        api.set_project(None)
        for key in [k for k in api.state if k != "startup"]:  # per-project sessions (modelling ...) hold it too
            del api.state[key]
        old = None
        release_memory()
        closed = True
    try:
        project = load_project(path)
    except (OSError, ValueError) as exc:
        note = ". The previous project was closed to make room." if closed else ""
        raise ApiError(f"Could not open {path}: {exc}{note}") from exc
    if not project.wells:
        raise ApiError(f"No wells found in {path}. " + " ".join(project.meta.get("warnings", [])[:5])
                       + (" The previous project was closed to make room." if closed else ""))
    api.set_project(project)
    return project_summary_dict(project)


@endpoint
def project_summary(api):
    """Everything the UI needs to know about the open project (no log arrays)."""
    return project_summary_dict(api.require_project())


@endpoint(cache=True)
def well_logs(api, well: str, curves: list | None = None, maxSamples: int | None = DEFAULT_MAX_LOG_SAMPLES,
              mdRange: list | None = None):
    """Curves of one well for log display.

    When the (MD-ranged) well has more than ``maxSamples`` rows it is decimated
    by buckets: each bucket becomes two rows at its first and last sample depth,
    continuous curves carry the bucket's min and max (in depth order) so spikes
    and thin beds survive; positions, ZONE and discrete curves keep actual
    sample values (never averaged).
    """
    project = api.require_project()
    w = _require_well(project, well)
    df = w.data
    if curves is None:
        hidden = set(_zone_curves(project))
        names = [c for c in w.curve_names if c not in hidden]
    else:
        names = [c for c in curves if c in df.columns and c not in RESERVED_COLUMNS]
    rng = (float(mdRange[0]), float(mdRange[1])) if mdRange and len(mdRange) == 2 else None
    if rng is not None and not df.empty:
        m = df["MD"].to_numpy()
        df = df.loc[(m >= rng[0]) & (m <= rng[1])]
    n = len(df)
    layout = _minmax_decimate(n, maxSamples) if n else None
    if layout is None:
        idx = np.arange(n)
        out_curves = {c: nd(df[c].to_numpy(dtype=float), "f4") for c in names}
    else:
        first, last = layout
        idx = np.column_stack([first, last]).ravel()
        out_curves = {}
        for c in names:
            v = df[c].to_numpy(dtype=float)
            meta = project.curves.get(c)
            if meta is not None and meta.kind == "discrete":
                out_curves[c] = nd(v[idx], "f4")
            else:
                va, vb = _bucket_minmax(v, first, last)
                out_curves[c] = nd(np.column_stack([va, vb]).ravel(), "f4")
    zi = project.zone_intervals(wells=[well])
    if rng is not None:
        zi = zi[(zi["base_md"] >= rng[0]) & (zi["top_md"] <= rng[1])]
    return {
        "well": well,
        "md": nd(df["MD"].to_numpy(dtype=float)[idx], "f4"),
        "tvdss": nd(df["TVDSS"].to_numpy(dtype=float)[idx], "f4"),
        "x": nd(df["X"].to_numpy(dtype=float)[idx], "f8"),
        "y": nd(df["Y"].to_numpy(dtype=float)[idx], "f8"),
        "zone": nd(df["ZONE"].to_numpy()[idx], "i2"),
        "curves": out_curves,
        "tops": _tops_info(w, rng),
        "zoneIntervals": [
            {"zone": r.zone, "run": int(r.run), "topMd": r.top_md, "baseMd": r.base_md,
             "topTvdss": r.top_tvdss, "baseTvdss": r.base_tvdss}
            for r in zi.itertuples()
        ],
        "decimated": layout is not None,
        "nTotal": n,
    }


@endpoint(cache=True)
def filter_summary(api, filter: dict | None = None):
    """How much log data passes ``filter``: logged samples (rows with at least one valid
    log value), wells and zones they fall in, and their along-hole length (sum of DMD, m).

    It also says who carries the statistical weight of those samples under the filter's
    ``weighting`` (the ``W`` column every statistic uses): ``highAngleShare`` = share from
    hole steeper than ``HIGH_ANGLE_DEG`` (60) degrees, ``topWell`` = the single heaviest
    well and its share. With the default along-hole weighting one lateral can carry most
    of the weight of a pooled statistic; the UI warns above ``DOMINANCE_WARNING`` (50 %)."""
    project = api.require_project()
    hidden = set(_zone_curves(project))
    # derived geometry curves exist in every well, so they do not make a sample "logged"
    curves = [c for c, m in project.curves.items() if c not in hidden and m.family != "geometry"]
    flt = Filter.from_dict(filter)
    extra = ["INCL"] if "INCL" in project.curves and "INCL" not in curves else []
    # the rows that pass, then the "logged" test (any valid log value) - from a per-row flag
    # computed once, unless curve-specific exclusions blank values for this filter
    store = project.sample_store()
    idx, values = store.select(list(dict.fromkeys(curves + extra + flt.extra_columns)), flt)
    if curves and idx.size:
        if flt.apply_exclusions and any(ex.curves for ex in project.exclusions):
            logged = np.zeros(idx.size, dtype=bool)
            for c in curves:
                logged |= ~np.isnan(values(c, idx))
        else:
            logged = project.derived(("logged", tuple(curves)), lambda: _logged_rows(store, curves))[idx]
        idx = idx[logged]
    else:
        idx = idx[:0]
    s = store.build(idx, extra, flt, values)
    zones = set(np.unique(s["ZONE"].to_numpy()).tolist()) - {NO_ZONE}
    w = s["W"].to_numpy(dtype=float)
    total = float(w.sum())
    high = top = None
    if total > 0:
        if "INCL" in s.columns:
            high = float(w[s["INCL"].to_numpy(dtype=float) > HIGH_ANGLE_DEG].sum() / total)
        by_well = s.groupby("WELL", observed=True)["W"].sum()
        top = {"well": str(by_well.idxmax()), "share": float(by_well.max() / total)}
    return {
        "nSamples": int(len(s)),
        "nWells": int(s["WELL"].nunique()),
        "nZones": len(zones),
        "loggedMetres": float(s["DMD"].sum()),
        "weighting": flt.weighting,
        "highAngleShare": high,
        "topWell": top,
        "highAngleDeg": HIGH_ANGLE_DEG,
        "dominanceWarning": DOMINANCE_WARNING,
    }


def _logged_rows(store, curves: list[str]) -> np.ndarray:
    """Per store row: has at least one of ``curves`` a value (well by well, no full columns)."""
    parts = []
    for f in store._frames:
        have = [c for c in curves if c in f.columns]
        parts.append(f[have].notna().any(axis=1).to_numpy() if have else np.zeros(len(f), dtype=bool))
    return np.concatenate(parts) if parts else np.zeros(0, dtype=bool)


def _well_path(project: Project, w: Well) -> tuple[np.ndarray, ...]:
    """MD, X, Y, TVDSS, ZONE along the whole hole: trajectory stations outside the
    data range (zone -1) joined to the data rows."""
    traj = (project.meta.get("trajectories") or {}).get(w.name)
    df = w.data
    md = df["MD"].to_numpy(dtype=float)
    parts = [(md, df["X"].to_numpy(dtype=float), df["Y"].to_numpy(dtype=float),
              df["TVDSS"].to_numpy(dtype=float), df["ZONE"].to_numpy().astype(np.int16))]
    if traj is not None and traj.md.size:
        lo = md[0] if md.size else np.inf
        hi = md[-1] if md.size else -np.inf
        above = traj.md < lo
        below = traj.md > hi
        mk = lambda s: (traj.md[s], traj.x[s], traj.y[s], traj.tvdss[s], np.full(int(s.sum()), NO_ZONE, np.int16))  # noqa: E731
        parts = [mk(above)] + parts + [mk(below)]
    return tuple(np.concatenate([p[i] for p in parts]) for i in range(5))


@endpoint(cache=True)
def trajectories(api, maxPointsPerWell: int | None = DEFAULT_MAX_TRAJ_POINTS):
    """Every well path from surface to TD for map / 3D display.

    Simplified by distance tolerance (Ramer-Douglas-Peucker, starting at 0.5 m
    and loosened until the point budget fits) so curvature is kept; the first
    and last point and both samples at every zone change are always kept.
    """
    project = api.require_project()
    out = []
    for w in project.wells.values():
        md, x, y, z, zone = _well_path(project, w)
        if md.size == 0:
            continue
        ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
        md, x, y, z, zone = md[ok], x[ok], y[ok], z[ok], zone[ok]
        change = np.r_[False, zone[1:] != zone[:-1]]
        keep = change | np.r_[change[1:], False]
        # RDP once; each tolerance of the search is then a threshold on the levels (same points)
        tol = 0.5
        level = simplification_levels(x, y, z, keep, floor=tol) if md.size > 2 else np.full(md.size, np.inf)
        idx = np.flatnonzero(level > tol)
        while maxPointsPerWell and idx.size > maxPointsPerWell and tol < 1e4:
            tol *= 2
            idx = np.flatnonzero(level > tol)
        if maxPointsPerWell and idx.size > maxPointsPerWell:
            idx = idx[np.unique(np.linspace(0, idx.size - 1, maxPointsPerWell).round().astype(int))]
        out.append({"name": w.name, "md": nd(md[idx], "f4"), "x": nd(x[idx], "f8"), "y": nd(y[idx], "f8"),
                    "tvdss": nd(z[idx], "f4"), "zone": nd(zone[idx], "i2")})
    return {"wells": out}


@endpoint(cache=True)
def wells_curve(api, curve: str, filter: dict | None = None, maxPointsPerWell: int | None = DEFAULT_MAX_CURVE_POINTS,
                maxPoints: int | None = None):
    """One curve sampled along every well path (samples passing ``filter``, curve not missing).

    Wells with more than ``maxPointsPerWell`` such samples are reduced to the
    min- and max-valued sample of each depth bucket (actual samples, so
    extremes survive). ``min``/``max`` are over all passing samples.
    ``maxPoints`` bounds the whole answer instead (a view's budget that scales with the
    screen, not the well count): the per-well budget becomes ``maxPoints / wells`` (at least
    100, never above ``maxPointsPerWell``). ``maxPointsPerWell`` in the answer is the budget
    applied, ``nReturned`` the points sent, ``n`` the passing samples.
    """
    project = api.require_project()
    if curve not in project.curves:
        raise ApiError(f"Curve {curve!r} is not in the project.")
    s = project.samples([curve], Filter.from_dict(filter), dropna="any")
    vals = s[curve].to_numpy(dtype=float)
    if maxPoints:
        n_wells = max(1, int(s["WELL"].nunique()))
        per = max(100, int(maxPoints) // n_wells)
        maxPointsPerWell = min(maxPointsPerWell, per) if maxPointsPerWell else per
    out = []
    for wn, g in s.groupby("WELL", observed=True, sort=False):
        v = g[curve].to_numpy(dtype=float)
        idx = np.arange(v.size)
        layout = _minmax_decimate(v.size, maxPointsPerWell) if maxPointsPerWell else None
        if layout is not None:
            first, last = layout
            size = int(first[1] - first[0]) if first.size > 1 else v.size
            pad = first.size * size - v.size
            a = np.r_[v, np.full(pad, np.nan)].reshape(first.size, size)
            imin = np.nanargmin(np.where(np.isfinite(a), a, np.inf), axis=1) + first
            imax = np.nanargmax(np.where(np.isfinite(a), a, -np.inf), axis=1) + first
            idx = np.unique(np.minimum(np.r_[imin, imax], v.size - 1))
        out.append({
            "name": str(wn), "md": nd(g["MD"].to_numpy(dtype=float)[idx], "f4"),
            "x": nd(g["X"].to_numpy(dtype=float)[idx], "f8"), "y": nd(g["Y"].to_numpy(dtype=float)[idx], "f8"),
            "tvdss": nd(g["TVDSS"].to_numpy(dtype=float)[idx], "f4"), "value": nd(v[idx], "f4"),
        })
    return {
        "curve": curve,
        "min": _num(vals.min()) if vals.size else None,
        "max": _num(vals.max()) if vals.size else None,
        "n": int(vals.size),
        "nReturned": int(sum(w["value"].array.size for w in out)),
        "maxPointsPerWell": maxPointsPerWell,
        "wells": out,
    }


def _dialog_constant(kind: str):
    import webview

    fd = getattr(webview, "FileDialog", None)
    if fd is not None:
        return {"folder": fd.FOLDER, "files": fd.OPEN, "save": fd.SAVE}[kind]
    return {"folder": webview.FOLDER_DIALOG, "files": webview.OPEN_DIALOG, "save": webview.SAVE_DIALOG}[kind]


@endpoint
def pick_path(api, kind: str = "files", title: str | None = None, fileTypes: list | None = None,
              defaultName: str | None = None):
    """Native folder / open-files / save dialog. ``{paths: []}`` when cancelled or when
    no desktop window exists (e.g. under the stdio test bridge)."""
    if kind not in ("folder", "files", "save"):
        raise ApiError("kind must be 'folder', 'files' or 'save'")
    if api.window is None:
        return {"paths": []}
    kwargs: dict[str, Any] = {"allow_multiple": kind == "files"}
    if fileTypes:
        kwargs["file_types"] = tuple(fileTypes)
    if kind == "save" and defaultName:
        kwargs["save_filename"] = defaultName
    result = api.window.create_file_dialog(_dialog_constant(kind), **kwargs)
    if not result:
        return {"paths": []}
    if isinstance(result, str):
        result = [result]
    return {"paths": [str(p) for p in result]}


@endpoint(mutates=True)
def import_data(api, paths: list, mode: str = "new"):
    """Build a project from arbitrary files (logs, picks, surveys...) classified by content.

    ``mode='extend'`` re-reads the open project's sources together with the new files.
    """
    if not paths:
        raise ApiError("No files selected.")
    if mode not in ("new", "extend"):
        raise ApiError("mode must be 'new' or 'extend'")
    base = api.project if mode == "extend" else None
    if mode == "extend" and base is None:
        raise ApiError("No project is open to extend.")
    try:
        project = import_files(paths, base=base)
    except (OSError, ValueError) as exc:
        raise ApiError(str(exc)) from exc
    if not project.wells:
        raise ApiError("No wells could be built from the selected files. " + " ".join(project.meta.get("warnings", [])[:5]))
    api.set_project(project)
    return project_summary_dict(project)


@endpoint(mutates=True)
def set_zonation(api, source: str, curve: str | None = None, exclude: list | None = None):
    """Re-derive zones from the picks (``source='tops'``) or a discrete zone log (``'curve'``)."""
    project = api.require_project()
    try:
        apply_zonation(project, source, curve, exclude or [])
    except ValueError as exc:
        raise ApiError(f"Cannot build zones: {exc}") from exc
    project.update_geometry_curves()
    api.invalidate()
    return project_summary_dict(project)


def _downloads_dir() -> Path:
    home = Path.home()
    for d in (home / "Downloads", home / "downloads", home):
        if d.is_dir():
            return d
    return home


def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w.\- ]+", "_", name).strip() or "export"
    return name if name.lower().endswith(".csv") else name + ".csv"


@endpoint
def export_csv(api, columns: list, rows: list, defaultName: str = "export.csv", path: str | None = None):
    """Write a table to CSV. Without ``path`` a save dialog is shown when available,
    otherwise the file goes to the user's Downloads (or home) folder under a unique name.
    Returns ``{path: null}`` when the dialog was cancelled."""
    if path is None:
        if api.window is not None:
            picked = pick_path(api, kind="save", defaultName=_safe_name(defaultName), fileTypes=["CSV files (*.csv)"])["paths"]
            if not picked:
                return {"path": None}
            target = Path(picked[0])
        else:
            d = _downloads_dir()
            base = _safe_name(defaultName)
            target = d / base
            i = 2
            while target.exists():
                target = d / f"{Path(base).stem} ({i}).csv"
                i += 1
    else:
        target = Path(path).expanduser()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh)
            wr.writerow(columns)
            for r in rows:
                wr.writerow(["" if v is None or (isinstance(v, float) and not math.isfinite(v)) else v for v in r])
    except OSError as exc:
        raise ApiError(f"Could not write {target}: {exc}") from exc
    return {"path": str(target)}


@endpoint
def export_file(api, defaultName: str, dataBase64: str, path: str | None = None, fileTypes: list | None = None):
    """Write binary content (a PNG snapshot, an archive...) chosen by the UI to disk.

    ``dataBase64`` is the file content, base64-encoded (a ``data:`` URL prefix is accepted).
    Without ``path`` a save dialog is shown when available, otherwise the file goes to the
    user's Downloads (or home) folder under a unique name. Browser downloads do not work
    inside the desktop webview, so every "save" in the UI comes through here or ``export_csv``.
    Returns ``{path: null}`` when the dialog was cancelled.
    """
    import base64
    import binascii

    name = re.sub(r"[^\w.\- ]+", "_", str(defaultName)).strip() or "export.bin"
    payload = dataBase64.split(",", 1)[1] if dataBase64.startswith("data:") and "," in dataBase64 else dataBase64
    try:
        content = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError("The file content is not valid base64.") from None
    if path is None:
        if api.window is not None:
            picked = pick_path(api, kind="save", defaultName=name, fileTypes=fileTypes)["paths"]
            if not picked:
                return {"path": None}
            target = Path(picked[0])
        else:
            d = _downloads_dir()
            target = d / name
            i = 2
            while target.exists():
                target = d / f"{Path(name).stem} ({i}){Path(name).suffix}"
                i += 1
    else:
        target = Path(path).expanduser()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    except OSError as exc:
        raise ApiError(f"Could not write {target}: {exc}") from exc
    return {"path": str(target), "bytes": len(content)}

