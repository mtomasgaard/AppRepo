"""Outputs: ``Synthetic.to_npz`` / ``load_npz`` and ``Synthetic.to_segy`` (segyio, optional) round trips, and
``Lattice.from_segy`` recovering the lattice of the written survey."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

import logatlas.seismic as seis

WAV = seis.Wavelet.ricker(30.0)


def small_4d(lattice):
    """Two time steps on a rotated left-handed lattice, 2 stacks, with the time-shift volume."""
    nx, ny, nk = lattice.nx, lattice.ny, 4
    rng = np.random.default_rng(3)
    vp = rng.uniform(2600, 3400, (nx, ny, nk))
    vp2 = vp.copy()
    vp2[:, :, 1] *= 0.95
    h = rng.uniform(8, 20, (nx, ny, nk))
    zi = 1500.0 + np.concatenate([np.zeros((nx, ny, 1)), np.cumsum(h, -1)], -1)
    g = seis.TraceGeometry.from_interfaces(zi, lattice.dx, lattice.dy)
    g.lattice, g.x, g.y, g.azimuth = lattice, *lattice.xy(), lattice.azimuth
    e = seis.Earth(g, np.stack([vp, vp2]), vp / 1.8, np.full(vp.shape, 2.3), above=(2500, 1200, 2.2),
                   below=(3600, 2000, 2.5), v_overburden=2000.0, step_axis=0)
    return seis.synthesize(e, WAV, stacks=[(5, 15), (15, 25)], dt=0.004, timeshift=True)


LAT = seis.Lattice(456000.25, 5930000.75, 60.0, 25.0, 12.5, 5, 4, right_handed=False, inline0=1001, inline_step=2,
                   xline0=2001, xline_step=1)


def test_npz_round_trip_keeps_everything(tmp_path):
    out = small_4d(LAT)
    p = out.to_npz(tmp_path / "syn")
    back = seis.Synthetic.load_npz(p)
    assert np.array_equal(back.data, out.data) and back.data.dtype == out.data.dtype
    assert np.array_equal(back.axis, out.axis) and back.domain == "time" and back.stacks == out.stacks
    assert np.array_equal(back.x, out.x) and np.array_equal(back.y, out.y) and back.batch_shape == (2,)
    assert np.array_equal(back.timeshift, out.timeshift) and np.array_equal(back.timeshift_base, out.timeshift_base)
    assert back.lattice == LAT and back.report["counts"] == out.report["counts"]
    assert seis.load_npz(out.to_npz(tmp_path / "c.npz", compress=True)).data.tobytes() == out.data.tobytes()


def test_segy_round_trip_headers_data_and_lattice_from_segy(tmp_path):
    segyio = pytest.importorskip("segyio")
    out = small_4d(LAT)
    paths = out.to_segy(tmp_path / "syn", timeshift=True)
    assert [p.name for p in paths] == ["syn_e0_s5-15.sgy", "syn_e0_s15-25.sgy", "syn_e0_timeshift.sgy",
                                       "syn_e1_s5-15.sgy", "syn_e1_s15-25.sgy", "syn_e1_timeshift.sgy"]
    with segyio.open(str(paths[4])) as f:  # element 1, stack 15-25, opened with its 3D geometry
        assert list(f.ilines) == [1001, 1003, 1005, 1007, 1009] and list(f.xlines) == [2001, 2002, 2003, 2004]
        assert np.allclose(f.samples, out.t * 1e3) and f.bin[segyio.BinField.Interval] == 4000
        cube = segyio.tools.cube(f)
        assert np.array_equal(cube, out.data[1, 1])  # float32 bit for bit
        h = f.header[7]  # inline 1003 (i = 1), crossline 2004 (j = 3)
        T = segyio.TraceField
        assert (h[T.INLINE_3D], h[T.CROSSLINE_3D]) == (1003, 2004) and h[T.SourceGroupScalar] == -100
        assert abs(h[T.CDP_X] / 100 - out.x[1, 3]) <= 0.005 and abs(h[T.CDP_Y] / 100 - out.y[1, 3]) <= 0.005
        assert h[T.DelayRecordingTime] == round(out.t[0] * 1e3)
    with segyio.open(str(paths[2])) as f:
        assert np.allclose(segyio.tools.cube(f), out.timeshift[0] * 1e3, atol=1e-6)
    rep = {}
    lat = seis.Lattice.from_segy(paths[0], report=rep)
    assert rep["max_residual_m"] < 0.01 and rep["missing_bins"] == 0
    assert (lat.nx, lat.ny, lat.right_handed, lat.inline0, lat.inline_step, lat.xline0) == (5, 4, False, 1001, 2, 2001)
    # coordinates are stored in whole centimetres: angle to ~0.005 m / 100 m (0.003 deg), spacing to ~1 mm
    assert abs(lat.azimuth - 60.0) < 0.003 and abs(lat.dx - 25.0) < 2e-3 and abs(lat.dy - 12.5) < 2e-3
    assert abs(lat.x0 - LAT.x0) < 0.01 and abs(lat.y0 - LAT.y0) < 0.01
    # synthetics land on the survey's bins: a geometry on the recovered lattice has the survey's positions
    assert np.abs(lat.xy()[0] - out.x).max() < 0.01 and np.abs(lat.xy()[1] - out.y).max() < 0.01


def test_segy_delay_rounding_warns_and_depth_interval_in_mm(tmp_path):
    pytest.importorskip("segyio")
    import segyio

    zi = np.full((2, 2, 2), [1000.0, 1040.0])
    g = seis.TraceGeometry.from_interfaces(zi, 25.0, 25.0)
    one = np.ones((2, 2, 1))
    e = seis.Earth(g, one * 3000, one * 1500, one * 2.3, above=(2500, 1200, 2.2), below=(3500, 1900, 2.4),
                   v_overburden=2000.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        d = seis.synthesize(e, WAV, domain="depth", dz=2.0)
    p = d.to_segy(tmp_path / "d")[0]
    with segyio.open(str(p)) as f:
        assert f.bin[segyio.BinField.Interval] == 2000 and np.allclose(f.samples, d.z)
    t = seis.synthesize(e, WAV, dt=0.004, window=(0.9995, 1.2))
    with pytest.warns(seis.SeismicWarning, match="whole number"):
        t.to_segy(tmp_path / "t")
