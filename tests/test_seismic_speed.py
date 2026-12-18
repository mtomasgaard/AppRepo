"""Speed-ups of step 5 against the paths they replace (design.md 12, items 36+): each compiled or shared path
gives the same numbers as the reference it replaces, to the stated tolerance."""

from __future__ import annotations

import warnings

import numpy as np
import pytest

import logatlas.seismic as seis
from logatlas import kernels
from logatlas.seismic import earth as earthmod

needs_numba = pytest.mark.skipif(not kernels.available(), reason="Numba off or not installed")
WAV = seis.Wavelet.ricker(30.0)
FIELDS = ("t", "z", "vp", "vs", "rho", "v_above", "valid", "filled", "thin", "outside")


def _rich_earth(seed, *, fill, above, below, twt, dtype, active, batch=(2, 3)):
    """Random columns with everything the layer builder has to get right: NaN and inactive cells (thick and
    thin), zero-thickness and sub-centimetre cells, whole columns missing, NaN depths, broadcast batch dims."""
    rng = np.random.default_rng(seed)
    ni, nj, nk = 7, 5, 9
    vp = rng.uniform(2400, 3400, batch + (ni, nj, nk)).astype(dtype)
    vs = (vp / rng.uniform(1.6, 2.1, vp.shape)).astype(dtype)
    rho = rng.uniform(2.05, 2.6, (1,) + batch[1:] + (ni, nj, nk))  # broadcast over the first batch dim
    h = rng.uniform(1.0, 20.0, (ni, nj, nk))
    h[rng.random(h.shape) < 0.15] = 0.0
    h[rng.random(h.shape) < 0.08] = 0.004
    h[2, 1, :] = 0.0  # a column of zero thickness
    zi = 1700.0 + np.concatenate([np.zeros((ni, nj, 1)), np.cumsum(h, axis=-1)], axis=-1)
    zi[4, 4, 3] = np.nan  # an empty trace
    holes = rng.random(vp.shape) < 0.12
    vp[holes] = np.nan
    vp[..., 3, 2, :] = np.nan  # a column with no valid cell
    if fill is None:  # only thin cells may then be missing
        thin = np.broadcast_to(h < 0.01, vp.shape)
        vp[~thin & np.isnan(vp)] = 2500.0
    act = None
    if active:
        act = rng.random((ni, nj, nk)) > 0.1
        if fill is None:
            act |= h >= 0.01
    geom = seis.TraceGeometry.from_interfaces(zi, 25.0, 25.0)
    if isinstance(fill, str) and fill == "bg":
        fill = (rng.uniform(2500, 2600, (ni, nj, nk)), 1250.0, 2.3)
    kw = dict(twt_top=rng.uniform(1.2, 1.3, (ni, nj))) if twt else dict(v_overburden=rng.uniform(2000, 2200, (ni, nj)))
    return seis.Earth(geom, vp, vs, rho, above=above, below=below, fill=fill, active=act, **kw)


def _same(a, b):
    for f in FIELDS:
        x, y = getattr(a, f), getattr(b, f)
        if isinstance(x, np.ndarray):
            assert x.dtype == y.dtype and np.array_equal(x, y, equal_nan=True), f
        else:
            assert x == y, f


@needs_numba
@pytest.mark.parametrize("fill", [None, "copy", "bg"])
@pytest.mark.parametrize("above, below", [((2300, 1000, 2.2), (3900, 2100, 2.55)), (None, (3900, 2100, 2.55)),
                                          ((2300, 1000, 2.2), None), (None, None)])
