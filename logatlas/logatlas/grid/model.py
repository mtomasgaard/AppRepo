"""In-memory corner-point grid: geometry views, properties and zone mapping.

xtgeo is an optional dependency. It is imported lazily (inside functions) so
that ``import logatlas.grid`` works without it; every entry point that needs it
raises :class:`GridError` with an install hint instead.

Conventions
-----------
* Cell indices are **0-based** inside this package and **1-based** (RMS /
  Eclipse convention) everywhere they reach the API. K ranges are half-open
  ``[k0, k1)`` here; the API shows them 1-based inclusive, which is the same
  pair of numbers shifted: ``(k0 + 1, k1)``.
* Depth ``Z`` is TVDSS, metres, **positive down** - the same convention as
  ``Well.data["TVDSS"]`` and as xtgeo's ``Z_TVDSS`` corner values.
* X/Y are kept as float32 offsets from :attr:`GridModel.origin` (a whole-metre
  point at the south-west of the grid). UTM coordinates do not fit in float32,
  offsets of a few km do (sub-mm precision).
* Cell corners follow xtgeo's order: 0..3 = top face at (i,j), (i+1,j),
  (i,j+1), (i+1,j+1); 4..7 = the same four on the bottom face.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import warnings
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

XTGEO_MISSING = "3D grid support needs the optional xtgeo package: pip install xtgeo"

_GEOMETRY_FORMATS = {".roff": "roff", ".roffasc": "roff", ".roffbin": "roff", ".egrid": "egrid",
                     ".grdecl": "grdecl", ".bgrdecl": "bgrdecl"}
_PROPERTY_FORMATS = {".roff": "roff", ".roffasc": "roff", ".roffbin": "roff", ".grdecl": "grdecl",
                     ".bgrdecl": "bgrdecl", ".init": "init"}


class GridError(Exception):
    """An expected, user-facing problem with a grid (missing file, bad selection...)."""


def xtgeo_available() -> bool:
    """True when xtgeo can be imported (checked without importing it)."""
    import importlib.util

    return importlib.util.find_spec("xtgeo") is not None


def require_xtgeo():
    """Import and return the xtgeo module, or raise :class:`GridError` with an install hint."""
    try:
        import xtgeo
    except ImportError as exc:
        raise GridError(XTGEO_MISSING) from exc
    return xtgeo


def _cell_corners(xgrid: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray, tuple[float, float]]:
    """X, Y (float32 offsets from the returned origin) and Z (float32) of the 8 corners of every cell.

    Computed from the grid's pillars and corner depths (xtgeo's COORD / ZCORN arrays) one
    corner at a time: a corner lies on its pillar at the corner's depth,
    ``x = x1 + (z - z1) * (x2 - x1) / (z2 - z1)`` (``x1`` when the pillar has no height) -
    the same arithmetic, bit for bit, as xtgeo's ``get_xyz_corners``, which builds 24
    float64 properties plus 24 work arrays at once (about 4 GB for a 10-million-cell
    grid, more than the grid itself) before the float32 copies are made. Falls back to
    ``get_xyz_corners`` when the arrays are not in the expected layout.
    """
    ncol, nrow, nlay = int(xgrid.ncol), int(xgrid.nrow), int(xgrid.nlay)
    try:
        xgrid._set_xtgformat2()
        coords, zcorn = xgrid._coordsv, xgrid._zcornsv
        assert coords.shape == (ncol + 1, nrow + 1, 6) and zcorn.shape == (ncol + 1, nrow + 1, nlay + 1, 4)
    except (AttributeError, AssertionError):
        return _cell_corners_xtgeo(xgrid)
    # corner c (0..3 top, 4..7 base) at pillar node (i + di, j + dj), using the node's ZCORN entry 3 - (c % 4)
    offsets = ((0, 0), (1, 0), (0, 1), (1, 1))

    def corner(c: int):
        di, dj = offsets[c % 4]
        k0 = 0 if c < 4 else 1
        z = zcorn[di : di + ncol, dj : dj + nrow, k0 : k0 + nlay, 3 - c % 4].astype(np.float64)
        p = coords[di : di + ncol, dj : dj + nrow, None, :]
        x1, y1, z1, x2, y2, z2 = (p[..., i] for i in range(6))
        flat = z2 == z1
        with np.errstate(invalid="ignore", divide="ignore"):
            x = np.where(flat, x1, x1 + (z - z1) * (x2 - x1) / (z2 - z1))
            y = np.where(flat, y1, y1 + (z - z1) * (y2 - y1) / (z2 - z1))
        return x, y, z

    xmin = ymin = np.inf
    for c in range(8):
        x, y, _ = corner(c)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN corners
            xmin, ymin = np.fmin(xmin, np.nanmin(x)), np.fmin(ymin, np.nanmin(y))
    xmin, ymin = (v if np.isfinite(v) else np.nan for v in (xmin, ymin))  # all undefined: NaN, as nanmin gives
    origin = (float(np.floor(xmin)), float(np.floor(ymin)))
    X = np.empty((ncol, nrow, nlay, 8), dtype=np.float32)
    Y = np.empty_like(X)
    Z = np.empty_like(X)
    for c in range(8):
        x, y, z = corner(c)
        X[..., c] = x - origin[0]
        Y[..., c] = y - origin[1]
        Z[..., c] = z
    return X, Y, Z, origin


def _cell_corners_xtgeo(xgrid: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray, tuple[float, float]]:
    corners = xgrid.get_xyz_corners()  # 24 GridProperty: x,y,z for corners 0..7 (float64)
    xs = np.stack([np.ma.getdata(corners[3 * c].values) for c in range(8)], axis=-1)
    ys = np.stack([np.ma.getdata(corners[3 * c + 1].values) for c in range(8)], axis=-1)
    zs = np.stack([np.ma.getdata(corners[3 * c + 2].values) for c in range(8)], axis=-1)
    del corners
    origin = (float(np.floor(np.nanmin(xs))), float(np.floor(np.nanmin(ys))))
    return (xs - origin[0]).astype(np.float32), (ys - origin[1]).astype(np.float32), zs.astype(np.float32), origin


@dataclass
class GridProp:
    """One cell property. ``values`` is float32 (ncol, nrow, nlay), NaN where undefined
    or inactive; discrete properties hold integer codes as floats (like log curves)."""

    name: str
    values: np.ndarray
    discrete: bool = False
    codes: dict[int, str] = field(default_factory=dict)
    curve: str | None = None  # canonical well-log curve this property models
    file: str | None = None
    origin: str = "file"  # 'file' = read from disk; 'computed' = made in this session (modelling, calculator)
    meta: dict[str, Any] = field(default_factory=dict)  # provenance of a computed property (method, parameters...)


@dataclass
class GridZone:
    """A named layer range ``[k0, k1)`` (0-based, half-open)."""

    name: str
    k0: int
    k1: int
    code: int | None = None  # matching Project zone code, when the name exists in the project


class GridModel:
    """A corner-point grid with properties, plus cached numpy views for fast extraction."""

    def __init__(
        self,
        xgrid: Any,
        props: list[GridProp] | None = None,
        zones: list[GridZone] | None = None,
        zone_source: str = "none",
        name: str | None = None,
        geometry_file: str | None = None,
    ):
        self.xgrid = xgrid
        self.name = name or getattr(xgrid, "name", None) or "grid"
        self.geometry_file = geometry_file
        self.dims: tuple[int, int, int] = (int(xgrid.ncol), int(xgrid.nrow), int(xgrid.nlay))
        self.subgrids: list[GridZone] = _subgrids_of(xgrid, self.dims[2])
        self.zones: list[GridZone] = list(zones or [])
        self.zone_source = zone_source if self.zones else "none"
        self.props: dict[str, GridProp] = {p.name: p for p in props or []}

        self.active: np.ndarray = np.ma.getdata(xgrid.get_actnum().values) > 0
        self.origin: tuple[float, float]
        self.X, self.Y, self.Z, self.origin = _cell_corners(xgrid)
        dz = np.ma.getdata(xgrid.get_dz(asmasked=False).values).astype(np.float32)
        self.dz = np.where(np.isfinite(dz) & (dz > 0), dz, np.float32(0))

        for p in self.props.values():
            self._check_prop_shape(p)

    # ------------------------------------------------------------- properties
    def _check_prop_shape(self, p: GridProp) -> None:
        if p.values.shape != self.dims:
            raise GridError(
                f"Property {p.name!r} has shape {p.values.shape}, but the grid is {self.dims}."
            )
        p.values = np.where(self.active, p.values, np.nan).astype(np.float32)

    def add_prop(self, p: GridProp) -> None:
        self._check_prop_shape(p)
        self.props[p.name] = p

    def add_property(
        self,
        name: str,
        values: np.ndarray,
        *,
        discrete: bool = False,
        codes: dict[int, str] | None = None,
        curve: str | None = None,
        meta: dict[str, Any] | None = None,
        replace: bool = True,
    ) -> GridProp:
        """Register a property computed in this session (modelling result, derived property).

        ``values`` has the grid's shape ``(ncol, nrow, nlay)``; NaN (or a masked
        cell) means undefined, and inactive cells are blanked. The property is
        then available to every grid endpoint (layers, mesh, comparison, export)
        exactly like one read from a file. ``meta`` records how it was made.
        """
        name = str(name).strip()
        if not name:
            raise GridError("A property needs a name.")
        if name in self.props and not replace:
            raise GridError(f"The grid already has a property {name!r}.")
        arr = np.ma.filled(np.ma.asarray(values, dtype=np.float32), np.nan)
        prop = GridProp(
            name, np.array(arr, dtype=np.float32), discrete=bool(discrete), codes=dict(codes or {}),
            curve=curve, file=None, origin="computed", meta=dict(meta or {}),
        )
        self.add_prop(prop)
        return prop

    def remove_property(self, name: str) -> None:
        """Forget a property (files on disk are never touched)."""
        self.prop(name)
        del self.props[name]

    def export_property(self, name: str, path: str, fmt: str | None = None) -> str:
        """Write a property to ``path`` as ROFF (binary, for RMS / Petrel) or GRDECL (Eclipse
        keyword include). ``fmt`` defaults from the extension (.roff, else grdecl). The keyword /
        parameter name is the property name; Eclipse keywords are upper-cased and cut to 8
        characters. Undefined and inactive cells are written as 0 in GRDECL."""
        xtgeo = require_xtgeo()
        prop = self.prop(name)
        fmt = (fmt or ("roff" if str(path).lower().endswith(".roff") else "grdecl")).lower()
        if fmt not in ("roff", "grdecl"):
            raise GridError(f"Unknown export format {fmt!r}: use 'roff' or 'grdecl'.")
        out_name = name if fmt == "roff" else "".join(ch for ch in name.upper() if ch.isalnum() or ch == "_")[:8]
        if not out_name:
            raise GridError(f"Property name {name!r} cannot be written as an Eclipse keyword.")
        with XTGEO_LOCK:
            defined = np.isfinite(prop.values) & self.active
            if prop.discrete:
                data = np.ma.masked_array(np.where(defined, prop.values, 0).astype(np.int32), mask=~defined)
                gp = xtgeo.GridProperty(
                    self.xgrid, name=out_name, values=data, discrete=True,
                    codes={int(k): str(v) for k, v in prop.codes.items()} or None,
                )
            else:
                data = np.ma.masked_array(np.where(defined, prop.values, 0.0).astype(np.float64), mask=~defined)
                gp = xtgeo.GridProperty(self.xgrid, name=out_name, values=data, discrete=False)
            if fmt == "grdecl":
                # Eclipse wants a value in every cell: fill what is undefined with 0
                gp.values = np.ma.filled(gp.values, 0)
                gp.to_file(str(path), fformat="grdecl", name=out_name)
            else:
                gp.to_file(str(path), fformat="roff", name=out_name)
        return str(path)

    def prop(self, name: str) -> GridProp:
        p = self.props.get(name)
        if p is None:
            have = ", ".join(self.props) or "none"
            raise GridError(f"The grid has no property {name!r} (available: {have}).")
        return p

    def prop_for_curve(self, curve: str) -> GridProp | None:
        return next((p for p in self.props.values() if p.curve == curve), None)

    # -------------------------------------------------------- derived arrays
    @cached_property
    def centres(self) -> np.ndarray:
        """Cell centres (ncol, nrow, nlay, 3) float32: x/y offsets from origin, z TVDSS."""
        return np.stack([self.X.mean(-1), self.Y.mean(-1), self.Z.mean(-1)], axis=-1)

    @cached_property
    def layer_zone(self) -> np.ndarray:
        """Index into :attr:`zones` for every layer (nlay,), -1 where no zone applies."""
        lz = np.full(self.dims[2], -1, dtype=np.int32)
        for zi, z in enumerate(self.zones):
            lz[z.k0 : z.k1] = zi
        return lz

    # ------------------------------------------------------------- selection
    def zone(self, name: str) -> GridZone:
        z = next((z for z in self.zones if z.name == name), None)
        if z is None:
            if not self.zones:
                raise GridError(
                    "The grid has no zone mapping; select layers by K range instead "
                    "(or reload the grid with a zones table)."
                )
            raise GridError(
                f"Zone {name!r} is not mapped onto the grid (grid zones: "
                f"{', '.join(z.name for z in self.zones)})."
            )
        return z

    def k_range(self, zone: str | None = None, k_range: Any = None, k: int | None = None) -> tuple[int, int]:
        """Resolve a layer selection to 0-based half-open ``[k0, k1)``.

        At most one of ``zone`` (name), ``k_range`` (1-based inclusive pair) or
        ``k`` (1-based single layer) may be given; none selects every layer.
        """
        given = [v is not None for v in (zone, k_range, k)]
        if sum(given) > 1:
            raise GridError("Give only one of zone, kRange or k.")
        nlay = self.dims[2]
        if zone is not None:
            z = self.zone(zone)
            return z.k0, z.k1
        if k is not None:
            k_range = (k, k)
        if k_range is None:
            return 0, nlay
        try:
            a, b = int(k_range[0]), int(k_range[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise GridError("kRange must be a pair of 1-based layer numbers [k0, k1].") from exc
        if a > b:
            a, b = b, a
        if a < 1 or b > nlay:
            raise GridError(f"Layer range {a}-{b} is outside the grid (layers 1-{nlay}).")
        return a - 1, b

    def index_range(self, axis: int, rng: Any) -> tuple[int, int]:
        """Resolve a 1-based inclusive I or J range to 0-based half-open."""
        n = self.dims[axis]
        if rng is None:
            return 0, n
        a, b = sorted((int(rng[0]), int(rng[1])))
        if a < 1 or b > n:
            raise GridError(f"{'IJK'[axis]} range {a}-{b} is outside the grid (1-{n}).")
        return a - 1, b

    # --------------------------------------------------------------- summary
    def bounds(self) -> dict[str, float]:
        a = self.active
        if not a.any():
            return {k: math.nan for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")}
        x, y, z = self.X[a], self.Y[a], self.Z[a]
        return {
            "xmin": float(x.min()) + self.origin[0], "xmax": float(x.max()) + self.origin[0],
            "ymin": float(y.min()) + self.origin[1], "ymax": float(y.max()) + self.origin[1],
            "zmin": float(z.min()), "zmax": float(z.max()),
        }

    def summary(self) -> dict:
        """Everything the UI needs to build grid controls (matches ``GridSummary`` in types.grid.ts)."""
        # geometry and zone parts: the geometry never changes, the zones are part of the key
        key = (tuple((z.name, z.code, z.k0, z.k1) for z in self.zones), tuple((z.name, z.code, z.k0, z.k1) for z in self.subgrids))
        memo = self.__dict__.get("_summary_memo")
        if memo is None or memo[0] != key:
            a = self.active
            n_layer_active = a.sum(axis=(0, 1))
            memo = (key, {
                "nActive": int(a.sum()),
                "bounds": self.bounds(),
                "cellSize": self._typical_cell_size(),
                "layers": {"nActive": [int(v) for v in n_layer_active]},
                "zones": [self._zone_info(z) for z in self.zones],
                "subgrids": [self._zone_info(z) for z in self.subgrids],
            })
            self.__dict__["_summary_memo"] = memo
        g = memo[1]
        return {
            "name": self.name,
            "dimensions": list(self.dims),
            "nCells": int(np.prod(self.dims)),
            "nActive": g["nActive"],
            "origin": list(self.origin),
            "bounds": dict(g["bounds"]),
            "cellSize": dict(g["cellSize"]),
            "layers": {"nActive": list(g["layers"]["nActive"])},
            "zones": [dict(z) for z in g["zones"]],
            "zoneSource": self.zone_source,
            "subgrids": [dict(z) for z in g["subgrids"]],
            "properties": [self._prop_info(p) for p in self.props.values()],
            "files": {
                "geometry": self.geometry_file,
                "properties": {p.name: p.file for p in self.props.values()},
            },
        }

    def _prop_info(self, p: GridProp) -> dict:
        """:func:`prop_info`, remembered per values array (percentiles of 10 M cells take a while
        and the summary is asked for after every grid change). Property arrays are replaced,
        never changed in place, so the array object identifies its statistics."""
        import weakref

        memo = self.__dict__.setdefault("_prop_info_memo", {})
        key = (id(p.values), p.name, p.discrete, p.curve, p.file, p.origin, tuple(sorted(p.codes.items())))
        hit = memo.get(key)
        if hit is not None and hit[0]() is p.values:
            return dict(hit[1])
        info = prop_info(p, self.active)
        memo[key] = (weakref.ref(p.values), info)
        for k in [k for k, (ref, _) in memo.items() if ref() is None]:
            del memo[k]
        return dict(info)

    def _zone_info(self, z: GridZone) -> dict:
        return {
            "name": z.name, "code": z.code, "k0": z.k0 + 1, "k1": z.k1,
            "nActive": int(self.active[:, :, z.k0 : z.k1].sum()),
        }

    def _typical_cell_size(self) -> dict[str, float | None]:
        """Median lateral cell edge lengths and median active-cell thickness (m)."""
        a = self.active
        if not a.any():
            return {"dx": None, "dy": None, "dz": None}
        di = np.hypot(self.X[..., 1] - self.X[..., 0], self.Y[..., 1] - self.Y[..., 0])[a]
        dj = np.hypot(self.X[..., 2] - self.X[..., 0], self.Y[..., 2] - self.Y[..., 0])[a]
        return {"dx": float(np.median(di)), "dy": float(np.median(dj)), "dz": float(np.median(self.dz[a]))}


def prop_info(p: GridProp, active: np.ndarray) -> dict:
    """Statistics of a property over active cells with a value (cell-count based)."""
    v = p.values[active]
    v = v[np.isfinite(v)]
    info: dict[str, Any] = {
        "name": p.name,
        "kind": "discrete" if p.discrete else "continuous",
        "curve": p.curve,
        "file": p.file,
        "origin": p.origin,
        "nDefined": int(v.size),
        "min": float(v.min()) if v.size else None,
        "max": float(v.max()) if v.size else None,
        "mean": float(v.mean()) if v.size and not p.discrete else None,
        "std": float(v.std()) if v.size and not p.discrete else None,
        "p10": None, "p50": None, "p90": None,
        "codes": [],
    }
    if v.size and not p.discrete:
        p10, p50, p90 = np.percentile(v, [10, 50, 90])
        info.update(p10=float(p10), p50=float(p50), p90=float(p90))
    if p.discrete:
        present, counts = np.unique(v.astype(np.int64), return_counts=True)
        frac = dict(zip(present.tolist(), (counts / max(v.size, 1)).tolist()))
        info["codes"] = [
            {"code": c, "name": p.codes.get(c) or str(c), "fraction": frac.get(c, 0.0)}
            for c in sorted(set(p.codes) | set(frac))
            if p.codes.get(c) or c in frac
        ]
    return info


def _subgrids_of(xgrid: Any, nlay: int) -> list[GridZone]:
    sub = xgrid.subgrids or {}
    out = []
    for name, rng in sub.items():
        ks = list(rng)
        if ks:
            out.append(GridZone(str(name), min(ks) - 1, max(ks)))  # xtgeo ranges are 1-based
    return out if out and out[-1].k1 <= nlay else []


# ----------------------------------------------------------------- loading
def _fmt(path: str, table: dict[str, str], what: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext not in table:
        raise GridError(
            f"Cannot tell the {what} format of {os.path.basename(path)!r} from its extension "
            f"(supported: {', '.join(sorted(table))})."
        )
    return table[ext]


def _check_file(path: str) -> str:
    if not path or not os.path.isfile(path):
        raise GridError(f"Grid file not found: {path}")
    return path


def read_geometry(path: str):
    """Read grid geometry (ROFF, EGRID or GRDECL, chosen by extension) with xtgeo."""
    xtgeo = require_xtgeo()
    fformat = _fmt(_check_file(path), _GEOMETRY_FORMATS, "grid")
    try:
        return xtgeo.grid_from_file(path, fformat=fformat)
    except Exception as exc:  # noqa: BLE001 - parser errors become a readable message
        hint = ""
        if fformat == "egrid" and isinstance(exc, AttributeError) and "unit" in str(exc):
            # xtgeo (4.x) cannot read EGRID files that lack the GRIDUNIT keyword
            hint = " The EGRID file has no GRIDUNIT keyword, which xtgeo needs; export the grid as ROFF or GRDECL."
        raise GridError(f"Could not read grid {os.path.basename(path)!r}: {exc}.{hint}") from exc


def read_property(xgrid: Any, spec: dict, geometry_file: str | None) -> GridProp:
    """Read one property described by ``{name, file?, curve?, discrete?}``.

    ``file`` defaults to the geometry file (GRDECL / ROFF holding both). The
    property is looked up by ``name`` in the file; a ROFF file holding exactly
    one parameter under another name is accepted as well. For Eclipse INIT
    files the name is the keyword (PORO, PERMX, ...).
    """
    xtgeo = require_xtgeo()
    name = str(spec.get("name") or "").strip()
    if not name:
        raise GridError("Each grid property needs a name.")
    path = _check_file(spec.get("file") or geometry_file or "")
    fformat = _fmt(path, _PROPERTY_FORMATS, "property")
    kwargs: dict[str, Any] = {"fformat": fformat, "grid": xgrid}
    try:
        xp = xtgeo.gridproperty_from_file(path, name=name, **kwargs)
    except Exception as first:  # noqa: BLE001
        if fformat != "roff":
            raise GridError(f"Could not read property {name!r} from {os.path.basename(path)!r}: {first}") from first
        try:  # single-parameter ROFF file whose parameter has another name
            xp = xtgeo.gridproperty_from_file(path, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise GridError(f"Could not read property {name!r} from {os.path.basename(path)!r}: {exc}") from exc
    values = np.ma.filled(np.ma.asarray(xp.values).astype(np.float64), np.nan)
    discrete = bool(spec.get("discrete", xp.isdiscrete))
    codes: dict[int, str] = {}
    if discrete:
        values = np.where(np.isfinite(values), np.round(values), np.nan)
        codes = {int(k): str(v) for k, v in (getattr(xp, "codes", None) or {}).items() if str(v)}
    return GridProp(name, values.astype(np.float32), discrete, codes, spec.get("curve"), path)


def resolve_zones(
    subgrids: list[GridZone], nlay: int, project: Any, zones_spec: list[dict] | None
) -> tuple[list[GridZone], str]:
    """Map grid layers to project zone names.

    Order of preference: an explicit ``zones`` table (1-based inclusive K
    ranges); ROFF subgrids whose names equal project zone names; subgrids
    matched to project zones by order when their counts are equal; otherwise
    the grid stays un-zoned (K ranges still work).
    """
    pz = {z.name: z.code for z in (project.zones if project is not None else [])}
    if zones_spec:
        out = []
        for z in zones_spec:
            try:
                k0, k1 = int(z["k0"]), int(z["k1"])
                zname = str(z["zone"])
            except (KeyError, TypeError, ValueError) as exc:
                raise GridError("Each grid zone needs {zone, k0, k1} (1-based inclusive layers).") from exc
            if not 1 <= k0 <= k1 <= nlay:
                raise GridError(f"Grid zone {zname!r}: layers {k0}-{k1} outside 1-{nlay}.")
            out.append(GridZone(zname, k0 - 1, k1, pz.get(zname)))
        _check_overlap(out)
        return out, "manifest"
    subs = subgrids
    if subs and pz and all(s.name in pz for s in subs):
        return [GridZone(s.name, s.k0, s.k1, pz[s.name]) for s in subs], "subgridNames"
    if subs and project is not None and len(subs) == len(project.zones):
        return [GridZone(z.name, s.k0, s.k1, z.code) for s, z in zip(subs, project.zones)], "subgridOrder"
    return [], "none"


def _check_overlap(zones: list[GridZone]) -> None:
    taken: dict[int, str] = {}
    for z in zones:
        for k in range(z.k0, z.k1):
            if k in taken:
                raise GridError(f"Grid zones {taken[k]!r} and {z.name!r} both claim layer {k + 1}.")
            taken[k] = z.name


# xtgeo's compiled core is not safe to enter from two threads at once: two concurrent calls
# (e.g. Grid QC's parallel requests locating samples, or a grid read ahead while another view
# locates samples) deadlocked inside xtgeo._internal (one thread waiting for its mutex while
# holding the GIL). Every call into xtgeo goes through this lock.
XTGEO_LOCK = threading.RLock()


def load_grid(spec: dict, project: Any = None) -> GridModel:
    with XTGEO_LOCK:
        return _load_grid(spec, project)


def _load_grid(spec: dict, project: Any = None) -> GridModel:
    """Load a grid described like ``project.meta["grid"]``.

    ``spec = {"geometry": path, "properties": [{name, file?, curve?, discrete?}],
    "zones": [{zone, k0, k1}]?, "name"?}``. Properties without ``curve`` are linked
    to a project curve of the same name (case-insensitive) when one exists.
    """
    geometry = spec.get("geometry")
    if not geometry:
        raise GridError("No grid geometry file given.")
    xgrid = read_geometry(geometry)
    props = [read_property(xgrid, ps, geometry) for ps in spec.get("properties") or []]
    names = [p.name for p in props]
    if len(set(names)) != len(names):
        raise GridError(f"Duplicate grid property names: {names}.")
    curves = {c.upper(): c for c in (project.curves if project is not None else {})}
    for p in props:
        if p.curve is None:
            p.curve = curves.get(p.name.upper())
    nlay = int(xgrid.nlay)
    zones, zone_source = resolve_zones(_subgrids_of(xgrid, nlay), nlay, project, spec.get("zones"))
    return GridModel(
        xgrid, props, zones, zone_source,
        name=spec.get("name") or os.path.splitext(os.path.basename(geometry))[0],
        geometry_file=geometry,
    )
