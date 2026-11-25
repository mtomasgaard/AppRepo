"""The geostatistical core of the modelling engine, on plain lattices (no grid file needed).

Each test demonstrates one statistical claim of docs/modeling.md with a stated tolerance:
ergodic tolerances are for fields a few ranges wide, averaged over several seeds.
"""

from __future__ import annotations

import numpy as np
import pytest

from logatlas.modeling import gaussian as g
from logatlas.modeling import sgs
from logatlas.modeling.simbox import SimBox
from logatlas.modeling.variogram import ModelingError, Variogram

DX, DY, DZ = 50.0, 50.0, 1.0


def box(shape=(64, 64, 24), ui=(1.0, 0.0), uj=(0.0, 1.0)) -> SimBox:
    return SimBox(shape, DX, DY, DZ, ui, uj)


def vario(type_="spherical", nugget=0.0, major=600.0, minor=300.0, vertical=6.0, azimuth=0.0, **kw) -> Variogram:
    return Variogram.from_dict({"type": type_, "nugget": nugget, "majorRange": major, "minorRange": minor,
                                "verticalRange": vertical, "azimuth": azimuth, **kw})


def axis_model(v: Variogram, b: SimBox, axis: int, lags: np.ndarray) -> np.ndarray:
    return v.gamma(lags[:, None] * b.lag_matrix()[:, axis][None, :])


def shifted_gamma(z: np.ndarray, di: int, dj: int) -> float:
    """Experimental variogram of a lattice field for the index lag (di, dj, 0), di, dj >= 0."""
    a = z[di:, dj:, :]
    c = z[: z.shape[0] - di, : z.shape[1] - dj, :]
    return 0.5 * float(np.mean((a - c) ** 2))


# ------------------------------------------------------------- variogram model
def test_range_convention_matches_the_rest_of_the_app():
    """Practical ranges: spherical reaches the sill at the range, exponential and gaussian 95 %."""
    for type_, at_range in (("spherical", 1.0), ("exponential", 0.95), ("gaussian", 0.95)):
        v = vario(type_, major=1000, minor=400, vertical=10, azimuth=90)  # major axis due east
        assert v.gamma(np.array([1000.0, 0.0, 0.0])) == pytest.approx(at_range, abs=3e-3)
        assert v.gamma(np.array([0.0, 400.0, 0.0])) == pytest.approx(at_range, abs=3e-3)
        assert v.gamma(np.array([0.0, 0.0, 10.0])) == pytest.approx(at_range, abs=3e-3)
        # half-way along the minor axis equals half-way along the major axis (geometric anisotropy)
        assert v.gamma(np.array([0.0, 200.0, 0.0])) == pytest.approx(float(v.gamma(np.array([500.0, 0.0, 0.0]))))
    v = vario(nugget=0.25)
    assert v.gamma(np.zeros(3)) == 0.0
    assert v.gamma(np.array([1e-6, 0.0, 0.0])) == pytest.approx(0.25, abs=1e-4)  # the nugget is the jump at the origin


def test_azimuth_is_clockwise_from_north_and_dip_plunges_the_major_axis():
    v = vario(major=1000, minor=100, vertical=5, azimuth=30)
    along = 500.0 * np.array([np.sin(np.radians(30)), np.cos(np.radians(30)), 0.0])
    across = 50.0 * np.array([np.cos(np.radians(30)), -np.sin(np.radians(30)), 0.0])
    assert v.gamma(along) == pytest.approx(float(v.gamma(across)))  # both at half their range
    assert v.gamma(along) == pytest.approx(1.5 * 0.5 - 0.5 * 0.5**3)
    d = vario(major=1000, minor=100, vertical=5, azimuth=0, dip=10)
    down_dip = 1000.0 * np.array([0.0, np.cos(np.radians(10)), np.sin(np.radians(10))])
    assert d.gamma(down_dip) == pytest.approx(1.0)
    assert d.gamma(0.5 * down_dip) == pytest.approx(0.6875)


