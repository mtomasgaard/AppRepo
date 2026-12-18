"""DataFrames in: build a :class:`~logatlas.model.Project` from tables already in memory.

The tables go through the same assembly as files (`logatlas.io.project.assemble_project`):
the same curve names (`families.py`), unit conversions, trajectories, zonation and
warnings. A long log table sorted by (well, MD) becomes the project's one copy of the
samples without a further copy (`logatlas.model.consolidate`).

pandas DataFrames are the native input; Polars frames, PyArrow tables and anything that
speaks the Arrow C stream or the dataframe interchange protocol are converted to pandas
on the way in (pyarrow is needed for those, Polars itself never is).
"""

from __future__ import annotations

import logging
import math
import warnings as _warnings
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

from .io.csvlogs import orient_tvdss
from .io.project import Sources, _resolve_grid, assemble_project
from .io.raw import RawCurve, RawWell
from .io.surveys import read_trajectory_table
from .io.tables import NULL_VALUES, find_column, norm
from .io.tops import TOPS_COLUMNS, read_tops, read_wellheads
from .model import Project

log = logging.getLogger(__name__)

FT = 0.3048
ZONE_NAMES = {"ZONE", "ZONES", "ZONELOG", "ZONENAME", "ZONATION"}
ROLE_NAMES = {"well": "WELL", "md": "MD", "x": "X", "y": "Y", "tvdss": "TVDSS", "tvd": "TVD", "zone": "ZONE",
              "inc": "INC", "azi": "AZI", "kb": "KB", "pick": "PICK"}


def from_frames(
    logs: Any,
    wells: Any = None,
    trajectories: Any = None,
    tops: Any = None,
    *,
    columns: Mapping[str, str] | None = None,
    units: Mapping[str, str] | None = None,
    nulls: Iterable[float] = (),
    codes: Mapping[str, Mapping[int, str]] | None = None,
    discrete: Iterable[str] = (),
    zonation: Mapping[str, Any] | None = None,
    focus_zones: Iterable[str] = (),
    zone_colors: Mapping[str, str] | None = None,
    polylines: Any = None,
    grid: Mapping[str, Any] | None = None,
    aliases: Mapping[str, Iterable[str]] | None = None,
    curves: Mapping[str, Mapping[str, Any]] | None = None,
    name: str = "DataFrames",
    description: str = "",
    crs: str | None = None,
) -> Project:
    """A project from DataFrames (pandas; Polars and PyArrow tables are accepted too).

    ``logs``: one row per log sample - a long table with a well column, or ``{well: frame}``.
    Recognised columns (any case, see ``io/tables.py``): well (WELL, WELLNAME, UWI ...),
    MD (MD, DEPTH, DEPT ...), X / Y (X, EASTING ...), TVDSS (positive down, metres below
    sea level) or TVD (below the depth reference, needs the KB), and a zone column (ZONE,
    ZONELOG: names or integer codes). Every other numeric column is a curve, named through
    the alias table (GR, PHIT, RHOB ...). Rows may come in any order; they are sorted by
    (well, MD). Wells keep their order of first appearance and their names exactly as given.

    ``wells``: well, x, y, kb (KB elevation above sea level). ``trajectories``: per well either
    positions (md, x, y, tvdss | tvd) or a deviation survey (md, inc, azi) - a long table with
    a well column or ``{well: frame}``. ``tops``: well, pick name, md (tvdss, x, y optional).
    Without X / Y / TVDSS in the logs the positions come from the trajectories, else the picks'
    coordinates, else a vertical hole below the wellhead (with a warning).

    ``columns``: renames, ``{"frame column": "MD" | "well" | "zone" | curve name}``, applied
    to every table. ``units``: lengths are metres unless ``{"depth": "ft"}`` (MD, TVD(SS), KB,
    pick and survey depths) and ``{"xy": "ft"}``; per-curve units (``{"PHIT": "%", "RHOB":
    "kg/m3"}``) are converted as for files. ``nulls``: values read as missing in addition to
    -999.25, -999, -9999, -99999. ``codes``: labels of discrete curves ``{"FACIES": {0: "Shale",
    1: "Sand"}}``; text columns named there or in ``discrete`` are turned into codes.
    ``zonation``: ``{"source": "tops" | "curve", "curve": ..., "exclude": [...]}`` as in
    ``project.json`` (default: the picks, else the zone column); zone names given as text are
    ordered by their median depth. ``focus_zones``, ``zone_colors``, ``aliases``, ``curves``
    (metadata overrides), ``grid`` (``{"geometry": path, "properties": [...]}``, the files stay
    files) and ``polylines`` (``[{"name", "x", "y", "closed"}]`` or a table x, y, name) are as in
    ``project.json``.

    What could not be used is never dropped silently: each problem becomes a line in
    ``project.meta["warnings"]`` (what is wrong and what to change), shown in the app as for
    files. Values are float64; the frames passed in are not modified.
    """
    columns = dict(columns or {})
    units = {str(k).lower() if str(k).lower() in ("depth", "xy") else str(k).upper(): v for k, v in (units or {}).items()}
    depth_f = _length_factor(units.get("depth"), "depth")
    xy_f = _length_factor(units.get("xy"), "xy")
    null_values = tuple(NULL_VALUES) + tuple(float(v) for v in nulls)
    codes = {str(k).upper(): {int(c): str(lb) for c, lb in v.items()} for k, v in (codes or {}).items()}
    discrete = {str(c).upper() for c in discrete}
    warnings: list[str] = []

    keep: list = []
    raws = _log_wells(logs, columns, units, depth_f, xy_f, null_values, codes, discrete, warnings, keep)
    picks = _tops(tops, columns, depth_f, xy_f, warnings)
    heads = _heads(wells, columns, depth_f, xy_f, warnings)
    trajs = _trajectories(trajectories, columns, depth_f, xy_f, warnings)
    lines = _polylines(polylines, xy_f, warnings)
    manifest: dict[str, Any] = {"name": name, "description": description, "crs": crs}
    for key, value in (("aliases", aliases), ("curves", curves), ("zonation", dict(zonation) if zonation else None),
                       ("focusZones", list(focus_zones)), ("zoneColors", dict(zone_colors or {})), ("grid", grid)):
        if value:
            manifest[key] = value
    grid_spec = _resolve_grid(Path.cwd(), manifest, warnings) if grid else None
    project = assemble_project(
        raws, picks, heads, trajs, manifest=manifest, warnings=warnings, name=name, path=None,
        polylines=lines, grid=grid_spec, sources=Sources(root=None, manifest=manifest),
        shared=keep,
    )
    if warnings:
        shown = "\n  ".join(warnings[:8]) + (f"\n  ... {len(warnings) - 8} more" if len(warnings) > 8 else "")
        _warnings.warn(f"{len(warnings)} load warning(s), all in project.meta['warnings']:\n  {shown}", stacklevel=2)
    return project


