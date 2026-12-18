"""Fitting saturation-height functions: parameter recovery from synthetic wells with a known
truth, the alternative functions, robustness, the geometry filter, the FWL scan and the wire."""

from __future__ import annotations

import numpy as np
import pytest

from helpers_saturation import (
    CONTACTS, FWL, G, J_BAR, RHO_O, RHO_W, SIGMA_OW, TRUTH, call, decode, fail, make_api, make_project, true_sw,
)
from logatlas.model import Filter
from logatlas.saturation import functions as fx
from logatlas.saturation.analysis import FitSpec, analyse, build_table, fwl_scan, simplified_j
from logatlas.saturation.contacts import ContactModel
from logatlas.saturation.model import RockTyping, SaturationModel

CM = ContactModel.from_dict(CONTACTS)
BY_FACIES = RockTyping("curve", "FACIES")


def spec(function="leverett_j", rock=BY_FACIES, **options) -> FitSpec:
    return FitSpec("SW", "PHIT", "KLOGH", function, rock, False, fx.FitOptions(**options))


def group(result: dict, code: int) -> dict:
    return next(g for g in result["groups"] if g["code"] == code)


# ------------------------------------------------------------- function maths
def test_power_law_curve_and_entry_clip():
    fn = fx.get_function("leverett_j")
    p = {"a": 0.3, "b": -0.45, "swirr": 0.05}
    j = np.array([-1.0, 0.0, 0.01, 1.0, 100.0])
    sw = fn.sw(p, j)
    assert sw[0] == 1.0 and sw[1] == 1.0  # at and below the FWL
    assert sw[2] == 1.0  # below the entry value the rock stays water-filled
    assert sw[3] == pytest.approx(0.05 + 0.95 * 0.3)
    assert sw[4] == pytest.approx(0.05 + 0.95 * 0.3 * 100**-0.45)
    d = fn.derived(p)
    # entry J: Sw* = 1  <=>  J = a^(-1/b); the 'J = a Sw^b' spelling has a' = entry, b' = 1/b
    assert d["entry"] == pytest.approx(0.3 ** (1 / 0.45)) and d["bInverse"] == pytest.approx(-1 / 0.45)
    assert fn.sw(p, np.array([d["entry"] * 1.0001]))[0] < 1.0 <= fn.sw(p, np.array([d["entry"] * 0.9999]))[0]
    with pytest.raises(ValueError, match="negative"):
        fn.check({"a": 0.3, "b": 0.5})


def test_two_spellings_of_the_j_function_are_one_curve():
    fn = fx.get_function("leverett_j")
    p = {"a": 0.3, "b": -0.45, "swirr": 0.0}
    d = fn.derived(p)
    sw = np.linspace(0.05, 0.99, 30)
    j_from_inverse = d["aInverse"] * sw ** d["bInverse"]  # J = a' Sw^b'
    np.testing.assert_allclose(fn.sw(p, j_from_inverse), sw, rtol=1e-10)


def test_simplified_j_conversion_matches_the_definition():
    # J = kappa * h * sqrt(k/phi) for a single-fluid column
    cm = CM.resolved()[0]
    m = SaturationModel("leverett_j")
    p = {"a": 0.3, "b": -0.45, "swirr": 0.0}
    s = simplified_j(m, p, cm, "oil")
    assert s["kappa"] == pytest.approx(J_BAR * (RHO_W - RHO_O) * G / 1e5 / SIGMA_OW, rel=1e-12)
    h, rq = 40.0, 55.0
    j = s["kappa"] * h * rq
    assert s["a"] * (h * rq) ** s["b"] == pytest.approx(p["a"] * j ** p["b"], rel=1e-12)
    assert s["aInverse"] == pytest.approx(fx.get_function("leverett_j").derived(p)["entry"] / s["kappa"])


