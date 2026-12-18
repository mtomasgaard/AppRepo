"""The SimAtlas store: one folder per project, nothing parsed on open.

Layout (format ``simatlas/1``)::

    <name>.simatlas/
      manifest.json                 {"format", "name", "crs", "units", "grid": {nx, ny, nz, nactive}, "runs": [ids]}
      grid/coord.npy                (ny+1, nx+1, 6) f8  pillar top x, y, z, bottom x, y, z (world coordinates)
      grid/zcorn.npy                (nz, ny, nx, 8) f4  corner depths (positive down); corner c = 4*bottom + 2*dj + di
      grid/actnum.npy               (nz, ny, nx) u1
      static/<PROP>.npy             (nactive,) f4 or i4
      runs/<id>/run.json            {"name", "start", "dates": [ISO date per report step], "days": [...]
                                     [, "ensemble": name, "realization": n]}  (realisations of an ensemble)
      runs/<id>/dynamic/<PROP>.npy  (nsteps, nactive) f4
      runs/<id>/summary.arrow       Arrow IPC file: DATE (timestamp[ms]), DAYS (f8), then one f4 column per vector
      runs/<id>/wells.arrow         per well and report step: step, well, type, open, head_i, head_j
      runs/<id>/connections.arrow   per connection and report step: step, well, i, j, k, active, open, order
                                    [+ orat, wrat, grat: surface rates, production > 0, injection < 0 (PLT)]
      runs/<id>/rft.arrow           simulated RFT (optional): well, date, i, j, k, depth, pressure [, swat, sgas]
      observed/rft.arrow            measured RFT (optional): well, date, depth, pressure [, error, i, j, k]

Active cells are numbered in natural order (i fastest, then j, then k), so layer k is one contiguous
range ``layer_offsets[k]:layer_offsets[k+1]`` of the active index and a layer at one report step is
one contiguous slice of a memory-mapped array. i, j, k are 0-based everywhere in the store.

Vector names follow the Eclipse convention ``KEYWORD[:WGNAME][:NUM]``: ``FOPR``, ``WOPR:OP_1``,
``GOPR:FIELD``, ``ROIP:2``, ``BPR:10,12,3`` (1-based i, j, k as in the deck), ``COPR:OP_1:29,28,3``.
History vectors end in H (``WOPRH:OP_1``).

Well types: ``prod``, ``winj`` (water), ``ginj`` (gas), ``oinj`` (oil), ``unknown``.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np

FORMAT = "simatlas/1"
WELL_TYPES = ("prod", "winj", "ginj", "oinj", "unknown")


class StoreError(Exception):
    """A store that cannot be read or written as asked (user-facing message)."""


# --------------------------------------------------------------------------------------------
# Grid
# --------------------------------------------------------------------------------------------


class Grid:
    """Corner-point grid geometry plus the active-cell index (lazy, memory-mapped)."""

    def __init__(self, coord: np.ndarray, zcorn: np.ndarray, actnum: np.ndarray, root: Path | None = None):
        self.coord = coord
        self.zcorn = zcorn
        self.actnum = actnum
        self.nz, self.ny, self.nx = (int(s) for s in actnum.shape)
        if coord.shape != (self.ny + 1, self.nx + 1, 6):
            raise StoreError(f"coord has shape {coord.shape}, expected {(self.ny + 1, self.nx + 1, 6)}")
        if zcorn.shape != (self.nz, self.ny, self.nx, 8):
            raise StoreError(f"zcorn has shape {zcorn.shape}, expected {(self.nz, self.ny, self.nx, 8)}")
        self._root = root
        self._lock = threading.Lock()
        self._cache: dict[str, Any] = {}
        flat = np.asarray(actnum).reshape(-1) > 0
        self.global_index = np.flatnonzero(flat).astype(np.int64)  # active -> global
        self.nactive = int(self.global_index.size)
        counts = np.asarray(actnum > 0).reshape(self.nz, -1).sum(axis=1)
        self.layer_offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)

    # --- index helpers -----------------------------------------------------------------------
    @property
    def ncells(self) -> int:
        return self.nx * self.ny * self.nz

    @property
    def active_index(self) -> np.ndarray:
        """global -> active index (int32, -1 for inactive)."""
        a = self._cache.get("active_index")
        if a is None:
            a = np.full(self.ncells, -1, dtype=np.int32)
            a[self.global_index] = np.arange(self.nactive, dtype=np.int32)
            self._cache["active_index"] = a
        return a

    def ijk(self, active: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """0-based (i, j, k) of active cells (all when ``active`` is None)."""
        g = self.global_index if active is None else self.global_index[np.asarray(active)]
        nxy = self.nx * self.ny
        k = g // nxy
        r = g - k * nxy
        j = r // self.nx
        i = r - j * self.nx
        return i.astype(np.int32), j.astype(np.int32), k.astype(np.int32)

    @property
    def column(self) -> np.ndarray:
        """Column index j * nx + i of every active cell (int32)."""
        c = self._cache.get("column")
        if c is None:
            c = (self.global_index % (self.nx * self.ny)).astype(np.int32)
            self._cache["column"] = c
        return c

    def layer_slice(self, k: int) -> slice:
        return slice(int(self.layer_offsets[k]), int(self.layer_offsets[k + 1]))

    def layer_range(self, k0: int, k1: int) -> slice:
        """Active-index slice for layers k0..k1 inclusive."""
        return slice(int(self.layer_offsets[k0]), int(self.layer_offsets[k1 + 1]))

    # --- geometry ------------------------------------------------------------------------------
    def corners(self, active: np.ndarray | slice | None = None) -> np.ndarray:
        """(n, 8, 3) f8 corner coordinates of the given active cells (corner c = 4*bottom + 2*dj + di)."""
        from .grid import cell_corners

        if active is None:
            g = self.global_index
        else:
            g = self.global_index[active]
        return cell_corners(self.coord, self.zcorn, g, self.nx, self.ny)

    @property
    def centres(self) -> np.ndarray:
        """(nactive, 3) f8 cell centres (mean of the 8 corners); cached beside the store."""
        with self._lock:
            c = self._cache.get("centres")
            if c is not None:
                return c
            c = self._load_derived("centres")
            if c is None:
                from .grid import cell_centres

                c = cell_centres(self.coord, self.zcorn, self.global_index, self.nx, self.ny)
                self._save_derived("centres", c)
            self._cache["centres"] = c
            return c

    @property
    def pillars_vertical(self) -> bool:
        v = self._cache.get("pillars_vertical")
        if v is None:
            c = np.asarray(self.coord)
            v = bool(np.allclose(c[..., 0], c[..., 3], atol=1e-3) and np.allclose(c[..., 1], c[..., 4], atol=1e-3))
            self._cache["pillars_vertical"] = v
        return v

    def pillar_xy(self, k: int | None = None) -> np.ndarray:
        """(ny+1, nx+1, 2) f8 pillar positions at the mean depth of layer k's top (or the grid's middle)."""
        from .grid import pillar_xy_at_layer

        key = f"pillar_xy_{k}"
        p = self._cache.get(key)
        if p is None:
            p = pillar_xy_at_layer(self.coord, self.zcorn, self.actnum, k, vertical=self.pillars_vertical)
            if len(self._cache) < 512:
                self._cache[key] = p
        return p

    @property
    def bbox(self) -> dict:
        b = self._cache.get("bbox")
        if b is None:
            c = np.asarray(self.coord)
            act = np.asarray(self.zcorn)[np.asarray(self.actnum) > 0] if self.nactive else np.zeros((1, 8))
            b = {
                "xmin": float(min(c[..., 0].min(), c[..., 3].min())),
                "xmax": float(max(c[..., 0].max(), c[..., 3].max())),
                "ymin": float(min(c[..., 1].min(), c[..., 4].min())),
                "ymax": float(max(c[..., 1].max(), c[..., 4].max())),
                "zmin": float(np.min(act)),
                "zmax": float(np.max(act)),
            }
            self._cache["bbox"] = b
        return b

    # --- derived-file cache --------------------------------------------------------------------
    def _derived_path(self, name: str) -> Path | None:
        return None if self._root is None else self._root / "grid" / "_derived" / f"{name}.npy"

    def _load_derived(self, name: str) -> np.ndarray | None:
        p = self._derived_path(name)
        if p is not None and p.exists():
            try:
                a = np.load(p, mmap_mode="r")
                if a.shape[0] == self.nactive:
                    return a
            except (OSError, ValueError):
                return None
        return None

    def _save_derived(self, name: str, arr: np.ndarray) -> None:
        p = self._derived_path(name)
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp.npy")
            np.save(tmp, arr)
            os.replace(tmp, p)
        except OSError:
            pass  # read-only store: keep it in memory only


# --------------------------------------------------------------------------------------------
# Runs
# --------------------------------------------------------------------------------------------


class Run:
    """One simulation run: report-step dates, dynamic arrays, summary vectors, wells."""

    def __init__(self, root: Path, run_id: str, nactive: int):
        self.root = root
        self.id = run_id
        meta_path = root / "run.json"
        if not meta_path.exists():
            raise StoreError(f"run {run_id!r}: run.json missing in {root}")
        self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.name = self.meta.get("name") or run_id
        self.dates = [str(d) for d in self.meta.get("dates", [])]
        self.days = np.asarray(self.meta.get("days", []), dtype=np.float64)
        self.nsteps = len(self.dates)
        self.ensemble: str | None = self.meta.get("ensemble") or None  # realisation of an ensemble
        self.realization: int | None = self.meta.get("realization")
        self._nactive = nactive
        self._dyn: dict[str, np.ndarray] = {}
        self._summary = None
        self._wells = None
        self._conns = None
        self._rft = None
        self._cols: dict[str, int] | None = None
        self._vec: dict[str, np.ndarray] = {}
        self._lock = threading.Lock()

    # --- dynamic arrays ------------------------------------------------------------------------
    def dynamic_names(self) -> list[str]:
        d = self.root / "dynamic"
        return sorted(p.stem for p in d.glob("*.npy")) if d.exists() else []

    def dynamic_array(self, name: str) -> np.ndarray:
        """(nsteps, nactive) memory-mapped array of one dynamic property."""
        a = self._dyn.get(name)
        if a is None:
            p = self.root / "dynamic" / f"{name}.npy"
            if not p.exists():
                raise StoreError(f"run {self.id!r} has no dynamic property {name!r}")
            a = np.load(p, mmap_mode="r")
            if a.ndim != 2 or a.shape[1] != self._nactive:
                raise StoreError(f"{p}: shape {a.shape}, expected (nsteps, {self._nactive})")
            self._dyn[name] = a
        return a

    def dynamic(self, name: str, step: int) -> np.ndarray:
        a = self.dynamic_array(name)
        return a[step if step >= 0 else a.shape[0] + step]

    # --- summary -------------------------------------------------------------------------------
    @property
    def summary(self):
        """The summary as a memory-mapped pyarrow Table (None when the run has none)."""
        with self._lock:
            if self._summary is None:
                p = self.root / "summary.arrow"
                if not p.exists():
                    return None
                import pyarrow as pa

                self._summary = pa.ipc.open_file(pa.memory_map(str(p), "r")).read_all()
            return self._summary

    def vector_names(self) -> list[str]:
        t = self.summary
        return [] if t is None else [n for n in t.column_names if n not in ("DATE", "DAYS")]

    def _col_index(self) -> dict[str, int]:
        if self._cols is None:
            t = self.summary
            self._cols = {} if t is None else {n: i for i, n in enumerate(t.column_names)}
        return self._cols

    def vector(self, name: str) -> np.ndarray:
        """A summary vector (cached; read-only numpy array)."""
        v = self._vec.get(name)
        if v is not None:
            return v
        i = self._col_index().get(name)
        if i is None:
            raise StoreError(f"run {self.id!r} has no summary vector {name!r}")
        v = self.summary.column(i).to_numpy(zero_copy_only=False)
        if len(self._vec) < 20000:
            self._vec[name] = v
        return v

    def has_vector(self, name: str) -> bool:
        return name in self._col_index()

    @property
    def summary_days(self) -> np.ndarray:
        t = self.summary
        return np.zeros(0) if t is None else t.column("DAYS").to_numpy()

    @property
    def units(self) -> dict[str, str]:
        t = self.summary
        if t is None or not t.schema.metadata or b"units" not in t.schema.metadata:
            return {}
        return json.loads(t.schema.metadata[b"units"])

    # --- wells ---------------------------------------------------------------------------------
    @property
    def wells(self):
        """pandas DataFrame: step, well, type, open, head_i, head_j (one row per well and report step)."""
        if self._wells is None:
            self._wells = _read_arrow_frame(self.root / "wells.arrow", _WELL_COLUMNS)
        return self._wells

    @property
    def connections(self):
        """pandas DataFrame: step, well, i, j, k, active, open, order [, orat, wrat, grat]."""
        if self._conns is None:
            self._conns = _read_arrow_frame(self.root / "connections.arrow", _CONN_COLUMNS)
        return self._conns

    @property
    def rft(self):
        """pandas DataFrame of simulated RFT points (empty when the run has none)."""
        if self._rft is None:
            self._rft = _read_arrow_frame(self.root / "rft.arrow", _RFT_COLUMNS)
        return self._rft

    def well_names(self) -> list[str]:
        w = self.wells
        return [] if w.empty else list(dict.fromkeys(w["well"].tolist()))


_WELL_COLUMNS = {"step": "i4", "well": "str", "type": "str", "open": "bool", "head_i": "i4", "head_j": "i4"}
_CONN_COLUMNS = {"step": "i4", "well": "str", "i": "i4", "j": "i4", "k": "i4", "active": "i4", "open": "bool", "order": "i4"}
_CONN_OPTIONAL = {"orat": "f4", "wrat": "f4", "grat": "f4"}
_RFT_COLUMNS = {"well": "str", "date": "ts", "i": "i4", "j": "i4", "k": "i4", "depth": "f4", "pressure": "f4"}
_RFT_OPTIONAL = {"swat": "f4", "sgas": "f4"}
_OBS_RFT_COLUMNS = {"well": "str", "date": "ts", "depth": "f4", "pressure": "f4"}
_OBS_RFT_OPTIONAL = {"error": "f4", "i": "i4", "j": "i4", "k": "i4"}


def _read_arrow_frame(path: Path, columns: Mapping[str, str]):
    import pandas as pd

    if not path.exists():
        dt = {"str": "object", "ts": "datetime64[ms]", "f4": "float32"}
        return pd.DataFrame({c: pd.Series(dtype=dt.get(t, t)) for c, t in columns.items()})
    import pyarrow as pa

    return pa.ipc.open_file(pa.memory_map(str(path), "r")).read_all().to_pandas()


# --------------------------------------------------------------------------------------------
# Project
# --------------------------------------------------------------------------------------------


class Project:
    """An open SimAtlas store."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        mpath = self.path / "manifest.json"
        if not mpath.exists():
            raise StoreError(f"{self.path} is not a SimAtlas store (manifest.json missing)")
        self.manifest = json.loads(mpath.read_text(encoding="utf-8"))
        fmt = self.manifest.get("format")
        if fmt != FORMAT:
            raise StoreError(f"{self.path}: format {fmt!r}, this version reads {FORMAT!r}")
        self.name = self.manifest.get("name") or self.path.stem
        g = self.path / "grid"
        self.grid = Grid(
            np.load(g / "coord.npy", mmap_mode="r"),
            np.load(g / "zcorn.npy", mmap_mode="r"),
            np.load(g / "actnum.npy", mmap_mode="r"),
            root=self.path,
        )
        self._static: dict[str, np.ndarray] = {}
        self._obs_rft = None
        self.runs: dict[str, Run] = {}
        for rid in self.manifest.get("runs", []):
            self.runs[rid] = Run(self.path / "runs" / rid, rid, self.grid.nactive)

    def static_names(self) -> list[str]:
        d = self.path / "static"
        return sorted(p.stem for p in d.glob("*.npy")) if d.exists() else []

    def static(self, name: str) -> np.ndarray:
        a = self._static.get(name)
        if a is None:
            p = self.path / "static" / f"{name}.npy"
            if not p.exists():
                raise StoreError(f"no static property {name!r}")
            a = np.load(p, mmap_mode="r")
            if a.shape != (self.grid.nactive,):
                raise StoreError(f"{p}: shape {a.shape}, expected ({self.grid.nactive},)")
            self._static[name] = a
        return a

    def run(self, run_id: str | None = None) -> Run:
        if run_id is None:
            if not self.runs:
                raise StoreError("the project has no runs")
            return next(iter(self.runs.values()))
        r = self.runs.get(run_id)
        if r is None:
            raise StoreError(f"no run {run_id!r} (runs: {', '.join(self.runs) or 'none'})")
        return r

    def ensembles(self) -> dict[str, list[str]]:
        """Ensemble name -> member run ids (by realisation number)."""
        out: dict[str, list[Run]] = {}
        for r in self.runs.values():
            if r.ensemble:
                out.setdefault(r.ensemble, []).append(r)
        return {k: [r.id for r in sorted(v, key=lambda r: (r.realization is None, r.realization or 0, r.id))]
                for k, v in out.items()}

    @property
    def observed_rft(self):
        """pandas DataFrame of measured RFT points: well, date, depth, pressure [, error, i, j, k]."""
        if self._obs_rft is None:
            self._obs_rft = _read_arrow_frame(self.path / "observed" / "rft.arrow", _OBS_RFT_COLUMNS)
        return self._obs_rft

    @property
    def crs(self) -> str | None:
        return self.manifest.get("crs")

    @property
    def units(self) -> str:
        return self.manifest.get("units", "METRIC")


