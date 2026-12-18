"""Variogram numerics and the variogram / variogram_map / anisotropy endpoints."""

from __future__ import annotations

import json

import numpy as np
import pytest

from helpers_spatial import (
    CURVE, ar1_project, horizontal_well, layered_field_project, project_of, vertical_well,
)
from logatlas.analysis import variogram as vg
from logatlas.api.core import Api


def call(project, method, **params):
    api = Api()
    api.set_project(project)
    env = json.loads(api.call(method, json.dumps(params)))
    return env


def ok(project, method, **params):
    env = call(project, method, **params)
    assert env["ok"], env["error"]
    return env["result"]


# ------------------------------------------------------------------ models
@pytest.mark.parametrize("mtype", vg.MODEL_TYPES)
def test_model_values_at_origin_range_and_infinity(mtype):
    m = vg.VariogramModel(mtype, nugget=0.2, sill=1.0, range=100.0)
    assert m.gamma(0.0) == 0.0
    assert m.gamma(1e-9) == pytest.approx(0.2, abs=1e-6)  # nugget jump
    expected_at_range = 1.0 if mtype == "spherical" else 0.2 + 0.8 * (1 - np.exp(-3))  # 95 % of partial sill
    assert m.gamma(100.0) == pytest.approx(expected_at_range)
    assert m.gamma(1e9) == pytest.approx(1.0)
    assert m.covariance(0.0) == pytest.approx(1.0)
    assert np.all(np.diff(m.gamma(np.linspace(0, 300, 50))) >= -1e-12)


def test_anisotropic_reduced_distance():
    m = vg.VariogramModel("spherical", 0, 1, 1000, azimuth=90, ratio=0.5)  # major E-W
    assert m.reduced_distance(100.0, 0.0) == pytest.approx(100.0)
    assert m.reduced_distance(0.0, 100.0) == pytest.approx(200.0)


def test_model_from_dict_validates():
    with pytest.raises(ValueError):
        vg.VariogramModel.from_dict({"type": "cubic", "sill": 1, "range": 1})
    with pytest.raises(ValueError):
        vg.VariogramModel.from_dict({"type": "spherical", "nugget": 2, "sill": 1, "range": 1})


def test_normal_score_is_standard_normal_and_monotone():
    rng = np.random.default_rng(0)
    v = rng.lognormal(size=5000)
    v[::50] = np.nan
    z = vg.normal_score(v)
    ok_ = np.isfinite(v)
    assert np.isnan(z[~ok_]).all()
    assert abs(np.mean(z[ok_])) < 0.01 and abs(np.std(z[ok_]) - 1) < 0.03
    order = np.argsort(v[ok_])
    assert np.all(np.diff(z[ok_][order]) >= 0)


# ------------------------------------------------------- experimental (exact)
def brute_force(x, y, v, groups, edges):
    n = len(v)
    out_n = np.zeros(len(edges) - 1)
    out_g = np.zeros(len(edges) - 1)
    for i in range(n):
        for j in range(i + 1, n):
            if groups[i] != groups[j]:
                continue
            d = np.hypot(x[i] - x[j], y[i] - y[j])
            k = np.searchsorted(edges, d, side="right") - 1
            if 0 <= k < len(edges) - 1:
                out_n[k] += 1
                out_g[k] += 0.5 * (v[i] - v[j]) ** 2
    return out_n, out_g / np.maximum(out_n, 1)


def test_point_pairs_and_binning_match_brute_force():
    rng = np.random.default_rng(1)
    x, y, v = rng.uniform(0, 100, 60), rng.uniform(0, 100, 60), rng.normal(size=60)
    groups = rng.integers(0, 3, 60)
    edges = vg.lag_edges(10.0, 8)
    p = vg.point_pairs(x, y, v, groups)
    h, g, n = vg.bin_pairs(p["d"], p["sq"], edges)
    bn, bg = brute_force(x, y, v, groups, edges)
    assert np.array_equal(n, bn)
    assert np.allclose(np.nan_to_num(g), bg)