def test_other_functions_evaluate_as_documented():
    h = np.array([0.0, 2.0, 50.0])
    phi = np.array([0.2, 0.2, 0.2])
    cuddy = fx.get_function("cuddy").sw({"a": 0.2, "b": -0.4}, h, phi)
    np.testing.assert_allclose(cuddy, [1.0, min(1.0, 0.2 * 2**-0.4 / 0.2), 0.2 * 50**-0.4 / 0.2])
    sh = fx.get_function("skelt_harrison").sw({"A": 0.9, "B": 10.0, "C": 1.2, "D": 0.5}, h)
    assert sh[0] == 1.0 and sh[2] == pytest.approx(1 - 0.9 * np.exp(-((10 / 50.5) ** 1.2)))
    th = fx.get_function("thomeer").sw({"pd": 0.1, "g": 0.3, "swirr": 0.1}, np.array([0.05, 0.1, 1.0]))
    assert th[0] == 1.0 and th[1] == 1.0 and th[2] == pytest.approx(1 - 0.9 * np.exp(-0.3 / 1.0))
    bc = fx.get_function("brooks_corey")
    d = bc.derived({"a": 0.05, "b": -0.8, "swirr": 0.1})
    assert d["lambda"] == pytest.approx(0.8) and d["entryPressure"] == pytest.approx(0.05 ** (1 / 0.8))
    assert bc.sw({"a": 0.05, "b": -0.8, "swirr": 0.1}, np.array([d["entryPressure"] * 4]))[0] == pytest.approx(0.1 + 0.9 * 4**-0.8)


# ------------------------------------------------------------------ recovery
@pytest.mark.parametrize("regression", ["nonlinear", "sw_on_x", "x_on_sw", "rma"])
def test_noise_free_truth_is_recovered_exactly_by_every_regression(regression):
    project = make_project(noise=0.0)
    out = analyse(project, CM, spec(regression=regression, swirr=None), Filter())
    r = out["result"]
    for code, (a, b, swirr) in TRUTH.items():
        p = group(r, code)["params"]
        assert p["b"] == pytest.approx(b, abs=0.01) and p["a"] == pytest.approx(a, rel=0.03)
        assert p["swirr"] == pytest.approx(swirr, abs=0.01)
    assert r["overall"]["rmse"] < 2e-3 and r["overall"]["hcpvRatio"] == pytest.approx(1.0, abs=2e-3)
    # the tight facies has no hydrocarbon: no curve, constant Sw = 1
    shale = group(r, 3)
    assert shale["ok"] is False and shale["params"] is None and shale["constant"] == pytest.approx(1.0)


def test_noisy_data_recovers_parameters_within_noise():
    project = make_project(noise=0.03, seed=7, n_wells=8)
    out = analyse(project, CM, spec(swirr=None), Filter())
    r = out["result"]
    for code, (a, b, swirr) in TRUTH.items():
        p = group(r, code)["params"]
        assert p["b"] == pytest.approx(b, abs=0.06), (code, p)
        assert p["a"] == pytest.approx(a, rel=0.15), (code, p)
        assert p["swirr"] == pytest.approx(swirr, abs=0.04), (code, p)
        assert group(r, code)["stats"]["rmse"] == pytest.approx(0.03, abs=0.006)  # the fit is as good as the noise allows
    assert abs(r["overall"]["bias"]) < 0.003 and r["overall"]["hcpvRatio"] == pytest.approx(1.0, abs=0.01)
    # predictions against the noise-free truth are much closer than the noise
    t = out["table"]
    truth = true_sw(t.s["TVDSS"], t.perm, t.phi, t.code)
    m = out["scored"]
    assert np.sqrt(np.mean((out["prediction"][m] - truth[m]) ** 2)) < 0.006


