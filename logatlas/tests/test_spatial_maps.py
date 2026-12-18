"""lateral_trend, Moran's I, declustering and well_spacing."""

from __future__ import annotations

import json

import numpy as np
import pytest

from helpers_spatial import CURVE, clustered_project, layered_field_project, project_of, trend_project, vertical_well
from logatlas.analysis import spatial
from logatlas.api.core import Api


def call(project, method, **params):
    api = Api()
    api.set_project(project)
    return json.loads(api.call(method, json.dumps(params)))


def ok(project, method, **params):
    env = call(project, method, **params)
    assert env["ok"], env["error"]
    return env["result"]


def test_lateral_trend_recovers_planted_gradient():
    r = ok(trend_project(gradient_per_km=0.05, azimuth=60.0), "lateral_trend", variable="mean", curve=CURVE, zone="Z")
    g = r["gradient"]
    assert g["azimuth"] == pytest.approx(60.0, abs=2.0)
    assert g["perKm"] == pytest.approx(0.05, rel=0.05)
    assert r["r2"] > 0.98 and r["pValue"] < 1e-6 and r["n"] == 30
    assert r["moranValues"]["pValue"] < 0.01  # trend = spatial structure
    assert r["moranResiduals"]["pValue"] > 0.05  # nothing left after removing it
    assert r["surface"]["$nd"]["shape"] == [r["grid"]["ny"], r["grid"]["nx"]]
    assert {w["well"] for w in r["wells"]} == {f"T{k:02d}" for k in range(30)}
    q = ok(trend_project(), "lateral_trend", variable="mean", curve=CURVE, zone="Z", order=2, weights="knn", k=4)
    assert len(q["coefficients"]) == 6 and q["gradient"] is None and q["moranValues"]["weights"] == "knn"


def test_lateral_trend_edge_cases():
    few = project_of([vertical_well(f"W{i}", 100.0 * i, 50.0 * i * i, 2000, 2020, 0.5, lambda t: np.full(t.size, 0.2))
                      for i in range(3)])
    env = call(few, "lateral_trend", variable="mean", curve=CURVE, zone="Z")
    assert not env["ok"] and env["error"]["kind"] == "user"
    env = call(trend_project(), "lateral_trend", variable="ntg", zone="Z")
    assert not env["ok"] and env["error"]["kind"] == "user"  # ntg needs net cutoffs
    r = ok(trend_project(), "lateral_trend", variable="ntg", zone="Z", net=[{"curve": CURVE, "min": 0.2}])
    assert r["n"] == 30


def test_morans_i_random_vs_structured():
    rng = np.random.default_rng(0)
    x, y = rng.uniform(0, 1000, (2, 60))
    noise = spatial.morans_i(x, y, rng.normal(size=60))
    smooth = spatial.morans_i(x, y, x / 1000 + 0.05 * rng.normal(size=60))
    assert noise["pValue"] > 0.05 and abs(noise["i"] - noise["expected"]) < 0.1
    assert smooth["pValue"] < 0.01 and smooth["i"] > 0.2
    assert spatial.morans_i(x[:3], y[:3], [1.0, 2.0, 3.0]) is None


def test_declustering_moves_mean_towards_truth():
    p, true_mean = clustered_project()
    for level in ("well", "sample"):
        # default rule: cell size = nominal spacing of the sparse area (stable, conservative)
        r = ok(p, "declustering", curve=CURVE, zone="Z", level=level)
        naive, dec = r["naive"]["mean"], r["declustered"]["mean"]
        assert naive > 0.7  # cluster in the high (east) end
        assert r["choice"] == "spacing"
        assert abs(dec - true_mean) < 0.6 * abs(naive - true_mean)
        assert r["meanSpread"]["min"] == pytest.approx(min(r["declusteredMeans"]))
        # the classic extreme-of-the-curve rule corrects more when clustering is evident
        e = ok(p, "declustering", curve=CURVE, zone="Z", level=level, cellChoice="extreme")
        assert e["choice"] == "min" and abs(e["declustered"]["mean"] - true_mean) < 0.5 * abs(naive - true_mean)
        assert len(r["cellSizes"]) == len(r["declusteredMeans"]) == 25
        assert sum(w["declusteredFraction"] for w in r["wells"]) == pytest.approx(1.0)
        east = [w for w in r["wells"] if int(w["well"][1:]) >= 15]  # the clustered wells
        assert all(w["weightFactor"] < 1 for w in east)
        assert sum(r["histogram"]["declustered"]) == pytest.approx(1.0)
    r = ok(p, "declustering", curve=CURVE, cellSizes=[500, 1000, 2000])
    assert r["level"] == "sample" and len(r["declusteredMeans"]) == 3


