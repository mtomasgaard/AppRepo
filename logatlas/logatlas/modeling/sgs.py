"""Sequential Gaussian simulation on the simbox lattice - reference implementation.

SGS (Deutsch & Journel 1998, GSLIB ``sgsim``) draws the same multi-Gaussian
field as :mod:`.gaussian` one node at a time: visit the cells along a random
path, and at each cell krige from the data and the already simulated cells
nearby (simple kriging, mean 0, in normal-score space) and draw from the
resulting normal distribution. With an unlimited neighbourhood this is an
exact factorisation of the joint law; in practice the neighbourhood is
limited to the ``max_neighbours`` most correlated informed cells and a
multiple-grid path (coarse lattice first) is used so that long ranges are
still reproduced - the two approximations behind SGS's known artefacts.

It is here to demonstrate that equivalence in the tests and to let a user
compare algorithms on small models. A per-cell Python loop simulates roughly
10^4 cells per second, so it is refused above ``MAX_CELLS``; the FFT method is
the production algorithm.
"""

from __future__ import annotations

import numpy as np

from .gaussian import _seed
from .simbox import SimBox
from .variogram import ModelingError, Variogram

MAX_CELLS = 150_000
_MIN_CORRELATION = 0.01
_MAX_TEMPLATE = 6000


def simulate(
    box: SimBox, vario: Variogram, idx: np.ndarray, values: np.ndarray, seed,
    max_neighbours: int = 24, multigrid: int = 3,
) -> np.ndarray:
    """One conditional realisation (float32, box shape). ``idx`` (n, 3) box indices of
    the conditioning cells with normal scores ``values``."""
    ni, nj, nk = box.shape
    if box.n_cells > MAX_CELLS:
        raise ModelingError(
            f"Sequential Gaussian simulation is a reference implementation limited to {MAX_CELLS:,} cells "
            f"(this interval has {box.n_cells:,}). Use Gaussian random function simulation."
        )
    rng = np.random.default_rng([*_seed(seed), 5])
    reach = np.minimum(vario.reach(box, _MIN_CORRELATION), (ni - 1, nj - 1, nk - 1))
    ri, rj, rk = (int(r) for r in reach)

    # search template: neighbour offsets by decreasing correlation with the centre
    oi, oj, ok = (np.arange(-r, r + 1) for r in (ri, rj, rk))
    rho = vario.lattice_correlation(box, oi.astype(float), oj.astype(float), ok.astype(float))
    rho[ri, rj, rk] = 0.0
    flat = np.flatnonzero(rho.ravel() > _MIN_CORRELATION)
    flat = flat[np.argsort(-rho.ravel()[flat], kind="stable")][:_MAX_TEMPLATE]
    ti, tj, tk = np.unravel_index(flat, rho.shape)
    ti, tj, tk = ti - ri, tj - rj, tk - rk
    c0_all = rho.ravel()[flat]
    # covariance between any two template offsets = rho(offset difference)
    di, dj, dk = (np.arange(-2 * r, 2 * r + 1).astype(float) for r in (ri, rj, rk))
    table = vario.lattice_correlation(box, di, dj, dk)

    pad = np.full((ni + 2 * ri, nj + 2 * rj, nk + 2 * rk), np.nan)
    sim = pad[ri : ri + ni, rj : rj + nj, rk : rk + nk]
    idx = np.asarray(idx, dtype=np.int64).reshape(-1, 3)
    sim[idx[:, 0], idx[:, 1], idx[:, 2]] = values
    strides = np.array([pad.shape[1] * pad.shape[2], pad.shape[2], 1])
    t_flat = ti * strides[0] + tj * strides[1] + tk
    flat_pad = pad.reshape(-1)

    # multiple-grid random path: lateral spacing 2^(multigrid-1), ..., 2, 1
    gi, gj, gk = np.indices(box.shape)
    todo = np.isnan(sim)
    level = np.zeros(box.shape, dtype=np.int64)
    for lv in range(1, multigrid):
        step = 2**lv
        level[(gi % step == 0) & (gj % step == 0)] = lv
    order = np.lexsort((rng.random(box.n_cells), -level.ravel()))
    order = order[todo.ravel()[order]]
    pi, pj, pk = np.unravel_index(order, box.shape)
    base = (pi + ri) * strides[0] + (pj + rj) * strides[1] + (pk + rk)
    noise = rng.standard_normal(order.size)
    chunks = [c for c in (64, 512) if c < t_flat.size] + [t_flat.size]
    eye = 1e-9 * np.eye(max_neighbours)
    for n, b in enumerate(base):
        for c in chunks:
            vals = flat_pad[b + t_flat[:c]]
            near = np.flatnonzero(vals == vals)
            if near.size >= max_neighbours:
                break
        near = near[:max_neighbours]
        if near.size == 0:
            flat_pad[b] = noise[n]
            continue
        a = table[
            ti[near][:, None] - ti[near][None, :] + 2 * ri,
            tj[near][:, None] - tj[near][None, :] + 2 * rj,
            tk[near][:, None] - tk[near][None, :] + 2 * rk,
        ]
        c0 = c0_all[near]
        lam = np.linalg.solve(a + eye[: near.size, : near.size], c0)
        var = max(1.0 - float(lam @ c0), 0.0)
        flat_pad[b] = float(lam @ vals[near]) + np.sqrt(var) * noise[n]
    return np.ascontiguousarray(sim, dtype=np.float32)