def test_fitted_swirr_is_robust_to_a_log_clipped_at_zero_and_log_log_bias_has_a_known_direction():
    """F4: one sample reading Sw = 0 used to force Swirr = 0 in every log-log regression."""
    rng = np.random.default_rng(3)
    fn = fx.FUNCTIONS["sw_height"]
    a, b, swirr = 0.9, -0.5, 0.1
    h = rng.uniform(0.2, 80.0, 4000)
    truth = swirr + (1 - swirr) * np.minimum(1, a * h**b)
    sw = np.clip(truth + rng.normal(0, 0.03, h.size), 0.0, 1.0)
    sw[0] = 0.0  # a noisy log clipped at zero
    phi, w = np.full(h.size, 0.2), np.ones(h.size)

    def hc_error(p):
        return float(np.mean(1 - fn.sw(p, h)) / np.mean(1 - truth) - 1)

    errors = {}
    for reg in ("nonlinear", "sw_on_x", "x_on_sw", "rma"):
        r = fx.fit(fn, h, sw, phi, w, fx.FitOptions.from_dict({"regression": reg, "swirr": "fit"}))
        assert r.ok and r.params["swirr"] == pytest.approx(swirr, abs=0.01), (reg, r.params)
        if reg != "nonlinear":
            assert "non-linear least squares" in r.message
        errors[reg] = hc_error(r.params)
    assert abs(errors["nonlinear"]) < 1e-3
    # error-in-Sw line: too much hydrocarbon; error-in-height line: too little; RMA in between
    assert errors["sw_on_x"] > 0.002 and errors["x_on_sw"] < -0.008 and errors["x_on_sw"] < errors["rma"] < errors["sw_on_x"]
    # a fit whose Swirr ends at the lower bound says so
    below_power_law = np.clip(np.minimum(1, a * h**b) - 0.03, 0, 1)  # would need a negative Swirr
    r = fx.fit(fn, h, below_power_law, phi, w, fx.FitOptions.from_dict({"swirr": "fit"}))
    assert r.ok and r.params["swirr"] <= 1e-6 and "lower bound 0" in r.message


def test_fixed_swirr_and_log_log_regressions_differ_only_with_noise():
    project = make_project(noise=0.03, seed=3, n_wells=8)
    slopes = {}
    for reg in ("sw_on_x", "x_on_sw", "rma"):
        r = analyse(project, CM, spec(regression=reg, swirr=0.05), Filter(discrete={"FACIES": [1]}))["result"]
        slopes[reg] = group(r, 1)["params"]["b"]
        assert group(r, 1)["params"]["swirr"] == 0.05
    # error-in-Sw regression is the flattest, error-in-J the steepest, RMA in between
    assert abs(slopes["sw_on_x"]) < abs(slopes["rma"]) < abs(slopes["x_on_sw"])
    # here all the noise is in Sw, so regressing Sw on J is the least biased of the three (not unbiased: the
    # swMax cut truncates the response variable); the other two overshoot the slope
    assert slopes["sw_on_x"] == pytest.approx(TRUTH[1][1], abs=0.05)
    assert abs(slopes["x_on_sw"] - TRUTH[1][1]) > abs(slopes["sw_on_x"] - TRUTH[1][1])


def test_one_function_for_all_rock_is_worse_than_per_facies():
    project = make_project(noise=0.01, seed=2)
    one = analyse(project, CM, spec(rock=RockTyping("all")), Filter(discrete={"FACIES": [1, 2]}))["result"]
    per = analyse(project, CM, spec(), Filter(discrete={"FACIES": [1, 2]}))["result"]
    assert per["overall"]["rmse"] < 0.5 * one["overall"]["rmse"]
    assert len(per["groups"]) == 2 and len(one["groups"]) == 1 and one["groups"][0]["label"] == "All"
    # permeability classes as rock types: two classes, split near the gap between the facies
    classes = analyse(project, CM, spec(rock=RockTyping("permClass", edges=[20.0])),
                      Filter(discrete={"FACIES": [1, 2]}))["result"]
    assert {g["label"] for g in classes["groups"]} == {"k < 20 mD", "k >= 20 mD"}
    assert classes["overall"]["rmse"] < one["overall"]["rmse"]


