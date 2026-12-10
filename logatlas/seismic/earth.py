"""The earth model per trace: cell properties gathered to traces, fill rules, half-spaces,
thin-cell merge, two-way times (``docs/seismic/design.md`` section 3).

``Earth`` holds references to the user's arrays (no copies); :meth:`Earth.layers` builds the layer
stack of one batch element for a set of traces, in float64:

* media ``vp, vs, rho`` of shape ``(n, nk + 2)``: column 0 the half-space above the grid, column
  k + 1 cell k, the last column the half-space below; interface k (depth ``z[:, k]``, two-way time
  ``t[:, k]``) separates column k from column k + 1;
* missing cells (``active`` False or a NaN in vp / vs / rho): ``fill=None`` raises,
  ``fill="copy"`` takes the nearest valid cell above in the column (else below, else the
  ``above`` half-space, else ``below``), ``fill=(vp, vs, rho)`` a background medium;
* half-spaces ``above`` / ``below`` = (vp, vs, rho) scalars or per-trace arrays; ``None`` = the
  first / last cell continues (no top / base reflection);
* cells thinner than ``h_min`` take the medium of the nearest thicker cell above (or the half-space
  above): the interface at their top gets R = 0 exactly, the one at their base the contrast between
  the media that actually touch; their (sub-centimetre) thickness is traversed at that medium's
  velocity;
* times: ``t_top = t_datum + 2 (z_top - z_datum) / v_overburden`` or ``twt_top`` given; then
  ``t[k+1] = t[k] + 2 h_k / vp_k``. Overburden is the same for every batch element.

A trace whose interface depths contain NaN, or whose column has no valid cell and no half-space
to copy from, is *empty*: zero output, counted in the report.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Layers:
    """Layer stack of one batch element for ``n`` traces (all float64)."""

    t: np.ndarray  # (n, nk + 1) two-way time of each interface (s)
    z: np.ndarray  # (n, nk + 1) depth of each interface (m), after the negative-thickness clamp
    vp: np.ndarray  # (n, nk + 2) media: above, cells..., below (after fill and thin-cell merge)
    vs: np.ndarray
    rho: np.ndarray
    v_above: np.ndarray  # (n,) velocity of the time-depth relation above the grid top
    valid: np.ndarray  # (n,) False: empty trace (zero output)
    filled: int  # cells filled (missing -> fill rule)
    thin: int  # cells merged (thickness < h_min)
    outside: int = 0  # empty traces that miss the grid (lattice nodes beyond its footprint)

    @property
    def n(self) -> int:
        return self.t.shape[0]


_FILL_MESSAGE = (
    "batch element {index}: {nmiss} cells are inactive or have NaN vp / vs / rho. Choose how to fill "
    "them - the seismic depends on it: fill='copy' (nearest valid cell above in the column, else below, "
    "else the 'above' half-space: invents no contrast) or fill=(vp, vs, rho) (a background medium, "
    "scalars or arrays over the cells).")


def _kernel():
    """The compiled layer builder, or None (kernels off / unavailable)."""
    from logatlas import kernels

    k = kernels.require("seismic")
    return None if k is None else k.get("layers_build")


def _medium(v, shape) -> np.ndarray | None:
    if v is None:
        return None
    if len(v) != 3:
        raise ValueError("a medium is (vp, vs, rho)")
    return np.stack([np.broadcast_to(np.asarray(x, dtype=np.float64), shape).ravel() for x in v])


class Earth:
    """Elastic properties on the grid + trace geometry + the choices that turn them into traces.

    ``vp, vs, rho`` ``(*batch, ni, nj, nk)`` (leading dims broadcast: realisations, time steps,
    ...). ``v_overburden`` (m/s, scalar or ``(nx, ny)``: average velocity from the datum to the
    grid top) or ``twt_top`` (s, scalar or ``(nx, ny)``) is required: there is no default
    overburden. ``step_axis`` names the time-step axis of the batch dims (index 0 = base) for the
    4D outputs and the unchanged-trace skip."""

    def __init__(self, geom, vp, vs, rho, *, above=None, below=None, fill=None, active=None,
                 v_overburden=None, twt_top=None, z_datum: float = 0.0, t_datum: float = 0.0,
                 h_min: float = 0.01, step_axis: int | None = None):
        self.geom = geom
        self.vp, self.vs, self.rho = (np.asarray(a) for a in (vp, vs, rho))
        cells = self.vp.shape[-3:]
        if self.vp.ndim < 3 or self.vs.shape[-3:] != cells or self.rho.shape[-3:] != cells:
            raise ValueError("vp, vs, rho must be (..., ni, nj, nk) with the same cell shape")
        if tuple(geom.grid_shape) != tuple(cells):
            raise ValueError(f"cells {cells} do not match the geometry's grid {geom.grid_shape}")
        self.cells = cells
        self.active = None if active is None else np.asarray(active, dtype=bool)
        if self.active is not None and self.active.shape[-3:] != cells:
            raise ValueError("active must be (..., ni, nj, nk)")
        if fill is None or (isinstance(fill, str) and fill == "copy"):
            self.fill = fill
        elif isinstance(fill, str):
            raise ValueError("fill: None, 'copy' or (vp, vs, rho)")
        else:
            if len(fill) != 3:
                raise ValueError("fill=(vp, vs, rho)")
            self.fill = tuple(np.asarray(f, dtype=np.float64) for f in fill)
            for f in self.fill:
                np.broadcast_shapes(f.shape, cells)
        shp = geom.shape
        self.above = _medium(above, shp)
        self.below = _medium(below, shp)
        if (v_overburden is None) == (twt_top is None):
            raise ValueError("give exactly one of v_overburden (average velocity datum -> grid top, m/s; "
                             "e.g. 2000.0 - there is no default) or twt_top (two-way time of the grid top, s)")
        self.v_overburden = None if v_overburden is None else np.broadcast_to(
            np.asarray(v_overburden, dtype=np.float64), shp).ravel()
        self.twt_top = None if twt_top is None else np.broadcast_to(
            np.asarray(twt_top, dtype=np.float64), shp).ravel()
        if self.v_overburden is not None and not np.all(self.v_overburden > 0):
            raise ValueError("v_overburden must be > 0")
        self.z_datum, self.t_datum = float(z_datum), float(t_datum)
        self.h_min = float(h_min)
        shapes = [self.vp.shape[:-3], self.vs.shape[:-3], self.rho.shape[:-3], geom.zi.shape[:-3]]
        if geom.cell is not None:
            shapes.append(geom.cell.shape[:-3])
        if self.active is not None:
            shapes.append(self.active.shape[:-3])
        if isinstance(self.fill, tuple):
            shapes += [f.shape[:-3] if f.ndim > 3 else () for f in self.fill]
        self.batch_shape = tuple(np.broadcast_shapes(*shapes))
        if step_axis is not None:
            nb = len(self.batch_shape)
            if not -nb <= step_axis < nb:
                raise ValueError(f"step_axis {step_axis} outside the batch dims {self.batch_shape}")
            step_axis %= nb
        self.step_axis = step_axis
        self._ci = geom.ci.ravel()
        self._cj = geom.cj.ravel()
        self._col = self._ci * cells[1] + self._cj  # flat column index of each trace
        self._ci64 = np.ascontiguousarray(self._ci, dtype=np.int64)
        self._cj64 = np.ascontiguousarray(self._cj, dtype=np.int64)
        self._identity = bool(self._col.size == cells[0] * cells[1] and np.array_equal(self._col, np.arange(self._col.size)))

    # ------------------------------------------------------------------ sizes
    @property
    def ntr(self) -> int:
        return self._ci.size

    @property
    def nk(self) -> int:
        """Segments (layers) per trace: the grid's layers unless the geometry maps segments to cells."""
        return self.geom.nk

    @property
    def n_elements(self) -> int:
        return int(np.prod(self.batch_shape, dtype=np.int64))

    def index(self, i) -> tuple:
        """A batch index as a tuple (an int is a flat index in C order)."""
        if isinstance(i, (int, np.integer)):
            return tuple(int(v) for v in np.unravel_index(int(i), self.batch_shape)) if self.batch_shape else ()
        return tuple(int(v) for v in i)

    def cell_array(self, a: np.ndarray, index: tuple) -> np.ndarray:
        """``a`` (``(*b, ni, nj, nk)``, b broadcastable) for one batch element: ``(ni, nj, nk)`` view."""
        a = np.asarray(a)
        if a.ndim < 3:
            return np.broadcast_to(a, self.cells)
        b = a.shape[:-3]
        sub = index[len(index) - len(b):] if b else ()
        sub = tuple(0 if n == 1 else i for n, i in zip(b, sub))
        return np.broadcast_to(a[sub], self.cells) if b else np.broadcast_to(a, self.cells)

    def depths(self, index: tuple, traces=None) -> np.ndarray:
        return self._per_trace(self.geom.zi, index, traces)

    def cellmap(self, index: tuple, traces=None) -> np.ndarray | None:
        """Flat grid cell index of every segment ``(n, nk)`` (-1: none), or None (segment k = layer k of
        the trace's column)."""
        if self.geom.cell is None:
            return None
        return self._per_trace(self.geom.cell, index, traces)

    @staticmethod
    def _per_trace(a, index, traces):
        b = a.shape[:-3]
        sub = tuple(0 if n == 1 else i for n, i in zip(b, index[len(index) - len(b):])) if b else ()
        z = a[sub].reshape(-1, a.shape[-1])
        return z if traces is None else z[traces]

    # ------------------------------------------------------------------ the layer stack
    def layers(self, index, traces=None) -> Layers:
        """The layer stack of batch element ``index`` for ``traces`` (flat trace indices, default
        all). This is what both methods start from: ``Layers.t`` and the media, from which
        ``reflection.interface_reflectivity`` gives the R_k of every stack.

        Runs the compiled builder (``_numba.layers_build``) when the kernels are on, else
        :meth:`_layers_numpy`, the reference: the same bits (``tests/test_seismic_speed.py``)."""
        kern = _kernel()
        if kern is None:
            return self._layers_numpy(index, traces)
        index = self.index(index)
        nk = self.nk
        rows = np.ascontiguousarray(np.arange(self.ntr)[traces] if traces is not None else np.arange(self.ntr),
                                    dtype=np.int64)
        n = rows.size
        zi = self._per_trace(self.geom.zi, index, None)
        cm = self.cellmap(index, None)
        ni, nj, nlay = self.cells
        props = [self.cell_array(a, index) for a in (self.vp, self.vs, self.rho)]
        dummy3 = np.zeros((1, 1, 1))
        act = self.cell_array(self.active, index) if self.active is not None else np.ones((1, 1, 1), dtype=bool)
        if isinstance(self.fill, tuple):
            mode, fv = 2, [self.cell_array(f, index) for f in self.fill]
        else:
            mode, fv = (0 if self.fill is None else 1), [dummy3] * 3
        none2 = np.ones((3, 1))
        out_flag = self.geom.outside
        t = np.empty((n, nk + 1))
        z = np.empty((n, nk + 1))
        ext = [np.empty((n, nk + 2)) for _ in range(3)]
        v_above = np.empty(n)
        valid = np.empty(n, dtype=bool)
        cnt = np.zeros((n, 4), dtype=np.int64)
        kern(rows, zi, cm if cm is not None else np.zeros((1, 1), dtype=np.int64), cm is not None,
             self._ci64, self._cj64, int(nj), int(nlay), props[0], props[1], props[2], act, self.active is not None,
             mode, fv[0], fv[1], fv[2], self.above if self.above is not None else none2, self.above is not None,
             self.below if self.below is not None else none2, self.below is not None,
             out_flag.reshape(-1) if out_flag is not None else np.zeros(1, dtype=bool), out_flag is not None,
             self.v_overburden if self.v_overburden is not None else np.ones(1),
             self.twt_top if self.twt_top is not None else np.ones(1), self.v_overburden is not None,
             self.z_datum, self.t_datum, self.h_min, t, z, ext[0], ext[1], ext[2], v_above, valid, cnt)
        nbad, nmiss, nthin, n_out = (int(v) for v in cnt.sum(axis=0))
        if nbad:
            raise ValueError(f"batch element {index}: {nbad} cells with vp <= 0, vs < 0 or rho <= 0")
        if nmiss and self.fill is None:
            raise ValueError(_FILL_MESSAGE.format(index=index, nmiss=nmiss))
        return Layers(t, z, ext[0], ext[1], ext[2], v_above, valid, nmiss, nthin, n_out)

    def _layers_numpy(self, index, traces=None) -> Layers:
        """:meth:`layers` in numpy (the reference; used when the kernels are off)."""
        index = self.index(index)
        nk = self.nk
        if traces is None:
            traces = slice(0, self.ntr)
        tr = np.arange(self.ntr)[traces]
        n = tr.size

        cm = self.cellmap(index, traces)
        if cm is not None:  # segment s of a trace is the grid cell cm[:, s] (inclined pillars)
            none = cm < 0
            cmi = np.where(none, 0, cm)

            def gather(a):
                return np.ascontiguousarray(self.cell_array(a, index)).reshape(-1)[cmi]
        else:
            none = None

            def gather(a):  # (n, nk) rows of the traces' columns; a view for contiguous ranges of a 1:1 lattice
                a = self.cell_array(a, index)
                if self._identity and isinstance(traces, slice) and a.flags.c_contiguous:
                    return a.reshape(-1, nk)[traces]
                return a.reshape(-1, nk)[self._col[traces]] if a.flags.c_contiguous else a[self._ci[traces], self._cj[traces]]

        props = [np.array(gather(a), dtype=np.float64) for a in (self.vp, self.vs, self.rho)]
        miss = ~(np.isfinite(props[0]) & np.isfinite(props[1]) & np.isfinite(props[2]))
        if none is not None:
            miss |= none
        if self.active is not None:
            miss |= ~gather(self.active)
        ok = ~miss
        bad = ok & ((props[0] <= 0) | (props[1] < 0) | (props[2] <= 0))
        if bad.any():
            raise ValueError(f"batch element {index}: {int(bad.sum())} cells with vp <= 0, vs < 0 or rho <= 0")
        z = np.array(self.depths(index, traces), dtype=np.float64)
        valid = np.isfinite(z).all(axis=1)
        h = z[:, 1:] - z[:, :-1]
        thin = (h < self.h_min) & valid[:, None]
        # a missing cell thinner than h_min needs no fill: it is merged into the medium above (inactive
        # pinch-outs of corner-point grids); it is still no source for fill="copy"
        need = miss & ~thin & valid[:, None]
        nmiss = int(need.sum())
        if nmiss and self.fill is None:
            raise ValueError(_FILL_MESSAGE.format(index=index, nmiss=nmiss))
        if miss.any() and (self.fill is None or self.fill == "copy"):  # fill=None: only thin cells are missing
            k = np.arange(nk)
            up = np.maximum.accumulate(np.where(ok, k, -1), axis=1)
            down = np.minimum.accumulate(np.where(ok, k, nk)[:, ::-1], axis=1)[:, ::-1]
            src = np.where(up >= 0, up, down)
            none = src[:, 0] >= nk  # no valid cell in the column
            src = np.minimum(src, nk - 1)
            props = [np.take_along_axis(p, src, axis=1) for p in props]
            if none.any():
                spare = self.above if self.above is not None else self.below
                if spare is None:
                    valid &= ~none
                else:
                    for i in range(3):
                        props[i][none] = spare[i][tr[none]][:, None]
        elif miss.any():
            fv = [np.asarray(gather(f), dtype=np.float64) for f in self.fill]
            props = [np.where(miss, f, p) for p, f in zip(props, fv)]
        # empty traces: harmless constant medium, zero depths -> no reflections
        n_out = 0
        if not valid.all():
            if self.geom.outside is not None:
                n_out = int((self.geom.outside.reshape(-1)[np.arange(self.ntr)[traces]] & ~valid).sum())
            z[~valid] = 0.0
            h[~valid] = 0.0
            for p in props:
                p[~valid] = 1.0
        thin &= valid[:, None]
        nthin = int(thin.sum())
        ext = []
        for i, p in enumerate(props):
            e = np.empty((n, nk + 2))
            e[:, 1:-1] = p
            if self.above is not None:
                e[:, 0] = self.above[i][tr]
            if self.below is not None:
                e[:, -1] = self.below[i][tr]
            ext.append(e)
        if self.above is None:  # the first (thick) cell continues upwards
            first = np.argmax(~thin, axis=1)
            allthin = thin.all(axis=1)
            for e in ext:
                e[:, 0] = e[np.arange(n), first + 1]
                if allthin.any():
                    e[allthin, 0] = e[allthin, -1] if self.below is not None else e[allthin, nk]
        if nthin:
            rem = np.zeros((n, nk + 2), dtype=bool)
            rem[:, 1:-1] = thin
            src = np.maximum.accumulate(np.where(rem, -1, np.arange(nk + 2)), axis=1)
            ext = [np.take_along_axis(e, src, axis=1) for e in ext]
        if self.below is None:  # the last cell continues downwards
            for e in ext:
                e[:, -1] = e[:, -2]
        if not valid.all():  # empty traces: one medium throughout, no reflection
            for e in ext:
                e[~valid] = 1.0
        if self.v_overburden is not None:
            vob = self.v_overburden[tr]
            t_top = self.t_datum + 2.0 * (z[:, 0] - self.z_datum) / vob
            v_above = vob
        else:
            t_top = self.twt_top[tr].copy()
            with np.errstate(divide="ignore", invalid="ignore"):
                v_above = 2.0 * (z[:, 0] - self.z_datum) / (t_top - self.t_datum)
        steps = np.empty((n, nk + 1))
        steps[:, 0] = t_top
        steps[:, 1:] = 2.0 * h / ext[0][:, 1:-1]
        t = np.cumsum(steps, axis=1)
        if not valid.all():
            t[~valid] = 0.0
        return Layers(t, z, ext[0], ext[1], ext[2], v_above, valid, nmiss, nthin, n_out)

    # ------------------------------------------------------------------ change detection
    def changed_traces(self, index: tuple, prev: tuple) -> np.ndarray:
        """Per trace: does anything its layer stack depends on differ between two elements?
        (cell properties of its column, active mask, fill arrays, interface depths). Exact,
        NaN-aware; inputs without batch dims are equal by construction."""
        cell = np.zeros(self.cells, dtype=bool)  # cells whose inputs differ
        arrays = [self.vp, self.vs, self.rho]
        if self.active is not None:
            arrays.append(self.active)
        if isinstance(self.fill, tuple):
            arrays += list(self.fill)
        for a in arrays:
            if np.ndim(a) <= 3:
                continue
            x, y = self.cell_array(a, index), self.cell_array(a, prev)
            cell |= (x != y) if x.dtype == bool else ~((x == y) | (np.isnan(x) & np.isnan(y)))
        if self.geom.cell is not None:  # the cells each trace's segments sample
            ca, cb = self.cellmap(index), self.cellmap(prev)
            out = (cell.reshape(-1)[np.where(ca < 0, 0, ca)] & (ca >= 0)).any(axis=1) | (ca != cb).any(axis=1)
        else:
            out = cell.any(axis=2)[self._ci, self._cj]
        if self.geom.zi.ndim > 3:
            a, b = self.depths(index), self.depths(prev)
            out |= (~((a == b) | (np.isnan(a) & np.isnan(b)))).any(axis=1)
        return out