def test_layer_builder_equals_numpy(fill, above, below):
    """Compiled layer stacks (``_numba.layers_build``) = the numpy reference, bit for bit, for every fill rule
    and half-space choice, overburden velocity or grid-top times, float32 or float64 properties, an active
    mask, broadcast batch dims and arbitrary trace subsets."""
    assert earthmod._kernel() is not None  # the compiled builder is built and used
    n_cases = 0
    for seed, (twt, dtype, active) in enumerate([(False, np.float64, False), (True, np.float32, True),
                                                 (False, np.float32, True), (True, np.float64, False)]):
        e = _rich_earth(seed, fill=fill, above=above, below=below, twt=twt, dtype=dtype, active=active)
        for idx in [(0, 0), (1, 2)]:
            for tr in [None, slice(3, 30), np.array([34, 0, 17, 22, 22])]:
                _same(e.layers(idx, tr), e._layers_numpy(idx, tr))
                n_cases += 1
    lay = e.layers((1, 2))
    assert lay.thin > 0 and (~lay.valid).sum() >= 1 and n_cases == 24
    if fill is not None:
        assert lay.filled > 0


@needs_numba
def test_layer_builder_cell_map_and_errors():
    """With a cell map (vertical lines through inclined pillars and a fault; nodes outside the grid) the
    compiled builder = numpy; both raise the same errors."""
    from test_seismic_cornerpoint import inclined_grid

    assert earthmod._kernel() is not None
    coords, zc, _, _ = inclined_grid(throw=-12.0, sx=0.4, sy=-0.2)
    lat = seis.Lattice.covering(coords, zc, 7.0, margin=30.0)
    geom = seis.TraceGeometry.from_zcorn(coords, zc, lattice=lat)
    assert geom.cell is not None and geom.outside.any() and (geom.cell < 0).any()
    rng = np.random.default_rng(3)
    shape = geom.grid_shape
    vp = rng.uniform(2400, 3400, (2,) + shape)
    vp[0, 1, 1, 2] = np.nan
    rho = np.full(shape, 2.3)  # broadcast over the batch dim
    e = seis.Earth(geom, vp, vp / 1.8, rho, above=(2300, 1000, 2.2), below=(3900, 2100, 2.55), fill="copy",
                   v_overburden=2100.0)
    for idx in [(0,), (1,)]:
        a, b = e.layers(idx), e._layers_numpy(idx)
        _same(a, b)
        assert a.outside == int(geom.outside.sum()) and a.outside > 0
    with pytest.raises(ValueError, match="fill='copy'"):
        seis.Earth(geom, vp, vp / 1.8, rho, above=(2300, 1000, 2.2), below=(3900, 2100, 2.55),
                   v_overburden=2100.0).layers((0,))
    bad = vp.copy()
    bad[1, 0, 0, 0] = -1.0
    e2 = seis.Earth(geom, bad, vp / 1.8, rho, fill="copy", v_overburden=2100.0)
    for f in (e2.layers, e2._layers_numpy):
        with pytest.raises(ValueError, match="vp <= 0"):
            f((1,))


def test_layer_builder_is_used_when_kernels_are_on(monkeypatch):
    """Dispatch: with the kernels off ``Earth.layers`` is the numpy reference."""
    monkeypatch.setenv("LOGATLAS_NUMBA", "0")
    assert earthmod._kernel() is None


@needs_numba
def test_shift_kernel_equals_numpy():
    """Compiled time-shift interpolation = the numpy reference, bit for bit: interfaces above, inside and
    below the axis, zero-thickness steps, empty (zero) rows, NaN depths, a datum above and below the grid."""
    from logatlas.seismic.earth import _shift_on_axis_numpy, shift_on_axis

    assert "shift_build" in kernels.require("seismic")
    rng = np.random.default_rng(5)
    n, K = 400, 40
    steps = rng.uniform(0.0, 0.01, (n, K))
    steps[rng.random((n, K)) < 0.2] = 0.0
    tb = 1.2 + np.cumsum(steps, axis=1)
    to = tb + np.cumsum(rng.normal(0.0, 2e-4, (n, K)), axis=1)
    tb[5] = 0.0
    to[5] = 0.0
    tb[7, 10:] = np.nan
    to[7, 10:] = np.nan
    for t_datum, start, dt, nt in [(0.0, 1.1, 0.004, 120), (1.25, 1.0, 0.002, 400), (0.0, 1.3, 0.004, 30)]:
        a = shift_on_axis(tb, to, t_datum, start, dt, nt)
        b = _shift_on_axis_numpy(tb, to, t_datum, start, dt, nt)
        assert np.array_equal(a, b, equal_nan=True)
    assert np.nanmax(np.abs(a)) > 1e-4