def test_series_variogram_matches_pair_loop():
    rng = np.random.default_rng(2)
    a = rng.normal(size=40)
    b = rng.normal(size=25)
    a[[3, 17]] = np.nan
    v = np.r_[a, b]
    xs = np.r_[np.zeros(40), np.linspace(0, 30, 25)]  # 2nd series drifts laterally
    ys = np.zeros(65)
    step, edges, bw = 0.5, vg.lag_edges(1.0, 6), 8.0
    h, g, n = vg.series_variogram(v, xs, ys, [0, 40], step, edges, bw)
    exp_n = np.zeros(6)
    exp_s = np.zeros(6)
    for s0, s1 in ((0, 40), (40, 65)):
        for i in range(s0, s1):
            for j in range(i + 1, s1):
                hh = (j - i) * step
                k = int(np.searchsorted(edges, hh, side="right") - 1)
                if k >= 6 or np.isnan(v[i]) or np.isnan(v[j]) or abs(xs[j] - xs[i]) > bw:
                    continue
                exp_n[k] += 1
                exp_s[k] += 0.5 * (v[i] - v[j]) ** 2
    assert np.array_equal(n, exp_n)
    assert np.allclose(np.nan_to_num(g), exp_s / np.maximum(exp_n, 1))


@pytest.mark.parametrize("mtype", vg.MODEL_TYPES)
def test_fit_recovers_noise_free_model(mtype):
    true = vg.VariogramModel(mtype, 0.1, 1.0, 50.0)
    h = np.linspace(4, 120, 25)
    fit = vg.fit_variogram(h, true.gamma(h), np.full(25, 100), mtype)
    assert fit.model.range == pytest.approx(50.0, rel=0.02)
    assert fit.model.sill == pytest.approx(1.0, rel=0.02)
    assert fit.model.nugget == pytest.approx(0.1, abs=0.02)
    best, fits = vg.fit_best(h, true.gamma(h), np.full(25, 100))
    assert best.model.type == mtype and len(fits) == 3


def test_fit_refuses_with_too_few_lags():
    assert vg.fit_variogram([1, 2], [0.1, 0.2], [100, 100]) is None
    assert vg.fit_variogram([1, 2, 3, 4], [0.1, 0.2, 0.3, 0.4], [100, 5, 5, 5], min_pairs=10) is None


def test_direction_mask():
    dx = np.array([10.0, 0.0, 10.0, -10.0, 0.0])
    dy = np.array([0.0, 10.0, 10.0, 0.5, 0.0])
    m = vg.direction_mask(dx, dy, 90.0, 22.5)
    assert m.tolist() == [True, False, False, True, True]  # E-W pairs (either sign) and coincident


# ------------------------------------------------------------ vertical
def test_vertical_variogram_recovers_exponential_range():
    res = ok(ar1_project(), "variogram", curve=CURVE, direction="vertical")
    m = res["model"]
    assert m["type"] == "exponential"
    assert m["range"] == pytest.approx(10.0, rel=0.2)
    assert m["sill"] == pytest.approx(1.0, rel=0.15)
    assert m["nugget"] < 0.1
    assert res["nWells"] == 30 and res["autoLag"]
    assert len(res["modelCurve"]["h"]) == 100 and res["modelCurve"]["gamma"][0] == 0
    assert len(res["lags"]["h"]) == res["nLags"] and len(res["edges"]) == res["nLags"] + 1


def test_vertical_stratigraphic_and_options():
    p = ar1_project(n_wells=10)
    res = ok(p, "variogram", curve=CURVE, direction="vertical", coordinate="stratigraphic",
             modelType="exponential", lag=1.0, nLags=30, perWell=True, standardize=True)
    assert res["lag"] == 1.0 and not res["autoLag"]
    assert res["model"]["range"] == pytest.approx(10.0, rel=0.25)
    assert res["theoreticalSill"] == 1.0 and res["model"]["sill"] == pytest.approx(1.0, rel=0.15)
    assert len(res["perWell"]) == 10 and len(res["perWell"][0]["gamma"]) == 30
    ns = ok(p, "variogram", curve=CURVE, transform="nscore", fit="none")
    assert ns["model"] is None and ns["variance"] == pytest.approx(1.0, rel=0.1)
    given = ok(p, "variogram", curve=CURVE, model={"type": "exponential", "nugget": 0, "sill": 1, "range": 10})
    assert given["modelSource"] == "given" and given["fitQuality"]["r2"] > 0.8


