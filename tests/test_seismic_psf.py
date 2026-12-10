"""Method "psf" (design.md 7, 8 and 10 item 12): the simulated prestack-depth-migrated image in vertical
two-way time, ``H(kx, ky, f) = W(f / (cos theta cos phi)) / (cos theta cos phi) A(phi, psi)``.

Oracles: method "1d" (laterally invariant models, and any model when H is made independent of the
lateral wavenumber), the closed form of a planar dipping reflector ``r w(cos theta cos phi (tau -
tau0))`` (peak r with the dip correction, r cos phi without), the support of the resolution function
(point scatterer), and the same run with much larger pads (wrap-around). Accuracy tests write float64.
"""

from __future__ import annotations

import math
import warnings

import numpy as np
import pytest

import logatlas.seismic as seis
from logatlas import kernels
from logatlas.seismic import psf as P
from logatlas.seismic.wavelets import ricker_analytic, ricker_spectrum_analytic

F = 30.0
WAV = seis.Wavelet.ricker(F)
TAB = 1.01 * 7.4e-10 * F * F  # table error of the 30 Hz Ricker relative to its peak (test_seismic_conv1d.py)
CUT = 1e-5  # the table function is cut where |w| < 1e-5 of its peak: a step of <= CUT at both support ends
needs_numba = pytest.mark.skipif(not kernels.available(), reason="Numba off or not installed")


def band_tail(w=WAV, f_p=F):
    """2 int_{f_max}^inf |W(f)| df: the most a trace sample can lose when the spectrum is cut at the
    band top f_max (|W| = 1e-5 of its peak), per unit |R| (the same for any stretch c: W(f/c)/c is cut
    at c f_max)."""
    fm = P.Spectrum(w).f_max
    f = np.linspace(fm, fm + 20 * f_p, 200001)
    return 2.0 * np.trapezoid(ricker_spectrum_analytic(f, f_p), f)