def test_robust_fit_ignores_a_bad_interval_and_binning_works():
    project = make_project(noise=0.01, seed=4, n_wells=6)
    df = project.wells["V1"].data
    bad = (df["FACIES"] == 1) & (df["TVDSS"] < 2030)
    df.loc[bad, "SW"] = 0.9  # an interval of nonsense Sw high in the column
    flt = Filter(discrete={"FACIES": [1]})
    robust = group(analyse(project, CM, spec(swirr=0.05), flt)["result"], 1)["params"]
    plain = group(analyse(project, CM, spec(swirr=0.05, robust=False), flt)["result"], 1)["params"]
    a, b, _ = TRUTH[1]
    assert abs(robust["b"] - b) < abs(plain["b"] - b) and robust["b"] == pytest.approx(b, abs=0.03)
    binned = group(analyse(make_project(noise=0.02, seed=5), CM, spec(swirr=0.05, bins=20), flt)["result"], 1)
    assert binned["params"]["b"] == pytest.approx(b, abs=0.04) and binned["nFit"] <= 20


def synthetic_height_data(fn_id: str, params: dict, noise: float, seed: int = 0):
    rng = np.random.default_rng(seed)
    h = rng.uniform(0.2, 120.0, 4000)
    phi = np.clip(rng.normal(0.2, 0.04, h.size), 0.05, 0.35)
    fn = fx.get_function(fn_id)
    x = h if fn.predictor == "H" else h * (RHO_W - RHO_O) * G / 1e5
    sw = np.clip(fn.sw(params, x, phi) + rng.normal(0, noise, h.size), 0.0, 1.0)
    return fn, x, sw, phi


@pytest.mark.parametrize("fn_id, truth, tolerance", [
    ("cuddy", {"a": 0.12, "b": -0.35}, {"a": 0.02, "b": 0.03}),
    ("skelt_harrison", {"A": 0.85, "B": 12.0, "C": 1.1, "D": 0.0}, {"A": 0.03, "B": 2.5, "C": 0.2, "D": 1.5}),
    ("thomeer", {"pd": 0.02, "g": 0.25, "swirr": 0.1}, {"pd": 0.006, "g": 0.06, "swirr": 0.04}),
    ("brooks_corey", {"a": 0.08, "b": -0.9, "swirr": 0.12}, {"a": 0.02, "b": 0.12, "swirr": 0.03}),
    ("sw_height", {"a": 1.5, "b": -0.6, "swirr": 0.1}, {"a": 0.3, "b": 0.08, "swirr": 0.03}),
])
def test_alternative_functions_recover_their_parameters(fn_id, truth, tolerance):
    fn, x, sw, phi = synthetic_height_data(fn_id, truth, noise=0.02)
    res = fx.fit(fn, x, sw, phi, np.ones(x.size), fx.FitOptions(swirr=None))
    assert res.ok, res.message
    for name, tol in tolerance.items():
        assert res.params[name] == pytest.approx(truth[name], abs=tol), (name, res.params)
    assert np.sqrt(np.mean((fn.sw(res.params, x, phi) - sw) ** 2)) < 0.025


def test_cuddy_log_log_regression_is_exact_without_noise():
    fn, x, sw, phi = synthetic_height_data("cuddy", {"a": 0.12, "b": -0.35}, noise=0.0)
    keep = sw < 0.999
    res = fx.fit(fn, x[keep], sw[keep], phi[keep], np.ones(keep.sum()), fx.FitOptions(regression="sw_on_x"))
    assert res.params["a"] == pytest.approx(0.12, rel=1e-6) and res.params["b"] == pytest.approx(-0.35, abs=1e-6)
    assert res.r2_log == pytest.approx(1.0, abs=1e-9)


def test_degenerate_inputs_are_reported_not_fitted():
    fn = fx.get_function("leverett_j")
    few = fx.fit(fn, [1.0, 2.0], [0.5, 0.4], [0.2, 0.2], [1.0, 1.0])
    assert not few.ok and "Too few" in few.message
    wet = fx.fit(fn, np.linspace(1, 50, 40), np.ones(40), np.full(40, 0.2), np.ones(40))
    assert not wet.ok and "swMax" in wet.message
    x = np.linspace(1, 50, 60)
    rising = fx.fit(fn, x, np.clip(0.1 + 0.01 * x, 0, 0.9), np.full(60, 0.2), np.ones(60), fx.FitOptions(regression="sw_on_x"))
    assert not rising.ok and "does not fall" in rising.message


