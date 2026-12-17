"""3D: the visible faces of a set of cells (an I/J/K box, optionally a value threshold).

A face is drawn where the cell is shown and its neighbour across the face is not, or where the
two cells do not meet exactly (a fault: corner depths differ), so a shell, its cut faces and the
fault walls come out of the same rule. Faces are quads with outward winding in a right-handed
(x east, y north, up = -depth) frame: renderers can cull back faces from the screen-space winding.
"""

from __future__ import annotations

import numpy as np

from ..grid import cell_corners
from ..store import Grid

# corner c = 4*bottom + 2*dj + di; corner order per face kind for outward winding
FACES = np.array([
    [0, 1, 3, 2],  # 0 top (k-)
    [4, 6, 7, 5],  # 1 bottom (k+)
    [0, 2, 6, 4],  # 2 i-
    [1, 5, 7, 3],  # 3 i+
    [0, 4, 5, 1],  # 4 j-
    [2, 3, 7, 6],  # 5 j+
], dtype=np.int64)

TOL = 0.05  # m: corner depth difference that makes two neighbours "not meet" (a fault)


def _mismatch(grid: Grid) -> tuple[np.ndarray, np.ndarray]:
    """(nz, ny, nx-1) and (nz, ny-1, nx) bool: neighbours across an I / J face do not meet."""
    key = "shell_mismatch"
    hit = grid._cache.get(key)
    if hit is not None:
        return hit
    nz, ny, nx = grid.nz, grid.ny, grid.nx
    mi = np.zeros((nz, ny, max(nx - 1, 0)), dtype=bool)
    mj = np.zeros((nz, max(ny - 1, 0), nx), dtype=bool)
    for k in range(nz):
        z = np.asarray(grid.zcorn[k], dtype=np.float32)  # (ny, nx, 8)
        if nx > 1:
            mi[k] = np.abs(z[:, :-1][..., [1, 3, 5, 7]] - z[:, 1:][..., [0, 2, 4, 6]]).max(-1) > TOL
        if ny > 1:
            mj[k] = np.abs(z[:-1][..., [2, 3, 6, 7]] - z[1:][..., [0, 1, 4, 5]]).max(-1) > TOL
    grid._cache[key] = (mi, mj)
    return mi, mj


def visible_faces(grid: Grid, vis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Global cell index and face kind of every visible face. ``vis`` (nz, ny, nx) bool."""
    mi, mj = _mismatch(grid)
    nz, ny, nx = vis.shape
    out_g, out_f = [], []

    def add(mask: np.ndarray, kind: int):
        k, j, i = np.nonzero(mask)
        if k.size:
            out_g.append((k * ny + j) * nx + i)
            out_f.append(np.full(k.size, kind, np.int8))

    pad = np.zeros((1, ny, nx), bool)
    add(vis & ~np.concatenate([pad, vis[:-1]], 0), 0)
    add(vis & ~np.concatenate([vis[1:], pad], 0), 1)
    nb_im = np.concatenate([np.zeros((nz, ny, 1), bool), vis[:, :, :-1] & ~mi], 2)  # left neighbour shown and meeting
    nb_ip = np.concatenate([vis[:, :, 1:] & ~mi, np.zeros((nz, ny, 1), bool)], 2)
    add(vis & ~nb_im, 2)
    add(vis & ~nb_ip, 3)
    nb_jm = np.concatenate([np.zeros((nz, 1, nx), bool), vis[:, :-1] & ~mj], 1)
    nb_jp = np.concatenate([vis[:, 1:] & ~mj, np.zeros((nz, 1, nx), bool)], 1)
    add(vis & ~nb_jm, 4)
    add(vis & ~nb_jp, 5)
    if not out_g:
        return np.zeros(0, np.int64), np.zeros(0, np.int8)
    return np.concatenate(out_g), np.concatenate(out_f)


def right_handed(grid: Grid) -> bool:
    """True when the grid's I and J axes turn anticlockwise on the map (x east, y north)."""
    p = np.asarray(grid.pillar_xy(None))
    a = p[0, -1] - p[0, 0]
    b = p[-1, 0] - p[0, 0]
    return bool(a[0] * b[1] - a[1] * b[0] > 0)


def face_quads(grid: Grid, g: np.ndarray, f: np.ndarray, origin: tuple[float, float]) -> np.ndarray:
    """(n, 4, 3) f4 quad corners (x - ox, y - oy, depth) of faces (g, f), outward winding."""
    n = g.size
    out = np.empty((n, 4, 3), dtype=np.float32)
    order = FACES if right_handed(grid) else FACES[:, ::-1]
    ox, oy = origin
    step = 200_000
    for s in range(0, n, step):
        c = cell_corners(grid.coord, grid.zcorn, g[s:s + step], grid.nx, grid.ny)  # (m, 8, 3)
        sel = order[f[s:s + step].astype(np.int64)]  # (m, 4)
        q = np.take_along_axis(c, sel[..., None], axis=1)
        q[..., 0] -= ox
        q[..., 1] -= oy
        out[s:s + step] = q
    return out


def visibility(grid: Grid, box: tuple[int, int, int, int, int, int], values: np.ndarray | None = None,
               lo: float | None = None, hi: float | None = None) -> np.ndarray:
    """(nz, ny, nx) bool: active, inside the I/J/K box (inclusive, 0-based) and, with ``values``
    (active order), inside [lo, hi]."""
    i0, i1, j0, j1, k0, k1 = box
    act = np.asarray(grid.actnum) > 0
    vis = np.zeros_like(act)
    sl = (slice(k0, k1 + 1), slice(j0, j1 + 1), slice(i0, i1 + 1))
    vis[sl] = act[sl]
    if values is not None and (lo is not None or hi is not None):
        full = np.full(act.size, np.nan, dtype=np.float32)
        full[grid.global_index] = values
        full = full.reshape(act.shape)
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(full)
            if lo is not None:
                ok &= full >= lo
            if hi is not None:
                ok &= full <= hi
        vis &= ok
    return vis
