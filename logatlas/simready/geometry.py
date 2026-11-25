"""Cell geometry for volumetrics: bulk volumes and the part of a cell above a contact.

Bulk volume
-----------
A corner-point cell is a hexahedron whose faces are bilinear patches. Its
volume is computed exactly for that geometry with the divergence theorem:
each face contributes ``m . ((a - c) x (b - d)) / 6``, where ``a, b, c, d`` are
the face corners in order and ``m`` their mean - which equals the average of
the two ways of splitting the face into triangles, and the exact integral
over the bilinear patch. Corners are taken relative to the cell centre so
that large map coordinates cost no precision. (Verified against xtgeo's
``get_bulk`` on the sample grids, see tests/test_simready_volumes.py.)

Fraction above a contact
------------------------
The share of a cell's bulk volume above a horizontal depth ``zc`` is
evaluated on a 3 x 3 Gauss-Legendre pattern of vertical lines through the
cell, with top and bottom depths interpolated bilinearly from the corners::

    f = sum_q w_q * clip(zc - top_q, 0, thickness_q) / sum_q w_q * thickness_q

This is exact for cells with vertical pillars and planar top and bottom
(tilted or not), and a close approximation for the gently inclined pillars of
real grids. The alternative ``"centre"`` rule counts a cell in full when its
centre is above the contact, and not at all otherwise.
"""

from __future__ import annotations

from weakref import WeakKeyDictionary

import numpy as np

from ..grid.model import GridModel

CONTACT_RULES = ("partial", "centre")

# faces as corner indices in cyclic order, oriented so that the normal points out of the cell
# for xtgeo's corner order (0..3 top: (i,j), (i+1,j), (i,j+1), (i+1,j+1); 4..7 the same on the bottom)
_FACES = (
    (0, 1, 3, 2),  # top
    (4, 6, 7, 5),  # bottom
    (0, 4, 5, 1),  # j-
    (2, 3, 7, 6),  # j+
    (0, 2, 6, 4),  # i-
    (1, 5, 7, 3),  # i+
)

_BULK: "WeakKeyDictionary[GridModel, np.ndarray]" = WeakKeyDictionary()


def hexahedron_volumes(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Volumes of hexahedra given corner coordinates ``(..., 8)`` (xtgeo corner order)."""
    p = np.stack([np.asarray(a, dtype=np.float64) for a in (x, y, z)], axis=-1)  # (..., 8, 3)
    p = p - p.mean(axis=-2, keepdims=True)
    vol = np.zeros(p.shape[:-2])
    for a, b, c, d in _FACES:
        pa, pb, pc, pd_ = p[..., a, :], p[..., b, :], p[..., c, :], p[..., d, :]
        m = 0.25 * (pa + pb + pc + pd_)
        vol += np.einsum("...i,...i->...", m, np.cross(pa - pc, pb - pd_)) / 6.0
    # the sign depends on the handedness of the grid's (i, j, k) axes; volume is its magnitude
    return np.abs(vol)


def bulk_volumes(grid: GridModel) -> np.ndarray:
    """Bulk volume (m3) of every cell, shape ``grid.dims``; computed once per grid."""
    vol = _BULK.get(grid)
    if vol is None:
        vol = np.empty(grid.dims, dtype=np.float64)
        step = 8  # layers per pass: keeps the float64 corner copies small on big grids
        for k in range(0, grid.dims[2], step):
            s = slice(k, k + step)
            vol[:, :, s] = hexahedron_volumes(grid.X[:, :, s], grid.Y[:, :, s], grid.Z[:, :, s])
        _BULK[grid] = vol
    return vol


_GAUSS3 = (np.array([0.5 - 0.5 * np.sqrt(0.6), 0.5, 0.5 + 0.5 * np.sqrt(0.6)]), np.array([5.0, 8.0, 5.0]) / 18.0)


def fraction_above(grid: GridModel, depth: np.ndarray | float, rule: str = "partial", sel=None) -> np.ndarray:
    """Fraction (0..1) of each cell's bulk volume above ``depth`` (m TVDSS, per cell or scalar).

    A NaN depth (no contact defined) gives 0. ``sel`` restricts to a tuple of slices.
    """
    if rule not in CONTACT_RULES:
        raise ValueError(f"contactRule must be one of {', '.join(CONTACT_RULES)}.")
    Z = grid.Z if sel is None else grid.Z[sel]
    zc = np.broadcast_to(np.asarray(depth, dtype=np.float64), Z.shape[:-1])
    if rule == "centre":
        with np.errstate(invalid="ignore"):
            return (Z.mean(axis=-1) < zc).astype(np.float64)
    zt = Z[..., :4].astype(np.float64)
    zb = Z[..., 4:].astype(np.float64)
    nodes, weights = _GAUSS3
    num = np.zeros(zc.shape)
    den = np.zeros(zc.shape)
    for u, wu in zip(nodes, weights):
        for v, wv in zip(nodes, weights):
            shape = np.array([(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v])
            top = zt @ shape
            thick = np.clip(zb @ shape - top, 0.0, None)
            with np.errstate(invalid="ignore"):
                num += wu * wv * np.clip(zc - top, 0.0, thick)
            den += wu * wv * thick
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = np.where(den > 0, num / den, (Z.mean(axis=-1) < zc).astype(np.float64))
    return np.where(np.isfinite(frac), frac, 0.0)


def points_in_polygon(x: np.ndarray, y: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    """Even-odd test of points against a closed polygon ``(n, 2)`` (last vertex joins the first)."""
    poly = np.asarray(polygon, dtype=float)
    if poly.ndim != 2 or poly.shape[0] < 3 or poly.shape[1] < 2:
        raise ValueError("A polygon needs at least three [x, y] vertices.")
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    inside = np.zeros(x.shape, dtype=bool)
    x0, y0 = poly[-1, 0], poly[-1, 1]
    for x1, y1 in poly[:, :2]:
        if y0 != y1:
            crosses = (y0 > y) != (y1 > y)
            with np.errstate(invalid="ignore"):
                xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            inside ^= crosses & (x < xi)
        x0, y0 = x1, y1
    return inside


def column_centres(grid: GridModel) -> tuple[np.ndarray, np.ndarray]:
    """Absolute map coordinates of every column's centre (mean over the column's cell corners)."""
    return grid.X.mean(axis=(2, 3)).astype(np.float64) + grid.origin[0], grid.Y.mean(axis=(2, 3)).astype(np.float64) + grid.origin[1]
