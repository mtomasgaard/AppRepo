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
        r = ok(p, "declustering", curve=CURVE, zone="Z", level=level)
        naive, dec = r["naive"]["mean"], r["declustered"]["mean"]
        assert naive > 0.7  # cluster in the high (east) end
        assert abs(dec - true_mean) < 0.5 * abs(naive - true_mean)
        assert r["choice"] == "min"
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