def test_nested_structures_and_validation():
    v = Variogram.from_dict({
        "type": "spherical", "nugget": 0.1, "majorRange": 200, "minorRange": 200, "verticalRange": 2,
        "nested": [{"type": "exponential", "sill": 0.5, "majorRange": 2000, "minorRange": 1000, "verticalRange": 20}],
    })
    assert [round(s.sill, 6) for s in v.structures] == [0.4, 0.5]
    h = np.array([300.0, 0.0, 0.0])  # beyond the short structure, within the long one (azimuth 0: east = minor)
    expected = 0.1 + 0.4 + 0.5 * (1 - np.exp(-3 * 300 / 1000))
    assert v.gamma(h) == pytest.approx(expected)
    assert Variogram.from_dict(v.to_dict()) == v
    for bad in (
        {"type": "cubic", "majorRange": 1, "verticalRange": 1},
        {"type": "spherical", "majorRange": 100, "minorRange": 200, "verticalRange": 1},
        {"type": "spherical", "majorRange": 100, "verticalRange": 0},
        {"type": "spherical", "nugget": 1.0, "majorRange": 100, "verticalRange": 1},
        {"type": "spherical", "majorRange": 100},
    ):
        with pytest.raises(ModelingError):
            Variogram.from_dict(bad)


# -------------------------------------------------- unconditional simulation
@pytest.mark.parametrize("type_", ["spherical", "exponential", "gaussian"])
def test_unconditional_simulation_reproduces_variogram_and_normal_histogram(type_):
    """FFT moving-average fields have the model variogram in all three directions and an
    N(0, 1) histogram (tolerance: ergodic fluctuation of the mean over 8 seeds)."""
    b = box()
    v = vario(type_, nugget=0.1)  # major (600 m) along J = north, minor (300 m) along I, vertical 6 m
    f = g.GaussianField(b, v)
    assert f.spectrum_clipped < 1e-6 and not f.padding_limited
    seeds = range(8)
    fields = [f.simulate(s) for s in seeds]
    for axis, n_lag in ((0, 8), (1, 14), (2, 8)):
        lags = np.arange(1, n_lag + 1)
        exp = np.mean([g.lattice_variogram(z, None, axis, n_lag)[0] for z in fields], axis=0)
        model = axis_model(v, b, axis, lags)
        assert np.abs(exp - model).max() < 0.06, (type_, axis, exp, model)
    pooled = np.concatenate([z.ravel() for z in fields])
    assert abs(pooled.mean()) < 0.08
    assert pooled.var() == pytest.approx(1.0, abs=0.08)
    q = np.quantile(pooled, [0.1, 0.25, 0.5, 0.75, 0.9])
    assert np.abs(q - np.array([-1.2816, -0.6745, 0.0, 0.6745, 1.2816])).max() < 0.1
    # the first lag carries the nugget: gamma(1 cell) > nugget
    assert g.lattice_variogram(fields[0], None, 0, 1)[0][0] > 0.1


def test_anisotropy_azimuth_on_a_rotated_left_handed_grid():
    """The variogram azimuth is geographic: on a grid rotated 30 degrees whose J axis is
    flipped, the simulated field has its long range along azimuth 60 in map coordinates."""
    rot = np.radians(30)
    ui = (np.cos(rot), np.sin(rot))  # +I points N60E
    uj = (np.sin(rot), -np.cos(rot))  # +J points S30E (left-handed)
    b = box((72, 72, 6), ui, uj)
    v = vario("exponential", major=900, minor=250, vertical=4, azimuth=60)  # major axis = +I direction
    f = g.GaussianField(b, v)
    fields = [f.simulate(s) for s in range(6)]
    lm = b.lag_matrix()
    for di, dj in ((4, 0), (0, 4), (3, 3), (6, 2)):
        exp = np.mean([shifted_gamma(z, di, dj) for z in fields])
        model = float(v.gamma(di * lm[:, 0] + dj * lm[:, 1]))
        assert exp == pytest.approx(model, abs=0.06), (di, dj)
    # 4 cells along I is 200 m along the major axis; along J it is 200 m along the minor axis
    assert float(v.gamma(4 * lm[:, 0])) == pytest.approx(1 - np.exp(-3 * 200 / 900))
    assert float(v.gamma(4 * lm[:, 1])) == pytest.approx(1 - np.exp(-3 * 200 / 250))
    assert b.i_azimuth == pytest.approx(60.0)