def open_project(path: str | os.PathLike) -> Project:
    return Project(path)


# --------------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------------


def create_project(path: str | os.PathLike, name: str | None = None, *, crs: str | None = None,
                   units: str = "METRIC", overwrite: bool = False) -> Path:
    """Create an empty store folder (manifest only)."""
    p = Path(path)
    if p.exists():
        if not overwrite:
            raise StoreError(f"{p} exists (pass overwrite=True to replace it)")
        if (p / "manifest.json").exists() or not any(p.iterdir()):
            shutil.rmtree(p)
        else:
            raise StoreError(f"{p} exists and is not a SimAtlas store; not removing it")
    p.mkdir(parents=True)
    _write_manifest(p, {"format": FORMAT, "name": name or p.stem, "crs": crs, "units": units, "grid": None, "runs": []})
    return p


def _read_manifest(p: Path) -> dict:
    return json.loads((p / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(p: Path, m: dict) -> None:
    tmp = p / "manifest.json.tmp"
    tmp.write_text(json.dumps(m, indent=1), encoding="utf-8")
    os.replace(tmp, p / "manifest.json")


def _save(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.npy")
    np.save(tmp, arr)
    os.replace(tmp, path)


def write_grid(path: str | os.PathLike, coord: np.ndarray, zcorn: np.ndarray, actnum: np.ndarray) -> None:
    """Write the grid. ``coord`` (ny+1, nx+1, 6), ``zcorn`` (nz, ny, nx, 8), ``actnum`` (nz, ny, nx)."""
    p = Path(path)
    actnum = np.asarray(actnum)
    nz, ny, nx = actnum.shape
    coord = np.ascontiguousarray(coord, dtype=np.float64)  # world coordinates need float64
    zcorn = np.ascontiguousarray(zcorn, dtype=np.float32)
    if coord.shape != (ny + 1, nx + 1, 6) or zcorn.shape != (nz, ny, nx, 8):
        raise StoreError(f"grid arrays do not match: coord {coord.shape}, zcorn {zcorn.shape}, actnum {actnum.shape}")
    g = p / "grid"
    _save(g / "coord.npy", coord)
    _save(g / "zcorn.npy", zcorn)
    _save(g / "actnum.npy", (actnum > 0).astype(np.uint8))
    shutil.rmtree(g / "_derived", ignore_errors=True)
    m = _read_manifest(p)
    m["grid"] = {"nx": int(nx), "ny": int(ny), "nz": int(nz), "nactive": int((actnum > 0).sum())}
    _write_manifest(p, m)


def _nactive(p: Path) -> int:
    g = _read_manifest(p).get("grid")
    if not g:
        raise StoreError("write the grid first (write_grid)")
    return int(g["nactive"])


def _to_active(p: Path, values: np.ndarray) -> np.ndarray:
    """Accept (nactive,), or a full (nz, ny, nx) / (ncells,) array and keep the active cells."""
    values = np.asarray(values)
    n = _nactive(p)
    if values.ndim == 1 and values.size == n:
        return values
    act = np.load(p / "grid" / "actnum.npy", mmap_mode="r").reshape(-1) > 0
    flat = values.reshape(-1)
    if flat.size == act.size:
        return flat[act]
    raise StoreError(f"array of {values.size} values is neither nactive ({n}) nor ncells ({act.size})")


def write_static(path: str | os.PathLike, name: str, values: np.ndarray) -> None:
    """Write one static property (active cells, or a full grid array that is reduced to them)."""
    p = Path(path)
    v = _to_active(p, values)
    dtype = np.int32 if np.issubdtype(v.dtype, np.integer) or v.dtype == bool else np.float32
    _save(p / "static" / f"{_safe(name)}.npy", v.astype(dtype))


def _safe(name: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if (c in bad or ord(c) < 32) else c for c in name.strip())
    if not out or out in (".", ".."):
        raise StoreError(f"invalid property name {name!r}")
    return out


def _iso_dates(dates: Iterable[Any]) -> list[str]:
    import pandas as pd

    return [pd.Timestamp(d).strftime("%Y-%m-%d") for d in dates]


class DynamicWriter:
    """Write a (nsteps, nactive) dynamic property one report step at a time (bounded memory)::

        with store.DynamicWriter(path, "base", "PRESSURE", nsteps) as w:
            for t in range(nsteps):
                w[t] = pressure_at(t)        # (nactive,) or a full-grid array
    """

    def __init__(self, path: str | os.PathLike, run_id: str, name: str, nsteps: int):
        from numpy.lib.format import open_memmap

        self._p = Path(path)
        self._n = _nactive(self._p)
        self._final = self._p / "runs" / run_id / "dynamic" / f"{_safe(name)}.npy"
        self._final.parent.mkdir(parents=True, exist_ok=True)
        self._tmp = self._final.with_name(self._final.stem + ".tmp.npy")
        self._mm = open_memmap(self._tmp, mode="w+", dtype=np.float32, shape=(int(nsteps), self._n))

    def __setitem__(self, step: int, values: np.ndarray) -> None:
        self._mm[step] = _to_active(self._p, values) if np.asarray(values).size != self._n else values

    def close(self) -> None:
        if self._mm is not None:
            self._mm.flush()
            del self._mm
            self._mm = None
            os.replace(self._tmp, self._final)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.close()
        else:
            self._mm = None
            try:
                os.remove(self._tmp)
            except OSError:
                pass


def write_run(path: str | os.PathLike, run_id: str, *, dates: Iterable[Any], name: str | None = None,
              dynamic: Mapping[str, np.ndarray] | None = None, summary: Any = None,
              wells: Any = None, connections: Any = None, start: Any = None,
              units: Mapping[str, str] | None = None, extra: Mapping[str, Any] | None = None) -> None:
    """Write (or replace) a run.

    ``dates``: one date per report step. ``dynamic``: {name: (nsteps, nactive) or (nsteps, ncells)}.
    ``summary``: DataFrame or {column: array} with a ``DATE`` column (or ``DAYS``) plus vectors.
    ``wells`` / ``connections``: DataFrames with the columns of :class:`Run`.
    """
    import pandas as pd

    p = Path(path)
    _safe(run_id)
    rdir = p / "runs" / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    iso = _iso_dates(dates)
    start_ts = pd.Timestamp(start) if start is not None else (pd.Timestamp(iso[0]) if iso else None)
    days = [float((pd.Timestamp(d) - start_ts).days) for d in iso] if start_ts is not None else []
    meta = {"name": name or run_id, "start": start_ts.strftime("%Y-%m-%d") if start_ts is not None else None,
            "dates": iso, "days": days}
    if extra:
        meta.update(dict(extra))
    (rdir / "run.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    for prop, arr in (dynamic or {}).items():
        arr = np.asarray(arr)
        if arr.shape[0] != len(iso):
            raise StoreError(f"dynamic {prop!r}: {arr.shape[0]} steps but {len(iso)} dates")
        with DynamicWriter(p, run_id, prop, len(iso)) as w:
            for t in range(len(iso)):
                w[t] = arr[t]
    if summary is not None:
        write_summary(p, run_id, summary, start=start_ts, units=units)
    if wells is not None:
        _write_frame(rdir / "wells.arrow", wells, _WELL_COLUMNS)
    if connections is not None:
        _write_frame(rdir / "connections.arrow", connections, _CONN_COLUMNS, _CONN_OPTIONAL)
    m = _read_manifest(p)
    if run_id not in m["runs"]:
        m["runs"].append(run_id)
    _write_manifest(p, m)


def write_summary(path: str | os.PathLike, run_id: str, summary: Any, *, start: Any = None,
                  units: Mapping[str, str] | None = None) -> None:
    import pandas as pd
    import pyarrow as pa

    df = summary if isinstance(summary, pd.DataFrame) else pd.DataFrame(dict(summary))
    cols: dict[str, Any] = {}
    if "DATE" in df.columns:
        date = pd.to_datetime(df["DATE"])
        st = pd.Timestamp(start) if start is not None else date.iloc[0]
        days = (date - st).dt.total_seconds().to_numpy() / 86400.0
    elif "DAYS" in df.columns:
        if start is None:
            raise StoreError("summary has DAYS but no DATE: pass start=")
        days = df["DAYS"].to_numpy(dtype=np.float64)
        date = pd.Timestamp(start) + pd.to_timedelta(days, unit="D")
    else:
        raise StoreError("summary needs a DATE or DAYS column")
    cols["DATE"] = pa.array(pd.DatetimeIndex(date).as_unit("ms"), type=pa.timestamp("ms"))
    cols["DAYS"] = pa.array(np.asarray(days, dtype=np.float64))
    for c in df.columns:
        if c in ("DATE", "DAYS"):
            continue
        cols[str(c)] = pa.array(np.asarray(df[c], dtype=np.float32))
    table = pa.table(cols)
    meta = {b"units": json.dumps(dict(units or {})).encode()}
    table = table.replace_schema_metadata(meta)
    out = Path(path) / "runs" / run_id / "summary.arrow"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with pa.OSFile(str(tmp), "wb") as f, pa.ipc.new_file(f, table.schema) as w:
        w.write_table(table)
    os.replace(tmp, out)


def write_rft(path: str | os.PathLike, run_id: str, frame: Any) -> None:
    """Simulated RFT of a run: well, date, i, j, k (0-based), depth, pressure [, swat, sgas]."""
    rdir = Path(path) / "runs" / _safe(run_id)
    if not rdir.exists():
        raise StoreError(f"no run {run_id!r}: write the run first")
    _write_frame(rdir / "rft.arrow", frame, _RFT_COLUMNS, _RFT_OPTIONAL)


def write_observed_rft(path: str | os.PathLike, frame: Any) -> None:
    """Measured RFT points for the project: well, date, depth (TVD), pressure [, error, i, j, k]."""
    d = Path(path) / "observed"
    d.mkdir(parents=True, exist_ok=True)
    _write_frame(d / "rft.arrow", frame, _OBS_RFT_COLUMNS, _OBS_RFT_OPTIONAL)


def _write_frame(path: Path, frame: Any, columns: Mapping[str, str], optional: Mapping[str, str] | None = None) -> None:
    import pandas as pd
    import pyarrow as pa

    df = frame if isinstance(frame, pd.DataFrame) else pd.DataFrame(dict(frame))
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise StoreError(f"{path.name}: missing columns {missing}")
    arrays = {}
    cols = {**columns, **{c: t for c, t in (optional or {}).items() if c in df.columns}}
    for c, t in cols.items():
        if t == "str":
            arrays[c] = pa.array(df[c].astype(str).tolist(), type=pa.string())
        elif t == "bool":
            arrays[c] = pa.array(df[c].astype(bool).to_numpy())
        elif t == "ts":
            arrays[c] = pa.array(pd.DatetimeIndex(pd.to_datetime(df[c])).as_unit("ms"), type=pa.timestamp("ms"))
        elif t == "f4":
            arrays[c] = pa.array(df[c].to_numpy(dtype=np.float32))
        else:
            arrays[c] = pa.array(df[c].to_numpy(dtype=np.int32))
    table = pa.table(arrays)
    tmp = path.with_suffix(".tmp")
    with pa.OSFile(str(tmp), "wb") as f, pa.ipc.new_file(f, table.schema) as w:
        w.write_table(table)
    os.replace(tmp, path)


@dataclass
class StoreSummary:
    path: str
    name: str
    grid: dict
    runs: list[str]


def describe(path: str | os.PathLike) -> StoreSummary:
    m = _read_manifest(Path(path))
    return StoreSummary(str(path), m.get("name"), m.get("grid") or {}, list(m.get("runs", [])))
