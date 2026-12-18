"""Gaussian random functions on the simbox lattice: FFT simulation and kriging.

Everything here works in normal-score space (mean 0, sill 1) on the regular
lattice of a :class:`~logatlas.modeling.simbox.SimBox`.

Unconditional simulation - FFT moving average (Oliver 1995; Le Ravalec,
Noetinger & Hu 2000). The covariance is laid out on a periodic lattice (the
box plus padding: per axis a period of at least box + correlation reach and at
least twice the reach, so that wrap-around images are uncorrelated and the
periodic covariance is valid - circulant embedding, Dietrich & Newsam 1993),
``S = FFT(C)`` is its spectrum and a realisation is::

    z = IFFT( sqrt(S) * FFT(w) ),      w ~ white noise N(0, 1) on the lattice

i.e. ``z = g * w`` with ``g * g = C``: exactly the covariance ``C`` (not an
approximation limited by a search neighbourhood), for any variogram type, in
O(N log N). The noise ``w`` lives in the spatial domain and its box part does
not depend on the padding, so changing a variogram range moves the picture
continuously instead of drawing a new one.

Conditioning - by kriging (Journel & Huijbregts 1978; Chiles & Delfiner 2012
sec. 7.3)::

    z_c(x) = z_u(x) + sum_j lambda_j C(x - x_j),   lambda = C_dd^-1 (y_d - z_u(x_d))

which is simple kriging of the mismatch in its dual form with ALL data (a
unique neighbourhood: no search artefacts, no screening approximations). The
data sit on lattice nodes, so the sum over data is a convolution of a sparse
"spike" lattice with the covariance and costs two more FFTs however many data
there are; only the n x n data system is solved densely (Cholesky, once per
data configuration and variogram). This is the same decomposition that
Petrel's "Gaussian random function simulation" documents (Daly, Quental &
Novak 2010) and the same multi-Gaussian law that sequential Gaussian
simulation samples one node at a time.
"""

from __future__ import annotations

import math
import os
from contextlib import contextmanager

import numpy as np
import scipy.fft as sf
from scipy import linalg

from .simbox import SimBox
from .variogram import ModelingError, Variogram

WORKERS = max(1, min(4, os.cpu_count() or 1))
MAX_PADDED_CELLS = 24_000_000  # ~0.3 s per FFT; beyond this the padding is reduced (and reported)
MAX_DATA = 8000  # dense n x n solve: 8000 cells is ~0.5 GB and a few seconds
_VARIANCE_CHUNK_BYTES = 64e6

_blas_controller = None


@contextmanager
def blas_threads(limit: int = 2):
    """Cap BLAS threads around dense factorisations when threadpoolctl is installed.

    OpenBLAS spins its worker threads; on a busy machine an un-capped Cholesky
    can be 100x slower than a single-threaded one. Optional: without
    threadpoolctl the call runs with the library default.
    """
    global _blas_controller
    try:
        if _blas_controller is None:
            from threadpoolctl import ThreadpoolController

            _blas_controller = ThreadpoolController()
        ctx = _blas_controller.limit(limits=limit, user_api="blas")
    except Exception:  # noqa: BLE001 - threadpoolctl missing or unable to introspect: run un-capped
        yield
        return
    with ctx:
        yield


def padded_shape(shape, pad, max_cells: int = MAX_PADDED_CELLS) -> tuple[tuple[int, int, int], bool]:
    """FFT-friendly lattice size ``>= shape + pad``; the padding is shrunk (flag
    True) when the lattice would exceed ``max_cells``."""

    def size(f: float) -> tuple[int, ...]:
        return tuple(sf.next_fast_len(int(n + math.ceil(f * p)), real=True) for n, p in zip(shape, pad))

    full = size(1.0)
    if np.prod(full, dtype=np.int64) <= max_cells:
        return full, False
    lo, hi = 0.0, 1.0
    for _ in range(20):
        mid = (lo + hi) / 2
        if np.prod(size(mid), dtype=np.int64) <= max_cells:
            lo = mid
        else:
            hi = mid
    return size(lo), True