def test_same_seed_same_noise_whatever_the_ranges():
    """The white noise of the box does not depend on the padding, so changing a range changes
    the picture continuously (and a fixed seed is reproducible)."""
    b = box((48, 48, 12))
    a = g.GaussianField(b, vario(major=600, minor=300)).simulate(7)
    again = g.GaussianField(b, vario(major=600, minor=300)).simulate(7)
    np.testing.assert_array_equal(a, again)
    near = g.GaussianField(b, vario(major=660, minor=330)).simulate(7)  # another padded lattice
    assert g.GaussianField(b, vario(major=660, minor=330)).padded != g.GaussianField(b, vario(major=600, minor=300)).padded
    assert np.corrcoef(a.ravel(), near.ravel())[0, 1] > 0.97
    other = g.GaussianField(b, vario(major=600, minor=300)).simulate(8)
    assert abs(np.corrcoef(a.ravel(), other.ravel())[0, 1]) < 0.2


def test_lattice_noise_is_white_standard_normal_and_tied_to_position():
    """The position-hashed noise: N(0, 1) moments, no correlation between neighbouring cells
    or between seeds, and unchanged in the box when the padded lattice grows."""
    w = g.lattice_noise(3, (40, 50, 12), (64, 72, 20)).astype(np.float64)
    assert abs(w.mean()) < 0.01 and w.var() == pytest.approx(1.0, abs=0.01)
    assert np.mean(w**4) == pytest.approx(3.0, abs=0.1) and abs(np.mean(w**3)) < 0.05
    for axis in range(3):
        a = np.take(w, range(0, w.shape[axis] - 1), axis=axis)
        b = np.take(w, range(1, w.shape[axis]), axis=axis)
        assert abs(np.corrcoef(a.ravel(), b.ravel())[0, 1]) < 0.01
    other = g.lattice_noise(4, (40, 50, 12), (64, 72, 20))
    assert abs(np.corrcoef(w.ravel(), other.ravel())[0, 1]) < 0.01
    bigger = g.lattice_noise(3, (40, 50, 12), (96, 80, 36))
    np.testing.assert_array_equal(bigger[:40, :50, :12], w[:40, :50, :12].astype(np.float32))
    np.testing.assert_array_equal(bigger[40:52, :50, :12], w[40:52, :50, :12].astype(np.float32))  # near padding too
    np.testing.assert_array_equal(bigger[-8:, :50, :12], w[-8:, :50, :12].astype(np.float32))  # and the wrapped side
    assert abs(np.corrcoef(g.lattice_noise((3, 0, 7), (20, 20, 4), (24, 24, 6)).ravel(),
                           g.lattice_noise((3, 1, 7), (20, 20, 4), (24, 24, 6)).ravel())[0, 1]) < 0.06