# ---------------------------------------------------------------------- depth <-> time
def _segments(nodes: np.ndarray, start: float, step: float, m: int) -> np.ndarray:
    """For rows of ascending ``nodes`` (n, K) and samples ``start + i step`` (i < m): the number of
    nodes at or before each sample, minus 1 (-1 above the first node, K - 1 below the last)."""
    n, K = nodes.shape
    with np.errstate(invalid="ignore"):
        first = np.ceil((nodes - start) / step)
    first = np.clip(np.nan_to_num(first, nan=m), 0, m).astype(np.int64)
    flat = (np.arange(n)[:, None] * (m + 1) + first).ravel()
    hist = np.bincount(flat, minlength=n * (m + 1)).reshape(n, m + 1)
    return np.cumsum(hist, axis=1)[:, :m] - 1


def times_at_depths(lay: Layers, z_start: float, dz: float, nz: int) -> np.ndarray:
    """Two-way time at the depths ``z_start + i dz`` along every trace (n, nz): the trace's own
    piecewise-linear relation - overburden above the grid, cell velocities, the half-space below."""
    n, K = lay.z.shape
    seg = _segments(lay.z, z_start, dz, nz)
    rows = np.arange(n)[:, None]
    node = np.maximum(seg, 0)
    zq = z_start + np.arange(nz) * dz
    vel = np.where(seg < 0, lay.v_above[:, None], lay.vp[rows, seg + 1])
    return lay.t[rows, node] + (zq[None, :] - lay.z[rows, node]) * 2.0 / vel