def test_declustering_regular_grid_changes_nothing():
    wells = [vertical_well(f"G{i}{j}", 500 + 1000 * i, 500 + 1000 * j, 2000, 2020, 0.5,
                           lambda t, v=float(i + j): np.full(t.size, v)) for i in range(5) for j in range(5)]
    r = ok(project_of(wells), "declustering", curve=CURVE, zone="Z", cellSizes=[1000.0])
    assert r["declustered"]["mean"] == pytest.approx(r["naive"]["mean"])


def test_well_spacing_on_regular_pattern():
    wells = [vertical_well(f"G{i}{j}", 1000.0 * i, 1000.0 * j, 2000, 2020, 0.5, lambda t: np.full(t.size, 0.2))
             for i in range(4) for j in range(3)]
    r = ok(project_of(wells), "well_spacing", zone="Z")
    assert r["n"] == 12
    assert r["nearest"]["min"] == pytest.approx(1000.0) and r["nearest"]["max"] == pytest.approx(1000.0)
    assert r["hullAreaKm2"] == pytest.approx(6.0)
    assert r["wellsPerKm2"] == pytest.approx(2.0)
    assert r["pairwise"]["nPairs"] == 66 and sum(r["pairwise"]["counts"]) == 66
    r_all = ok(project_of(wells), "well_spacing")
    assert r_all["n"] == 12 and "midpoint" in r_all["basis"]
    one = ok(project_of(wells[:1]), "well_spacing", zone="Z")
    assert one["n"] == 1 and one["wellsPerKm2"] is None and one["nearest"]["n"] == 0


def test_every_endpoint_serialises_on_a_field():
    p, _ = layered_field_project(n_wells=20, n_layers=3, seed=11)
    api = Api()
    api.set_project(p)
    calls = [
        ("variogram", {"curve": CURVE, "zone": "Z", "direction": "vertical"}),
        ("variogram", {"curve": CURVE, "zone": "Z", "direction": "horizontal", "azimuth": 30, "nLayers": 3}),
        ("variogram_map", {"curve": CURVE, "zone": "Z", "nLayers": 3}),
        ("anisotropy", {"curve": CURVE, "zone": "Z", "nLayers": 3}),
        ("lateral_trend", {"variable": "mean", "curve": CURVE, "zone": "Z"}),
        ("interpolate_map", {"variable": "mean", "curve": CURVE, "zone": "Z", "maxDistance": 1500}),
        ("declustering", {"curve": CURVE, "zone": "Z"}),
        ("well_spacing", {"zone": "Z"}),
    ]
    for method, params in calls:
        env = json.loads(api.call(method, json.dumps(params)))
        assert env["ok"], (method, env["error"])


# ------------------------------------------- F2: Moran's I of trend residuals
def _design(x, y, order):
    from logatlas.analysis.kriging import _Scaler, poly_terms

    return poly_terms(*_Scaler(x, y)(x, y), order)


def test_residual_moran_expectation_is_cliff_ord():
    from logatlas.analysis.kriging import fit_trend

    rng = np.random.default_rng(3)
    x, y = rng.uniform(0, 5000, 9), rng.uniform(0, 5000, 9)
    xd = _design(x, y, 1)
    r = spatial.morans_i(x, y, fit_trend(x, y, rng.normal(size=9), 1).residuals, design=xd, n_perm=99)
    # the review's configuration: E[I] = -0.214 for plane residuals (raw-data formula: -1/8 = -0.125)
    assert r["expected"] == pytest.approx(-0.2138, abs=1e-3) and r["null"] == "regression residuals"
    # analytic moments agree with the simulated null distribution
    sims = np.array([
        spatial.morans_i(x, y, fit_trend(x, y, rng.normal(size=9), 1).residuals, design=xd, n_perm=1)["i"]
        for _ in range(3000)
    ])
    assert sims.mean() == pytest.approx(r["expected"], abs=0.006)
    assert sims.var() == pytest.approx(r["variance"], rel=0.1)