def test_ranges_longer_than_the_box_stay_exact():
    """A thin interval (4 layers against a vertical range of 12) and a lateral range longer
    than the box: the lattice is two reaches long, the periodic covariance stays valid (no
    clipped spectrum) and the short-lag variogram is the model's."""
    b = box((32, 32, 4))
    v = vario("spherical", major=2400, minor=2400, vertical=12)
    f = g.GaussianField(b, v)
    assert f.spectrum_clipped < 1e-6 and not f.padding_limited
    assert f.padded[0] >= 96 and f.padded[2] >= 24  # 2 x reach (48 and 12 cells)
    fields = [f.simulate(s) for s in range(300)]
    for axis, n_lag in ((0, 6), (2, 3)):
        exp = np.mean([g.lattice_variogram(z, None, axis, n_lag)[0] for z in fields], axis=0)
        model = axis_model(v, b, axis, np.arange(1, n_lag + 1))
        # one realisation is about one independent sample here: standard error ~ gamma * sqrt(2 / 300)
        assert np.abs(exp - model).max() < 0.07, (axis, exp, model)
    # the box is much smaller than the range: each realisation is nearly a constant, and the
    # variance sits BETWEEN realisations (ergodic fluctuation) - the ensemble is still N(0, 1)
    assert np.mean([z.var() for z in fields]) < 0.5
    assert np.var([z[5, 5, 1] for z in fields]) == pytest.approx(1.0, abs=0.45)
    one = g.GaussianField(box((24, 24, 1)), vario(major=600, minor=600, vertical=7))
    assert one.spectrum_clipped < 1e-6 and one.padded[2] >= 14
    dipping = g.GaussianField(box((24, 24, 6)), vario(major=600, minor=300, vertical=3, dip=3.0))
    assert dipping.spectrum_clipped < 1e-6


def test_padding_is_limited_and_reported_for_very_long_ranges():
    b = box((40, 40, 8))
    f = g.GaussianField(b, vario("exponential", major=50_000, minor=50_000, vertical=500), max_cells=200_000)
    assert f.padding_limited
    assert np.prod(f.padded) <= 200_000
    z = f.simulate(1)
    assert np.isfinite(z).all()
    assert f.info()["spectrumClipped"] >= 0.0


# ---------------------------------------------------------------- conditioning
def _data(b: SimBox, n: int, seed: int = 0):
    rng = np.random.default_rng(seed)
    flat = rng.choice(b.n_cells, n, replace=False)
    return np.column_stack(np.unravel_index(flat, b.shape)), rng.standard_normal(n)


def test_dual_kriging_by_fft_equals_the_direct_solution():
    """The FFT evaluation of simple kriging (unique neighbourhood) equals the textbook dense
    solution with the true (non-periodic) covariance: estimate and kriging variance."""
    b = box((30, 26, 10))
    v = vario("spherical", nugget=0.05, major=500, minor=350, vertical=5, azimuth=20)
    idx, y = _data(b, 60, 1)
    f = g.GaussianField(b, v)
    kr = g.Kriger(f, idx)
    est = kr.estimate(y)
    lm = b.lag_matrix()
    pos = idx @ lm.T
    c_dd = v.correlation(pos[:, None, :] - pos[None, :, :])
    targets = np.array([[0, 0, 0], [15, 13, 5], [29, 25, 9], [10, 3, 7], [4, 20, 2]])
    c0 = v.correlation(pos[:, None, :] - (targets @ lm.T)[None, :, :])
    lam = np.linalg.solve(c_dd, c0)
    np.testing.assert_allclose(est[tuple(targets.T)], lam.T @ y, atol=2e-6)
    np.testing.assert_allclose(kr.variance(targets), 1 - np.einsum("ij,ij->j", lam, c0), atol=2e-6)
    # exact interpolation and zero variance at the data
    np.testing.assert_allclose(est[tuple(idx.T)], y, atol=1e-6)
    assert kr.variance(idx).max() < 1e-6
    # ordinary kriging: dense solution with the unbiasedness constraint
    n = len(y)
    k = np.zeros((n + 1, n + 1))
    k[:n, :n], k[:n, n], k[n, :n] = c_dd, 1.0, 1.0
    sol = np.linalg.solve(k, np.vstack([c0, np.ones((1, len(targets)))]))
    np.testing.assert_allclose(kr.estimate(y, ordinary=True)[tuple(targets.T)], sol[:n].T @ y, atol=2e-6)
    np.testing.assert_allclose(
        kr.variance(targets, ordinary=True), 1 - np.einsum("ij,ij->j", sol[:n], c0) - sol[n], atol=2e-6
    )


