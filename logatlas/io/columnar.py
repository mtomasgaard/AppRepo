"""The columnar project folder (``<name>.logatlas``): a converted project, and the project cache.

Layout::

    <name>.logatlas/manifest.json      format and version, wells, curves, zones, zonation, focus
                                        zones, polylines, the declared grid, warnings, provenance
    <name>.logatlas/samples.arrow      the long sample table, one row per sample, rows grouped
                                        by well (manifest order) and sorted by MD: _WELL, every
                                        column of Well.data (MD, X, Y, TVDSS, ZONE, curves, INCL,
                                        TVDUNC), _DMD (sample thickness), _UNZONED (rank of the
                                        unzoned samples)
    <name>.logatlas/picks.arrow        _WELL, name, md, tvdss, x, y
    <name>.logatlas/trajectories.arrow _WELL, md, x, y, tvdss (stations)
    <name>.logatlas/logatlas.*.json    the user's edits (exclusions ...), kept when re-saved

The tables are Arrow IPC files (Feather v2), uncompressed, one record batch each: opening
memory-maps them and the columns become the project's arrays without being read or copied
(numbers in docs/performance.md, section 16). On a network share mapping can be slow and
fragile; there the files are read into memory instead (``memory_map=False``, or
``LOGATLAS_MMAP=0`` / ``1`` to force either way).

Derived per-sample columns stored with the samples: ``INCL`` / ``TVDUNC`` with the
position-uncertainty settings they were computed with (recomputed when the settings
differ), ``_DMD`` (a function of MD alone). A grid stays in its own files (ROFF / GRDECL /
EGRID), referenced by path. A folder written by another format version, or damaged, is
refused with a message saying so, never read half.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import sys
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..model import CurveMeta, Project, SampleColumns, Top, Well, Zone, consolidate, sample_thickness
from .trajectory import Trajectory

log = logging.getLogger(__name__)

FORMAT = "logatlas-columnar"
VERSION = 1
SUFFIX = ".logatlas"
MANIFEST = "manifest.json"
TABLES = ("samples.arrow", "picks.arrow", "trajectories.arrow")
SYNC_BYTES = 256 * 1024 * 1024


class ColumnarError(ValueError):
    """A columnar project folder that cannot be read (damaged, or another format version)."""


def is_columnar(path: str | Path) -> bool:
    """Whether ``path`` is a columnar project folder (by its manifest)."""
    mf = Path(path) / MANIFEST
    if not mf.is_file():
        return False
    try:
        with open(mf, encoding="utf-8") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    return f'"format": "{FORMAT}"' in head


def read_manifest(path: str | Path) -> dict:
    try:
        m = json.loads((Path(path) / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ColumnarError(f"{Path(path).name}: the manifest cannot be read ({exc}) - the folder is damaged; "
                            "convert the project again") from exc
    if m.get("format") != FORMAT:
        raise ColumnarError(f"{Path(path).name} is not a LogAtlas columnar project folder")
    if m.get("version") != VERSION:
        raise ColumnarError(
            f"{Path(path).name} was written in columnar format version {m.get('version')}; this LogAtlas reads "
            f"version {VERSION}. Convert it again from its source: python -m logatlas convert <source> {Path(path)}")
    return m


# ------------------------------------------------------------------- write
def save(project: Project, path: str | Path, extra: dict | None = None, compression: str | None = None) -> Path:
    """Write ``project`` as a columnar folder at ``path`` (``.logatlas`` added when missing).

    The folder is written beside the target and then moved into place; an existing columnar
    folder there is replaced, keeping its edit files (``logatlas.*.json``). Anything else at
    ``path`` is never overwritten. ``extra`` goes into the manifest (provenance, cache key).
    ``compression="lz4"`` writes the tables about 3 times smaller (for a folder on a network
    share, where the bytes moved cost more than decompressing them); they are then read into
    memory on open instead of mapped.
    """
    import pyarrow as pa

    dst = Path(path).expanduser()
    if dst.suffix.lower() != SUFFIX:
        dst = dst.with_name(dst.name + SUFFIX)
    dst = dst.resolve()
    if dst.exists() and not is_columnar(dst):
        raise ColumnarError(f"{dst} exists and is not a LogAtlas columnar folder; choose another path")
    cols = consolidate(project)
    wells = list(project.wells.values())
    index = {w.name: i for i, w in enumerate(wells)}
    slot = {n: i for i, n in enumerate(cols.names)}
    n = int(cols.offsets[-1])

    # ---- samples
    data: dict[str, Any] = {"_WELL": np.repeat(np.array([index[nm] for nm in cols.names], dtype=np.int32),
                                                np.diff(cols.offsets))}
    dtypes: dict[str, str] = {}
    other: set[str] = set()
    for w in wells:
        other.update(c for c in w.data.columns if c not in cols.cols)
    data.update(cols.cols)
    for c in sorted(other):  # columns not held as float64 / int32 (rare): float64 here, cast back on load
        arr = np.full(n, np.nan)
        for nm in cols.names:
            f = project.wells[nm].data
            if c in f.columns:
                k = slot[nm]
                arr[cols.offsets[k]:cols.offsets[k + 1]] = f[c].to_numpy(dtype=float, na_value=np.nan)
                dtypes[c] = str(f[c].dtype)
        data[c] = arr
    dmd = cols.dmd if cols.dmd is not None else np.concatenate(
        [sample_thickness(project.wells[nm].data["MD"].to_numpy()) for nm in cols.names]) if cols.names else np.zeros(0)
    data["_DMD"] = dmd
    unz = np.full(n, np.nan)
    for nm in cols.names:
        r = project.wells[nm].unzoned_rank
        k = slot[nm]
        if r is not None and len(r) == cols.offsets[k + 1] - cols.offsets[k]:
            unz[cols.offsets[k]:cols.offsets[k + 1]] = r
    data["_UNZONED"] = unz
    samples = pa.table({c: pa.array(v) for c, v in data.items()})

    # ---- picks and trajectories
    picks = [(index[w.name], t.name, t.md, t.tvdss, t.x, t.y) for w in wells for t in w.tops]
    pk = pd.DataFrame(picks, columns=["_WELL", "name", "md", "tvdss", "x", "y"]).astype(
        {"_WELL": np.int32, "md": float, "tvdss": float, "x": float, "y": float})
    trajs = project.meta.get("trajectories") or {}
    tw, tm, tx, ty, tz, methods = [], [], [], [], [], {}
    for w in wells:
        t = trajs.get(w.name)
        if t is None:
            continue
        methods[w.name] = t.method
        tw.append(np.full(t.md.size, index[w.name], dtype=np.int32))
        tm.append(t.md), tx.append(t.x), ty.append(t.y), tz.append(t.tvdss)
    cat = (lambda parts, dt=float: np.concatenate(parts).astype(dt) if parts else np.zeros(0, dt))
    tr = pa.table({"_WELL": cat(tw, np.int32), "md": cat(tm), "x": cat(tx), "y": cat(ty), "tvdss": cat(tz)})

    # ---- manifest
    token = project.__dict__.get("_geometry_token")
    geometry = (dict(token[0]) if token is not None and token[1] == getattr(project, "_data_version", 0)
                and "INCL" in cols.cols and "TVDUNC" in cols.cols else None)
    from ..api.endpoints_project import summary_results

    derived = [[_clean(list(k)), _clean(v)] for k, v in summary_results(project)]
    src = project.meta.get("sources")
    meta = {k: v for k, v in project.meta.items()
            if k not in ("sources", "trajectories", "polylines", "warnings", "positionUncertainty") and _jsonable(v)}
    manifest = {
        "format": FORMAT, "version": VERSION, "name": project.name, "rows": n,
        "wells": [{"name": w.name, "x": _num(w.x), "y": _num(w.y), "kb": _num(w.kb), "meta": _clean(w.meta),
                   "columns": list(w.data.columns) if not w.data.empty else [], "rows": int(len(w.data)),
                   "unzoned": w.unzoned_rank is not None, "trajectory": methods.get(w.name)} for w in wells],
        "dtypes": dtypes,
        "curves": {c: _clean(asdict(m)) for c, m in project.curves.items()},
        "zones": [{"code": z.code, "name": z.name, "color": z.color} for z in project.zones],
        "meta": _clean(meta),
        "warnings": list(project.meta.get("warnings") or []),
        "polylines": [{"name": p["name"], "closed": bool(p["closed"]), "x": _clean(list(map(float, p["x"]))),
                       "y": _clean(list(map(float, p["y"])))} for p in project.meta.get("polylines") or []],
        "geometry": geometry,
        "derived": derived if _jsonable(derived) else [],
        "sources": {"root": getattr(src, "root", None), "manifest": _clean(getattr(src, "manifest", {}) or {})},
        **(extra or {}),
    }

    # ---- write beside, then move into place
    tmp = dst.with_name(f"{dst.name}.tmp-{uuid.uuid4().hex[:8]}")
    tmp.mkdir(parents=True)
    try:
        for fname, table in (("samples.arrow", samples), ("picks.arrow", pa.Table.from_pandas(pk, preserve_index=False)),
                             ("trajectories.arrow", tr)):
            _write_arrow(tmp / fname, table, compression)
        (tmp / MANIFEST).write_text(json.dumps(manifest, indent=1, allow_nan=False) + "\n", encoding="utf-8")
        _replace_folder(tmp, dst)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dst


def _write_arrow(path: Path, table, compression: str | None = None) -> None:
    """One record batch, uncompressed (memory-mappable), flushed to disk in steps: gigabytes of
    dirty page cache count against a container's / job object's memory limit."""
    import pyarrow as pa

    with open(path, "wb") as fh:
        sink = pa.PythonFile(_SyncedWriter(fh), mode="w")
        with pa.ipc.new_file(sink, table.schema, options=pa.ipc.IpcWriteOptions(compression=compression)) as writer:
            writer.write_table(table, max_chunksize=max(table.num_rows, 1))
        sink.flush()


class _SyncedWriter:
    def __init__(self, fh) -> None:
        self.fh, self.pending, self.closed = fh, 0, False

    def write(self, data) -> int:
        n = self.fh.write(data)
        self.pending += memoryview(data).nbytes
        if self.pending >= SYNC_BYTES:
            self.fh.flush()
            os.fsync(self.fh.fileno())
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(self.fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            self.pending = 0
        return n

    def flush(self) -> None:
        self.fh.flush()

    def tell(self) -> int:
        return self.fh.tell()

    def close(self) -> None:
        self.closed = True


def _replace_folder(tmp: Path, dst: Path) -> None:
    """Move the written folder ``tmp`` to ``dst``; an existing ``dst`` keeps its edit files and is
    moved aside first (rename, which Windows refuses while a file in it is open or mapped)."""
    if not dst.exists():
        os.replace(tmp, dst)
        return
    for f in dst.glob("logatlas.*.json"):
        shutil.copy2(f, tmp / f.name)
    old = dst.with_name(f"{dst.name}.old-{uuid.uuid4().hex[:8]}")
    try:
        os.replace(dst, old)
    except OSError as exc:
        raise ColumnarError(f"{dst} cannot be replaced while it is open (in LogAtlas or another program): {exc}. "
                            "Close it, or save to another folder") from exc
    os.replace(tmp, dst)
    shutil.rmtree(old, ignore_errors=True)  # a file still mapped elsewhere stays behind; harmless


# -------------------------------------------------------------------- read
def default_memory_map(path: Path) -> bool:
    """Map the files unless ``LOGATLAS_MMAP`` says otherwise or the folder is on a network share."""
    env = os.environ.get("LOGATLAS_MMAP")
    if env is not None and env.strip():
        return env.strip().lower() not in ("0", "no", "off", "false")
    return not _on_network_share(path)


def _on_network_share(path: Path) -> bool:
    s = str(path)
    if s.startswith("\\\\") or s.startswith("//"):
        return True
    if sys.platform.startswith("win"):
        try:
            import ctypes

            drive = os.path.splitdrive(os.path.abspath(s))[0]
            return bool(drive) and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4  # DRIVE_REMOTE
        except (OSError, AttributeError):
            return False
    return False


def _read_arrow(path: Path, memory_map: bool):
    import pyarrow as pa

    try:
        if memory_map:
            source = pa.memory_map(str(path), "r")
        else:
            with open(path, "rb") as fh:
                source = pa.BufferReader(fh.read())
        table = pa.ipc.open_file(source).read_all()
    except (OSError, pa.ArrowInvalid) as exc:
        raise ColumnarError(f"{path.parent.name}/{path.name} cannot be read ({exc}) - the folder is damaged; "
                            "convert the project again") from exc
    return table


def _column(table, name: str, folder: str) -> np.ndarray:
    if name not in table.column_names:
        raise ColumnarError(f"{folder}: column {name!r} missing from the samples - the folder is damaged; convert it again")
    col = table.column(name)
    if col.num_chunks != 1:
        return col.to_numpy()
    try:
        return col.chunk(0).to_numpy(zero_copy_only=True)
    except Exception:  # noqa: BLE001 - nulls or another layout: a copy
        return col.chunk(0).to_numpy(zero_copy_only=False)


def load(path: str | Path, memory_map: bool | None = None, expected: dict | None = None) -> Project:
    """Read a columnar project folder. ``expected``: manifest entries that must match (the cache's
    source key), else :class:`ColumnarError`."""
    from .project import Sources

    folder = Path(path).expanduser().resolve()
    m = read_manifest(folder)
    for k, v in (expected or {}).items():
        if m.get(k) != v:
            raise ColumnarError(f"{folder.name}: {k} differs")
    mm = default_memory_map(folder) if memory_map is None else memory_map
    samples = _read_arrow(folder / "samples.arrow", mm)
    picks = _read_arrow(folder / "picks.arrow", mm).to_pandas()
    trajs = _read_arrow(folder / "trajectories.arrow", mm)
    n = int(m.get("rows", -1))
    if samples.num_rows != n:
        raise ColumnarError(f"{folder.name}: {samples.num_rows} sample rows, the manifest says {n} - the folder is "
                            "damaged; convert it again")
    try:
        return _assemble(folder, m, samples, picks, trajs, Sources)
    except ColumnarError:
        raise
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ColumnarError(f"{folder.name}: inconsistent contents ({type(exc).__name__}: {exc}) - the folder is "
                            "damaged; convert it again") from exc


def _assemble(folder: Path, m: dict, samples, picks: pd.DataFrame, trajs, Sources) -> Project:
    name_of = [w["name"] for w in m["wells"]]
    sizes = np.array([int(w["rows"]) for w in m["wells"] if w["rows"]], dtype=np.int64)
    names = [w["name"] for w in m["wells"] if w["rows"]]
    offsets = np.r_[0, np.cumsum(sizes)].astype(np.int64)
    if int(offsets[-1]) != samples.num_rows:
        raise ColumnarError(f"{folder.name}: the wells' row counts do not add up to the samples - damaged; convert again")
    dtypes = m.get("dtypes") or {}
    columns: dict[str, None] = {}
    for w in m["wells"]:
        columns.update(dict.fromkeys(w["columns"]))
    cols: dict[str, np.ndarray] = {}
    for c in columns:
        if c not in dtypes:
            cols[c] = _column(samples, c, folder.name)
    other = {c: _column(samples, c, folder.name) for c in columns if c in dtypes}
    dmd = _column(samples, "_DMD", folder.name)
    unz = _column(samples, "_UNZONED", folder.name)
    for a in (*cols.values(), dmd):
        if a.flags.writeable:
            a.flags.writeable = False
    parent = pd.DataFrame(cols, copy=False)
    position = {c: i for i, c in enumerate(cols)}
    present = {c: np.zeros(len(names), dtype=bool) for c in cols}

    # ---- picks and trajectories per well
    tops: dict[int, list[Top]] = {}
    for w, nm, md, z, x, y in zip(picks["_WELL"].tolist(), picks["name"].tolist(), *(
            picks[c].to_numpy(dtype=float, na_value=np.nan).tolist() for c in ("md", "tvdss", "x", "y"))):
        tops.setdefault(int(w), []).append(Top(name=str(nm), md=md, tvdss=z, x=x, y=y))
    tw = _column(trajs, "_WELL", folder.name)
    tcols = {c: _column(trajs, c, folder.name) for c in ("md", "x", "y", "tvdss")}
    bounds = np.searchsorted(tw, np.arange(len(name_of) + 1)) if tw.size else np.zeros(len(name_of) + 1, dtype=int)

    wells: list[Well] = []
    trajectories: dict[str, Trajectory] = {}
    k = 0
    for i, wm in enumerate(m["wells"]):
        wname = wm["name"]
        if wm["rows"]:
            a, b = int(offsets[k]), int(offsets[k + 1])
            backed = [c for c in wm["columns"] if c in cols]
            data = parent.iloc[a:b, [position[c] for c in backed]]
            data.index = pd.RangeIndex(b - a)
            for j, c in enumerate(wm["columns"]):
                if c in other:
                    data.insert(j, c, other[c][a:b].astype(dtypes[c]))
            for c in backed:
                present[c][k] = True
            rank = np.array(unz[a:b]) if wm.get("unzoned") else None
            k += 1
        else:
            data = pd.DataFrame(columns=wm["columns"] or ["MD", "X", "Y", "TVDSS", "ZONE"])
            rank = None
        well = Well(name=wname, x=_nan(wm["x"]), y=_nan(wm["y"]), kb=_nan(wm["kb"]), data=data,
                    tops=tops.get(i, []), meta=dict(wm.get("meta") or {}), unzoned_rank=rank)
        wells.append(well)
        if wm.get("trajectory"):
            s, e = int(bounds[i]), int(bounds[i + 1])
            trajectories[wname] = Trajectory(*(np.array(tcols[c][s:e]) for c in ("md", "x", "y", "tvdss")),
                                             wm["trajectory"])
    curves = [CurveMeta(**{**c, "codes": {int(code): label for code, label in (c.get("codes") or {}).items()}})
              for c in m["curves"].values()]
    meta = dict(m.get("meta") or {})
    src = m.get("sources") or {}
    meta.update({
        "warnings": list(m.get("warnings") or []),
        "sources": Sources(root=src.get("root"), manifest=dict(src.get("manifest") or {})),
        "trajectories": trajectories,
        "polylines": [{"name": p["name"], "closed": p["closed"], "x": np.array(p["x"], dtype=float),
                       "y": np.array(p["y"], dtype=float)} for p in m.get("polylines") or []],
    })
    meta.setdefault("focusZones", [])
    meta.setdefault("zonation", None)
    project = Project(name=m.get("name") or folder.stem, path=str(folder), wells=wells, curves=curves,
                      zones=[Zone(int(z["code"]), z["name"], z.get("color")) for z in m["zones"]], meta=meta)
    project._columns = SampleColumns(names, offsets, cols, present, parent, dmd if "MD" in cols else None)
    if m.get("geometry") and "INCL" in cols and "TVDUNC" in cols:
        project._geometry_token = (tuple(sorted((k2, float(v)) for k2, v in m["geometry"].items())),
                                   getattr(project, "_data_version", 0))
    if m.get("derived"):  # the summary's results, valid for exactly this state (see Project.sample_store)
        from ..model import SampleStore

        project._derived_seed = (SampleStore.key_of(project), {_tuple(k): v for k, v in m["derived"]})
    return project


def _tuple(v):
    return tuple(_tuple(x) for x in v) if isinstance(v, list) else v


# ------------------------------------------------------------------ helpers
def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _nan(v) -> float:
    return math.nan if v is None else float(v)


def _clean(v):
    """JSON-safe copy: NaN / inf -> None, numpy scalars -> Python, dict keys -> str."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, np.ndarray):
        return _clean(v.tolist())
    return v


def _jsonable(v) -> bool:
    try:
        json.dumps(_clean(v), allow_nan=False)
        return True
    except (TypeError, ValueError):
        return False
