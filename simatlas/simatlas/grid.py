"""Corner-point geometry: corners, centres, pillar positions per layer.

Conventions (see :mod:`simatlas.store`): ``coord`` (ny+1, nx+1, 6) pillar top / bottom xyz,
``zcorn`` (nz, ny, nx, 8) with corner ``c = 4*bottom + 2*dj + di``; depth positive down.
A corner's x, y is found on its pillar at the corner's depth (straight pillars, as in Eclipse).
"""

from __future__ import annotations

import numpy as np

_DI = np.array([0, 1, 0, 1, 0, 1, 0, 1])
_DJ = np.array([0, 0, 1, 1, 0, 0, 1, 1])
CHUNK = 1 << 20


def _on_pillars(coord: np.ndarray, pj: np.ndarray, pi: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    pil = np.asarray(coord)[pj, pi]  # (..., 6)
    xt, yt, zt, xb, yb, zb = (pil[..., q] for q in range(6))
    dz = zb - zt
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(np.abs(dz) > 1e-6, (z - zt) / dz, 0.0)
    # float64: map coordinates (UTM northings ~7e6) lose 0.5 m in float32
    return (xt + t * (xb - xt)).astype(np.float64), (yt + t * (yb - yt)).astype(np.float64)


def cell_corners(coord: np.ndarray, zcorn: np.ndarray, g: np.ndarray, nx: int, ny: int) -> np.ndarray:
    """(n, 8, 3) f8 corners of the cells with global indices ``g``."""
    g = np.asarray(g, dtype=np.int64)
    nxy = nx * ny
    k = g // nxy
    r = g - k * nxy
    j = r // nx
    i = r - j * nx
    z = np.asarray(zcorn).reshape(-1, 8)[g].astype(np.float64)  # (n, 8)
    pj = j[:, None] + _DJ[None, :]
    pi = i[:, None] + _DI[None, :]
    x, y = _on_pillars(coord, pj, pi, z)
    return np.stack([x, y, z], axis=-1)


def cell_centres(coord: np.ndarray, zcorn: np.ndarray, g: np.ndarray, nx: int, ny: int) -> np.ndarray:
    """(n, 3) f8 cell centres (mean of the 8 corners), computed in chunks."""
    g = np.asarray(g, dtype=np.int64)
    out = np.empty((g.size, 3), dtype=np.float64)
    for s in range(0, g.size, CHUNK):
        c = cell_corners(coord, zcorn, g[s:s + CHUNK], nx, ny)
        out[s:s + CHUNK] = c.mean(axis=1)
    return out


def pillar_xy_at_layer(coord: np.ndarray, zcorn: np.ndarray, actnum: np.ndarray, k: int | None,
                       vertical: bool = False) -> np.ndarray:
    """(ny+1, nx+1, 2) f8 pillar positions at the mean top depth of layer k (grid middle if None).

    Maps draw each column as the quad of its four pillars, so neighbouring cells share edges and a
    layer map has no gaps; for straight inclined pillars the position is taken at the layer's depth.
    """
    coord = np.asarray(coord)
    if vertical:
        return np.ascontiguousarray(coord[..., :2], dtype=np.float64)
    ny1, nx1 = coord.shape[:2]
    if k is None:
        z = np.full((ny1, nx1), 0.5 * (np.nanmean(coord[..., 2]) + np.nanmean(coord[..., 5])), dtype=np.float64)
    else:
        zl = np.asarray(zcorn[k], dtype=np.float64)  # (ny, nx, 8)
        act = np.asarray(actnum[k]) > 0
        w = np.where(act, 1.0, 1e-6)  # inactive cells count only where nothing active touches the pillar
        acc = np.zeros((ny1, nx1))
        cnt = np.zeros((ny1, nx1))
        for c in range(4):  # top corners
            dj, di = _DJ[c], _DI[c]
            acc[dj:dj + zl.shape[0], di:di + zl.shape[1]] += zl[..., c] * w
            cnt[dj:dj + zl.shape[0], di:di + zl.shape[1]] += w
        z = acc / np.maximum(cnt, 1e-12)
    pj, pi = np.meshgrid(np.arange(ny1), np.arange(nx1), indexing="ij")
    x, y = _on_pillars(coord, pj, pi, z)
    return np.stack([x, y], axis=-1)


def affine_fit(pxy: np.ndarray, tol: float = 1e-3) -> list[float] | None:
    """If pillar positions form a regular (possibly rotated) lattice, return [x0, y0, ax, ay, bx, by]
    with ``p(i, j) = (x0, y0) + i * (ax, ay) + j * (bx, by)``; else None.

    The map draws such grids as an image under an affine transform (much faster than polygons).
    ``tol`` is relative to the cell size.
    """
    p = np.asarray(pxy, dtype=np.float64)
    ny1, nx1 = p.shape[:2]
    if ny1 < 2 or nx1 < 2:
        return None
    o = p[0, 0]
    a = (p[0, -1] - o) / (nx1 - 1)
    b = (p[-1, 0] - o) / (ny1 - 1)
    jj, ii = np.meshgrid(np.arange(ny1), np.arange(nx1), indexing="ij")
    pred = o + ii[..., None] * a + jj[..., None] * b
    size = max(np.hypot(*a), np.hypot(*b), 1e-9)
    if np.nanmax(np.abs(pred - p)) <= tol * size:
        return [float(o[0]), float(o[1]), float(a[0]), float(a[1]), float(b[0]), float(b[1])]
    return None
