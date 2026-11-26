"""Cell bulk volumes (``simready/geometry.py: hexahedron_volumes``), compiled.

The numpy code's arithmetic in its order, cell by cell (no fastmath, so no reassociation or
fused multiply-add): corners as float64 relative to their mean (the sum of the 8 corners in
order, divided by 8), per face ``m = 0.25 * (((a + b) + c) + d)``, ``n = (a - c) x (b - d)``
as ``numpy.cross`` forms it, ``vol += ((m0 n0 + m2 n2) + m1 n1) / 6`` face by face (the order
in which ``numpy.einsum`` adds a 3-term dot product here, established by comparison), then the
magnitude. Cells are independent, so they are computed in parallel (``prange``), which cannot
change any value. Bit-identical to the numpy code: ``tests/test_kernels.py``.
"""

from __future__ import annotations

import numpy as np

FACES = np.array([(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)], dtype=np.int64)


def build():
    from numba import njit, prange

    faces = FACES

    @njit(cache=True, nogil=True, parallel=True, error_model="numpy")
    def hexahedron_volumes(x, y, z, out):
        """x, y, z: (n, 8) float32 or float64 corners; out: (n,) float64."""
        n = x.shape[0]
        for q in prange(n):
            p = np.empty((8, 3))
            sx = 0.0
            sy = 0.0
            sz = 0.0
            for c in range(8):
                p[c, 0] = np.float64(x[q, c])
                p[c, 1] = np.float64(y[q, c])
                p[c, 2] = np.float64(z[q, c])
            for c in range(8):
                sx += p[c, 0]
                sy += p[c, 1]
                sz += p[c, 2]
            mx = sx / 8.0
            my = sy / 8.0
            mz = sz / 8.0
            for c in range(8):
                p[c, 0] -= mx
                p[c, 1] -= my
                p[c, 2] -= mz
            vol = 0.0
            for f in range(6):
                a, b, c_, d = faces[f, 0], faces[f, 1], faces[f, 2], faces[f, 3]
                m0 = 0.25 * (((p[a, 0] + p[b, 0]) + p[c_, 0]) + p[d, 0])
                m1 = 0.25 * (((p[a, 1] + p[b, 1]) + p[c_, 1]) + p[d, 1])
                m2 = 0.25 * (((p[a, 2] + p[b, 2]) + p[c_, 2]) + p[d, 2])
                u0 = p[a, 0] - p[c_, 0]
                u1 = p[a, 1] - p[c_, 1]
                u2 = p[a, 2] - p[c_, 2]
                v0 = p[b, 0] - p[d, 0]
                v1 = p[b, 1] - p[d, 1]
                v2 = p[b, 2] - p[d, 2]
                n0 = u1 * v2 - u2 * v1
                n1 = u2 * v0 - u0 * v2
                n2 = u0 * v1 - u1 * v0
                vol += ((m0 * n0 + m2 * n2) + m1 * n1) / 6.0  # numpy einsum's order for a 3-vector dot (measured)
            out[q] = abs(vol)

    x = np.array([[0, 1, 0, 1, 0, 1, 0, 1]], dtype=np.float32)
    y = np.array([[0, 0, 1, 1, 0, 0, 1, 1]], dtype=np.float32)
    z = np.array([[0, 0, 0, 0, 1, 1, 1, 1]], dtype=np.float32)
    out = np.empty(1)
    hexahedron_volumes(x, y, z, out)
    assert abs(out[0] - 1.0) < 1e-12
    return hexahedron_volumes
