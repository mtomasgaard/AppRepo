"""Trace geometry: where the traces are and the depth of every layer interface along each.

``TraceGeometry.zi`` (``(*batch, nx, ny, nk + 1)``): depth of the top of cell k at ``zi[..., k]``,
base of the last cell at ``zi[..., nk]``; depth positive down (m). Each trace belongs to one grid
column ``(ci, cj)``; a refined lattice maps several traces to one column.

Inverted cells (base above top) are clamped to zero thickness by a running maximum down the trace
(``zi[k + 1] = max(zi[k + 1], zi[k])``): the interfaces below keep their own depth wherever they
lie below the clamped one. The count is in ``report``.

Corner-point grids (``from_zcorn``, ``from_xtgeo``): traces either per column (``refine``) or on a
regular, possibly rotated :class:`Lattice` (``lattice=``; what method "psf" needs, and what lands
synthetics on a real survey's bins, :meth:`Lattice.from_segy`). Each trace is a vertical line; with
inclined pillars it may cross several columns, so the geometry then carries the grid cell of every
segment (``cell``) and the number of segments can differ from the number of layers
(``gridmap.py``).
"""

from __future__ import annotations

import math
import os
import warnings
from dataclasses import dataclass, field

import numpy as np

from . import gridmap


class SeismicWarning(UserWarning):
    pass


def _clamp(zi: np.ndarray) -> tuple[np.ndarray, dict]:
    zi = np.asarray(zi, dtype=np.float64)
    h = np.diff(zi, axis=-1)
    neg = h < 0
    rep = {"negative_thickness_cells": int(neg.sum()),
           "most_negative_thickness_m": float(h[neg].min()) if neg.any() else 0.0,
           "nan_depths": int(np.isnan(zi).sum())}
    if neg.any():
        zi = np.maximum.accumulate(zi, axis=-1)
    return zi, rep


