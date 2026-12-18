"""synthesize as a whole (design.md 10, item 13 and the rules of sections 3, 6, 8, 9): Numba = numpy,
batch = element by element, streaming, zero-thickness and fill rules, depth output, API rules."""

from __future__ import annotations

import numpy as np
import pytest

import logatlas.seismic as seis
from logatlas import kernels
from logatlas.seismic.wavelets import ricker_analytic

F = 30.0
WAV = seis.Wavelet.ricker(F)
needs_numba = pytest.mark.skipif(not kernels.available(), reason="Numba off or not installed")


def random_earth(seed=0, batch=(2, 3), ni=5, nj=4, nk=12, hard=True, **kw):
    """Random layered model with batch dims; ``hard`` adds stiff stringers (post-critical far angles)
    and a few pinched cells."""
    rng = np.random.default_rng(seed)
    vp = rng.uniform(2400, 3400, batch + (ni, nj, nk))
    if hard:
        vp[..., 3] = 4800.0
        vp[..., 8] = 5200.0
    vs = vp / rng.uniform(1.6, 2.1, vp.shape)
    rho = rng.uniform(2.05, 2.6, vp.shape)
    h = rng.uniform(1.0, 25.0, (ni, nj, nk))
    h[0, 0, 5] = 0.0
    h[1, 2, 6] = 0.004
    zi = 1800.0 + np.concatenate([np.zeros((ni, nj, 1)), np.cumsum(h, axis=-1)], axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 25.0, 25.0)
    return seis.Earth(geom, vp, vs, rho, above=(2300, 1000, 2.2), below=(3900, 2100, 2.55), v_overburden=2100.0, **kw)


@needs_numba
@pytest.mark.parametrize("domain", ["time", "depth"])
def test_numba_equals_numpy(monkeypatch, domain):
    """Item 13a: the compiled kernels give the same bits as the numpy reference - random media with
    post-critical stringers (complex R, Hilbert path), stretched sub-angles, three stacks."""
    e = random_earth(step_axis=1)
    kw = dict(stacks=[(0, 15), (15, 30), (30, 45)], dt=0.002) if domain == "time" else \
        dict(stacks=[(0, 15), (30, 45)], domain="depth", dz=2.0)
    on = seis.synthesize(e, WAV, **kw)
    assert on.report["kernels"] == "numba" and sum(on.report["counts"]["postcritical_pairs"]) > 0
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    off = seis.synthesize(e, WAV, **kw)
    assert off.report["kernels"] == "numpy"
    assert np.array_equal(on.data, off.data)
    assert np.abs(on.data).max() > 0.05


def test_batch_equals_element_by_element():
    """Item 13b: a (2, 3) batch gives, for every element, exactly the cube of that element modelled
    alone (same window)."""
    e = random_earth(hard=False)
    kw = dict(stacks=[(5, 15), (25, 35)], dt=0.004)
    out = seis.synthesize(e, WAV, **kw)
    win = (out.t[0], out.t[-1])
    for idx in np.ndindex(2, 3):
        one = seis.Earth(e.geom, e.vp[idx], e.vs[idx], e.rho[idx], above=(2300, 1000, 2.2),
                         below=(3900, 2100, 2.55), v_overburden=2100.0)
        single = seis.synthesize(one, WAV, window=win, **kw)
        assert np.array_equal(single.data, out.data[idx])


def test_streaming_callback_equals_in_memory():
    e = random_earth(hard=False, batch=(3,), step_axis=0)
    kw = dict(stacks=[(5, 15)], dt=0.004, timeshift=True)
    mem = seis.synthesize(e, WAV, **kw)
    got = {}

    def cb(idx, cube, shift, shift_base):
        got[idx] = (cube.copy(), shift.copy(), shift_base.copy())

    st = seis.synthesize(e, WAV, batch_callback=cb, **kw)
    assert st.data is None and sorted(got) == [(0,), (1,), (2,)]
    for idx, (c, s, sb) in got.items():
        assert np.array_equal(c, mem.data[idx]) and np.array_equal(s, mem.timeshift[idx])
        assert np.array_equal(sb, mem.timeshift_base[idx])


def _one_column(vp, vs, rho, h, **kw):
    zi = 1500.0 + np.concatenate([[0.0], np.cumsum(h)])
    geom = seis.TraceGeometry.from_interfaces(zi[None, None, :], 25.0, 25.0)
    a = [np.asarray(v, dtype=np.float64)[None, None, :] for v in (vp, vs, rho)]
    return seis.Earth(geom, *a, above=(2300, 1000, 2.2), below=(3900, 2100, 2.55), v_overburden=2100.0, **kw)


