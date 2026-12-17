"""Cross sections: the cells a map polyline passes through, as (distance, depth) trapezoids.

A polyline (world x, y) is sampled densely; each sample is located in a grid column (i, j) with its
fractional position (u, v) inside the column's footprint at a reference depth. Consecutive samples in
the same column make one segment; for every layer the segment is a trapezoid whose top and bottom
depths at its entry and exit points come from the cell's corner depths (bilinear in u, v), so faults
and pinch-outs show as they are in the grid.
"""

from __future__ import annotations

import numpy as np

from ..store import Grid

MAX_SAMPLES = 40000


class Locator:
    """Point -> (i, j, u, v) in a corner-point grid's column footprints at one depth."""

    def __init__(self, pxy: np.ndarray):
        self.p = np.asarray(pxy, dtype=np.float64)  # (ny+1, nx+1, 2)
        self.ny, self.nx = self.p.shape[0] - 1, self.p.shape[1] - 1
        c = 0.25 * (self.p[:-1, :-1] + self.p[:-1, 1:] + self.p[1:, :-1] + self.p[1:, 1:])
        jj, ii = np.mgrid[0:self.ny, 0:self.nx]
        a = np.column_stack([np.ones(ii.size), ii.ravel() + 0.5, jj.ravel() + 0.5])
        coef, *_ = np.linalg.lstsq(a, c.reshape(-1, 2), rcond=None)
        self.x0 = coef[0]
        self.m = coef[1:].T  # xy = x0 + m @ (i, j)
        self.minv = np.linalg.inv(self.m)
        resid = np.abs(a @ coef - c.reshape(-1, 2)).max() if c.size else 0.0
        self.cell = float(np.sqrt(abs(np.linalg.det(self.m))))
        self.reach = int(min(12, max(1, np.ceil(resid / max(self.cell, 1e-9)) + 1)))

    def guess(self, xy: np.ndarray) -> np.ndarray:
        return (xy - self.x0) @ self.minv.T

    def uv(self, xy: np.ndarray, i: np.ndarray, j: np.ndarray, iters: int = 6) -> np.ndarray:
        """Inverse bilinear map of points ``xy`` (n, 2) in columns (i, j): (n, 2) u, v (not clamped)."""
        p = self.p
        p00, p10, p01, p11 = p[j, i], p[j, i + 1], p[j + 1, i], p[j + 1, i + 1]
        uv = np.full(xy.shape, 0.5)
        for _ in range(iters):
            u, v = uv[:, :1], uv[:, 1:]
            f = (1 - u) * (1 - v) * p00 + u * (1 - v) * p10 + (1 - u) * v * p01 + u * v * p11 - xy
            du = (1 - v) * (p10 - p00) + v * (p11 - p01)
            dv = (1 - u) * (p01 - p00) + u * (p11 - p10)
            det = du[:, 0] * dv[:, 1] - du[:, 1] * dv[:, 0]
            det = np.where(np.abs(det) < 1e-12, 1e-12, det)
            uv = uv - np.column_stack([(f[:, 0] * dv[:, 1] - f[:, 1] * dv[:, 0]) / det,
                                       (du[:, 0] * f[:, 1] - du[:, 1] * f[:, 0]) / det])
        return uv

    def locate(self, xy: np.ndarray, ok_col: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Columns (i, j; -1 outside) and (u, v) of points; ``ok_col`` (ny, nx) bool prefers columns
        that hold an active cell when footprints overlap."""
        n = xy.shape[0]
        g = np.floor(self.guess(xy)).astype(np.int64)
        bi = np.full(n, -1, np.int64)
        bj = np.full(n, -1, np.int64)
        buv = np.zeros((n, 2))
        best = np.full(n, np.inf)
        r = self.reach
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                i = g[:, 0] + di
                j = g[:, 1] + dj
                inside = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)
                if not inside.any():
                    continue
                idx = np.nonzero(inside)[0]
                uv = self.uv(xy[idx], i[idx], j[idx])
                # distance outside the unit square (0 when inside); prefer active columns
                out = np.maximum(np.maximum(-uv, uv - 1), 0).max(1)
                if ok_col is not None:
                    out = out + np.where(ok_col[j[idx], i[idx]], 0.0, 1e-4)
                better = out < best[idx] - 1e-9
                k = idx[better]
                best[k] = out[better]
                bi[k], bj[k], buv[k] = i[idx][better], j[idx][better], uv[better]
        miss = ~(best <= 1e-3)
        bi[miss] = -1
        bj[miss] = -1
        return bi, bj, buv


def _bilinear(zc: np.ndarray, uv: np.ndarray, base: int) -> np.ndarray:
    """Depth at (u, v) on the top (base 0) or bottom (base 4) face. zc (nz, S, 8), uv (S, 2) -> (nz, S)."""
    u, v = np.clip(uv[:, 0], 0, 1), np.clip(uv[:, 1], 0, 1)
    w = np.stack([(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v])  # corner c = 2*dj + di
    return np.einsum("ksc,cs->ks", zc[:, :, base:base + 4], w)


def polyline(grid: Grid, pts: np.ndarray, kref: int | None = None) -> dict:
    """The section along a world polyline ``pts`` (n, 2)."""
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    if pts.shape[0] < 2:
        raise ValueError("a section needs at least two points")
    kref = grid.nz // 2 if kref is None else kref
    loc = Locator(grid.pillar_xy(kref))
    seg = np.diff(pts, axis=0)
    seglen = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seglen)])
    total = float(cum[-1])
    if total <= 0:
        raise ValueError("the section has no length")
    h = max(loc.cell / 6.0, total / MAX_SAMPLES)
    d = np.unique(np.concatenate([np.arange(0.0, total, h), cum, [total]]))
    si = np.clip(np.searchsorted(cum, d, side="right") - 1, 0, len(seglen) - 1)
    t = (d - cum[si]) / np.where(seglen[si] > 0, seglen[si], 1.0)
    xy = pts[si] + seg[si] * t[:, None]
    actcol = (np.asarray(grid.actnum) > 0).any(axis=0)
    ci, cj, _ = loc.locate(xy, actcol)
    key = np.where(ci >= 0, cj * grid.nx + ci, -1)
    change = np.nonzero(np.diff(key) != 0)[0] + 1
    starts = np.concatenate([[0], change])
    ends = np.concatenate([change, [len(d)]]) - 1
    keep = key[starts] >= 0
    starts, ends = starts[keep], ends[keep]
    I, J = ci[starts], cj[starts]
    # entry / exit at the midpoints between the last sample outside and the first inside
    d0 = np.where(starts > 0, 0.5 * (d[np.maximum(starts - 1, 0)] + d[starts]), d[starts])
    d1 = np.where(ends < len(d) - 1, 0.5 * (d[ends] + d[np.minimum(ends + 1, len(d) - 1)]), d[ends])

    def at(dd):
        k = np.clip(np.searchsorted(cum, dd, side="right") - 1, 0, len(seglen) - 1)
        tt = (dd - cum[k]) / np.where(seglen[k] > 0, seglen[k], 1.0)
        return pts[k] + seg[k] * tt[:, None]

    uv0 = loc.uv(at(d0), I, J)
    uv1 = loc.uv(at(d1), I, J)
    return _assemble(grid, I, J, d0, d1, uv0, uv1, cum, xy_path=pts, length=total)


def along_index(grid: Grid, axis: str, index: int, kref: int | None = None) -> dict:
    """The section along grid row (axis 'i': J fixed, I varies) or column (axis 'j')."""
    kref = grid.nz // 2 if kref is None else kref
    p = np.asarray(grid.pillar_xy(kref), dtype=np.float64)
    if axis == "i":
        j = int(np.clip(index, 0, grid.ny - 1))
        face = 0.5 * (p[j, :] + p[j + 1, :])  # (nx+1, 2) face midpoints between columns
        I = np.arange(grid.nx)
        J = np.full(grid.nx, j)
        uv0 = np.column_stack([np.zeros(grid.nx), np.full(grid.nx, 0.5)])
        uv1 = np.column_stack([np.ones(grid.nx), np.full(grid.nx, 0.5)])
    else:
        i = int(np.clip(index, 0, grid.nx - 1))
        face = 0.5 * (p[:, i] + p[:, i + 1])
        J = np.arange(grid.ny)
        I = np.full(grid.ny, i)
        uv0 = np.column_stack([np.full(grid.ny, 0.5), np.zeros(grid.ny)])
        uv1 = np.column_stack([np.full(grid.ny, 0.5), np.ones(grid.ny)])
    step = np.hypot(*np.diff(face, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(step)])
    actcol = (np.asarray(grid.actnum) > 0).any(axis=0)[J, I]
    first, last = (np.nonzero(actcol)[0][[0, -1]] if actcol.any() else (0, len(I) - 1))
    sl = slice(first, last + 1)
    off = cum[first]
    return _assemble(grid, I[sl], J[sl], cum[:-1][sl] - off, cum[1:][sl] - off, uv0[sl], uv1[sl],
                     np.array([0.0, cum[last + 1] - off]), xy_path=face[first:last + 2],
                     length=float(cum[last + 1] - off))


def _assemble(grid, I, J, d0, d1, uv0, uv1, vertices, xy_path, length) -> dict:
    nz = grid.nz
    S = len(I)
    if S == 0:
        return {"S": 0, "nz": nz, "length": length, "path": xy_path, "vertices": vertices,
                "d0": np.zeros(0), "d1": np.zeros(0), "I": np.zeros(0, np.int32), "J": np.zeros(0, np.int32),
                "cells": np.zeros((nz, 0), np.int32), "zt0": np.zeros((nz, 0)), "zt1": np.zeros((nz, 0)),
                "zb0": np.zeros((nz, 0)), "zb1": np.zeros((nz, 0)), "zmin": 0.0, "zmax": 1.0}
    zc = np.asarray(grid.zcorn[:, J, I, :], dtype=np.float64)  # (nz, S, 8)
    zt0, zt1 = _bilinear(zc, uv0, 0), _bilinear(zc, uv1, 0)
    zb0, zb1 = _bilinear(zc, uv0, 4), _bilinear(zc, uv1, 4)
    ai = grid.active_index
    k = np.arange(nz)[:, None]
    cells = ai[(k * grid.ny + J[None, :]) * grid.nx + I[None, :]].astype(np.int32)
    act = cells >= 0
    if act.any():
        zmin = float(min(zt0[act].min(), zt1[act].min()))
        zmax = float(max(zb0[act].max(), zb1[act].max()))
    else:
        zmin, zmax = 0.0, 1.0
    return {"S": S, "nz": nz, "length": float(length), "path": xy_path, "vertices": vertices,
            "d0": d0, "d1": d1, "I": I.astype(np.int32), "J": J.astype(np.int32), "cells": cells,
            "zt0": zt0, "zt1": zt1, "zb0": zb0, "zb1": zb1, "zmin": zmin, "zmax": zmax}


def project_wells(path: np.ndarray, wells: list[dict], tol: float) -> list[dict]:
    """Well paths (world xyz) near the section polyline, as (distance along, depth) points."""
    path = np.asarray(path, dtype=np.float64)
    a, b = path[:-1], path[1:]
    ab = b - a
    L = np.hypot(ab[:, 0], ab[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(L)])
    out = []
    for w in wells:
        p = np.asarray(w["path"], dtype=np.float64)
        if p.shape[0] == 0:
            continue
        q = p[:, None, :2] - a[None]
        t = np.clip((q * ab[None]).sum(-1) / np.maximum(L * L, 1e-12)[None], 0, 1)
        foot = a[None] + t[..., None] * ab[None]
        dist = np.hypot(*(p[:, None, :2] - foot).transpose(2, 0, 1))
        s = dist.argmin(1)
        dmin = dist[np.arange(len(p)), s]
        if dmin.min() > tol:
            continue
        along = cum[s] + t[np.arange(len(p)), s] * L[s]
        near = dmin <= 2 * tol
        out.append({"name": w["name"], "type": w["type"], "kind": w["kind"], "d": along, "z": p[:, 2],
                    "off": dmin, "near": near.astype(np.uint8), "minOff": float(dmin.min())})
    return out