# ------------------------------------------------------------------ tables in
def to_pandas(obj: Any, what: str, categorical_strings: bool = False) -> pd.DataFrame:
    """``obj`` as a pandas DataFrame: pandas as is; PyArrow tables, Polars frames and anything
    speaking the Arrow C stream or the dataframe interchange protocol converted."""
    if isinstance(obj, pd.DataFrame):
        return obj
    if hasattr(obj, "collect") and not hasattr(obj, "__arrow_c_stream__"):
        raise TypeError(f"{what}: a lazy frame - call .collect() first")
    try:
        if hasattr(obj, "__arrow_c_stream__") or type(obj).__module__.startswith("pyarrow"):
            import pyarrow as pa

            table = obj if isinstance(obj, pa.Table) else pa.table(obj)
            return table.to_pandas(strings_to_categorical=categorical_strings)
        if hasattr(obj, "to_pandas"):
            return obj.to_pandas()
        if hasattr(obj, "__dataframe__"):
            return pd.api.interchange.from_dataframe(obj)
    except ImportError as exc:
        raise TypeError(f"{what}: reading a {type(obj).__name__} needs pyarrow ({exc})") from exc
    raise TypeError(f"{what}: expected a DataFrame (pandas, Polars or PyArrow), got {type(obj).__name__}")


def _table(obj: Any, what: str, columns: dict[str, str], categorical_strings: bool = False) -> pd.DataFrame | None:
    """One table from a frame or ``{well: frame}`` (the key becomes the WELL column), renamed."""
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        parts = []
        for well, frame in obj.items():
            df = _renamed(to_pandas(frame, f"{what}[{well!r}]", categorical_strings), columns)
            well_col = find_column(df.columns, "well")
            df = df.drop(columns=[well_col]) if well_col is not None else df
            parts.append(df.assign(WELL=str(well)) if len(df) else df.assign(WELL=pd.Series(dtype=object)))
        if not parts:
            return None
        df = pd.concat(parts, ignore_index=True)
        return df[["WELL", *[c for c in df.columns if c != "WELL"]]]
    return _renamed(to_pandas(obj, what, categorical_strings), columns)