def test_conditional_simulation_is_exact_at_data_and_has_the_right_variance():
    """Exact conditioning; unit variance beyond the range of every datum; variance equal to
    the kriging variance in between (checked over 400 realisations)."""
    b = box((40, 40, 8))
    v = vario("spherical", major=400, minor=400, vertical=4)
    idx = np.array([[10, 10, 4], [11, 10, 4], [10, 12, 3], [12, 14, 5]])
    y = np.array([1.5, 1.2, -0.8, 0.3])
    f = g.GaussianField(b, v)
    kr = g.Kriger(f, idx)
    sims = np.stack([kr.condition(f.simulate(s), y) for s in range(400)])
    assert np.abs(sims[:, idx[:, 0], idx[:, 1], idx[:, 2]] - y).max() < 1e-5
    far = sims[:, 34:, 34:, :]  # more than 1 km from the data: beyond the 400 m range
    assert far.var(axis=0).mean() == pytest.approx(1.0, abs=0.05)
    assert abs(far.mean(axis=0).mean()) < 0.05
    near = np.array([[10, 11, 4], [11, 11, 4], [12, 12, 4], [14, 14, 4], [18, 18, 4]])
    kv = kr.variance(near)
    emp = sims[:, near[:, 0], near[:, 1], near[:, 2]].var(axis=0)
    assert kv[0] < 0.5 < kv[-1]  # shrinks towards the data
    np.testing.assert_allclose(emp, kv, atol=0.12)


def test_mean_and_variance_of_realisations_approach_kriging():
    """E[conditional simulation] = simple kriging estimate; Var = kriging variance."""
    b = box((24, 24, 6))
    v = vario("exponential", nugget=0.1, major=500, minor=300, vertical=4, azimuth=45)
    idx, y = _data(b, 25, 3)
    f = g.GaussianField(b, v)
    kr = g.Kriger(f, idx)
    n = 500
    sims = np.stack([kr.condition(f.simulate(s), y) for s in range(n)])
    est = kr.estimate(y)
    var = kr.variance(np.argwhere(np.ones(b.shape, bool))).reshape(b.shape)
    # standard error of a mean of n values with variance <= 1 is <= 1/sqrt(n) = 0.045
    assert np.sqrt(np.mean((sims.mean(axis=0) - est) ** 2)) < 0.045
    assert np.abs(sims.mean(axis=0) - est).max() < 0.2
    assert np.sqrt(np.mean((sims.var(axis=0) - var) ** 2)) < 0.07
    # Monte-Carlo kriging variance agrees with the exact one (relative standard error sqrt(2/60))
    mc = kr.variance_monte_carlo(60, 11)
    assert np.sqrt(np.mean((mc - var) ** 2)) < 0.2
    assert mc[tuple(idx.T)].max() < 1e-6


def test_ordinary_kriging_tends_to_the_data_mean_far_away_and_simple_kriging_to_zero():
    b = box((60, 20, 4))
    v = vario("spherical", major=300, minor=300, vertical=3)
    idx = np.array([[2, 10, 2], [4, 9, 1], [3, 12, 2]])
    y = np.array([1.0, 1.4, 0.9])
    kr = g.Kriger(g.GaussianField(b, v), idx)
    assert abs(kr.estimate(y)[55, 10, 2]) < 1e-6
    assert kr.estimate(y, ordinary=True)[55, 10, 2] == pytest.approx(kr.global_mean(y), abs=1e-6)
    assert 0.9 < kr.global_mean(y) < 1.4


def test_gaussian_model_gets_a_numerical_nugget_and_stays_exact_enough():
    """A gaussian variogram without nugget makes the data matrix numerically singular; the
    engine adds a 1e-4 diagonal term (reported) and the well cells are still reproduced to
    that order before they are overwritten with the data."""
    b = box((30, 30, 8))
    idx = np.array([[10, 10, k] for k in range(8)] + [[20, 12, k] for k in range(8)])
    y = np.sin(np.arange(16) / 2.0)
    f = g.GaussianField(b, vario("gaussian", major=800, minor=800, vertical=6))
    kr = g.Kriger(f, idx)
    assert kr.jitter == pytest.approx(1e-4)
    z = kr.condition(f.simulate(1), y)
    assert np.abs(z[tuple(idx.T)] - y).max() < 0.05
    assert g.Kriger(g.GaussianField(b, vario("gaussian", nugget=0.01, major=800, minor=800, vertical=6)), idx).jitter == pytest.approx(1e-8)


