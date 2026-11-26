"""Gibbs sweeps of the truncated multivariate normal (``modeling/facies.py: _Chain.sweep``), compiled.

The same arithmetic as the numpy code, element by element in the same order:

* per variable ``j``: ``base = y - col * w_j``, ``a = (lo - base) / col``, ``b = (hi - base) / col``
  over the rows ``j..n-1`` of the Cholesky column; the bounds are the max / min of ``a`` and ``b``
  over the positive and negative entries of the column (a max / min does not depend on the order
  in which it is taken; NaN propagates as in numpy's reductions);
* the draw is the inverse CDF in log space with scipy's own ``log_ndtr`` and ``ndtri_exp``
  (their compiled entry points in ``scipy.special.cython_special``, the functions the ufuncs
  call), and ``exp`` / ``log`` of the C library, as Python's ``math`` module uses them;
* the uniforms are drawn by the caller with the chain's generator, ``rng.random((m, n))`` for
  ``m`` sweeps at once: the same stream as ``m`` calls of ``rng.random(n)``.

No fastmath (no reassociation, no fused multiply-add): bit-identical to the numpy code
(``tests/test_kernels.py``).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import math
import sys


def _symbols():
    """Register scipy's and the C library's scalar functions under fixed names, so the
    compiled code refers to them by name and the on-disk cache stays valid across processes."""
    import llvmlite.binding as ll
    from numba.extending import get_cython_function_address

    ll.add_symbol("logatlas_log_ndtr", get_cython_function_address("scipy.special.cython_special", "__pyx_fuse_1log_ndtr"))
    ll.add_symbol("logatlas_ndtri_exp", get_cython_function_address("scipy.special.cython_special", "ndtri_exp"))
    if sys.platform.startswith("win"):
        libm = ctypes.CDLL("ucrtbase")
    else:
        libm = ctypes.CDLL(ctypes.util.find_library("m") or None)
    for name in ("exp", "log"):
        ll.add_symbol(f"logatlas_c_{name}", ctypes.cast(getattr(libm, name), ctypes.c_void_p).value)


def build():
    import numpy as np
    from numba import njit, types

    _symbols()
    sig = types.float64(types.float64, types.intc)
    log_ndtr = types.ExternalFunction("logatlas_log_ndtr", sig)
    ndtri_exp = types.ExternalFunction("logatlas_ndtri_exp", sig)
    c_exp = types.ExternalFunction("logatlas_c_exp", types.float64(types.float64))
    c_log = types.ExternalFunction("logatlas_c_log", types.float64(types.float64))
    inf = math.inf
    BIG = 1e150  # |values| below this cannot overflow in y = L w (|L| <= 1, n <= 8000)

    @njit(cache=True, nogil=True)
    def truncated_normal(a, b, u):
        # facies._truncated_normal, with its one level of recursion unrolled
        if a >= b:
            return a
        flip = False
        if a > 0:
            a, b, u = -b, -a, 1.0 - u
            flip = True
            if a >= b:
                return -a
        la = log_ndtr(a, 0) if a > -inf else -inf
        lb = log_ndtr(b, 0) if b < inf else 0.0
        e = c_exp(la - lb) if la > -inf else 0.0
        uu = u
        if 1e-12 > uu:  # Python max(u, 1e-12)
            uu = 1e-12
        if 1 - 1e-12 < uu:  # Python min(., 1 - 1e-12)
            uu = 1 - 1e-12
        x = ndtri_exp(lb + c_log(e + uu * (1.0 - e)), 0)
        if a > x:  # Python min(max(x, a), b)
            x = a
        if b < x:
            x = b
        return -x if flip else x


    @njit(cache=True, nogil=True, error_model="numpy")
    def bounds_exact(row, yv, lv, hv, wj, bv, m):
        """The numpy code's bounds with its exact semantics, NaN included:
        ``max(a[pos].max(initial=-inf), b[neg].max(initial=-inf))`` with Python's ``max``
        (a NaN in the first argument wins, one in the second is ignored), and the same for ``min``."""
        low_p, low_n, up_p, up_n = -inf, -inf, inf, inf
        nlp = nln = nup = nun = False
        for k in range(m):
            c = row[k]
            bi = yv[k] - c * wj
            bv[k] = bi
            if c > 0:
                av = (lv[k] - bi) / c
                bw = (hv[k] - bi) / c
                if av != av:
                    nlp = True
                elif av > low_p:
                    low_p = av
                if bw != bw:
                    nup = True
                elif bw < up_p:
                    up_p = bw
            elif c < 0:
                av = (lv[k] - bi) / c
                bw = (hv[k] - bi) / c
                if bw != bw:
                    nln = True
                elif bw > low_n:
                    low_n = bw
                if av != av:
                    nun = True
                elif av < up_n:
                    up_n = av
        a1 = np.nan if nlp else low_p
        b1 = np.nan if nln else low_n
        a2 = np.nan if nup else up_p
        b2 = np.nan if nun else up_n
        return (b1 if b1 > a1 else a1), (b2 if b2 < a2 else a2)

    @njit(cache=True, nogil=True, error_model="numpy")
    def bounds_finite(row, yv, lv, hv, wj, bv, tl, tu, m):
        """The same bounds when every input is finite (no NaN can arise): the divisions in one
        branch-free loop the compiler vectorises, then the max / min with four accumulators
        (a max / min is exact whatever the order)."""
        for k in range(m):
            c = row[k]
            bi = yv[k] - c * wj
            bv[k] = bi
            pos = c > 0
            ok = pos | (c < 0)
            lk = lv[k]
            hk = hv[k]
            cl = ((lk if pos else hk) - bi) / c
            cu = ((hk if pos else lk) - bi) / c
            tl[k] = cl if ok else -inf
            tu[k] = cu if ok else inf
        l0 = l1 = l2 = l3 = -inf
        u0 = u1 = u2 = u3 = inf
        k = 0
        while k + 3 < m:
            a0, a1, a2, a3 = tl[k], tl[k + 1], tl[k + 2], tl[k + 3]
            b0, b1, b2, b3 = tu[k], tu[k + 1], tu[k + 2], tu[k + 3]
            l0 = a0 if a0 > l0 else l0
            l1 = a1 if a1 > l1 else l1
            l2 = a2 if a2 > l2 else l2
            l3 = a3 if a3 > l3 else l3
            u0 = b0 if b0 < u0 else u0
            u1 = b1 if b1 < u1 else u1
            u2 = b2 if b2 < u2 else u2
            u3 = b3 if b3 < u3 else u3
            k += 4
        while k < m:
            a0, b0 = tl[k], tu[k]
            l0 = a0 if a0 > l0 else l0
            u0 = b0 if b0 < u0 else u0
            k += 1
        l0 = l1 if l1 > l0 else l0
        l2 = l3 if l3 > l2 else l2
        u0 = u1 if u1 < u0 else u0
        u2 = u3 if u3 < u2 else u2
        return (l2 if l2 > l0 else l0), (u2 if u2 < u0 else u0)

    @njit(cache=True, nogil=True, error_model="numpy")
    def sweeps(lt, lo, hi, w, y, u, trace):
        """``u.shape[0]`` Gibbs sweeps in place on ``w`` / ``y``; ``lt`` is the Cholesky factor
        transposed (column j of L as row j, contiguous); ``trace[s]`` = y after sweep s.

        The branch-free bounds are used while everything is finite and far from overflow (then
        no NaN can occur and both give the same numbers); otherwise the exact NaN-aware loop."""
        n = lo.shape[0]
        base = np.empty(n)
        tl = np.empty(n)
        tu = np.empty(n)
        fast = True
        for j in range(n):
            if lo[j] != lo[j] or hi[j] != hi[j] or not (abs(w[j]) < BIG) or not (abs(y[j]) < BIG):
                fast = False
            for i in range(j, n):
                if not (abs(lt[j, i]) < BIG):
                    fast = False
        for s in range(u.shape[0]):
            for j in range(n):
                wj = w[j]
                m = n - j
                row, yv, lv, hv, bv = lt[j, j:], y[j:], lo[j:], hi[j:], base[j:]
                if fast:
                    lower, upper = bounds_finite(row, yv, lv, hv, wj, bv, tl[j:], tu[j:], m)
                else:
                    lower, upper = bounds_exact(row, yv, lv, hv, wj, bv, m)
                # Python: min(lower, w[j]), max(upper, w[j])
                a = wj if wj < lower else lower
                b = wj if wj > upper else upper
                wn = truncated_normal(a, b, u[s, j])
                if not (abs(wn) < BIG):
                    fast = False
                w[j] = wn
                for k in range(m):
                    yv[k] = bv[k] + row[k] * wn
            for i in range(n):
                trace[s, i] = y[i]

    # compile (or load from the cache) now, on tiny inputs, so no request pays for it
    lt = np.array([[1.0, 0.5], [0.0, 0.8]])
    for bad in (False, True):
        w, y = np.zeros(2), np.zeros(2)
        lo = np.array([-1.0, np.nan if bad else 0.2])
        sweeps(lt, lo, np.array([0.5, np.inf]), w, y, np.full((1, 2), 0.5), np.empty((1, 2)))
    return sweeps