def _renamed(df: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    if not columns:
        return df
    mapping = {src: ROLE_NAMES.get(str(dst).lower(), dst) for src, dst in columns.items() if src in df.columns}
    return df.rename(columns=mapping) if mapping else df


def _length_factor(unit: str | None, what: str) -> float:
    if unit is None or str(unit).strip().lower() in ("m", "metre", "metres", "meter", "meters"):
        return 1.0
    if str(unit).strip().lower() in ("ft", "feet", "foot", "f", "usft"):
        return FT
    raise ValueError(f"units[{what!r}] = {unit!r}: use 'm' or 'ft'")


def _numeric(s: pd.Series, what: str, warnings: list[str]) -> np.ndarray | None:
    """Float64 values of a column (nullable, Arrow-backed, integer or text numbers); None for text."""
    dtype = s.dtype
    if dtype == np.float64:
        return s.to_numpy()  # a view (read-only): callers copy before changing anything
    if pd.api.types.is_bool_dtype(dtype):
        return s.to_numpy(dtype=np.float64, na_value=np.nan)
    if pd.api.types.is_numeric_dtype(dtype) and not isinstance(dtype, pd.CategoricalDtype):
        return s.to_numpy(dtype=np.float64, na_value=np.nan)
    if isinstance(dtype, pd.CategoricalDtype) and pd.api.types.is_numeric_dtype(dtype.categories.dtype):
        return s.astype(dtype.categories.dtype).to_numpy(dtype=np.float64, na_value=np.nan)
    num = pd.to_numeric(s, errors="coerce")
    given = s.notna() & s.astype(str).str.strip().ne("")
    bad = int((given & num.isna()).sum())
    n_given = int(given.sum())
    if n_given and bad > 0.1 * n_given:
        return None
    if bad:
        warnings.append(f"{what}: {bad} values are not numbers; read as missing")
    return num.to_numpy(dtype=np.float64, na_value=np.nan)


def _blank_nulls(v: np.ndarray, null_values: tuple, counts: dict[str, int], name: str) -> np.ndarray:
    """``v`` with null markers as NaN (a copy if ``v`` is read-only and has any)."""
    hit = v == null_values[0]
    for x in null_values[1:]:
        hit |= v == x
    k = int(np.count_nonzero(hit))
    if k:
        if not v.flags.writeable:
            v = v.copy()
        v[hit] = np.nan
        counts[name] = counts.get(name, 0) + k
    return v


def _labels_to_codes(s: pd.Series, given: Mapping[int, str] | None, order_by: np.ndarray | None,
                     what: str, warnings: list[str]) -> tuple[np.ndarray, dict[int, str]]:
    """Codes (float, NaN missing) and code -> label of a text (or categorical) discrete column.

    With ``given`` labels the codes come from it (labels not in it are warned about and
    missing); else labels are numbered in the order of ``order_by``'s median per label
    (depth: shallowest first - the stratigraphic order of zones) or alphabetically.
    """
    cats, uniques = pd.factorize(s, sort=False, use_na_sentinel=True)
    labels = [str(u).strip() for u in uniques]
    if given:
        by_label = {lb: c for c, lb in given.items()}
        missing = [lb for lb in labels if lb not in by_label]
        if missing:
            warnings.append(f"{what}: labels {missing[:5]} are not in the codes given; read as missing - add them")
        table = np.array([by_label.get(lb, np.nan) for lb in labels] + [np.nan], dtype=float)
        return table[cats], dict(given)
    if order_by is not None and len(labels):
        med = pd.Series(order_by).groupby(cats).median()
        rank = sorted(range(len(labels)), key=lambda i: (med.get(i, math.inf), labels[i]))
    else:
        rank = sorted(range(len(labels)), key=lambda i: labels[i])
    code_of = {i: k for k, i in enumerate(rank)}
    table = np.array([code_of[i] for i in range(len(labels))] + [np.nan], dtype=float)
    return table[cats], {code_of[i]: labels[i] for i in range(len(labels))}


def _log_wells(logs, columns, units, depth_f, xy_f, null_values, codes, discrete, warnings,
               keep: list) -> list[RawWell]:
    """The log samples as one RawWell per well, whose arrays are views of one sorted copy (or of
    the caller's columns themselves, whose Series are added to ``keep``)."""
    df = _table(logs, "logs", columns, categorical_strings=True)
    if df is None or not len(df):
        warnings.append("logs: no rows")
        return []
    well_col = find_column(df.columns, "well")
    md_col = find_column(df.columns, "md")
    if well_col is None:
        raise ValueError(f"logs: no well column (WELL, WELLNAME, UWI ...) among {list(df.columns)[:12]} - "
                         "add one, map it with columns={'<name>': 'well'} or pass {well: frame}")
    if md_col is None:
        raise ValueError(f"logs: no measured-depth column (MD, DEPTH, DEPT ...) among {list(df.columns)[:12]} - "
                         "map it with columns={'<name>': 'MD'}")
    used = {well_col, md_col}
    x_col, y_col = find_column(df.columns, "x", used), find_column(df.columns, "y", used)
    tvdss_col = find_column(df.columns, "tvdss", used)
    tvd_col = find_column(df.columns, "tvd", used | {tvdss_col})
    zone_col = next((c for c in df.columns if norm(c) in ZONE_NAMES and c not in used), None)
    pos_cols = {c for c in (x_col, y_col, tvdss_col, tvd_col) if c}

    # ---- well and depth: the sort order
    wcodes, wuniques = pd.factorize(df[well_col], sort=False, use_na_sentinel=True)
    md_series = df[md_col]
    md = _numeric(md_series, f"logs {md_col}", warnings)
    if md is None:
        raise ValueError(f"logs: the MD column {md_col!r} holds text, not depths")
    md = _blank_nulls(md * depth_f if depth_f != 1.0 else md, null_values, {}, "MD")
    ok = (wcodes >= 0) & np.isfinite(md)
    if not ok.all():
        nw, nm = int((wcodes < 0).sum()), int(((wcodes >= 0) & ~np.isfinite(md)).sum())
        warnings.append(f"logs: {int((~ok).sum())} rows without a well name ({nw}) or a depth ({nm}) not used - "
                        "fill in the well and MD of every row")
    rows = np.flatnonzero(ok)
    key_w, key_md = wcodes[rows], md[rows]
    if np.all(np.diff(key_w) >= 0) and np.all((np.diff(key_md) >= 0) | (np.diff(key_w) > 0)):
        order = rows
    else:
        order = rows[np.lexsort((key_md, key_w))]
    identity = order.size == len(df) and bool(order[0] == 0 and order[-1] == len(df) - 1) and \
        bool(np.all(np.diff(order) == 1))
    sw, smd = wcodes[order], (md if identity else md[order])
    dup = np.r_[False, (sw[1:] == sw[:-1]) & (smd[1:] == smd[:-1])]
    if dup.any():
        names = [str(wuniques[i]) for i in np.unique(sw[dup])]
        warnings.append(f"logs: {int(dup.sum())} rows repeat the depth of the row before in {len(names)} well(s) "
                        f"({', '.join(names[:5])}{' ...' if len(names) > 5 else ''}); the first row of each depth was "
                        "kept - give one row per (well, MD)")
        order, sw, smd = order[~dup], sw[~dup], smd[~dup]
    if dup.any():
        identity = False
    if identity and not md.flags.writeable:
        keep.append(md_series)  # the caller's column, used as it is (see below)
    del md, wcodes
    counts = np.bincount(sw, minlength=len(wuniques))
    wells_in = [i for i in range(len(wuniques)) if counts[i]]  # appearance order (codes are)
    offsets = np.r_[0, np.cumsum(counts[wells_in])].astype(np.int64)
    smd.flags.writeable = False

    # ---- every other column: gathered once into sorted order (the project's copy of it)
    null_counts: dict[str, int] = {}
    gathered: dict[str, np.ndarray] = {}
    curve_codes: dict[str, dict[int, str]] = {}
    curve_units: dict[str, str] = {}
    tvd_for_order = None
    for c in df.columns:
        if c in used:
            continue
        up = str(c).strip().upper()
        s = df[c]
        if c == zone_col and not pd.api.types.is_numeric_dtype(s.dtype) or (
                c != zone_col and (up in codes or up in discrete) and not pd.api.types.is_numeric_dtype(s.dtype)):
            if tvd_for_order is None:
                z = tvdss_col or tvd_col
                tvd_for_order = (_numeric(df[z], "logs", []) if z else None)
                tvd_for_order = tvd_for_order[order] if tvd_for_order is not None else smd
            vals, table = _labels_to_codes(s.iloc[order],
                                           codes.get(up) or (codes.get("ZONELOG") if c == zone_col else None),
                                           tvd_for_order, f"logs {c}", warnings)
            gathered[c] = vals
            curve_codes[c] = table
            continue
        v = _numeric(s, f"logs {c}", warnings)
        if v is None:
            warnings.append(f"logs: column {c!r} holds text; not used - list it in discrete=[...] or give its "
                            "codes=... to read it as a discrete curve, or drop it")
            continue
        f = (xy_f if c in (x_col, y_col) else depth_f) if c in pos_cols else 1.0
        g = v if identity else v[order]
        del v
        g = _blank_nulls(g * f if f != 1.0 else g, null_values, null_counts, str(c))
        if identity and not g.flags.writeable:
            # already in (well, MD) order, float64 and clean: the caller's column itself becomes the
            # project's copy, without a copy. Holding the Series keeps pandas' copy-on-write on it:
            # a later edit of the caller's frame copies there, never changes these values.
            keep.append(s)
        gathered[c] = g
        if up in codes:
            curve_codes[c] = codes[up]
        elif up in discrete or c == zone_col:
            vals = np.unique(g[np.isfinite(g)])
            curve_codes[c] = {int(x): str(int(x)) for x in vals if float(x).is_integer()}
        if up in units:
            curve_units[c] = units[up]
    if null_counts:
        listed = ", ".join(list(null_counts)[:8]) + (" ..." if len(null_counts) > 8 else "")
        warnings.append(f"logs: {sum(null_counts.values())} values equal to a null marker "
                        f"({', '.join(f'{v:g}' for v in dict.fromkeys(null_values))}) read as missing in {listed}")
    for g in gathered.values():
        g.flags.writeable = False

    # ---- one RawWell per well: views of the sorted arrays
    curve_cols = [c for c in gathered if c not in pos_cols]
    starts = offsets[:-1]
    present = {c: np.logical_or.reduceat(np.isfinite(gathered[c]), starts) if len(starts) else np.zeros(0, bool)
               for c in curve_cols}
    sizes = np.diff(offsets)
    for c in curve_cols:  # reduceat gives the first element of an empty segment: no empty wells here
        present[c] &= sizes > 0
    raws: list[RawWell] = []
    flipped: list[str] = []
    for k, i in enumerate(wells_in):
        a, b = int(offsets[k]), int(offsets[k + 1])
        name = str(wuniques[i])
        curves = {c: RawCurve(gathered[c][a:b], curve_units.get(c, ""), "", curve_codes.get(c))
                  for c in curve_cols if present[c][k]}
        rw = RawWell(name=name, md=smd[a:b], curves=curves, source="DataFrame logs")
        if x_col and y_col and (tvdss_col or tvd_col):
            px, py = gathered[x_col][a:b], gathered[y_col][a:b]
            if np.isfinite(px).any() and np.isfinite(py).any():
                rw.pos_x, rw.pos_y = px, py
                if tvdss_col:
                    z = gathered[tvdss_col][a:b]
                    oz = orient_tvdss(rw.md, z)
                    if oz is not z:
                        flipped.append(name)
                    rw.pos_tvdss = oz
                else:
                    rw.pos_tvdss = gathered[tvd_col][a:b]
                    rw.pos_is_tvd = True
        raws.append(rw)
    if flipped:
        warnings.append(f"logs: TVDSS decreases with MD in {len(flipped)} well(s) ({', '.join(flipped[:5])}"
                        f"{' ...' if len(flipped) > 5 else ''}): read as elevation (negative down) and flipped - "
                        "give TVDSS positive down, in metres below sea level")
    if (x_col is None) != (y_col is None):
        warnings.append(f"logs: only one of X / Y found ({x_col or y_col}); positions come from the trajectories")
    return raws


def _scale(df: pd.DataFrame, roles: Iterable[str], factor: float) -> pd.DataFrame:
    """Numeric columns of ``roles`` multiplied by ``factor`` (a copy; the caller's frame is kept)."""
    if factor == 1.0:
        return df
    df = df.copy()
    for role in roles:
        c = find_column(df.columns, role)
        if c is not None:
            df[c] = pd.to_numeric(df[c], errors="coerce") * factor
    return df


def _tops(tops, columns, depth_f, xy_f, warnings) -> pd.DataFrame:
    df = _table(tops, "tops", columns)
    if df is None or not len(df):
        return pd.DataFrame(columns=TOPS_COLUMNS)
    df = _scale(_scale(df, ("md", "tvdss", "tvd"), depth_f), ("x", "y"), xy_f)
    try:
        out = read_tops(Path("tops"), df)
    except ValueError as exc:
        warnings.append(f"{exc}; picks not used")
        return pd.DataFrame(columns=TOPS_COLUMNS)
    if len(out) < len(df):
        warnings.append(f"tops: {len(df) - len(out)} rows without a well, pick name or MD not used")
    return out


def _heads(wells, columns, depth_f, xy_f, warnings) -> list[dict]:
    df = _table(wells, "wells", columns)
    if df is None or not len(df):
        return []
    df = _scale(_scale(df, ("kb",), depth_f), ("x", "y"), xy_f)
    try:
        heads = read_wellheads(Path("wells"), df)
    except ValueError as exc:
        warnings.append(f"{exc}; well headers not used")
        return []
    return [{"name": str(r.well), "x": r.x, "y": r.y, "kb": r.kb} for r in heads.itertuples()]


def _trajectories(trajectories, columns, depth_f, xy_f, warnings) -> list:
    df = _table(trajectories, "trajectories", columns)
    if df is None or not len(df):
        return []
    if find_column(df.columns, "well", {find_column(df.columns, "md")}) is None:
        warnings.append("trajectories: no well column - add one or pass {well: frame}; not used")
        return []
    df = _scale(_scale(df, ("md", "tvdss", "tvd"), depth_f), ("x", "y"), xy_f)
    try:
        return read_trajectory_table(Path("trajectories"), df)
    except ValueError as exc:
        warnings.append(f"{exc}; not used")
        return []


def _polylines(polylines, xy_f, warnings) -> list[dict]:
    if polylines is None:
        return []
    if isinstance(polylines, (list, tuple)):
        out = []
        for i, p in enumerate(polylines):
            x, y = np.asarray(p["x"], dtype=float) * xy_f, np.asarray(p["y"], dtype=float) * xy_f
            closed = p.get("closed")
            out.append({"name": str(p.get("name") or f"polyline {i + 1}"), "x": x, "y": y,
                        "closed": bool(closed) if closed is not None else bool(x.size > 2 and x[0] == x[-1] and y[0] == y[-1])})
        return out
    df = to_pandas(polylines, "polylines")
    xc, yc = find_column(df.columns, "x"), find_column(df.columns, "y")
    if xc is None or yc is None:
        warnings.append("polylines: a polyline table needs x and y columns; not used")
        return []
    idc = next((c for c in df.columns if norm(c) in ("NAME", "ID", "POLYGON", "POLYLINE")), None)
    groups = [("polyline", df)] if idc is None else list(df.groupby(idc, sort=False))
    return _polylines([{"name": str(k), "x": g[xc].to_numpy(dtype=float), "y": g[yc].to_numpy(dtype=float)}
                       for k, g in groups], xy_f, warnings)


# ----------------------------------------------------------------- tables out
def to_frames(project: Project) -> dict[str, Any]:
    """The project as the arguments of :func:`from_frames` (``logs`` with positions and the
    zone log as loaded, ``wells``, ``tops``, ``trajectories`` as positions, ``codes``), to hand
    it to other tools or to round-trip it: ``from_frames(**to_frames(project))``."""
    logs = []
    for w in project.wells.values():
        if w.data.empty:
            continue
        d = w.data.drop(columns=["ZONE", "INCL", "TVDUNC"], errors="ignore")
        logs.append(d.assign(WELL=w.name)[["WELL", *d.columns]])
    heads = pd.DataFrame([{"WELL": w.name, "X": w.x, "Y": w.y, "KB": w.kb} for w in project.wells.values()],
                         columns=["WELL", "X", "Y", "KB"])
    tops = pd.DataFrame([{"WELL": w.name, "PICK": t.name, "MD": t.md, "TVDSS": t.tvdss, "X": t.x, "Y": t.y}
                         for w in project.wells.values() for t in w.tops], columns=["WELL", "PICK", "MD", "TVDSS", "X", "Y"])
    paths = [pd.DataFrame({"WELL": n, "MD": t.md, "X": t.x, "Y": t.y, "TVDSS": t.tvdss})
             for n, t in (project.meta.get("trajectories") or {}).items() if t is not None and t.md.size]
    return {
        "logs": pd.concat(logs, ignore_index=True) if logs else pd.DataFrame(),
        "wells": heads, "tops": tops,
        "trajectories": pd.concat(paths, ignore_index=True) if paths else None,
        "codes": {c: dict(m.codes) for c, m in project.curves.items() if m.kind == "discrete" and m.codes},
    }
