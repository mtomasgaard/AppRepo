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
    ``band_tail`` = 1.2e-6 of the wavelet peak), the table's interpolation ripple, which sits far above
    the band (<= TAB = 6.7e-7 of the peak inside the support), and the band-limited version of the
    table's support-cut step (<= CUT = 1e-5; measured 5e-6 |R| for one reflector): per sample
    sum_k |R_k| (CUT + TAB + band_tail). Measured 8.5e-7 sum|R| with stretch, 1.2e-6 without."""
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
    1.4e-4, of which 8.5e-5 lateral and the rest the default time pad; the worst case: a 2D line
    termination with the sharp default 5 deg taper)."""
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
    (measured 2.7e-4; 3.6e-3 with no time pad)."""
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


def point_scatterer(n=81, dx=10.0, **ill):
    """A 2 m density anomaly in the centre trace of an n x n lattice (uniform Vp = V elsewhere): two
    opposite spikes 1.33 ms apart, laterally a delta."""
    zi = np.empty((n, n, 3))
    zi[..., 0], zi[..., 1], zi[..., 2] = 1500.0, 1502.0, 1800.0
    rho = np.full((n, n, 2), 2.3)
    rho[n // 2, n // 2, 0] = 2.5
    vp = np.full((n, n, 2), V)
    geom = seis.TraceGeometry.from_interfaces(zi, dx, dx)
    e = seis.Earth(geom, vp, vp / 2, rho, above=(V, V / 2, 2.3), below=(V, V / 2, 2.3), v_overburden=V)
    return quiet(seis.synthesize, e, WAV, method="psf", dt=0.001, window=(0.7, 1.3), dtype="float64",
                 psf=seis.Illumination(**ill))


def test_point_scatterer_spectrum_in_the_cone_and_band_and_symmetric():
    """design 7.4: the image of a point scatterer is the PSF; its 3D spectrum (output Hann-windowed over x,
    y and t against the crop's leakage) lies inside the illumination cone and the wavelet band: energy at
    dips beyond max_dip + taper + 5 deg < 1e-6 (measured 3.5e-7, the window's leakage; 7.5e-9 at +10 deg),
    beyond the band top (radial wavelet frequency sqrt(f^2 + (v k / 4 pi)^2) > f_max) < 1e-9 (7.5e-11);
    and the cone is filled (> 1 % of the energy at dips 30-45 deg). With an azimuth-independent cone the
    image is symmetric under (x, y) -> (-x, -y) and x <-> y to rounding."""
    out = point_scatterer()
    img = out.data[0]
    n = img.shape[0]
    peak = np.abs(img).max()
    assert np.abs(img - img[::-1, ::-1]).max() < 1e-13 * peak
    assert np.abs(img - img.transpose(1, 0, 2)).max() < 1e-13 * peak
    wx, wt = np.hanning(n), np.hanning(img.shape[-1])
    E = np.abs(np.fft.fftn(img * wx[:, None, None] * wx[None, :, None] * wt[None, None, :])) ** 2
    k = 2 * np.pi * np.fft.fftfreq(n, 10.0)
    kh = np.sqrt(k[:, None, None] ** 2 + k[None, :, None] ** 2)
    f = np.abs(np.fft.fftfreq(img.shape[-1], 0.001))[None, None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        dip = np.degrees(np.arctan(V * kh / (4 * np.pi * f)))
    fw = np.sqrt(f ** 2 + (V * kh / (4 * np.pi)) ** 2)
    tot = E.sum()
    assert E[dip > 55.0].sum() < 1e-6 * tot
    assert E[fw > P.Spectrum(WAV).f_max].sum() < 1e-9 * tot
    assert E[(dip > 30.0) & (dip < 45.0)].sum() > 1e-2 * tot


def test_point_scatterer_azimuthal_max_dip():
    """max_dip as a function of the dip azimuth, symmetric under +180 deg (30 deg east-west, 55 deg
    north-south): the image keeps the (x, y) -> (-x, -y) symmetry but not x <-> y; the x lattice axis
    points east (azimuth 90), so the spectrum along kx (east-west dips) stops near 35 deg and along ky
    (north-south) near 60 deg."""
    out = point_scatterer(max_dip=lambda az: 30.0 + 25.0 * np.abs(np.cos(np.radians(az))))
    img = out.data[0]
    peak = np.abs(img).max()
    assert np.abs(img - img[::-1, ::-1]).max() < 1e-13 * peak
    assert np.abs(img - img.transpose(1, 0, 2)).max() > 1e-2 * peak
    n = img.shape[0]
    S = np.abs(np.fft.fftn(img * np.hanning(n)[:, None, None] * np.hanning(n)[None, :, None])) ** 2
    k = 2 * np.pi * np.fft.fftfreq(n, 10.0)
    f = np.abs(np.fft.fftfreq(img.shape[-1], 0.001))
    with np.errstate(divide="ignore", invalid="ignore"):
        dip = np.degrees(np.arctan(V * np.abs(k)[:, None] / (4 * np.pi * f[None, :])))
    ex, ny_ = S[:, 0, :], S[0, :, :]  # ky = 0 (dips along x = east-west), kx = 0 (north-south)
    assert ex[(dip > 40) & (dip < 55)].sum() < 1e-5 * ex.sum()
    assert ny_[(dip > 40) & (dip < 55)].sum() > 1e-2 * ny_.sum()


def test_azimuth_convention_dip_direction_clockwise_from_north():
    """A user illumination that sees only reflectors deepening towards the east, A = cone x (1 + sin az)/2
    (az = azimuth of the dip direction, clockwise from north): on a line whose x axis points east a
    reflector deepening along +x (east) images with r, one deepening along -x (west) is removed; with the
    x axis pointing north (lattice azimuth 0) the same reflector deepens north and gets A = 1/2."""
    def east(dip, az):
        cone = np.where(dip <= 45, 1.0, np.where(dip >= 50, 0.0, 0.5 + 0.5 * np.cos(np.pi * (dip - 45) / 5)))
        return cone * 0.5 * (1.0 + np.sin(np.radians(az)))

    R = seis.rpp(V, 1500.0, 2.2, V, 1500.0, 2.4, 0.0).real
    for sign, azim, expect in ((1, 90.0, 1.0), (-1, 90.0, 0.0), (1, 0.0, 0.5)):
        nx, dx = 1600, 5.0
        x = np.arange(nx) * dx
        z0 = 1500.0 + sign * (x - x.mean()) * math.tan(math.radians(20.0))
        zi = np.stack([z0, z0 + 600.0], axis=-1)[:, None, :]
        geom = seis.TraceGeometry.from_interfaces(zi, dx, dx, azimuth=azim)
        one = np.ones((nx, 1, 1))
        e = seis.Earth(geom, one * V, one * 1500.0, one * 2.4, above=(V, 1500.0, 2.2), below=None, v_overburden=V)
        out = seis.synthesize(e, WAV, method="psf", dt=0.001, dtype="float64", psf=seis.Illumination(function=east))
        amp = np.abs(out.data[0, nx // 2 - 40:nx // 2 + 40, 0]).max()
        assert abs(amp / abs(R) - expect) < 5e-3, (sign, azim, amp / abs(R))


def lateral_4d(nx=6, ny=5):
    """four_d_earth of test_seismic_conv1d on a small laterally invariant lattice."""
    cells = np.array([[(2600, 1200, 2.3), (3000, 1500, 2.2), (2600, 1200, 2.3), (3600, 1900, 2.5)]] * 2,
                     dtype=np.float64)
    cells[1, 1, 0] = 3150.0
    zi = 2000.0 + np.concatenate([[0.0], np.cumsum([100.0, 50.0, 300.0, 200.0])])
    geom = seis.TraceGeometry.from_interfaces(np.broadcast_to(zi, (nx, ny, 5)).copy(), 12.5, 12.5)
    b = lambda a: np.broadcast_to(a[:, None, None, :], (2, nx, ny, 4)).copy()  # noqa: E731
    return seis.Earth(geom, b(cells[..., 0]), b(cells[..., 1]), b(cells[..., 2]), v_overburden=2200.0, step_axis=0)


def test_4d_outputs_and_depth_consistent_with_1d_for_a_laterally_invariant_model():
    """time_reference "own" / "base" and the time-shift volume: psf = 1d to the bound of the invariant test
    (the time-shift volume is the same function: identical). Depth output (td_reference own and base):
    psf reads its band-limited trace on a time grid of 1 / (16 f_band) by 4-point cubic interpolation:
    within 1e-4 of the peak of the 1d depth traces, which evaluate t(z) exactly (design 8)."""
    e = lateral_4d()
    R, _ = seis.reflectivity(e, [0.0])
    lim = np.abs(R).max(axis=(0, 1)).sum(axis=-1).max() * (CUT + TAB + band_tail())
    for tref in ("own", "base"):
        kw = dict(dt=0.004, dtype="float64", time_reference=tref, timeshift=True)
        a = seis.synthesize(e, WAV, **kw)
        b = quiet(seis.synthesize, e, WAV, method="psf", window=(a.t[0], a.t[-1]), **kw)
        assert np.abs(a.data - b.data).max() <= lim
        assert np.array_equal(a.timeshift, b.timeshift) and np.array_equal(a.timeshift_base, b.timeshift_base)
    for td in ("own", "base"):
        kw = dict(domain="depth", dz=2.0, dtype="float64", td_reference=td)
        a = seis.synthesize(e, WAV, **kw)
        b = quiet(seis.synthesize, e, WAV, method="psf", window=(a.z[0], a.z[-1]), **kw)
        assert np.abs(a.data - b.data).max() < 1e-4 * np.abs(a.data).max(), (td, np.abs(a.data - b.data).max())


def test_whole_element_skip_only():
    """Along the step axis a psf element is copied only when none of its cells changed: a lateral filter
    makes every trace depend on its neighbours, so one changed column changes traces whose own column did
    not change (checked: they differ), and the result equals full recomputation bit for bit."""
    rng = np.random.default_rng(11)
    nx, ny, nk = 12, 10, 5
    vp = np.repeat(rng.uniform(2500, 3400, (1, nx, ny, nk)), 3, axis=0)
    vp[2, 5, 5, 2] *= 1.08  # step 2 changes one column; step 1 = step 0
    rho = rng.uniform(2.1, 2.5, (nx, ny, nk))
    zi = 1500.0 + np.cumsum(rng.uniform(5, 20, (nx, ny, nk + 1)), axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 12.5, 12.5)
    e = seis.Earth(geom, vp, vp / 1.9, rho, above=(2400, 1100, 2.2), below=(3800, 2000, 2.5), v_overburden=2000.0,
                   step_axis=0)
    kw = dict(method="psf", dt=0.004, stacks=[(5, 15)])
    a = quiet(seis.synthesize, e, WAV, skip_unchanged=True, **kw)
    b = quiet(seis.synthesize, e, WAV, skip_unchanged=False, **kw)
    assert np.array_equal(a.data, b.data)
    assert a.report["counts"]["elements_copied"] == 1 and a.report["counts"]["traces_copied"] == nx * ny
    d = np.abs(a.data[2] - a.data[1])[0].max(axis=-1)
    assert d[5, 7] > 1e-6


def test_single_precision_within_1e5_of_the_peak():
    """precision="single" (complex64 spectra and FFTs, DTFT and filter accumulated in float64): within
    1e-5 of the peak of the double-precision result (measured 1.1e-7)."""
    e = layered(40, 36, 12, seed=5, invariant=False)
    kw = dict(method="psf", stacks=[(5, 15), (25, 35)], dt=0.002, dtype="float64")
    d = quiet(seis.synthesize, e, WAV, **kw)
    s = quiet(seis.synthesize, e, WAV, psf=seis.Illumination(precision="single"), **kw)
    assert np.abs(d.data - s.data).max() < 1e-5 * np.abs(d.data).max()


def test_lattice_sampling_warning_and_report():
    """The steepest illuminated dip reaches the lattice Nyquist at wavelet frequency v / (4 dx c sin phi):
    12.5 m, 3000 m/s, 45 + 5 deg -> 78 Hz, where the 30 Hz Ricker is still 2 % of its peak: warned, with
    the spacing that would do (dx <= v / (4 f_max sin phi) at the 1e-5 band top); 4 m is fine."""
    e = layered(10, 8, 4, dx=12.5)
    with pytest.warns(seis.SeismicWarning, match="refine laterally"):
        out = seis.synthesize(e, WAV, method="psf", dt=0.004, psf=seis.Illumination(velocity=V))
    ls = out.report["psf"]["lateral_sampling"]
    assert ls["f_alias_hz"] == pytest.approx(V / (4 * 12.5 * math.sin(math.radians(50))), rel=1e-9)
    assert ls["spectrum_at_f_alias_rel"] > 1e-2 and ls["dx_needed_m"] < 12.5
    with warnings.catch_warnings():
        warnings.simplefilter("error", seis.SeismicWarning)
        seis.synthesize(layered(10, 8, 4, dx=4.0), WAV, method="psf", dt=0.004, psf=seis.Illumination(velocity=V))
