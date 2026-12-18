"""Kriging / interpolation numerics and the interpolate_map endpoint."""

from __future__ import annotations

import json
import time

import numpy as np
import pytest

from helpers_spatial import CURVE, layered_field_project, project_of, trend_project, vertical_well
from logatlas.analysis import kriging as kr
from logatlas.analysis.variogram import VariogramModel
from logatlas.api.core import Api

EXP = VariogramModel("exponential", 0.0, 2.0, 300.0)


def points(n=12, seed=0):
    rng = np.random.default_rng(seed)
    return rng.uniform(0, 1000, n), rng.uniform(0, 1000, n), rng.normal(size=n)


def test_exact_at_data_points_without_nugget():
    x, y, z = points()
    k = kr.Kriging(x, y, z, EXP)
    est, sd = k.predict(x, y)
    assert np.allclose(est, z, atol=1e-6)
    assert np.all(sd < 1e-3)


def test_weights_sum_to_one_and_constant_is_reproduced():
    x, y, _ = points()
    k = kr.Kriging(x, y, np.full(x.size, 7.5), VariogramModel("spherical", 0.3, 1.0, 400))
    gx, gy = np.random.default_rng(1).uniform(-200, 1200, (2, 50))
    w = k.weights(gx, gy)
    assert np.allclose(w.sum(axis=0), 1.0)
    est, sd = k.predict(gx, gy)
    assert np.allclose(est, 7.5)
    assert np.all(sd > 0)


def test_two_point_system_by_hand():
    s, a, d = 2.0, 300.0, 200.0
    m = VariogramModel("exponential", 0.0, s, a)
    k = kr.Kriging([0.0, d], [0.0, 0.0], [1.0, 3.0], m)
    est, sd = k.predict([d / 2], [0.0])
    c12 = s * np.exp(-3 * d / a)
    c0 = s * np.exp(-3 * (d / 2) / a)
    # symmetric target: weights 1/2, mu = c0 - (s + c12)/2, sigma^2 = s - c0 - mu
    var = s - c0 - (c0 - (s + c12) / 2)
    assert est[0] == pytest.approx(2.0)
    assert sd[0] == pytest.approx(np.sqrt(var))


def test_three_point_system_matches_explicit_solution():
    x = np.array([0.0, 150.0, 40.0])
    y = np.array([0.0, 30.0, 220.0])
    z = np.array([1.0, 2.0, 4.0])
    m = VariogramModel("spherical", 0.1, 1.0, 250.0)
    x0, y0 = 70.0, 60.0
    c = lambda h: m.covariance(h)  # noqa: E731
    d = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])
    lhs = np.ones((4, 4))
    lhs[:3, :3] = c(d)
    lhs[3, 3] = 0.0
    rhs = np.r_[c(np.hypot(x - x0, y - y0)), 1.0]
    sol = np.linalg.solve(lhs, rhs)
    est, sd = kr.Kriging(x, y, z, m).predict([x0], [y0])
    assert est[0] == pytest.approx(sol[:3] @ z, rel=1e-8)
    assert sd[0] ** 2 == pytest.approx(m.sill - sol @ rhs, rel=1e-6)


@pytest.mark.parametrize("order", [0, 1, 2])
def test_dubrule_loo_equals_brute_force(order):
    x, y, z = points(15, seed=3)
    m = VariogramModel("spherical", 0.2, 1.0, 500)
    pred, sd = kr.Kriging(x, y, z, m, order).leave_one_out()
    for i in range(len(z)):
        keep = np.arange(len(z)) != i
        e, s = kr.Kriging(x[keep], y[keep], z[keep], m, order).predict(x[i: i + 1], y[i: i + 1])
        assert pred[i] == pytest.approx(e[0], abs=1e-6)
        assert sd[i] == pytest.approx(s[0], abs=1e-5)


def test_universal_kriging_reproduces_a_plane():
    x, y, _ = points(10, seed=4)
    z = 3.0 + 0.002 * x - 0.001 * y
    gx, gy = np.random.default_rng(5).uniform(-500, 1500, (2, 40))
    est, _ = kr.Kriging(x, y, z, EXP, trend_order=1).predict(gx, gy)
    assert np.allclose(est, 3.0 + 0.002 * gx - 0.001 * gy, atol=1e-6)