def shift_on_axis(t_base: np.ndarray, t_own: np.ndarray, t_datum: float, t_start: float, dt: float,
                  nt: int) -> np.ndarray:
    """Time shift ``t_own - t_base`` at the base times ``t_start + i dt`` (n, nt): the interface
    values, linear between interfaces (exact inside a cell), linear from 0 at the datum to the top
    value above the grid, constant below the base. Compiled (``_numba.shift_build``) when the
    kernels are on: the same bits as :func:`_shift_on_axis_numpy`."""
    from logatlas import kernels

    k = kernels.require("seismic")
    if k is None or "shift_build" not in k:
        return _shift_on_axis_numpy(t_base, t_own, t_datum, t_start, dt, nt)
    out = np.empty((t_base.shape[0], int(nt)))
    k["shift_build"](np.ascontiguousarray(t_base, dtype=np.float64), np.ascontiguousarray(t_own, dtype=np.float64),
                     float(t_datum), float(t_start), float(dt), int(nt), out)
    return out


def _shift_on_axis_numpy(t_base, t_own, t_datum, t_start, dt, nt):
    """:func:`shift_on_axis` in numpy (the reference)."""
    n, K = t_base.shape
    d = t_own - t_base
    seg = _segments(t_base, t_start, dt, nt)
    rows = np.arange(n)[:, None]
    tq = (t_start + np.arange(nt) * dt)[None, :]
    k = np.clip(seg, 0, K - 2)
    t0, t1 = t_base[rows, k], t_base[rows, k + 1]
    d0, d1 = d[rows, k], d[rows, k + 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        inside = np.where(t1 > t0, d0 + (d1 - d0) * (tq - t0) / (t1 - t0), d0)
        top = d[:, :1]
        tb0 = t_base[:, :1]
        above = np.where(tq > t_datum, np.where(tb0 > t_datum, top * (tq - t_datum) / (tb0 - t_datum), top), 0.0)
    return np.where(seg < 0, above, np.where(seg >= K - 1, d[:, -1:], inside))
