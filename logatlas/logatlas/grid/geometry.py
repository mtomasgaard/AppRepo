"""Geometry extraction for display: map layers, the 3D shell mesh, the map outline.

All functions are vectorised over cells (no Python loops over cells) and take
0-based half-open index ranges; see :mod:`logatlas.grid.model` for conventions.
"""

from __future__ import annotations

import numpy as np

from .model import GridError, GridModel, GridProp

# Top-face corner order as a polygon ring (xtgeo corner numbering, see model.py).
TOP_RING = [0, 1, 3, 2]

# The six faces of a hexahedral cell: (axis, side, ring of 4 corner numbers).
# side -1 = the face towards the lower index (I-, J-, top), +1 = towards the higher.
FACES = [
    (2, -1, [0, 1, 3, 2]),  # top    (K-)
    (2, +1, [4, 5, 7, 6]),  # bottom (K+)
    (0, -1, [0, 2, 6, 4]),  # I-
    (0, +1, [1, 3, 7, 5]),  # I+
    (1, -1, [0, 1, 5, 4]),  # J-
    (1, +1, [2, 3, 7, 6]),  # J+
]

LAYER_STATS = ("mean", "isochore", "top")
DEFAULT_MAX_TRIANGLES = 1_500_000


# ------------------------------------------------------------------ map layer
def column_mode(values: np.ndarray, weights: np.ndarray, axis: int = -1) -> np.ndarray:
    """Weighted most-frequent integer code along ``axis`` (NaN where all weights are 0).

    Ties resolve to the smallest code. Loops over the distinct codes only.
    """
    finite = np.isfinite(values) & (weights > 0)
    codes = np.unique(values[finite])
    best = np.full(np.delete(values.shape, axis), np.nan, dtype=np.float32)
    best_w = np.zeros(best.shape, dtype=np.float64)
    for c in codes:
        w = np.where(finite & (values == c), weights, 0).sum(axis=axis)
        better = w > best_w
        best[better] = c
        best_w[better] = w[better]
    return best


def layer_map(model: GridModel, prop: GridProp | None, k0: int, k1: int, stat: str = "mean") -> dict:
    """Per-column map of a layer range: quads of the top face + one value per column.

    ``stat``:
      * ``mean`` - thickness (dz)-weighted mean of a continuous property over the
        active cells of the range; for a discrete property the code with the
        largest total thickness. With a single layer this is the cell value.
        The arithmetic mean is deliberate: for horizontal permeability it is
        the effective kh of the layers flowing in parallel (vertical
        permeability across layers would need the harmonic mean).
      * ``isochore`` - summed vertical thickness of the active cells (m).
      * ``top`` - depth (TVDSS, m, positive down) of the top face of the first
        active cell in the range (mean of its 4 corners).

    The quad drawn for a column is the top face of its first active cell within
    the range. Columns without an active cell (or, for ``mean``, without a
    defined value) are omitted.
    """
    if stat not in LAYER_STATS:
        raise GridError(f"Unknown map statistic {stat!r}; use one of {', '.join(LAYER_STATS)}.")
    if stat == "mean" and prop is None:
        raise GridError("Choose a property to map (or use the isochore / top statistic).")
    act = model.active[:, :, k0:k1]
    has = act.any(axis=2)
    kfirst = np.argmax(act, axis=2) + k0  # first active layer per column (meaningful where `has`)
    discrete = False
    if stat == "isochore":
        values = np.where(act, model.dz[:, :, k0:k1], 0).sum(axis=2).astype(np.float32)
    elif stat == "top":
        ii, jj = np.indices(has.shape)
        values = model.Z[ii, jj, kfirst][..., :4].mean(axis=-1)
    else:
        v = prop.values[:, :, k0:k1]
        w = np.where(act & np.isfinite(v), np.maximum(model.dz[:, :, k0:k1], 1e-6), 0.0)
        if prop.discrete:
            discrete = True
            values = column_mode(v, w, axis=2)
        else:
            ws = w.sum(axis=2)
            with np.errstate(invalid="ignore", divide="ignore"):
                values = (np.where(w > 0, v, 0) * w).sum(axis=2) / ws
            values = np.where(ws > 0, values, np.nan).astype(np.float32)
    keep = has & np.isfinite(values)
    ci, cj = np.nonzero(keep)
    ck = kfirst[ci, cj]
    quads = np.stack([model.X[ci, cj, ck][:, TOP_RING], model.Y[ci, cj, ck][:, TOP_RING]], axis=-1)
    vals = values[ci, cj].astype(np.float32)
    return {
        "quads": quads.astype(np.float32),  # (n, 4, 2) offsets from origin
        "values": vals,
        "ij": np.stack([ci + 1, cj + 1], axis=-1).astype(np.int32),
        "discrete": discrete,
        "valueRange": [float(vals.min()), float(vals.max())] if vals.size else [None, None],
    }