def test_anisotropic_kriging_prefers_major_direction():
    m = VariogramModel("spherical", 0, 1, 1000, azimuth=0, ratio=0.2)  # continuous N-S
    k = kr.Kriging([0.0, 300.0], [300.0, 0.0], [1.0, 0.0], m)  # one well north, one east of target
    w = k.weights([0.0], [0.0])[:, 0]
    # east well is beyond the minor range (uncorrelated): OK gives w_north = (1 + C(300 m N-S)) / 2
    assert w[0] == pytest.approx((1 + m.covariance(300.0)) / 2)
    iso = kr.Kriging([0.0, 300.0], [300.0, 0.0], [1.0, 0.0], VariogramModel("spherical", 0, 1, 1000)).weights([0.0], [0.0])
    assert iso[0, 0] == pytest.approx(0.5)


def test_idw_and_nearest():
    x, y, z = points()
    assert np.allclose(kr.idw(x, y, z, x, y), z)
    assert np.allclose(kr.idw(x, y, z, x, y, neighbours=4), z)
    mid = kr.idw([0.0, 10.0], [0.0, 0.0], [0.0, 1.0], [5.0], [0.0])
    assert mid[0] == pytest.approx(0.5)
    assert kr.nearest(x, y, z, x + 0.1, y)[0] == z[0]


def test_grid_convention_and_masks():
    g = kr.make_grid([0.0, 1000.0], [0.0, 500.0], cell_size=100.0, padding=0.0)
    assert (g.nx, g.ny) == (10, 5)
    assert g.x0 == pytest.approx(50.0) and g.y0 == pytest.approx(50.0)  # centre of the SW cell
    gx, gy = g.nodes()
    assert gy[0] == gy[g.nx - 1] == pytest.approx(50.0)  # row 0 is the southern row
    g2 = kr.make_grid([0.0, 1000.0], [0.0, 1000.0], nx=20, ny=10, padding=0.0)
    assert (g2.nx, g2.ny, g2.dx, g2.dy) == (20, 10, 50.0, 100.0)
    g3 = kr.make_grid([0.0, 1000.0], [0.0, 1000.0], padding=0.0)
    assert max(g3.nx, g3.ny) == 100
    m = kr.map_mask(g, np.array([50.0]), np.array([50.0]), max_distance=150.0)
    assert m.shape == (5, 10) and not m[0, 0] and m[4, 9] and m.sum() == 50 - 4  # 4 cell centres within 150 m
    tri = kr.map_mask(g, np.array([0.0, 1000.0, 0.0]), np.array([0.0, 0.0, 500.0]), hull_margin=0.0)
    assert not tri[0, 0] and tri[4, 9]
    assert kr.hull_area([0, 1000, 1000, 0], [0, 0, 1000, 1000]) == pytest.approx(1e6)
    assert kr.hull_area([0, 1, 2], [0, 1, 2]) == 0.0


def test_merge_coincident():
    x = np.array([0.0, 0.3, 500.0, 1000.0, 1000.0])
    y = np.zeros(5)
    z = np.array([1.0, 3.0, 5.0, 2.0, 4.0])
    mx, my, mz, groups = kr.merge_coincident(x, y, z, 1.0)
    assert len(groups) == 3 and sorted(mz.tolist()) == [2.0, 3.0, 5.0]


def test_trend_fit_statistics():
    rng = np.random.default_rng(6)
    x, y = rng.uniform(0, 5000, (2, 40))
    z = 1 + 0.001 * x + rng.normal(scale=0.1, size=40)
    tf = kr.fit_trend(x, y, z, 1)
    gx, gy = tf.gradient()
    assert gx == pytest.approx(0.001, rel=0.05) and abs(gy) < 1e-4
    assert tf.r2 > 0.95 and tf.p_value < 1e-10
    noise = kr.fit_trend(x, y, rng.normal(size=40), 1)
    assert noise.p_value > 0.01