def test_vertical_excludes_horizontal_hole():
    p = ar1_project(n_wells=8)
    rng = np.random.default_rng(9)
    # white noise (variance 1) in the vertical drop-in, wild values (variance 100) along the lateral
    hw = horizontal_well("H1", 5000, 5000, 45, 1500, 2000.0, 200.0, 0.2,
                         lambda x, y, t: rng.normal(size=x.size) * np.where(x == 5000, 1.0, 10.0))
    p.wells["H1"] = hw
    res = ok(p, "variogram", curve=CURVE, direction="vertical", lag=1.0, nLags=25)
    assert max(res["lags"]["gamma"]) < 1.5  # the lateral never pairs vertically
    assert res["model"]["sill"] == pytest.approx(1.0, rel=0.25)
    assert any("high-angle" in w for w in res["warnings"])


# ------------------------------------------------------------ horizontal
def test_horizontal_variogram_recovers_spherical_range():
    p, true = layered_field_project()
    res = ok(p, "variogram", curve=CURVE, direction="horizontal", zone="Z", modelType="spherical")
    assert res["model"]["range"] == pytest.approx(true.range, rel=0.25)
    assert res["model"]["sill"] == pytest.approx(true.sill, rel=0.25)
    assert res["nWells"] == 50 and res["n"] == 500 and res["nLayers"] == 10
    # pairs only within layers: 10 layers x C(50, 2) pairs at most
    assert sum(res["lags"]["nPairs"]) <= 10 * 50 * 49 // 2


def test_horizontal_well_contributes_lateral_pairs():
    p = project_of([
        horizontal_well("H1", 1000, 1000, 90, 2000, 2000.0, 20.0, 0.5, lambda x, y, t: np.sin(x / 300.0))
    ])
    res = ok(p, "variogram", curve=CURVE, direction="horizontal", nLayers=1, lag=100, nLags=10, fit="none")
    assert res["nWells"] == 1 and sum(res["lags"]["nPairs"]) > 50
    assert any("noisy" in w for w in res["warnings"])


def test_variogram_map_is_point_symmetric():
    p, _ = layered_field_project(n_wells=30, seed=3)
    api = Api()
    api.set_project(p)
    res = api.invoke("variogram_map", curve=CURVE, zone="Z", nLags=6)
    g = res["gamma"].array
    n = res["nPairs"].array
    assert g.shape == (13, 13) and res["grid"]["x0"] == pytest.approx(-6 * res["lag"])
    assert np.array_equal(n, n[::-1, ::-1])
    assert np.allclose(np.nan_to_num(g), np.nan_to_num(g[::-1, ::-1]))


def test_anisotropy_recovers_major_direction():
    p, _ = layered_field_project(n_wells=60, seed=5, model=vg.VariogramModel("spherical", 0, 1, 3000, azimuth=45, ratio=0.33))
    res = ok(p, "anisotropy", curve=CURVE, zone="Z")
    e = res["ellipse"]
    assert res["reliable"], res["reasons"]
    assert abs((e["majorAzimuth"] - 45 + 90) % 180 - 90) < 15
    assert e["majorRange"] == pytest.approx(3000, rel=0.3)
    assert 0.2 < e["ratio"] < 0.5
    assert len(res["directions"]) == 8


def test_anisotropy_isotropic_field_and_unreliable_case():
    p, _ = layered_field_project(n_wells=50)
    res = ok(p, "anisotropy", curve=CURVE, zone="Z")
    assert res["ellipse"]["ratio"] > 0.75
    few, _ = layered_field_project(n_wells=6, n_layers=2)
    res = ok(few, "anisotropy", curve=CURVE, zone="Z")
    assert res["reliable"] is False and res["reasons"]