def wrapped_lags(n: int) -> np.ndarray:
    """Signed index lags of a periodic axis of length n: 0, 1, ..., -2, -1."""
    lag = np.arange(n)
    return np.where(lag > n // 2, lag - n, lag).astype(float)


def _seed(seed) -> list[int]:
    return [int(s) % (2**32) for s in (seed if isinstance(seed, (tuple, list)) else (seed,))]


_U64 = np.uint64
_COORD_OFFSET = 1 << 20  # signed lattice coordinates are shifted to 21-bit non-negative fields


def lattice_noise(seed, shape, padded) -> np.ndarray:
    """Standard-normal white noise on the padded lattice (float32) whose value in a cell
    depends only on the seed and on the cell's position relative to the box.

    The periodic lattice is read as the box with half of the padding on either
    side: index ``i`` has the signed coordinate ``i`` up to the middle of the
    padding and ``i - L`` beyond it. Each cell's number is a hash of
    ``(seed, signed coordinates)`` (the splitmix64 finaliser, a standard
    counter-to-random mixer) mapped to a normal deviate by the inverse CDF.
    Because no cell's noise changes when the padding grows or shrinks, a field
    simulated with another variogram is the same noise filtered differently:
    the picture deforms continuously while a range slider is dragged (the
    property Le Ravalec et al. 2000 built the FFT-MA generator for).
    """
    from scipy.special import ndtri

    key = np.random.SeedSequence(_seed(seed)).generate_state(1, np.uint64)[0]
    parts = []
    for ax, (n, size) in enumerate(zip(shape, padded)):
        idx = np.arange(size, dtype=np.int64)
        signed = np.where(idx < n + (size - n + 1) // 2, idx, idx - size)
        parts.append((signed + _COORD_OFFSET).astype(np.uint64) << _U64(21 * ax))
    z = parts[0][:, None, None] | parts[1][None, :, None] | parts[2][None, None, :]
    z ^= key
    z += _U64(0x9E3779B97F4A7C15)
    z ^= z >> _U64(30)
    z *= _U64(0xBF58476D1CE4E5B9)
    z ^= z >> _U64(27)
    z *= _U64(0x94D049BB133111EB)
    z ^= z >> _U64(31)
    u = ((z >> _U64(11)).astype(np.float64) + 0.5) * (1.0 / (1 << 53))
    return ndtri(u).astype(np.float32)


class GaussianField:
    """A stationary unit-variance Gaussian field with ``vario`` on the padded lattice of ``box``."""

    def __init__(self, box: SimBox, vario: Variogram, max_cells: int = MAX_PADDED_CELLS):
        self.box = box
        self.vario = vario
        self.shape = tuple(int(n) for n in box.shape)
        # Period L per axis: at least box + reach, so that periodic images of a box cell are
        # uncorrelated with every box cell, and at least 2 x reach, so that the covariance has
        # died out at half a period. The second condition makes the periodic covariance a sum
        # of non-overlapping images of a valid covariance, hence valid itself; it matters when
        # the range is longer than the box (thin zones, long lateral ranges).
        pad = [max(r, 2 * r - n) for r, n in zip(vario.reach(box), self.shape)]
        self.padded, self.padding_limited = padded_shape(self.shape, pad, max_cells)
        self._set_covariance(vario.lattice_correlation(box, *(wrapped_lags(n) for n in self.padded)))

    def _set_covariance(self, cov: np.ndarray) -> None:
        """Spectrum of a covariance laid out on the padded periodic lattice (lag 0 at [0, 0, 0]).

        A valid covariance has a non-negative spectrum; the periodic layout can leave small
        negative values (range long against the padding, or a covariance that is not
        positive definite). They are set to 0 - the closest covariance with a non-negative
        spectrum in the least-squares sense - and the result is rescaled to unit variance.
        Everything downstream uses the covariance actually simulated."""
        c_before = float(cov[0, 0, 0])
        spec = sf.rfftn(cov, workers=WORKERS).real
        np.maximum(spec, 0.0, out=spec)
        cov = sf.irfftn(spec, s=self.padded, workers=WORKERS)
        c0 = float(cov[0, 0, 0])
        # variance added by clipping, relative, before renormalising
        self.spectrum_clipped = max(c0 - c_before, 0.0) / max(abs(c_before), 1e-12)
        self.cov = cov / c0
        self.spec = spec / c0
        self.sqrt_spec = np.sqrt(self.spec).astype(np.float32)

    # ------------------------------------------------------------- simulation
    def white_noise_fft(self, seed) -> np.ndarray:
        """FFT of the white noise of one realisation (see :func:`lattice_noise`)."""
        return sf.rfftn(lattice_noise(seed, self.shape, self.padded), workers=WORKERS)

    def unconditional(self, noise_fft: np.ndarray) -> np.ndarray:
        """Unconditional realisation on the box (float32) from :meth:`white_noise_fft`."""
        ni, nj, nk = self.shape
        z = sf.irfftn(self.sqrt_spec * noise_fft, s=self.padded, workers=WORKERS)
        return np.ascontiguousarray(z[:ni, :nj, :nk], dtype=np.float32)

    def simulate(self, seed) -> np.ndarray:
        return self.unconditional(self.white_noise_fft(seed))

    # -------------------------------------------------------------- covariance
    def covariance(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Covariance matrix (len(a), len(b)) between lattice nodes given as (n, 3) box indices."""
        a = np.asarray(a, dtype=np.int32)
        b = np.asarray(b, dtype=np.int32)
        d = [(a[:, None, ax] - b[None, :, ax]) % self.padded[ax] for ax in range(3)]
        return self.cov[d[0], d[1], d[2]]

    def convolve(self, idx: np.ndarray, weights: np.ndarray) -> np.ndarray:
        """``sum_j weights_j C(x - x_j)`` for every box cell x (float64): the dual-kriging sum
        as one FFT convolution of the spike lattice with the covariance."""
        ni, nj, nk = self.shape
        spikes = np.zeros(self.padded)
        np.add.at(spikes, (idx[:, 0], idx[:, 1], idx[:, 2]), weights)
        out = sf.irfftn(sf.rfftn(spikes, workers=WORKERS) * self.spec, s=self.padded, workers=WORKERS)
        return out[:ni, :nj, :nk]

    def info(self) -> dict:
        return {
            "paddedDimensions": list(self.padded),
            "paddingLimited": bool(self.padding_limited),
            "spectrumClipped": float(self.spectrum_clipped),
        }


def lattice_autocovariance(z: np.ndarray, mask: np.ndarray, padded) -> tuple[np.ndarray, np.ndarray]:
    """Experimental covariance of ``z`` (mean 0 assumed: normal scores) over the cells of
    ``mask`` at every lag of the periodic lattice ``padded`` (wrapped layout, lag 0 at
    [0, 0, 0]), from all cell pairs at that lag (``sum z(x) z(x + h) / n_pairs(h)``), and the
    number of pairs relative to the number of cells. Two FFTs of the zero-padded box; exact
    (no wrap-around) for lags shorter than ``padded - shape`` per axis."""
    shape = z.shape
    zz = np.zeros(padded)
    mm = np.zeros(padded)
    m = np.asarray(mask, dtype=bool)
    zz[: shape[0], : shape[1], : shape[2]] = np.where(m, z, 0.0)
    mm[: shape[0], : shape[1], : shape[2]] = m
    fz = sf.rfftn(zz, workers=WORKERS)
    fm = sf.rfftn(mm, workers=WORKERS)
    prod = sf.irfftn((fz * fz.conj()).real, s=padded, workers=WORKERS)
    pairs = np.rint(sf.irfftn((fm * fm.conj()).real, s=padded, workers=WORKERS))
    with np.errstate(invalid="ignore", divide="ignore"):
        cov = np.where(pairs >= 1, prod / np.maximum(pairs, 1.0), 0.0)
    return cov, pairs / max(float(m.sum()), 1.0)


class ResidualField(GaussianField):
    """The residual R of a collocated co-simulation ``Y1 = rho Y2 + sqrt(1 - rho^2) R`` whose
    covariance is chosen so that Y1 has the ENTERED variogram (the Petrel / RMS meaning):

        C_R = (C_1 - rho^2 C_2) / (1 - rho^2)

    ``C_1`` is the entered model, ``C_2`` the experimental covariance of the secondary's normal
    scores ``y2`` on the simbox lattice (:func:`lattice_autocovariance`). C_2 is used at the
    lags where at least half of the cells have a partner and faded linearly to 0 where fewer
    than a fifth have one (long lags are poorly sampled). When ``C_R`` is not a valid
    covariance (``C_1`` decays faster than ``rho^2 C_2`` - e.g. a short range entered against
    a long-range secondary at a high correlation) its negative spectrum is set to 0, the
    closest admissible covariance, and ``spectrum_clipped`` says by how much; the variogram
    then obtained is :meth:`expected_gamma`. The lattice is at least twice the box per axis so
    that every in-box lag of ``C_2`` is represented."""

    def __init__(self, box: SimBox, vario: Variogram, y2: np.ndarray, mask: np.ndarray, rho: float,
                 max_cells: int = MAX_PADDED_CELLS):
        self.box = box
        self.vario = vario
        self.rho = float(rho)
        self.shape = tuple(int(n) for n in box.shape)
        pad = [max(r, 2 * r - n, n) for r, n in zip(vario.reach(box), self.shape)]
        self.padded, self.padding_limited = padded_shape(self.shape, pad, max_cells)
        c1 = vario.lattice_correlation(box, *(wrapped_lags(n) for n in self.padded))
        c2, frac = lattice_autocovariance(np.asarray(y2, dtype=float), mask, self.padded)
        self.c2 = c2
        taper = np.clip((frac - 0.2) / 0.3, 0.0, 1.0)
        r2 = self.rho**2
        self._set_covariance((c1 - r2 * taper * c2) / (1.0 - r2))

    def expected_gamma(self, axis: int, lags: np.ndarray) -> np.ndarray:
        """Variogram of Y1 that this residual gives along a box axis at integer ``lags``:
        ``rho^2 gamma_2 + (1 - rho^2) gamma_R`` (gamma_2 experimental, gamma_R as simulated)."""
        r2 = self.rho**2
        idx = [np.zeros(len(lags), dtype=int)] * 3
        idx[axis] = np.asarray(lags, dtype=int) % self.padded[axis]
        c2 = self.c2[tuple(idx)] / max(float(self.c2[0, 0, 0]), 1e-12)
        return r2 * (1.0 - c2) + (1.0 - r2) * (1.0 - self.cov[tuple(idx)])


class LatticeCorrelation:
    """A field's simulated covariance in the interface of :class:`Variogram` that
    :mod:`.sgs` uses (``reach`` and ``lattice_correlation``), so that sequential simulation
    can sample a covariance known only on the lattice (the co-simulation residual)."""

    def __init__(self, field: GaussianField):
        self.cov = field.cov
        self.padded = field.padded
        self.structures = field.vario.structures

    def lattice_correlation(self, box, di, dj, dk) -> np.ndarray:
        i, j, k = (np.asarray(d, dtype=int) % n for d, n in zip((di, dj, dk), self.padded))
        return self.cov[np.ix_(i, j, k)]

    def reach(self, box, tolerance: float = 1e-3) -> tuple[int, int, int]:
        out = []
        for ax, n in enumerate(self.padded):
            lag = np.abs(wrapped_lags(n))
            other = tuple(a for a in range(3) if a != ax)
            big = np.abs(self.cov).max(axis=other) > tolerance
            out.append(int(lag[big].max()) if big.any() else 0)
        return tuple(out)


class Kriger:
    """Global (unique-neighbourhood) simple kriging of data on lattice nodes, dual form.

    ``idx`` are the (n, 3) box indices of the data cells (unique). The data
    covariance matrix is factorised once; estimates for the whole box are FFT
    convolutions. ``jitter`` is added to the diagonal for numerical stability
    (1e-8 by default; 1e-4 for a gaussian model without nugget, whose data
    matrix is otherwise numerically singular - the classic reason GSLIB asks
    for a small nugget with the gaussian model).
    """

    def __init__(self, field: GaussianField, idx: np.ndarray, jitter: float | None = None):
        self.field = field
        self.idx = np.asarray(idx, dtype=np.int32).reshape(-1, 3)
        self.n = len(self.idx)
        if self.n > MAX_DATA:
            raise ModelingError(
                f"{self.n} conditioning cells in one interval exceed the limit of {MAX_DATA} for the dense "
                "kriging system. Thin the data with the filter or model a smaller interval."
            )
        if jitter is None:
            vario = field.vario
            smooth = any(s.type == "gaussian" for s in vario.structures) and vario.nugget < 1e-4
            jitter = 1e-4 if smooth else 1e-8
        self.L = None
        if self.n:
            c = field.covariance(self.idx, self.idx)
            for _ in range(4):
                try:
                    with blas_threads():
                        self.L = linalg.cholesky(c + jitter * np.eye(self.n), lower=True, check_finite=False)
                    break
                except linalg.LinAlgError:
                    jitter *= 100.0
            if self.L is None:
                raise ModelingError(
                    "The kriging system is singular for this variogram and data configuration; add a nugget."
                )
            ones = np.ones(self.n)
            self._c_inv_1 = self.solve(ones)
            self._sum_c_inv = float(ones @ self._c_inv_1)
        self.jitter = float(jitter)

    def solve(self, rhs: np.ndarray) -> np.ndarray:
        with blas_threads():
            return linalg.cho_solve((self.L, True), np.asarray(rhs, dtype=float), check_finite=False)

    def global_mean(self, values: np.ndarray) -> float:
        """Generalised-least-squares mean of the data (the mean ordinary kriging implies)."""
        return float(self._c_inv_1 @ values / self._sum_c_inv) if self.n else 0.0

    def estimate(self, values: np.ndarray, ordinary: bool = False) -> np.ndarray:
        """Kriging estimate on the box. Simple kriging has mean 0 (normal scores);
        ordinary kriging estimates one global mean from the data (unique neighbourhood)."""
        if not self.n:
            return np.zeros(self.field.shape)
        mean = self.global_mean(values) if ordinary else 0.0
        return mean + self.field.convolve(self.idx, self.solve(np.asarray(values, float) - mean))

    def condition(self, z_u: np.ndarray, values: np.ndarray) -> np.ndarray:
        """Conditional realisation: unconditional ``z_u`` plus the kriged mismatch at the data."""
        if not self.n:
            return z_u
        i = self.idx
        lam = self.solve(np.asarray(values, float) - z_u[i[:, 0], i[:, 1], i[:, 2]])
        return (z_u + self.field.convolve(i, lam)).astype(np.float32)

    # ----------------------------------------------------------------- variance
    def variance(self, targets: np.ndarray, ordinary: bool = False) -> np.ndarray:
        """Exact kriging variance ``1 - c0' C^-1 c0`` at (m, 3) box indices (plus the
        Lagrange term for ordinary kriging). Cost n^2 per target."""
        targets = np.asarray(targets, dtype=np.int32).reshape(-1, 3)
        out = np.ones(len(targets))
        if not self.n:
            return out
        u = linalg.solve_triangular(self.L, np.ones(self.n), lower=True, check_finite=False)
        chunk = max(64, int(_VARIANCE_CHUNK_BYTES / (8 * self.n)))
        for s in range(0, len(targets), chunk):
            c0 = self.field.covariance(self.idx, targets[s : s + chunk])
            with blas_threads():
                v = linalg.solve_triangular(self.L, c0, lower=True, check_finite=False, overwrite_b=True)
            var = 1.0 - np.einsum("ij,ij->j", v, v)
            if ordinary:
                var += (1.0 - u @ v) ** 2 / self._sum_c_inv
            out[s : s + chunk] = var
        return np.clip(out, 0.0, None)

    def variance_cost(self, n_targets: int) -> float:
        """Rough floating-point operation count of :meth:`variance` for ``n_targets`` cells."""
        return float(self.n) ** 2 * n_targets

    def variance_monte_carlo(self, n_sims: int, seed, ordinary: bool = False) -> np.ndarray:
        """Kriging variance estimated as the mean square of simulated kriging errors
        ``z_u - K(z_u at the data)`` over ``n_sims`` unconditional fields (``K`` simple or
        ordinary kriging). Unbiased; relative standard error of the variance sqrt(2 / n_sims),
        of the standard deviation sqrt(1 / (2 n_sims)). Cached per (n_sims, seed, ordinary)."""
        key = (int(n_sims), tuple(_seed(seed)), bool(ordinary))
        cache = self.__dict__.setdefault("_mc_cache", {})
        if key in cache:
            return cache[key]
        acc = np.zeros(self.field.shape)
        i = self.idx
        for r in range(n_sims):
            z = self.field.simulate([*_seed(seed), 7919, r]).astype(float)
            if self.n:
                z -= self.estimate(z[i[:, 0], i[:, 1], i[:, 2]], ordinary=ordinary)
            acc += z * z
        cache.clear()  # keep one result per kriging system
        cache[key] = acc / max(n_sims, 1)
        return cache[key]


def moving_average(
    box: SimBox, vario: Variogram, idx: np.ndarray, values: np.ndarray, power: float = 2.0,
    radius: float = 2.0, fallback: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Inverse-distance-weighted average of the data ("moving average" interpolator).

    Distances are anisotropic: measured in units of the first variogram
    structure's ranges, so the interpolator shares the simulation's notion of
    lateral versus vertical continuity. Data farther than ``radius`` ranges do
    not contribute; cells with no datum that close get ``fallback``. Exact at
    data cells. Evaluated as two FFT convolutions (weights x values, weights).

    Returns ``(estimate, informed)`` on the box.
    """
    idx = np.asarray(idx, dtype=np.int32).reshape(-1, 3)
    shape = tuple(box.shape)
    if not len(idx):
        return np.full(shape, fallback), np.zeros(shape, dtype=bool)
    m = vario.structures[0].reduction() @ box.lag_matrix()
    reach = np.ceil(radius * np.sqrt(np.diag(np.linalg.inv(m.T @ m)))).astype(int)
    padded, _ = padded_shape(shape, reach)
    di, dj, dk = (wrapped_lags(n) for n in padded)
    r2 = np.zeros(padded)
    for row in m:
        r2 += (row[0] * di[:, None, None] + row[1] * dj[None, :, None] + row[2] * dk[None, None, :]) ** 2
    with np.errstate(divide="ignore"):
        kernel = np.where((r2 > 0) & (r2 <= radius * radius), r2 ** (-power / 2.0), 0.0)
    kf = sf.rfftn(kernel, workers=WORKERS)

    def conv(weights: np.ndarray) -> np.ndarray:
        spikes = np.zeros(padded)
        spikes[idx[:, 0], idx[:, 1], idx[:, 2]] = weights
        out = sf.irfftn(sf.rfftn(spikes, workers=WORKERS) * kf, s=padded, workers=WORKERS)
        return out[: shape[0], : shape[1], : shape[2]]

    values = np.asarray(values, dtype=float)
    den = conv(np.ones(len(idx)))
    informed = den > 0.5 * radius ** (-power)  # at least one datum within the radius
    est = np.where(informed, conv(values) / np.where(informed, den, 1.0), fallback)
    est[idx[:, 0], idx[:, 1], idx[:, 2]] = values
    informed[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    return est, informed


# ------------------------------------------------------------ lattice variogram
def lattice_variogram(z: np.ndarray, mask: np.ndarray | None, axis: int, max_lag: int) -> tuple[np.ndarray, np.ndarray]:
    """Experimental variogram of a lattice field along one index axis.

    Returns ``(gamma, n_pairs)`` for lags 1..max_lag (cells). ``mask`` marks the
    cells to use (pairs need both ends)."""
    z = np.asarray(z, dtype=np.float64)
    n = z.shape[axis]
    max_lag = int(min(max_lag, n - 1))
    gamma = np.full(max(max_lag, 0), np.nan)
    count = np.zeros(max(max_lag, 0), dtype=np.int64)
    for lag in range(1, max_lag + 1):
        a = [slice(None)] * 3
        b = [slice(None)] * 3
        a[axis], b[axis] = slice(lag, None), slice(None, -lag)
        d = z[tuple(a)] - z[tuple(b)]
        if mask is not None:
            ok = mask[tuple(a)] & mask[tuple(b)]
            m = int(ok.sum())
            if m:
                gamma[lag - 1] = 0.5 * float(np.sum(d * d, where=ok)) / m
        else:
            m = d.size
            gamma[lag - 1] = 0.5 * float(np.mean(d * d))
        count[lag - 1] = m
    return gamma, count
