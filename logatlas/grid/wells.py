"""Logs vs grid: blocked wells, vertical profiles and log/grid distribution comparison.

Depth convention: well samples carry ``TVDSS`` (metres, positive down) and the
grid stores ``Z`` as TVDSS positive down, so samples are located with their
``(X, Y, TVDSS)`` unchanged. Samples without coordinates, outside the grid, or
inside an inactive cell are counted and reported, never silently dropped.
"""

from __future__ import annotations

import os
import threading
import warnings
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from ..analysis.stats import weighted_quantiles  # the one percentile definition (Hazen) used everywhere
from ..model import NO_ZONE, Filter, Project
from .model import XTGEO_LOCK, GridError, GridModel, GridProp, require_xtgeo

# Upscaling method reported with every blocked-well result.
BLOCKING_METHOD = {
    "continuous": "mean of the samples in the cell weighted by along-hole sample length (DMD): arithmetic by "
                  "default, geometric for log-scale curves (permeability, resistivity), selectable per curve "
                  "(arithmetic | geometric | harmonic; geometric and harmonic use positive values only)",
    "discrete": "code with the largest along-hole length (DMD) in the cell; ties -> smallest code",
    "bias": "none (no facies or zone bias; every valid sample in the cell counts)",
    "cellAssignment": "a sample belongs to the cell containing its (X, Y, TVDSS) point",
}


