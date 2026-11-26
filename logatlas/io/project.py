"""Assemble a :class:`~logatlas.model.Project` from a project folder or loose files.

Project folder layout (everything optional except some well data)::

    <project>/project.json      manifest (see load_project)
    <project>/wells/*           .las / .csv / .txt / .rmswell / .w / .rmsw
    <project>/wellheads.csv     well, x, y, kb
    <project>/trajectories/*    per-well position tables or deviation surveys
    <project>/tops.csv          well picks
    <project>/polylines/*       outlines etc. (.pol or x,y[,id] text)
    <project>/grid/*            grid files (only described here, loaded by logatlas.grid)

Without a ``wells/`` folder every file in the project folder is classified by
content, as for an ad-hoc import.

The build is deliberately forgiving: a file that cannot be read becomes a line
in ``project.meta["warnings"]`` and the rest of the project still loads.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np
import pandas as pd

from ..families import AliasTable, assign_canonical, curve_meta, normalise_units_checked
from ..model import NO_ZONE, RESERVED_COLUMNS, CurveMeta, Project, Top, Well, Zone, consolidate
from .csvlogs import read_log_table
from .las import read_las
from .polylines import read_polylines
from .raw import RawCurve, RawWell, clean_well_name
from .rmswell import read_rms_well
from .surveys import TrajectoryRecord, classify_trajectory_columns, read_trajectory_table
from .tables import find_column, numeric_columns, read_table
from .tops import TOPS_COLUMNS, read_tops, read_wellheads
from .trajectory import Trajectory, from_control_points, minimum_curvature, vertical
from .zonation import (
    base_of, stratigraphic_order, unzoned_rank_from_log, zonation_from_picks, zone_names_from_logs, zones_from_log,
)

log = logging.getLogger(__name__)

LAS_EXT = {".las"}
RMS_EXT = {".rmswell", ".w", ".rmsw"}
TABLE_EXT = {".csv", ".txt", ".tsv", ".dat", ".prn", ".asc"}
POLY_EXT = {".pol", ".poly", ".xyz"}
GRID_EXT = {".roff", ".roffasc", ".egrid", ".grdecl", ".grid", ".init", ".unrst"}
PICKS_ONLY_STEP = 1.0  # m: station spacing for wells that have picks but no logs
PARALLEL_LOAD_BYTES = 40e6  # well files larger than this in total are parsed by worker processes


@dataclass
class Sources:
    """Everything a project is built from; kept on the project so it can be extended/rebuilt."""

    root: str | None = None
    manifest: dict = field(default_factory=dict)
    logs: list[str] = field(default_factory=list)
    tops: list[str] = field(default_factory=list)
    trajectories: list[str] = field(default_factory=list)
    wellheads: list[str] = field(default_factory=list)
    polylines: list[dict] = field(default_factory=list)  # {"file", "name"?, "closed"?}
    warnings: list[str] = field(default_factory=list)

    def merged(self, other: "Sources") -> "Sources":
        out = copy.deepcopy(self)
        for attr in ("logs", "tops", "trajectories", "wellheads"):
            cur = getattr(out, attr)
            cur += [p for p in getattr(other, attr) if p not in cur]
        files = {p["file"] for p in out.polylines}
        out.polylines += [p for p in other.polylines if p["file"] not in files]
        out.warnings += other.warnings
        return out


# ---------------------------------------------------------------- well names
def well_key(name: str) -> str:
    """Normalised well name: case/spacing/punctuation-insensitive, country prefix ("NO ")
    dropped. '15/9-F-11 A' == 'NO 15/9-F-11A' == '15_9-F-11_A'. Used only to link a well
    across different sources, and only when unambiguous (:func:`link_names`)."""
    s = str(name).strip().upper()
    s = re.sub(r"^(NO|NOR|UK|DK|NL)[\s_]+(?=\d)", "", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def link_names(known: Iterable[str], names: Iterable[str], source: str, warnings: list[str]) -> dict[str, str | None]:
    """Which known well each well name of one source refers to.

    The rule: an exact name match always wins. Otherwise the normalised name
    (:func:`well_key`) links the name to a known well from another source - only when
    exactly one known well has that key and no other name of this source claims it. Two
    different names of the same source are never merged: a name whose only candidate is
    claimed becomes a well of its own (with a warning). A name with several candidates is
    not linked (``None``) and the warning names them. A name with no candidate is a new
    well (mapped to itself).
    """
    known = list(dict.fromkeys(known))
    known_set = set(known)
    by_key: dict[str, list[str]] = {}
    for k in known:
        by_key.setdefault(well_key(k), []).append(k)
    names = list(dict.fromkeys(names))
    claimed = {n for n in names if n in known_set}
    out: dict[str, str | None] = {}
    for n in names:
        if n in known_set:
            out[n] = n
            continue
        cands = by_key.get(well_key(n), [])
        if len(cands) > 1:
            out[n] = None
            warnings.append(f"{source}: well {n!r} matches {' and '.join(repr(k) for k in cands)} only by a normalised "
                            "name (case, spaces and punctuation ignored); not linked - use the exact well name")
        elif cands and cands[0] not in claimed:
            out[n] = cands[0]
            claimed.add(cands[0])
        else:
            out[n] = n
            if cands:
                warnings.append(f"{source}: well {n!r} differs from {' and '.join(repr(k) for k in cands)} only in case, "
                                "spaces or punctuation; kept as a separate well (rename it if it is the same well)")
    return out


# ------------------------------------------------------------ classification
def classify_file(path: str | Path) -> tuple[str, pd.DataFrame | None]:
    """What a file contains: 'project' (a folder), 'logs', 'tops', 'trajectory',
    'wellheads', 'polyline', 'grid' or 'unknown'. Returns the parsed table for text tables."""
    p = Path(path)
    if p.is_dir():
        return "project", None
    ext = p.suffix.lower()
    if ext in LAS_EXT or ext in RMS_EXT:
        return "logs", None
    if ext in GRID_EXT:
        return "grid", None
    if ext in POLY_EXT:
        return "polyline", None
    if p.name.lower() == "project.json":
        return "project", None
    if ext not in TABLE_EXT and ext != "":
        return "unknown", None
    try:
        df = read_table(p)
    except Exception:  # noqa: BLE001 - unreadable as a table
        return "unknown", None
    if df.empty:
        return "unknown", None
    cols = list(df.columns)
    md = find_column(cols, "md")
    well = find_column(cols, "well")
    traj = classify_trajectory_columns(cols)
    if traj == "survey":
        return "trajectory", df
    nums = numeric_columns(df)
    if md is not None and well is not None:
        pick = find_column(cols, "pick", {md, well})
        text_cols = [c for c in cols if c not in (md, well) and not pd.api.types.is_numeric_dtype(df[c])]
        if (pick is not None and not pd.api.types.is_numeric_dtype(df[pick])) or (text_cols and len(nums) <= 8):
            per_well = df.groupby(well).size().median() if len(df) else 0
            if per_well <= 400:
                return "tops", df
    if traj == "positions":
        used = {md, well, find_column(cols, "x"), find_column(cols, "y"), find_column(cols, "tvdss"), find_column(cols, "tvd")}
        extra = [c for c in nums if c not in used and c.upper() not in ("INC", "AZI", "DLS", "INDEX")]
        if not extra:
            return "trajectory", df
    if md is None and well is not None and find_column(cols, "x") and find_column(cols, "y"):
        return "wellheads", df
    if md is not None:
        return "logs", df
    if find_column(cols, "x") and find_column(cols, "y"):
        return "polyline", df
    return "unknown", df


def _add_classified(src: Sources, path: Path, kind: str) -> None:
    if kind == "logs":
        src.logs.append(str(path))
    elif kind == "tops":
        src.tops.append(str(path))
    elif kind == "trajectory":
        src.trajectories.append(str(path))
    elif kind == "wellheads":
        src.wellheads.append(str(path))
    elif kind == "polyline":
        src.polylines.append({"file": str(path)})
    elif kind == "grid":
        src.warnings.append(f"{path.name}: grid files are loaded through the project manifest's \"grid\" section, not by import")
    elif kind != "project":
        src.warnings.append(f"{path.name}: not recognised as well data; skipped (expected LAS, CSV or RMS well files, a tops "
                            "table, wellheads.csv or a trajectory file)")


def sources_from_files(paths: Iterable[str | Path]) -> Sources:
    """Classify loose files by content (ad-hoc import)."""
    src = Sources()
    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            src.warnings.append(f"{p}: file not found")
            continue
        kind, _ = classify_file(p)
        if kind == "project":
            src = src.merged(discover(p if p.is_dir() else p.parent))
            if src.root is None:
                src.root = str(p if p.is_dir() else p.parent)
            continue
        _add_classified(src, p, kind)
    return src


def _files(d: Path) -> list[Path]:
    return sorted(f for f in d.iterdir() if f.is_file() and not f.name.startswith(".")) if d.is_dir() else []


def _manifest_files(root: Path, value: Any) -> list[str]:
    vals = value if isinstance(value, list) else [value]
    out = []
    for v in vals:
        if isinstance(v, str):
            hits = sorted(root.glob(v)) if any(ch in v for ch in "*?[") else [root / v]
            out += [str(h) for h in hits]
    return out


def discover(path: str | Path) -> Sources:
    """Find the files of a project folder (see module docstring)."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Project folder not found: {root}")
    src = Sources(root=str(root))
    mf = root / "project.json"
    if mf.is_file():
        try:
            src.manifest = json.loads(mf.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            src.warnings.append(f"project.json could not be read ({exc}); using auto-discovery")
    m = src.manifest
    if "wells" in m:
        src.logs = _manifest_files(root, m["wells"])
    elif (root / "wells").is_dir():
        src.logs = [str(f) for f in _files(root / "wells") if f.suffix.lower() in LAS_EXT | RMS_EXT | TABLE_EXT]
    else:  # flat folder: classify everything
        for f in _files(root):
            if f.name == "project.json" or f.suffix.lower() in (".md", ".json", ".txt") and f.stem.upper() in ("README", "NOTICE", "LICENSE"):
                continue
            if f.suffix.lower() in (".md", ".pdf", ".png", ".jpg"):
                continue
            kind, _ = classify_file(f)
            _add_classified(src, f, kind)
    if "tops" in m:
        src.tops = _manifest_files(root, m["tops"])
    elif not src.tops:
        src.tops = [str(f) for f in _files(root) if f.stem.lower() in ("tops", "picks", "wellpicks", "well_picks", "markers")]
    if "wellheads" in m:
        src.wellheads = _manifest_files(root, m["wellheads"])
    elif not src.wellheads:
        src.wellheads = [str(f) for f in _files(root) if f.stem.lower() in ("wellheads", "wellhead", "wells_header", "headers")]
    if "trajectories" in m:
        src.trajectories = _manifest_files(root, m["trajectories"])
    elif (root / "trajectories").is_dir():
        src.trajectories = [str(f) for f in _files(root / "trajectories")]
    if isinstance(m.get("polylines"), list):
        for item in m["polylines"]:
            spec = {"file": item} if isinstance(item, str) else dict(item)
            if "file" in spec:
                spec["file"] = str(root / spec["file"])
                src.polylines.append(spec)
    elif (root / "polylines").is_dir():
        src.polylines = [{"file": str(f)} for f in _files(root / "polylines")]
    return src


# --------------------------------------------------------------- reading
def _read_logs(path: str) -> list[RawWell]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in LAS_EXT:
        return [read_las(p)]
    if ext in RMS_EXT:
        return [read_rms_well(p)]
    return read_log_table(p)


def _read_logs_safe(path: str) -> list[RawWell] | str:
    """``_read_logs``, with a failure returned as its message (picklable for worker processes)."""
    try:
        return _read_logs(path)
    except Exception as exc:  # noqa: BLE001 - reported as a load warning
        return str(exc)


def load_workers(paths: list[str]) -> int:
    """Worker processes for parsing ``paths``: 0 (parse here) for small projects.

    ``LOGATLAS_LOAD_WORKERS`` overrides (0 = never). Parsing is CPU-bound Python/numpy
    code, so threads would share one core; separate processes use them all. Starting a
    worker costs about half a second (it imports numpy, pandas and lasio), which pays off
    from some tens of megabytes of well files.
    """
    env = os.environ.get("LOGATLAS_LOAD_WORKERS")
    if env is not None:
        try:
            return max(0, int(env))
        except ValueError:
            return 0
    if len(paths) < 8:
        return 0
    total = 0
    for f in paths:
        try:
            total += os.path.getsize(f)
        except OSError:
            pass
    if total < PARALLEL_LOAD_BYTES:
        return 0
    return max(0, min(os.cpu_count() or 1, 8, len(paths) // 4))


def read_log_files(paths: list[str]) -> list[tuple[str, list[RawWell] | str]]:
    """Parse every log file: ``(path, wells or error message)`` in the order given.

    Large projects are parsed by a pool of worker processes (``spawn`` start method on
    every platform, safe in a process that runs threads); the result - and so the
    project - is the same as parsing one file after the other.
    """
    paths = list(paths)
    n = load_workers(paths)
    if n <= 1:
        return [(f, _read_logs_safe(f)) for f in paths]
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    # biggest files first so the pool finishes together; results are put back in order
    order = sorted(range(len(paths)), key=lambda i: -_size(paths[i]))
    out: list = [None] * len(paths)
    try:
        with ProcessPoolExecutor(n, mp_context=multiprocessing.get_context("spawn"), initializer=_worker_init) as pool:
            for i, res in zip(order, pool.map(_read_logs_safe, [paths[i] for i in order], chunksize=1)):
                out[i] = (paths[i], res)
    except Exception:  # noqa: BLE001 - no worker processes available here: parse in this process
        log.warning("parallel parsing failed; parsing in the main process", exc_info=True)
        return [(f, _read_logs_safe(f)) for f in paths]
    return out


def _worker_init() -> None:
    """In a parsing worker: nothing may reach stdout (it is the stdio bridge's protocol stream)."""
    import sys

    sys.stdout = sys.stderr


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _merge_raw(primary: RawWell, other: RawWell, warnings: list[str]) -> None:
    """Add ``other``'s curves to ``primary`` (same well, another file), nearest-sample
    matched within half a sample step; curves already present in ``primary`` are kept."""
    if other.md.size == 0:
        return
    step = max(np.median(np.diff(primary.md)) if primary.md.size > 1 else 0.0,
               np.median(np.diff(other.md)) if other.md.size > 1 else 0.0)
    tol = step / 2 * 1.01 if step > 0 else 1e-6
    j = np.clip(np.searchsorted(other.md, primary.md), 1, max(other.md.size - 1, 1))
    j0 = np.clip(j - 1, 0, other.md.size - 1)
    j1 = np.clip(j, 0, other.md.size - 1)
    nearest = np.where(np.abs(other.md[j0] - primary.md) <= np.abs(other.md[j1] - primary.md), j0, j1)
    ok = np.abs(other.md[nearest] - primary.md) <= tol
    added = []
    for name, c in other.curves.items():
        if name in primary.curves:
            continue
        v = np.full(primary.md.size, np.nan)
        v[ok] = np.asarray(c.values, dtype=float)[nearest[ok]]
        primary.curves[name] = RawCurve(v, c.unit, c.description, c.codes)
        added.append(name)
    lost = int(np.sum((other.md < primary.md[0] - tol) | (other.md > primary.md[-1] + tol))) if primary.md.size else other.md.size
    msg = f"{primary.name}: merged curves {added} from {Path(other.source).name} onto the depth sampling of {Path(primary.source).name}"
    if lost:
        msg += f" ({lost} samples outside that depth range dropped)"
    warnings.append(msg)
    if primary.kb is None:
        primary.kb = other.kb
    if primary.x is None and other.x is not None:
        primary.x, primary.y = other.x, other.y


def _resolve_grid(root: Path | None, manifest: dict, warnings: list[str]) -> dict | None:
    """Manifest grid section with absolute paths; auto-discovered from grid/ when absent."""
    g = manifest.get("grid")
    if g is None and root is not None and (root / "grid").is_dir():
        files = [f for f in _files(root / "grid") if f.suffix.lower() in (".roff", ".egrid", ".grdecl")]
        geom = [f for f in files if "--" not in f.stem]
        if geom:
            from ..families import canonical_name

            props = []
            for f in files:
                if "--" in f.stem and f.stem.split("--")[0] == geom[0].stem:
                    pname = f.stem.split("--", 1)[1].upper()
                    props.append({"name": pname, "file": f"grid/{f.name}", "curve": canonical_name(pname)})
            g = {"geometry": f"grid/{geom[0].name}", "properties": props}
    if not g:
        return None
    if root is None:
        return None
    g = copy.deepcopy(g)
    if g.get("geometry"):
        gp = (root / g["geometry"]).resolve()
        g["geometry"] = str(gp)
        if not gp.exists():
            warnings.append(f"grid geometry file not found: {gp.name}")
    for p in g.get("properties", []) or []:
        if p.get("file"):
            fp = (root / p["file"]).resolve()
            p["file"] = str(fp)
            if not fp.exists():
                warnings.append(f"grid property file not found: {fp.name}")
    return g


# ------------------------------------------------------------------ build
def load_project(path: str | Path) -> Project:
    """Load a project folder, driven by an optional ``project.json`` manifest.

    Manifest keys (all optional): ``name, description, attribution, crs``;
    ``aliases`` ({canonical: [mnemonics]}); ``curves`` ({name: {description,
    unit, family, scale, displayMin, displayMax}}) to override curve metadata;
    ``zonation`` ({"source": "tops"|"curve", "curve": "Zone", "exclude": [..]});
    ``focusZones``; ``zoneColors`` ({zone: "#hex"}); ``polylines`` (list of
    file names or {file, name, closed}); ``wells`` / ``tops`` / ``wellheads`` /
    ``trajectories`` (file names or globs, overriding auto-discovery); ``grid``
    (geometry + properties + optional zone layer ranges, stored resolved at
    ``project.meta["grid"]``).

    A columnar project folder (``<name>.logatlas``, see ``logatlas.io.columnar``) is read
    as it is. A large project's parse is cached in that format (``logatlas.io.cache``):
    re-opening an unchanged folder maps it back instead of parsing every file again. The
    derived geometry curves (INCL / TVDUNC, default settings) are computed here, so the
    cache holds them too.
    """
    from . import cache, columnar

    if columnar.is_columnar(path):
        return columnar.load(path)
    src = discover(path)
    project, key = cache.load(src)
    if project is not None:
        return project
    project = build_project(src)
    project.update_geometry_curves()
    cache.store(key, project)
    return project


def import_files(paths: Iterable[str | Path], base: Project | None = None) -> Project:
    """Build a project from arbitrary files (classified by content), optionally
    extending ``base`` (its sources are re-read together with the new files)."""
    new = sources_from_files(paths)
    if base is not None and isinstance(base.meta.get("sources"), Sources):
        old = base.meta["sources"]
        if base.wells and not (old.logs or old.tops or old.trajectories):
            raise ValueError("This project was made from DataFrames or read from a converted (.logatlas) folder, so "
                             "there are no source files to read again with the new ones. Open the files as a new "
                             "project, or add them to the DataFrames and build the project again.")
        src = old.merged(new)
    else:
        src = new
    if not (src.logs or src.tops or src.trajectories):
        raise ValueError("None of the selected files contain well logs, picks or trajectories. " + " ".join(src.warnings))
    project = build_project(src)
    if base is not None:
        project.grid = base.grid
    return project


def build_project(src: Sources) -> Project:
    """Read every file of ``src`` and assemble the project (see :func:`assemble_project`)."""
    root = Path(src.root) if src.root else None
    m = src.manifest
    warnings: list[str] = list(src.warnings)

    # ---- logs
    raws: list[RawWell] = []
    for f, wells in read_log_files(src.logs):
        if isinstance(wells, str):  # one bad file must not stop the project
            warnings.append(f"{Path(f).name}: could not be read ({wells})")
            continue
        for rw in wells:
            warnings += rw.notes
            if rw.md.size == 0:
                warnings.append(f"{Path(f).name}: well {rw.name} has no samples; skipped")
                continue
            raws.append(rw)

    # ---- picks
    tops_frames = []
    for f in src.tops:
        try:
            tops_frames.append(read_tops(f))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{Path(f).name}: picks could not be read ({exc})")
    picks = pd.concat(tops_frames, ignore_index=True) if tops_frames else pd.DataFrame(columns=TOPS_COLUMNS)

    # ---- wellheads
    heads: list[dict] = []
    for f in src.wellheads:
        try:
            heads += [{"name": r.well, "x": r.x, "y": r.y, "kb": r.kb} for r in read_wellheads(f).itertuples()]
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{Path(f).name}: wellheads could not be read ({exc})")

    # ---- trajectory files
    traj_recs: list[TrajectoryRecord] = []
    for f in src.trajectories:
        try:
            traj_recs += read_trajectory_table(f)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{Path(f).name}: trajectory could not be read ({exc})")

    return assemble_project(
        raws, picks, heads, traj_recs, manifest=m, warnings=warnings,
        name=m.get("name") or (root.name if root else "Imported data"), path=str(root) if root else None,
        polylines=lambda: _load_polylines(src, warnings), grid=lambda: _resolve_grid(root, m, warnings), sources=src,
    )


def assemble_project(
    raws: list[RawWell],
    picks: pd.DataFrame,
    heads: list[dict],
    traj_recs: list[TrajectoryRecord],
    *,
    manifest: dict,
    warnings: list[str],
    name: str,
    path: str | None,
    polylines: list[dict] | Callable[[], list[dict]],
    grid: dict | None | Callable[[], dict | None],
    sources: Any,
    shared: list | None = None,
) -> Project:
    """Build the project from what the sources hold (files or DataFrames alike).

    ``raws``: the log wells (a well named twice, e.g. in a LAS and a CSV file, is merged
    onto the first one's sampling); ``picks``: ``TOPS_COLUMNS``; ``heads``: dicts
    ``name, x, y, kb``; ``traj_recs``: trajectories. Wells are named by their logs, then
    picks, then trajectories; picks, wellheads and trajectories are linked to them by
    :func:`link_names`. The zonation comes from ``manifest["zonation"]``, else the picks,
    else a ``ZONELOG`` curve. The samples end up held once (:func:`~logatlas.model.consolidate`);
    ``shared``: the caller's pandas Series whose arrays the wells use as they are.
    """
    m = manifest
    aliases = AliasTable(m.get("aliases"))

    # ---- logs: one well per exact name
    raw_by_name: dict[str, RawWell] = {}
    for rw in raws:
        if rw.name in raw_by_name:
            _merge_raw(raw_by_name[rw.name], rw, warnings)
        else:
            raw_by_name[rw.name] = rw
    raws = []  # the merged wells only from here (their arrays are freed as each well is built)
    similar: dict[str, list[str]] = {}
    for n in raw_by_name:
        similar.setdefault(well_key(n), []).append(n)
    for group in similar.values():
        if len(group) > 1:
            warnings.append(f"logs: wells {' and '.join(repr(g) for g in group)} differ only in case, spaces or "
                            "punctuation; kept as separate wells (rename one if they are the same well)")

    # ---- well list (logs, then picks, then trajectories) and the links to it
    names: list[str] = list(raw_by_name)
    picks = picks.copy()
    pick_link = link_names(names, picks["well"], "picks", warnings)
    picks["target"] = picks["well"].map(pick_link)
    names += [t for t in dict.fromkeys(picks["target"]) if isinstance(t, str) and t not in raw_by_name]
    traj_link = link_names(names, [r.well for r in traj_recs], "trajectories", warnings)
    traj_by_name: dict[str, TrajectoryRecord] = {}
    for rec in traj_recs:
        target = traj_link[rec.well]
        if target is not None:
            traj_by_name[target] = rec
    known = set(names)
    names += [t for t in traj_by_name if t not in known]
    known = set(names)
    head_link = link_names(names, [h["name"] for h in heads], "wellheads", warnings)
    head_by_name: dict[str, dict] = {}
    for h in heads:
        target = head_link[h["name"]]
        if target is None:
            continue
        if target not in known:
            warnings.append(f"wellheads: {h['name']} has no logs, picks or trajectory; skipped")
            continue
        head_by_name[target] = h
    unlinked = picks["target"].isna()
    if unlinked.any():
        warnings.append(f"picks: {int(unlinked.sum())} picks of {picks.loc[unlinked, 'well'].nunique()} ambiguous "
                        "well name(s) not used (see above)")
    groups = {k: g for k, g in picks[~unlinked].groupby("target", sort=False)}
    no_picks = picks.iloc[0:0]

    wells: list[Well] = []
    trajectories: dict[str, Trajectory] = {}
    discrete_codes: dict[str, dict[str, int]] = {}  # curve -> label -> code (project-wide)
    for wname in names:
        try:
            well, traj = _build_well(
                wname, raw_by_name.pop(wname, None), groups.get(wname, no_picks), head_by_name.get(wname),
                traj_by_name.get(wname), aliases, discrete_codes, warnings,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("well %s failed", wname)
            warnings.append(f"{wname}: could not be assembled ({type(exc).__name__}: {exc}); skipped")
            continue
        wells.append(well)
        trajectories[well.name] = traj

    # ---- curve metadata
    curves: dict[str, CurveMeta] = {}
    for w in wells:
        for c in w.data.columns:
            if c in RESERVED_COLUMNS or c in curves:
                continue
            meta = curve_meta(c, aliases)
            if c in discrete_codes:
                meta.kind = "discrete"
                meta.codes = {code: label for label, code in sorted(discrete_codes[c].items(), key=lambda t: t[1])}
            elif meta.kind == "discrete" and not meta.codes:
                vals = np.unique(np.concatenate([ww.data[c].dropna().to_numpy() for ww in wells if c in ww.data]))
                meta.codes = {int(v): str(int(v)) for v in vals if float(v).is_integer()}
            unit = w.meta.pop(f"_unit:{c}", "")
            if meta.family == "other" and unit:
                meta.unit = unit
            curves[c] = meta
    conversions: dict[str, dict[str, list[str]]] = {}
    for w in wells:
        for key in [k for k in w.meta if k.startswith("_unit:") or k.startswith("_conv:")]:
            if key.startswith("_conv:"):
                conversions.setdefault(key[6:], {}).setdefault(w.meta[key], []).append(w.name)
            del w.meta[key]
    for cname, notes in conversions.items():
        if cname in curves:
            extra = "; ".join(f"{note} in {', '.join(ws) if len(ws) <= 5 else f'{len(ws)} wells'}" for note, ws in notes.items())
            curves[cname].description = f"{curves[cname].description} (on load: {extra})"
    for cname, o in (m.get("curves") or {}).items():  # manifest overrides come last
        meta = curves.get(cname)
        if meta is None:
            continue
        for src_key, attr in (("description", "description"), ("unit", "unit"), ("family", "family"),
                              ("scale", "scale"), ("displayMin", "display_min"), ("displayMax", "display_max")):
            if src_key in o:
                setattr(meta, attr, o[src_key])

    project = Project(
        name=name,
        path=path,
        wells=wells,
        curves=curves.values(),
        meta={
            "description": m.get("description", ""),
            "attribution": m.get("attribution", ""),
            "crs": m.get("crs"),
            "warnings": warnings,
            "sources": sources,
            "trajectories": trajectories,
            "polylines": polylines() if callable(polylines) else polylines,
            "grid": grid() if callable(grid) else grid,
        },
    )
    spec = m.get("zonation") or {}
    if not spec:
        if not picks.empty:
            spec = {"source": "tops"}
        elif "ZONELOG" in curves:
            spec = {"source": "curve", "curve": "ZONELOG"}
    if spec:
        try:
            apply_zonation(project, spec.get("source", "tops"), spec.get("curve"), spec.get("exclude") or [])
        except ValueError as exc:
            warnings.append(f"zonation: {exc}")
            project.meta["zonation"] = None
    else:
        project.meta["zonation"] = None
    zone_names = {z.name for z in project.zones}
    missing = [z for z in (m.get("focusZones") or []) if z not in zone_names]
    if missing:
        warnings.append(f"focusZones not found in the zonation: {missing}")
    project.meta.setdefault("focusZones", [])
    consolidate(project, shared)
    return project


def _load_polylines(src: Sources, warnings: list[str]) -> list[dict]:
    out = []
    for spec in src.polylines:
        try:
            out += read_polylines(spec["file"], spec.get("name"), spec.get("closed"))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{Path(spec['file']).name}: polyline could not be read ({exc})")
    return out


def _unify_codes(curve: str, codes: dict[int, str], values: np.ndarray, registry: dict[str, dict[str, int]]) -> np.ndarray:
    """Recode a discrete curve so the same label has the same code in every well."""
    table = registry.setdefault(curve, {})
    out = values.copy()
    taken = set(table.values())
    for code, label in sorted(codes.items()):
        if label in table:
            target = table[label]
        elif code not in taken:
            target = code
        else:
            target = max(taken) + 1
        table.setdefault(label, target)
        taken.add(target)
        if target != code:
            out[values == code] = target
    return out


def _build_well(
    name: str,
    raw: RawWell | None,
    picks: pd.DataFrame,
    head: dict | None,
    rec: TrajectoryRecord | None,
    aliases: AliasTable,
    discrete_codes: dict[str, dict[str, int]],
    warnings: list[str],
) -> tuple[Well, Trajectory]:
    meta: dict[str, Any] = {}
    sources = []
    if raw is not None:
        sources.append(Path(raw.source).name)
    # ---- wellhead and KB
    x0 = y0 = kb = None
    kb_src = ""
    if head is not None:
        x0, y0 = _finite(head["x"]), _finite(head["y"])
        kb = _finite(head["kb"])
        kb_src = "wellheads" if kb is not None else ""
    if raw is not None:
        if x0 is None and raw.x is not None:
            x0, y0 = raw.x, raw.y
        if kb is None and raw.kb is not None:
            kb, kb_src = raw.kb, "log header"
        if x0 is None and raw.pos_x is not None:
            ok = np.isfinite(raw.pos_x) & np.isfinite(raw.pos_y)
            if ok.any():
                i = np.flatnonzero(ok)[0]
                x0, y0 = float(raw.pos_x[i]), float(raw.pos_y[i])
    if x0 is None and rec is not None and rec.kind == "positions" and np.isfinite(rec.a).any():
        i = np.flatnonzero(np.isfinite(rec.a) & np.isfinite(rec.b))[0]
        x0, y0 = float(rec.a[i]), float(rec.b[i])
    pk = picks.sort_values("md", kind="stable")
    if kb is None:
        both = pk.dropna(subset=["tvd", "tvdss"])
        if not both.empty:
            kb, kb_src = float(np.median(both["tvd"] - both["tvdss"])), "picks (TVD - TVDSS)"
    if x0 is None:
        withxy = pk.dropna(subset=["x", "y"])
        if not withxy.empty:
            x0, y0 = float(withxy["x"].iloc[0]), float(withxy["y"].iloc[0])
            meta["wellhead"] = "from shallowest pick"
    if kb is None:
        kb = 0.0
        kb_src = "unknown (0 assumed)"
    meta["kbSource"] = kb_src
    if x0 is None:
        warnings.append(f"{name}: no wellhead location found (no wellheads.csv entry, header or coordinates) - "
                        "add the well to a wellheads.csv (columns well, x, y, kb)")
        x0 = y0 = math.nan

    # ---- trajectory
    traj = None
    if rec is not None:
        sources.append(Path(rec.source).name)
        if rec.kind == "survey":
            if math.isnan(x0):
                warnings.append(f"{name}: survey ignored - wellhead location unknown (add it to wellheads.csv)")
            else:
                traj = minimum_curvature(rec.md, rec.a, rec.b, x0, y0, kb)
        else:
            z = rec.c if rec.c is not None else rec.tvd - kb
            ok = np.isfinite(rec.md) & np.isfinite(rec.a) & np.isfinite(rec.b) & np.isfinite(z)
            traj = Trajectory(rec.md[ok], rec.a[ok], rec.b[ok], z[ok], "position table")
    log_traj = None
    if raw is not None and raw.pos_x is not None and raw.pos_tvdss is not None:
        z = raw.pos_tvdss - kb if raw.pos_is_tvd else raw.pos_tvdss
        ok = np.isfinite(raw.md) & np.isfinite(raw.pos_x) & np.isfinite(raw.pos_y) & np.isfinite(z)
        if ok.sum() >= 1:
            log_traj = Trajectory(raw.md[ok], raw.pos_x[ok], raw.pos_y[ok], z[ok], "log file")
    if traj is None:
        traj = log_traj
    if traj is None:
        cp = pk.dropna(subset=["x", "y", "tvdss"])
        if not cp.empty and not math.isnan(x0):
            traj = from_control_points(cp["md"].to_numpy(), cp["x"].to_numpy(), cp["y"].to_numpy(), cp["tvdss"].to_numpy(), x0, y0, kb)
            if traj.md.size < 2:
                traj = None
    if traj is None:
        traj = vertical(x0, y0, kb)
        if raw is not None or not pk.empty:
            warnings.append(f"{name}: no trajectory information; assumed vertical below the wellhead - add a deviation "
                            "survey or a position table (md, x, y, tvdss) to place the path")
    meta["trajectory"] = (log_traj or traj).method

    # ---- samples
    if raw is not None:
        md = raw.md
        if log_traj is not None:
            px, py, pz = (np.asarray(v, dtype=float) for v in (raw.pos_x, raw.pos_y, raw.pos_tvdss - kb if raw.pos_is_tvd else raw.pos_tvdss))
            gaps = ~(np.isfinite(px) & np.isfinite(py) & np.isfinite(pz))
            if gaps.any():  # filled on copies (the arrays may be views of the caller's table)
                px, py, pz = px.copy(), py.copy(), pz.copy()
                fx, fy, fz = log_traj.interpolate(md[gaps])
                px[gaps], py[gaps], pz[gaps] = fx, fy, fz
        else:
            px, py, pz = traj.interpolate(md)
    elif not pk.empty:
        lo, hi = float(pk["md"].min()), float(pk["md"].max())
        md = np.unique(np.r_[np.arange(lo, hi, PICKS_ONLY_STEP), pk["md"].to_numpy(dtype=float)])
        px, py, pz = traj.interpolate(md)
        meta["logs"] = "none (picks only)"
    else:
        md = np.zeros(0)
        px = py = pz = np.zeros(0)
    data: dict[str, np.ndarray] = {"MD": md, "X": px, "Y": py, "TVDSS": pz, "ZONE": np.full(md.size, NO_ZONE, dtype=np.int32)}
    if raw is not None:
        mapping = assign_canonical([c for c in raw.curves], aliases)
        cols = {}
        for src_name, canon in mapping.items():
            c = raw.curves[src_name]
            vals, note, unit_warning = normalise_units_checked(canon, c.unit, np.asarray(c.values, dtype=float))
            if note:  # recorded in the curve description (not a problem, so not a warning)
                meta[f"_conv:{canon}"] = note
            if unit_warning:  # the values contradict the stated unit: the user should check
                warnings.append(f"{name}: {unit_warning}")
            if c.codes:
                vals = _unify_codes(canon, c.codes, vals, discrete_codes)
            cols[canon] = vals
            meta[f"_unit:{canon}"] = c.unit
        renamed = {s: t for s, t in mapping.items() if s.upper() != t}
        if renamed:
            meta["curveSources"] = ", ".join(f"{t}<-{s}" for s, t in renamed.items())
        data.update({c: v for c, v in cols.items() if c not in RESERVED_COLUMNS})

    # ---- tops: fill tvdss/x/y along the trajectory where missing
    tops = []
    for r in pk.itertuples():
        t = Top(name=r.name, md=float(r.md), tvdss=_nan(r.tvdss), x=_nan(r.x), y=_nan(r.y))
        if any(math.isnan(v) for v in (t.tvdss, t.x, t.y)):
            tx, ty, tz = traj.interpolate(np.array([t.md]))
            t.x = t.x if not math.isnan(t.x) else float(tx[0])
            t.y = t.y if not math.isnan(t.y) else float(ty[0])
            t.tvdss = t.tvdss if not math.isnan(t.tvdss) else float(tz[0])
        tops.append(t)
    meta["source"] = ", ".join(dict.fromkeys(sources)) if sources else "picks"
    # the arrays are used as they are (no copy): the samples of a long DataFrame stay views of it
    frame = pd.DataFrame(data, copy=False)
    return Well(name=name, x=float(x0), y=float(y0), kb=float(kb), data=frame, tops=tops, meta=meta), traj


def _finite(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _nan(v) -> float:
    f = _finite(v)
    return math.nan if f is None else f


# --------------------------------------------------------------- zonation
def apply_zonation(project: Project, source: str = "tops", curve: str | None = None, exclude: Iterable[str] = ()) -> None:
    """(Re)derive ``project.zones`` and every well's ZONE column.

    ``source='tops'``: from the wells' picks (``exclude`` lists pick names to
    ignore, e.g. "Seabed"). ``source='curve'``: from a discrete zone log
    (``curve``, alias-resolved, default ZONELOG); labels in ``exclude`` become -1.
    """
    exclude = [str(e) for e in exclude]
    notes: list[str] = []
    if source == "tops":
        rows = [(w.name, t.name, t.md) for w in project.wells.values() for t in w.tops]
        if not rows:
            raise ValueError("no well picks in the project")
        picks = pd.DataFrame(rows, columns=["well", "name", "md"])
        picks = picks[~picks["name"].isin(exclude)]
        order = stratigraphic_order(picks)
        by_well = {k: g for k, g in picks.groupby("well", sort=False)}  # the rows of each well, in order
        none = picks.iloc[0:0]
        for w in project.wells.values():
            p = by_well.get(w.name, none)
            codes, rank, well_notes = zonation_from_picks(w.data["MD"].to_numpy(), p, order, w.data["TVDSS"].to_numpy())
            w.data["ZONE"] = codes.astype(np.int32)
            w.unzoned_rank = rank
            # a top crossed from inside its own zone: the pick-naming convention decides these, worth a check
            notes += [f"{w.name}: {n}" for n in well_notes]
    elif source == "curve":
        src = project.meta.get("sources")
        aliases = AliasTable(src.manifest.get("aliases") if isinstance(src, Sources) else None)
        cname = aliases.canonical_name(curve) if curve else "ZONELOG"
        meta = project.curves.get(cname)
        if meta is None:
            raise ValueError(f"zone curve {curve or cname!r} not found in any well")
        codes = meta.codes or {}
        if not codes:
            vals = np.unique(np.concatenate([w.data[cname].dropna().to_numpy() for w in project.wells.values() if cname in w.data]))
            codes = {int(v): str(int(v)) for v in vals}
        order = zone_names_from_logs([codes], exclude)
        for w in project.wells.values():
            if cname in w.data:
                w.data["ZONE"] = zones_from_log(w.data[cname].to_numpy(), codes, order).astype(np.int32)
                w.unzoned_rank = unzoned_rank_from_log(w.data[cname].to_numpy(), codes, order)
            else:
                w.data["ZONE"] = NO_ZONE
                w.unzoned_rank = None
        curve = cname
    else:
        raise ValueError(f"unknown zonation source {source!r} (use 'tops' or 'curve')")
    sources = project.meta.get("sources")
    manifest = sources.manifest if isinstance(sources, Sources) else {}
    colors = {**(manifest.get("zoneColors") or {}), **{z.name: z.color for z in project.zones if z.color}}
    project.zones = [Zone(i, n, colors.get(n)) for i, n in enumerate(order)]
    project.touch()  # ZONE columns were replaced
    project.meta["zonation"] = {"source": source, "curve": curve, "exclude": exclude, "notes": notes}
    # the manifest's focus zones that exist in this zonation
    project.meta["focusZones"] = [z for z in (manifest.get("focusZones") or []) if z in order]