def layered(nx, ny, nk, seed=0, invariant=True, dx=12.5, stringer=False):
    rng = np.random.default_rng(seed)
    shape = (1, 1, nk) if invariant else (nx, ny, nk)
    vp = rng.uniform(2400, 3400, shape)
    if stringer:
        vp[..., nk // 2] = 5200.0
    vs = vp / rng.uniform(1.7, 2.0, shape)
    rho = rng.uniform(2.1, 2.5, shape)
    h = rng.uniform(4.0, 30.0, shape)
    zi = 1800.0 + np.concatenate([np.zeros(shape[:2] + (1,)), np.cumsum(h, axis=-1)], axis=-1)
    full = lambda a: np.broadcast_to(a, (nx, ny, a.shape[-1])).copy()  # noqa: E731
    geom = seis.TraceGeometry.from_interfaces(full(zi), dx, dx)
    return seis.Earth(geom, full(vp), full(vs), full(rho), above=(2300, 1000, 2.2), below=(3900, 2100, 2.55),
                      v_overburden=2100.0)


def sum_abs_R(earth, stacks):
    """Per trace: sum over interfaces of the largest |R| over the stack angles (weights sum to 1)."""
    ang = sorted({a for s in stacks for a in np.linspace(s[0], s[1], 11)})
    R, _ = seis.reflectivity(earth, ang)
    return np.abs(R).max(axis=0).sum(axis=-1)  # (nx, ny)


def quiet(fn, *a, **k):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        return fn(*a, **k)


@pytest.mark.parametrize("stretch", [True, False])
def test_laterally_invariant_model_equals_1d(stretch):
    """design 7.4: for a laterally invariant model only k = 0 carries energy, H(0, f) = W(f / c)/c, so the
    psf image is the 1d trace. Both read the same table function (psf through its exact spectrum), so
    they differ only by what psf leaves out: the spectrum above the band top (|W| < 1e-5 of its peak;
    ``band_tail`` = 1.2e-6 of the wavelet peak) and the table's interpolation ripple, which sits far
    above the band (<= TAB = 6.7e-7 of the peak inside the support, 0 outside): per sample
    sum_k |R_k| (TAB + band_tail)."""
    e = layered(16, 12, 10)
    stacks = [(5, 15), (25, 35)]
    kw = dict(stacks=stacks, dt=0.002, dtype="float64", angle_stretch=stretch)
    a = seis.synthesize(e, WAV, **kw)
    b = quiet(seis.synthesize, e, WAV, method="psf", window=(a.t[0], a.t[-1]), **kw)
    lim = sum_abs_R(e, stacks)[0, 0] * (CUT + TAB + band_tail())
    err = np.abs(a.data - b.data).max()
    assert err <= lim, (err, lim)
    assert np.abs(a.data).max() > 0.1
    assert b.data.dtype == np.float64 and np.isrealobj(b.data)


def test_laterally_invariant_postcritical_equals_1d():
    """With a stiff stringer the 30-45 deg stack is post-critical (complex R): psf multiplies the positive
    frequencies by conj(R) (A&R convention), 1d adds Re R w + Im R H[w] from its two tables. Agreement to
    the H[w] table's own error (TAB inside its support, 1e-5 x 0.83 beyond: its cut) plus the band tail;
    the period then holds the long H[w] support (no wrap-around of its 1/t^3 tails)."""
    e = layered(8, 6, 10, stringer=True)
    stacks = [(30, 45)]
    kw = dict(stacks=stacks, dt=0.002, dtype="float64")
    a = seis.synthesize(e, WAV, **kw)
    assert sum(a.report["counts"]["postcritical_pairs"]) > 0
    b = quiet(seis.synthesize, e, WAV, method="psf", window=(a.t[0], a.t[-1]), **kw)
    assert b.report["psf"]["hilbert_support_in_period"]
    lim = sum_abs_R(e, stacks)[0, 0] * (CUT + TAB + 0.83e-5 + band_tail())
    err = np.abs(a.data - b.data).max()
    assert err <= lim, (err, lim)


def test_h_independent_of_k_equals_1d_for_a_laterally_varying_model():
    """Code-path cross-check through the public API: a reference velocity of 1e-9 m/s maps every lateral
    wavenumber to zero dip (tan phi = v k / 4 pi f), so H = W(f/c)/c for every k (A = 1, cos phi = 1)
    and the lateral FFT, padding, filter and crop must give back the 1d traces of a laterally varying
    model, to the same bound as the invariant case."""
    e = layered(14, 11, 9, seed=3, invariant=False)
    stacks = [(0, 10), (20, 30)]
    kw = dict(stacks=stacks, dt=0.002, dtype="float64")
    a = seis.synthesize(e, WAV, **kw)
    b = seis.synthesize(e, WAV, method="psf", window=(a.t[0], a.t[-1]), psf=seis.Illumination(velocity=1e-9), **kw)
    lim = sum_abs_R(e, stacks)[..., None] * (CUT + TAB + band_tail())
    err = np.abs(a.data - b.data).max(axis=-1)
    assert np.all(err <= lim[None, :, :, 0]), (err.max(), lim.min())
    # with the real velocity the traces differ (the model varies laterally): the check above is not vacuous
    c = quiet(seis.synthesize, e, WAV, method="psf", window=(a.t[0], a.t[-1]), **kw)
    assert np.abs(c.data - a.data).max() > 0.05 * np.abs(a.data).max()


V = 3000.0


def dipping(dip, nx=1600, dx=5.0, rho2=2.4):
    """A planar interface dipping at ``dip`` degrees along x (2D line, uniform Vp = Vs * 2 = V so the
    reference velocity is V and the depth dip is exactly the time dip 2 tan(dip) / V): a density-only
    contrast 2.2 -> rho2, the half-space below the cell continuing it."""
    x = np.arange(nx) * dx
    z0 = 1500.0 + x * math.tan(math.radians(dip))
    zi = np.stack([z0, z0 + 600.0], axis=-1)[:, None, :]
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    one = np.ones((nx, 1, 1))
    e = seis.Earth(geom, one * V, one * 1500.0, one * rho2, above=(V, 1500.0, 2.2), below=None, v_overburden=V)
    return e, 2.0 * z0 / V


@pytest.mark.parametrize("dip", [15.0, 30.0, 40.0])
def test_planar_dipping_reflector(dip):
    """design 7.2 normalisation: on the vertical traces of a planar reflector of dip phi < max_dip the
    image is r w(cos theta cos phi (tau - tau0)) with the dip correction (peak r) and r cos phi times it
    without. Checked over 80 traces in the middle of an 8 km line: the lattice ends (where the replicated
    pad bends the reflector) diffract into the line, 2e-4 r at 1 km from an end, < 3e-5 r at 4 km
    (methods.md); far below the 3-23 % that the dip factors make."""
    e, tau0 = dipping(dip)
    nx = tau0.size
    mid = slice(nx // 2 - 40, nx // 2 + 40)
    for th in (0.0, 25.0):
        R = seis.rpp(V, 1500.0, 2.2, V, 1500.0, 2.4, th).real
        c = math.cos(math.radians(th)) * math.cos(math.radians(dip))
        for corr in (True, False):
            out = quiet(seis.synthesize, e, WAV, method="psf", angles=[th], dt=0.001, dtype="float64",
                        psf=seis.Illumination(dip_correction=corr))
            amp = R * (1.0 if corr else math.cos(math.radians(dip)))
            ref = amp * ricker_analytic(c * (out.t[None, :] - tau0[mid, None]), F)
            got = out.data[0, mid, 0, :]
            assert np.abs(got - ref).max() < 5e-5 * abs(R), (dip, th, corr, np.abs(got - ref).max() / abs(R))
            other = R * (math.cos(math.radians(dip)) if corr else 1.0) * ricker_analytic(
                c * (out.t[None, :] - tau0[mid, None]), F)  # the other hypothesis is far off
            assert np.abs(got - other).max() > 0.5 * (1 - math.cos(math.radians(dip))) * abs(R)


def test_dip_beyond_the_aperture_is_not_imaged():
    """A planar reflector steeper than max_dip + taper (45 + 5 deg) lies outside the illumination cone:
    on the middle of the line its image is below 5e-5 of r (residual: the diffractions of the lattice
    ends, which contain every dip), against r for a dip inside the cone."""
    for dip in (52.0, 60.0):
        e, _ = dipping(dip)
        out = quiet(seis.synthesize, e, WAV, method="psf", dt=0.001, dtype="float64")
        R = seis.rpp(V, 1500.0, 2.2, V, 1500.0, 2.4, 0.0).real
        nx = out.data.shape[1]
        assert np.abs(out.data[0, nx // 2 - 40:nx // 2 + 40]).max() < 5e-5 * abs(R)


def edge_layer_model(nx=200, dx=10.0, ncols=10):
    zi = np.empty((nx, 1, 3))
    zi[..., 0], zi[..., 1], zi[..., 2] = 1500.0, 1520.0, 1700.0
    vp = np.full((nx, 1, 2), V)
    rho = np.full((nx, 1, 2), 2.3)
    rho[:ncols, :, 0] = 2.6  # a 20 m layer only in the first ncols columns: a lateral termination
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    return seis.Earth(geom, vp, vp / 2, rho, above=(V, V / 2, 2.3), below=(V, V / 2, 2.3), v_overburden=V)


def test_no_lateral_wraparound_from_a_reflector_at_one_lattice_edge():
    """A layer present only at the left edge (replicated into the left pad): the lattice FFT is periodic,
    so without care the left pad meets the right pad and the layer's termination there images into the
    right edge (plain replication with the 2-wavelength pad of the design: 4.8e-3 of the peak). The pad
    is replicated over its inner half and cross-faded to the opposite edge over its outer half; with
    the default 3 wavelengths every trace is within 5e-4 of the peak of a run with a 6 km pad (measured
    2.7e-4, the worst case: a 2D line termination with the sharp default 5 deg taper)."""
    e = edge_layer_model()
    kw = dict(method="psf", dt=0.002, window=(0.85, 1.3), dtype="float64")
    ref = seis.synthesize(e, WAV, psf=seis.Illumination(lateral_pad=6000.0, time_pad=0.5), **kw).data
    out = seis.synthesize(e, WAV, **kw)
    assert out.report["psf"]["lateral_pad_m"] == pytest.approx(3 * V / F, rel=0.02)
    d = np.abs(out.data - ref)[0, :, 0].max(axis=-1) / np.abs(ref).max()
    assert d.max() < 5e-4, d.max()
    assert np.abs(out.data[0, -20:]).max() < 1e-3 * np.abs(out.data).max()  # nothing of the layer at the far edge


def test_no_time_wraparound_of_fault_tails():
    """A fault (a 20 m layer stepping down 60 m): the image of the step has tails along the aperture-edge
    dips that reach far in time at large lateral offsets. The period holds the window, one wavelet
    stretched at the steepest dip, and the tails out to two wavelengths laterally on each side
    (4 tan(phi_lim) / f_peak = 0.16 s here): within 1e-3 of the peak of a run with a 1 s time pad
    (measured 5.9e-4; 9.4e-3 with no time pad)."""
    nx, dx = 300, 10.0
    zi = np.empty((nx, 1, 3))
    zi[..., 0] = 1500.0
    zi[nx // 2:, :, 0] = 1560.0
    zi[..., 1] = zi[..., 0] + 20.0
    zi[..., 2] = 1800.0
    vp = np.full((nx, 1, 2), V)
    rho = np.full((nx, 1, 2), 2.3)
    rho[:, :, 0] = 2.6
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    e = seis.Earth(geom, vp, vp / 2, rho, above=(V, V / 2, 2.3), below=(V, V / 2, 2.3), v_overburden=V)
    kw = dict(method="psf", dt=0.002, dtype="float64")
    ref = seis.synthesize(e, WAV, psf=seis.Illumination(time_pad=1.0, lateral_pad=3000.0), **kw).data
    out = seis.synthesize(e, WAV, **kw)
    assert out.report["psf"]["time_pad_s"] == pytest.approx(4 * math.tan(math.radians(50.0)) / F, rel=0.02)
    assert np.abs(out.data - ref).max() < 1e-3 * np.abs(ref).max()


@needs_numba
def test_numba_equals_numpy(monkeypatch):
    """The compiled DTFT (exponentials by recurrence, re-seeded every 64 frequencies) and filter against the
    numpy reference (exact exponentials): random laterally varying model with a post-critical stringer,
    stretched sub-angles, two stacks. Equal to 1e-12 of the peak (measured 8e-15)."""
    e = layered(18, 13, 10, seed=4, invariant=False, stringer=True)
    kw = dict(method="psf", stacks=[(0, 15), (30, 45)], dt=0.002)
    on = quiet(seis.synthesize, e, WAV, dtype="float64", **kw)
    assert on.report["kernels"] == "numba" and sum(on.report["counts"]["postcritical_pairs"]) > 0
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    off = quiet(seis.synthesize, e, WAV, dtype="float64", **kw)
    assert off.report["kernels"] == "numpy"
    assert np.abs(on.data - off.data).max() < 1e-12 * np.abs(on.data).max()


def test_exponential_recurrence_error():
    """The DTFT kernel builds exp(-i 2 pi j df tau) by multiplying by exp(-i 2 pi df tau), re-seeded with
    cos / sin every RESEED = 64 steps. Against an extended-precision (80-bit) evaluation of the same
    float64 inputs, over 400 frequencies and tau up to 1.5 s: the recurrence errs by < 1e-12 (measured
    4.8e-13), no more than the direct float64 exp does (5.1e-13; both are the rounding of a phase of
    hundreds of cycles), and without the re-seed it is 2.8e-13 at j = 399: the growth is linear, not a
    concern at these lengths."""
    rng = np.random.default_rng(0)
    tau = rng.uniform(0.0, 1.5, 2000)
    df = 1.0 / 1.6
    tl, dl = tau.astype(np.longdouble), np.longdouble(df)
    s = np.exp(-2j * np.pi * df * tau)
    E = np.ones_like(s)
    rec = direct = 0.0
    for j in range(1, 400):
        E = np.exp(-2j * np.pi * (j * df) * tau) if j % P.RESEED == 0 else E * s
        ang = -2 * np.pi * ((np.longdouble(j) * dl * tl) % 1)
        ex = (np.cos(ang) + 1j * np.sin(ang)).astype(np.complex128)
        rec = max(rec, float(np.abs(E - ex).max()))
        direct = max(direct, float(np.abs(np.exp(-2j * np.pi * j * df * tau) - ex).max()))
    assert rec < 1e-12 and rec < 2 * direct, (rec, direct)


def test_batch_equals_element_by_element_and_output_is_real():
    """A (2, 2) batch of laterally varying models gives each element's cube exactly as when it is modelled
    alone with the same window and reference velocity (bit for bit)."""
    rng = np.random.default_rng(7)
    nx, ny, nk = 10, 8, 6
    vp = rng.uniform(2500, 3400, (2, 2, nx, ny, nk))
    vs = vp / 1.9
    rho = rng.uniform(2.1, 2.5, (nx, ny, nk))
    zi = 1500.0 + np.cumsum(rng.uniform(3, 20, (nx, ny, nk + 1)), axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 12.5, 12.5)
    kw0 = dict(above=(2400, 1100, 2.2), below=(3800, 2000, 2.5), v_overburden=2000.0)
    e = seis.Earth(geom, vp, vs, rho, **kw0)
    ill = seis.Illumination(velocity=2900.0)
    kw = dict(method="psf", stacks=[(5, 15), (25, 35)], dt=0.004, psf=ill)
    out = quiet(seis.synthesize, e, WAV, **kw)
    assert out.data.shape[:3] == (2, 2, 2) and np.isrealobj(out.data)
    for idx in np.ndindex(2, 2):
        one = seis.Earth(geom, vp[idx], vs[idx], rho, **kw0)
        single = quiet(seis.synthesize, one, WAV, window=(out.t[0], out.t[-1]), **kw)
        assert np.array_equal(single.data, out.data[idx])