def test_vertical_lines_threads_equal_one_thread():
    """Node chunks on several threads give the same arrays as one thread (and as one chunk)."""
    from test_seismic_cornerpoint import inclined_grid

    from logatlas.seismic import gridmap

    coords, zc, _, _ = inclined_grid(throw=-12.0, sx=0.4, sy=-0.2)
    lat = seis.Lattice.covering(coords, zc, 3.0, margin=20.0)
    x, y = lat.xy()
    ref = gridmap.vertical_lines(coords, zc, x, y, chunk=10 ** 9, workers=1)
    par = gridmap.vertical_lines(coords, zc, x, y, chunk=97, workers=4)
    assert np.array_equal(ref[0], par[0], equal_nan=True) and np.array_equal(ref[1], par[1])
    assert ref[2] == par[2] and ref[2]["column_switches"] > 0 and ref[2]["outside"] > 0


@needs_numba
def test_line_order_kernel_equals_lexsort():
    """Crossings ordered per line by the compiled insertion sort = np.lexsort, both key orders, with ties in
    depth and in interface."""
    from logatlas.seismic import gridmap

    assert "line_sort" in kernels.require("seismic")
    rng = np.random.default_rng(11)
    m = 20000
    nn = rng.integers(0, 700, m)
    kk = rng.integers(0, 30, m).astype(np.int32)
    zz = np.round(rng.uniform(1500, 1600, m), 1)  # many equal depths
    cc = rng.permutation(m).astype(np.int64)  # (line, interface, column) unique
    for depth_first in (True, False):
        a = gridmap.line_order(nn, kk, zz, cc, 700, depth_first=depth_first)
        b = gridmap.line_order(nn, kk, zz, cc, 700, depth_first=depth_first, kernel=False)
        assert np.array_equal(a, b)


@pytest.mark.parametrize("cdt", [np.complex128, np.complex64])
def test_psf_time_inverse_block_copy_equals_bin_loop(cdt):
    """psf inverse along time: with the band inside half the period (no bin to fold, the usual case) one block
    copy of the bins = the bin-by-bin fold of step 4, from a transposed view of single or double spectra."""
    from logatlas.seismic.psf import fold_inverse

    rng = np.random.default_rng(2)
    N, J1 = 462, 216
    D = (rng.standard_normal((J1, 300)) + 1j * rng.standard_normal((J1, 300))).astype(cdt)
    D[5, 7] = -0.0
    a = fold_inverse(D[:, 10:250].T, N, 0.004)
    b = fold_inverse(np.ascontiguousarray(D[:, 10:250].T, dtype=np.complex128), N, 0.004, loop=True)
    assert np.array_equal(a, b) and np.abs(a).max() > 1.0
    # folding needed (band beyond half the period): the loop runs either way
    c = fold_inverse(D[:, :50].T, 300, 0.004)
    d = fold_inverse(np.ascontiguousarray(D[:, :50].T, dtype=np.complex128), 300, 0.004, loop=True)
    assert np.array_equal(c, d)


def test_psf_passes_do_not_change_the_result():
    """psf with the spectra in one pass per stack (small memory_gb) = all stacks in one pass, bit for bit (each
    sub-angle set is transformed and filtered on its own); the report says how much one pass needs."""
    rng = np.random.default_rng(4)
    ni, nj, nk = 12, 10, 8
    vp = rng.uniform(2400, 3400, (ni, nj, nk))
    h = rng.uniform(2.0, 15.0, (ni, nj, nk))
    zi = 1800.0 + np.concatenate([np.zeros((ni, nj, 1)), np.cumsum(h, axis=-1)], axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 20.0, 20.0)
    e = seis.Earth(geom, vp, vp / 1.9, rng.uniform(2.1, 2.5, vp.shape), above=(2300, 1000, 2.2),
                   below=(3900, 2100, 2.55), v_overburden=2100.0)
    kw = dict(method="psf", stacks=[(5, 15), (15, 25), (25, 35)], dt=0.004)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)  # the 20 m lattice aliases the steepest dips
        one = seis.synthesize(e, WAV, psf=seis.Illumination(max_dip=30.0, memory_gb=8.0), **kw)
        three = seis.synthesize(e, WAV, psf=seis.Illumination(max_dip=30.0, memory_gb=1e-6), **kw)
    assert one.report["psf"]["passes"] == 1 and three.report["psf"]["passes"] == 3
    assert np.array_equal(one.data, three.data) and np.abs(one.data).max() > 0.01
    assert any("one pass needs" in a for a in three.report["assumed"])
    assert not any("one pass needs" in a for a in one.report["assumed"])


