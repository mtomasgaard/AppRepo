"""Method "psf": the simulated prestack-depth-migrated image, in vertical two-way time (design.md 7).

The image is the reflectivity filtered by a resolution function ``H(kx, ky, f)``: per batch element
and sub-angle,

1. per trace the exact DTFT of the spike train at the band frequencies ``f_j = j / T``::

       D(f_j) = sum_k conj(R_k) exp(-i 2 pi f_j (t_k - t_o))      (D(0) = sum_k Re R_k)

   (``R`` in Aki & Richards' convention, so numpy's positive frequencies take ``conj(R)``; the Hilbert
   part of a complex coefficient has no zero-frequency content); the exponentials by recurrence,
   re-seeded exactly every ``RESEED`` frequencies;
2. lateral pad (edge traces replicated) and FFT2 over the lattice for every ``f_j``;
3. multiplication by::

       tan(phi) = v k_h / (4 pi f),   psi = azimuth of the dip direction,
       H = W(f / (c_theta cos phi)) / (c_theta cos phi) * A(phi, psi)   [* cos(phi) without dip correction]

   ``c_theta = cos(theta)`` with the angle stretch, 1 without (as in method "1d"); ``W`` the exact
   spectrum of the wavelet table the 1d path reads; ``A`` the illumination (dip cone with a cosine
   taper, optionally a function of azimuth, or a user function); the sub-angles of a stack are summed
   after their own filter;
4. inverse FFT2, crop;
5. per trace the inverse DFT onto the output times (bins beyond the output Nyquist folded, so the
   samples are exact values of the band-limited continuous trace, as in method "1d"), or for depth
   output onto a fine time grid read at ``t(z)`` by 4-point cubic interpolation.

The period ``T`` holds the output window plus one stretched wavelet length at the steepest
illuminated dip plus ``time_pad`` on each side (default: the time the aperture-edge tails of the PSF
need to reach two dominant wavelengths laterally), so nothing wraps around in time; reflectors more
than one stretched wavelet outside the window cannot reach it and are left out. The lattice is padded
by ``lateral_pad`` (default three dominant wavelengths ``3 v / f_peak``): edge traces replicated, then
cross-faded to the opposite edge, so nothing wraps around laterally (leakage measured in methods.md).

The numpy functions here are the reference; ``_numba.py`` has compiled versions of the DTFT and the
filter (``psf_dtft``, ``psf_filter``), equal to rounding (tested).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy import fft as sfft

from ._threads import n_threads
from .earth import Layers, shift_on_axis, times_at_depths
from .reflection import interface_reflectivity
from .wavelets import CUT, Wavelet

RESEED = 64  # recurrence steps between exact re-seeds of exp(-i 2 pi f_j tau) (error < 1e-14, see methods.md)
FOUR_PI = 4.0 * math.pi
TWO_PI = 2.0 * math.pi
DEPTH_OVERSAMPLE = 16  # fine time grid for depth output: dt_f = 1 / (16 f_band)
ALIAS_LEVEL = 1e-3  # warn when the wavelet spectrum at the lattice's aliasing onset exceeds this
PAD_WAVELENGTHS = 3.0  # default lateral pad, dominant wavelengths v / f_peak (edge leakage, methods.md)
TAIL_WAVELENGTHS = 2.0  # default time pad: aperture-edge tails out to this many wavelengths laterally


# ------------------------------------------------------------------------------------------ settings
@dataclass(frozen=True)
class Illumination:
    """Settings of method "psf".

    ``max_dip`` (degrees, default 45): largest reflector dip imaged with full amplitude; a number or a
    function of the dip azimuth (degrees clockwise from north of the direction in which the reflector
    deepens) returning degrees. ``taper`` (degrees, default 5): cosine taper above ``max_dip``
    (``A = 0.5 (1 + cos(pi (phi - max_dip) / taper))``), 0 beyond. ``function``: instead of the cone, a
    user function ``A(dip_deg, azimuth_deg)`` (numpy arrays in, array out; must vanish below 89 deg).
    ``velocity`` (m/s): the reference velocity mapping lateral wavenumbers to dips; default the
    thickness-weighted average ``2 dz / dt`` over the grid of the first batch element, fixed for all
    batch elements (one migration velocity for base and monitors). ``dip_correction`` (default True):
    the 1/cos(phi) that makes a dipping reflector image with its own coefficient (False: the image of
    the vertical-difference reflectivity, peak r cos(phi)). ``lateral_pad`` (m): default three dominant
    wavelengths ``3 v / f_peak``. ``time_pad`` (s): extra time added to each side of the period; default
    ``2 x 2 tan(phi_lim) / f_peak``, the two-way time the aperture-edge tails of the PSF take to reach two
    wavelengths laterally (``phi_lim`` = max_dip + taper). ``precision``: ``"double"`` (complex128, default) or ``"single"`` (complex64 spectra
    and FFTs). ``memory_gb``: budget for the spectra of one pass (all stacks at once if they fit,
    else one stack per pass)."""

    max_dip: float | Callable = 45.0
    taper: float = 5.0
    velocity: float | None = None
    dip_correction: bool = True
    function: Callable | None = None
    lateral_pad: float | None = None
    time_pad: float | None = None
    precision: str = "double"
    memory_gb: float = 4.0

    def __post_init__(self):
        if not self.taper >= 0:
            raise ValueError("taper must be >= 0 degrees")
        if self.velocity is not None and not self.velocity > 0:
            raise ValueError("velocity must be > 0 m/s")
        if self.precision not in ("double", "single"):
            raise ValueError("precision: 'double' or 'single'")
        if self.lateral_pad is not None and not self.lateral_pad >= 0:
            raise ValueError("lateral_pad must be >= 0 m")
        if self.time_pad is not None and not self.time_pad >= 0:
            raise ValueError("time_pad must be >= 0 s")
        if self.function is None:
            md = self.max_dips(np.arange(0.0, 360.0, 0.5))
            if not np.all(np.isfinite(md)) or md.min() <= 0 or md.max() + self.taper >= 89.0:
                raise ValueError("need 0 < max_dip and max_dip + taper < 89 degrees")

    @property
    def azimuthal(self) -> bool:
        return self.function is not None or callable(self.max_dip)

    def max_dips(self, azimuth_deg) -> np.ndarray:
        az = np.asarray(azimuth_deg, dtype=np.float64)
        if callable(self.max_dip):
            return np.broadcast_to(np.asarray(self.max_dip(az), dtype=np.float64), az.shape).copy()
        return np.full(az.shape, float(self.max_dip))

    def amplitude(self, dip_deg, azimuth_deg) -> np.ndarray:
        """A(dip, azimuth) (degrees; azimuth of the dip direction, clockwise from north)."""
        dip = np.asarray(dip_deg, dtype=np.float64)
        az = np.asarray(azimuth_deg, dtype=np.float64)
        if self.function is not None:
            return np.broadcast_to(np.asarray(self.function(dip, az), dtype=np.float64),
                                   np.broadcast_shapes(dip.shape, az.shape)).copy()
        md = self.max_dips(az)
        if self.taper == 0:
            return np.where(dip <= md, 1.0, 0.0)
        return np.where(dip <= md, 1.0, np.where(dip >= md + self.taper, 0.0,
                                                 0.5 * (1.0 + np.cos(np.pi * (dip - md) / self.taper))))

    def dip_limit(self) -> float:
        """Largest dip (degrees) with A > 0 at any azimuth."""
        if self.function is None:
            return float(self.max_dips(np.arange(0.0, 360.0, 0.5)).max() + self.taper)
        dip = np.arange(0.0, 89.95, 0.05)
        az = np.arange(0.0, 360.0, 2.5)
        a = self.amplitude(dip[:, None], az[None, :])
        if not np.all(np.isfinite(a)):
            raise ValueError("illumination function returned non-finite values")
        on = np.nonzero(np.abs(a).max(axis=1) > 0)[0]
        if not on.size:
            raise ValueError("illumination function is 0 at every dip")
        lim = float(dip[on[-1]]) + 0.05
        if lim >= 89.0:
            raise ValueError("illumination function must vanish below 89 degrees dip (the stretched wavelet "
                             "1/cos(dip) and the period grow without bound)")
        return lim


# ------------------------------------------------------------------------------------------ spectrum
class Spectrum:
    """``W(f)`` of a wavelet's table function on a dense grid, read by 4-point cubic Lagrange.

    Exact at the grid points (FFT of the zero-padded table times the ``sinc^2`` of the linear
    interpolation and the phase of the table origin); grid step ``df <= 1 / (256 max|t|)`` over the
    support, so the cubic reading is accurate to ~1e-8 of the peak. Zero above ``f_max``, the frequency
    beyond which ``|W|`` stays below ``cut`` of its peak."""

    def __init__(self, wavelet: Wavelet, cut: float = CUT):
        tab = wavelet.w
        v = tab.values[:-1]
        dt = tab.dt
        span = max(abs(tab.lo), abs(tab.hi), dt)
        n = 1 << int(math.ceil(math.log2(max(4 * v.size, 256.0 * span / dt, 1024))))
        X = np.fft.rfft(v, n)
        f = np.arange(X.size) / (n * dt)
        W = dt * X * np.exp(-2j * np.pi * f * tab.t0) * np.sinc(f * dt) ** 2
        a = np.abs(W)
        peak = float(a.max())
        above = np.nonzero(a >= cut * peak)[0]
        m_hi = min(int(above[-1]) + 1, X.size - 4)
        self.df = 1.0 / (n * dt)
        self.f_max = float(f[m_hi])
        self.f_peak = float(f[int(np.argmax(a))])
        self.peak = peak
        tabv = np.zeros(m_hi + 5, dtype=np.complex128)  # [W(-df), W(0), ..., W(m_hi df), 0, 0, 0]
        tabv[1:m_hi + 2] = W[:m_hi + 1]
        tabv[0] = np.conj(W[1])
        self.table = tabv
        self.name = wavelet.name
        self._abs = a[:m_hi + 1]
        self.f_1e3 = float(f[int(np.nonzero(a >= ALIAS_LEVEL * peak)[0][-1])])  # band top at the warning level

    def level(self, f) -> float:
        """|W(f)| / max|W| (0 beyond f_max)."""
        f = float(f)
        if f >= self.f_max:
            return 0.0
        return float(np.abs(self(np.array([f])))[0] / self.peak)

    def __call__(self, f) -> np.ndarray:
        """W at frequencies f >= 0 (cubic; 0 beyond the table) - the arithmetic of the kernel."""
        f = np.asarray(f, dtype=np.float64)
        x = f * (1.0 / self.df) + 1.0
        return _cubic(self.table, x)


def _cubic(tab: np.ndarray, x: np.ndarray) -> np.ndarray:
    """4-point Lagrange interpolation of ``tab`` at fractional indices ``x >= 1`` (0 where the stencil
    leaves the table)."""
    n = tab.shape[0]
    m = np.floor(x).astype(np.int64)
    ok = (m >= 1) & (m + 2 < n)
    m = np.where(ok, m, 1)
    u = x - m
    um1, up1, um2 = u - 1.0, u + 1.0, u - 2.0
    c0 = -u * um1 * um2 * (1.0 / 6.0)
    c1 = up1 * um1 * um2 * 0.5
    c2 = -up1 * u * um2 * 0.5
    c3 = up1 * u * um1 * (1.0 / 6.0)
    out = c0 * tab[m - 1] + c1 * tab[m] + c2 * tab[m + 1] + c3 * tab[m + 2]
    return np.where(ok, out, 0.0)


# ------------------------------------------------------------------------------------------ lattice
class PaddedLattice:
    """The padded lattice and its wavenumbers; dip-azimuth plane and cone limits per wavenumber."""

    def __init__(self, geom, pad_m: float, ill: Illumination):
        nx, ny = geom.shape
        self.nx, self.ny = nx, ny
        if (nx > 1 and geom.dx is None) or (ny > 1 and geom.dy is None):
            raise ValueError("method 'psf' needs the lattice spacing dx, dy in metres (TraceGeometry ... dx=, dy=)")
        self.dx = float(geom.dx) if geom.dx is not None else 1.0
        self.dy = float(geom.dy) if geom.dy is not None else 1.0
        px = int(math.ceil(pad_m / self.dx)) if nx > 1 else 0
        py = int(math.ceil(pad_m / self.dy)) if ny > 1 else 0
        self.npx = sfft.next_fast_len(nx + 2 * px) if nx > 1 else 1
        self.npy = sfft.next_fast_len(ny + 2 * py) if ny > 1 else 1
        self.x0 = (self.npx - nx) // 2
        self.y0 = (self.npy - ny) // 2
        self.pad_m = pad_m
        kx = TWO_PI * np.fft.fftfreq(self.npx, self.dx)
        ky = TWO_PI * np.fft.fftfreq(self.npy, self.dy)
        self.kh = np.sqrt(kx[:, None] ** 2 + ky[None, :] ** 2)
        # geographic unit vectors (east, north) of the lattice axes: x from the azimuth, y from the trace
        # positions when there is more than one column, else right-handed (90 deg anticlockwise from x)
        az = math.radians(geom.azimuth if geom.azimuth is not None else 90.0)
        ei = np.array([math.sin(az), math.cos(az)])
        ej = np.array([-ei[1], ei[0]])
        if ny > 1 and geom.x is not None:
            d = np.array([np.nanmean(np.diff(geom.x, axis=1)), np.nanmean(np.diff(geom.y, axis=1))])
            if np.all(np.isfinite(d)) and np.hypot(*d) > 0:
                ej = d / np.hypot(*d)  # direction of increasing j from the data (left-handed lattices too)
        self.ei, self.ej = ei, ej
        self.azimuth_dir = None
        if ill.azimuthal:
            ge = kx[:, None] * ei[0] + ky[None, :] * ej[0]
            gn = kx[:, None] * ei[1] + ky[None, :] * ej[1]
            # f > 0: the reflector deepens opposite to (kx, ky) (design.md 7.2; methods.md)
            self.azimuth_dir = np.degrees(np.arctan2(-ge, -gn)) % 360.0
        self.cone = None
        if ill.function is None:
            md = ill.max_dips(self.azimuth_dir) if ill.azimuthal else np.full(self.kh.shape, float(ill.max_dip))
            lo = np.radians(md)
            hi = np.radians(md + ill.taper)
            inv = np.full(md.shape, math.pi / math.radians(ill.taper)) if ill.taper > 0 else np.zeros(md.shape)
            self.cone = (np.tan(lo), np.tan(hi), lo, inv)

    @property
    def shape(self):
        return self.npx, self.npy

    def pad(self, src: np.ndarray, out: np.ndarray) -> np.ndarray:
        """``src`` (..., nx, ny) into ``out`` (..., npx, npy): the edge traces replicated over the inner
        half of each pad, then cross-faded (cosine) to the opposite edge's traces over the outer half, so
        the periodic FFT sees no step where the two pads meet (a step there would leak its image into
        both lattice edges: 5e-3 of the peak with plain replication, methods.md)."""
        x0, y0, nx, ny = self.x0, self.y0, self.nx, self.ny
        out[..., x0:x0 + nx, y0:y0 + ny] = src
        if self.npx > nx:
            b = self._fade(self.npx, nx)
            hi, lo = src[..., -1:, :], src[..., :1, :]
            right = (1.0 - b[:self.npx - x0 - nx, None]) * hi + b[:self.npx - x0 - nx, None] * lo
            left = (1.0 - b[self.npx - x0 - nx:, None]) * hi + b[self.npx - x0 - nx:, None] * lo
            out[..., x0 + nx:, y0:y0 + ny] = right
            out[..., :x0, y0:y0 + ny] = left
        if self.npy > ny:
            b = self._fade(self.npy, ny)
            hi, lo = out[..., :, y0 + ny - 1:y0 + ny], out[..., :, y0:y0 + 1]
            n_r = self.npy - y0 - ny
            out[..., :, y0 + ny:] = (1.0 - b[None, :n_r]) * hi + b[None, :n_r] * lo
            out[..., :, :y0] = (1.0 - b[None, n_r:]) * hi + b[None, n_r:] * lo
        return out

    @staticmethod
    def _fade(n_pad_total: int, n: int) -> np.ndarray:
        """Weight of the opposite (first) edge along the pad, from the last lattice trace going forward
        and wrapping: 0 over the first quarter, cosine to 1 over the middle half, 1 over the last quarter."""
        L = n_pad_total - n
        u = (np.arange(L) + 0.5) / L
        return np.where(u <= 0.25, 0.0, np.where(u >= 0.75, 1.0, 0.5 - 0.5 * np.cos(np.pi * (u - 0.25) / 0.5)))

    def crop(self, a: np.ndarray) -> np.ndarray:
        return a[..., self.x0:self.x0 + self.nx, self.y0:self.y0 + self.ny]

    def illumination(self, ill: Illumination, fj: np.ndarray, v: float) -> np.ndarray | None:
        """A per frequency (nb, npx, npy) for a user function; None for the cone (computed in the filter)."""
        if ill.function is None:
            return None
        out = np.empty((fj.size,) + self.kh.shape)
        az = self.azimuth_dir
        for b, f in enumerate(fj):
            t = _tan_dip(self.kh, f, v)
            dip = np.degrees(np.arctan(t))
            out[b] = np.where(np.isfinite(t), ill.amplitude(dip, az), 0.0)
        return out


def _tan_dip(kh: np.ndarray, f: float, v: float) -> np.ndarray:
    if f > 0:
        return (v * kh) / (FOUR_PI * f)
    return np.where(kh == 0.0, 0.0, np.inf)


# ------------------------------------------------------------------------------------------ numpy reference
def dtft_numpy(tk, Rr, Ri, t_o, df, s_lo, s_hi, J1, rows, out, sub: int = 256):
    """``out[q, j, rows[i]] = sum_k conj(R[i, q, k]) exp(-i 2 pi j df (tk[i, k] - t_o))`` over the
    interfaces with ``s_lo <= tk <= s_hi``; the zero-frequency bin keeps only the real parts."""
    n, ns, ni = Rr.shape
    f = df * np.arange(J1)
    for c in range(0, n, sub):
        sl = slice(c, min(c + sub, n))
        t = tk[sl]
        keep = (t >= s_lo) & (t <= s_hi)
        r = np.where(keep[:, None, :], Rr[sl], 0.0)
        ph = (-TWO_PI) * (t - t_o)[:, :, None] * f[None, None, :]
        er, ei = np.cos(ph), np.sin(ph)
        re = np.matmul(r, er)
        im = np.matmul(r, ei)
        if Ri is not None:
            ri = np.where(keep[:, None, :], Ri[sl], 0.0)
            re += np.matmul(ri, ei)
            im -= np.matmul(ri, er)
        im[:, :, 0] = 0.0
        out[:, :, rows[sl]] = np.transpose(re + 1j * im, (1, 2, 0))


def filter_numpy(F, kh, fj, cq, v, wtab, inv_dfw, dipcorr, cone, A, out):
    """``out[b] = sum_q H_q(k, f_b) F[q, b]`` (the arithmetic of ``_numba.psf_filter``)."""
    nq, nb = F.shape[:2]
    nW = wtab.shape[0]
    for b in range(nb):
        f = float(fj[b])
        t = _tan_dip(kh, f, v)
        if A is not None:
            a = A[b]
        else:
            tlo, thi, phi0, inv = cone
            with np.errstate(invalid="ignore"):
                a = np.where(t <= tlo, 1.0, np.where(t >= thi, 0.0, 0.5 * (1.0 + np.cos((np.arctan(t) - phi0) * inv))))
        on = a != 0.0
        acc = np.zeros(kh.shape, dtype=np.complex128)
        ts = t[on]
        cphi = 1.0 / np.sqrt(1.0 + ts * ts)
        ao = a[on]
        for q in range(nq):
            c = cq[q] * cphi
            x = f / c * inv_dfw + 1.0
            W = _cubic(wtab, x)
            h = ao / c
            if not dipcorr:
                h = h * cphi
            z = F[q, b][on]
            hr, hi = W.real * h, W.imag * h
            acc[on] += (hr * z.real - hi * z.imag) + 1j * (hr * z.imag + hi * z.real)
        out[b] = acc


def fold_inverse(Y: np.ndarray, N: int, dtg: float, *, loop: bool = False) -> np.ndarray:
    """Samples ``s(t_o + m dtg)``, m < N, of the trace with continuous spectrum ``Y[:, j]`` at
    ``f_j = j / (N dtg)`` (j < J1; negative frequencies the conjugates): bins beyond N / 2 are folded
    onto their aliases, so the samples are exact values of the band-limited periodic trace."""
    n, J1 = Y.shape
    h = N // 2
    Z = np.zeros((n, h + 1), dtype=np.complex128)
    if J1 <= h and not loop:  # the usual case, the period holds the band: no bin to fold, one block copy (the same values)
        Z[:, 0] = Y[:, 0].real
        Z[:, 1:J1] = Y[:, 1:J1]
        return sfft.irfft(Z, n=N, axis=1, workers=_workers()) * (1.0 / dtg)
    for j in range(J1):
        m = j % N
        y = Y[:, j]
        if m == 0:
            Z[:, 0] += y.real if j == 0 else 2.0 * y.real
        elif 2 * m < N:
            Z[:, m] += y
        elif 2 * m == N:
            Z[:, h] += 2.0 * y.real
        else:
            Z[:, N - m] += np.conj(y)
    return sfft.irfft(Z, n=N, axis=1, workers=_workers()) * (1.0 / dtg)


def cubic_at(s: np.ndarray, t_o: float, dtg: float, tz: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Rows of ``s`` (samples at ``t_o + m dtg``) read at the times ``tz`` (n, nz) by 4-point cubic
    Lagrange interpolation; 0 outside ``[lo, hi]`` (where the trace has no signal)."""
    n, N = s.shape
    x = (tz - t_o) * (1.0 / dtg)
    m = np.floor(x).astype(np.int64)
    u = x - m
    um1, up1, um2 = u - 1.0, u + 1.0, u - 2.0
    w = (-u * um1 * um2 * (1.0 / 6.0), up1 * um1 * um2 * 0.5, -up1 * u * um2 * 0.5, up1 * u * um1 * (1.0 / 6.0))
    rows = np.arange(n)[:, None]
    out = np.zeros(tz.shape)
    for d, c in zip((-1, 0, 1, 2), w):
        out += c * s[rows, np.clip(m + d, 0, N - 1)]
    return np.where((tz >= lo) & (tz <= hi), out, 0.0)