# ---------------------------------------------------------------------------------------------- lattice
@dataclass(frozen=True)
class Lattice:
    """A regular, possibly rotated map lattice of trace positions.

    Node ``(i, j)`` (``i < nx``, ``j < ny``) is at ``(x0, y0) + i dx e_i + j dy e_j``: ``e_i`` points to
    ``azimuth`` (degrees clockwise from north), ``e_j`` 90 degrees anticlockwise from it
    (``right_handed=True``, e.g. i east and j north) or clockwise (``False``, the layout of many grids and
    surveys). ``inline0, inline_step, xline0, xline_step``: the SEG-Y inline / crossline numbers of the
    nodes (inline along i, crossline along j), written by :meth:`Synthetic.to_segy`."""

    x0: float
    y0: float
    azimuth: float
    dx: float
    dy: float
    nx: int
    ny: int
    right_handed: bool = True
    inline0: int = 1
    inline_step: int = 1
    xline0: int = 1
    xline_step: int = 1

    def __post_init__(self):
        if not (self.dx > 0 and self.dy > 0 and self.nx >= 1 and self.ny >= 1):
            raise ValueError("Lattice: dx, dy > 0 and nx, ny >= 1")

    @property
    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        """Unit vectors ``(east, north)`` of the i and j axes."""
        th = math.radians(self.azimuth)
        ei = np.array([math.sin(th), math.cos(th)])
        ej = np.array([-ei[1], ei[0]]) if self.right_handed else np.array([ei[1], -ei[0]])
        if abs(self.azimuth % 360.0 - 90.0) < 1e-12:  # exact axes for the common case (i east)
            ei = np.array([1.0, 0.0])
            ej = np.array([0.0, 1.0]) if self.right_handed else np.array([0.0, -1.0])
        return ei, ej

    def xy(self) -> tuple[np.ndarray, np.ndarray]:
        """Node positions ``(nx, ny)``."""
        ei, ej = self.axes
        a = np.arange(self.nx, dtype=np.float64)[:, None] * self.dx
        b = np.arange(self.ny, dtype=np.float64)[None, :] * self.dy
        return self.x0 + a * ei[0] + b * ej[0], self.y0 + a * ei[1] + b * ej[1]

    def ij(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        """Fractional node coordinates of map points."""
        ei, ej = self.axes
        dxp, dyp = np.asarray(x, dtype=np.float64) - self.x0, np.asarray(y, dtype=np.float64) - self.y0
        return (dxp * ei[0] + dyp * ei[1]) / self.dx, (dxp * ej[0] + dyp * ej[1]) / self.dy

    @property
    def inlines(self) -> np.ndarray:
        return self.inline0 + self.inline_step * np.arange(self.nx)

    @property
    def xlines(self) -> np.ndarray:
        return self.xline0 + self.xline_step * np.arange(self.ny)

    def refined(self, rx: int, ry: int | None = None) -> "Lattice":
        """The same area with ``rx`` (``ry``) times finer spacing (node (0, 0) kept; SEG-Y numbers 1, 2, ...)."""
        ry = rx if ry is None else ry
        return Lattice(self.x0, self.y0, self.azimuth, self.dx / rx, self.dy / ry, (self.nx - 1) * rx + 1,
                       (self.ny - 1) * ry + 1, self.right_handed)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("x0", "y0", "azimuth", "dx", "dy", "nx", "ny", "right_handed",
                                              "inline0", "inline_step", "xline0", "xline_step")}

    @classmethod
    def covering(cls, coords, zcorn=None, dx: float | None = None, dy: float | None = None, *,
                 azimuth: float | None = None, right_handed: bool | None = None, margin: float = 0.0) -> "Lattice":
        """The smallest lattice of spacing ``dx`` (``dy``, default ``dx``) that covers a corner-point grid's
        map footprint (every corner point at every depth) plus ``margin`` (m; negative shrinks it).
        ``coords, zcorn`` the xtgeo arrays, or an xtgeo ``Grid`` / grid file path alone. Default orientation:
        the grid's own i axis (mean pillar spacing at the mean depth) and handedness."""
        if zcorn is None:
            coords, zcorn = xtgeo_arrays(coords)
        if dx is None or not dx > 0:
            raise ValueError("covering needs dx > 0 (m)")
        dy = dx if dy is None else dy
        c = np.asarray(coords, dtype=np.float64)
        zc = np.asarray(zcorn, dtype=np.float64)
        zm = float(np.nanmean(zc))
        px, py = gridmap.pillar_xy(c, zm)
        if azimuth is None or right_handed is None:
            gi = np.array([np.nanmean(np.diff(px, axis=0)), np.nanmean(np.diff(py, axis=0))])
            gj = np.array([np.nanmean(np.diff(px, axis=1)), np.nanmean(np.diff(py, axis=1))])
            if azimuth is None:
                azimuth = math.degrees(math.atan2(gi[0], gi[1])) % 360.0
            if right_handed is None:
                right_handed = bool(gi[0] * gj[1] - gi[1] * gj[0] > 0)
        probe = cls(0.0, 0.0, azimuth, 1.0, 1.0, 1, 1, right_handed)
        xs, ys = [px.ravel()], [py.ravel()]
        for k in range(zc.shape[2]):
            x, y = gridmap.pillar_xy(c[:, :, None, :], zc[:, :, k, :])
            xs.append(x.ravel())
            ys.append(y.ravel())
        X, Y = np.concatenate(xs), np.concatenate(ys)
        a, b = probe.ij(X, Y)
        a0, a1 = np.nanmin(a) - margin, np.nanmax(a) + margin
        b0, b1 = np.nanmin(b) - margin, np.nanmax(b) + margin
        ei, ej = probe.axes
        nx = int(math.ceil((a1 - a0) / dx - 1e-9)) + 1
        ny = int(math.ceil((b1 - b0) / dy - 1e-9)) + 1
        return cls(float(a0 * ei[0] + b0 * ej[0]), float(a0 * ei[1] + b0 * ej[1]), float(azimuth), float(dx),
                   float(dy), nx, ny, bool(right_handed))

    @classmethod
    def from_segy(cls, path, *, inline_byte: int = 189, xline_byte: int = 193, x_byte: int = 181,
                  y_byte: int = 185, scalar_byte: int = 71, report: dict | None = None) -> "Lattice":
        """The lattice of an existing 3D SEG-Y file's bins (needs segyio): inline along i, crossline along j,
        node positions fitted by least squares to the trace headers' coordinates (``x_byte``, ``y_byte``,
        scaled by the coordinate scalar at ``scalar_byte``). ``report`` (a dict, optional) receives the largest
        fit residual (m), the trace count and the empty bins; a residual above 1 % of the bin size raises
        (not a regular lattice)."""
        try:
            import segyio
        except ImportError as exc:  # pragma: no cover - optional extra
            raise ImportError("Lattice.from_segy needs segyio: pip install 'logatlas[seismic]' (or segyio)") from exc
        with segyio.open(os.fspath(path), "r", ignore_geometry=True) as f:
            il = np.asarray(f.attributes(inline_byte)[:], dtype=np.int64)
            xl = np.asarray(f.attributes(xline_byte)[:], dtype=np.int64)
            X = np.asarray(f.attributes(x_byte)[:], dtype=np.float64)
            Y = np.asarray(f.attributes(y_byte)[:], dtype=np.float64)
            sc = np.asarray(f.attributes(scalar_byte)[:], dtype=np.float64)
        fac = np.where(sc > 0, sc, np.where(sc < 0, -1.0 / np.where(sc < 0, sc, -1.0), 1.0))
        X, Y = X * fac, Y * fac
        ils, xls = np.unique(il), np.unique(xl)
        il_step = int(np.min(np.diff(ils))) if ils.size > 1 else 1
        xl_step = int(np.min(np.diff(xls))) if xls.size > 1 else 1
        i = (il - ils[0]) // il_step
        j = (xl - xls[0]) // xl_step
        A = np.stack([np.ones(i.size), i, j], axis=1).astype(np.float64)
        cx, *_ = np.linalg.lstsq(A, X, rcond=None)
        cy, *_ = np.linalg.lstsq(A, Y, rcond=None)
        res = float(np.max(np.hypot(A @ cx - X, A @ cy - Y))) if i.size else 0.0
        vi, vj = np.array([cx[1], cy[1]]), np.array([cx[2], cy[2]])
        dxl = float(np.hypot(*vi)) if ils.size > 1 else float(np.hypot(*vj))
        dyl = float(np.hypot(*vj)) if xls.size > 1 else dxl
        if ils.size > 1:
            azimuth = math.degrees(math.atan2(vi[0], vi[1])) % 360.0
            rh = bool(vi[0] * vj[1] - vi[1] * vj[0] > 0) if xls.size > 1 else True
        else:  # one inline: orient i 90 deg from the crossline direction, right-handed
            azimuth = (math.degrees(math.atan2(vj[0], vj[1])) - 90.0) % 360.0
            rh = True
        lat = cls(float(cx[0]), float(cy[0]), azimuth, dxl, dyl, int(i.max()) + 1, int(j.max()) + 1, rh,
                  int(ils[0]), il_step, int(xls[0]), xl_step)
        if report is not None:
            report.update({"max_residual_m": res, "traces": int(i.size), "missing_bins": int(lat.nx * lat.ny - i.size)})
        if res > 0.01 * min(dxl, dyl):
            raise ValueError(f"{os.fspath(path)}: trace coordinates are not a regular lattice (fit residual {res:.2f} m)")
        return lat