def test_too_many_conditioning_cells_is_a_user_error(monkeypatch):
    monkeypatch.setattr(g, "MAX_DATA", 10)
    b = box((20, 20, 4))
    idx, _ = _data(b, 11)
    with pytest.raises(ModelingError, match="conditioning cells"):
        g.Kriger(g.GaussianField(b, vario()), idx)


# -------------------------------------------------------------- other algorithms
def test_moving_average_is_exact_at_data_bounded_and_falls_back_far_away():
    b = box((40, 40, 6))
    v = vario(major=500, minor=250, vertical=3)
    idx = np.array([[5, 5, 2], [8, 9, 3], [6, 12, 1]])
    y = np.array([1.0, -2.0, 0.5])
    est, informed = g.moving_average(b, v, idx, y, power=2.0, radius=2.0, fallback=7.0)
    np.testing.assert_allclose(est[tuple(idx.T)], y)
    assert est[informed].min() >= -2.0 - 1e-9 and est[informed].max() <= 1.0 + 1e-9
    assert not informed[39, 39, 5] and est[39, 39, 5] == 7.0
    # anisotropy: 4 cells along the major axis (north, +J) weigh like 2 cells along the minor axis
    one = np.array([[20, 20, 3]])
    w, _ = g.moving_average(b, v, np.vstack([one, [[20, 24, 3]], [[22, 20, 3]]]), np.array([0.0, 1.0, -1.0]))
    assert abs(w[20, 22, 3] - 0.5) < 0.2 and abs(w[21, 20, 3] + 0.5) < 0.2


def test_sequential_gaussian_simulation_samples_the_same_law():
    """The reference SGS and the FFT method draw from the same multi-Gaussian law: exact data,
    same mean field (the kriging estimate) and the same variogram, within sampling error."""
    b = box((20, 20, 5))
    v = vario("spherical", major=350, minor=350, vertical=3)
    idx, y = _data(b, 12, 5)
    f = g.GaussianField(b, v)
    kr = g.Kriger(f, idx)
    n = 60
    s_sims = np.stack([sgs.simulate(b, v, idx, y, seed=s) for s in range(n)])
    f_sims = np.stack([kr.condition(f.simulate(s), y) for s in range(n)])
    assert np.abs(s_sims[:, idx[:, 0], idx[:, 1], idx[:, 2]] - y).max() < 1e-6
    est = kr.estimate(y)
    assert np.sqrt(np.mean((s_sims.mean(axis=0) - est) ** 2)) < 2.0 / np.sqrt(n)
    for axis, lags in ((0, 5), (2, 3)):
        gs = np.mean([g.lattice_variogram(z, None, axis, lags)[0] for z in s_sims], axis=0)
        gf = np.mean([g.lattice_variogram(z, None, axis, lags)[0] for z in f_sims], axis=0)
        assert np.abs(gs - gf).max() < 0.08, (axis, gs, gf)
    assert s_sims.var(axis=0).mean() == pytest.approx(f_sims.var(axis=0).mean(), abs=0.08)


def test_sgs_refuses_large_boxes():
    with pytest.raises(ModelingError, match="reference implementation"):
        sgs.simulate(box((80, 80, 30)), vario(), np.zeros((0, 3), int), np.zeros(0), 1)


def _axis_gamma(fields, axis, lags):
    return np.mean([g.lattice_variogram(z, None, axis, max(lags))[0][np.asarray(lags) - 1] for z in fields], axis=0)