# ----------------------------------------------------------- data selection
def test_samples_below_contact_and_near_it_do_not_calibrate():
    project = make_project(noise=0.0)
    t = build_table(project, CM, spec(), Filter())
    assert not t.used[t.s["TVDSS"].to_numpy() >= FWL].any()
    assert t.used.sum() > 0 and (t.col.height[t.used] > 0).all()
    s2 = spec()
    s2.h_min = 10.0
    t2 = build_table(project, CM, s2, Filter())
    assert t2.used.sum() < t.used.sum() and (t2.col.height[t2.used] > 10.0).all()
    # an OWC above the FWL takes the interval between them out of the calibration
    cm_owc = ContactModel.from_dict({"default": {**CONTACTS["default"], "owc": FWL - 5.0}})
    t3 = build_table(project, cm_owc, spec(), Filter())
    assert (t3.col.height[t3.used] > 5.0).all()


def test_geometry_filter_removes_the_lateral_and_reports_its_effect():
    project = make_project(noise=0.01, seed=6, lateral_bias=0.12)
    api = make_api(project)
    args = dict(function="leverett_j", rockType={"by": "curve", "curve": "FACIES"}, contacts=CONTACTS,
                fit={"swirr": 0.05})
    everything = call(api, "sat_fit", **args, filter={"discrete": {"FACIES": [1]}})
    filtered = call(api, "sat_fit", **args, filter={"discrete": {"FACIES": [1]}, "cutoffs": [{"curve": "INCL", "max": 60}]})
    assert everything["filterEffect"] is None
    fe = filtered["filterEffect"]
    assert fe["cutoffs"] == [{"curve": "INCL", "min": None, "max": 60}]
    assert fe["nUsedWithout"] - fe["nUsedWith"] == 1200  # the lateral's samples
    # the removed lateral reads 0.12 s.u. wetter than the function calibrated on the vertical wells
    assert fe["removedSamples"]["n"] == 1200 and fe["removedSamples"]["bias"] == pytest.approx(-0.12, abs=0.01)
    a, b, _ = TRUTH[1]
    with_cut = group(filtered, 1)["params"]
    without = group(everything, 1)["params"]
    assert with_cut["b"] == pytest.approx(b, abs=0.02) and with_cut["a"] == pytest.approx(a, rel=0.05)
    assert abs(without["a"] - a) > abs(with_cut["a"] - a)  # the biased lateral drags the curve
    assert fe["withoutCutoffs"]["rmse"] > 2 * fe["withCutoffs"]["rmse"]
    # the lateral's placement uncertainty turns into a saturation uncertainty
    pos = everything["position"]
    assert pos["tvdUncP90"] > filtered["position"]["tvdUncP90"] and pos["swSigmaMean"] > 0
    # thickness (tvd) weighting stops the lateral from dominating even without the cutoff
    tvd = call(api, "sat_fit", **args, filter={"discrete": {"FACIES": [1]}, "weighting": "tvd"})
    assert abs(group(tvd, 1)["params"]["a"] - a) < abs(without["a"] - a)


# ------------------------------------------------------------------ FWL scan
def test_fwl_scan_finds_the_contact():
    project = make_project(noise=0.02, seed=8, n_wells=6)
    start = ContactModel.from_dict({"default": {**CONTACTS["default"], "fwl": FWL + 15.0}})  # a wrong first guess
    refit = fwl_scan(project, start, spec(swirr=None), Filter(discrete={"FACIES": [1, 2]}), "region", FWL - 20, FWL + 20, 41)
    unit = refit["units"][0]
    assert refit["mode"] == "refit" and unit["bestFwl"] == pytest.approx(FWL, abs=2.0) and not unit["atEdge"]
    # with the functions held fixed the minimum is sharp
    model = analyse(project, CM, spec(swirr=None), Filter())["model"]
    fixed = fwl_scan(project, start, spec(), Filter(), "region", FWL - 20, FWL + 20, 41, model)
    assert fixed["mode"] == "fixed" and fixed["units"][0]["bestFwl"] == pytest.approx(FWL, abs=1.0)