# ------------------------------------------------------------ edge cases
def test_variogram_edge_cases_are_user_errors():
    single = project_of([vertical_well("A", 0, 0, 2000, 2050, 0.5, lambda t: np.sin(t))])
    env = call(single, "variogram", curve=CURVE, direction="horizontal")
    assert not env["ok"] and env["error"]["kind"] == "user"
    assert ok(single, "variogram", curve=CURVE, direction="vertical")["nWells"] == 1
    nan = project_of([vertical_well("A", 0, 0, 2000, 2050, 0.5, lambda t: np.full(t.size, np.nan))])
    for direction in ("vertical", "horizontal"):
        env = call(nan, "variogram", curve=CURVE, direction=direction)
        assert not env["ok"] and env["error"]["kind"] == "user"
    p, _ = layered_field_project(n_wells=5, n_layers=2)
    env = call(p, "variogram", curve=CURVE, filter={"wells": []})
    assert not env["ok"] and env["error"]["kind"] == "user"
    env = call(p, "variogram", curve="NOPE")
    assert not env["ok"] and env["error"]["kind"] == "user"
    two = project_of([vertical_well(n, x, 0, 2000, 2050, 0.5, lambda t: np.cos(t / 3)) for n, x in (("A", 0), ("B", 500))])
    res = ok(two, "variogram", curve=CURVE, direction="horizontal", nLayers=5, fit="auto")
    assert res["model"] is None and res["warnings"]
    coincident = project_of([vertical_well(n, 100, 100, 2000, 2050, 0.5, lambda t: np.cos(t / 3)) for n in ("A", "B")])
    res = ok(coincident, "variogram", curve=CURVE, direction="horizontal", lag=10, nLags=3, fit="none")
    assert res["lags"]["nPairs"][0] == 10


# ------------------------------------------------- F4: fitting weights and sill
# Drogon Valysar PHIT, vertical, default lags (the review's case): still rising at the last lags
W1_H = np.array([0.2, 0.5, 0.9, 1.3, 1.6, 1.9, 2.3, 2.6, 3.0, 3.4, 3.7, 4.0, 4.4, 4.8, 5.2, 5.5, 5.8, 6.2, 6.5, 6.9,
                 7.3, 7.6, 7.9, 8.3, 8.7])
W1_N = np.array([1950, 1923, 2826, 1844, 1812, 2658, 1732, 1700, 2490, 1620, 1588, 2322, 1508, 2202, 1428, 1396, 2034,
                 1316, 1284, 1866, 1204, 1172, 1698, 1092, 1578])
W1_G = np.array([0.0006, 0.0013, 0.0019, 0.0021, 0.0023, 0.0026, 0.0028, 0.003, 0.0032, 0.0035, 0.0037, 0.004, 0.0043,
                 0.0046, 0.0047, 0.0049, 0.0051, 0.0054, 0.0056, 0.0059, 0.0063, 0.0067, 0.0072, 0.0077, 0.0083])


def test_fit_weights_are_pair_counts():
    assert vg.fit_weights([10, 20, 30]).tolist() == [10.0, 20.0, 30.0]


def test_first_lag_no_longer_decides_the_fit():
    w = vg.fit_weights(W1_N)
    assert w[0] / w.sum() < 0.05  # was 0.76 with N/h^2
    best, _ = vg.fit_best(W1_H, W1_G, W1_N, "best", min_pairs=30)
    q = best.quality()
    # with N/h^2: exponential, unweighted R^2 0.80, model 40 % below the data at the last lags
    assert q["r2Unweighted"] > 0.95 and q["r2"] > 0.95
    assert abs(vg.tail_misfit(best.model, W1_H, W1_G, W1_N)) < 0.15
    assert vg.sill_reached(W1_H, W1_G, W1_N) is False


def test_sill_reached_on_a_plateau():
    h = np.linspace(1, 30, 20)
    m = vg.VariogramModel("spherical", 0.1, 1.0, 10.0)
    noise = np.random.default_rng(0).normal(0, 0.03, h.size)
    assert vg.sill_reached(h, m.gamma(h) + noise, np.full(h.size, 100)) is True
    assert vg.sill_reached(h[:5], m.gamma(h[:5]), np.full(5, 100)) is None


def test_still_rising_variogram_is_reported():
    # a linear drift along depth: the vertical variogram never levels off
    p = project_of([vertical_well(f"W{i}", 100.0 * i, 0, 2000, 2100, 0.5,
                                  lambda t, i=i: 0.1 + 0.001 * (t - 2000) + 0.002 * np.sin(t + i)) for i in range(5)])
    r = ok(p, "variogram", curve=CURVE, zone="Z", lag=2.0, nLags=20)
    assert r["sillReached"] is False
    assert any("still rising" in w for w in r["warnings"])


def test_empty_lags_are_counted_separately():
    assert vg.few_pairs_warning([0, 0, 5, 40]) == "fewer than 30 pairs in 1 of 4 lags; 2 of 4 lags are empty"
    assert vg.few_pairs_warning([40, 50]) is None