# ------------------------------------------------------------------- locating
def locate(model: GridModel, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    """0-based ``(n, 3)`` int cell indices of points (TVDSS positive down); -1 rows
    where the point has no coordinates or lies outside every cell (active or not)."""
    xtgeo = require_xtgeo()
    x, y, z = (np.asarray(a, dtype=np.float64) for a in (x, y, z))
    out = np.full((x.size, 3), -1, dtype=np.int64)
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    if not ok.any():
        return out
    sel = np.flatnonzero(ok)
    fast = _locate_compiled(model, x[sel], y[sel], z[sel])
    if fast is not None:
        out[sel] = fast
        return out
    # In chunks: xtgeo builds several full-size work tables per call, which for all samples of a
    # large field (tens of millions) exhausted memory. Each point is located independently.
    for a in range(0, sel.size, LOCATE_CHUNK):
        part = sel[a : a + LOCATE_CHUNK]
        with XTGEO_LOCK:  # xtgeo's core is not thread-safe (see grid.model.XTGEO_LOCK)
            pts = xtgeo.Points(pd.DataFrame({"X_UTME": x[part], "Y_UTMN": y[part], "Z_TVDSS": z[part]}))
            res = model.xgrid.get_ijk_from_points(
                pts, activeonly=False, zerobased=True, dataframe=True, includepoints=False, method="spatial"
            )
        ijk = np.array(res[["IX", "JY", "KZ"]].to_numpy(), dtype=np.int64)
        ijk[(ijk < 0).any(axis=1)] = -1
        out[part] = ijk
    return out


LOCATE_CHUNK = 2_000_000


def _compiled_locator() -> bool:
    from .. import kernels

    return kernels.get("cells") is not None


def _locate_compiled(model: GridModel, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray | None:
    """xtgeo's cells from the compiled locator (:mod:`logatlas.kernels.cells`), or None when the
    kernels are off / not ready or the grid's arrays are not in the expected layout. Points the
    kernel leaves undecided (within 1e-6 of a face in trilinear coordinates, or in an unusual
    cell) are decided by xtgeo's own point-in-cell test, cell by cell in xtgeo's order."""
    from .. import kernels

    fns = kernels.get("cells")
    if fns is None:
        return None
    from ..kernels.cells import Index

    ix = model.__dict__.get("_cell_index")
    if ix is None:
        xg = model.xgrid
        with XTGEO_LOCK:
            try:
                xg._set_xtgformat2()
                coords = np.ascontiguousarray(xg._coordsv, dtype=np.float64)
                zcorn = np.ascontiguousarray(xg._zcornsv, dtype=np.float32)
            except AttributeError:
                return None
        ncol, nrow, nlay = int(xg.ncol), int(xg.nrow), int(xg.nlay)
        if coords.shape != (ncol + 1, nrow + 1, 6) or zcorn.shape != (ncol + 1, nrow + 1, nlay + 1, 4):
            return None
        ix = (coords, zcorn, Index(coords, zcorn, (fns["column_boxes"], fns["bucket"])))
        model.__dict__["_cell_index"] = ix
    coords, zcorn, index = ix
    nrow, nlay = zcorn.shape[1] - 1, zcorn.shape[2] - 1
    lin = np.empty(x.size, dtype=np.int64)
    fns["locate"](coords, zcorn, index.colbox, index.monotone, index.bins, index.binstart, index.bincols,
                  np.ascontiguousarray(x), np.ascontiguousarray(y), np.ascontiguousarray(z), lin)
    undecided = np.flatnonzero(lin == -2)
    if undecided.size:
        _decide_with_xtgeo(model, fns, ix, x, y, z, lin, undecided)
    ijk = np.full((x.size, 3), -1, dtype=np.int64)
    hit = lin >= 0
    ijk[hit, 0] = lin[hit] // (nrow * nlay)
    ijk[hit, 1] = (lin[hit] // nlay) % nrow
    ijk[hit, 2] = lin[hit] % nlay
    model.__dict__["_cell_undecided"] = model.__dict__.get("_cell_undecided", 0) + int(undecided.size)
    return ijk


def _decide_with_xtgeo(model, fns, ix, x, y, z, lin, undecided) -> None:
    """Points the compiled locator left undecided (``lin == -2``), in place, in batch order, as
    xtgeo's locator decides them: it tries the cell of the last point it placed first (within one
    xtgeo call: a chunk of ``LOCATE_CHUNK`` points), then the candidate cells in (i, j, k) order;
    each candidate the kernel could not decide is put to xtgeo's own point-in-hexahedron test
    (``Optimized``, the one its locator uses). This is what makes a point on a face shared by two
    cells get the same one of the two as before."""
    import xtgeo._internal as xi

    coords, zcorn, index = ix
    nrow, nlay = zcorn.shape[1] - 1, zcorn.shape[2] - 1
    cap = 4096
    ccell, cstat, cn = np.empty(cap, dtype=np.int64), np.empty(cap, dtype=np.int8), np.empty((8, 3))
    found = lin >= 0
    last_found = np.where(found, np.arange(lin.size), -1)
    np.maximum.accumulate(last_found, out=last_found)  # index of the last placed point up to each point
    recent = -1  # the last undecided point resolved into a cell
    with XTGEO_LOCK:
        method = xi.geometry.Optimized

        def inside(pt, c):
            # the corners as xtgeo computes them (bit for bit: tests/test_kernels.py)
            fns["corners"](coords, zcorn, c // (nrow * nlay), (c // nlay) % nrow, c % nlay, cn)
            return xi.grid3d.is_point_in_cell(pt, xi.grid3d.CellCorners(cn.ravel().copy()), method)

        for p in undecided:
            m = fns["candidates"](coords, zcorn, index.colbox, index.monotone, index.bins, index.binstart, index.bincols,
                                  float(x[p]), float(y[p]), float(z[p]), ccell, cstat, cn, True)
            if m > cap:
                raise RuntimeError("too many candidate cells")  # never seen
            cand = {int(ccell[q]): int(cstat[q]) for q in range(m)}
            pt = xi.xyz.Point(float(x[p]), float(y[p]), float(z[p]))
            prev = last_found[p - 1] if p > 0 else -1
            if recent > prev:
                prev = recent
            hint = int(lin[prev]) if prev >= 0 and prev // LOCATE_CHUNK == p // LOCATE_CHUNK else -1
            res = -1
            if hint in cand and (cand[hint] == 1 or inside(pt, hint)):
                res = hint
            else:
                for c in (int(ccell[q]) for q in range(m)):
                    if c != hint and (cand[c] == 1 or inside(pt, c)):
                        res = c
                        break
            lin[p] = res
            if res >= 0:
                recent = p


def locate_rows(model: GridModel, project: Project, rows: np.ndarray) -> np.ndarray:
    """:func:`locate` for rows of the project's sample store (global row indices), memoised.

    A sample's cell depends only on its position and the grid, so each row is located
    once per (grid, well data) and remembered on the grid model; requests then pay only
    for rows they are the first to need. Same answers as calling :func:`locate` on the
    rows' coordinates.
    """
    store = project.sample_store()
    with _LOCATE_LOCK:
        memo = model.__dict__.get("_row_cells")
        if memo is not None and memo[0] is not store and store.same_positions(memo[0]):
            memo = (store, memo[1])  # rebuilt store, same sample positions: locations still hold
            model.__dict__["_row_cells"] = memo
        if memo is None or memo[0] is not store:
            stored = _cell_cache_load(model, store)
            memo = (store, stored if stored is not None else np.full((store.n, 3), -2, dtype=np.int32))
            model.__dict__["_row_cells"] = memo
            if stored is not None:
                model.__dict__["_row_cells_saved"] = stored
        cells = memo[1]
        rows = np.asarray(rows, dtype=np.int64)
        todo = rows[cells[rows, 0] == -2]
        if todo.size and _compiled_locator():
            # the compiled locator places every row in one batch (a few seconds at 12 M samples):
            # the batch, and with it the cell a point on a shared face gets, then never depends on
            # which view asked first
            todo = np.flatnonzero(cells[:, 0] == -2)
        if todo.size:
            if todo.size > 1 and not (todo[1:] > todo[:-1]).all():  # usually sorted and unique already
                todo = np.unique(todo)  # (numpy's hash-based unique: ~5 s for 12 M rows)
            x, y, z = store.column("X")[todo], store.column("Y")[todo], store.column("TVDSS")[todo]
            # a point outside the box around every cell corner is in no cell: only the rest go to
            # xtgeo (most samples of a field are logged above or below the modelled interval)
            near = _inside_bounds(model, x, y, z)
            cells[todo[~near]] = -1
            if near.any():
                cells[todo[near]] = locate(model, x[near], y[near], z[near])
                # xtgeo keeps a search structure of several GB (about 0.4 KB per cell) on the grid
                # after locating; the locations are remembered here, so let it go (rebuilt, ~5 s
                # for 10 M cells, only when new samples need locating)
                with XTGEO_LOCK:
                    if getattr(model.xgrid, "_grid_cpp", None) is not None:
                        model.xgrid._grid_cpp = None
        return cells[rows].astype(np.int64)


_LOCATE_LOCK = threading.Lock()


# ----------------------------------------------- cell locations kept on disk, located ahead
CELL_CACHE_VERSION = 1  # bump when locating changes
CELL_CACHE_KEEP = 4


def _cell_cache_key(model: GridModel, store) -> str | None:
    """Validity of stored locations: the grid file (path, size, modification time), the grid's
    dimensions, the locator version and every sample position (a digest of X, Y, TVDSS)."""
    import hashlib
    import os

    path = model.geometry_file
    if not path or not os.path.isfile(path):
        return None
    st = os.stat(path)
    digest = store.__dict__.get("_position_digest")
    if digest is None:
        h = hashlib.blake2b(digest_size=16)
        h.update(np.int64(store.n).tobytes())
        for c in ("X", "Y", "TVDSS"):
            h.update(np.ascontiguousarray(store.column(c), dtype=np.float64).tobytes())
        digest = store.__dict__["_position_digest"] = h.hexdigest()
    raw = f"{CELL_CACHE_VERSION}|{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}|{model.dims}|{digest}"
    return hashlib.blake2b(raw.encode(), digest_size=16).hexdigest()


def _cell_cache_dir():
    from ..io.cache import cache_dir

    d = cache_dir()
    return None if d is None else d.parent / "cells" if d.name == "projects" else d / "cells"


def _cell_cache_load(model: GridModel, store) -> np.ndarray | None:
    """Locations of every store row from an earlier session (a miss is None, never an error)."""
    d = _cell_cache_dir()
    if d is None:
        return None
    try:
        key = _cell_cache_key(model, store)
        f = d / f"{key}.npy"
        if key is None or not f.is_file():
            return None
        cells = np.load(f, allow_pickle=False)
        if cells.shape != (store.n, 3) or cells.dtype != np.int32:
            return None
        os.utime(f)
        return np.array(cells)  # writable (rows located later are filled in)
    except Exception:  # noqa: BLE001 - a damaged entry is a miss
        return None


def _cell_cache_store(model: GridModel, store, cells: np.ndarray) -> None:
    d = _cell_cache_dir()
    if d is None or (cells == -2).any():
        return
    try:
        key = _cell_cache_key(model, store)
        if key is None:
            return
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{key}.tmp.npy"
        np.save(tmp, cells, allow_pickle=False)
        os.replace(tmp, d / f"{key}.npy")
        old = sorted(d.glob("*.npy"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in old[CELL_CACHE_KEEP:]:
            p.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001 - caching is an optimisation
        import logging

        logging.getLogger(__name__).info("cell locations not cached: %s", exc)


def prelocate(model: GridModel, project: Project) -> bool:
    """Locate every sample of the project in the grid (or read the locations kept from an
    earlier session) and keep them on disk: run in the background after a grid is loaded, so
    Grid QC and modelling find them ready. Only with the compiled locator (xtgeo's needs GB of
    memory for a large grid); ``LOGATLAS_PRELOCATE=0`` turns it off. Returns whether it ran."""
    import os

    from .. import kernels

    if os.environ.get("LOGATLAS_PRELOCATE", "1").strip().lower() in ("0", "off", "false", "no"):
        return False
    if kernels.require("cells") is None:  # waits for a compilation in flight (this is a background thread)
        return False
    if project.grid is not model:
        return False
    store = project.sample_store()
    locate_rows(model, project, np.arange(store.n))
    memo = model.__dict__.get("_row_cells")
    if memo is not None and memo[0] is store and model.__dict__.get("_row_cells_saved") is not memo[1]:
        _cell_cache_store(model, store, memo[1])
        model.__dict__["_row_cells_saved"] = memo[1]
    return True


def _inside_bounds(model: GridModel, x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Points inside the axis-aligned box of all cell corners (active or not), with a margin."""
    b = model.__dict__.get("_corner_box")
    if b is None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            b = (float(np.nanmin(model.X)) + model.origin[0], float(np.nanmax(model.X)) + model.origin[0],
                 float(np.nanmin(model.Y)) + model.origin[1], float(np.nanmax(model.Y)) + model.origin[1],
                 float(np.nanmin(model.Z)), float(np.nanmax(model.Z)))
        model.__dict__["_corner_box"] = b
    pad = 1.0  # metres: float32 corners against float64 points
    with np.errstate(invalid="ignore"):
        return ((x >= b[0] - pad) & (x <= b[1] + pad) & (y >= b[2] - pad) & (y <= b[3] + pad)
                & (z >= b[4] - pad) & (z <= b[5] + pad))


# -------------------------------------------------------------- blocked wells
@dataclass
class Blocked:
    """Blocked-well table (one row per (well, cell) pair) plus location statistics."""

    cells: pd.DataFrame  # WELL, I, J, K (0-based), MD, MD_TOP, MD_BASE, X, Y, TVDSS, N, LOG_ZONE, GRID_ZONE, curves...
    location: dict
    zone_agreement: dict
    sample_cells: pd.DataFrame  # per located sample: WELL, I, J, K, ZONE(log), DMD, curves (active cells only)
    methods: dict = field(default_factory=dict)  # averaging method per continuous curve


AVERAGING_METHODS = ("arithmetic", "geometric", "harmonic")


def default_averaging(project: Project, curve: str) -> str:
    """Blocking average for ``curve``: geometric for log-scale curves (permeability, resistivity), else arithmetic.

    Petrel's "Scale up well logs" offers the same choice; geometric is the usual
    one for horizontal permeability, whose values span decades.
    """
    from ..analysis.stats import is_log_curve

    meta = project.curves.get(curve)
    return "geometric" if meta is not None and meta.kind != "discrete" and is_log_curve(meta) else "arithmetic"


def averaging_methods(project: Project, curves: list[str], methods: dict[str, str] | None = None) -> dict[str, str]:
    """Averaging method of every continuous curve: ``methods`` overrides over :func:`default_averaging`."""
    out = {}
    for c in curves:
        meta = project.curves.get(c)
        if meta is None or meta.kind == "discrete":
            continue
        m = (methods or {}).get(c) or default_averaging(project, c)
        if m not in AVERAGING_METHODS:
            raise GridError(f"Unknown averaging method {m!r} for {c}; use one of {', '.join(AVERAGING_METHODS)}.")
        out[c] = m
    return out


def block_wells(
    model: GridModel, project: Project, curves: list[str], flt: Filter | None = None,
    methods: dict[str, str] | None = None,
) -> Blocked:
    """Upscale log ``curves`` into the grid cells the wells penetrate.

    Samples passing ``flt`` are located in the grid; samples in active cells are
    grouped per (well, cell) and averaged (see :data:`BLOCKING_METHOD`), with
    the per-curve averaging of :func:`averaging_methods` (``methods`` maps a
    curve to "arithmetic" | "geometric" | "harmonic"; ``Blocked.methods``
    reports what was used). A well that leaves and re-enters a cell
    contributes one blocked value for that cell.
    """
    curves = [c for c in dict.fromkeys(curves) if c in project.curves]
    used = averaging_methods(project, curves, methods)
    flt = flt or Filter()
    with _BLOCKING_LOCK:  # one at a time: each holds the located samples of a whole field
        return _block_wells(model, project, curves, flt, used)


_BLOCKING_LOCK = threading.Lock()


def _block_wells(model: GridModel, project: Project, curves: list[str], flt: Filter, used: dict) -> Blocked:
    store = project.sample_store()
    rows, values = store.select(list(dict.fromkeys(curves + flt.extra_columns)), flt)
    if rows.size == 0:
        s, rows = store.table_rows(curves, flt)
        sel = None
    else:
        sel = rows
    n_total = rows.size
    ijk = locate_rows(model, project, rows)
    xyz = np.column_stack([store.column(c)[rows] for c in ("X", "Y", "TVDSS")]).astype(float)
    no_xyz = ~np.isfinite(xyz).all(axis=1)
    inside = ijk[:, 0] >= 0
    active = np.zeros(n_total, dtype=bool)
    active[inside] = model.active[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
    # counted in the filter bar's units (UX-17 / B-05): samples with a value of a blocked curve,
    # not every row of the well paths (rows without any log value were counted before)
    if curves:
        has = np.zeros(n_total, dtype=bool)
        for c in curves:
            has |= ~np.isnan(values(c, rows))
    else:
        has = np.ones(n_total, dtype=bool)
    location = {
        "nSamples": int(has.sum()),
        "nActive": int((active & has).sum()),
        "nInactive": int((inside & ~active & has).sum()),
        "nOutside": int((~inside & ~no_xyz & has).sum()),
        "nNoCoordinates": int((no_xyz & has).sum()),
    }
    # the table of the located samples only (not of every filtered sample of the field)
    sc = store.build(rows[active], curves, flt, values) if sel is not None else s.loc[active].reset_index(drop=True)
    sc["I"], sc["J"], sc["K"] = (ijk[active, a] for a in range(3))
    sc["GRID_ZONE"] = _grid_zone_codes(model, sc["K"].to_numpy())
    agreement = _zone_agreement(model, project, sc)

    cells = _aggregate(project, sc, curves, model.dims, used)
    return Blocked(cells, location, agreement, sc, used)


def _grid_zone_codes(model: GridModel, k: np.ndarray) -> np.ndarray:
    """Project zone code of the grid zone of layer ``k`` (NO_ZONE where unmapped)."""
    lut = np.array([z.code if z.code is not None else NO_ZONE for z in model.zones] + [NO_ZONE])
    return lut[model.layer_zone[k]] if k.size else np.zeros(0, dtype=int)


def _zone_agreement(model: GridModel, project: Project, sc: pd.DataFrame) -> dict:
    """Fraction of located samples whose log zone equals the zone of their grid cell.

    Only samples whose log zone is one of the grid's mapped zones count.
    """
    mapped = [z for z in model.zones if z.code is not None]
    if not mapped:
        return {"n": 0, "nAgree": 0, "fraction": None, "byZone": []}
    log_zone = sc["ZONE"].to_numpy()
    grid_zone = sc["GRID_ZONE"].to_numpy()
    by_zone = []
    for z in mapped:
        m = log_zone == z.code
        n = int(m.sum())
        agree = int((grid_zone[m] == z.code).sum())
        by_zone.append({"zone": z.name, "n": n, "nAgree": agree, "fraction": agree / n if n else None})
    n = sum(b["n"] for b in by_zone)
    agree = sum(b["nAgree"] for b in by_zone)
    return {"n": n, "nAgree": agree, "fraction": agree / n if n else None, "byZone": by_zone}


def _aggregate(project: Project, sc: pd.DataFrame, curves: list[str], dims,
               methods: dict[str, str] | None = None) -> pd.DataFrame:
    cols = ["WELL", "I", "J", "K", "MD", "MD_TOP", "MD_BASE", "X", "Y", "TVDSS", "N",
            "LOG_ZONE", "GRID_ZONE", *curves]
    if sc.empty:
        return pd.DataFrame({c: pd.Series(dtype=float) for c in cols})
    nc, nr, nl = dims
    well_code = sc["WELL"].cat.codes.to_numpy().astype(np.int64)
    key = ((well_code * nc + sc["I"].to_numpy()) * nr + sc["J"].to_numpy()) * nl + sc["K"].to_numpy()
    # group in order of first appearance along each well (MD order)
    uniq, first, inv = np.unique(key, return_index=True, return_inverse=True)
    order = np.argsort(first, kind="stable")
    rank = np.empty_like(order)
    rank[order] = np.arange(order.size)
    g = rank[inv]
    ng = uniq.size
    w = sc["DMD"].to_numpy(dtype=float)
    rows = sc.iloc[first[order]]
    md = sc["MD"].to_numpy(dtype=float)
    out = {
        "WELL": rows["WELL"].to_numpy(),
        "I": rows["I"].to_numpy(),
        "J": rows["J"].to_numpy(),
        "K": rows["K"].to_numpy(),
        "MD": _wmean(md, w, g, ng),
        "MD_TOP": _group_extreme(md, g, ng, np.minimum, np.inf),
        "MD_BASE": _group_extreme(md, g, ng, np.maximum, -np.inf),
        "X": _wmean(sc["X"].to_numpy(dtype=float), w, g, ng),
        "Y": _wmean(sc["Y"].to_numpy(dtype=float), w, g, ng),
        "TVDSS": _wmean(sc["TVDSS"].to_numpy(dtype=float), w, g, ng),
        "N": np.bincount(g, minlength=ng),
        "LOG_ZONE": _group_mode(sc["ZONE"].to_numpy(dtype=float), w, g, ng, ignore=NO_ZONE),
        "GRID_ZONE": rows["GRID_ZONE"].to_numpy(),
    }
    for c in curves:
        v = sc[c].to_numpy(dtype=float)
        meta = project.curves.get(c)
        if meta is not None and meta.kind == "discrete":
            out[c] = _group_mode(v, w, g, ng)
        else:
            out[c] = _wmean(v, w, g, ng, (methods or {}).get(c, "arithmetic"))
    df = pd.DataFrame(out)
    df["WELL"] = pd.Categorical(df["WELL"], categories=list(project.wells))
    df["LOG_ZONE"] = np.where(np.isfinite(df["LOG_ZONE"]), df["LOG_ZONE"], NO_ZONE).astype(int)
    return df[cols]


def _wmean(v: np.ndarray, w: np.ndarray, g: np.ndarray, ng: int, method: str = "arithmetic") -> np.ndarray:
    """Weighted mean of ``v`` per group: arithmetic, geometric or harmonic (the last two over v > 0)."""
    ok = np.isfinite(v) & (w > 0)
    if method != "arithmetic":
        ok &= v > 0
    with np.errstate(invalid="ignore", divide="ignore"):
        safe = np.where(ok, v, 1.0)
        t = {"arithmetic": v, "geometric": np.log(safe), "harmonic": 1.0 / safe}[method]
        num = np.bincount(g[ok], t[ok] * w[ok], ng)
        den = np.bincount(g[ok], w[ok], ng)
        m = np.where(den > 0, num / den, np.nan)
        if method == "geometric":
            return np.exp(m)
        if method == "harmonic":
            return 1.0 / m
        return m


def _group_extreme(v: np.ndarray, g: np.ndarray, ng: int, ufunc, init: float) -> np.ndarray:
    out = np.full(ng, init)
    ufunc.at(out, g, v)
    return out


def _group_mode(v: np.ndarray, w: np.ndarray, g: np.ndarray, ng: int, ignore: int | None = None) -> np.ndarray:
    ok = np.isfinite(v) & (w > 0)
    if ignore is not None:
        ok &= v != ignore
    best = np.full(ng, np.nan)
    best_w = np.zeros(ng)
    for c in np.unique(v[ok]):
        m = ok & (v == c)
        cw = np.bincount(g[m], w[m], ng)
        better = cw > best_w
        best[better] = c
        best_w[better] = cw[better]
    return best


# ------------------------------------------------------------------ statistics
def wstats(v: np.ndarray, w: np.ndarray | None = None) -> dict:
    """n, mean, std, min, p10, p50, p90, max of finite values, optionally weighted.

    Percentiles are those of ``analysis.stats.weighted_quantiles`` (Hazen, type 5), so the
    logs-vs-grid comparison and the statistics panel agree."""
    v = np.asarray(v, dtype=float)
    w = np.ones_like(v) if w is None else np.asarray(w, dtype=float)
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    v, w = v[ok], w[ok]
    keys = ("mean", "std", "min", "p10", "p50", "p90", "max")
    if v.size == 0:
        return {"n": 0, **{k: None for k in keys}}
    mean = float(np.average(v, weights=w))
    std = float(np.sqrt(np.average((v - mean) ** 2, weights=w)))
    p10, p50, p90 = (float(q) for q in weighted_quantiles(v, w, [0.1, 0.5, 0.9]))
    return {"n": int(v.size), "mean": mean, "std": std, "min": float(v.min()),
            "p10": p10, "p50": p50, "p90": p90, "max": float(v.max())}


def histogram(v: np.ndarray, w: np.ndarray | None, edges: np.ndarray) -> dict:
    """Fraction of (weighted) values per bin and the CDF at every edge."""
    v = np.asarray(v, dtype=float)
    w = np.ones_like(v) if w is None else np.asarray(w, dtype=float)
    ok = np.isfinite(v) & (w > 0)
    v, w = v[ok], w[ok]
    total = w.sum()
    counts, _ = np.histogram(np.clip(v, edges[0], edges[-1]), bins=edges, weights=w)
    frac = counts / total if total > 0 else counts * 0.0
    cdf = np.concatenate([[0.0], np.cumsum(frac)])
    return {"fraction": frac.astype(np.float32), "cdf": cdf.astype(np.float32)}


def proportions(v: np.ndarray, w: np.ndarray | None, codes: list[int]) -> dict:
    v = np.asarray(v, dtype=float)
    w = np.ones_like(v) if w is None else np.asarray(w, dtype=float)
    ok = np.isfinite(v) & (w > 0)
    v, w = v[ok], w[ok]
    total = w.sum()
    return {
        "n": int(v.size),
        "fraction": [float(w[v == c].sum() / total) if total > 0 else None for c in codes],
    }


# ------------------------------------------------------------------- selections
def grid_cell_mask(model: GridModel, zones: list[str] | None, flt: Filter) -> tuple[np.ndarray, list[str]]:
    """Active cells in the selected grid zones, with the filter's TVDSS range and any
    cutoffs/discrete selections that have a linked grid property applied.

    Returns the mask and notes about filter parts that could not be applied to cells.
    """
    mask = model.active.copy()
    notes: list[str] = []
    if zones is not None:
        if not model.zones:
            raise GridError(
                "The grid has no zone mapping, so a zone selection cannot be applied to grid "
                "cells. Clear the zone selection or reload the grid with a zones table."
            )
        lz = np.zeros(model.dims[2], dtype=bool)
        for name in zones:
            z = next((z for z in model.zones if z.name == name), None)
            if z is None:
                notes.append(f"zone {name} is not mapped onto the grid")
                continue
            lz[z.k0 : z.k1] = True
        mask &= lz[None, None, :]
    if flt.tvdss_range is not None:
        zc = model.centres[..., 2]
        mask &= (zc >= flt.tvdss_range[0]) & (zc <= flt.tvdss_range[1])
    for cut in flt.cutoffs:
        p = model.prop_for_curve(cut.curve)
        if p is None:
            notes.append(f"cutoff on {cut.curve} not applied to grid cells (no linked property)")
            continue
        v = p.values
        ok = np.isfinite(v)
        if cut.min is not None:
            ok &= v >= cut.min
        if cut.max is not None:
            ok &= v <= cut.max
        mask &= ok
    for cname, codes in flt.discrete.items():
        p = model.prop_for_curve(cname)
        if p is None:
            notes.append(f"{cname} code selection not applied to grid cells (no linked property)")
            continue
        mask &= np.isin(p.values, np.asarray(codes, dtype=np.float32))
    if flt.wells is not None:
        notes.append("well selection applies to the log and blocked populations only")
    if flt.md_range is not None:
        notes.append("MD range applies to the log and blocked populations only")
    return mask, notes


def zone_names_selected(model: GridModel, project: Project, flt: Filter) -> list[str]:
    """Zones to tabulate: the filter's zones, else every grid zone known to the project."""
    if flt.zones is not None:
        return list(flt.zones)
    return [z.name for z in model.zones if z.code is not None] or [z.name for z in model.zones]


# -------------------------------------------------------------------- compare
def compare(
    model: GridModel,
    project: Project,
    curve: str,
    prop: GridProp,
    flt: Filter,
    bins: int = 40,
    max_points: int = 20000,
    methods: dict[str, str] | None = None,
) -> dict:
    """Logs vs blocked logs vs grid property for one (curve, property) pair.

    Populations and weights:
      * ``logs`` - raw samples passing the filter (zones by the well zone log),
        weighted by along-hole sample length (DMD).
      * ``blocked`` - blocked-well cells (samples passing the filter except its
        zone criterion, upscaled per cell), selected by the *grid* zone of the
        cell; one count per cell.
      * ``grid`` - active cells in the selected grid zones; one count per cell.
    Counting cells equally is what geostatistical property modelling reproduces
    (it honours the blocked-cell distribution cell by cell), so blocked vs grid
    is the like-for-like check; bulk-volume weighting would answer a different
    question (in-place volumes).
    """
    meta = project.curves.get(curve)
    if meta is None:
        raise GridError(f"The project has no curve {curve!r}.")
    discrete = meta.kind == "discrete"
    if discrete != prop.discrete:
        raise GridError(
            f"Cannot compare {'discrete' if discrete else 'continuous'} curve {curve} with "
            f"{'discrete' if prop.discrete else 'continuous'} property {prop.name}."
        )
    zones = flt.zones
    raw = project.samples([curve], flt, dropna="any")
    blk = block_wells(model, project, [curve], replace(flt, zones=None), methods)
    cells = blk.cells
    zone_codes = project.zone_codes(zones)
    if zone_codes is not None:
        cells = cells[np.isin(cells["GRID_ZONE"].to_numpy(), zone_codes)]
    gmask, notes = grid_cell_mask(model, zones, flt)
    grid_vals = prop.values[gmask]
    grid_vals = grid_vals[np.isfinite(grid_vals)]
    blocked_log = cells[curve].to_numpy(dtype=float)
    ci, cj, ck = (cells[a].to_numpy(int) for a in ("I", "J", "K"))
    blocked_grid = prop.values[ci, cj, ck].astype(float)

    pops = {
        "logs": (raw[curve].to_numpy(dtype=float), raw["W"].to_numpy(dtype=float)),
        "blocked": (blocked_log, None),
        "grid": (grid_vals.astype(float), None),
    }
    result: dict = {
        "curve": curve,
        "property": prop.name,
        "kind": "discrete" if discrete else "continuous",
        "zones": zone_names_selected(model, project, flt),
        "notes": notes,
        "location": blk.location,
        "weights": {"logs": flt.weighting if flt is not None else "md", "blocked": "cell", "grid": "cell"},
        "blockingMethod": blk.methods.get(curve, "mode"),
    }
    if discrete:
        codes = sorted(
            set(int(c) for c in np.unique(np.concatenate([p[0][np.isfinite(p[0])] for p in pops.values()])))
        )
        names = {**{int(k): v for k, v in meta.codes.items()}, **prop.codes}
        result["codes"] = [{"code": c, "name": names.get(c) or str(c)} for c in codes]
        result["populations"] = {k: proportions(v, w, codes) for k, (v, w) in pops.items()}
        pair_ok = np.isfinite(blocked_log) & np.isfinite(blocked_grid)
        n = int(pair_ok.sum())
        result["pairs"] = {
            "n": n,
            "agreement": float((blocked_log[pair_ok] == blocked_grid[pair_ok]).mean()) if n else None,
            "matrix": _confusion(blocked_log[pair_ok], blocked_grid[pair_ok], codes),
        }
    else:
        all_v = np.concatenate([p[0][np.isfinite(p[0])] for p in pops.values()])
        if all_v.size == 0:
            raise GridError("No log samples or grid cells with values in this selection.")
        log_scale = meta.scale == "log" and all_v.min() > 0
        lo, hi = float(all_v.min()), float(all_v.max())
        if hi <= lo:
            hi = lo + (abs(lo) * 1e-6 or 1e-6)
        edges = np.geomspace(lo, hi, bins + 1) if log_scale else np.linspace(lo, hi, bins + 1)
        result["edges"] = edges.astype(np.float64)
        result["scale"] = "log" if log_scale else "linear"
        result["populations"] = {
            k: {"stats": wstats(v, w), **histogram(v, w, edges)} for k, (v, w) in pops.items()
        }
        result["pairs"] = _pairs(cells, blocked_log, blocked_grid, project, max_points)
    result["byZone"] = _by_zone(model, project, curve, prop, raw, cells, blocked_log, flt, discrete)
    return result


def _confusion(a: np.ndarray, b: np.ndarray, codes: list[int]) -> list[list[int]]:
    """counts[row = blocked-log code][col = grid code]"""
    lut = np.asarray(codes)
    m = np.zeros((len(codes), len(codes)), dtype=int)
    np.add.at(m, (np.searchsorted(lut, a), np.searchsorted(lut, b)), 1)
    return m.tolist()


def _pairs(cells: pd.DataFrame, log_v: np.ndarray, grid_v: np.ndarray, project: Project, max_points: int) -> dict:
    ok = np.isfinite(log_v) & np.isfinite(grid_v)
    x, y = log_v[ok], grid_v[ok]
    well = cells["WELL"].cat.codes.to_numpy()[ok]
    n = int(ok.sum())
    r = float(np.corrcoef(x, y)[0, 1]) if n > 2 and x.std() > 0 and y.std() > 0 else None
    take = np.arange(n)
    if n > max_points:
        take = np.sort(np.random.default_rng(0).choice(n, max_points, replace=False))
    return {
        "n": n,
        "r": r,
        "bias": float((y - x).mean()) if n else None,  # mean(grid - blocked log)
        "x": x[take].astype(np.float32),
        "y": y[take].astype(np.float32),
        "well": well[take].astype(np.int16),
        "wells": list(project.wells),
        "decimated": bool(n > max_points),
    }


def _by_zone(model, project, curve, prop, raw, cells, blocked_log, flt, discrete) -> list[dict]:
    rows = []
    for name in zone_names_selected(model, project, flt):
        code = next((z.code for z in project.zones if z.name == name), None)
        gz = next((z for z in model.zones if z.name == name), None)
        rv = raw.loc[raw["ZONE"] == code, curve].to_numpy(float) if code is not None else np.zeros(0)
        rw = raw.loc[raw["ZONE"] == code, "W"].to_numpy(float) if code is not None else np.zeros(0)
        bm = cells["GRID_ZONE"].to_numpy() == code if code is not None else np.zeros(len(cells), bool)
        bv = blocked_log[bm]
        if gz is not None:
            gmask, _ = grid_cell_mask(model, [name], replace(flt, zones=None, wells=None, md_range=None))
            gv = prop.values[gmask]
        else:
            gv = np.zeros(0)
        row = {"zone": name}
        for key, (v, w) in {"logs": (rv, rw), "blocked": (bv, None), "grid": (gv, None)}.items():
            v = np.asarray(v, float)
            ok = np.isfinite(v)
            if discrete:
                row[key] = {"n": int(ok.sum())}
            else:
                s = wstats(v, w)
                row[key] = {"n": s["n"], "mean": s["mean"]}
        rows.append(row)
    return rows


# ------------------------------------------------------------ vertical profile
def vertical_profile(
    model: GridModel,
    prop: GridProp,
    k0: int,
    k1: int,
    project: Project | None = None,
    blocked: bool = True,
    flt: Filter | None = None,
    methods: dict[str, str] | None = None,
) -> dict:
    """Per-layer statistics of a property over active cells in ``[k0, k1)``.

    Continuous: n, mean, p10, p50, p90 per layer (cell-count based; Hazen
    percentiles as everywhere else). Discrete: proportion of each code per
    layer. With ``blocked`` and a linked curve, the same per-layer numbers from
    blocked-well cells are added (the well side of the vertical trend /
    vertical proportion curve), blocked from the samples passing ``flt`` -
    the same wells, cutoffs (e.g. ``INCL``), exclusions and zones as elsewhere -
    with the averaging of ``methods`` (see :func:`block_wells`).
    """
    v = prop.values[:, :, k0:k1]
    act = model.active[:, :, k0:k1]
    nl = k1 - k0
    flat = v.reshape(-1, nl)
    ok = np.isfinite(flat)
    n = ok.sum(axis=0)
    zc = np.where(act, model.centres[:, :, k0:k1, 2], np.nan).reshape(-1, nl)
    with np.errstate(invalid="ignore"), _quiet_nan():
        depth = np.nanmean(zc, axis=0)
    out: dict = {
        "property": prop.name,
        "kind": "discrete" if prop.discrete else "continuous",
        "k": np.arange(k0 + 1, k1 + 1, dtype=np.int32),
        "zone": [model.zones[i].name if i >= 0 else None for i in model.layer_zone[k0:k1]],
        "tvdss": depth.astype(np.float32),
        "n": n.astype(np.int32),
    }
    cells = None
    if blocked and project is not None and prop.curve and prop.curve in project.curves and project.wells:
        blk = block_wells(model, project, [prop.curve], flt, methods)
        cells = blk.cells
        cells = cells[(cells["K"] >= k0) & (cells["K"] < k1)]
        bk = cells["K"].to_numpy(int) - k0
        bv = cells[prop.curve].to_numpy(float)
        bok = np.isfinite(bv)
        bk, bv = bk[bok], bv[bok]
    if prop.discrete:
        codes = sorted(int(c) for c in np.unique(flat[ok]))
        out["codes"] = [{"code": c, "name": prop.codes.get(c) or str(c)} for c in codes]
        with np.errstate(invalid="ignore", divide="ignore"):
            out["fraction"] = np.stack(
                [np.where(n > 0, (flat == c).sum(axis=0) / n, np.nan) for c in codes], axis=-1
            ).astype(np.float32) if codes else np.zeros((nl, 0), np.float32)
        if cells is not None:
            bn = np.bincount(bk, minlength=nl)
            with np.errstate(invalid="ignore", divide="ignore"):
                frac = [np.where(bn > 0, np.bincount(bk[bv == c], minlength=nl) / bn, np.nan) for c in codes]
            out["blocked"] = {
                "curve": prop.curve,
                "n": bn.astype(np.int32),
                "fraction": np.stack(frac, axis=-1).astype(np.float32) if codes else np.zeros((nl, 0), np.float32),
            }
    else:
        with np.errstate(invalid="ignore"), _quiet_nan():
            out["mean"] = np.nanmean(flat, axis=0).astype(np.float32)
            p = np.nanpercentile(flat, [10, 50, 90], axis=0, method="hazen").astype(np.float32)
        out["p10"], out["p50"], out["p90"] = p
        if cells is not None:
            bn = np.bincount(bk, minlength=nl)
            with np.errstate(invalid="ignore", divide="ignore"):
                bmean = np.bincount(bk, bv, minlength=nl) / bn
            out["blocked"] = {"curve": prop.curve, "n": bn.astype(np.int32), "mean": bmean.astype(np.float32),
                              "method": blk.methods.get(prop.curve, "arithmetic")}
    return out


@contextmanager
def _quiet_nan():
    """Silence numpy's empty-slice warnings, expected for layers without any value."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Mean of empty slice", category=RuntimeWarning)
        warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)
        yield
