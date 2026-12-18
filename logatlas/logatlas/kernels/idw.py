"""Inverse-distance weights of the stratigraphic frame (``analysis/spatial.py: _idw_surfaces``), compiled.

The weight matrix ``w = 1 / max(hypot(qx - px, qy - py), 1) ** 2`` and its row sums, element by
element as numpy forms them: ``math.hypot`` (Numba's equals ``np.hypot`` bit for bit: tested),
``x ** 2.0`` as numpy's fast path ``x * x``, and the row sum with numpy's own pairwise summation
(blocks of eight partial sums, halves above 128 elements; checked against numpy). Rows are
independent and computed in parallel. The matrix-vector products stay numpy's (the same BLAS
call on the same matrix), so the result is bit-identical (``tests/test_kernels.py``).
"""

from __future__ import annotations

import math


# --- kernels at module level: imported only when Numba is available (logatlas.kernels decides)
import numpy as np
from numba import njit, prange


@njit(cache=True, nogil=True, error_model="numpy")
def leaf(a, lo, n):
    """numpy's pairwise_sum for n <= 128 (contiguous float64)."""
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
    return 0.0


@njit(cache=True, nogil=True, error_model="numpy")
def pairwise(a, lo, n):
    """numpy's pairwise_sum of a[lo:lo+n]: halves (the first a multiple of 8) above 128 elements,
    summed as left + right. Written without recursion (Numba's disk cache cannot hold recursive
    functions)."""
    if n <= 128:
        return leaf(a, lo, n)
    slo = np.empty(64, dtype=np.int64)
    sn = np.empty(64, dtype=np.int64)
    sstate = np.zeros(64, dtype=np.int64)
    sleft = np.zeros(64)
    top = 0
    slo[0], sn[0], sstate[0] = lo, n, 0
    while True:
        cl, cn = slo[top], sn[top]
        if cn <= 128 or sstate[top] == 2:
            v = leaf(a, cl, cn) if cn <= 128 else sleft[top]
            top -= 1
            if top < 0:
                return v
            if sstate[top] == 0:  # left half done: keep it, do the right half
                sleft[top] = v
                sstate[top] = 1
                n2 = sn[top] // 2
                n2 -= n2 % 8
                top += 1
                slo[top], sn[top], sstate[top] = slo[top - 1] + n2, sn[top - 1] - n2, 0
            else:  # right half done: this node is left + right
                sleft[top] = sleft[top] + v
                sstate[top] = 2
        else:
            n2 = cn // 2
            n2 -= n2 % 8
            top += 1
            slo[top], sn[top], sstate[top] = cl, n2, 0

@njit(cache=True, nogil=True, error_model="numpy")
def row_sum(a):
    """``a.sum()`` for a contiguous float64 row as numpy's reduction does it (pairwise)."""
    return pairwise(a, 0, a.shape[0])

@njit(cache=True, nogil=True, parallel=True, error_model="numpy")
def weights(qx, qy, px, py, w, ws):
    n, m = w.shape
    for i in prange(n):
        for j in range(m):
            d = math.hypot(qx[i] - px[j], qy[i] - py[j])
            if d < 1.0 or d != d:  # np.maximum(d, 1.0): NaN propagates
                d = 1.0 if d == d else d
            w[i, j] = 1.0 / (d * d)
        ws[i] = row_sum(w[i])


def build():
    from . import one_at_a_time

    w = np.empty((2, 3))
    ws = np.empty(2)
    weights_ = one_at_a_time(weights)  # parallel over the rows
    weights_(np.array([0.0, 5.0]), np.array([0.0, 1.0]), np.array([1.0, 2.0, 3.0]), np.array([0.0, 0.0, 1.0]), w, ws)
    return {"weights": weights_, "row_sum": row_sum}
