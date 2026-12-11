"""Corner-point grid -> vertical traces at given map positions (design.md 3.1, methods.md 3.1a).

A trace is a vertical line at ``(X, Y)``. Where it meets the grid is decided interface by interface:
for column ``c`` and interface ``k`` the four corner points (each on its pillar, at its zcorn depth)
span a bilinear patch; the line meets that patch where the patch's map-view bilinear map equals
``(X, Y)`` (inverse bilinear, one quadratic), at the depth of the patch there. Collecting every such
crossing over the candidate columns and sorting by depth gives the line's own sequence of
interfaces. Where the line changes column (two consecutive crossings of different columns, or a column
entered or left through its side, or passed through without crossing any of its interfaces) it is also
cut where it meets the column's side surfaces - the pillar quad at each depth, one quadratic per side -
and each piece gets the layer of the column it is in, from that column's corner depths at the point.
A line through a fault gap (above one wall's top, below the other wall's base) gets one zero-thickness
missing segment where it crosses the fault plane. This is exact for inclined pillars and for faults (a
normal fault's missing section and a reverse fault's repeated section come out as such), given the
convention that a column's side is ruled by horizontal segments between its two pillars; for
non-parallel pillars the trilinear hexahedron's face differs from it by ``t (1 - t) dz ds`` (step 6;
methods.md 3.1a, design.md 39).

With vertical pillars the map-view column of a point does not depend on depth; the result is then
the column's corner depths interpolated bilinearly at the point (``mode="vertical"`` does that for
any grid, taking the column at a reference depth - an approximation for inclined pillars whose error
is measured in methods.md).

Pillar geometry: a pillar is the line through ``coords[i, j, 0:3]`` and ``coords[i, j, 3:6]``; a point
at depth ``z`` on it is ``x1 + (z - z1) (x2 - x1) / (z2 - z1)`` (``x1`` when ``z2 == z1``), the formula
``logatlas/grid/model.py`` and xtgeo use. zcorn ``(ncol+1, nrow+1, nlay+1, 4)``, value index 0..3 =
the cell SW, SE, NW, NE of the pillar. Column ``(i, j)``: SW corner = pillar ``(i, j)`` value 3, SE =
``(i+1, j)`` value 2, NW = ``(i, j+1)`` value 1, NE = ``(i+1, j+1)`` value 0.
"""

from __future__ import annotations

import ctypes
import math
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from ._threads import n_threads

EPS_UV = 1e-9  # inside test in bilinear coordinates (a point on a shared edge is found in both columns)
DUP_DZ = 1e-6  # m: two crossings of the same interface closer than this are one (a shared edge)
NONE, ABOVE, BELOW = -1, -2, -3  # codes of a vertical line's pieces outside every cell (none: no column there)


