"""Compiled kernels of the seismic engine (Numba), built on demand through ``logatlas.kernels``.

Registered as the on-demand kernel ``"seismic"`` (``logatlas.kernels._ON_DEMAND``): compiled the
first time a synthesis asks for it (``kernels.require``), never by the app's background warm-up,
so users who never model seismic pay nothing. Same rules as the other kernels: no fastmath, IEEE
arithmetic in the written order, ``prange`` kernels behind ``one_at_a_time``, ``LOGATLAS_NUMBA=0``
turns them off and the numpy code (``reflection.py``, ``conv1d.py``) runs instead.

Every kernel repeats the numpy reference operation for operation (only +, -, *, /, sqrt, floor),
and accumulates every output sample in the same order (interface k ascending, sub-angle q
ascending, the real part before the imaginary part), so the results are the same bits
(``tests/test_seismic_synth.py::test_numba_equals_numpy``).
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit, prange


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def zoe_stack(vp, vs, rho, s, w, average, Rr, flag):
    """``reflection.interface_reflectivity`` (zoeppritz, real path) for all traces."""
    n, ne = vp.shape
    ni = ne - 1
    nq = s.shape[0]
    for tr in prange(n):
        for k in range(ni):
            a1 = vp[tr, k]
            b1 = vs[tr, k]
            r1 = rho[tr, k]
            a2 = vp[tr, k + 1]
            b2 = vs[tr, k + 1]
            r2 = rho[tr, k + 1]
            same = a1 == a2 and b1 == b2 and r1 == r2
            acc = 0.0
            for q in range(nq):
                if same:
                    R = 0.0
                else:
                    p = s[q] / a1
                    p2 = p * p
                    xa1 = 1.0 / (a1 * a1) - p2
                    xb1 = 1.0 / (b1 * b1) - p2
                    xa2 = 1.0 / (a2 * a2) - p2
                    xb2 = 1.0 / (b2 * b2) - p2
                    if xa1 < 0.0 or xb1 < 0.0 or xa2 < 0.0 or xb2 < 0.0:
                        flag[tr, k] = True
                    qa1 = math.sqrt(max(xa1, 0.0))
                    qb1 = math.sqrt(max(xb1, 0.0))
                    qa2 = math.sqrt(max(xa2, 0.0))
                    qb2 = math.sqrt(max(xb2, 0.0))
                    bb1 = b1 * b1 * p2
                    bb2 = b2 * b2 * p2
                    u1 = 1.0 - 2.0 * bb1
                    u2 = 1.0 - 2.0 * bb2
                    a = r2 * u2 - r1 * u1
                    b = r2 * u2 + 2.0 * r1 * bb1
                    c = r1 * u1 + 2.0 * r2 * bb2
                    d = 2.0 * (r2 * b2 * b2 - r1 * b1 * b1)
                    E = b * qa1 + c * qa2
                    F = b * qb1 + c * qb2
                    G = a - d * qa1 * qb2
                    H = a - d * qa2 * qb1
                    D = E * F + G * H * p2
                    R = ((b * qa1 - c * qa2) * F - (a + d * qa1 * qb2) * H * p2) / D
                if average:
                    acc = acc + w[q] * R
                else:
                    Rr[tr, q, k] = w[q] * R
            if average:
                Rr[tr, 0, k] = acc


@njit(cache=True, nogil=True, inline="always")
def _add(acc, r, t, c, ts, dt, nt, vd, t0, ntab, inv):
    """acc[n] += r * table(u_n), u_n = base + n step = table index of (ts + n dt - t) c, for the n
    inside the table.

    u is monotone in n, so the taps inside the table form one range: a superset [n0, n1] is trimmed
    with the same arithmetic (the decisions are those of the numpy path's per-tap test) and the loop
    over the taps has no branch."""
    step = dt * c * inv
    base = ((ts - t) * c - t0) * inv
    n0 = max(int(math.floor((t + t0 / c - ts) / dt)) - 1, 0)
    n1 = min(int(math.ceil((t + (t0 + ntab / inv) / c - ts) / dt)) + 1, nt - 1)
    while n0 <= n1:
        if base + n0 * step >= 0.0:
            break
        n0 += 1
    while n1 >= n0:
        if base + n1 * step < ntab:
            break
        n1 -= 1
    for n in range(n0, n1 + 1):
        u = base + n * step
        i = int(u)
        f = u - i
        acc[n] += r * (vd[i, 0] + f * vd[i, 1])


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def conv_uniform(tk, Rr, Ri, has_imag, cq, wvd, w_t0, w_n, hvd, h_t0, h_n, inv, t_start, dt, nt, polarity, out):
    """Exact-placement 1D synthesis on the uniform axis ``t_start + n dt`` (see conv1d.py)."""
    ntr, nq, nint = Rr.shape
    for tr in prange(ntr):
        acc = np.zeros(nt)
        for k in range(nint):
            t = tk[tr, k]
            for q in range(nq):
                c = cq[q]
                r = Rr[tr, q, k]
                if r != 0.0:
                    _add(acc, r, t, c, t_start, dt, nt, wvd, w_t0, w_n, inv)
                if has_imag:
                    ri = Ri[tr, q, k]
                    if ri != 0.0:
                        _add(acc, ri, t, c, t_start, dt, nt, hvd, h_t0, h_n, inv)
        for n in range(nt):
            out[tr, n] = acc[n] * polarity


@njit(cache=True, nogil=True, inline="always")
def _range(tz, lo, hi):
    """A superset [n0, n1] of the indices with lo <= tz[n] <= hi (tz ascending)."""
    m = tz.shape[0]
    a, b = 0, m
    while a < b:  # first index with tz >= lo
        h = (a + b) // 2
        if tz[h] < lo:
            a = h + 1
        else:
            b = h
    n0 = max(a - 1, 0)
    a2, b2 = a, m
    while a2 < b2:  # first index with tz > hi
        h = (a2 + b2) // 2
        if tz[h] <= hi:
            a2 = h + 1
        else:
            b2 = h
    n1 = min(a2, m - 1)
    return n0, n1


@njit(cache=True, nogil=True, inline="always")
def _add_at(acc, r, t, c, tz, vd, t0, ntab, inv):
    n0, n1 = _range(tz, t + t0 / c, t + (t0 + ntab / inv) / c)
    while n0 <= n1:  # trim to the taps inside the table (u monotone in n, as tz ascends)
        if ((tz[n0] - t) * c - t0) * inv >= 0.0:
            break
        n0 += 1
    while n1 >= n0:
        if ((tz[n1] - t) * c - t0) * inv < ntab:
            break
        n1 -= 1
    for n in range(n0, n1 + 1):
        u = ((tz[n] - t) * c - t0) * inv
        i = int(u)
        f = u - i
        acc[n] += r * (vd[i, 0] + f * vd[i, 1])


@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def conv_at(tk, Rr, Ri, has_imag, cq, wvd, w_t0, w_n, hvd, h_t0, h_n, inv, tz, polarity, out):
    """The same synthesis evaluated at per-trace output times ``tz`` (ascending; depth output)."""
    ntr, nq, nint = Rr.shape
    nz = tz.shape[1]
    for tr in prange(ntr):
        acc = np.zeros(nz)
        row = tz[tr]
        for k in range(nint):
            t = tk[tr, k]
            for q in range(nq):
                c = cq[q]
                r = Rr[tr, q, k]
                if r != 0.0:
                    _add_at(acc, r, t, c, row, wvd, w_t0, w_n, inv)
                if has_imag:
                    ri = Ri[tr, q, k]
                    if ri != 0.0:
                        _add_at(acc, ri, t, c, row, hvd, h_t0, h_n, inv)
        for n in range(nz):
            out[tr, n] = acc[n] * polarity


def build():
    from logatlas.kernels import one_at_a_time

    zoe, cu, ca = one_at_a_time(zoe_stack), one_at_a_time(conv_uniform), one_at_a_time(conv_at)
    # one tiny call each: compiles (or loads from the disk cache) and checks the result
    vp = np.array([[2500.0, 4000.0]])
    vs = np.array([[1200.0, 2200.0]])
    rho = np.array([[2.3, 2.6]])
    Rr = np.empty((1, 1, 1))
    flag = np.zeros((1, 1), dtype=np.bool_)
    zoe(vp, vs, rho, np.array([0.0]), np.array([1.0]), True, Rr, flag)
    assert abs(Rr[0, 0, 0] - (4000 * 2.6 - 2500 * 2.3) / (4000 * 2.6 + 2500 * 2.3)) < 1e-12
    tab = np.array([[0.0, 1.0], [1.0, -1.0], [0.0, 0.0], [0.0, 0.0]])  # (value, difference)
    out = np.empty((1, 4), dtype=np.float32)
    tk = np.array([[0.002]])
    one = np.ones((1, 1, 1))
    cu(tk, one, one, False, np.array([1.0]), tab, -0.001, 3, tab, -0.001, 3, 1000.0, 0.0, 0.001, 4, 1.0, out)
    assert out[0, 2] == 1.0 and out[0, 1] == 0.0
    ca(tk, one, one, False, np.array([1.0]), tab, -0.001, 3, tab, -0.001, 3, 1000.0,
       np.array([[0.0, 0.001, 0.002, 0.003]]), 1.0, out)
    assert out[0, 2] == 1.0
    return {"zoe_stack": zoe, "conv_uniform": cu, "conv_at": ca}
