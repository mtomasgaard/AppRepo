"""Wavelets (design.md 10, item 5): closed forms, table accuracy, Hilbert pairs, sampled wavelets,
phase rotation. Oracles: the analytic Ricker / Ormsby, scipy.signal.hilbert on long fine grids."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import signal

from logatlas.seismic import Wavelet
from logatlas.seismic.wavelets import ricker_analytic, ricker_hilbert_analytic, ricker_spectrum_analytic


@pytest.mark.parametrize("f", [10.0, 20.0, 30.0, 45.0, 60.0])
def test_ricker_table_error_below_1e5_of_peak(f):
    """Linear interpolation in the 0.01 ms table: inside the support the error is h^2/8 max|w''|
    = 7.4e-10 f^2 of the peak (6.7e-7 at 30 Hz, 2.7e-6 at 60 Hz); outside it the wavelet is cut where
    |w| < 1e-5 of the peak. Both stay below 1e-5 (research 0.1 item 3 asks < 3e-5)."""
    w = Wavelet.ricker(f)
    lo, hi = w.support
    t = np.random.default_rng(1).uniform(lo, hi, 200_000)
    inside = np.abs(w(t) - ricker_analytic(t, f)).max()
    assert inside < 1.01 * 7.4e-10 * f * f
    tt = np.linspace(2 * lo, 2 * hi, 200_001)
    assert np.abs(w(tt) - ricker_analytic(tt, f)).max() < 1e-5
    assert w(0.0) == 1.0 and w.peak == 1.0


def test_ricker_closed_form_properties():
    f = 30.0
    z = 1.0 / (math.pi * f * math.sqrt(2.0))
    assert abs(ricker_analytic(z, f)) < 1e-15 and abs(ricker_analytic(-z, f)) < 1e-15
    w = Wavelet.ricker(f)
    fr = np.linspace(0, 200, 401)
    W = w.spectrum(fr)
    assert np.abs(W.imag).max() < 1e-9  # zero phase (table symmetric about 0)
    ref = ricker_spectrum_analytic(fr, f)
    assert np.abs(W.real - ref).max() < 1e-5 * ref.max()
    assert abs(fr[np.argmax(ref)] - f) < 0.5  # spectrum peaks at f_p


def test_ricker_hilbert_closed_form_vs_numerical_hilbert():
    """H[w] of the Ricker (Dawson's integral form) vs scipy.signal.hilbert (H[cos] = sin) of the
    sampled closed form on a 42 s grid at 0.01 ms; and the table vs the closed form."""
    f = 30.0
    t = np.arange(-2 ** 21, 2 ** 21) * 1e-5
    num = np.imag(signal.hilbert(ricker_analytic(t, f)))
    m = np.abs(t) < 0.3
    assert np.abs(ricker_hilbert_analytic(t[m], f) - num[m]).max() < 1e-11
    w = Wavelet.ricker(f)
    lo, hi = w.hilbert_support
    tt = np.random.default_rng(2).uniform(lo, hi, 100_000)
    assert np.abs(w.hilbert(tt) - ricker_hilbert_analytic(tt, f)).max() < 1e-6
    # sign check of the convention: H[cos] = sin
    c = np.cos(2 * np.pi * 50 * t)
    assert np.abs(np.imag(signal.hilbert(c)) - np.sin(2 * np.pi * 50 * t))[m].max() < 1e-5


def test_phase_rotation():
    w = Wavelet.ricker(30.0)
    t = np.linspace(-0.3, 0.3, 60_001)
    w90 = w.phase(90.0)
    assert np.abs(w90(t) - w.hilbert(t)).max() < 1e-12
    assert np.abs(w90.hilbert(t) + w(t)).max() < 1e-12  # H[H[w]] = -w
    w180 = w.phase(180.0)
    assert np.abs(w180(t) + w(t)).max() < 1e-12
    back = w.phase(37.0).phase(-37.0)
    assert np.abs(back(t) - w(t)).max() < 2e-5  # two cuts at 1e-5 of the peak
    ph = math.radians(37.0)
    assert np.abs(w.phase(37.0)(t) - (math.cos(ph) * w(t) + math.sin(ph) * w.hilbert(t))).max() < 1e-5


def test_from_samples_reproduces_samples_and_interpolates_band_limited():
    """An odd (asymmetric) Gaussian-derivative wavelet ``-2x exp(-x^2)``, ``x = pi f t``, sampled at
    2 ms from an off-centre start: the table reproduces the samples to rounding and between samples
    equals the closed form to 1e-9 of the peak (the wavelet is band-limited far below 250 Hz and
    decays like a Gaussian, so the band-limited interpolant is the function). Its Hilbert transform
    ``(2 / sqrt(pi)) (1 - 2x F(x))`` (F Dawson's integral) to 1e-4: the FFT period is 4 s and the
    transform decays only as 1/t^2, so the periodic wrap leaves ~1e-5."""
    from scipy import special

    f, dt = 30.0, 0.002

    def g(t):
        x = np.pi * f * t
        return -2 * x * np.exp(-x * x)

    def hg(t):
        x = np.pi * f * t
        return 2 / np.sqrt(np.pi) * (1 - 2 * x * special.dawsn(x))

    ts = -0.0993 + np.arange(100) * dt
    s = g(ts)
    exact = Wavelet.from_samples(s, dt, ts[0], cut=0.0)
    assert np.abs(exact(ts) - s).max() < 1e-12
    w = Wavelet.from_samples(s, dt, ts[0])  # default: trimmed where below 1e-5 of the peak
    assert np.abs(w(ts) - s).max() < 1e-5 * np.abs(s).max()
    tt = np.linspace(-0.09, 0.09, 40_001)
    peak = np.abs(s).max()
    nodes = exact.w.t0 + np.arange(exact.w.n) * exact.w.dt  # band-limited interpolation at the table nodes
    assert np.abs(exact.w.values[:-1] - g(nodes)).max() < 1e-9 * peak
    # between nodes the linear-interpolation error h^2/8 max|g''| (h = 0.01 ms) adds 4.4e-7 of the peak
    assert np.abs(exact(tt) - g(tt)).max() < 1e-10 / 8 * (np.pi * f) ** 2 * 6 * peak
    assert np.abs(w(tt) - g(tt)).max() < 1e-5 * peak
    lo, hi = w.hilbert_support
    th = np.linspace(max(lo, -0.3), min(hi, 0.3), 40_001)
    assert np.abs(w.hilbert(th) - hg(th)).max() < 1e-4


def test_causal_wavelet_is_zero_before_time_zero():
    t = np.arange(0, 80) * 0.001
    s = np.exp(-t / 0.008) * np.sin(2 * np.pi * 35 * t)  # causal, minimum-phase-like
    w = Wavelet.from_samples(s, 0.001, 0.0)
    assert w.support[0] >= 0.0
    assert np.all(w(np.linspace(-0.05, -1e-9, 1000)) == 0.0)


def test_normalise():
    w = Wavelet.ricker(25.0).scale(3.0)
    assert abs(w.normalise("peak").peak - 1.0) < 1e-15
    e = w.normalise("energy")
    v = e.w.values[:-1]
    assert abs(np.sum(v * v) * e.dt_tab - 1.0) < 1e-12


def test_ormsby_closed_form_spectrum_and_hilbert():
    """Ormsby 5-10-60-80 Hz cut at 1e-5: peak 1, amplitude spectrum flat at 1/(f4+f3-f2-f1) in the
    pass band and 0 above f4 (both to 1e-3 of that level: the 1e-5 cut of a 1/t^2 tail); its
    closed-form Hilbert transform equals scipy's numerical one."""
    f1, f2, f3, f4 = 5.0, 10.0, 60.0, 80.0
    w = Wavelet.ormsby(f1, f2, f3, f4, length=None)
    assert abs(w(0.0) - 1.0) < 1e-12
    level = 1.0 / (f4 + f3 - f2 - f1)
    W = np.abs(w.spectrum(np.array([15.0, 30.0, 55.0, 100.0, 150.0])))
    assert np.abs(W[:3] - level).max() < 1e-3 * level and W[3:].max() < 1e-3 * level
    t = np.arange(-2 ** 21, 2 ** 21) * 1e-5
    raw = w.w  # compare the table with scipy's Hilbert transform of the same closed form
    num = np.imag(signal.hilbert(w(t)))
    m = np.abs(t) < 0.2
    assert np.abs(w.hilbert(t[m]) - num[m]).max() < 1e-4
    del raw
    short = Wavelet.ormsby(f1, f2, f3, f4, length=0.2)
    assert short.support == pytest.approx((-0.1, 0.1), abs=1e-5) and "truncated" in short.notes[0]