def test_zero_thickness_cell_equals_model_without_it():
    """Item 13c: a zero-thickness cell changes nothing (bit for bit); a cell thinner than h_min is merged
    into the medium above: the same as giving it that medium."""
    vp, vs, rho = [2600, 3100, 2900, 3300], [1200, 1500, 1400, 1700], [2.3, 2.4, 2.35, 2.45]
    kw = dict(stacks=[(0, 10), (30, 40)], dt=0.002, window=(1.3, 1.6))
    with0 = seis.synthesize(_one_column(vp, vs, rho, [20, 0.0, 15, 30]), WAV, **kw).data
    without = seis.synthesize(_one_column([2600, 2900, 3300], [1200, 1400, 1700], [2.3, 2.35, 2.45],
                                          [20, 15, 30]), WAV, **kw).data
    assert np.array_equal(with0, without)
    thin = seis.synthesize(_one_column(vp, vs, rho, [20, 0.005, 15, 30]), WAV, **kw)
    same = seis.synthesize(_one_column([2600, 2600, 2900, 3300], [1200, 1200, 1400, 1700], [2.3, 2.3, 2.35, 2.45],
                                       [20, 0.005, 15, 30]), WAV, **kw)
    assert np.array_equal(thin.data, same.data) and thin.report["counts"]["thin_cells_merged"] == 1


def test_fill_rules():
    """Item 13d: fill=None raises and names the options; 'copy' invents no contrast (= the column with
    the copied value); a background medium = the column with that medium in place."""
    vp, vs, rho = [2600.0, np.nan, 2900.0], [1200.0, 1300.0, 1400.0], [2.3, 2.35, 2.4]
    with pytest.raises(ValueError, match=r"fill='copy'.*fill=\(vp, vs, rho\)"):
        seis.synthesize(_one_column(vp, vs, rho, [20, 15, 30]), WAV, dt=0.004)
    kw = dict(dt=0.002, window=(1.3, 1.6), stacks=[(0, 20)])
    cp = seis.synthesize(_one_column(vp, vs, rho, [20, 15, 30], fill="copy"), WAV, **kw)
    ref = seis.synthesize(_one_column([2600, 2600, 2900], [1200, 1200, 1400], [2.3, 2.3, 2.4], [20, 15, 30]),
                          WAV, **kw)
    assert np.array_equal(cp.data, ref.data) and cp.report["counts"]["filled_cells"] == 1
    bg = seis.synthesize(_one_column(vp, vs, rho, [20, 15, 30], fill=(2750.0, 1250.0, 2.33)), WAV, **kw)
    ref2 = seis.synthesize(_one_column([2600, 2750, 2900], [1200, 1250, 1400], [2.3, 2.33, 2.4], [20, 15, 30]),
                           WAV, **kw)
    assert np.array_equal(bg.data, ref2.data)
    # an inactive cell (mask) is missing too; a column with no valid cell copies the half-space above
    act = np.array([True, False, True])[None, None, :]
    am = seis.synthesize(_one_column([2600, 9999, 2900], vs, rho, [20, 15, 30], fill="copy", active=act), WAV, **kw)
    assert np.array_equal(am.data, ref.data)
    allnan = _one_column([np.nan] * 3, vs, rho, [20, 15, 30], fill="copy")
    lay = allnan.layers(())
    assert np.all(lay.vp[0, :-1] == 2300.0) and lay.valid.all()


def test_api_rules():
    """No invented defaults; unknown method; psf needs the lattice spacing."""
    geom = seis.TraceGeometry.from_interfaces(np.array([[[1000.0, 1010.0]]]))
    one = np.ones((1, 1, 1))
    with pytest.raises(ValueError, match="v_overburden"):
        seis.Earth(geom, one * 3000, one * 1500, one * 2.3)
    e = seis.Earth(geom, one * 3000, one * 1500, one * 2.3, v_overburden=2000.0)
    with pytest.raises(ValueError, match="method"):
        seis.synthesize(e, WAV, method="fd")
    assert np.all(seis.synthesize(e, WAV, method="psf").data == 0)  # one trace, no contrast
    g2 = seis.TraceGeometry.from_interfaces(np.full((3, 2, 2), [1000.0, 1010.0]))  # no dx, dy
    with pytest.raises(ValueError, match="dx, dy"):
        seis.synthesize(seis.Earth(g2, np.ones((3, 2, 1)) * 3000, np.ones((3, 2, 1)) * 1500,
                                   np.ones((3, 2, 1)) * 2.3, v_overburden=2000.0), WAV, method="psf")
    with pytest.raises(ValueError, match="dz"):
        seis.synthesize(e, WAV, domain="depth")
    out = seis.synthesize(e, WAV)
    assert out.stacks == ["0"] and out.data.dtype == np.float32 and out.data.shape[:4] == (1, 1, 1, out.t.size)
    assert any("no top reflection" in a for a in out.report["assumed"])
    assert np.all(out.data == 0)  # no half-spaces, one cell: no contrast anywhere