def test_fwl_scan_by_well_separates_a_block_with_another_contact():
    project = make_project(noise=0.01, seed=9, n_wells=4, fwl_by_well={"V3": FWL - 12.0})
    model = analyse(project, CM, spec(swirr=None), Filter(wells=["V1", "V2", "V4"]))["model"]
    scan = fwl_scan(project, CM, spec(), Filter(), "well", FWL - 25, FWL + 15, 41, model)
    best = {u["name"]: u["bestFwl"] for u in scan["units"]}
    assert best["V3"] == pytest.approx(FWL - 12.0, abs=1.0)
    assert all(best[w] == pytest.approx(FWL, abs=1.0) for w in ("V1", "V2", "V4"))


# ------------------------------------------------------------------ gas leg
def test_gas_and_oil_legs_get_their_own_functions_when_split():
    project = make_project(noise=0.0, seed=10)
    goc = 2040.0
    cm = ContactModel.from_dict({"gasCapSw": "gasWater", "default": {**CONTACTS["default"], "goc": goc}})
    out = analyse(project, cm, FitSpec("SW", "PHIT", "KLOGH", "leverett_j", BY_FACIES, True, fx.FitOptions(swirr=None)), Filter())
    labels = {g["label"] for g in out["result"]["groups"]}
    assert {"Good sand (oil leg)", "Good sand (gas leg)", "Poor sand (oil leg)", "Poor sand (gas leg)"} <= labels
    # the synthetic Sw ignores the gas cap (oil gradient throughout), so the oil leg recovers the truth and the gas
    # leg absorbs most of the difference in its own parameters - each leg is fitted on its own samples only
    oil = next(g for g in out["result"]["groups"] if g["label"] == "Good sand (oil leg)")
    assert oil["params"]["b"] == pytest.approx(TRUTH[1][1], abs=0.02)
    assert out["result"]["overall"]["rmse"] < 0.02
    t = out["table"]
    gas_rows = t.used & (t.s["TVDSS"].to_numpy() < goc)
    assert (t.col.phase[gas_rows] == 2).all() and (t.col.sigma_cos[gas_rows] == 50.0).all()
    # with the Eclipse convention (oil gradient through the gas cap) one function per facies is exact again
    ecl = ContactModel.from_dict({"gasCapSw": "oilWater", "default": {**CONTACTS["default"], "goc": goc}})
    exact = analyse(project, ecl, spec(swirr=None), Filter())["result"]
    assert exact["overall"]["rmse"] < 2e-3 and group(exact, 1)["params"]["b"] == pytest.approx(TRUTH[1][1], abs=0.01)