def test_near_critical_chunks_do_not_change_the_result(monkeypatch):
    """Review (step 6): the near-critical product integration runs in chunks of pairs (bounded work arrays);
    the pairs are independent, so any chunk size gives the same bits."""
    from logatlas.seismic import reflection

    rng = np.random.default_rng(5)
    n, ne = 300, 8
    vp = rng.uniform(1800.0, 5200.0, (n, ne))
    vs = vp / rng.uniform(1.7, 2.1, (n, ne))
    rho = rng.uniform(2.0, 2.7, (n, ne))
    p = seis.angle_plan(stacks=[(5, 25)], n_q=3)[0]
    info = {}
    ref = reflection.interface_reflectivity(vp, vs, rho, p.theta, p.weights, span=p.span, info=info)
    assert info["near"] > 100
    monkeypatch.setattr(reflection, "NEAR_CHUNK", 7)
    got = reflection.interface_reflectivity(vp, vs, rho, p.theta, p.weights, span=p.span)
    assert np.array_equal(ref[0], got[0]) and np.array_equal(ref[1], got[1]) and ref[2] == got[2]


def test_near_critical_pairs_integrated_once_and_flagged_in_the_kernel(monkeypatch):
    """Review (step 6): a media pair met by many traces (a grid cell pair seen by every lattice trace in the
    column) is integrated once by the near-critical product integration and the result copied, with the same
    bits as integrating every pair; the compiled kernel flags the near pairs itself (``branch_near``'s
    comparisons) and gives the numpy path's bits."""
    from logatlas import kernels
    from logatlas.seismic import reflection

    rng = np.random.default_rng(11)
    nd, ne, rep = 40, 8, 25
    vp = rng.uniform(1800.0, 5200.0, (nd, ne))
    vs = vp / rng.uniform(1.7, 2.1, (nd, ne))
    rho = rng.uniform(2.0, 2.7, (nd, ne))
    big = [np.tile(v, (rep, 1)) for v in (vp, vs, rho)]
    p = seis.angle_plan(stacks=[(5, 25)], n_q=3)[0]
    seen = []
    orig = reflection.stack_weights_near

    def spy(*a, **k):
        seen.append(np.asarray(a[0]).size)
        return orig(*a, **k)

    monkeypatch.setattr(reflection, "stack_weights_near", spy)
    info = {}
    small = reflection.interface_reflectivity(vp, vs, rho, p.theta, p.weights, span=p.span, info=info)
    n_small = sum(seen)
    assert info["near"] > 30 and n_small <= info["near"]
    seen.clear()
    info2 = {}
    got = reflection.interface_reflectivity(*big, p.theta, p.weights, span=p.span, info=info2)
    assert info2["near"] == rep * info["near"]  # every trace's near pairs are counted ...
    assert sum(seen) == n_small  # ... but each distinct pair is integrated once
    assert np.array_equal(got[0], np.tile(small[0], (rep, 1, 1)))
    assert np.array_equal(got[1], np.tile(small[1], (rep, 1, 1))) and got[2] == rep * small[2]
    k = kernels.require("seismic")
    if k is not None:
        for avg in (True, False):
            a = reflection.interface_reflectivity(*big, p.theta, p.weights, "zoeppritz", avg, span=p.span)
            b = reflection.interface_reflectivity(*big, p.theta, p.weights, "zoeppritz", avg, span=p.span,
                                                  kernel=k["zoe_stack"])
            assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]) and a[2] == b[2]