# ------------------------------------------------------------ endpoint
def run(project, **params):
    api = Api()
    api.set_project(project)
    env = json.loads(api.call("interpolate_map", json.dumps(params)))
    return env


def test_interpolate_map_kriging_on_field_is_honest_and_fast():
    p, _ = layered_field_project(n_wells=30, n_layers=1, seed=7)
    t = time.perf_counter()
    env = run(p, variable="mean", curve=CURVE, zone="Z", grid={"nx": 150, "ny": 150})
    elapsed = time.perf_counter() - t
    assert env["ok"], env["error"]
    r = env["result"]
    assert elapsed < 1.0, elapsed
    assert r["grid"]["nx"] == 150 and r["estimate"]["$nd"]["shape"] == [r["grid"]["ny"], 150]
    assert r["std"]["$nd"]["dtype"] == "f4"
    cv = r["crossValidation"]["summary"]
    assert cv["n"] == 30 and 0.4 < cv["msse"] < 2.5 and abs(cv["me"]) < 0.3
    assert r["modelSource"] in ("fitted", "fallback") and r["modelNote"]


def test_interpolate_map_all_algorithms_and_mask():
    p = trend_project()
    for algorithm, extra in (("idw", {"power": 2}), ("nearest", {}), ("trend", {"trendOrder": 1}),
                             ("kriging", {"trendOrder": 1}),
                             ("kriging", {"model": {"type": "spherical", "nugget": 0, "sill": 1e-4, "range": 3000}})):
        env = run(p, variable="mean", curve=CURVE, zone="Z", algorithm=algorithm, hullMargin=200.0, **extra)
        assert env["ok"], (algorithm, env["error"])
        r = env["result"]
        assert r["mask"]["nMasked"] > 0
        assert r["crossValidation"]["summary"]["n"] == 30
        if algorithm == "trend":
            assert r["crossValidation"]["summary"]["rmse"] < 0.005
    env = run(p, variable="thickness", zone="Z", algorithm="idw", crossValidate=False)
    assert env["ok"] and env["result"]["crossValidation"] is None
    assert abs(env["result"]["range"]["mean"] - 30.0) < 0.6


def test_interpolate_map_edge_cases():
    one = project_of([vertical_well("A", 0, 0, 2000, 2050, 0.5, lambda t: np.full(t.size, 0.2))])
    env = run(one, variable="mean", curve=CURVE, zone="Z")
    assert env["ok"] and env["result"]["modelSource"] == "fallback" and env["result"]["crossValidation"] is None
    two = project_of([vertical_well(n, x, 0, 2000, 2050, 0.5, lambda t, v=v: np.full(t.size, v))
                      for n, x, v in (("A", 0, 0.1), ("B", 800, 0.3))])
    r = run(two, variable="mean", curve=CURVE, zone="Z")["result"]
    assert r["crossValidation"]["summary"]["n"] == 2
    # sidetrack sharing the slot: identical location, different value -> averaged, no singular matrix
    st = project_of([vertical_well(n, x, 0, 2000, 2050, 0.5, lambda t, v=v: np.full(t.size, v))
                     for n, x, v in (("A", 0, 0.1), ("A_T2", 0, 0.2), ("B", 800, 0.3), ("C", 400, 900))])
    env = run(st, variable="mean", curve=CURVE, zone="Z")
    assert env["ok"], env["error"]
    r = env["result"]
    assert r["nLocations"] == 3 and r["merged"][0]["wells"] == ["A", "A_T2"] and r["warnings"]
    env = run(st, variable="mean", curve=CURVE, zone="Z", filter={"wells": []})
    assert not env["ok"] and env["error"]["kind"] == "user"
    env = run(st, variable="mean", zone="Z")
    assert not env["ok"] and env["error"]["kind"] == "user"
    env = run(st, variable="mean", curve=CURVE, zone="Z", algorithm="spline")
    assert not env["ok"] and env["error"]["kind"] == "user"