@pytest.mark.parametrize("order", [1, 2])
def test_residual_moran_test_has_the_nominal_size(order):
    """Under H0 (iid normal errors around a polynomial trend) p <= 0.05 must occur ~5 % of the time.
    The former permutation test rejected in 0 % of 1000 simulations with 9 wells."""
    from logatlas.analysis.kriging import fit_trend

    rng = np.random.default_rng(11 + order)
    x, y = rng.uniform(0, 5000, 12), rng.uniform(0, 5000, 12)
    xd = _design(x, y, order)
    n_sim = 600
    rej = sum(
        spatial.morans_i(x, y, fit_trend(x, y, rng.normal(size=12), order).residuals, design=xd, n_perm=199,
                         seed=s)["pValue"] <= 0.05
        for s in range(n_sim)
    )
    assert 0.025 <= rej / n_sim <= 0.08  # 5 % +- 2.7 binomial standard errors


def test_residual_moran_test_has_power():
    """Correlated residuals (spherical, range 3 km, 20 wells in 5 km): the review measured power 0.17
    for the former permutation test and 0.57 for a correct residual null."""
    from logatlas.analysis.variogram import VariogramModel
    from logatlas.analysis.kriging import fit_trend

    rng = np.random.default_rng(7)
    n = 20
    x, y = rng.uniform(0, 5000, n), rng.uniform(0, 5000, n)
    m = VariogramModel("spherical", 0, 1, 3000)
    chol = np.linalg.cholesky(m.covariance(np.hypot(x[:, None] - x[None], y[:, None] - y[None])) + 1e-9 * np.eye(n))
    xd = _design(x, y, 1)
    new = old = 0
    n_sim = 200
    for s in range(n_sim):
        res = fit_trend(x, y, chol @ rng.normal(size=n), 1).residuals
        new += spatial.morans_i(x, y, res, design=xd, n_perm=199, seed=s)["pValue"] <= 0.05
        old += spatial.morans_i(x, y, res, n_perm=199, seed=s)["pValue"] <= 0.05
    assert new / n_sim > 0.35 and new > 1.8 * old


def test_trend_p_value_is_labelled_indicative():
    """F6: the F-test assumes independent residuals; with few wells it is indicative only."""
    p = trend_project(n_wells=9)
    r = ok(p, "lateral_trend", variable="mean", curve=CURVE, zone="Z")
    assert r["pValueIndicative"] is True and "independent residuals" in r["pValueNote"]
    assert r["moranResiduals"]["null"] == "regression residuals"
    assert r["moranResiduals"]["expected"] < -1 / 8  # plane residuals: below the raw-data -1/(n-1)
    big = ok(trend_project(n_wells=40), "lateral_trend", variable="mean", curve=CURVE, zone="Z")
    assert big["pValueIndicative"] is False


def test_declustering_cell_size_does_not_chase_noise():
    """F7: with few unclustered wells the declustered mean must stay close to the naive mean and warn.
    Picking the extreme of the noisy curve moved it by ~0.16 data standard deviations on average."""
    rng = np.random.default_rng(2)
    shifts_spacing, shifts_extreme = [], []
    for s in range(40):
        xy = rng.uniform(0, 5000, (9, 2))
        vals = rng.normal(0.2, 0.03, 9)
        p = project_of([vertical_well(f"W{i}", x, y, 2000, 2020, 0.5, lambda t, v=v: np.full(t.size, v))
                        for i, ((x, y), v) in enumerate(zip(xy, vals))])
        r = ok(p, "declustering", curve=CURVE, zone="Z")
        e = ok(p, "declustering", curve=CURVE, zone="Z", cellChoice="extreme")
        shifts_spacing.append(abs(r["declustered"]["mean"] - r["naive"]["mean"]) / 0.03)
        shifts_extreme.append(abs(e["declustered"]["mean"] - e["naive"]["mean"]) / 0.03)
        assert any("cannot be told apart" in w for w in r["warnings"])
    assert np.mean(shifts_spacing) < 0.6 * np.mean(shifts_extreme)
    assert np.mean(shifts_spacing) < 0.1
