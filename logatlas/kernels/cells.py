"""Point location in a corner-point grid, compiled: the same cells as xtgeo's
``Grid.get_ijk_from_points(method="spatial", activeonly=False)``.

What xtgeo 4.28 does, established by probing it (``docs/performance.md`` 17.3; xtgeo's C++ source
is not part of its wheel): a point is in a cell when the cell's point-in-hexahedron test
(``PointInHexahedronMethod.Optimized``) says so; that test is the *isoparametric* one - the
point's trilinear coordinates ``(u, v, w)`` lie in ``[0, 1]`` up to about 1e-9 - except for
cells whose top or base face is concave in map view, which use planes. A point inside several
cells (on a shared face, edge or corner) gets the one with the lowest ``(i, j, k)``.

How this module gets the same answer without xtgeo's spatial index (several GB at 10 M cells):

* candidates: the columns whose map-view box contains the point (a bucket grid over the
  columns), then in each column the layers whose depth range contains it (two binary searches
  when the corner depths grow with k, a scan otherwise), visited in xtgeo's order
  (``i``, then ``j``, then ``k``);
* the cell's corners in float64 from the pillars and corner depths (the same formula as
  ``grid/model.py: _cell_corners``);
* the trilinear coordinates by Newton's method. A point whose coordinates are all at least
  ``BAND`` (1e-6) inside ``[0, 1]`` is inside; one at least ``BAND`` outside is outside.
  Anything else - within ``BAND`` of a face (the "on a cell face" case), Newton not converging,
  a degenerate or folded cell, a cell whose top or base is not strictly convex in map view, a
  corner without a depth - is *undecided*, and for those xtgeo's own test decides, cell by cell
  in the same order (:func:`logatlas.grid.wells.locate`). So the result is xtgeo's by
  construction wherever the band is honoured; ``tests/test_kernels.py`` compares all samples of
  Drogon, Volve and the synthetic grids, and points on faces, edges and corners.
"""

from __future__ import annotations

import numpy as np

BAND = 1e-6  # in trilinear coordinates: closer than this to a face -> xtgeo decides
PAD = 1e-3  # metres around boxes: candidates only, never a decision


