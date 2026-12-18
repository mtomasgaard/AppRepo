"""Wavelets as continuous functions of time, with their Hilbert transform and spectrum.

A :class:`Wavelet` is evaluated at arbitrary times (the 1D engine needs ``w(t_n - t_k)`` at the
exact reflector delays), so it is held as two tables on a fine lattice (default step
``DT_TAB`` = 0.01 ms): ``w`` and ``H[w]``, each over its own support, read by linear
interpolation and zero outside. Analytic wavelets (Ricker, Ormsby) fill the tables from their
closed forms, including the closed-form Hilbert transforms (Ricker through Dawson's integral);
sampled wavelets by band-limited (FFT zero-padding) interpolation of the samples.

Conventions (``docs/seismic/design.md`` section 2):

* ``H`` is the standard Hilbert transform, ``H[cos] = sin``; in numpy's Fourier convention its
  spectrum is ``-i sgn(f) W(f)``.
* ``spectrum(f) = int w(t) exp(-i 2 pi f t) dt`` (numpy's sign), of the function the engine
  actually evaluates (the piecewise-linear table function), so the 1D and PSF methods use the
  same wavelet.
* A support is cut where ``|w| < cut * max|w|`` over the whole rest of the tail (default
  ``cut`` 1e-5); the ``H`` table has its own support (the Hilbert transform of a compact wavelet
  decays only algebraically: ~1/t^3 for a Ricker, so its table is longer; it is read only for
  complex, post-critical reflection coefficients).

Table error (linear interpolation): ``h^2 / 8 max|w''|`` = 6.7e-7 of the peak for a 30 Hz Ricker
at 0.01 ms (``tests/test_seismic_wavelets.py`` measures it for 10-60 Hz).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
from scipy import special

DT_TAB = 1e-5  # s: table step (0.01 ms)
CUT = 1e-5  # support cut, relative to the peak
_T_MAX = 20.0  # s: largest support searched for analytic tails


def _support(values: np.ndarray, cut: float) -> tuple[int, int]:
    """Index range to keep: from the last sample below ``cut * max|value|`` before the first one at
    or above it, to the first sample below it after the last one at or above it. Everything dropped
    is below the cut, and so is the linear interpolation down to zero outside the kept range."""
    a = np.abs(values)
    peak = a.max() if a.size else 0.0
    if not peak > 0:
        return 0, -1
    above = np.nonzero(a >= cut * peak)[0]
    return max(int(above[0]) - 1, 0), min(int(above[-1]) + 1, a.size - 1)


@dataclass(frozen=True)
class _Table:
    """Values at times ``t0 + i * dt`` for ``i = 0..n-1``; one zero appended for the reader."""

    t0: float
    dt: float
    values: np.ndarray  # (n + 1,) float64, last entry 0

    @property
    def n(self) -> int:
        return self.values.shape[0] - 1

    @cached_property
    def vd(self) -> np.ndarray:
        """(n + 1, 2): value and forward difference ``v[i+1] - v[i]`` side by side (the kernels read
        both from one cache line; ``v[i] + f d[i]`` is bit for bit ``v[i] + f (v[i+1] - v[i])``)."""
        out = np.zeros((self.values.shape[0], 2))
        out[:, 0] = self.values
        out[:-1, 1] = self.values[1:] - self.values[:-1]
        return out

    @property
    def lo(self) -> float:
        return self.t0

    @property
    def hi(self) -> float:
        return self.t0 + (self.n - 1) * self.dt

    def __call__(self, t) -> np.ndarray:
        """Linear interpolation, 0 outside ``[t0, t0 + n dt)`` - the exact arithmetic of the kernels."""
        t = np.asarray(t, dtype=np.float64)
        u = (t - self.t0) * (1.0 / self.dt)
        ok = (u >= 0.0) & (u < self.n)
        i = np.where(ok, u, 0.0).astype(np.int64)
        f = np.where(ok, u, 0.0) - i
        v = self.values
        out = v[i] + f * (v[i + 1] - v[i])
        return np.where(ok, out, 0.0)

    def spectrum(self, f) -> np.ndarray:
        """Spectrum of the piecewise-linear function through the table (exact for it)."""
        f = np.atleast_1d(np.asarray(f, dtype=np.float64))
        t = self.t0 + np.arange(self.n) * self.dt
        v = self.values[:-1]
        out = np.empty(f.shape, dtype=np.complex128)
        for s in range(0, f.size, 64):
            fs = f.ravel()[s:s + 64]
            ph = np.exp(-2j * np.pi * fs[:, None] * t[None, :])
            out.ravel()[s:s + 64] = self.dt * (ph @ v) * np.sinc(fs * self.dt) ** 2
        return out


def _table(t0: float, dt: float, values: np.ndarray) -> _Table:
    v = np.zeros(values.shape[0] + 1)
    v[:-1] = values
    return _Table(float(t0), float(dt), v)


@dataclass(frozen=True)
class Wavelet:
    """A wavelet ``w(t)`` (time zero = the reflector time) with ``H[w](t)`` and ``W(f)``.

    Build with :meth:`ricker`, :meth:`ormsby` or :meth:`from_samples`; modify with
    :meth:`phase`, :meth:`scale`, :meth:`normalise` (each returns a new wavelet). ``notes``
    records what was cut or assumed; the synthesizer copies them into its report.
    """

    w: _Table
    h: _Table
    name: str
    notes: tuple[str, ...] = field(default=())

    # ---------------------------------------------------------------- evaluation
    def __call__(self, t) -> np.ndarray:
        return self.w(t)

    def hilbert(self, t) -> np.ndarray:
        return self.h(t)

    def spectrum(self, f) -> np.ndarray:
        """``W(f) = int w(t) exp(-i 2 pi f t) dt`` of the tabulated function (complex)."""
        return self.w.spectrum(f)

    @property
    def dt_tab(self) -> float:
        return self.w.dt

    @property
    def support(self) -> tuple[float, float]:
        """Times (s) of the first and last nonzero table entry of ``w``."""
        return self.w.lo, self.w.hi

    @property
    def hilbert_support(self) -> tuple[float, float]:
        return self.h.lo, self.h.hi

    @property
    def peak(self) -> float:
        return float(np.abs(self.w.values).max())

    # ---------------------------------------------------------------- constructors
    @classmethod
    def ricker(cls, f_peak: float, *, dt_tab: float = DT_TAB, cut: float = CUT) -> "Wavelet":
        """Ricker: ``(1 - 2 pi^2 f^2 t^2) exp(-pi^2 f^2 t^2)``, peak 1 at t = 0.

        ``H[w](t) = (2x + (2 - 4x^2) F(x)) / sqrt(pi)``, ``x = pi f t``, F Dawson's integral
        (from ``H[exp(-x^2)] = 2 F(x) / sqrt(pi)`` and ``w = -(1/2a) d^2/dt^2 exp(-a t^2)``)."""
        f = float(f_peak)
        if not f > 0:
            raise ValueError("f_peak must be > 0")

        def w(t):
            x2 = (np.pi * f * t) ** 2
            return (1.0 - 2.0 * x2) * np.exp(-x2)

        def h(t):
            x = np.pi * f * t
            return (2.0 * x + (2.0 - 4.0 * x * x) * special.dawsn(x)) / math.sqrt(math.pi)

        return cls._from_analytic(w, h, 2.0 / f, dt_tab, cut, f"ricker({f:g} Hz)")

    @classmethod
    def ormsby(cls, f1: float, f2: float, f3: float, f4: float, *, length: float | None,
               dt_tab: float = DT_TAB, cut: float = CUT) -> "Wavelet":
        """Zero-phase Ormsby wavelet (trapezoidal amplitude spectrum f1-f2-f3-f4), peak 1.

        Its tails decay only as 1/t^2, so ``length`` must be chosen: ``None`` cuts at ``cut`` of
        the peak (exact to that level, but several seconds long and slow to convolve);
        ``length=L`` truncates ``w`` and ``H[w]`` at +-L/2 (the usual practice; the truncated
        tail level is recorded in ``notes``). ``H`` in closed form:
        ``H[sin^2(pi f t) / (pi t^2)] = 2 pi f^2 (x - sin x) / x^2``, ``x = 2 pi f t``."""
        f1, f2, f3, f4 = (float(v) for v in (f1, f2, f3, f4))
        if not (0 <= f1 < f2 <= f3 < f4):
            raise ValueError("need 0 <= f1 < f2 <= f3 < f4")
        peak = math.pi * (f4 + f3 - f2 - f1)

        def p(fr, t):
            out = np.full(t.shape, math.pi * fr * fr)
            s = t != 0
            out[s] = np.sin(np.pi * fr * t[s]) ** 2 / (np.pi * t[s] ** 2)
            return out

        def q(fr, t):
            x = 2.0 * np.pi * fr * t
            out = np.empty(t.shape)
            sm = np.abs(x) < 0.1
            xs = x[~sm]
            out[~sm] = (xs - np.sin(xs)) / xs ** 2
            y = x[sm]
            out[sm] = y / 6 - y ** 3 / 120 + y ** 5 / 5040 - y ** 7 / 362880
            return 2.0 * np.pi * fr * fr * out

        def w(t):
            t = np.asarray(t, dtype=np.float64)
            a = (p(f4, t) - p(f3, t)) / (f4 - f3)
            b = (p(f2, t) - p(f1, t)) / (f2 - f1) if f2 > f1 else 0.0
            return (a - b) / peak

        def h(t):
            t = np.asarray(t, dtype=np.float64)
            a = (q(f4, t) - q(f3, t)) / (f4 - f3)
            b = (q(f2, t) - q(f1, t)) / (f2 - f1) if f2 > f1 else 0.0
            return (a - b) / peak

        name = f"ormsby({f1:g}-{f2:g}-{f3:g}-{f4:g} Hz)"
        if length is None:
            return cls._from_analytic(w, h, 4.0 / max(f4 - f3, 1e-9), dt_tab, cut, name)
        half = 0.5 * float(length)
        i = int(math.floor(half / dt_tab + 1e-9))
        t = np.arange(-i, i + 1) * dt_tab
        tail = np.arange(i + 1, i + 1 + int(round(4.0 / dt_tab))) * dt_tab
        lw = float(np.abs(w(tail)).max())
        lh = float(np.abs(h(tail)).max())
        note = (f"{name} truncated at +-{half * 1e3:g} ms: largest |w| beyond = {lw:.2e}, largest |H[w]| beyond = "
                f"{lh:.2e} of the peak (w and H[w] are a Hilbert pair only to that level)")
        return cls(_table(t[0], dt_tab, w(t)), _table(t[0], dt_tab, h(t)), name + f" length {length:g} s", (note,))

    @classmethod
    def from_samples(cls, samples, dt: float, t0: float, *, dt_tab: float = DT_TAB, cut: float = CUT,
                     pad: int = 16) -> "Wavelet":
        """A sampled wavelet of any phase. ``t0`` = time of the first sample relative to the
        wavelet's time zero (the reflector time), e.g. ``-(n // 2) * dt`` for a centred one.

        The table is the band-limited interpolation of the samples (FFT zero-padding, the
        Nyquist bin split), on ``dt / ceil(dt / dt_tab)``; it reproduces the samples. ``w`` is
        kept over the span of the samples (trimmed where below ``cut``); ``H[w]`` comes from the
        same spectrum, on a period ``pad`` times the wavelet's length, and is cut at ``cut``
        (the reached level is recorded in ``notes``)."""
        s = np.asarray(samples, dtype=np.float64).ravel()
        if s.size < 2 or not np.all(np.isfinite(s)):
            raise ValueError("samples must be >= 2 finite values")
        dt = float(dt)
        up = int(math.ceil(dt / dt_tab - 1e-9))
        n0 = s.size
        npad = max(int(pad) * n0, 256)
        n = n0 + 2 * npad
        n += n % 2
        x = np.zeros(n)
        x[npad:npad + n0] = s
        X = np.fft.rfft(x)
        m = n * up
        Y = np.zeros(m // 2 + 1, dtype=np.complex128)
        Y[: n // 2 + 1] = X
        Y[n // 2] *= 0.5  # split the Nyquist bin (n even): keeps the interpolant real and exact
        y = np.fft.irfft(Y, n=m) * up
        Yh = -1j * Y
        Yh[0] = 0.0
        Yh[n // 2] = 0.0
        yh = np.fft.irfft(Yh, n=m) * up
        step = dt / up
        tt = float(t0) + (np.arange(m) - npad * up) * step  # time of each fine sample
        # w: over the span of the samples, trimmed where below cut
        span = slice(npad * up, (npad + n0 - 1) * up + 1)
        ws, ts = y[span], tt[span]
        a, b = _support(ws, cut)
        notes = []
        if a > 0 or b < ws.size - 1:
            notes.append(f"w trimmed to [{ts[a] * 1e3:.3f}, {ts[b] * 1e3:.3f}] ms where |w| < {cut:g} of the peak")
        wt = _table(ts[a], step, ws[a:b + 1])
        ha, hb = _support(yh, cut)
        notes.append(f"H[w] table [{tt[ha] * 1e3:.2f}, {tt[hb] * 1e3:.2f}] ms (cut {cut:g} of its peak; "
                     f"period {m * step:.3f} s)")
        ht = _table(tt[ha], step, yh[ha:hb + 1])
        return cls(wt, ht, f"samples(n={n0}, dt={dt * 1e3:g} ms)", tuple(notes))

    @classmethod
    def _from_analytic(cls, w, h, t_guess: float, dt_tab: float, cut: float, name: str) -> "Wavelet":
        tables = []
        notes = []
        for fn, label in ((w, "w"), (h, "H[w]")):
            T = t_guess
            while True:
                i = int(math.ceil(T / dt_tab))
                t = np.arange(-i, i + 1) * dt_tab
                v = fn(t)
                a, b = _support(v, cut)
                if (a > 0.05 * v.size and b < 0.95 * v.size) or T >= _T_MAX:
                    break
                T *= 2
            if T >= _T_MAX and (a == 0 or b == v.size - 1):
                notes.append(f"{label} support not closed within +-{_T_MAX:g} s at cut {cut:g}")
            tables.append(_table(t[a], dt_tab, v[a:b + 1]))
        notes.append(f"{name}: w on [{tables[0].lo * 1e3:.2f}, {tables[0].hi * 1e3:.2f}] ms, H[w] on "
                     f"[{tables[1].lo * 1e3:.1f}, {tables[1].hi * 1e3:.1f}] ms (cut {cut:g} of the peak)")
        return cls(tables[0], tables[1], name, tuple(notes))

    # ---------------------------------------------------------------- modifiers
    def phase(self, degrees: float, *, cut: float = CUT) -> "Wavelet":
        """Constant phase rotation: ``cos(phi) w + sin(phi) H[w]`` (and ``H`` rotated alike,
        ``H[H[w]] = -w``). The result lives on the union of the two supports, cut again."""
        phi = math.radians(float(degrees))
        c, s = math.cos(phi), math.sin(phi)
        lo = min(self.w.t0, self.h.t0)
        hi = max(self.w.hi, self.h.hi)
        dt = self.w.dt
        i0 = int(round((lo - self.w.t0) / dt))
        n = int(round((hi - lo) / dt)) + 1
        t = self.w.t0 + (i0 + np.arange(n)) * dt
        wv, hv = self.w(t), self.h(t)
        nw, nh = c * wv + s * hv, c * hv - s * wv
        a, b = _support(nw, cut)
        ha, hb = _support(nh, cut)
        note = f"phase rotated {degrees:g} deg"
        return Wavelet(_table(t[a], dt, nw[a:b + 1]), _table(t[ha], dt, nh[ha:hb + 1]),
                       f"{self.name} phase {degrees:g}", self.notes + (note,))

    def scale(self, a: float) -> "Wavelet":
        a = float(a)
        return Wavelet(_table(self.w.t0, self.w.dt, a * self.w.values[:-1]),
                       _table(self.h.t0, self.h.dt, a * self.h.values[:-1]),
                       f"{self.name} x {a:g}", self.notes)

    def normalise(self, how: str = "peak") -> "Wavelet":
        """``peak``: max|w| = 1; ``rms``: root-mean-square of the table values over the support
        = 1; ``energy``: integral of w^2 dt = 1."""
        v = self.w.values[:-1]
        if how == "peak":
            k = np.abs(v).max()
        elif how == "rms":
            k = math.sqrt(float(np.mean(v * v)))
        elif how == "energy":
            k = math.sqrt(float(np.sum(v * v)) * self.w.dt)
        else:
            raise ValueError("normalise: 'peak', 'rms' or 'energy'")
        out = self.scale(1.0 / k)
        return Wavelet(out.w, out.h, f"{self.name} normalised ({how})", self.notes)


def ricker(f_peak: float, **kw) -> Wavelet:
    return Wavelet.ricker(f_peak, **kw)


def ormsby(f1: float, f2: float, f3: float, f4: float, *, length: float | None, **kw) -> Wavelet:
    return Wavelet.ormsby(f1, f2, f3, f4, length=length, **kw)


def from_samples(samples, dt: float, t0: float, **kw) -> Wavelet:
    return Wavelet.from_samples(samples, dt, t0, **kw)


def ricker_analytic(t, f_peak: float) -> np.ndarray:
    """The closed form (no table), for tests and checks."""
    x2 = (np.pi * f_peak * np.asarray(t, dtype=np.float64)) ** 2
    return (1.0 - 2.0 * x2) * np.exp(-x2)


def ricker_hilbert_analytic(t, f_peak: float) -> np.ndarray:
    x = np.pi * f_peak * np.asarray(t, dtype=np.float64)
    return (2.0 * x + (2.0 - 4.0 * x * x) * special.dawsn(x)) / math.sqrt(math.pi)


def ricker_spectrum_analytic(f, f_peak: float) -> np.ndarray:
    """``W(f) = 2 f^2 / (sqrt(pi) f_p^3) exp(-f^2 / f_p^2)`` (real, zero phase)."""
    f = np.asarray(f, dtype=np.float64)
    return 2.0 * f * f / (math.sqrt(math.pi) * f_peak ** 3) * np.exp(-(f / f_peak) ** 2)