# ----------------------------------------------------------------- endpoints
def test_fit_endpoint_wire_and_well_profile(tmp_path):
    api = make_api(make_project(noise=0.02, seed=11), tmp_path)
    assert "free-water level" in fail(api, "sat_fit")
    call(api, "sat_set_contacts", contacts=CONTACTS)
    r = call(api, "sat_fit", rockType={"by": "curve", "curve": "FACIES"}, fit={"swirr": "fit"})
    assert r["function"] == "leverett_j" and r["predictor"] == "J" and r["fitted"] is True
    assert r["curves"] == {"sw": "SW", "porosity": "PHIT", "permeability": "KLOGH"}
    assert r["rockType"]["labels"] == [{"code": 1, "name": "Good sand"}, {"code": 2, "name": "Poor sand"}, {"code": 3, "name": "Shale"}]
    assert r["counts"]["used"] > 0 and r["counts"]["belowContact"] > 0 and r["counts"]["wells"] == 5
    pts = r["points"]
    n = decode(pts["sw"]).size
    assert n == pts["nTotal"] and not pts["decimated"]
    for key in ("well", "md", "tvdss", "height", "pc", "x", "swPredicted", "porosity", "permeability", "rockType", "phase", "used", "inclination"):
        assert decode(pts[key]).size == n, key
    used = decode(pts["used"]).astype(bool)
    assert (decode(pts["height"])[used] > 0).all()
    np.testing.assert_allclose(decode(pts["pc"]), decode(pts["height"]) * (RHO_W - RHO_O) * G / 1e5, rtol=1e-4)
    g = group(r, 1)
    assert set(g["params"]) == {"a", "b", "swirr"} and g["stats"]["n"] == g["n"]
    assert len(g["curves"]["sw"]) == 3 and len(g["curves"]["sw"][0]) == len(g["curves"]["height"])
    assert g["curves"]["sw"][0][0] == 1.0  # Sw = 1 at the FWL
    assert np.all(np.diff(np.array(g["curves"]["sw"][1], dtype=float)) <= 1e-9)  # falls with height
    assert g["simplifiedJ"]["bInverse"] == pytest.approx(1 / g["params"]["b"])
    assert [row["h0"] for row in r["residuals"]["byHeight"]] == sorted(row["h0"] for row in r["residuals"]["byHeight"])
    assert {w["well"] for w in r["residuals"]["byWell"]} == {"V1", "V2", "V3", "V4", "V5"}
    assert sum(row["n"] for row in r["residuals"]["byPermeability"]) == r["overall"]["n"]
    # save the model, then draw one well
    saved = call(api, "sat_set_model", model=r["model"])
    assert saved["model"]["function"] == "leverett_j" and len(saved["model"]["groups"]) == 3
    prof = call(api, "sat_well_profile", well="V2")
    md = decode(prof["md"])
    assert md.size == prof["n"] == len(api.project.wells["V2"].data)
    sw, pred = decode(prof["sw"]), decode(prof["swPredicted"])
    assert np.nanmax(np.abs(pred - sw)[decode(prof["used"]).astype(bool)]) < 0.15 and prof["stats"]["rmse"] < 0.03
    assert (pred[decode(prof["tvdss"]) >= FWL] == 1.0).all()
    assert prof["contacts"] == [{"region": "Default", "fwl": FWL, "owc": None, "goc": None}]
    # hand-entered parameters are scored without fitting
    manual = dict(r["model"])
    manual["groups"] = [{"code": 1, "label": "Good sand", "params": {"a": 0.3, "b": -0.45, "swirr": 0.05}}]
    scored = call(api, "sat_fit", model=manual, filter={"discrete": {"FACIES": [1]}})
    assert scored["fitted"] is False and scored["overall"]["rmse"] == pytest.approx(0.02, abs=0.004)
    # the scan endpoint
    scan = call(api, "sat_fwl_scan", fixedModel=True, fwlMin=FWL - 10, fwlMax=FWL + 10, steps=21)
    assert scan["units"][0]["bestFwl"] == pytest.approx(FWL, abs=1.0) and len(scan["fwl"]) == 21
    assert "Unknown saturation-height function" in fail(api, "sat_fit", function="nope")
    assert "Unknown curve" in fail(api, "sat_fit", swCurve="SWX")
    assert "not discrete" in fail(api, "sat_fit", rockType={"by": "curve", "curve": "PHIT"})
    assert "Unknown well" in fail(api, "sat_well_profile", well="nope")


def test_height_based_function_needs_no_permeability(tmp_path):
    project = make_project(noise=0.02, seed=12)
    for w in project.wells.values():
        w.data = w.data.drop(columns=["KLOGH"])
    del project.curves["KLOGH"]
    api = make_api(project, tmp_path)
    assert "needs a permeability curve" in fail(api, "sat_fit", contacts=CONTACTS)
    r = call(api, "sat_fit", contacts=CONTACTS, function="cuddy", filter={"discrete": {"FACIES": [1, 2]}})
    # one bulk-volume-water curve across two rock types of very different quality: it fits, but loosely
    assert r["predictor"] == "H" and r["groups"][0]["ok"] and r["overall"]["rmse"] < 0.2
    per_facies = call(api, "sat_fit", contacts=CONTACTS, function="cuddy", rockType={"by": "curve", "curve": "FACIES"},
                      filter={"discrete": {"FACIES": [1, 2]}})
    assert per_facies["overall"]["rmse"] < 0.75 * r["overall"]["rmse"]