def build():
    from numba import njit, prange

    band = BAND
    pad = PAD
    nan = np.nan

    @njit(cache=True, nogil=True, error_model="numpy")
    def corner_xyz(coords, zcorn, i, j, k, out):
        """The 8 corners of cell (i, j, k): top sw, se, nw, ne, then base (xtgeo's order)."""
        for c in range(8):
            di = c & 1
            dj = (c >> 1) & 1
            kk = k + (c >> 2)
            z = np.float64(zcorn[i + di, j + dj, kk, 3 - (c & 3)])
            x1 = coords[i + di, j + dj, 0]
            y1 = coords[i + di, j + dj, 1]
            z1 = coords[i + di, j + dj, 2]
            x2 = coords[i + di, j + dj, 3]
            y2 = coords[i + di, j + dj, 4]
            z2 = coords[i + di, j + dj, 5]
            if z2 == z1:
                out[c, 0] = x1
                out[c, 1] = y1
            else:
                out[c, 0] = x1 + (z - z1) * (x2 - x1) / (z2 - z1)
                out[c, 1] = y1 + (z - z1) * (y2 - y1) / (z2 - z1)
            out[c, 2] = z

    @njit(cache=True, nogil=True, error_model="numpy")
    def strictly_convex(q0x, q0y, q1x, q1y, q2x, q2y, q3x, q3y):
        """Quadrilateral (in order) strictly convex in map view, with a relative margin."""
        xs = (q0x, q1x, q2x, q3x)
        ys = (q0y, q1y, q2y, q3y)
        size = 0.0
        for a in range(4):
            size = max(size, abs(xs[a] - xs[(a + 1) % 4]) + abs(ys[a] - ys[(a + 1) % 4]))
        if not size > 0:
            return False
        pos = 0
        neg = 0
        for a in range(4):
            b, c = (a + 1) % 4, (a + 2) % 4
            s = (xs[b] - xs[a]) * (ys[c] - ys[b]) - (ys[b] - ys[a]) * (xs[c] - xs[b])
            if s > 1e-9 * size * size:
                pos += 1
            elif s < -1e-9 * size * size:
                neg += 1
        return pos == 4 or neg == 4

    @njit(cache=True, nogil=True, error_model="numpy")
    def collapsed_surface(cn, ox, oy, oz, px, py, pz):
        """A cell of zero thickness (top = base at every pillar: a pinch-out) holds no volume: a
        point clearly off its surface is outside (0); one on it (within 1e-6 m) is undecided (9)."""
        u = v = 0.5
        for it in range(60):
            fx = fy = 0.0
            jxu = jxv = jyu = jyv = 0.0
            for c in range(4):
                bu = u if c & 1 else 1.0 - u
                bv = v if (c >> 1) & 1 else 1.0 - v
                su = 1.0 if c & 1 else -1.0
                sv = 1.0 if (c >> 1) & 1 else -1.0
                x, y = cn[c, 0] - ox, cn[c, 1] - oy
                fx += bu * bv * x
                fy += bu * bv * y
                jxu += su * bv * x
                jxv += bu * sv * x
                jyu += su * bv * y
                jyv += bu * sv * y
            fx -= px
            fy -= py
            det = jxu * jyv - jxv * jyu
            if not abs(det) > 0:
                return 9
            d1 = (fx * jyv - jxv * fy) / det
            d2 = (jxu * fy - fx * jyu) / det
            u -= d1
            v -= d2
            if not (abs(u) < 1e6 and abs(v) < 1e6):
                return 9
            if abs(d1) < 1e-11 and abs(d2) < 1e-11:
                if u < -band or u > 1 + band or v < -band or v > 1 + band:
                    return 0
                zs = 0.0
                for c in range(4):
                    bu = u if c & 1 else 1.0 - u
                    bv = v if (c >> 1) & 1 else 1.0 - v
                    zs += bu * bv * (cn[c, 2] - oz)
                return 0 if abs(pz - zs) > 1e-6 else 9
        return 9

    @njit(cache=True, nogil=True, error_model="numpy")
    def classify(cn, px, py, pz):
        """0 outside, 1 inside, >= 2 undecided (xtgeo decides) for one cell: 2 within the band of a
        face, 3 undefined corner, 4 top or base not strictly convex in map view, 5 degenerate,
        6 diverged, 7 not converged, 8 folded."""
        xmin = xmax = cn[0, 0]
        ymin = ymax = cn[0, 1]
        zmin = zmax = cn[0, 2]
        for c in range(8):
            for d in range(3):
                if cn[c, d] != cn[c, d]:
                    return 3
            xmin = min(xmin, cn[c, 0])
            xmax = max(xmax, cn[c, 0])
            ymin = min(ymin, cn[c, 1])
            ymax = max(ymax, cn[c, 1])
            zmin = min(zmin, cn[c, 2])
            zmax = max(zmax, cn[c, 2])
        if px < xmin - pad or px > xmax + pad or py < ymin - pad or py > ymax + pad or pz < zmin - pad or pz > zmax + pad:
            return 0
        # top (0 1 3 2) and base (4 5 7 6) strictly convex in map view, else xtgeo may use planes
        if not strictly_convex(cn[0, 0], cn[0, 1], cn[1, 0], cn[1, 1], cn[3, 0], cn[3, 1], cn[2, 0], cn[2, 1]):
            return 4
        if not strictly_convex(cn[4, 0], cn[4, 1], cn[5, 0], cn[5, 1], cn[7, 0], cn[7, 1], cn[6, 0], cn[6, 1]):
            return 4
        size = max(xmax - xmin, ymax - ymin, zmax - zmin)
        if not size > 0:
            return 3
        # relative to corner 0: map coordinates are ~1e6, cells ~1e2 (precision of the solve)
        ox, oy, oz = cn[0, 0], cn[0, 1], cn[0, 2]
        px -= ox
        py -= oy
        pz -= oz
        collapsed = True
        for c in range(4):
            if cn[c + 4, 2] != cn[c, 2] or cn[c + 4, 0] != cn[c, 0] or cn[c + 4, 1] != cn[c, 1]:
                collapsed = False
        if collapsed:
            return collapsed_surface(cn, ox, oy, oz, px, py, pz)
        u = v = w = 0.5
        converged = False
        step = np.inf
        for it in range(100):
            fx = fy = fz = 0.0
            jxu = jxv = jxw = jyu = jyv = jyw = jzu = jzv = jzw = 0.0
            for c in range(8):
                bu = u if c & 1 else 1.0 - u
                bv = v if (c >> 1) & 1 else 1.0 - v
                bw = w if c >> 2 else 1.0 - w
                su = 1.0 if c & 1 else -1.0
                sv = 1.0 if (c >> 1) & 1 else -1.0
                sw = 1.0 if c >> 2 else -1.0
                nn = bu * bv * bw
                du = su * bv * bw
                dv = bu * sv * bw
                dw = bu * bv * sw
                x, y, z = cn[c, 0] - ox, cn[c, 1] - oy, cn[c, 2] - oz
                fx += nn * x
                fy += nn * y
                fz += nn * z
                jxu += du * x
                jxv += dv * x
                jxw += dw * x
                jyu += du * y
                jyv += dv * y
                jyw += dw * y
                jzu += du * z
                jzv += dv * z
                jzw += dw * z
            fx -= px
            fy -= py
            fz -= pz
            det = (jxu * (jyv * jzw - jyw * jzv) - jxv * (jyu * jzw - jyw * jzu) + jxw * (jyu * jzv - jyv * jzu))
            if not abs(det) > 1e-12 * size * size * size:
                return 5
            # Cramer: J d = f
            d1 = (fx * (jyv * jzw - jyw * jzv) - jxv * (fy * jzw - jyw * fz) + jxw * (fy * jzv - jyv * fz)) / det
            d2 = (jxu * (fy * jzw - jyw * fz) - fx * (jyu * jzw - jyw * jzu) + jxw * (jyu * fz - fy * jzu)) / det
            d3 = (jxu * (jyv * fz - fy * jzv) - jxv * (jyu * fz - fy * jzu) + fx * (jyu * jzv - jyv * jzu)) / det
            u -= d1
            v -= d2
            w -= d3
            if not (abs(u) < 1e6 and abs(v) < 1e6 and abs(w) < 1e6):
                return 6
            step = max(abs(d1), abs(d2), abs(d3))
            if step < 1e-11:
                converged = True
                break
        if not converged and not step < 1e-8:  # slow (linear) convergence near a pinched edge is fine to 1e-8
            return 7
        # the Jacobian keeps its sign over the cell (no fold): checked at the 8 corners
        for c in range(8):
            a = 1.0 if c & 1 else 0.0
            b = 1.0 if (c >> 1) & 1 else 0.0
            g = 1.0 if c >> 2 else 0.0
            ju = np.zeros(3)
            jv = np.zeros(3)
            jw = np.zeros(3)
            for e in range(8):
                bu = a if e & 1 else 1.0 - a
                bv = b if (e >> 1) & 1 else 1.0 - b
                bw = g if e >> 2 else 1.0 - g
                su = 1.0 if e & 1 else -1.0
                sv = 1.0 if (e >> 1) & 1 else -1.0
                sw = 1.0 if e >> 2 else -1.0
                for d in range(3):
                    ju[d] += su * bv * bw * cn[e, d]
                    jv[d] += bu * sv * bw * cn[e, d]
                    jw[d] += bu * bv * sw * cn[e, d]
            dc = (ju[0] * (jv[1] * jw[2] - jv[2] * jw[1]) - jv[0] * (ju[1] * jw[2] - ju[2] * jw[1])
                  + jw[0] * (ju[1] * jv[2] - ju[2] * jv[1]))
            if dc * det < 0:  # folded (a zero at a pinched corner is fine)
                return 8
        lo_ = -band
        hi_ = 1.0 + band
        if u < lo_ or u > hi_ or v < lo_ or v > hi_ or w < lo_ or w > hi_:
            return 0
        if u > band and u < 1.0 - band and v > band and v < 1.0 - band and w > band and w < 1.0 - band:
            return 1
        return 2

    @njit(cache=True, nogil=True, error_model="numpy")
    def zrange(zcorn, i, j, k):
        lo = np.inf
        hi = -np.inf
        for c in range(8):
            z = np.float64(zcorn[i + (c & 1), j + ((c >> 1) & 1), k + (c >> 2), 3 - (c & 3)])
            if z != z:
                return -np.inf, np.inf  # undefined depth: never excluded here
            lo = min(lo, z)
            hi = max(hi, z)
        return lo, hi

    @njit(cache=True, nogil=True, error_model="numpy")
    def candidates(coords, zcorn, colbox, monotone, bins, binstart, bincols, px, py, pz, ccell, cstat, cn, full):
        """Candidate cells of one point in xtgeo's order with their status (outside ones left out);
        returns their number. Stops after the first 'inside' unless ``full``."""
        ncol = zcorn.shape[0] - 1
        nrow = zcorn.shape[1] - 1
        nlay = zcorn.shape[2] - 1
        x0, y0, bw, bh, nbx, nby = bins[0], bins[1], bins[2], bins[3], int(bins[4]), int(bins[5])
        bx = int(np.floor((px - x0) / bw))
        by = int(np.floor((py - y0) / bh))
        if bx < 0 or by < 0 or bx >= nbx or by >= nby:
            return 0
        b = bx * nby + by
        m = 0
        for q in range(binstart[b], binstart[b + 1]):
            col = bincols[q]
            i = col // nrow
            j = col % nrow
            if px < colbox[i, j, 0] - pad or px > colbox[i, j, 1] + pad or py < colbox[i, j, 2] - pad or py > colbox[i, j, 3] + pad:
                continue
            if pz < colbox[i, j, 4] - pad or pz > colbox[i, j, 5] + pad:
                continue
            k0 = 0
            if monotone[i, j]:
                lo, hi = 0, nlay  # first k whose deepest corner reaches the point
                while lo < hi:
                    mid = (lo + hi) // 2
                    if zrange(zcorn, i, j, mid)[1] + pad < pz:
                        lo = mid + 1
                    else:
                        hi = mid
                k0 = lo
            for k in range(k0, nlay):
                zl, zh = zrange(zcorn, i, j, k)
                if monotone[i, j] and zl - pad > pz:
                    break
                if zl - pad > pz or zh + pad < pz:
                    continue
                corner_xyz(coords, zcorn, i, j, k, cn)
                s = classify(cn, px, py, pz)
                if s == 0:
                    continue
                if m < ccell.shape[0]:
                    ccell[m] = (i * nrow + j) * nlay + k
                    cstat[m] = s
                m += 1
                if s == 1 and not full:
                    return m
        return m

    @njit(cache=True, nogil=True, parallel=True, error_model="numpy")
    def locate(coords, zcorn, colbox, monotone, bins, binstart, bincols, x, y, z, out):
        """out[p] = linear cell index (i, j, k order) when the point is inside exactly one cell and
        clear of every other candidate, -1 when it is clearly in none, -2 otherwise: undecided, or
        possibly in two cells - then xtgeo's choice depends on the point before it (it tries the
        previous point's cell first), which :func:`logatlas.grid.wells._decide_with_xtgeo` follows."""
        n = x.shape[0]
        for p in prange(n):
            ccell = np.empty(64, dtype=np.int64)
            cstat = np.empty(64, dtype=np.int8)
            cn = np.empty((8, 3))
            m = candidates(coords, zcorn, colbox, monotone, bins, binstart, bincols, x[p], y[p], z[p], ccell, cstat, cn, True)
            res = -1
            if m > ccell.shape[0]:
                res = -2
            elif m == 1 and cstat[0] == 1:
                res = ccell[0]
            elif m > 0:
                res = -2
            out[p] = res

    @njit(cache=True, nogil=True, error_model="numpy")
    def column_boxes(coords, zcorn, colbox, monotone):
        """Map-view box and depth range of every column (all its corners), and whether every corner
        depth grows with k (then a column's layers can be bisected)."""
        ncol = zcorn.shape[0] - 1
        nrow = zcorn.shape[1] - 1
        nlay = zcorn.shape[2] - 1
        for i in range(ncol):
            for j in range(nrow):
                xmin = ymin = zmin = np.inf
                xmax = ymax = zmax = -np.inf
                mono = True
                for c in range(4):
                    di = c & 1
                    dj = (c >> 1) & 1
                    s = 3 - c
                    zlo = np.inf
                    zhi = -np.inf
                    prev = -np.inf
                    for k in range(nlay + 1):
                        zz = np.float64(zcorn[i + di, j + dj, k, s])
                        if zz != zz:
                            mono = False
                            continue
                        if zz < prev:
                            mono = False
                        prev = zz
                        zlo = min(zlo, zz)
                        zhi = max(zhi, zz)
                    if zlo > zhi:
                        continue
                    x1 = coords[i + di, j + dj, 0]
                    y1 = coords[i + di, j + dj, 1]
                    z1 = coords[i + di, j + dj, 2]
                    x2 = coords[i + di, j + dj, 3]
                    y2 = coords[i + di, j + dj, 4]
                    z2 = coords[i + di, j + dj, 5]
                    for zz in (zlo, zhi):
                        if z2 == z1:
                            xx, yy = x1, y1
                        else:
                            xx = x1 + (zz - z1) * (x2 - x1) / (z2 - z1)
                            yy = y1 + (zz - z1) * (y2 - y1) / (z2 - z1)
                        xmin = min(xmin, xx)
                        xmax = max(xmax, xx)
                        ymin = min(ymin, yy)
                        ymax = max(ymax, yy)
                    zmin = min(zmin, zlo)
                    zmax = max(zmax, zhi)
                colbox[i, j, 0] = xmin
                colbox[i, j, 1] = xmax
                colbox[i, j, 2] = ymin
                colbox[i, j, 3] = ymax
                colbox[i, j, 4] = zmin
                colbox[i, j, 5] = zmax
                monotone[i, j] = mono

    @njit(cache=True, nogil=True, error_model="numpy")
    def bucket(colbox, bins, counts_only, binstart, bincols):
        ncol, nrow = colbox.shape[0], colbox.shape[1]
        x0, y0, bw, bh, nbx, nby = bins[0], bins[1], bins[2], bins[3], int(bins[4]), int(bins[5])
        fill = np.zeros(nbx * nby + 1, dtype=np.int64)
        for i in range(ncol):
            for j in range(nrow):
                if not colbox[i, j, 0] <= colbox[i, j, 1]:
                    continue
                a0 = max(0, int(np.floor((colbox[i, j, 0] - pad - x0) / bw)))
                a1 = min(nbx - 1, int(np.floor((colbox[i, j, 1] + pad - x0) / bw)))
                b0 = max(0, int(np.floor((colbox[i, j, 2] - pad - y0) / bh)))
                b1 = min(nby - 1, int(np.floor((colbox[i, j, 3] + pad - y0) / bh)))
                for a in range(a0, a1 + 1):
                    for b in range(b0, b1 + 1):
                        bi = a * nby + b
                        if counts_only:
                            fill[bi + 1] += 1
                        else:
                            bincols[binstart[bi] + fill[bi]] = i * nrow + j
                            fill[bi] += 1
        return fill

    # compile (or load from the cache) now on a 1 x 1 x 1 box
    coords = np.array([[[0, 0, 0, 0, 0, 1.0], [0, 1, 0, 0, 1, 1.0]], [[1, 0, 0, 1, 0, 1.0], [1, 1, 0, 1, 1, 1.0]]])
    zc = np.zeros((2, 2, 2, 4), dtype=np.float32)
    zc[:, :, 1, :] = 1.0
    ix = Index(coords, zc, (column_boxes, bucket))
    out = np.empty(1, dtype=np.int64)
    locate(coords, zc, ix.colbox, ix.monotone, ix.bins, ix.binstart, ix.bincols, np.array([0.5]), np.array([0.5]),
           np.array([0.5]), out)
    assert out[0] == 0
    ccell, cstat, cn = np.empty(4, dtype=np.int64), np.empty(4, dtype=np.int8), np.empty((8, 3))
    assert candidates(coords, zc, ix.colbox, ix.monotone, ix.bins, ix.binstart, ix.bincols, 0.5, 0.5, 0.5, ccell, cstat, cn, True) == 1
    corner_xyz(coords, zc, 0, 0, 0, cn)
    return {"locate": locate, "candidates": candidates, "column_boxes": column_boxes, "bucket": bucket, "corners": corner_xyz}