def test_report_records_choices_and_sampling_warning():
    e = random_earth(hard=False, batch=(1,))
    with pytest.warns(seis.SeismicWarning, match="Nyquist"):
        out = seis.synthesize(e, seis.Wavelet.ricker(55.0), dt=0.004)
    r = out.report
    assert r["window"]["automatic"] and r["sampling"][0]["spectrum_above_nyquist_rel"] > 2e-3
    assert r["counts"]["thin_cells_merged"] == 2  # one zero-thickness and one 4 mm cell
    assert any("overburden" in a for a in r["assumed"])


def test_depth_output_evaluates_the_continuous_trace_at_t_of_z():
    """Section 8: the depth trace is the continuous time trace read at t(z) of the trace's own
    relation (overburden, cells, half-space below): s(z_n) = R w(t(z_n) - t_k) to the table error."""
    A, B = (2500.0, 1200.0, 2.3), (3200.0, 1700.0, 2.45)
    zi = np.array([[[2000.0, 2040.0]]])
    geom = seis.TraceGeometry.from_interfaces(zi)
    one = np.ones((1, 1, 1))
    e = seis.Earth(geom, one * B[0], one * B[1], one * B[2], above=A, below=A, v_overburden=2200.0)
    out = seis.synthesize(e, WAV, domain="depth", dz=1.0, window=(1900.0, 2150.0), dtype="float64")
    z = out.z
    t_top = 2 * 2000.0 / 2200.0
    t_bot = t_top + 2 * 40.0 / B[0]
    tz = np.where(z < 2000.0, t_top + 2 * (z - 2000.0) / 2200.0,
                  np.where(z < 2040.0, t_top + 2 * (z - 2000.0) / B[0], t_bot + 2 * (z - 2040.0) / A[0]))
    r = (B[0] * B[2] - A[0] * A[2]) / (B[0] * B[2] + A[0] * A[2])
    ref = r * ricker_analytic(tz - t_top, F) - r * ricker_analytic(tz - t_bot, F)
    assert np.abs(out.data[0, 0, 0] - ref).max() < 2 * 1e-5 * r


def test_depth_reference_own_vs_base_4d():
    """td_reference: 'own' maps every element with its own velocities, so a deep reflector stays at its
    depth in the monitor; 'base' maps the monitor with the base relation, so the 4D time shift becomes
    a depth shift of v_below / 2 x the time shift."""
    cells = np.array([[(2600, 1200, 2.3), (3000, 1500, 2.2), (2600, 1200, 2.3), (3600, 1900, 2.5)]] * 2, dtype=float)
    cells[1, 1, 0] = 3150.0
    zi = 2000.0 + np.concatenate([[0.0], np.cumsum([100.0, 50.0, 300.0, 200.0])])
    geom = seis.TraceGeometry.from_interfaces(zi[None, None, :])
    e = seis.Earth(geom, *(cells[:, None, None, :, i] for i in range(3)), v_overburden=2200.0, step_axis=0)
    kw = dict(domain="depth", dz=1.0, window=(2350.0, 2550.0), dtype="float64")
    own = seis.synthesize(e, WAV, td_reference="own", **kw)
    zdeep = zi[3]
    near = np.abs(own.z - zdeep) < 60
    assert np.abs(own.data[1, 0, 0, 0][near] - own.data[0, 0, 0, 0][near]).max() < 1e-12
    base = seis.synthesize(e, WAV, td_reference="base", **kw)
    assert np.array_equal(base.data[0], own.data[0])
    dt_shift = 2 * 50.0 * (1 / 3150.0 - 1 / 3000.0)
    dzs = 0.5 * 2600.0 * dt_shift  # the monitor's reflector appears this much shallower (negative shift)
    peak_b = own.z[near][np.argmax(np.abs(base.data[0, 0, 0, 0][near]))]
    peak_m = own.z[near][np.argmax(np.abs(base.data[1, 0, 0, 0][near]))]
    assert abs((peak_m - peak_b) - dzs) <= 1.0  # 1 m sampling


def test_reflectivity_qc_function():
    e = random_earth(hard=True, batch=(2,))
    R, t = seis.reflectivity(e, [0.0, 40.0])
    assert R.shape == (2, 2, 5, 4, 13) and t.shape == (2, 5, 4, 13) and np.iscomplexobj(R)
    lay = e.layers((1,))
    k = 4
    ref = seis.rpp(lay.vp[:, k], lay.vs[:, k], lay.rho[:, k], lay.vp[:, k + 1], lay.vs[:, k + 1], lay.rho[:, k + 1], 40.0)
    assert np.abs(R[1, 1].reshape(-1, 13)[:, k] - ref).max() < 1e-15
    assert np.array_equal(t[1].reshape(-1, 13), lay.t)


def test_on_demand_kernel_is_not_in_the_warm_up():
    """The seismic kernels are built only when asked (kernels.require), never by the app's warm-up."""
    assert "seismic" in kernels._ON_DEMAND and "seismic" not in kernels._MODULES