# ------------------------------------------------------------------------------------------ pillars
def _release_freed_memory() -> bool:
    """Give freed heap memory back to the operating system where the C library keeps it (glibc's
    ``malloc_trim``; elsewhere nothing, False). The threaded vertical-line pass frees many medium-sized
    work arrays that glibc keeps in its per-thread arenas for the rest of the process: on Drogon 2 GB
    beyond the 1.2 GB the process needs after the pass, which raised the peak of every later stage by
    that much (the demo's psf stage: 13.0 GB without this, 11.4 GB with it; methods.md 3.1a). Windows'
    heap returns large blocks itself."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        trim = ctypes.CDLL(None).malloc_trim  # the process's C library
    except (OSError, AttributeError):  # not glibc (musl has no malloc_trim)
        return False
    trim(0)
    return True


def pillar_params(coords: np.ndarray):
    """Per pillar ``(x1, y1, z1, sx, sy)`` with ``x(z) = x1 + (z - z1) sx`` (sx = 0 for a flat pillar)."""
    c = np.asarray(coords, dtype=np.float64)
    x1, y1, z1, x2, y2, z2 = (c[..., i] for i in range(6))
    dz = z2 - z1
    with np.errstate(invalid="ignore", divide="ignore"):
        sx = np.where(dz != 0, (x2 - x1) / np.where(dz != 0, dz, 1.0), 0.0)
        sy = np.where(dz != 0, (y2 - y1) / np.where(dz != 0, dz, 1.0), 0.0)
    return x1, y1, z1, sx, sy


def pillar_xy(coords: np.ndarray, z):
    """x, y of every pillar at depth(s) ``z`` (broadcast against ``coords[..., 0]``): the formula of
    ``logatlas/grid/model.py`` (``x1 + (z - z1) (x2 - x1) / (z2 - z1)``, ``x1`` when ``z2 == z1``)."""
    c = np.asarray(coords, dtype=np.float64)
    x1, y1, z1, x2, y2, z2 = (c[..., i] for i in range(6))
    flat = z2 == z1
    with np.errstate(invalid="ignore", divide="ignore"):
        x = np.where(flat, x1, x1 + (z - z1) * (x2 - x1) / (z2 - z1))
        y = np.where(flat, y1, y1 + (z - z1) * (y2 - y1) / (z2 - z1))
    return x, y


def pillar_deviation(coords: np.ndarray, zcorn: np.ndarray) -> np.ndarray:
    """Horizontal distance (m) a pillar moves between the shallowest and deepest zcorn on it:
    ``(ncol+1, nrow+1)``; 0 for vertical pillars."""
    zc = np.asarray(zcorn, dtype=np.float64)
    zz = zc.reshape(zc.shape[:2] + (-1,))
    with np.errstate(invalid="ignore"):
        lo = np.nanmin(np.where(np.isfinite(zz), zz, np.inf), axis=-1)
        hi = np.nanmax(np.where(np.isfinite(zz), zz, -np.inf), axis=-1)
    ok = np.isfinite(lo) & np.isfinite(hi)
    lo, hi = np.where(ok, lo, 0.0), np.where(ok, hi, 0.0)
    xa, ya = pillar_xy(coords, lo)
    xb, yb = pillar_xy(coords, hi)
    return np.where(ok, np.hypot(xb - xa, yb - ya), 0.0)


def corners_at(coords: np.ndarray, z4: np.ndarray):
    """Map-view corners of every column at the given corner depths ``z4`` ``(ncol+1, nrow+1, 4)`` (the
    zcorn values of one interface) or at one depth for all corners (scalar): ``x, y, z``, each
    ``(4, ncol, nrow)`` in the order SW, SE, NW, NE (bilinear corners u, v = 00, 10, 01, 11)."""
    c = np.asarray(coords, dtype=np.float64)
    z4 = np.broadcast_to(np.asarray(z4, dtype=np.float64), c.shape[:2] + (4,))
    picks = ((slice(None, -1), slice(None, -1), 3), (slice(1, None), slice(None, -1), 2),
             (slice(None, -1), slice(1, None), 1), (slice(1, None), slice(1, None), 0))
    X, Y, Z = [], [], []
    for si, sj, v in picks:
        z = z4[si, sj, v]
        x, y = pillar_xy(c[si, sj], z)
        X.append(x)
        Y.append(y)
        Z.append(z)
    return np.stack(X), np.stack(Y), np.stack(Z)


# ------------------------------------------------------------------------------------------ inverse bilinear
def inverse_bilinear(px, py, x00, y00, x10, y10, x01, y01, x11, y11):
    """``(u, v)`` with ``P(u, v) = (px, py)`` for the bilinear quad ``P = p00 + u e + v f + u v g``;
    the root with ``v`` nearest ``[0, 1]`` (NaN where there is none: degenerate quads, no real root).
    ``k2 v^2 + k1 v + k0 = 0`` solved in the cancellation-free form (``v = k0 / q`` covers the
    parallelogram case ``k2 = 0`` exactly)."""
    ex, ey = x10 - x00, y10 - y00
    fx, fy = x01 - x00, y01 - y00
    gx, gy = x00 - x10 - x01 + x11, y00 - y10 - y01 + y11
    hx, hy = px - x00, py - y00
    k2 = gx * fy - gy * fx
    k1 = (ex * fy - ey * fx) + (hx * gy - hy * gx)
    k0 = hx * ey - hy * ex
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        disc = k1 * k1 - 4.0 * k0 * k2
        sq = np.sqrt(np.where(disc >= 0, disc, np.nan))
        q = -0.5 * (k1 + np.where(k1 >= 0, sq, -sq))
        v1 = k0 / q  # the root that stays finite as k2 -> 0
        v2 = q / k2
        # pick the root inside [0, 1] (distance to the interval), v1 on ties
        d1 = np.maximum(np.maximum(-v1, v1 - 1.0), 0.0)
        d2 = np.maximum(np.maximum(-v2, v2 - 1.0), 0.0)
        d1 = np.where(np.isfinite(d1), d1, np.inf)
        d2 = np.where(np.isfinite(d2), d2, np.inf)
        v = np.where(d2 < d1, v2, v1)
        # u from the component with the larger denominator
        dxn = ex + gx * v
        dyn = ey + gy * v
        u = np.where(np.abs(dxn) >= np.abs(dyn), (hx - fx * v) / dxn, (hy - fy * v) / dyn)
    bad = ~(np.isfinite(u) & np.isfinite(v))
    return np.where(bad, np.nan, u), np.where(bad, np.nan, v)


def _inside(u, v, eps=EPS_UV):
    return (u >= -eps) & (u <= 1.0 + eps) & (v >= -eps) & (v <= 1.0 + eps)


def _bilinear(u, v, a00, a10, a01, a11):
    return (1 - u) * (1 - v) * a00 + u * (1 - v) * a10 + (1 - u) * v * a01 + u * v * a11


# ------------------------------------------------------------------------------------------ candidates
def candidate_pairs(xmin, xmax, ymin, ymax, x, y, tol: float = 1e-6):
    """All (point, box) pairs with the point inside the box (+ ``tol``): a bucket grid over the boxes.
    Boxes with a NaN bound are skipped. Returns ``(point_index, box_index)`` int64 arrays."""
    ok = np.isfinite(xmin) & np.isfinite(xmax) & np.isfinite(ymin) & np.isfinite(ymax)
    bi = np.nonzero(ok)[0]
    if not bi.size or not x.size:
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    x0, x1, y0, y1 = xmin[bi] - tol, xmax[bi] + tol, ymin[bi] - tol, ymax[bi] + tol
    size = float(np.median(np.maximum(x1 - x0, y1 - y0)))
    size = size if size > 0 else 1.0
    X0, Y0 = float(min(x0.min(), np.nanmin(x))), float(min(y0.min(), np.nanmin(y)))
    nbx = int(math.floor((max(x1.max(), np.nanmax(x)) - X0) / size)) + 1
    ib0 = np.floor((x0 - X0) / size).astype(np.int64)
    ib1 = np.floor((x1 - X0) / size).astype(np.int64)
    jb0 = np.floor((y0 - Y0) / size).astype(np.int64)
    jb1 = np.floor((y1 - Y0) / size).astype(np.int64)
    ni_, nj_ = ib1 - ib0 + 1, jb1 - jb0 + 1
    cnt = ni_ * nj_
    box = np.repeat(np.arange(bi.size), cnt)
    off = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    bucket = (jb0[box] + off // ni_[box]) * nbx + (ib0[box] + off % ni_[box])
    order = np.argsort(bucket, kind="stable")
    bucket, box = bucket[order], box[order]
    fin = np.isfinite(x) & np.isfinite(y)
    pts = np.nonzero(fin)[0]
    pb = (np.floor((y[pts] - Y0) / size).astype(np.int64) * nbx + np.floor((x[pts] - X0) / size).astype(np.int64))
    s0 = np.searchsorted(bucket, pb, "left")
    s1 = np.searchsorted(bucket, pb, "right")
    n = s1 - s0
    p = np.repeat(pts, n)
    k = np.repeat(s0, n) + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n))
    b = box[k]
    keep = (x[p] >= x0[b]) & (x[p] <= x1[b]) & (y[p] >= y0[b]) & (y[p] <= y1[b])
    return p[keep], bi[b[keep]]


# ------------------------------------------------------------------------------------------ point location
def locate(coords: np.ndarray, zcorn: np.ndarray, x: np.ndarray, y: np.ndarray, z_ref: float):
    """The column containing each point in the pillar quads at depth ``z_ref`` and the point's bilinear
    coordinates there: ``(col, u, v)`` (col = flat ``i * nrow + j``, -1 outside the grid; the lowest
    column index wins on a shared edge)."""
    cx, cy, _ = corners_at(coords, z_ref)
    ncol, nrow = cx.shape[1:]
    CX, CY = cx.reshape(4, -1), cy.reshape(4, -1)
    p, c = candidate_pairs(CX.min(0), CX.max(0), CY.min(0), CY.max(0), x, y)
    u, v = inverse_bilinear(x[p], y[p], CX[0, c], CY[0, c], CX[1, c], CY[1, c], CX[2, c], CY[2, c], CX[3, c], CY[3, c])
    ins = _inside(u, v)
    p, c, u, v = p[ins], c[ins], u[ins], v[ins]
    order = np.lexsort((c, p))
    p, c, u, v = p[order], c[order], u[order], v[order]
    first = np.ones(p.size, bool)
    first[1:] = p[1:] != p[:-1]
    col = np.full(x.shape, -1, np.int64)
    uu = np.full(x.shape, np.nan)
    vv = np.full(x.shape, np.nan)
    col[p[first]], uu[p[first]], vv[p[first]] = c[first], u[first], v[first]
    return col, uu, vv


def column_depths(zcorn: np.ndarray, col: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Interface depths ``(n, nlay + 1)`` of the given columns at bilinear ``(u, v)``: the column's corner
    depths of each interface interpolated bilinearly (NaN where col < 0)."""
    zc = np.asarray(zcorn, dtype=np.float64)
    ncol, nrow = zc.shape[0] - 1, zc.shape[1] - 1
    ok = col >= 0
    i, j = np.divmod(np.where(ok, col, 0), nrow)
    sw, se = zc[i, j, :, 3], zc[i + 1, j, :, 2]
    nw, ne = zc[i, j + 1, :, 1], zc[i + 1, j + 1, :, 0]
    uu, vv = u[:, None], v[:, None]
    z = (1 - uu) * (1 - vv) * sw + uu * (1 - vv) * se + (1 - uu) * vv * nw + uu * vv * ne
    z[~ok] = np.nan
    return z