# ----------------------------------------------------------------- shell mesh
def selection_mask(
    model: GridModel,
    k: tuple[int, int],
    i: tuple[int, int],
    j: tuple[int, int],
    prop: GridProp | None = None,
    value_range: tuple[float, float] | None = None,
    codes: list[int] | None = None,
) -> np.ndarray:
    """Active cells inside the index box, optionally within a property threshold."""
    sel = np.zeros(model.dims, dtype=bool)
    sel[i[0] : i[1], j[0] : j[1], k[0] : k[1]] = True
    sel &= model.active
    if prop is not None and (value_range is not None or codes is not None):
        v = prop.values
        ok = np.isfinite(v)
        if value_range is not None:
            lo, hi = value_range
            if lo is not None:
                ok &= v >= lo
            if hi is not None:
                ok &= v <= hi
        if codes is not None:
            ok &= np.isin(v, np.asarray(codes, dtype=np.float32))
        sel &= ok
    return sel


def boundary_faces(sel: np.ndarray) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """For each of :data:`FACES`, the (i, j, k) of selected cells whose neighbour
    across that face is unselected or outside the grid."""
    out = []
    for axis, side, _ in FACES:
        nb = np.zeros_like(sel)  # neighbour selected?
        src = [slice(None)] * 3
        dst = [slice(None)] * 3
        if side < 0:
            dst[axis], src[axis] = slice(1, None), slice(None, -1)
        else:
            dst[axis], src[axis] = slice(None, -1), slice(1, None)
        nb[tuple(dst)] = sel[tuple(src)]
        out.append(np.nonzero(sel & ~nb))
    return out


def count_faces(sel: np.ndarray) -> int:
    return int(sum(f[0].size for f in boundary_faces(sel)))


def shell_mesh(
    model: GridModel,
    sel: np.ndarray,
    prop: GridProp | None = None,
    max_triangles: int = DEFAULT_MAX_TRIANGLES,
) -> dict:
    """Outer boundary faces of the selected cells as an indexed triangle mesh.

    A face is emitted when the cell across it is not selected (inactive,
    filtered out, or outside the grid). Neighbours are taken by index, so on
    faulted corner-point grids the faces along a fault are drawn from both sides
    only when one side is unselected - the standard "shell" approximation.

    Every face gets its own 4 vertices (no sharing; vertex ``4f..4f+3`` belong
    to face ``f``), so a per-face value colours the face flat. ``faceCell`` is
    the owning cell's linear index ``i + ncol * (j + nrow * k)`` (0-based).
    """
    nc, nr, _ = model.dims
    faces = boundary_faces(sel)
    n_faces = sum(f[0].size for f in faces)
    if 2 * n_faces > max_triangles:
        raise GridError(
            f"The grid shell would have {2 * n_faces:,} triangles (limit {max_triangles:,}). "
            "Restrict it to a zone or K range, an I/J slice, or a property range."
        )
    verts, vals, cells, kinds = [], [], [], []
    for (ci, cj, ck), (_, _, ring), kind in zip(faces, FACES, range(6)):
        if ci.size == 0:
            continue
        verts.append(
            np.stack(
                [model.X[ci, cj, ck][:, ring], model.Y[ci, cj, ck][:, ring], model.Z[ci, cj, ck][:, ring]],
                axis=-1,
            )
        )
        cells.append((ci + nc * (cj + nr * ck)).astype(np.uint32))
        kinds.append(np.full(ci.size, kind, dtype=np.uint8))
        if prop is not None:
            vals.append(prop.values[ci, cj, ck])
    if n_faces:
        vertices = np.concatenate(verts).reshape(-1, 3).astype(np.float32)
        face_cell = np.concatenate(cells)
        face_kind = np.concatenate(kinds)
        face_vals = np.concatenate(vals).astype(np.float32) if prop is not None else None
    else:
        vertices = np.zeros((0, 3), np.float32)
        face_cell = np.zeros(0, np.uint32)
        face_kind = np.zeros(0, np.uint8)
        face_vals = np.zeros(0, np.float32) if prop is not None else None
    base = (np.arange(n_faces, dtype=np.uint32) * 4)[:, None]
    indices = (base + np.array([0, 1, 2, 0, 2, 3], dtype=np.uint32)).reshape(-1)
    finite = face_vals[np.isfinite(face_vals)] if face_vals is not None else np.zeros(0)
    return {
        "vertices": vertices,
        "indices": indices,
        "values": face_vals,
        "faceCell": face_cell,
        "faceKind": face_kind,
        "nFaces": int(n_faces),
        "nTriangles": int(2 * n_faces),
        "nCells": int(sel.sum()),
        "valueRange": [float(finite.min()), float(finite.max())] if finite.size else [None, None],
    }


