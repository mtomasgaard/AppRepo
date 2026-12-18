"""How many threads the seismic engine's non-Numba parallel parts use (FFTs, vertical-line chunks)."""

from __future__ import annotations

import os


def n_threads() -> int:
    """``NUMBA_NUM_THREADS`` when set (the same knob as the compiled kernels), else every core."""
    v = os.environ.get("NUMBA_NUM_THREADS", "").strip()
    if v.isdigit() and int(v) > 0:
        return int(v)
    return max(1, os.cpu_count() or 1)
