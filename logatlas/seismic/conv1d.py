"""Method "1d": exact-placement synthesis of a trace from reflection coefficients and times.

For every trace, interface k and sub-angle q (stretch factor ``c_q = cos(theta_q)``)::

    s(t_n) = polarity * sum_k sum_q [ Rr_kq w(c_q (t_n - t_k)) + Ri_kq H[w](c_q (t_n - t_k)) ]

evaluated at the output times themselves - the reflector is never moved to a sample. The wavelet
is read as ``w(t_n - t_k)`` (not reversed: a causal wavelet puts nothing before ``t_k``).
``Rr, Ri`` carry the quadrature weights already (``reflection.interface_reflectivity``). Only
the samples inside the (stretched) table support are visited; ``R = 0`` (no contrast, a merged
thin cell, a filled cell) costs nothing; the imaginary pass runs only for complex coefficients.

This module is the numpy reference: vectorised over traces, looping over interfaces, sub-angles
and the taps of the support (for a fixed interface and tap every trace writes its own sample -
no collisions). The compiled kernels in ``_numba.py`` add the same terms in the same order per
output sample and give the same bits.
"""

from __future__ import annotations

import numpy as np

from .wavelets import Wavelet


def _rows_search(tz: np.ndarray, v: np.ndarray, side: str) -> np.ndarray:
    """Per row r: ``np.searchsorted(tz[r], v[r], side)`` for ascending rows (vectorised)."""
    n, m = tz.shape
    lo = np.zeros(n, dtype=np.int64)
    hi = np.full(n, m, dtype=np.int64)
    rows = np.arange(n)
    for _ in range(int(np.ceil(np.log2(m + 1))) + 1):
        act = lo < hi
        if not act.any():
            break
        mid = (lo + hi) // 2
        val = tz[rows, np.minimum(mid, m - 1)]
        go = (val < v) if side == "left" else (val <= v)
        lo = np.where(act & go, mid + 1, lo)
        hi = np.where(act & ~go, mid, hi)
    return lo


def _add_numpy(acc, sel, ts, rs, c, tab, t_start, dt, tz):
    """acc[tr, n] += r * table(c (t_n - t)) over the support, for the traces ``sel`` - the arithmetic
    of the kernels: on the uniform axis the table index is ``u = base + n step``."""
    inv = 1.0 / tab.dt
    nt = acc.shape[1]
    t0, ntab, vd = tab.t0, tab.n, tab.vd
    if tz is None:
        step = dt * c * inv
        base = ((t_start - ts) * c - t0) * inv
        n0 = np.maximum(np.floor((ts + t0 / c - t_start) / dt).astype(np.int64) - 1, 0)
        n1 = np.minimum(np.ceil((ts + (t0 + ntab / inv) / c - t_start) / dt).astype(np.int64) + 1, nt - 1)
    else:
        rows = tz[sel]
        n0 = np.maximum(_rows_search(rows, ts + t0 / c, "left") - 1, 0)
        n1 = np.minimum(_rows_search(rows, ts + (t0 + ntab / inv) / c, "right"), nt - 1)
    if not n0.size:
        return
    M = int((n1 - n0).max()) + 1
    for m in range(max(M, 0)):
        n = n0 + m
        ok = n <= n1
        nn = np.minimum(n, nt - 1)
        if tz is None:
            u = base + nn * step
        else:
            u = ((tz[sel, nn] - ts) * c - t0) * inv
        ok &= (u >= 0.0) & (u < ntab)
        if not ok.any():
            continue
        u = u[ok]
        i = u.astype(np.int64)
        f = u - i
        acc[sel[ok], nn[ok]] += rs[ok] * (vd[i, 0] + f * vd[i, 1])


def synth_numpy(tk, Rr, Ri, cq, wavelet: Wavelet, t_start, dt, nt, polarity, out, tz=None):
    """Numpy reference. ``tk`` (n, nint) interface times, ``Rr``/``Ri`` (n, nq, nint), ``cq``
    (nq,), output either on ``t_start + n dt`` (n < nt) or at the per-trace times ``tz``
    (n, nt, ascending); written to ``out`` (n, nt) times ``polarity``."""
    n, nq, nint = Rr.shape
    acc = np.zeros((n, nt))
    for k in range(nint):
        t = tk[:, k]
        for q in range(nq):
            c = float(cq[q])
            for tab, R in ((wavelet.w, Rr[:, q, k]), (wavelet.h, None if Ri is None else Ri[:, q, k])):
                if R is None:
                    continue
                sel = np.flatnonzero(R != 0.0)
                if sel.size:
                    _add_numpy(acc, sel, t[sel], R[sel], c, tab, t_start, dt, tz)
    out[...] = acc * polarity


def synth(tk, Rr, Ri, cq, wavelet: Wavelet, t_start, dt, nt, polarity, out, tz=None, kernels=None):
    """Dispatch to the compiled kernel (``kernels`` from ``logatlas.kernels.require("seismic")``)
    or the numpy reference; identical results."""
    if kernels is None:
        return synth_numpy(tk, Rr, Ri, cq, wavelet, t_start, dt, nt, polarity, out, tz)
    w, h = wavelet.w, wavelet.h
    has_imag = Ri is not None
    Rc = np.ascontiguousarray(Rr, dtype=np.float64)
    Ic = np.ascontiguousarray(Ri, dtype=np.float64) if has_imag else Rc
    tk = np.ascontiguousarray(tk, dtype=np.float64)
    cq = np.ascontiguousarray(cq, dtype=np.float64)
    inv = 1.0 / w.dt
    args = (tk, Rc, Ic, has_imag, cq, w.vd, w.t0, w.n, h.vd, h.t0, h.n, inv)
    if tz is None:
        kernels["conv_uniform"](*args, float(t_start), float(dt), int(nt), float(polarity), out)
    else:
        kernels["conv_at"](*args, np.ascontiguousarray(tz, dtype=np.float64), float(polarity), out)
