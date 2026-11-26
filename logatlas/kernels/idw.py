"""Inverse-distance weights of the stratigraphic frame (``analysis/spatial.py: _idw_surfaces``), compiled.

The weight matrix ``w = 1 / max(hypot(qx - px, qy - py), 1) ** 2`` and its row sums, element by
element as numpy forms them: ``hypot`` from the C library (numpy's ``np.hypot`` calls it),
``x ** 2.0`` as numpy's fast path ``x * x``, and the row sum with numpy's own pairwise summation
(blocks of eight partial sums, halves above 128 elements; checked against numpy). Rows are
independent and computed in parallel. The matrix-vector products stay numpy's (the same BLAS
call on the same matrix), so the result is bit-identical (``tests/test_kernels.py``).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys


def _symbols():
    import llvmlite.binding as ll

    libm = ctypes.CDLL("ucrtbase") if sys.platform.startswith("win") else ctypes.CDLL(ctypes.util.find_library("m") or None)
    ll.add_symbol("logatlas_c_hypot", ctypes.cast(libm.hypot, ctypes.c_void_p).value)


def build():
    import numpy as np
    from numba import njit, prange, types

    _symbols()
    c_hypot = types.ExternalFunction("logatlas_c_hypot", types.float64(types.float64, types.float64))

    @njit(cache=True, nogil=True, error_model="numpy")
    def pairwise(a, lo, n):
        """numpy's pairwise_sum of a[lo:lo+n] (contiguous float64)."""
        if n < 8:
            res = 0.0
            for i in range(n):
                res += a[lo + i]
            return res
        if n <= 128:
            r0, r1, r2, r3 = a[lo], a[lo + 1], a[lo + 2], a[lo + 3]
            r4, r5, r6, r7 = a[lo + 4], a[lo + 5], a[lo + 6], a[lo + 7]
            i = 8
            end = n - (n % 8)
            while i < end:
                r0 += a[lo + i]
                r1 += a[lo + i + 1]
                r2 += a[lo + i + 2]
                r3 += a[lo + i + 3]
                r4 += a[lo + i + 4]
                r5 += a[lo + i + 5]
                r6 += a[lo + i + 6]
                r7 += a[lo + i + 7]
                i += 8
            res = ((r0 + r1) + (r2 + r3)) + ((r4 + r5) + (r6 + r7))
            while i < n:
                res += a[lo + i]
                i += 1
            return res
        n2 = n // 2
        n2 -= n2 % 8
        return pairwise(a, lo, n2) + pairwise(a, lo + n2, n - n2)

    @njit(cache=True, nogil=True, error_model="numpy")
    def row_sum(a):
        """``a.sum()`` for a contiguous float64 row as numpy's reduction does it (pairwise)."""
        return pairwise(a, 0, a.shape[0])

    @njit(cache=True, nogil=True, parallel=True, error_model="numpy")
    def weights(qx, qy, px, py, w, ws):
        n, m = w.shape
        for i in prange(n):
            for j in range(m):
                d = c_hypot(qx[i] - px[j], qy[i] - py[j])
                if d < 1.0 or d != d:  # np.maximum(d, 1.0): NaN propagates
                    d = 1.0 if d == d else d
                w[i, j] = 1.0 / (d * d)
            ws[i] = row_sum(w[i])

    w = np.empty((2, 3))
    ws = np.empty(2)
    weights(np.array([0.0, 5.0]), np.array([0.0, 1.0]), np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.0, 1.0]), w, ws)
    return {"weights": weights, "row_sum": row_sum}