# ------------------------------------------------- F1: numerical safeguards
def _k3_case():
    """The review's case: 9 wells in 2 x 2 km, porosity 0.146-0.226, gaussian model, range 4 km."""
    rng = np.random.default_rng(1)
    x = np.r_[rng.uniform(0, 2000, 8), 1000.0]
    y = np.r_[rng.uniform(0, 2000, 8), 1030.0]
    z = rng.normal(0.2, 0.02, 9)
    gx, gy = np.meshgrid(np.linspace(-500, 2500, 61), np.linspace(-500, 2500, 61))
    return x, y, z, gx.ravel(), gy.ravel()


@pytest.mark.parametrize("rng_m", [1000.0, 2000.0, 4000.0, 10000.0])
def test_gaussian_without_nugget_is_stabilised(rng_m):
    x, y, z, gx, gy = _k3_case()
    k = kr.Kriging(x, y, z, VariogramModel("gaussian", 0.0, 4e-4, rng_m))
    # the nugget actually used is 1 % of the sill, and the caller is told
    assert k.model.nugget == pytest.approx(0.01 * 4e-4) and k.model.sill == 4e-4
    assert k.notes and "nugget raised" in k.notes[0]
    est, _ = k.predict(gx, gy)
    # without the guard: range 4 km gave -13.2 / 5.9 and weights of 214 for data in 0.146-0.226
    assert k.max_abs_weight < 3.0
    assert est.min() > 0.10 and est.max() < 0.29
    assert np.allclose(k.predict(x, y)[0], z, atol=1e-6)  # still exact at the wells


def test_gaussian_with_enough_nugget_is_left_alone():
    x, y, z, _, _ = _k3_case()
    k = kr.Kriging(x, y, z, VariogramModel("gaussian", 0.2, 1.0, 1500.0))
    assert k.model.nugget == 0.2 and not k.notes


def test_singular_system_is_refused():
    x = np.array([0.0, 0.0, 500.0, 900.0])
    y = np.array([0.0, 0.0, 300.0, 50.0])
    with pytest.raises(ValueError, match="numerically singular"):
        kr.Kriging(x, y, np.array([1.0, 2.0, 3.0, 4.0]), VariogramModel("spherical", 0.0, 1.0, 400.0))
    # 1 m apart is fine (condition ~ 800)
    x[1] = 1.0
    assert kr.Kriging(x, y, np.array([1.0, 2.0, 3.0, 4.0]), VariogramModel("spherical", 0.0, 1.0, 400.0)).condition < 1e4


def test_best_fit_never_returns_gaussian_without_nugget():
    from logatlas.analysis.variogram import fit_best, fit_variogram

    h = np.linspace(10, 400, 15)
    true = VariogramModel("gaussian", 0.0, 1.0, 250.0)
    g = true.gamma(h)
    n = np.full(h.size, 100)
    f = fit_variogram(h, g, n, "gaussian")
    assert f.model.nugget >= 0.01 * f.model.sill - 1e-12 and f.model.range == pytest.approx(250, rel=0.05)
    best, fits = fit_best(h, g, n, "best")
    for cand in fits:
        if cand.model.type == "gaussian":
            assert cand.model.nugget >= 0.01 * cand.model.sill - 1e-12


def _gradient_project(values_at):
    xs = np.linspace(0, 3000, 4)
    wells = [
        vertical_well(f"W{i}{j}", x, y, 2000, 2050, 0.5, lambda t, v=values_at(x): np.full(t.size, v))
        for i, x in enumerate(xs) for j, y in enumerate(xs)
    ]
    return project_of(wells)


def test_values_outside_physical_limits_are_flagged_and_clipped():
    # porosity 0.001 at the west edge rising 0.01 per km: a linear trend goes negative in the padding
    p = _gradient_project(lambda x: 0.001 + 0.01 * x / 1000)
    r = run(p, variable="mean", curve=CURVE, zone="Z", algorithm="trend", trendOrder=1)["result"]
    assert r["bounds"]["min"] == 0.0 and r["bounds"]["max"] == 1.0
    assert r["bounds"]["nOutside"] > 0 and not r["bounds"]["clipped"]
    assert r["range"]["min"] < 0
    assert any("below 0" in w and "physical limits" in w for w in r["warnings"])
    c = run(p, variable="mean", curve=CURVE, zone="Z", algorithm="trend", trendOrder=1, clip=True)["result"]
    assert c["bounds"]["clipped"] and c["range"]["min"] == 0.0
    assert c["range"]["max"] == pytest.approx(r["range"]["max"])
    # depth has no physical limit
    d = run(p, variable="top_depth", zone="Z", algorithm="trend", trendOrder=1)["result"]
    assert d["bounds"] is None