# ---------------------------------------------------------------------------------------------- geometry
@dataclass
class TraceGeometry:
    """Traces on an ``(nx, ny)`` layout with their interface depths and grid columns.

    ``zi (*batch, nx, ny, m + 1)``: the depths where each trace crosses a layer interface, top to base.
    Without ``cell``, segment k is grid layer k of column ``(ci, cj)`` (``m`` = the grid's layers). With
    ``cell`` ``(*batch, nx, ny, m)`` (corner-point grids with inclined pillars), segment s is the grid
    cell with flat index ``cell[..., s]`` = ``(i * nj + j) * nlay + k`` (-1: outside the grid between two
    of its parts), and ``ci, cj`` are only the column at the grid's mean depth. ``outside`` (nx, ny):
    traces that miss the grid (NaN depths: empty, zero output). ``active``: the grid's ACTNUM when read
    from a grid file (pass it to ``Earth(active=...)``). ``lattice``: the :class:`Lattice` of the traces."""

    zi: np.ndarray  # (*batch, nx, ny, m + 1) float64
    ci: np.ndarray  # (nx, ny) int64: grid column i of each trace
    cj: np.ndarray  # (nx, ny) int64
    x: np.ndarray  # (nx, ny) float64
    y: np.ndarray
    ncol: tuple[int, int]  # (ni, nj) columns of the grid the cell properties live on
    dx: float | None = None
    dy: float | None = None
    azimuth: float | None = None  # degrees clockwise from north of the lattice x axis
    report: dict = field(default_factory=dict)
    cell: np.ndarray | None = None  # (*batch, nx, ny, m) int64 flat cell index per segment
    nlay: int | None = None  # the grid's layers (with ``cell``)
    active: np.ndarray | None = None  # (ni, nj, nlay) bool, ACTNUM of a grid file
    lattice: Lattice | None = None
    outside: np.ndarray | None = None  # (nx, ny) bool: the trace misses the grid

    @property
    def shape(self) -> tuple[int, int]:
        return self.ci.shape

    @property
    def nk(self) -> int:
        """Segments per trace (= the grid's layers unless ``cell`` is set)."""
        return self.zi.shape[-1] - 1

    @property
    def ntr(self) -> int:
        return int(self.ci.size)

    @property
    def grid_shape(self) -> tuple[int, int, int]:
        return (int(self.ncol[0]), int(self.ncol[1]), int(self.nlay if self.cell is not None else self.nk))

    # ------------------------------------------------------------------ constructors
    @classmethod
    def from_interfaces(cls, zi, dx: float | None = None, dy: float | None = None, *, x0: float = 0.0,
                        y0: float = 0.0, azimuth: float = 90.0) -> "TraceGeometry":
        """Interface depths given directly, one trace per column: ``zi (*batch, ni, nj, nk + 1)``.
        Trace positions ``x0 + i dx``, ``y0 + j dy`` along a lattice whose x axis points to
        ``azimuth`` (index units when dx / dy are not given)."""
        zi, rep = _clamp(zi)
        ni, nj = zi.shape[-3], zi.shape[-2]
        ci, cj = np.meshgrid(np.arange(ni), np.arange(nj), indexing="ij")
        x, y = _lattice_xy(ci, cj, dx, dy, x0, y0, azimuth)
        lat = Lattice(x0, y0, azimuth, dx, dy, ni, nj) if dx is not None and dy is not None else None
        return cls(zi, ci, cj, x, y, (ni, nj), dx, dy, azimuth, rep, lattice=lat)

    @classmethod
    def from_cell_tops(cls, top, bottom, dx: float | None = None, dy: float | None = None, *,
                       gap_tol: float = 0.01, **kw) -> "TraceGeometry":
        """Cell top and bottom depth at the column centre, ``(*batch, ni, nj, nk)``. Interface k is
        ``top[k]``, the last ``bottom[-1]``; a gap or overlap between ``bottom[k-1]`` and
        ``top[k]`` larger than ``gap_tol`` is reported (the interface stays at ``top[k]``: a gap
        belongs to the cell above)."""
        top = np.asarray(top, dtype=np.float64)
        bottom = np.asarray(bottom, dtype=np.float64)
        top, bottom = np.broadcast_arrays(top, bottom)
        zi = np.concatenate([top, bottom[..., -1:]], axis=-1)
        g = top[..., 1:] - bottom[..., :-1]
        geo = cls.from_interfaces(zi, dx, dy, **kw)
        geo.report.update({"gaps": int((g > gap_tol).sum()), "overlaps": int((g < -gap_tol).sum()),
                           "largest_gap_or_overlap_m": float(np.nanmax(np.abs(g))) if g.size else 0.0,
                           "gap_tol_m": gap_tol})
        return geo

    @classmethod
    def from_zcorn(cls, coords, zcorn, refine: tuple[int, int] = (1, 1), *, lattice: Lattice | None = None,
                   pillars: str = "auto", active=None) -> "TraceGeometry":
        """xtgeo corner-point layout: ``coords (ncol+1, nrow+1, 6)`` pillar top / bottom xyz,
        ``zcorn (*batch, ncol+1, nrow+1, nlay+1, 4)`` with value index 0..3 = the cell SW, SE, NW,
        NE of the pillar (``logatlas/kernels/cells.py``).

        Trace positions: ``refine=(rx, ry)`` puts ``rx * ry`` traces in each column at local positions
        ``u = (a + 0.5) / rx``, ``v = (b + 0.5) / ry`` of the pillar quad at the grid's mean depth; or
        ``lattice=`` a :class:`Lattice` (regular, possibly rotated: what method "psf" needs; nodes outside
        the grid are empty traces, ``outside``).

        ``pillars``: ``"vertical"`` - each trace takes the column it lies in at the grid's mean depth and
        each interface depth is the bilinear interpolation of that column's corner depths (exact for
        vertical pillars; faults stay sharp because zcorn is discontinuous across columns); ``"exact"`` -
        each trace is a vertical line crossing the interfaces of whichever columns it meets (inclined
        pillars; ``gridmap.vertical_lines``); ``"auto"`` (default) - ``"vertical"`` when no pillar moves
        more than 1 mm horizontally over the grid's depth range, else ``"exact"``. The largest pillar
        deviation is in the report; with ``"vertical"`` a deviation above a quarter of the trace spacing
        is warned about."""
        coords = np.asarray(coords, dtype=np.float64)
        zc = np.asarray(zcorn, dtype=np.float64)
        if pillars not in ("auto", "vertical", "exact"):
            raise ValueError("pillars: 'auto', 'vertical' or 'exact'")
        rx, ry = (int(v) for v in refine)
        if rx < 1 or ry < 1:
            raise ValueError("refine must be >= 1")
        if lattice is not None and (rx, ry) != (1, 1):
            raise ValueError("give refine= or lattice=, not both (Lattice.refined() refines a lattice)")
        batch = zc.shape[:-4]
        ni, nj, nk1 = zc.shape[-4] - 1, zc.shape[-3] - 1, zc.shape[-2]
        zc0 = zc[(0,) * len(batch)] if batch else zc
        dev = gridmap.pillar_deviation(coords, zc0)
        dev_max = float(dev.max()) if dev.size else 0.0
        mode = pillars if pillars != "auto" else ("vertical" if dev_max <= 1e-3 else "exact")
        zm = float(np.nanmean(zc))
        rep = {"pillars": mode, "pillar_deviation_max_m": dev_max,
               "pillar_deviation_median_m": float(np.median(dev)) if dev.size else 0.0,
               "pillar_deviation_p90_m": float(np.percentile(dev, 90)) if dev.size else 0.0,
               "reference_depth_m": zm}
        cell = None
        outside = None
        if lattice is None:
            I, J = np.meshgrid(np.arange(ni * rx), np.arange(nj * ry), indexing="ij")
            ci, cj = I // rx, J // ry
            uu, vv = (I % rx + 0.5) / rx, (J % ry + 0.5) / ry
            px, py = gridmap.pillar_xy(coords, zm)
            x = ((1 - uu) * (1 - vv) * px[ci, cj] + uu * (1 - vv) * px[ci + 1, cj]
                 + (1 - uu) * vv * px[ci, cj + 1] + uu * vv * px[ci + 1, cj + 1])
            y = ((1 - uu) * (1 - vv) * py[ci, cj] + uu * (1 - vv) * py[ci + 1, cj]
                 + (1 - uu) * vv * py[ci, cj + 1] + uu * vv * py[ci + 1, cj + 1])
            if mode == "vertical":
                sw = zc[..., :-1, :-1, :, 3]
                se = zc[..., 1:, :-1, :, 2]
                nw = zc[..., :-1, 1:, :, 1]
                ne = zc[..., 1:, 1:, :, 0]
                zi = np.empty(batch + (ni, rx, nj, ry, nk1))
                for a in range(rx):
                    u = (a + 0.5) / rx
                    for b in range(ry):
                        v = (b + 0.5) / ry
                        zi[..., :, a, :, b, :] = ((1 - u) * (1 - v) * sw + u * (1 - v) * se
                                                  + (1 - u) * v * nw + u * v * ne)
                zi = zi.reshape(batch + (ni * rx, nj * ry, nk1))
        else:
            x, y = lattice.xy()
            col, uu, vv = gridmap.locate(coords, zc0, x.ravel(), y.ravel(), zm)
            ci = np.where(col >= 0, col // nj, 0).reshape(x.shape)
            cj = np.where(col >= 0, col % nj, 0).reshape(x.shape)
            if mode == "vertical":
                zi = np.stack([gridmap.column_depths(zc[b], col, uu, vv) for b in np.ndindex(*batch)]) if batch \
                    else gridmap.column_depths(zc, col, uu, vv)
                zi = zi.reshape(batch + x.shape + (nk1,))
                outside = (col < 0).reshape(x.shape)
        if mode == "exact":
            zs, cs, reps = [], [], []
            for b in (np.ndindex(*batch) if batch else [()]):
                z_b, c_b, r_b = gridmap.vertical_lines(coords, zc[b], x.ravel(), y.ravel())
                zs.append(z_b)
                cs.append(c_b)
                reps.append(r_b)
            m = max(z.shape[1] for z in zs) - 1
            for i, (z_b, c_b) in enumerate(zip(zs, cs)):  # pad every element to the same number of segments
                if z_b.shape[1] - 1 < m:
                    extra = m - (z_b.shape[1] - 1)
                    zs[i] = np.concatenate([z_b, np.repeat(z_b[:, -1:], extra, axis=1)], axis=1)
                    cs[i] = np.concatenate([c_b, np.repeat(c_b[:, -1:], extra, axis=1)], axis=1)
            zi = np.stack(zs).reshape(batch + x.shape + (m + 1,))
            cell = np.stack(cs).reshape(batch + x.shape + (m,))
            outside = np.isnan(zi[(0,) * len(batch)][..., 0]) if batch else np.isnan(zi[..., 0])
            rep["vertical_lines"] = reps[0] if len(reps) == 1 else reps
        zi, crep = _clamp(zi)
        rep.update(crep)
        dx = dy = az = None
        if lattice is not None:
            dx, dy, az = float(lattice.dx), float(lattice.dy), float(lattice.azimuth)
            spacing = min(dx, dy)
        else:
            if x.shape[0] > 1:
                ddx, ddy = np.diff(x, axis=0), np.diff(y, axis=0)
                dx = float(np.nanmedian(np.hypot(ddx, ddy)))
                az = float(math.degrees(math.atan2(np.nanmean(ddx), np.nanmean(ddy))) % 360.0)
            if x.shape[1] > 1:
                dy = float(np.nanmedian(np.hypot(np.diff(x, axis=1), np.diff(y, axis=1))))
            spacing = min(v for v in (dx, dy, np.inf) if v is not None)
            rep.update({"refine": (rx, ry), "pillar_depth_for_xy_m": zm,
                        "lattice_spacing_note": "dx, dy = median spacing of adjacent traces (a corner-point "
                                                "grid is only approximately a regular lattice)"})
        if outside is not None:
            rep["outside_traces"] = int(outside.sum())
        if mode == "vertical" and np.isfinite(spacing) and dev_max > spacing / 4:
            msg = (f"pillars move up to {dev_max:.1f} m horizontally over the grid's depth range (> a quarter of the "
                   f"trace spacing {spacing:.1f} m): pillars='vertical' takes each trace's column at {zm:.0f} m; "
                   "pillars='exact' follows the vertical line through every column it meets")
            rep.setdefault("warnings", []).append(msg)
            warnings.warn(msg, SeismicWarning, stacklevel=2)
        act = None
        if active is not None:
            act = np.asarray(active, dtype=bool)
            if act.shape != (ni, nj, nk1 - 1):
                raise ValueError(f"active must be (ni, nj, nlay) = {(ni, nj, nk1 - 1)}")
        return cls(zi, ci, cj, x, y, (ni, nj), dx, dy, az, rep, cell=cell,
                   nlay=nk1 - 1 if cell is not None else None, active=act, lattice=lattice, outside=outside)

    @classmethod
    def from_xtgeo(cls, grid, refine: tuple[int, int] = (1, 1), *, lattice: Lattice | None = None,
                   pillars: str = "auto") -> "TraceGeometry":
        """From an xtgeo ``Grid`` or a grid file (ROFF, EGRID, GRDECL; read with xtgeo): :meth:`from_zcorn` on
        its pillars and corner depths, with the grid's ACTNUM as ``active`` (pass ``active=geom.active`` to
        ``Earth``; inactive cells of zero thickness are merged away and need no fill)."""
        grid = _xtgeo_grid(grid)
        coords, zcorn = xtgeo_arrays(grid)
        act = np.ma.getdata(grid.get_actnum().values) > 0
        geo = cls.from_zcorn(coords, zcorn, refine, lattice=lattice, pillars=pillars, active=act)
        geo.report["source"] = getattr(grid, "name", None) or "xtgeo grid"
        return geo


def _xtgeo_grid(grid):
    if isinstance(grid, (str, os.PathLike)):
        try:
            import xtgeo
        except ImportError as exc:  # pragma: no cover - xtgeo is a dependency of the app
            raise ImportError("reading grid files needs xtgeo") from exc
        return xtgeo.grid_from_file(os.fspath(grid))
    return grid


def xtgeo_arrays(grid) -> tuple[np.ndarray, np.ndarray]:
    """``(coords (ncol+1, nrow+1, 6), zcorn (ncol+1, nrow+1, nlay+1, 4))`` of an xtgeo ``Grid`` (its pillar
    and corner-depth arrays in xtgeo's format 2, as ``logatlas/grid/model.py`` reads them), float64."""
    grid = _xtgeo_grid(grid)
    ncol, nrow, nlay = int(grid.ncol), int(grid.nrow), int(grid.nlay)
    grid._set_xtgformat2()
    coords, zcorn = np.asarray(grid._coordsv, dtype=np.float64), np.asarray(grid._zcornsv, dtype=np.float64)
    if coords.shape != (ncol + 1, nrow + 1, 6) or zcorn.shape != (ncol + 1, nrow + 1, nlay + 1, 4):
        raise ValueError("unexpected xtgeo array layout")
    return coords, zcorn


def _lattice_xy(ci, cj, dx, dy, x0, y0, azimuth):
    a = ci.astype(np.float64) * (1.0 if dx is None else float(dx))
    b = cj.astype(np.float64) * (1.0 if dy is None else float(dy))
    th = math.radians(azimuth)  # x axis direction, clockwise from north
    ex, ey = math.sin(th), math.cos(th)  # unit vector of the lattice x axis (east, north)
    fx, fy = -ey, ex  # lattice y axis: 90 deg anticlockwise from x (right-handed)
    if abs(azimuth - 90.0) < 1e-12:
        ex, ey, fx, fy = 1.0, 0.0, 0.0, 1.0
    return x0 + a * ex + b * fx, y0 + a * ey + b * fy
