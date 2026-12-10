"""Trace geometry: where the traces are and the depth of every layer interface along each.

``TraceGeometry.zi`` (``(*batch, nx, ny, nk + 1)``): depth of the top of cell k at ``zi[..., k]``,
base of the last cell at ``zi[..., nk]``; depth positive down (m). Each trace belongs to one grid
column ``(ci, cj)``; a refined lattice maps several traces to one column.

Inverted cells (base above top) are clamped to zero thickness by a running maximum down the trace
(``zi[k + 1] = max(zi[k + 1], zi[k])``): the interfaces below keep their own depth wherever they
lie below the clamped one. The count is in ``report``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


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


@dataclass
class TraceGeometry:
    """Traces on an ``(nx, ny)`` layout with their interface depths and grid columns."""

    zi: np.ndarray  # (*batch, nx, ny, nk + 1) float64
    ci: np.ndarray  # (nx, ny) int64: grid column i of each trace
    cj: np.ndarray  # (nx, ny) int64
    x: np.ndarray  # (nx, ny) float64
    y: np.ndarray
    ncol: tuple[int, int]  # (ni, nj) columns of the grid the cell properties live on
    dx: float | None = None
    dy: float | None = None
    azimuth: float | None = None  # degrees clockwise from north of the lattice x axis
    report: dict = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return self.ci.shape

    @property
    def nk(self) -> int:
        return self.zi.shape[-1] - 1

    @property
    def ntr(self) -> int:
        return int(self.ci.size)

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
        return cls(zi, ci, cj, x, y, (ni, nj), dx, dy, azimuth, rep)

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
    def from_zcorn(cls, coords, zcorn, refine: tuple[int, int] = (1, 1)) -> "TraceGeometry":
        """xtgeo corner-point layout: ``coords (ncol+1, nrow+1, 6)`` pillar top / bottom xyz,
        ``zcorn (*batch, ncol+1, nrow+1, nlay+1, 4)`` with value index 0..3 = the cell SW, SE, NW,
        NE of the pillar (``logatlas/kernels/cells.py``).

        ``refine=(rx, ry)`` puts ``rx * ry`` traces in each column at local positions
        ``u = (a + 0.5) / rx``, ``v = (b + 0.5) / ry``; each interface depth is the bilinear
        interpolation of the column's four corner depths of that interface (exact for vertical
        pillars and planar faces; faults stay sharp because zcorn is discontinuous across columns).
        Trace x, y: the same bilinear interpolation of the four pillars, each pillar taken at the
        grid's mean depth (an approximation for inclined pillars)."""
        coords = np.asarray(coords, dtype=np.float64)
        zc = np.asarray(zcorn, dtype=np.float64)
        rx, ry = (int(v) for v in refine)
        if rx < 1 or ry < 1:
            raise ValueError("refine must be >= 1")
        sw = zc[..., :-1, :-1, :, 3]
        se = zc[..., 1:, :-1, :, 2]
        nw = zc[..., :-1, 1:, :, 1]
        ne = zc[..., 1:, 1:, :, 0]
        ni, nj, nk1 = sw.shape[-3:]
        batch = sw.shape[:-3]
        zi = np.empty(batch + (ni, rx, nj, ry, nk1))
        for a in range(rx):
            u = (a + 0.5) / rx
            for b in range(ry):
                v = (b + 0.5) / ry
                zi[..., :, a, :, b, :] = ((1 - u) * (1 - v) * sw + u * (1 - v) * se
                                          + (1 - u) * v * nw + u * v * ne)
        zi = zi.reshape(batch + (ni * rx, nj * ry, nk1))
        zi, rep = _clamp(zi)
        zm = float(np.nanmean(zc))
        x1, y1, z1, x2, y2, z2 = (coords[..., i] for i in range(6))
        with np.errstate(invalid="ignore", divide="ignore"):
            fr = np.where(z2 != z1, (zm - z1) / (z2 - z1), 0.0)
        px, py = x1 + fr * (x2 - x1), y1 + fr * (y2 - y1)
        I, J = np.meshgrid(np.arange(ni * rx), np.arange(nj * ry), indexing="ij")
        ci, cj = I // rx, J // ry
        uu, vv = (I % rx + 0.5) / rx, (J % ry + 0.5) / ry
        x = ((1 - uu) * (1 - vv) * px[ci, cj] + uu * (1 - vv) * px[ci + 1, cj]
             + (1 - uu) * vv * px[ci, cj + 1] + uu * vv * px[ci + 1, cj + 1])
        y = ((1 - uu) * (1 - vv) * py[ci, cj] + uu * (1 - vv) * py[ci + 1, cj]
             + (1 - uu) * vv * py[ci, cj + 1] + uu * vv * py[ci + 1, cj + 1])
        dx = dy = az = None
        if x.shape[0] > 1:
            ddx, ddy = np.diff(x, axis=0), np.diff(y, axis=0)
            dx = float(np.nanmedian(np.hypot(ddx, ddy)))
            az = float(math.degrees(math.atan2(np.nanmean(ddx), np.nanmean(ddy))) % 360.0)
        if x.shape[1] > 1:
            dy = float(np.nanmedian(np.hypot(np.diff(x, axis=1), np.diff(y, axis=1))))
        rep.update({"refine": (rx, ry), "pillar_depth_for_xy_m": zm,
                    "lattice_spacing_note": "dx, dy = median spacing of adjacent traces (a corner-point "
                                            "grid is only approximately a regular lattice)"})
        return cls(zi, ci, cj, x, y, (ni, nj), dx, dy, az, rep)


def _lattice_xy(ci, cj, dx, dy, x0, y0, azimuth):
    a = ci.astype(np.float64) * (1.0 if dx is None else float(dx))
    b = cj.astype(np.float64) * (1.0 if dy is None else float(dy))
    th = math.radians(azimuth)  # x axis direction, clockwise from north
    ex, ey = math.sin(th), math.cos(th)  # unit vector of the lattice x axis (east, north)
    fx, fy = -ey, ex  # lattice y axis: 90 deg anticlockwise from x (right-handed)
    if abs(azimuth - 90.0) < 1e-12:
        ex, ey, fx, fy = 1.0, 0.0, 0.0, 1.0
    return x0 + a * ex + b * fx, y0 + a * ey + b * fy