# ------------------------------------------- F3: assumed models and calibration
def _few_wells_project(n=7, seed=5):
    rng = np.random.default_rng(seed)
    xy = rng.uniform(0, 4000, (n, 2))
    vals = rng.normal(0.2, 0.03, n)
    return project_of([
        vertical_well(f"W{i}", x, y, 2000, 2050, 0.5, lambda t, v=v: np.full(t.size, v))
        for i, ((x, y), v) in enumerate(zip(xy, vals))
    ]), vals


def test_fallback_model_is_a_warning_and_its_std_is_not_calibrated():
    p, vals = _few_wells_project()
    r = run(p, variable="mean", curve=CURVE, zone="Z")["result"]
    assert r["modelSource"] == "fallback"
    assert any("ASSUMED model" in w and "not calibrated" in w for w in r["warnings"])
    assert r["stdCalibrated"] is False and "assumed" in r["stdNote"]
    # sill = unbiased variance (ddof 1 for ordinary kriging)
    assert r["model"]["sill"] == pytest.approx(np.var(vals, ddof=1), rel=1e-4)


def test_universal_kriging_fallback_sill_uses_ddof_p():
    p, _ = _few_wells_project(n=7, seed=6)
    r = run(p, variable="mean", curve=CURVE, zone="Z", trendOrder=1)["result"]
    pts = np.array([(q["x"], q["y"], q["value"]) for q in r["points"]])
    resid = pts[:, 2] - kr.fit_trend(pts[:, 0], pts[:, 1], pts[:, 2], 1).fitted
    assert r["modelSource"] == "fallback"
    assert r["model"]["sill"] == pytest.approx(resid @ resid / (7 - 3), rel=1e-4)


def test_msse_is_interpreted():
    from logatlas.analysis.spatial import msse_message

    assert "2.3 times too small" in msse_message(5.49)
    assert "1.5 times too large" in msse_message(0.45)
    assert msse_message(1.3) is None


def test_calibrate_std_scales_the_std_by_sqrt_msse_and_leaves_the_estimate():
    p, _ = _few_wells_project(n=9, seed=8)
    a = run(p, variable="mean", curve=CURVE, zone="Z")["result"]
    b = run(p, variable="mean", curve=CURVE, zone="Z", calibrateStd=True)["result"]
    msse = a["crossValidation"]["summary"]["msse"]
    assert b["calibration"]["msseBefore"] == pytest.approx(msse)
    assert b["calibration"]["stdFactor"] == pytest.approx(np.sqrt(msse))
    assert b["crossValidation"]["summary"]["msse"] == pytest.approx(1.0)
    assert b["model"]["sill"] == pytest.approx(a["model"]["sill"] * msse)
    assert b["range"] == pytest.approx(a["range"])
    pa = [q["std"] * np.sqrt(msse) for q in a["crossValidation"]["points"]]
    assert [q["std"] for q in b["crossValidation"]["points"]] == pytest.approx(pa)
    assert b["stdCalibrated"] is True


def test_supplied_model_with_wrong_scale_is_flagged():
    p, vals = _few_wells_project(n=9, seed=8)
    r = run(p, variable="mean", curve=CURVE, zone="Z",
            model={"type": "spherical", "nugget": 0.1, "sill": 1.0, "range": 2000, "units": "nscore"})["result"]
    text = " ".join(r["warnings"])
    assert "nscore units" in text and "times the variance" in text
    ok = run(p, variable="mean", curve=CURVE, zone="Z",
             model={"type": "spherical", "nugget": 0, "sill": float(np.var(vals, ddof=1)), "range": 2000})["result"]
    assert not any("times the variance" in w for w in ok["warnings"])