class _Pillars:
    """The pillars of the grid's columns and each node's candidate columns (``P``, ``C`` sorted by node).

    A column's map-view footprint at depth z is the quad of its four pillars at z (horizontal slices: the
    side surface between two pillars is ruled by the horizontal lines joining them at equal depth; for
    parallel pillars it is the plane through them). A vertical line changes column where it meets a side
    surface: a root of the cross product of the pillar-to-pillar vector and the pillar-to-line vector, both
    linear in z - one quadratic per side."""

    SIDES = ((0, 1), (1, 3), (3, 2), (2, 0))  # SW-SE, SE-NE, NE-NW, NW-SW (indices into pil)

    def __init__(self, P, C, pil, X1, Y1, Z1, SX, SY, x, y):
        self.P, self.C, self.pil = P, C, pil
        self.X1, self.Y1, self.Z1, self.SX, self.SY = X1, Y1, Z1, SX, SY
        self.x, self.y = x, y

    def cands(self, nodes):
        """(query index, column) for every candidate column of every query node."""
        s0 = np.searchsorted(self.P, nodes, "left")
        cnt = np.searchsorted(self.P, nodes, "right") - s0
        q = np.repeat(np.arange(nodes.size), cnt)
        col = self.C[np.repeat(s0, cnt) + (np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt))]
        return q, col

    def corners(self, col, z):
        """x, y (lists of 4: SW, SE, NW, NE) of the pillars of columns ``col`` at depths ``z``, and their slopes."""
        qx, qy, sx, sy = [], [], [], []
        for pi, pj, vi in self.pil:
            ii, jj = pi[col], pj[col]
            qx.append(self.X1[ii, jj] + (z - self.Z1[ii, jj]) * self.SX[ii, jj])
            qy.append(self.Y1[ii, jj] + (z - self.Z1[ii, jj]) * self.SY[ii, jj])
            sx.append(self.SX[ii, jj])
            sy.append(self.SY[ii, jj])
        return qx, qy, sx, sy

    def column_at(self, nodes, z, uv=False):
        """The column holding each node's vertical line at depth ``z`` (-1: none; the first candidate wins on a
        shared side), and with ``uv`` its bilinear coordinates in that column's pillar quad."""
        q, col = self.cands(nodes)
        qx, qy, _, _ = self.corners(col, z[q])
        u, v = inverse_bilinear(self.x[nodes[q]], self.y[nodes[q]], qx[0], qy[0], qx[1], qy[1], qx[2], qy[2],
                                qx[3], qy[3])
        hit = _inside(u, v, 0.0)
        out = np.full(nodes.size, -1, np.int64)
        hs = q[hit][::-1]  # first hit (lowest candidate) wins: assign in reverse
        out[hs] = col[hit][::-1]
        if not uv:
            return out
        U = np.full(nodes.size, np.nan)
        V = np.full(nodes.size, np.nan)
        U[hs], V[hs] = u[hit][::-1], v[hit][::-1]
        return out, U, V

    def roots(self, nodes, col, z0, z1):
        """Depths strictly inside ``(z0, z1)`` where node ``nodes[i]``'s vertical line meets a side surface of
        column ``col[i]`` (inside the side: between its two pillars). Returns ``(i, depth)``."""
        px, py = self.x[nodes], self.y[nodes]
        qx, qy, sx, sy = self.corners(col, z0)
        L = z1 - z0
        tol = 1e-9 * np.maximum(1.0, np.abs(z0))
        oi, oz = [], []
        for A, B in self.SIDES:
            e0x, e0y = qx[B] - qx[A], qy[B] - qy[A]
            e1x, e1y = sx[B] - sx[A], sy[B] - sy[A]
            r0x, r0y = px - qx[A], py - qy[A]
            r1x, r1y = -sx[A], -sy[A]
            c0 = e0x * r0y - e0y * r0x
            c1 = e0x * r1y + e1x * r0y - e0y * r1x - e1y * r0x
            c2 = e1x * r1y - e1y * r1x
            with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
                disc = c1 * c1 - 4.0 * c2 * c0
                sq = np.sqrt(np.where(disc >= 0.0, disc, np.nan))
                qq = -0.5 * (c1 + np.where(c1 >= 0.0, sq, -sq))
                for r in (qq / c2, c0 / qq):  # both roots, cancellation-free (c0 / qq is the linear root when c2 = 0)
                    ok = np.isfinite(r) & (r > tol) & (r < L - tol)
                    if not ok.any():
                        continue
                    i = np.nonzero(ok)[0]
                    zr = r[i]
                    ex, ey = e0x[i] + zr * e1x[i], e0y[i] + zr * e1y[i]
                    rx, ry = r0x[i] + zr * r1x[i], r0y[i] + zr * r1y[i]
                    ee = ex * ex + ey * ey
                    t = (rx * ex + ry * ey) / ee
                    on = (ee > 0.0) & (t >= -1e-9) & (t <= 1.0 + 1e-9)
                    oi.append(i[on])
                    oz.append(z0[i[on]] + zr[on])
        if not oi:
            return np.zeros(0, np.int64), np.zeros(0)
        return np.concatenate(oi), np.concatenate(oz)

    def pieces(self, nodes, z0, z1):
        """Split each interval ``(z0[s], z1[s])`` of node ``nodes[s]``'s line at its side-surface crossings with
        every candidate column. Returns per piece (ordered by interval, then depth): the interval index, top,
        base, the column holding the line at the piece's mid depth (-1: none) and its bilinear coordinates in
        that column's pillar quad there."""
        q, col = self.cands(nodes)
        ri, rz = self.roots(nodes[q], col, z0[q], z1[q])
        sg = q[ri]
        o = np.lexsort((rz, sg))
        sg, rz = sg[o], rz[o]
        nr = np.bincount(sg, minlength=nodes.size)
        npc = nr + 1
        sub = np.repeat(np.arange(nodes.size), npc)
        j = np.arange(int(npc.sum())) - np.repeat(np.cumsum(npc) - npc, npc)
        rs = (np.cumsum(nr) - nr)[sub]
        rzp = np.concatenate([rz, [0.0]])
        top = np.where(j == 0, z0[sub], rzp[np.where(j == 0, 0, rs + j - 1)])
        bot = np.where(j == nr[sub], z1[sub], rzp[np.minimum(rs + j, rz.size)])
        c, u, v = self.column_at(nodes[sub], 0.5 * (top + bot), uv=True)
        return sub, top, bot, c, u, v

    def state(self, zc, nlay, col, u, v, z):
        """The code of depth ``z`` in column ``col`` at pillar coordinates ``(u, v)``, from the depths of the
        column's interfaces there (bilinear in the corner depths): the flat cell index of layer k (interface k at
        or above z, k + 1 below), ``ABOVE`` / ``BELOW`` the column's top / base, ``NONE`` where all are undefined."""
        def iface(k, sel):
            cs = col[sel]
            return _bilinear(u[sel], v[sel], *[zc[pi[cs], pj[cs], k, vi] for pi, pj, vi in self.pil])

        out = np.full(col.size, NONE, np.int64)
        every = np.arange(col.size)
        f0, fn = iface(0, every), iface(nlay, every)
        above = np.isfinite(f0) & (z < f0)
        below = np.isfinite(fn) & (z >= fn)
        out[above] = ABOVE
        out[below & ~above] = BELOW
        rest = np.nonzero(~(above | below))[0]
        if rest.size:
            best = np.full(rest.size, -1, np.int64)
            anyf = np.zeros(rest.size, bool)
            zr = z[rest]
            for k in range(nlay + 1):
                fk = iface(k, rest)
                fin = np.isfinite(fk)
                anyf |= fin
                best = np.where(fin & (fk <= zr), k, best)
            code = np.where(best == nlay, BELOW, np.where(best < 0, ABOVE, col[rest] * nlay + best))
            out[rest] = np.where(anyf, code, NONE)
        return out


