"""Corner-point grid -> vertical traces at given map positions (design.md 3.1, methods.md 3.1a).

A trace is a vertical line at ``(X, Y)``. Where it meets the grid is decided interface by interface:
for column ``c`` and interface ``k`` the four corner points (each on its pillar, at its zcorn depth)
span a bilinear patch; the line meets that patch where the patch's map-view bilinear map equals
``(X, Y)`` (inverse bilinear, one quadratic), at the depth of the patch there. Collecting every such
crossing over the candidate columns and sorting by depth gives the line's own sequence of
interfaces and, between consecutive crossings, the cell it passes through. This is exact for
inclined pillars and for faults (a normal fault's missing section and a reverse fault's repeated
section come out as such); the only approximation is inside the segment between two crossings that
belong to different columns, where the line crosses a pillar surface: the whole segment is given to
the column that contains the line at the segment's mid depth (pillar quad at that depth), so the
switch depth is placed to within that segment (at most about one cell thickness).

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

import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from ._threads import n_threads

EPS_UV = 1e-9  # inside test in bilinear coordinates (a point on a shared edge is found in both columns)
DUP_DZ = 1e-6  # m: two crossings of the same interface closer than this are one (a shared edge)


# ------------------------------------------------------------------------------------------ pillars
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
    """Exact crossings of the vertical lines at ``(x, y)`` with the grid's layer interfaces.

    Returns ``zi (n, m + 1)`` the depths of the crossings in order (NaN rows: the line misses the
    grid), ``cell (n, m)`` the flat cell index ``(i * nrow + j) * nlay + k`` of the segment below each
    crossing (-1: outside the grid between two of its parts), and a report. ``m`` is the largest
    number of segments over the lines; shorter lines are padded at the base with zero-thickness
    segments that repeat the last cell (merged as thin cells by ``Earth``). ``workers``: threads over the
    node chunks (default: ``NUMBA_NUM_THREADS`` if set, else all cores; the result does not depend on it)."""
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
    cnt = np.bincount(nn, minlength=n)
    m = max(int(cnt.max()) - 1 if cnt.size else 0, 1)
    zi = np.full((n, m + 1), np.nan)
    cell = np.full((n, m), -1, np.int64)
    start = np.cumsum(cnt) - cnt
    rank = np.arange(nn.size) - np.repeat(start, cnt)
    two = cnt >= 2  # lines meeting the grid at a single point are outside
    keep = two[nn]
    zi[nn[keep], rank[keep]] = zz[keep]
    # segments between consecutive crossings of a node
    a = np.nonzero(keep[:-1] & (nn[1:] == nn[:-1]))[0] if nn.size > 1 else np.zeros(0, np.int64)
    b = a + 1
    cell_a = np.where(kk[a] < nlay, cc[a] * nlay + kk[a], -1)
    cell_b = np.where(kk[b] > 0, cc[b] * nlay + kk[b] - 1, -1)
    seg = cell_a.copy()
    diff = cc[a] != cc[b]
    n_switch = int(diff.sum())
    if n_switch:
        # the line crosses pillar surfaces between these two crossings: give the segment to the column that
        # contains the line at the segment's mid depth (pillar quads at that depth), among the line's
        # candidate columns; a column other than the two crossings' takes layer ka when the layer is
        # continuous (ka = kb - 1), else the upper crossing's cell
        d = np.nonzero(diff)[0]
        zm = 0.5 * (zz[a[d]] + zz[b[d]])
        pts = nn[a[d]]
        s0 = np.searchsorted(P, pts, "left")
        s1 = np.searchsorted(P, pts, "right")
        cnt_c = s1 - s0
        sg = np.repeat(np.arange(d.size), cnt_c)
        col = C[np.repeat(s0, cnt_c) + (np.arange(cnt_c.sum()) - np.repeat(np.cumsum(cnt_c) - cnt_c, cnt_c))]
        qx, qy = [], []
        for pi, pj, vi in pil:
            ii, jj = pi[col], pj[col]
            qx.append(X1[ii, jj] + (zm[sg] - Z1[ii, jj]) * SX[ii, jj])
            qy.append(Y1[ii, jj] + (zm[sg] - Z1[ii, jj]) * SY[ii, jj])
        u, v = inverse_bilinear(x[pts[sg]], y[pts[sg]], qx[0], qy[0], qx[1], qy[1], qx[2], qy[2], qx[3], qy[3])
        hit = _inside(u, v, 0.0)
        mid_col = np.full(d.size, -1, np.int64)
        hs = sg[hit][::-1]  # first hit (lowest candidate) wins: assign in reverse
        mid_col[hs] = col[hit][::-1]
        ka, kb = kk[a[d]], kk[b[d]]
        other = np.where((ka == kb - 1) & (ka < nlay) & (mid_col >= 0), mid_col * nlay + ka, cell_a[d])
        seg[d] = np.where(mid_col == cc[a[d]], cell_a[d], np.where(mid_col == cc[b[d]], cell_b[d], other))
    cell[nn[a], rank[a]] = seg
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
           "segments_before_dropping_zero_thickness": int(m), "column_switches": n_switch,
           "candidate_pairs": int(P.size), "crossings": int(nn.size), "rows_with_crossings": int(rows.size)}
    return zi, cell, rep
