"""Method "1d" (design.md 10, items 6-11 and 14): exact placement, times, wedge tuning, 4D time
shifts, angle stretch and stack quadrature, post-critical phase, causal wavelets, 4D outputs.

Oracles are closed forms (Ricker and its Hilbert transform, two-way times by hand, the Ricker
tuning numbers of research.md 5), a brute-force fine-grid convolution and a frequency-domain
synthesis. Accuracy tests write float64 output so that only the engine's own errors are measured
(table interpolation: 7.4e-10 f^2 of the wavelet peak times |R|).
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import optimize, signal

import logatlas.seismic as seis
from logatlas.seismic.wavelets import ricker_analytic, ricker_hilbert_analytic, ricker_spectrum_analytic

F = 30.0
TAB = 1.01 * 7.4e-10 * F * F  # table error bound of the 30 Hz Ricker, relative to its peak (6.7e-7)
CUT = 1e-5  # outside its support the wavelet is cut where |w| < 1e-5 of the peak
WAV = seis.Wavelet.ricker(F)


def bound(x, w=WAV, hilbert=False):
    """Per-sample error bound at wavelet times x: TAB inside the table support, CUT outside."""
    lo, hi = w.hilbert_support if hilbert else w.support
    return np.where((x >= lo) & (x <= hi), TAB, CUT * (0.83 if hilbert else 1.0))
A = (2500.0, 1200.0, 2.30)
B = (4000.0, 2200.0, 2.60)


def column(cells, hs, *, top=1000.0, above=None, below=None, v_ob=2000.0, **kw):
    """One trace: cells = [(vp, vs, rho), ...], hs = thicknesses (m)."""
    cells = np.asarray(cells, dtype=np.float64)
    zi = top + np.concatenate([[0.0], np.cumsum(hs)])
    geom = seis.TraceGeometry.from_interfaces(zi[None, None, :], 25.0, 25.0)
    return seis.Earth(geom, cells[None, None, :, 0], cells[None, None, :, 1], cells[None, None, :, 2],
                      above=above, below=below, v_overburden=v_ob, **kw)


def trace(out, *ix):
    return out.data[ix + (0, 0, 0)] if ix else out.data[0, 0, 0]


def r0(m1, m2):
    return (m2[0] * m2[2] - m1[0] * m1[2]) / (m2[0] * m2[2] + m1[0] * m1[2])


def test_single_interface_at_a_subsample_time_and_brute_force():
    """Item 6: one reflector at t_k = 1.0013712 s (not on the 4 ms grid): s(t_n) = R w(t_n - t_k) to
    the table error; a brute-force reference (spike on a 0.005 ms grid, FFT convolution with the
    sampled closed form, decimation by 800) agrees to its own placement error, R max|w'| x 0.0025 ms;
    and exactly (to rounding) when t_k lies on its fine grid."""
    w = seis.Wavelet.ricker(F)
    R = r0(A, B)
    for tk, exact_on_fine in ((1.0013712, False), (1.00135, True)):
        e = column([B], [500.0], above=A, v_ob=2000.0 / tk)
        out = seis.synthesize(e, w, dt=0.004, window=(0.9, 1.1), dtype="float64")
        t = out.t
        s = trace(out)
        assert abs(e.layers(()).t[0, 0] - tk) < 1e-15
        assert np.all(np.abs(s - R * ricker_analytic(t - tk, F)) <= bound(t - tk) * abs(R))
        # brute force
        h = 5e-6
        tf = 0.85 + np.arange(int(round(0.3 / h))) * h
        spikes = np.zeros(tf.size)
        spikes[int(round((tk - tf[0]) / h))] = R
        lag = np.arange(-int(round(0.06 / h)), int(round(0.06 / h)) + 1) * h
        bf = signal.fftconvolve(spikes, ricker_analytic(lag, F), mode="same")
        idx = np.rint((t - tf[0]) / h).astype(int)
        d = np.abs(s - bf[idx]).max()
        if exact_on_fine:
            assert np.all(np.abs(s - bf[idx]) <= bound(t - tk) * abs(R) + 1e-12)
        else:
            assert d < abs(R) * 184.0 * 0.5 * h * 1.05  # max|w'| = 184 /s for 30 Hz (research 2.1)
            assert d > 1e-5  # ... and the brute force really is that far off: snapping is not exact


def test_two_way_times_by_hand():
    """Item 7: interface times of a layered model, thin-cell merge included."""
    cells = [(2500, 1100, 2.2), (3000, 1400, 2.3), (2800, 1300, 2.25), (3500, 1800, 2.4)]
    hs = [10.0, 25.5, 0.004, 40.0]
    e = column(cells, hs, top=1500.0, v_ob=2000.0, z_datum=-25.0, t_datum=0.010)
    t = e.layers(()).t[0]
    t0 = 0.010 + 2 * (1500.0 + 25.0) / 2000.0
    t1 = t0 + 20.0 / 2500.0
    t2 = t1 + 51.0 / 3000.0
    t3 = t2 + 0.008 / 3000.0  # cell 2 is thinner than 0.01 m: merged into the medium above
    t4 = t3 + 80.0 / 3500.0
    assert np.abs(t - [t0, t1, t2, t3, t4]).max() < 1e-15
    e2 = column(cells, hs, top=1500.0, v_ob=None, twt_top=1.234)
    assert abs(e2.layers(()).t[0, -1] - (1.234 + t4 - t0)) < 1e-14


def test_wedge_every_thickness_and_tuning():
    """Item 8: opposite-polarity wedge (+r top, -r base): the trace equals r w(t - t1) - r w(t - t2)
    at every thickness; the composite peak is largest at two-way thickness 0.389848 / f_p with
    amplitude 1.446260 r (research.md 5)."""
    w = seis.Wavelet.ricker(F)
    vw = 4000.0
    dts = np.linspace(0.0005, 0.8, 120) / F  # two-way thicknesses
    zi = np.stack([np.full(dts.size, 1000.0), 1000.0 + 0.5 * dts * vw], axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi[:, None, :], 10.0, 10.0)
    cell = np.ones((dts.size, 1, 1))
    e = seis.Earth(geom, cell * B[0], cell * B[1], cell * B[2], above=A, below=A, v_overburden=2000.0)
    out = seis.synthesize(e, w, dt=0.001, window=(0.9, 1.1), dtype="float64")
    r = r0(A, B)
    t1 = 1.0
    ref = r * ricker_analytic(out.t[None, :] - t1, F) - r * ricker_analytic(out.t[None, :] - t1 - dts[:, None], F)
    tt = out.t[None, :]
    lim = r * (bound(tt - t1) + bound(tt - t1 - dts[:, None]))
    assert np.all(np.abs(out.data[0, :, 0, :] - ref) <= lim)

    def amp(d):
        g = seis.TraceGeometry.from_interfaces(np.array([[[1000.0, 1000.0 + 0.5 * d * vw]]]), 10.0, 10.0)
        one = np.ones((1, 1, 1))
        ee = seis.Earth(g, one * B[0], one * B[1], one * B[2], above=A, below=A, v_overburden=2000.0)
        o = seis.synthesize(ee, w, dt=1e-5, window=(0.97, 1.03), dtype="float64")
        return float(np.abs(o.data[0, 0, 0]).max())

    res = optimize.minimize_scalar(lambda d: -amp(d), bounds=(0.3 / F, 0.5 / F), method="bounded",
                                   options={"xatol": 1e-9})
    assert abs(res.x * F - 0.389848) < 2e-3  # flat maximum: 1e-6 amplitude noise -> ~5e-4 in thickness
    assert abs(-res.fun / r - 1.446260) < 1e-5


def _shift_by_xcorr(a, b, dt, up=200):
    """Delay of b relative to a: band-limited (FFT) upsampling, cross-correlation peak, parabola."""
    n = a.size
    A_, B_ = np.fft.rfft(a, 4 * n), np.fft.rfft(b, 4 * n)
    xc = np.fft.irfft(np.conj(A_) * B_, 4 * n * up)
    xc = np.roll(xc, xc.size // 2)
    i = int(np.argmax(xc))
    y0, y1, y2 = xc[i - 1], xc[i], xc[i + 1]
    frac = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)
    return (i + frac - xc.size // 2) * dt / up


def four_d_earth(v1=3000.0, v2=3150.0, h=50.0, **kw):
    """Base and monitor (step axis 0): reservoir cell 1 changes Vp; a deep reflector 300 m below."""
    cells = np.array([[(2600, 1200, 2.3), (v1, 1500, 2.2), (2600, 1200, 2.3), (3600, 1900, 2.5)]] * 2,
                     dtype=np.float64)
    cells[1, 1, 0] = v2
    zi = 2000.0 + np.concatenate([[0.0], np.cumsum([100.0, h, 300.0, 200.0])])
    geom = seis.TraceGeometry.from_interfaces(zi[None, None, :], 25.0, 25.0)
    return seis.Earth(geom, cells[:, None, None, :, 0], cells[:, None, None, :, 1], cells[:, None, None, :, 2],
                      v_overburden=2200.0, step_axis=0, **kw)


def test_4d_time_shift_measured_by_cross_correlation():
    """Item 9: the deep reflection of the monitor is delayed by 2 h (1/v2 - 1/v1) (here -1.587 ms);
    measured by cross-correlation of 4 ms traces with band-limited interpolation: within 0.01 ms."""
    e = four_d_earth()
    out = seis.synthesize(e, seis.Wavelet.ricker(F), dt=0.004, dtype="float64")
    lay = e.layers((0,))
    tdeep = lay.t[0, 3]
    win = np.abs(out.t - tdeep) < 0.08
    expected = 2 * 50.0 * (1 / 3150.0 - 1 / 3000.0)
    got = _shift_by_xcorr(out.data[0, 0, 0, 0][win], out.data[1, 0, 0, 0][win], 0.004)
    assert abs(got - expected) < 1e-5, (got, expected)
    assert abs(e.layers((1,)).t[0, 3] - tdeep - expected) < 1e-15


def test_angle_stretch_single_angle():
    """Item 10a: s(t_n) = R(theta) w(cos(theta) (t_n - t_k)) with the stretch, R(theta) w(t_n - t_k)
    without."""
    w = seis.Wavelet.ricker(F)
    e = column([B], [500.0], above=A, v_ob=2000.0)
    for th in (0.0, 20.0, 35.0):
        R = seis.rpp(*A, *B, th)
        for stretch in (True, False):
            out = seis.synthesize(e, w, angles=[th], angle_stretch=stretch, dt=0.002, window=(0.85, 1.15),
                                  dtype="float64")
            c = math.cos(math.radians(th)) if stretch else 1.0
            ref = R * ricker_analytic(c * (out.t - 1.0), F)
            assert np.all(np.abs(trace(out) - ref) <= bound(c * (out.t - 1.0)) * abs(R))


def test_stack_quadrature_convergence_and_average_first():
    """Item 10b: a stack (20, 40) deg = mean of the single-angle traces over the range. Reference:
    2000-point midpoint rule over single-angle syntheses. Gauss-Legendre error falls fast with n_q;
    without stretch, averaging R first is exact (linearity)."""
    w = seis.Wavelet.ricker(F)
    up, lo = (3000.0, 1400.0, 2.40), (2500.0, 1600.0, 2.10)  # class III: R varies by 30 % over the range
    e = column([lo], [400.0], above=up, v_ob=2000.0)
    kw = dict(dt=0.002, window=(0.9, 1.1), dtype="float64")
    angs = 20.0 + (np.arange(2000) + 0.5) * 0.01
    for stretch in (True, False):
        dense = seis.synthesize(e, w, angles=list(angs), angle_stretch=stretch, **kw).data[:, 0, 0]
        ref = dense.mean(axis=0)
        peak = np.abs(ref).max()
        errs = []
        for nq in (1, 2, 3, 4, 6):
            s = trace(seis.synthesize(e, w, stacks=[(20, 40)], n_q=nq, angle_stretch=stretch, **kw))
            errs.append(np.abs(s - ref).max() / peak)
        assert all(a > b for a, b in zip(errs[:3], errs[1:4])), errs
        assert errs[2] < 1e-4 and errs[4] < 1e-6, errs  # n_q = 3 (default) and 6
        if not stretch:  # R averaged first = mean of the per-angle traces with the shared wavelet
            x, wq = np.polynomial.legendre.leggauss(3)
            per = seis.synthesize(e, w, angles=list(30 + 10 * x), angle_stretch=False, **kw).data[:, 0, 0]
            s3 = trace(seis.synthesize(e, w, stacks=[(20, 40)], n_q=3, angle_stretch=False, **kw))
            assert np.abs(s3 - (0.5 * wq[:, None] * per).sum(axis=0)).max() < 1e-15


def test_stack_across_a_critical_angle():
    """Review (step 6): R(theta) has a square-root branch point at a critical angle, so Gauss-Legendre over
    a stack range containing it (or ending just below it) is far off: case H (critical 38.682 deg), stack
    30-45, n_q = 3: 23 % of the stack mean. Interfaces with a critical angle within 0.75 range widths of the
    stack (n_q = 3; ``reflection.near_width``) are integrated exactly against the sub-angle interpolation
    (product integration); just beyond, Gauss-Legendre is within 2.4e-5 of |R|. Reference: the
    mean of 3000 single-angle traces (midpoint rule; its own error is O(h^1.5) at the kink: 8e-6 here), and an
    adaptive quadrature of the coefficient."""
    w = seis.Wavelet.ricker(F)
    e = column([B], [500.0], above=A, v_ob=2000.0)
    kw = dict(dt=0.002, window=(0.9, 1.1), dtype="float64")
    for (a, b) in ((30.0, 45.0), (28.0, 38.0)):
        angs = a + (np.arange(3000) + 0.5) * (b - a) / 3000
        for stretch in (False, True):
            dense = seis.synthesize(e, w, angles=list(angs), angle_stretch=stretch, **kw).data[:, 0, 0]
            ref = dense.mean(axis=0)
            peak = np.abs(ref).max()
            for nq, lim in ((3, 1e-3 if stretch else 2e-5), (5, 2e-5)):
                out = seis.synthesize(e, w, stacks=[(a, b)], n_q=nq, angle_stretch=stretch, **kw)
                err = np.abs(trace(out) - ref).max() / peak
                # Gauss-Legendre alone, n_q = 3: 0.23 (30-45), 3.8e-3 (28-38); with the stretch the rest is the
                # interpolation of w(t cos theta) between the sub-angles (4e-4 at n_q = 3, 2e-6 at 5)
                assert err < lim, (a, b, stretch, nq, err)
                assert out.report["counts"]["postcritical_pairs"] == [1 if b > 38.7 else 0]
                assert out.report["counts"]["near_critical_pairs"] == [1]
    # the stack coefficient itself (no stretch): to 1e-8 of an adaptive quadrature over the kink
    from scipy.integrate import quad

    p = seis.angle_plan(stacks=[(30, 45)], n_q=3, angle_stretch=False)[0]
    m = [np.array([[x, y]]) for x, y in zip(A, B)]
    Rr, Ri, _ = seis.interface_reflectivity(*m, p.theta, p.weights, "zoeppritz", True, span=p.span)
    tc = math.degrees(math.asin(A[0] / B[0]))
    ref = [quad(lambda t, f=f: f(complex(seis.rpp(*A, *B, t))), 30, 45, points=[tc], limit=400)[0] / 15
           for f in (np.real, np.imag)]
    assert abs(Rr[0, 0, 0] + 1j * Ri[0, 0, 0] - (ref[0] + 1j * ref[1])) < 1e-8 * abs(ref[0] + 1j * ref[1])
    # the window: 0.75 range widths at n_q = 3; just inside it product integration (8 nodes 0.1 widths or more
    # below critical: 3e-8 here), just beyond it Gauss-Legendre within 3e-5
    from logatlas.seismic import reflection

    assert abs(reflection.near_width(3) - 0.75) < 1e-12
    for d, near in ((7.4, True), (7.6, False), (-7.4, True), (-7.6, False)):  # range width 10 deg
        a = tc + d if d > 0 else tc + d - 10.0
        p = seis.angle_plan(stacks=[(a, a + 10.0)], n_q=3, angle_stretch=False)[0]
        info = {}
        Rr, Ri, _ = seis.interface_reflectivity(*m, p.theta, p.weights, "zoeppritz", True, span=p.span, info=info)
        got = Rr[0, 0, 0] + 1j * (Ri[0, 0, 0] if Ri is not None else 0.0)
        ref = complex(*(quad(lambda t, f=f: f(complex(seis.rpp(*A, *B, t))), a, a + 10.0, epsabs=1e-14,
                                  epsrel=1e-13)[0] / 10.0 for f in (np.real, np.imag)))
        assert (info.get("near", 0) == 1) == near
        assert abs(got - ref) < (1e-6 if near else 3e-5) * abs(ref), (d, abs(got - ref) / abs(ref))
    # linear forms: a stack reaching beyond the critical angle raises (as a single angle beyond it does)
    with pytest.raises(ValueError, match="critical"):
        seis.synthesize(e, w, stacks=[(30, 40)], reflectivity="aki-richards", **kw)


def test_postcritical_time_path_equals_frequency_path():
    """Item 11: case H at 45 deg (R = -0.23938 - 0.63453 i, A&R convention). Time path:
    Re R w(t - t_k) + Im R H[w](t - t_k). Frequency path: positive frequencies multiplied by conj(R),
    s(t) = 2 Re int_0^inf conj(R) W(f) exp(-i 2 pi f (t - t_k)) ... df with the closed-form Ricker
    spectrum, summed directly at the output times. Agreement to the two table errors."""
    w = seis.Wavelet.ricker(F)
    e = column([B], [500.0], above=A, v_ob=2000.0)
    for stretch in (False, True):
        th = 45.0
        out = seis.synthesize(e, w, angles=[th], angle_stretch=stretch, dt=0.002, window=(0.85, 1.15),
                              dtype="float64")
        R = seis.rpp(*A, *B, th)
        assert np.iscomplexobj(R) and abs(R - (-0.23938 - 0.63453j)) < 1e-5
        assert out.report["counts"]["postcritical_pairs"] == [1]
        c = math.cos(math.radians(th)) if stretch else 1.0
        df = 0.01
        f = np.arange(1, int(250 / df)) * df
        Wf = ricker_spectrum_analytic(f / c, F) / c  # spectrum of w(c t)
        tau = out.t - 1.0
        S = np.conj(R) * Wf
        s_freq = 2 * df * np.real(np.exp(2j * np.pi * np.outer(tau, f)) @ S)
        lim = bound(c * tau) * abs(R.real) + bound(c * tau, hilbert=True) * abs(R.imag) + 1e-12
        assert np.all(np.abs(trace(out) - s_freq) <= lim)
        # and it is the Hilbert form written out
        ref = R.real * ricker_analytic(c * tau, F) + R.imag * ricker_hilbert_analytic(c * tau, F)
        assert np.all(np.abs(trace(out) - ref) <= lim)


def test_causal_wavelet_nothing_before_the_reflector():
    """Item 14a: a causal wavelet (zero before its time zero) on one reflector: every sample before
    t_k is exactly 0 and the rest is R w(t_n - t_k) - the wavelet is not time-reversed."""
    tt = np.arange(0, 100) * 0.001
    samp = np.exp(-tt / 0.01) * np.sin(2 * np.pi * 40 * tt)
    w = seis.Wavelet.from_samples(samp, 0.001, 0.0, cut=0.0)
    tk = 1.0013712
    e = column([B], [500.0], above=A, v_ob=2000.0 / tk)
    with pytest.warns(seis.SeismicWarning, match="Nyquist"):  # sampled at 1 ms, it has content up to 500 Hz
        out = seis.synthesize(e, w, dt=0.001, window=(0.9, 1.2), dtype="float64")
    s = trace(out)
    R = r0(A, B)
    before = out.t < tk
    assert np.all(s[before] == 0.0) and np.abs(s[~before]).max() > 0.5 * abs(R)
    # to rounding: the engine forms the table index as base + n step, a few ulps of an index ~ 1e4 apart
    # from (t_n - t_k) / dt_tab
    assert np.abs(s - R * w(out.t - tk)).max() < 1e-13
    # the reversed reading w(t_k - t_n) would put the energy before t_k
    assert np.abs(R * w(tk - out.t))[before].max() > 0.5 * abs(R)


def test_time_reference_base_and_timeshift_volume():
    """Item 14b/c: time_reference="base" places the monitor's R at the base times - the deep reflection
    is then identical to the base's (bit for bit); the time-shift volume equals the analytic shift
    (0 above the reservoir, linear inside it, 2 h (1/v2 - 1/v1) below)."""
    e = four_d_earth()
    w = seis.Wavelet.ricker(F)
    out = seis.synthesize(e, w, dt=0.004, time_reference="base", timeshift=True, dtype="float64")
    lay = e.layers((0,))
    tdeep = lay.t[0, 3]
    win = np.abs(out.t - tdeep) < 0.08
    assert np.array_equal(out.data[0, 0, 0, 0][win], out.data[1, 0, 0, 0][win])
    d = 2 * 50.0 * (1 / 3150.0 - 1 / 3000.0)
    tb0, tb1 = lay.t[0, 1], lay.t[0, 2]  # reservoir top and base (base times)
    t = out.t
    ref = np.where(t <= tb0, 0.0, np.where(t >= tb1, d, d * (t - tb0) / (tb1 - tb0)))
    assert np.abs(out.timeshift[1, 0, 0] - ref).max() < 1e-15
    assert np.all(out.timeshift[0] == 0.0)
    assert abs(out.timeshift_base[1, 0, 0] - d) < 1e-15


def test_unchanged_trace_skip_is_exact():
    """Item 14d: 2 realisations x 3 steps, 12 traces of which some change between steps: skipping
    unchanged traces gives exactly the result of recomputing everything."""
    rng = np.random.default_rng(5)
    ni, nj, nk = 4, 3, 6
    vp = rng.uniform(2500, 3500, (2, 1, ni, nj, nk)).repeat(3, axis=1)
    vs = vp / rng.uniform(1.7, 2.0, (2, 1, ni, nj, nk))
    rho = rng.uniform(2.1, 2.5, (2, 1, ni, nj, nk))
    vp[:, 1, 0, 0, 2] *= 1.05  # step 1 changes column (0, 0)
    vp[:, 2, 0, 0, 2] *= 1.05
    vp[:, 2, 3, 2, 4] *= 0.97  # step 2 changes column (3, 2); column (0, 0) is as in step 1
    zi = 1500.0 + np.cumsum(rng.uniform(2, 20, (ni, nj, nk + 1)), axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 25.0, 25.0)
    e = seis.Earth(geom, vp, vs, rho, above=(2400, 1000, 2.2), below=(3800, 2000, 2.5), v_overburden=2000.0,
                   step_axis=1)
    kw = dict(stacks=[(0, 10), (20, 30)], dt=0.004)
    a = seis.synthesize(e, seis.Wavelet.ricker(F), skip_unchanged=True, **kw)
    b = seis.synthesize(e, seis.Wavelet.ricker(F), skip_unchanged=False, **kw)
    assert np.array_equal(a.data, b.data)
    assert a.report["counts"]["traces_copied"] == 2 * (11 + 11)
    assert b.report["counts"]["traces_copied"] == 0