def _assemble(geo, zc, nlay, nodes, cn, cz, cc, ck):
    """The boundaries of the lines ``nodes`` (sorted, each with candidate columns) and the cell below each, from
    their interface crossings ``cn, cz, cc, ck`` (sorted by node, then depth). Returns ``(node, depth, cell)`` in
    order (-1: missing between two cells; the cell of a line's last boundary is unused) and counts.

    The crossings are the backbone: between two crossings in one column the line is in the upper one's cell.
    Every other stretch - between crossings in two columns, above a line's first crossing, below its last, the
    whole of a line with none, each over the candidate columns' depth range - is split at the exact side-surface
    crossings of all candidate columns. A piece in the column of the crossing above it is in that crossing's
    cell (the layer below it), one in the column of the crossing below it in the layer above that, and one in
    any other column (entered and left through its sides) in the layer given by the interfaces' depths at its
    position (``_Pillars.state``). Equal neighbours merge; a line is trimmed to its first and last cell, and the
    pieces outside every cell between them become -1 (missing). A line with no cell that passes directly from
    above one column's top to below another's base (a fault gap) becomes one zero-thickness -1 segment there."""
    m, nc = nodes.size, cn.size
    li = np.searchsorted(nodes, cn)
    nx = np.bincount(li, minlength=m)
    fx = np.cumsum(nx) - nx
    has = nx > 0
    lx = (fx + nx - 1)[has]
    q, col = geo.cands(nodes)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        zt = np.nanmin(np.stack([zc[pi[col], pj[col], 0, vi] for pi, pj, vi in geo.pil]), axis=0)
        zb = np.nanmax(np.stack([zc[pi[col], pj[col], nlay, vi] for pi, pj, vi in geo.pil]), axis=0)
    zlo = np.full(m, np.inf)
    zhi = np.full(m, -np.inf)
    np.fmin.at(zlo, q, zt)
    np.fmax.at(zhi, q, zb)
    zlo[has] = np.fmin(zlo[has], cz[fx[has]])
    zhi[has] = np.fmax(zhi[has], cz[lx])
    free = ~has & np.isfinite(zlo) & np.isfinite(zhi) & (zhi > zlo)
    below = np.where(ck < nlay, cc * nlay + ck, BELOW)  # the cell below each crossing, in its column
    above = np.where(ck > 0, cc * nlay + ck - 1, ABOVE)  # and above it
    # stretches to split: head, between two columns, tail, free
    hl = np.nonzero(has)[0]
    d = np.nonzero((li[1:] == li[:-1]) & (cc[1:] != cc[:-1]))[0] if nc > 1 else np.zeros(0, np.int64)
    fl = np.nonzero(free)[0]
    none = np.full(fl.size, -9, np.int64)
    nh, nd, nt = hl.size, d.size, hl.size
    s_line = np.concatenate([hl, li[d], hl, fl])
    s_z0 = np.concatenate([zlo[hl], cz[d], cz[lx], zlo[fl]])
    s_z1 = np.concatenate([cz[fx[hl]], cz[d + 1], zhi[hl], zhi[fl]])
    s_cu = np.concatenate([np.full(nh, -9, np.int64), cc[d], cc[lx], none])
    s_bu = np.concatenate([np.zeros(nh, np.int64), below[d], below[lx], none])
    s_cl = np.concatenate([cc[fx[hl]], cc[d + 1], np.full(nt, -9, np.int64), none])
    s_al = np.concatenate([above[fx[hl]], above[d + 1], np.zeros(nt, np.int64), none])
    s_anchor = np.concatenate([fx[hl], d, lx, np.full(fl.size, -1, np.int64)])
    ns = s_line.size
    sub, top, bot, pcol, U, V = geo.pieces(nodes[s_line], s_z0, np.maximum(s_z1, s_z0))
    np_ = np.bincount(sub, minlength=ns)
    j = np.arange(sub.size) - np.repeat(np.cumsum(np_) - np_, np_)
    pc = np.full(sub.size, NONE, np.int64)
    mu = pcol == s_cu[sub]
    ml = (pcol == s_cl[sub]) & ~mu
    pc[mu] = s_bu[sub[mu]]
    pc[ml] = s_al[sub[ml]]
    ev = np.nonzero((pcol >= 0) & ~mu & ~ml)[0]
    if ev.size:
        pc[ev] = geo.state(zc, nlay, pcol[ev], U[ev], V[ev], 0.5 * (top[ev] + bot[ev]))
    n_eval = int((pc[ev] >= 0).sum())
    # events per line, in order: head pieces, then each crossing followed by the further pieces of the stretch
    # below it, an end at the range's base; a free line: its pieces and the end
    kind = np.repeat(np.repeat(np.arange(4), [nh, nd, nt, fl.size]), np_)
    xcode = below.copy()
    p0 = (j == 0) & ((kind == 1) | (kind == 2))
    xcode[s_anchor[sub[p0]]] = pc[p0]
    ext = np.zeros(nc, np.int64)
    ext[d] = np_[nh:nh + nd] - 1
    ext[lx] = np_[nh + nd:nh + nd + nt]  # the further tail pieces and the end
    nhead = np.zeros(m, np.int64)
    nhead[hl] = np_[:nh]
    total = np.zeros(m, np.int64)
    total[has] = (nhead + nx + np.bincount(li, weights=ext, minlength=m).astype(np.int64))[has]
    total[fl] = np_[nh + nd + nt:] + 1
    lstart = np.cumsum(total) - total
    E = np.cumsum(ext) - ext
    pos = lstart[li] + nhead[li] + (np.arange(nc) - fx[li]) + (E - E[fx[li]])
    T = int(total.sum())
    ez = np.empty(T)
    ec = np.empty(T, np.int64)
    es = np.zeros(T, bool)
    ez[pos], ec[pos] = cz, xcode
    head = kind == 0
    ph = lstart[s_line[sub[head]]] + j[head]
    ez[ph], ec[ph], es[ph] = top[head], pc[head], j[head] > 0
    mt = ((kind == 1) | (kind == 2)) & (j > 0)
    pm = pos[s_anchor[sub[mt]]] + j[mt]
    ez[pm], ec[pm], es[pm] = top[mt], pc[mt], True
    pe = pos[lx] + np_[nh + nd:nh + nd + nt]
    ez[pe], ec[pe] = zhi[hl], NONE
    fr = kind == 3
    pf = lstart[s_line[sub[fr]]] + j[fr]
    ez[pf], ec[pf], es[pf] = top[fr], pc[fr], j[fr] > 0
    pfe = lstart[fl] + np_[nh + nd + nt:]
    ez[pfe], ec[pfe] = zhi[fl], NONE
    el = np.repeat(np.arange(m), total)
    # merge equal neighbours, trim each line to its cells
    keep = np.ones(T, bool)
    keep[1:] = (el[1:] != el[:-1]) | (ec[1:] != ec[:-1])
    el, ez, ec, es = el[keep], ez[keep], ec[keep], es[keep]
    ci = np.nonzero(ec >= 0)[0]
    lo = np.full(m, np.iinfo(np.int64).max)
    hi = np.full(m, -1, np.int64)
    if ci.size:
        lc = el[ci]
        f1 = np.ones(ci.size, bool)
        f1[1:] = lc[1:] != lc[:-1]
        f2 = np.ones(ci.size, bool)
        f2[:-1] = lc[1:] != lc[:-1]
        lo[lc[f1]] = ci[f1]
        hi[lc[f2]] = ci[f2] + 1
    idx = np.arange(el.size)
    k2 = (idx >= lo[el]) & (idx <= hi[el])
    out_l, out_z, out_c, out_s = el[k2], ez[k2], np.where(ec[k2] >= 0, ec[k2], -1), es[k2]
    is_last = np.ones(out_l.size, bool)
    is_last[:-1] = out_l[1:] != out_l[:-1]
    out_c[is_last] = -1
    is_first = np.ones(out_l.size, bool)
    is_first[1:] = out_l[1:] != out_l[:-1]
    prev = np.concatenate([[-1], out_c[:-1]])
    sw = ~is_first & ~is_last & out_s & (prev >= 0) & (out_c >= 0) & (prev // max(nlay, 1) != out_c // max(nlay, 1))
    counts = {"column_switches": int(sw.sum()), "entries_through_a_side": int((is_first & out_s).sum()),
              "exits_through_a_side": int((is_last & out_s).sum()), "cells_without_an_interface_crossing": n_eval}
    # fault gaps: lines without a cell going from ABOVE straight to BELOW
    g = np.nonzero((el[1:] == el[:-1]) & (ec[:-1] == ABOVE) & (ec[1:] == BELOW) & (hi[el[1:]] < 0))[0]
    if g.size:
        f1 = np.ones(g.size, bool)
        f1[1:] = el[g[1:]] != el[g[:-1]]
        g = g[f1]
        gl, gz = np.repeat(el[g + 1], 2), np.repeat(ez[g + 1], 2)
        out_l = np.concatenate([out_l, gl])
        out_z = np.concatenate([out_z, gz])
        out_c = np.concatenate([out_c, np.full(gl.size, -1, np.int64)])
        o = np.argsort(out_l, kind="stable")
        out_l, out_z, out_c = out_l[o], out_z[o], out_c[o]
    counts["fault_gap_lines"] = int(g.size)
    return nodes[out_l], out_z, out_c, counts
# ------------------------------------------------------------------------------------------ vertical lines
def line_order(nn, kk, zz, cc, n: int, *, depth_first: bool, kernel=True) -> np.ndarray:
    """The permutation sorting crossings by line, then (depth, interface, column) or (interface, depth,
    column): ``np.lexsort``, or with the kernels on a stable sort by line followed by an insertion sort within
    each line (``_numba.line_sort``; the crossings of a line arrive nearly ordered) - the same permutation,
    as (line, interface, column) is unique."""
    k = None
    if kernel and nn.size:
        from logatlas import kernels

        kk_ = kernels.require("seismic")
        k = None if kk_ is None else kk_.get("line_sort")
    if k is None:
        return np.lexsort((cc, kk, zz, nn) if depth_first else (cc, zz, kk, nn))
    o = np.argsort(nn, kind="stable")
    cnt = np.bincount(nn, minlength=n)
    start = np.cumsum(cnt) - cnt
    k(o, start, cnt, zz, kk, cc, bool(depth_first))
    return o


def vertical_lines(coords: np.ndarray, zcorn: np.ndarray, x: np.ndarray, y: np.ndarray, *, chunk: int = 32768,
                   workers: int | None = None):
    """Exact crossings of the vertical lines at ``(x, y)`` with the grid's layer interfaces and its columns'
    side surfaces (``_assemble``; methods.md 3.1a).

    Returns ``zi (n, m + 1)`` the depths of the boundaries in order (NaN rows: the line misses the
    grid), ``cell (n, m)`` the flat cell index ``(i * nrow + j) * nlay + k`` of the segment below each
    boundary (-1: outside the grid between two of its parts; a single zero-thickness -1 segment: a line
    through a fault gap, at the fault plane), and a report. ``m`` is the largest
    number of segments over the lines; shorter lines are padded at the base with zero-thickness
    segments that repeat the last cell (merged as thin cells by ``Earth``). ``workers``: threads over the
    node chunks (default: ``NUMBA_NUM_THREADS`` if set, else all cores; the result does not depend on it).
    The freed work memory is given back at the end (:func:`_release_freed_memory`)."""
    out = _vertical_lines(coords, zcorn, x, y, chunk=chunk, workers=workers)
    _release_freed_memory()  # after the pass's own arrays are gone
    return out


def _vertical_lines(coords, zcorn, x, y, *, chunk, workers):
    c = np.asarray(coords, dtype=np.float64)
    zc = np.asarray(zcorn, dtype=np.float64)
    ncol, nrow, nk1 = zc.shape[0] - 1, zc.shape[1] - 1, zc.shape[2]
    nlay = nk1 - 1
    x = np.asarray(x, dtype=np.float64).ravel()
    y = np.asarray(y, dtype=np.float64).ravel()
    n = x.size
    X1, Y1, Z1, SX, SY = pillar_params(c)
    # column boxes over the whole depth range: every corner point of every interface
    xmin = np.full((ncol, nrow), np.inf)
    xmax = np.full((ncol, nrow), -np.inf)
    ymin = np.full((ncol, nrow), np.inf)
    ymax = np.full((ncol, nrow), -np.inf)
    for k in range(nk1):
        cx, cy, cz = corners_at(c, zc[:, :, k, :])
        with np.errstate(invalid="ignore"):
            xmin = np.fmin(xmin, np.nanmin(cx, axis=0))
            xmax = np.fmax(xmax, np.nanmax(cx, axis=0))
            ymin = np.fmin(ymin, np.nanmin(cy, axis=0))
            ymax = np.fmax(ymax, np.nanmax(cy, axis=0))
    big = ~np.isfinite(xmin)
    xmin[big] = np.nan
    P, C = candidate_pairs(xmin.ravel(), xmax.ravel(), ymin.ravel(), ymax.ravel(), x, y)
    order = np.argsort(P, kind="stable")
    P, C = P[order], C[order]
    # pillars of the four corners of every column (SW, SE, NW, NE) and their zcorn value index
    ci, cj = np.divmod(np.arange(ncol * nrow), nrow)
    pil = [(ci, cj, 3), (ci + 1, cj, 2), (ci, cj + 1, 1), (ci + 1, cj + 1, 0)]
    bounds = np.searchsorted(P, np.arange(0, n + chunk, chunk))

    def crossings(s):
        """The crossings of the candidate pairs of node chunk ``s``: (node, depth, column, interface) lists."""
        out = ([], [], [], [])
        a, b = bounds[s], bounds[s + 1]
        if a == b:
            return out
        p, col = P[a:b], C[a:b]
        px, py = x[p], y[p]
        pars = []
        for pi, pj, vi in pil:
            ii, jj = pi[col], pj[col]
            pars.append((X1[ii, jj], Y1[ii, jj], Z1[ii, jj], SX[ii, jj], SY[ii, jj], ii, jj, vi))
        for k in range(nk1):
            cxs, cys, czs = [], [], []
            for x1, y1, z1, sx, sy, ii, jj, vi in pars:
                z = zc[ii, jj, k, vi]
                cxs.append(x1 + (z - z1) * sx)
                cys.append(y1 + (z - z1) * sy)
                czs.append(z)
            u, v = inverse_bilinear(px, py, cxs[0], cys[0], cxs[1], cys[1], cxs[2], cys[2], cxs[3], cys[3])
            ins = _inside(u, v) & np.isfinite(czs[0] + czs[1] + czs[2] + czs[3])
            if not ins.any():
                continue
            uu, vv = np.clip(u[ins], 0.0, 1.0), np.clip(v[ins], 0.0, 1.0)
            z = _bilinear(uu, vv, czs[0][ins], czs[1][ins], czs[2][ins], czs[3][ins])
            out[0].append(p[ins])
            out[1].append(z)
            out[2].append(col[ins])
            out[3].append(np.full(z.size, k, np.int32))
        return out

    # node chunks are independent and numpy releases the GIL in its loops: threads, results joined in chunk
    # order (the same arrays as one thread)
    n_chunks = bounds.size - 1
    nw = max(1, min(int(workers) if workers else n_threads(), n_chunks))
    if nw > 1:
        with ThreadPoolExecutor(nw) as ex:
            parts = list(ex.map(crossings, range(n_chunks)))
    else:
        parts = [crossings(s) for s in range(n_chunks)]
    rec_n, rec_z, rec_c, rec_k = ([a for part in parts for a in part[i]] for i in range(4))
    if rec_n:
        nn, zz = np.concatenate(rec_n), np.concatenate(rec_z)
        cc, kk = np.concatenate(rec_c), np.concatenate(rec_k)
    else:
        nn = cc = np.zeros(0, np.int64)
        zz = np.zeros(0)
        kk = np.zeros(0, np.int32)
    # one interface found twice at (almost) the same depth: a point on an edge shared by two columns
    # (sorted by node, interface, depth, column: such pairs are neighbours; the lower column index stays)
    order = line_order(nn, kk, zz, cc, n, depth_first=False)
    nn, zz, cc, kk = nn[order], zz[order], cc[order], kk[order]
    if nn.size > 1:
        dup = np.zeros(nn.size, bool)
        dup[1:] = (nn[1:] == nn[:-1]) & (kk[1:] == kk[:-1]) & (np.abs(zz[1:] - zz[:-1]) < DUP_DZ)
        nn, zz, cc, kk = nn[~dup], zz[~dup], cc[~dup], kk[~dup]
    order = line_order(nn, kk, zz, cc, n, depth_first=True)  # along each line by depth (equal: interface order)
    nn, zz, cc, kk = nn[order], zz[order], cc[order], kk[order]
    n_cross = int(nn.size)
    geo = _Pillars(P, C, pil, X1, Y1, Z1, SX, SY, x, y)
    xb = np.searchsorted(nn, np.arange(0, n + chunk, chunk))

    def assemble(s):
        a, b = bounds[s], bounds[s + 1]
        if a == b:
            return None
        p = P[a:b]
        nodes = p[np.concatenate([[True], p[1:] != p[:-1]])]
        u, w = xb[s], xb[s + 1]
        return _assemble(geo, zc, nlay, nodes, nn[u:w], zz[u:w], cc[u:w], kk[u:w])

    if nw > 1:
        with ThreadPoolExecutor(nw) as ex:
            parts = [r for r in ex.map(assemble, range(n_chunks)) if r is not None]
    else:
        parts = [r for r in (assemble(s) for s in range(n_chunks)) if r is not None]
    # lines without a cell: again, with boxes that hold each column's pillars over its own and its side
    # neighbours' depth range - a line through a fault gap (from above one wall's top to below the other's base,
    # on the fault plane between them) is generally in neither column's box of corner points
    got = np.concatenate([np.unique(r[0]) for r in parts]) if parts else np.zeros(0, np.int64)
    rest = np.setdiff1d(np.arange(n), got, assume_unique=True)
    if rest.size:
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            ztop = np.nanmin(np.stack([zc[pi, pj, 0, vi] for pi, pj, vi in pil]), axis=0).reshape(ncol, nrow)
            zbas = np.nanmax(np.stack([zc[pi, pj, nlay, vi] for pi, pj, vi in pil]), axis=0).reshape(ncol, nrow)
        za, zb = ztop.copy(), zbas.copy()
        for sl_a, sl_b in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
                           ((slice(None), slice(1, None)), (slice(None), slice(None, -1)))):
            for u_, v_ in ((sl_a, sl_b), (sl_b, sl_a)):
                za[u_] = np.fmin(za[u_], ztop[v_])
                zb[u_] = np.fmax(zb[u_], zbas[v_])
        bx = [np.full(ncol * nrow, v) for v in (np.inf, -np.inf, np.inf, -np.inf)]
        for pi, pj, vi in pil:
            for zz_ in (za.ravel(), zb.ravel()):
                px_ = X1[pi, pj] + (zz_ - Z1[pi, pj]) * SX[pi, pj]
                py_ = Y1[pi, pj] + (zz_ - Z1[pi, pj]) * SY[pi, pj]
                bx = [np.fmin(bx[0], px_), np.fmax(bx[1], px_), np.fmin(bx[2], py_), np.fmax(bx[3], py_)]
        bad = ~np.isfinite(bx[0])
        bx[0][bad] = np.nan
        P2, C2 = candidate_pairs(bx[0], bx[1], bx[2], bx[3], x[rest], y[rest])
        if P2.size:
            P2 = rest[P2]
            o = np.argsort(P2, kind="stable")
            P2, C2 = P2[o], C2[o]
            geo2 = _Pillars(P2, C2, pil, X1, Y1, Z1, SX, SY, x, y)
            e = np.zeros(0, np.int64)
            r2 = _assemble(geo2, zc, nlay, np.unique(P2), e, np.zeros(0), e, e)
            if r2[0].size:
                parts.append(r2)
    counts = {k: sum(r[3][k] for r in parts) for k in ("column_switches", "entries_through_a_side",
                                                       "exits_through_a_side", "cells_without_an_interface_crossing",
                                                       "fault_gap_lines")}
    if parts:
        nn = np.concatenate([r[0] for r in parts])
        zz = np.concatenate([r[1] for r in parts])
        seg_cell = np.concatenate([r[2] for r in parts])
        if rest.size:
            o = np.argsort(nn, kind="stable")
            nn, zz, seg_cell = nn[o], zz[o], seg_cell[o]
    else:
        nn, zz, seg_cell = np.zeros(0, np.int64), np.zeros(0), np.zeros(0, np.int64)
    cnt = np.bincount(nn, minlength=n)
    two = cnt >= 2  # a line meeting the grid at a single point (and no side) is outside
    keep = two[nn]
    nn, zz, seg_cell = nn[keep], zz[keep], seg_cell[keep]
    cnt = np.where(two, cnt, 0)
    m = max(int(cnt.max()) - 1 if cnt.size else 0, 1)
    zi = np.full((n, m + 1), np.nan)
    cell = np.full((n, m), -1, np.int64)
    start = np.cumsum(cnt) - cnt
    rank = np.arange(nn.size) - np.repeat(start, cnt)
    zi[nn, rank] = zz
    a = np.nonzero(nn[1:] == nn[:-1])[0] if nn.size > 1 else np.zeros(0, np.int64)
    cell[nn[a], rank[a]] = seg_cell[a]
    # drop segments of exactly zero thickness (pinched-out layers, the repeated depths of a missing section):
    # they add 0 to every time and their interfaces have R = 0 once Earth merges them, so the result is the
    # same bits; a line whose segments all have zero thickness keeps its first one
    rows = np.nonzero(two)[0]
    zr, cr, nseg = zi[rows], cell[rows], cnt[rows] - 1
    s_idx = np.arange(m)[None, :]
    real = s_idx < nseg[:, None]
    with np.errstate(invalid="ignore"):
        keep = real & (zr[:, 1:] > zr[:, :-1])
    none_kept = ~keep.any(axis=1)
    keep[none_kept, 0] = True
    kcnt = keep.sum(axis=1)
    m2 = max(int(kcnt.max()) if kcnt.size else 1, 1)
    zi = np.full((n, m2 + 1), np.nan)
    cell = np.full((n, m2), -1, np.int64)
    rr, ss = np.nonzero(keep)
    q = np.arange(rr.size) - np.repeat(np.cumsum(kcnt) - kcnt, kcnt)
    zi[rows[rr], q + 1] = zr[rr, ss + 1]
    cell[rows[rr], q] = cr[rr, ss]
    zi[rows, 0] = zr[:, 0]
    # pad shorter lines at the base with zero-thickness segments repeating the last cell
    last = np.zeros(n, np.int64)
    last[rows] = kcnt
    for r in range(1, m2 + 1):
        pad = two & (last < r)
        if pad.any():
            zi[pad, r] = zi[pad, last[pad]]
    for r in range(1, m2):
        pad = two & (last <= r)
        if pad.any():
            cell[pad, r] = cell[pad, last[pad] - 1]
    rep = {"lines": int(n), "outside": int((~two).sum()), "segments_max": int(m2),
           "segments_before_dropping_zero_thickness": int(m), **counts, "candidate_pairs": int(P.size),
           "interface_crossings": n_cross, "boundaries": int(nn.size), "rows_with_crossings": int(rows.size)}
    return zi, cell, rep
