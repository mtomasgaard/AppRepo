"""3D view: visible faces of an I/J/K box of cells (optionally a value threshold) and their values."""

from __future__ import annotations

from collections import OrderedDict

import numpy as np

from ..analysis import maps, props, shell
from ..encoding import nd
from ..store import StoreError
from .core import ApiError, endpoint
from .endpoints_map import _run, _step, matching_step, origin_of

_MESH: OrderedDict = OrderedDict()


def _box(g, i0, i1, j0, j1, k0, k1):
    def c(v, d, n):
        return int(min(max(d if v is None else v, 0), n - 1))

    return (c(i0, 0, g.nx), c(i1, g.nx - 1, g.nx), c(j0, 0, g.ny), c(j1, g.ny - 1, g.ny),
            c(k0, 0, g.nz), c(k1, g.nz - 1, g.nz))


def _cell_values(p, prop, run, step, diff, runB, refStep, sl=None):
    r = _run(p, run)
    s = _step(r, step)
    try:
        v = props.values(p, r, prop, s, sl)
        if diff == "step" and r is not None:
            v = v - props.values(p, r, prop, _step(r, refStep or 0), sl)
        elif diff == "run" and r is not None and runB:
            rb = _run(p, runB)
            v = v - props.values(p, rb, prop, matching_step(r, s, rb), sl)
    except StoreError as exc:
        raise ApiError(str(exc)) from None
    return np.asarray(v, dtype=np.float32), s


def _mesh(api, box, thr):
    """(global index, face kind, quads) of the visible faces; memoised per generation, box and threshold."""
    key = (str(api.require_project().path), api.generation, box, thr)
    hit = _MESH.get(key)
    if hit is not None:
        _MESH.move_to_end(key)
        return hit
    p = api.require_project()
    g = p.grid
    values = lo = hi = None
    if thr is not None:
        prop, run, step, lo, hi, diff, runB, refStep = thr
        values, _ = _cell_values(p, prop, run, step, diff, runB, refStep)
    vis = shell.visibility(g, box, values, lo, hi)
    gi, f = shell.visible_faces(g, vis)
    quads = shell.face_quads(g, gi, f, tuple(origin_of(p)))
    hit = (gi, f, quads)
    _MESH[key] = hit
    while len(_MESH) > 6:
        _MESH.popitem(last=False)
    return hit


def _thr(prop, run, step, lo, hi, diff, runB, refStep):
    if lo is None and hi is None:
        return None
    return (prop, run, int(step or 0), lo, hi, diff, runB, refStep)


@endpoint(cache=True)
def grid3d_geometry(api, i0: int | None = None, i1: int | None = None, j0: int | None = None, j1: int | None = None,
                    k0: int | None = None, k1: int | None = None, prop: str | None = None, run: str | None = None,
                    step: int = 0, lo: float | None = None, hi: float | None = None, diff: str | None = None,
                    runB: str | None = None, refStep: int | None = None):
    """Quads (n x 4 corners x (x, y, depth), local coordinates) of the visible faces of the cells in the
    I/J/K box (0-based, inclusive), only cells with ``lo <= prop <= hi`` when a threshold is given;
    ``cell`` is each quad's global cell index (k * ny * nx + j * nx + i), ``kind`` its face (0 top,
    1 bottom, 2/3 I-/I+, 4/5 J-/J+)."""
    p = api.require_project()
    g = p.grid
    box = _box(g, i0, i1, j0, j1, k0, k1)
    gi, f, quads = _mesh(api, box, _thr(prop, run, step, lo, hi, diff, runB, refStep))
    bb = g.bbox
    ox, oy = origin_of(p)
    # 16-bit quantised corners (half the bytes of f4; < 0.5 m in map units, mm in depth for a field):
    # value = (q + 32767) * qs + qo per axis
    flat = quads.reshape(-1, 3)
    qo = flat.min(0) if flat.size else np.zeros(3)
    qs = np.maximum((flat.max(0) - qo) / 65534.0, 1e-9) if flat.size else np.ones(3)
    q = (np.rint((flat - qo) / qs) - 32767).astype(np.int16)
    return {"n": int(gi.size), "quads": nd(q.reshape(-1), "i2"), "qo": [float(x) for x in qo], "qs": [float(x) for x in qs],
            "cell": nd(gi.astype(np.int32), "i4"),
            "kind": nd(f.astype(np.uint8), "u1"), "box": list(box), "nx": g.nx, "ny": g.ny, "nz": g.nz,
            "bbox": {"xmin": bb["xmin"] - ox, "xmax": bb["xmax"] - ox, "ymin": bb["ymin"] - oy,
                     "ymax": bb["ymax"] - oy, "zmin": bb["zmin"], "zmax": bb["zmax"]}}


@endpoint(cache=True)
def grid3d_values(api, prop: str, run: str | None = None, step: int = 0, diff: str | None = None,
                  runB: str | None = None, refStep: int | None = None, i0: int | None = None, i1: int | None = None,
                  j0: int | None = None, j1: int | None = None, k0: int | None = None, k1: int | None = None,
                  lo: float | None = None, hi: float | None = None, thrStep: int | None = None):
    """Values (one per quad of ``grid3d_geometry`` with the same box / threshold) at a report step."""
    p = api.require_project()
    g = p.grid
    box = _box(g, i0, i1, j0, j1, k0, k1)
    gi, _, _ = _mesh(api, box, _thr(prop, run, thrStep if thrStep is not None else step, lo, hi, diff, runB, refStep))
    act = g.active_index[gi]
    uniq, inv = np.unique(act, return_inverse=True)
    v, s = _cell_values(p, prop, run, step, diff, runB, refStep, uniq)
    out = v[inv]
    r = _run(p, run)
    return {"values": nd(out, "f4"), "step": s, "date": r.dates[s] if r is not None else None,
            "unit": props.unit_of(p, prop), "integer": props.is_integer(p, prop), "stats": maps.stats(out)}


@endpoint(cache=True)
def grid3d_range(api, prop: str, run: str | None = None, diff: str | None = None, runB: str | None = None,
                 refStep: int | None = None, k0: int | None = None, k1: int | None = None):
    """A colour range of cell values that holds over time: robust 1-99 % over sampled steps and
    (for large grids) a sample of the cells in the layer range."""
    p = api.require_project()
    g = p.grid
    r = _run(p, run)
    lo_k, hi_k = _box(g, None, None, None, None, k0, k1)[4:]
    sl = g.layer_range(lo_k, hi_k)
    a0, a1 = sl.start, sl.stop
    stride = max(1, (a1 - a0) // 400_000)
    idx = np.arange(a0, a1, stride)
    steps = [0]
    if r is not None and props.is_dynamic(p, r, prop):
        n = r.nsteps
        steps = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
        if diff == "step":
            steps = [x for x in steps if x != (refStep or 0)] or [n - 1]
    chunks = []
    for st in steps:
        v, _ = _cell_values(p, prop, run, st, diff, runB, refStep, idx)
        chunks.append(v[np.isfinite(v)])
    rng = maps.robust_range(np.concatenate(chunks) if chunks else np.zeros(0))
    if rng is None:
        return {"min": None, "max": None, "symmetric": bool(diff)}
    lo, hi = rng
    if diff:
        m = max(abs(lo), abs(hi)) or 1.0
        lo, hi = -m, m
    return {"min": lo, "max": hi, "symmetric": bool(diff)}