def test_cosimulation_residual_makes_the_property_follow_the_entered_variogram():
    """F3 of the review: with Y1 = rho Y2 + sqrt(1 - rho^2) R, R used to carry the ENTERED
    variogram, so Y1 followed rho^2 gamma_2 + (1 - rho^2) gamma_entered. A Petrel / RMS user
    enters the property's variogram; the residual now gets C_R = (C_1 - rho^2 C_2) / (1 - rho^2)."""
    bx = SimBox((64, 64, 6), 50.0, 50.0, 1.0, (1.0, 0.0), (0.0, 1.0))
    sec = Variogram.from_dict({"type": "spherical", "majorRange": 1500, "minorRange": 1500, "verticalRange": 3})
    entered = Variogram.from_dict({"type": "spherical", "majorRange": 600, "minorRange": 600, "verticalRange": 3,
                                   "nested": [{"type": "spherical", "sill": 0.5, "majorRange": 1500, "minorRange": 1500, "verticalRange": 3}]})
    rho, lags = 0.6, [1, 2, 4, 8, 12, 16]
    want = entered.gamma(np.asarray(lags)[:, None] * bx.lag_matrix()[:, 0][None, :])
    mask = np.ones(bx.shape, dtype=bool)
    new, old = [], []
    for s in range(12):
        y2 = g.GaussianField(bx, sec).simulate(100 + s).astype(float)
        y2 = (y2 - y2.mean()) / y2.std()
        res = g.ResidualField(bx, entered, y2, mask, rho)
        # admissible in theory (C_1 - rho^2 C_2 is a covariance); what is clipped is the sampling
        # noise of the experimental C_2 of one finite field
        assert res.spectrum_clipped < 0.3
        new.append(rho * y2 + np.sqrt(1 - rho**2) * res.simulate(s))
        old.append(rho * y2 + np.sqrt(1 - rho**2) * g.GaussianField(bx, entered).simulate(s))
        if s == 0:  # the curve reported to the QC is the entered one when admissible
            np.testing.assert_allclose(res.expected_gamma(0, np.asarray(lags)), want, atol=0.04)
    got_new, got_old = _axis_gamma(new, 0, lags), _axis_gamma(old, 0, lags)
    np.testing.assert_allclose(got_new, want, atol=0.06)
    assert np.abs(got_old - want).max() > 0.08  # the old meaning: pulled towards the secondary
    assert np.mean([z.std() for z in new]) == pytest.approx(1.0, abs=0.06)


def test_cosimulation_with_an_inadmissible_variogram_is_projected_and_reported():
    """A short entered range against a long-range secondary at high rho cannot be honoured:
    the property's variogram must stay above rho^2 gamma_2. The closest admissible residual is
    used, the clipped share is reported, and the expected curve is what the field follows."""
    bx = SimBox((64, 64, 4), 50.0, 50.0, 1.0, (1.0, 0.0), (0.0, 1.0))
    sec = Variogram.from_dict({"type": "spherical", "majorRange": 2500, "minorRange": 2500, "verticalRange": 3})
    entered = Variogram.from_dict({"type": "spherical", "majorRange": 250, "minorRange": 250, "verticalRange": 3})
    rho, lags = 0.8, [1, 2, 4, 8, 12]
    fields, exp = [], []
    for s in range(8):
        y2 = g.GaussianField(bx, sec).simulate(200 + s).astype(float)
        y2 = (y2 - y2.mean()) / y2.std()
        res = g.ResidualField(bx, entered, y2, np.ones(bx.shape, dtype=bool), rho)
        assert res.spectrum_clipped > 0.5
        fields.append(rho * y2 + np.sqrt(1 - rho**2) * res.simulate(s))
        exp.append(res.expected_gamma(0, np.asarray(lags)))
    exp = np.mean(exp, axis=0)
    np.testing.assert_allclose(_axis_gamma(fields, 0, lags), exp, atol=0.05)
    want = entered.gamma(np.asarray(lags)[:, None] * bx.lag_matrix()[:, 0][None, :])
    assert (want - exp).max() > 0.3  # far from the entered model, and the QC says so