class Index:
    """Per-grid search structure: column boxes, monotone flags and a bucket grid over the columns
    (a few MB for 10 M cells, against xtgeo's ~0.4 KB per cell)."""

    def __init__(self, coords: np.ndarray, zcorn: np.ndarray, fns=None):
        column_boxes, bucket = fns
        ncol, nrow = zcorn.shape[0] - 1, zcorn.shape[1] - 1
        self.colbox = np.empty((ncol, nrow, 6))
        self.monotone = np.empty((ncol, nrow), dtype=np.bool_)
        column_boxes(coords, zcorn, self.colbox, self.monotone)
        ok = self.colbox[..., 0] <= self.colbox[..., 1]
        if ok.any():
            b = self.colbox[ok]
            x0, x1, y0, y1 = b[:, 0].min(), b[:, 1].max(), b[:, 2].min(), b[:, 3].max()
            w = float(np.median(b[:, 1] - b[:, 0])) or 1.0
            h = float(np.median(b[:, 3] - b[:, 2])) or 1.0
        else:
            x0 = x1 = y0 = y1 = 0.0
            w = h = 1.0
        nbx = max(1, min(4096, int(np.ceil((x1 - x0) / w)) + 1))
        nby = max(1, min(4096, int(np.ceil((y1 - y0) / h)) + 1))
        self.bins = np.array([x0 - PAD, y0 - PAD, (x1 - x0 + 2 * PAD) / nbx + 1e-9, (y1 - y0 + 2 * PAD) / nby + 1e-9, nbx, nby])
        counts = bucket(self.colbox, self.bins, True, np.zeros(1, np.int64), np.zeros(1, np.int64))
        self.binstart = np.cumsum(counts)
        self.bincols = np.empty(int(self.binstart[-1]), dtype=np.int64)
        bucket(self.colbox, self.bins, False, self.binstart, self.bincols)