# -------------------------------------------------------------------- outline
def outline(model: GridModel, k0: int, k1: int) -> list[dict]:
    """Map-view boundary rings of the columns with an active cell in ``[k0, k1)``.

    Edges between an active and an inactive (or outside) column are chained
    into closed rings. Corner positions come from the top face of each
    column's first active cell in the range. Returns absolute coordinates
    (float64) and a ``hole`` flag (ring orientation opposite to the outer ones).
    """
    act = model.active[:, :, k0:k1]
    col = act.any(axis=2)
    nc, nr = col.shape
    if not col.any():
        return []
    kfirst = np.argmax(act, axis=2) + k0
    padded = np.pad(col, 1)
    ci, cj = np.nonzero(col)
    ck = kfirst[ci, cj]
    # (neighbour offset, from-corner, to-corner, node offsets) traversed counter-clockwise in index space
    sides = [
        ((0, -1), 0, 1, (0, 0), (1, 0)),  # J- edge
        ((1, 0), 1, 3, (1, 0), (1, 1)),  # I+ edge
        ((0, 1), 3, 2, (1, 1), (0, 1)),  # J+ edge
        ((-1, 0), 2, 0, (0, 1), (0, 0)),  # I- edge
    ]
    starts, ends, sx, sy = [], [], [], []
    for (di, dj), c_from, _c_to, n_from, n_to in sides:
        exposed = ~padded[ci + 1 + di, cj + 1 + dj]
        ei, ej, ek = ci[exposed], cj[exposed], ck[exposed]
        starts.append((ei + n_from[0]) * (nr + 1) + ej + n_from[1])
        ends.append((ei + n_to[0]) * (nr + 1) + ej + n_to[1])
        sx.append(model.X[ei, ej, ek, c_from].astype(np.float64) + model.origin[0])
        sy.append(model.Y[ei, ej, ek, c_from].astype(np.float64) + model.origin[1])
    start = np.concatenate(starts)
    end = np.concatenate(ends)
    xs, ys = np.concatenate(sx), np.concatenate(sy)
    # Chain edges: from each node follow an unused edge starting there.
    order = np.argsort(start, kind="stable")
    by_start: dict[int, list[int]] = {}
    for e in order.tolist():
        by_start.setdefault(int(start[e]), []).append(e)
    used = np.zeros(start.size, dtype=bool)
    rings = []
    for e0 in range(start.size):
        if used[e0]:
            continue
        ring = []
        e = e0
        while e is not None and not used[e]:
            used[e] = True
            ring.append(e)
            nxt = by_start.get(int(end[e]), [])
            e = next((c for c in nxt if not used[c]), None)
        idx = np.asarray(ring)
        node = start[idx]
        ni, nj = node // (nr + 1), node % (nr + 1)
        area2 = float(np.sum(ni * np.roll(nj, -1) - np.roll(ni, -1) * nj))  # index-space signed area
        rings.append({"xy": np.stack([xs[idx], ys[idx]], axis=-1), "hole": area2 < 0})
    rings.sort(key=lambda r: -r["xy"].shape[0])
    return rings