def _workers() -> int:
    """scipy.fft workers: ``NUMBA_NUM_THREADS`` when set, else every core (``_threads.n_threads``)."""
    return n_threads()


# ------------------------------------------------------------------------------------------ the run
@dataclass
class Prepass:
    """What the pre-pass over every element's layer stacks found (synth.py)."""

    t_min: float  # earliest grid-top time of a valid trace
    t_max: float  # latest grid-base time
    v_ref: float | None  # 2 sum dz / sum dt over the grid of the first element
    post: bool  # any interface may be post-critical at the largest stack angle


def run(earth, plans, wavs, ill: Illumination, pre: Prepass, *, reflectivity, zoe, kern, domain, start, step, ns,
        td_reference, time_reference, timeshift, polarity, dtype, batch_callback, skip_unchanged, chunk, order,
        rep, warn, need_base):
    """Method "psf" for every batch element (called by ``synthesize`` after its checks; see the module
    docstring). Returns ``(data, timeshift, timeshift_base)``."""
    geom = earth.geom
    nx, ny = geom.shape
    ntr, nst = earth.ntr, len(plans)
    cdt = np.complex128 if ill.precision == "double" else np.complex64
    tim = {"layers_s": 0.0, "reflectivity_s": 0.0, "psf_dtft_s": 0.0, "psf_fft_s": 0.0, "psf_filter_s": 0.0,
           "psf_inverse_s": 0.0}
    t_all = time.perf_counter()
    # ---------------------------------------------------------------- reference velocity, spectra, lattice
    v = float(ill.velocity) if ill.velocity is not None else pre.v_ref
    if v is None or not v > 0:
        raise ValueError("cannot derive the PSF reference velocity (no thickness in the first element): give "
                         "Illumination(velocity=...)")
    spectra = {}
    for w in wavs:
        if id(w) not in spectra:
            spectra[id(w)] = Spectrum(w)
    specs = [spectra[id(w)] for w in wavs]
    f_dom = min(s.f_peak for s in specs)
    pad_m = float(ill.lateral_pad) if ill.lateral_pad is not None else PAD_WAVELENGTHS * v / f_dom
    lat = PaddedLattice(geom, pad_m, ill)
    phi_lim = ill.dip_limit()
    cmax = [float(np.max(p.cq)) for p in plans]
    cmin = min(float(np.min(p.cq)) for p in plans) * math.cos(math.radians(phi_lim))
    # ---------------------------------------------------------------- time grid
    lo_w = min(w.w.lo for w in wavs)
    hi_w = max(w.w.hi for w in wavs)
    if pre.post:
        lo_w = min(lo_w, min(w.h.lo for w in wavs))
        hi_w = max(hi_w, max(w.h.hi for w in wavs))
    tpad = float(ill.time_pad) if ill.time_pad is not None else TAIL_WAVELENGTHS * 2.0 * math.tan(math.radians(phi_lim)) / f_dom
    lo_e = lo_w / cmin - tpad
    hi_e = hi_w / cmin + tpad
    f_band = max(c * s.f_max for c, s in zip(cmax, specs))
    if domain == "time":
        dtg = step
        t_end = start + (ns - 1) * step
        # reflectors that can reach the window: [start - hi_e, t_end - lo_e]; their signal spans
        # U = [start - hi_e + lo_e, t_end - lo_e + hi_e], and no replica U + m T (m != 0) meets the window
        # when T > (t_end - start) + (hi_e - lo_e) (replicas may overlap U outside the window: never read).
        # The grid depends on the window only, so an element gives the same bits alone or in a batch.
        s_lo = start - hi_e
        s_hi = t_end - lo_e
        a, b = start, t_end
        N = sfft.next_fast_len(int(math.ceil((t_end - start + hi_e - lo_e) / dtg)) + 2)
        m0 = (N - ns) // 2
        t_o = start - m0 * dtg
    else:
        dtg = 1.0 / (DEPTH_OVERSAMPLE * f_band)
        s_lo, s_hi = pre.t_min, pre.t_max
        a, b = s_lo + lo_e, s_hi + hi_e
        t_o = a - 2 * dtg
        N = sfft.next_fast_len(int(math.ceil((b - a) / dtg)) + 6)
        m0 = 0
    T = N * dtg
    df = 1.0 / T
    J1 = int(math.floor(f_band * T)) + 1
    # ---------------------------------------------------------------- lattice sampling check
    smax = math.sin(math.radians(phi_lim))
    knyq = math.pi / max(lat.dx if nx > 1 else 0.0, lat.dy if ny > 1 else 0.0, 1e-300)
    worst = None
    for c, s in zip(cmax, specs):
        k_top = FOUR_PI * c * s.f_max * smax / v
        f_alias = v * knyq / (FOUR_PI * c * smax)  # wavelet frequency where the steepest dip reaches Nyquist
        lev = s.level(f_alias)
        rec = {"wavelet": s.name, "k_h_max_at_band_top": k_top, "k_nyquist": knyq, "f_alias_hz": f_alias,
               "spectrum_at_f_alias_rel": lev,
               "dx_needed_m": v / (4.0 * c * s.f_max * smax),  # the whole band (to 1e-5 of the peak)
               "dx_needed_for_warning_level_m": v / (4.0 * c * s.f_1e3 * smax)}  # no aliasing above 1e-3 of the peak
        if worst is None or lev > worst["spectrum_at_f_alias_rel"]:
            worst = rec
    if nx == 1 and ny == 1:
        worst["spectrum_at_f_alias_rel"] = 0.0
    # ---------------------------------------------------------------- memory plan: passes of stacks
    nsets = [1 if p.average else len(p.theta) for p in plans]
    item = np.dtype(cdt).itemsize
    per_set = J1 * ntr * item
    budget = float(ill.memory_gb) * 1024 ** 3
    groups = [list(range(nst))] if sum(nsets) * per_set <= budget else [[s] for s in range(nst)]
    peak_sets = max(sum(nsets[s] for s in g) for g in groups)
    nb = max(1, min(J1, int(256 * 1024 ** 2 // max(1, (max(nsets) + 1) * lat.npx * lat.npy * 16))))
    rep["psf"] = {
        "velocity_m_s": v, "velocity_source": "given" if ill.velocity is not None else
        "thickness-weighted 2 dz / dt over the grid of the first batch element",
        "max_dip_deg": "function of azimuth" if callable(ill.max_dip) else ill.max_dip,
        "taper_deg": ill.taper, "user_function": ill.function is not None, "dip_limit_deg": phi_lim,
        "dip_correction": ill.dip_correction, "angle_stretch": not all(p.average for p in plans),
        "lateral_pad_m": pad_m, "time_pad_s": tpad, "lattice": [nx, ny], "padded_lattice": [lat.npx, lat.npy],
        "dx_m": lat.dx if nx > 1 else None, "dy_m": lat.dy if ny > 1 else None,
        "lattice_axes_east_north": [lat.ei.tolist(), lat.ej.tolist()],
        "period_s": T, "time_step_s": dtg, "n_time": N, "n_freq": J1, "f_band_hz": f_band,
        "wavelet_f_max_hz": [s.f_max for s in specs], "spectrum_cut_rel": CUT,
        "reflector_time_range_s": [s_lo, s_hi], "hilbert_support_in_period": bool(pre.post),
        "precision": ill.precision, "passes": len(groups), "freq_block": nb,
        "spectra_bytes_per_pass": peak_sets * per_set, "lateral_sampling": worst,
        "memory_gb_for_one_pass": round(sum(nsets) * per_set / 1024 ** 3, 2),
    }
    if len(groups) > 1:
        A_note = (f"psf: spectra in {len(groups)} passes (one per stack; memory_gb={ill.memory_gb:g}); one pass needs "
                  f"memory_gb >= {sum(nsets) * per_set / 1024 ** 3:.1f} and shares the layer stacks and DTFT "
                  "exponentials of all stacks (1.4-1.8x faster at 1e5 traces x 150 layers, 1.7x at 1e6; "
                  "docs/seismic/performance.md)")
        rep["assumed"].append(A_note)
    A_ = rep["assumed"]
    A_.append(f"psf: stationary resolution function, constant reference velocity {v:.1f} m/s for the dip <-> lateral "
              "wavenumber mapping, Born / primaries only, vertical-time reflectivity of vertically adjacent cells")
    A_.append(f"psf: lattice padded by {pad_m:.0f} m with replicated edge traces")
    if worst["spectrum_at_f_alias_rel"] > ALIAS_LEVEL:
        warn(f"psf: the lattice ({lat.dx:g} x {lat.dy:g} m) aliases dips near {phi_lim:g} deg above {worst['f_alias_hz']:.0f} Hz, "
             f"where the wavelet spectrum is still {worst['spectrum_at_f_alias_rel']:.1e} of its peak: refine laterally "
             f"(a finer Lattice, or refine=(rx, ry)) to dx <= {worst['dx_needed_for_warning_level_m']:.1f} m "
             f"({worst['dx_needed_m']:.1f} m for the whole band to 1e-5) "
             f"(or reduce max_dip)", 1)
    if geom.report.get("refine") is not None:
        A_.append("psf: corner-point trace positions taken as a regular lattice (median spacing); a Lattice "
                  "(TraceGeometry.from_zcorn / from_xtgeo(lattice=...)) is regular by construction")

    # ---------------------------------------------------------------- kernels
    k_dtft = kern["psf_dtft"] if kern is not None else None
    k_filt = kern["psf_filter"] if kern is not None else None

    def dtft(tk, Rr, Ri, rows, out):
        if k_dtft is not None:
            has = Ri is not None
            k_dtft(np.ascontiguousarray(tk), np.ascontiguousarray(Rr), np.ascontiguousarray(Ri if has else Rr), has,
                   float(t_o), float(df), float(s_lo), float(s_hi), int(J1), rows, out)
        else:
            dtft_numpy(tk, Rr, Ri, t_o, df, s_lo, s_hi, J1, rows, out)

    def filt(F, fj, cq, spec, A, out):
        if k_filt is not None:
            cone = lat.cone if lat.cone is not None else (np.zeros((1, 1)),) * 4
            k_filt(F, lat.kh, fj, cq, float(v), spec.table, 1.0 / spec.df, bool(ill.dip_correction),
                   cone[0], cone[1], cone[2], cone[3], A if A is not None else np.zeros((1, 1, 1)), A is not None, out)
        else:
            filter_numpy(F, lat.kh, fj, cq, v, spec.table, 1.0 / spec.df, ill.dip_correction, lat.cone, A, out)

    # ---------------------------------------------------------------- elements
    data = None
    if batch_callback is None:
        data = np.zeros(earth.batch_shape + (nst, nx, ny, ns), dtype=dtype)
    tsh = tsb = None
    if timeshift and batch_callback is None:
        tsh = np.zeros(earth.batch_shape + (nx, ny, ns), dtype=dtype)
        tsb = np.zeros(earth.batch_shape + (nx, ny), dtype=np.float64)
    counts = rep["counts"]
    counts.update({"filled_cells": 0, "thin_cells_merged": 0, "empty_traces": 0, "outside_traces": 0,
                   "traces_computed": 0, "traces_copied": 0, "elements_copied": 0, "postcritical_pairs": [0] * nst,
                   "near_critical_pairs": [0] * nst})
    base_idx = None
    base: dict = {}
    prev_cube = prev_shift = prev_shift_base = None
    fj_all = df * np.arange(J1)
    inv_chunk = max(64, min(chunk, int(64 * 1024 ** 2 // (8 * N))))
    for idx, prev, bidx in order:
        if need_base and bidx != base_idx:
            base_idx, base = bidx, {}
        cube = data[idx].reshape(nst, ntr, ns) if data is not None else np.empty((nst, ntr, ns), dtype=dtype)
        shift = tsh[idx].reshape(ntr, ns) if tsh is not None else (np.empty((ntr, ns), dtype=dtype) if timeshift else None)
        shift_base = tsb[idx].reshape(ntr) if tsb is not None else (np.empty(ntr) if timeshift else None)
        same = (prev is not None and skip_unchanged and prev_cube is not None
                and not earth.changed_traces(idx, prev).any())
        if same:  # a lateral filter mixes traces: only a wholly unchanged element is copied
            cube[...] = prev_cube
            if timeshift:
                shift[...] = prev_shift
                shift_base[...] = prev_shift_base
            counts["traces_copied"] += ntr
            counts["elements_copied"] += 1
        else:
            counts["traces_computed"] += ntr
            is_base = need_base and idx == bidx
            if is_base:
                base = {"t": np.zeros((ntr, earth.nk + 1)), "z": np.zeros((ntr, earth.nk + 1)),
                        "vp": np.ones((ntr, earth.nk + 2)), "v_above": np.ones(ntr), "valid": np.zeros(ntr, bool)}
            for g, group in enumerate(groups):
                sets = [(s, q) for s in group for q in range(nsets[s])]
                first = {s: sets.index((s, 0)) for s in group}
                D = np.empty((len(sets), J1, ntr), dtype=cdt)
                for tr in _chunks(ntr, chunk):
                    t0 = time.perf_counter()
                    lay = earth.layers(idx, tr)
                    rows = np.arange(ntr)[tr]
                    if g == 0:
                        counts["filled_cells"] += lay.filled
                        counts["thin_cells_merged"] += lay.thin
                        counts["empty_traces"] += int((~lay.valid).sum())
                        counts["outside_traces"] += lay.outside
                        if is_base:
                            for key in base:
                                base[key][tr] = getattr(lay, key)
                        if timeshift:
                            shift[tr] = shift_on_axis(base["t"][tr], lay.t, earth.t_datum, start, step, ns)
                            shift_base[tr] = lay.t[:, -1] - base["t"][tr, -1]
                    if need_base and not base:
                        raise RuntimeError("base element not computed first")
                    tk = lay.t if time_reference == "own" else base["t"][tr]
                    t1 = time.perf_counter()
                    rr, ri = [], []
                    anyi = False
                    for s in group:
                        p = plans[s]
                        info = {}
                        Rr, Ri, npost = interface_reflectivity(lay.vp, lay.vs, lay.rho, p.theta, p.weights,
                                                               reflectivity, p.average, kernel=zoe, span=p.span,
                                                               info=info)
                        counts["postcritical_pairs"][s] += npost
                        counts["near_critical_pairs"][s] += info.get("near", 0)
                        rr.append(Rr)
                        ri.append(Ri)
                        anyi |= Ri is not None
                    Rr = np.concatenate(rr, axis=1) if len(rr) > 1 else rr[0]
                    Ri = None
                    if anyi:
                        Ri = np.concatenate([x if x is not None else np.zeros_like(y) for x, y in zip(ri, rr)], axis=1)
                    if anyi and not pre.post:
                        raise RuntimeError("post-critical coefficient not foreseen by the pre-pass")
                    t2 = time.perf_counter()
                    dtft(np.asarray(tk, dtype=np.float64), Rr, Ri, rows, D)
                    t3 = time.perf_counter()
                    tim["layers_s"] += t1 - t0
                    tim["reflectivity_s"] += t2 - t1
                    tim["psf_dtft_s"] += t3 - t2
                # lateral filtering per stack, frequency blocks
                for s in group:
                    qs = [i for i, (ss, _) in enumerate(sets) if ss == s]
                    p = plans[s]
                    spec = specs[s]
                    cq = np.ascontiguousarray(p.cq, dtype=np.float64)
                    nq = len(qs)
                    for j0 in range(0, J1, nb):
                        j1 = min(J1, j0 + nb)
                        m = j1 - j0
                        t0 = time.perf_counter()
                        buf = np.empty((nq, m, lat.npx, lat.npy), dtype=cdt)
                        for i, qi in enumerate(qs):
                            lat.pad(D[qi, j0:j1].reshape(m, nx, ny), buf[i])
                        F = sfft.fft2(buf, axes=(-2, -1), workers=_workers(), overwrite_x=True)
                        t1 = time.perf_counter()
                        fj = fj_all[j0:j1]
                        A = lat.illumination(ill, fj, v)
                        out = np.empty((m, lat.npx, lat.npy), dtype=cdt)
                        filt(F, fj, cq, spec, A, out)
                        t2 = time.perf_counter()
                        img = sfft.ifft2(out, axes=(-2, -1), workers=_workers(), overwrite_x=True)
                        D[first[s], j0:j1].reshape(m, nx, ny)[...] = lat.crop(img)
                        tim["psf_fft_s"] += (t1 - t0) + (time.perf_counter() - t2)
                        tim["psf_filter_s"] += t2 - t1
                    # inverse along time
                    t0 = time.perf_counter()
                    Y = D[first[s]]
                    for tr in _chunks(ntr, inv_chunk):
                        sig = fold_inverse(Y[:, tr].T, N, dtg)  # a view: fold_inverse copies into its own array
                        if domain == "time":
                            cube[s, tr] = sig[:, m0:m0 + ns] * polarity
                        else:
                            if td_reference == "own":
                                rel = earth.layers(idx, tr)
                            else:
                                rel = Layers(base["t"][tr], base["z"][tr], base["vp"][tr], base["vp"][tr],
                                             base["vp"][tr], base["v_above"][tr], base["valid"][tr], 0, 0)
                            tz = times_at_depths(rel, start, step, ns)
                            cube[s, tr] = cubic_at(sig, t_o, dtg, tz, a, b) * polarity
                    tim["psf_inverse_s"] += time.perf_counter() - t0
                # release the pass's spectra and blocks before the next pass / element allocates its own
                # (a view such as Y keeps the whole D alive: twice the spectra at the peak otherwise)
                D = Y = buf = F = out = img = sig = None
        out_c = cube.reshape(nst, nx, ny, ns)
        if batch_callback is not None:
            if timeshift:
                batch_callback(idx, out_c, shift.reshape(nx, ny, ns), shift_base.reshape(nx, ny))
            else:
                batch_callback(idx, out_c)
        prev_cube, prev_shift, prev_shift_base = cube, shift, shift_base
    tim["psf_total_s"] = time.perf_counter() - t_all
    rep["timings"].update({k: round(val, 3) for k, val in tim.items()})
    return data, tsh, tsb


def _chunks(n: int, size: int):
    for s in range(0, n, size):
        yield slice(s, min(s + size, n))