# ------------------------------------- F5 / F10: normal scores of the analysed data
def test_normal_score_breaks_ties_at_random_not_in_data_order():
    v = np.r_[np.zeros(200), np.ones(200), np.linspace(2, 3, 100)]
    z = vg.normal_score(v)
    tied = z[:200]
    # data (depth) order used to give strictly increasing scores along the tied run
    assert abs(np.corrcoef(np.arange(200), tied)[0, 1]) < 0.3
    assert tied.max() < z[200:400].min()  # ties stay below the next value
    assert np.array_equal(z, vg.normal_score(v))  # deterministic (fixed seed)


def _dominated_project():
    """Four vertical wells with porosity ~0.10 and one long horizontal well with ~0.25 holding most samples."""
    rng = np.random.default_rng(4)
    wells = [
        vertical_well(f"V{i}", 1000.0 + 600 * i, 1000.0 + 300 * (i % 2), 2000, 2040, 0.2,
                      lambda t, s=i: 0.10 + 0.02 * np.sin(t / 3.0 + s) + 0.005 * rng.normal(size=t.size))
        for i in range(4)
    ]
    wells.append(horizontal_well("H", 1000, 2500, 90, 3000, 2000.0, 40.0, 0.2,
                                 lambda x, y, t: 0.25 + 0.02 * np.sin(x / 200.0)))
    return project_of(wells)


def test_nscore_makes_the_analysed_nodes_and_blocks_standard_normal():
    p = _dominated_project()
    v = ok(p, "variogram", curve=CURVE, zone="Z", transform="nscore")
    assert v["variance"] == pytest.approx(1.0, abs=0.03)  # 0.20 with the former MD-weighted sample pool
    h = ok(p, "variogram", curve=CURVE, zone="Z", direction="horizontal", transform="nscore", nLayers=4)
    assert h["variance"] == pytest.approx(1.0, abs=0.05)  # 1.41 before
    assert any("well H provides" in w for w in h["warnings"])
    m = ok(p, "variogram_map", curve=CURVE, zone="Z", transform="nscore", nLayers=4)
    assert m["variance"] == pytest.approx(1.0, abs=0.05)


def test_samples_outside_the_interpolated_zone_frame_are_counted():
    """F14: a lateral is layered in the zone frame of the steep wells, tied to its own top crossing; samples
    without a defensible position are left out and counted, never forced into the top or bottom layer."""
    from logatlas.analysis import spatial as sp
    from logatlas.model import Filter

    wells = [vertical_well(f"V{i}", 1000.0 * i, 0.0, 2000, 2040, 0.5, lambda t: 0.2 + 0.001 * (t - 2000))
             for i in range(3)]
    # zone entered at 2045 here (deeper than at the steep wells): the lateral sails 10 m below its own top
    wells.append(horizontal_well("H", 500, 500, 90, 1500, 2045.0, 20.0, 0.5, lambda x, y, t: np.full(x.size, 0.25)))
    p = project_of(wells)
    r = ok(p, "variogram", curve=CURVE, zone="Z", direction="horizontal", fit="none")
    assert not [w for w in r["warnings"] if "stratigraphic position" in w]
    prep = sp.prepare_samples(p, CURVE, Filter(zones=["Z"]), zoned_only=True)
    blocks = sp.pseudo_blocks(prep, 10, 50.0)
    hb = blocks[blocks.well == "H"]
    # the lateral sails 10 m below a 40 m zone top: layer 2 of 10 (was forced into layer 9); the build-up is above
    assert hb["layer"].max() == 2 and hb[hb.layer == 2]["n"].sum() > 0.9 * hb["n"].sum()
    # a lateral whose log starts inside the zone (no crossing to tie to) and runs below the steep wells' base
    h2 = horizontal_well("H2", 500, -500, 90, 1500, 2045.0, 20.0, 0.5, lambda x, y, t: np.full(x.size, 0.25))
    h2.data["ZONE"] = 0
    p2 = project_of(wells[:3] + [h2])
    r = ok(p2, "variogram", curve=CURVE, zone="Z", direction="horizontal", fit="none")
    msg = [w for w in r["warnings"] if "no defensible stratigraphic position" in w]
    assert msg and int(msg[0].split()[0]) > 1000
