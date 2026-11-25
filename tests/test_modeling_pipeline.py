"""The modelling engine end to end on a synthetic box grid with wells, through the API."""

from __future__ import annotations

import json
import time

import numpy as np
import pytest

xtgeo = pytest.importorskip("xtgeo")

from logatlas.api.core import ApiError  # noqa: E402
from logatlas.modeling import engine as eng  # noqa: E402
from logatlas.modeling.params import parse  # noqa: E402
from logatlas.modeling.variogram import ModelingError  # noqa: E402

from helpers_modeling import VARIO, arr, make_case, params  # noqa: E402


@pytest.fixture(scope="module")
def case():
    return make_case()


def blocked(api, p) -> dict:
    d = api.invoke("modeling_data", params=p)
    c = d["cells"]
    return {k: arr(v) for k, v in c.items()} | {"wells": d["wells"], "data": d}


def test_describe_and_defaults(case):
    api, project, model, _ = case
    d = api.invoke("modeling_describe")
    assert [iv["zone"] for iv in d["intervals"]] == ["Upper", "Lower"]
    box = d["intervals"][0]["simbox"]
    assert box["dimensions"] == [40, 30, 6] and box["dx"] == pytest.approx(50) and box["dz"] == pytest.approx(1)
    assert box["iAzimuth"] == pytest.approx(90.0) and box["jAzimuth"] == pytest.approx(0.0)
    curves = {c["name"]: c for c in d["curves"]}
    assert set(curves) == {"PHI", "PERM", "FAC", "NET"}  # geometry curves are not modelling targets
    assert curves["FAC"]["defaultModel"] == "facies" and curves["NET"]["defaultModel"] == "continuous" and curves["PERM"]["log"]
    df = api.invoke("modeling_defaults", curve="PERM", zone="Upper")
    p = df["params"]
    assert p["transform"]["log"] is True and p["algorithm"] == "grfs"
    assert df["diagnostics"]["lateralWells"] == ["H1"] and p["transform"]["distribution"]["source"] == "declustered"
    assert p["variogram"]["majorRange"] > 0 and p["variogram"]["verticalRange"] > 0
    api.invoke("modeling_preview", params=p)  # the proposal is a valid parameter object
    fd = api.invoke("modeling_defaults", curve="FAC", zone="Upper")
    assert fd["kind"] == "facies" and fd["params"]["truncation"]["order"] == [0, 1] or fd["params"]["truncation"]["order"] == [1, 0]
    json.dumps(d), json.dumps(df["params"])


def test_run_honours_wells_exactly_and_reproduces_the_histogram(case):
    api, _, model, _ = case
    p = params()
    r = api.invoke("modeling_run", params=p, name="PHI_SIM")
    prop = model.props["PHI_SIM"]
    assert prop.origin == "computed" and prop.curve == "PHI" and prop.meta["source"] == "modeling"
    b = blocked(api, p)
    at_wells = prop.values[b["i"] - 1, b["j"] - 1, b["k"] - 1]
    np.testing.assert_array_equal(at_wells, b["value"].astype(np.float32))
    # the simulation itself matched the data before the well cells were written
    assert r["conditioning"]["n"] == len(b["value"]) and r["conditioning"]["maxAbsError"] < 1e-5
    # only the Upper zone was modelled
    assert np.isfinite(prop.values[:, :, :6]).all() and np.isnan(prop.values[:, :, 6:]).all()
    pops = r["distribution"]["populations"]
    assert pops["result"]["stats"]["n"] == 40 * 30 * 6
    assert pops["result"]["stats"]["mean"] == pytest.approx(pops["blocked"]["stats"]["mean"], abs=0.02)
    assert pops["result"]["stats"]["std"] == pytest.approx(pops["blocked"]["stats"]["std"], rel=0.15)
    ns = r["normalScores"]
    assert abs(ns["mean"]) < 0.25 and ns["std"] == pytest.approx(1.0, abs=0.15)
    # variogram QC: the field against the model along the simbox axes
    for axis in "ijk":
        v = r["variograms"]["result"][axis]
        g, m = arr(v["gamma"]), arr(v["model"])
        assert np.abs(g - m)[: max(3, len(g) // 2)].max() < 0.2, axis
    # the same property is visible to the grid endpoints
    layer = api.invoke("grid_layer", property="PHI_SIM", k=3)
    assert layer["n"] == 1200
    assert api.invoke("modeling_qc", property="PHI_SIM")["intervals"]["Upper"]["seed"] == 1


def test_preview_is_exactly_a_slice_of_the_full_run(case):
    api, _, model, _ = case
    p = params(transform={"verticalTrend": {"mode": "data"}}, seed=5)
    api.invoke("modeling_run", params=p, name="PHI_FULL")
    full = model.props["PHI_FULL"].values
    k = api.invoke("modeling_preview", params=p, axis="k", index=4)
    assert k["shape"] == [40, 30] and k["axes"] == ["i", "j"] and k["index"] == 4
    np.testing.assert_array_equal(arr(k["values"]), full[:, :, 3])
    i = api.invoke("modeling_preview", params=p, axis="i", index=17)
    np.testing.assert_array_equal(arr(i["values"]), full[16, :, :6])
    j = api.invoke("modeling_preview", params=p, axis="j", index=30)
    np.testing.assert_array_equal(arr(j["values"]), full[:, 29, :6])
    wc = k["wellCells"]
    np.testing.assert_array_equal(arr(k["values"])[arr(wc["a"]), arr(wc["b"])], arr(wc["value"]).astype(np.float32))
    with pytest.raises(ApiError, match="outside the modelled box"):
        api.invoke("modeling_preview", params=p, axis="k", index=9)
    # another realisation is another picture; the same call again is the same picture
    other = api.invoke("modeling_preview", params=p, axis="k", index=4, realization=1)
    assert np.abs(arr(other["values"]) - full[:, :, 3]).max() > 0.01
    again = api.invoke("modeling_preview", params=p, axis="k", index=4)
    np.testing.assert_array_equal(arr(again["values"]), full[:, :, 3])


def test_seed_reproducibility_and_parameter_sensitivity(case):
    api, _, _, _ = case
    a = arr(api.invoke("modeling_preview", params=params(seed=11))["values"])
    b = arr(api.invoke("modeling_preview", params=params(seed=11))["values"])
    c = arr(api.invoke("modeling_preview", params=params(seed=12))["values"])
    np.testing.assert_array_equal(a, b)
    assert np.corrcoef(a.ravel(), c.ravel())[0, 1] < 0.9
    # a slightly longer range deforms the same picture instead of drawing a new one
    longer = params(seed=11)
    longer["variogram"]["majorRange"] = longer["variogram"]["minorRange"] = 650.0
    d = arr(api.invoke("modeling_preview", params=longer)["values"])
    assert np.corrcoef(a.ravel(), d.ravel())[0, 1] > 0.97


def test_filters_change_the_blocked_data(case):
    api, _, _, _ = case
    everything = blocked(api, params())
    h = everything["wells"].index("H1")
    n_h = int((everything["well"] == h).sum())
    assert n_h >= 25  # the lateral blocks a string of cells in one layer
    assert np.unique(everything["k"][everything["well"] == h]).size == 1
    # an inclination cutoff (the geometry filter) removes the horizontal well from modelling
    steep = blocked(api, params(filter={"cutoffs": [{"curve": "INCL", "max": 60}]}))
    assert h not in set(steep["well"])
    # (a cell the lateral shares with a vertical well stays, now with the vertical well's value alone)
    assert 0 <= len(steep["value"]) - (len(everything["value"]) - n_h) <= 2
    one = blocked(api, params(filter={"wells": ["V1", "V2"]}))
    assert set(one["well"]) == {everything["wells"].index("V1"), everything["wells"].index("V2")}
    cut = blocked(api, params(filter={"cutoffs": [{"curve": "PHI", "min": 0.15}]}))
    assert len(cut["value"]) < len(everything["value"]) and cut["value"].min() >= 0.15
    # the filter's zone selection does not hide the interval being modelled
    zone = blocked(api, params(filter={"zones": ["Lower"]}))
    assert len(zone["value"]) == len(everything["value"])
    with pytest.raises(ApiError, match="No blocked PHI data"):
        api.invoke("modeling_preview", params=params(filter={"wells": []}))


def test_manual_exclusion_reaches_modelling(case):
    api, project, _, _ = case
    before = blocked(api, params())
    h1 = project.wells["H1"].data["MD"]
    api.invoke("set_exclusions", exclusions=[{"well": "H1", "mdMin": float(h1.min()), "mdMax": float(h1.max()), "reason": "test"}])
    try:
        after = blocked(api, params())
        assert before["wells"].index("H1") not in set(after["well"])
    finally:
        api.invoke("set_exclusions", exclusions=[])
    assert len(blocked(api, params())["value"]) == len(before["value"])


def test_zone_match_drops_samples_whose_zone_log_disagrees_with_the_grid(case):
    api, project, _, _ = case
    df = project.wells["V1"].data
    saved = df["ZONE"].copy()
    try:
        df.loc[(df["ZONE"] == 0) & (df["TVDSS"] > 1704.0), "ZONE"] = 1  # the pick sits 2 m above the grid horizon
        api.invoke("set_exclusions", exclusions=[])  # invalidates caches the way any data edit does
        strict = api.invoke("modeling_data", params=params())["blocked"]["counts"]
        loose = api.invoke("modeling_data", params=params(scaleUp={"zoneMatch": False}))["blocked"]["counts"]
        assert strict["nZoneMismatch"] == 8 and loose["nZoneMismatch"] == 0  # 2 m at 0.25 m sampling
        assert loose["nCells"] == strict["nCells"] + 2
    finally:
        df["ZONE"] = saved
        api.invoke("set_exclusions", exclusions=[])


def test_horizontal_well_declustering_and_lateral_variogram(case):
    """The lateral sits in the best sand: naive statistics are biased high, the declustered
    target distribution is not, and the lateral's own cells do not make the lateral variogram."""
    api, _, model, truth = case
    naive_p = params(transform={"distribution": {"source": "blocked"}})
    decl_p = params(transform={"distribution": {"source": "declustered"}})
    d = api.invoke("modeling_data", params=decl_p)
    wells = {w["well"]: w for w in d["blocked"]["wells"]}
    assert wells["H1"]["cellsPerLayer"] > 20 and wells["V1"]["cellsPerLayer"] == 1
    n = d["blocked"]["counts"]["nCells"]
    assert wells["H1"]["nCells"] / n > 0.3 and wells["H1"]["declusteredShare"] < 0.5 * wells["H1"]["nCells"] / n
    tr = d["groups"][0]["transform"]
    true_mean = float(truth["PHI"][:, :, :6].mean())
    naive_mean, decl_mean = tr["workingMoments"]["naive"]["mean"], tr["workingMoments"]["declustered"]["mean"]
    assert naive_mean > true_mean + 0.01  # preferential sampling bias
    assert abs(decl_mean - true_mean) < abs(naive_mean - true_mean)
    means = {}
    for name, p in (("naive", naive_p), ("decl", decl_p)):
        vals = [arr(api.invoke("modeling_preview", params={**p, "seed": s})["values"]).mean() for s in range(4)]
        means[name] = float(np.mean(vals))
    assert means["decl"] < means["naive"] - 0.005
    dv = d["groups"][0]["variograms"]["data"]
    assert dv["nSameWellPairs"] > 300 and dv["lateral"] is not None and dv["vertical"] is not None
    assert int(arr(dv["lateral"]["nPairs"]).sum()) < 8 * 9 * 6  # at most pairs of different wells per layer


def test_kriging_and_moving_average(case):
    api, _, model, _ = case
    r = api.invoke("modeling_run", params=params(algorithm="kriging"), name="PHI_KRIG")
    assert r["extraProperties"] == ["PHI_KRIG_kstd"] and r["varianceMethod"] == "exact"
    kstd = model.props["PHI_KRIG_kstd"].values[:, :, :6]
    b = blocked(api, params())
    assert np.all(kstd[b["i"] - 1, b["j"] - 1, b["k"] - 1] == 0.0)
    assert 0.0 <= np.nanmin(kstd) and np.nanmax(kstd) <= 1.0 + 1e-6 and np.nanmax(kstd) > 0.9
    krig = model.props["PHI_KRIG"].values[:, :, :6]
    np.testing.assert_array_equal(krig[b["i"] - 1, b["j"] - 1, b["k"] - 1], b["value"].astype(np.float32))
    sim = arr(api.invoke("modeling_preview", params=params(), axis="k", index=3)["values"])
    assert krig[:, :, 2].std() < 0.8 * sim.std()  # the estimate is smoother than a realisation
    mc = api.invoke("modeling_preview", params=params(algorithm="kriging", kriging={"variance": "monteCarlo"}), axis="k", index=3)
    assert mc["varianceMethod"] == "monteCarlo" and np.nanmax(arr(mc["krigingStd"])) < 1.6
    ok = api.invoke("modeling_preview", params=params(algorithm="kriging", kriging={"type": "ordinary", "variance": "none"}))
    assert ok["krigingStd"] is None
    ma = api.invoke("modeling_run", params=params(algorithm="movingAverage"), name="PHI_MA")
    vals = model.props["PHI_MA"].values[:, :, :6]
    assert ma["variograms"] is None and np.nanmin(vals) >= b["value"].min() - 1e-6 and np.nanmax(vals) <= b["value"].max() + 1e-6
    with pytest.raises(ApiError, match="deterministic"):
        api.invoke("modeling_realizations", params=params(algorithm="kriging"), name="X", n=5)


def test_kriging_std_method_is_chosen_per_zone_so_preview_equals_run(case, monkeypatch):
    """F4 / F6 of the review: the variance method used to be chosen from the number of cells
    REQUESTED, so a one-layer preview was exact while the run of the zone fell back to Monte
    Carlo and the two kriging std maps differed. Now the zone decides, in both."""
    api, _, model, _ = case
    p = params(algorithm="kriging")
    n = blocked(api, p)["i"].size
    box = api.invoke("modeling_data", params=p)["simbox"]
    ni, nj, _ = box["dimensions"]
    # budget between one layer and the zone: before the fix preview = exact, run = Monte Carlo
    monkeypatch.setattr(eng, "EXACT_VARIANCE_BUDGET", n * n * ni * nj * 1.5)
    r = api.invoke("modeling_run", params=p, name="KSTD_MC")
    pv = api.invoke("modeling_preview", params=p, axis="k", index=3)
    assert r["varianceMethod"] == pv["varianceMethod"] == "monteCarlo"
    assert r["variance"]["nSimulations"] == eng.MONTE_CARLO_SIMS and r["variance"]["relativeStdError"] == pytest.approx(0.05)
    k0 = model.props["KSTD_MC_kstd"].values[:, :, 2]
    j0, i0 = pv["start"][1] - 1, pv["start"][0] - 1
    sl = k0[i0:i0 + pv["shape"][0], j0:j0 + pv["shape"][1]]
    np.testing.assert_array_equal(arr(pv["krigingStd"]).reshape(pv["shape"]), sl)
    # the Monte-Carlo estimate agrees with the exact one within its stated precision
    monkeypatch.setattr(eng, "EXACT_VARIANCE_BUDGET", 1e30)
    ex = api.invoke("modeling_preview", params=p, axis="k", index=3)
    assert ex["varianceMethod"] == "exact" and ex["variance"]["relativeStdError"] == 0.0
    a, b = arr(pv["krigingStd"]), arr(ex["krigingStd"])
    far = np.isfinite(b) & (b > 0.3)
    rel = (a[far] - b[far]) / b[far]
    assert abs(rel.mean()) < 0.02 and rel.std() < 0.08  # stated one-standard-error precision: 5 %


def test_sgs_through_the_api_and_result_keys(case):
    """The reference SGS honours the wells and the histogram like the FFT method; the result
    objects carry the keys documented in types.modeling.ts."""
    api, _, model, _ = case
    r = api.invoke("modeling_run", params=params(algorithm="sgs", seed=2), name="PHI_SGS")
    b = blocked(api, params())
    np.testing.assert_array_equal(model.props["PHI_SGS"].values[b["i"] - 1, b["j"] - 1, b["k"] - 1], b["value"].astype(np.float32))
    f = api.invoke("modeling_run", params=params(seed=2), name="PHI_FFT")
    for key in ("mean", "std"):
        assert r["distribution"]["populations"]["result"]["stats"][key] == pytest.approx(
            f["distribution"]["populations"]["result"]["stats"][key], rel=0.2)
    gs, gf = (arr(x["variograms"]["result"]["i"]["gamma"]) for x in (r, f))
    assert np.abs(gs - gf)[:6].max() < 0.25
    run_keys = {"kind", "property", "extraProperties", "realization", "interval", "algorithm", "seed", "simbox", "blocked",
                "conditioning", "fields", "notes", "ms", "distribution", "verticalTrend", "normalScores", "variograms",
                "transforms", "secondary", "varianceMethod", "variance"}
    assert set(f) == run_keys
    assert set(f["simbox"]) == {"zone", "dimensions", "nCells", "nActive", "iRange", "jRange", "kRange", "dx", "dy", "dz",
                                "extent", "iAzimuth", "jAzimuth", "thickness"}
    assert set(f["blocked"]) == {"interval", "scaleUp", "location", "counts", "declusterCell", "wells"}
    assert set(f["variograms"]["result"]["k"]) == {"h", "lagCells", "gamma", "nPairs", "model", "range"}
    assert set(f["transforms"][0]) == {"facies", "log", "truncate", "nData", "nDropped", "workingMoments", "verticalTrend",
                                       "lateralTrend", "distribution", "normalScores", "outputRange"}
    pv = api.invoke("modeling_preview", params=params())
    assert set(pv) == {"kind", "interval", "algorithm", "seed", "realization", "axis", "index", "axes", "shape", "start",
                       "values", "valueRange", "stats", "wellCells", "krigingStd", "conditioning", "fields",
                       "varianceMethod", "variance", "notes", "codes", "fractions", "distribution", "ms"}
    d = api.invoke("modeling_data", params=params())
    assert set(d) == {"kind", "curve", "interval", "simbox", "blocked", "notes", "cells", "wells", "groups"}
    assert set(d["groups"][0]) == {"facies", "nCells", "nData", "transform", "variogram", "secondary", "variograms"}
    assert set(d["groups"][0]["variograms"]["data"]) == {"n", "decimated", "vertical", "lateral", "nSameWellPairs"}
    fr = api.invoke("modeling_run", params=params("FAC"), name="FAC_KEYS")
    assert set(fr) == {"kind", "property", "extraProperties", "realization", "interval", "algorithm", "seed", "simbox",
                       "blocked", "conditioning", "fields", "notes", "ms", "facies"}
    assert set(fr["facies"]) == {"codes", "rule", "background", "resultFraction", "targetFraction", "blockedFraction",
                                 "declusteredFraction", "k", "resultProportions", "targetProportions"}
    fd = api.invoke("modeling_data", params=params("FAC"))
    assert set(fd["facies"]) == {"codes", "rule", "background", "blockedFraction", "declusteredFraction", "k", "proportions", "nBlockedPerLayer"}
    df = api.invoke("modeling_defaults", curve="PHI", zone="Upper", perFacies={"property": "TRUE_FAC"})
    assert set(df) == {"params", "sources", "notes", "diagnostics", "suggestions", "simbox", "interval", "kind"}
    assert df["params"]["perFacies"] == {"property": "TRUE_FAC"} and df["params"]["transform"]["verticalTrend"]["mode"] == "none"
    api.invoke("modeling_preview", params=df["params"])
    with pytest.raises(ApiError, match="no property"):
        api.invoke("modeling_defaults", curve="PHI", zone="Upper", perFacies={"property": "NOPE"})


def test_collocated_cosimulation_reproduces_the_correlation_without_variance_inflation(case):
    """y1 = rho y2 + sqrt(1 - rho^2) R: unit variance for any rho (no inflation, no correction
    factor), correlation rho where the wells agree with it; where they do not, the data win
    near the wells and the QC says so (dataCorrelation, residualStd)."""
    api, project, model, _ = case
    api.invoke("modeling_run", params=params(), name="PHI_SEC")

    def run(rho, seeds=range(6)):
        out = []
        for seed in seeds:
            p = params("PERM", transform={"log": True}, secondary={"property": "PHI_SEC", "correlation": rho}, seed=seed)
            r = api.invoke("modeling_run", params=p, name="PERM_CO")
            out.append((r["secondaryResult"]["normalScoreCorrelation"], r["secondaryResult"]["normalScoreStd"]))
        return np.mean(out, axis=0), r

    (_, _), r = run(0.7, seeds=[0])
    info = r["secondary"][0]
    data_rho = info["dataCorrelation"]
    assert info["property"] == "PHI_SEC" and 0.8 < data_rho < 0.99 and info["n"] == r["conditioning"]["n"]
    (corr, std), r = run(round(data_rho, 2))  # a coefficient consistent with the wells
    assert corr == pytest.approx(data_rho, abs=0.03)
    assert std == pytest.approx(1.0, abs=0.04)
    assert r["secondary"][0]["residualStd"] == pytest.approx(1.0, abs=0.1)
    (corr, std), r = run(0.5)  # a coefficient the wells contradict
    assert 0.5 < corr < data_rho and std == pytest.approx(1.0, abs=0.04)
    assert r["secondary"][0]["residualStd"] < 0.8  # the diagnostic that rho and the data disagree
    perm, phi = model.props["PERM_CO"].values[:, :, :6], model.props["PHI_SEC"].values[:, :, :6]
    assert np.corrcoef(np.log10(perm).ravel(), phi.ravel())[0, 1] > 0.4
    b = blocked(api, params("PERM", transform={"log": True}))
    np.testing.assert_allclose(perm[b["i"] - 1, b["j"] - 1, b["k"] - 1], b["value"], rtol=1e-5)
    # two variables modelled with the same seed and variogram get independent noise
    session = api.state["modeling"]["session"]
    p_phi, p_perm = parse(params(), project, model), parse(params("PERM"), project, model)
    fld = session.field(session.box(0, 6, "Upper"), p_phi.variogram)
    z_phi = session.unconditional(fld, eng._stream(p_phi, 0, 0))
    z_perm = session.unconditional(fld, eng._stream(p_perm, 0, 0))
    assert abs(np.corrcoef(z_phi.ravel(), z_perm.ravel())[0, 1]) < 0.25
    with pytest.raises(ApiError, match="continuous property"):
        api.invoke("modeling_preview", params=params("PERM", secondary={"property": "TRUE_FAC", "correlation": 0.5}))
    # F3: the QC always carries the variogram the result is expected to follow, and the
    # experimental variogram of the result follows it, in both meanings of the entered variogram
    for of in ("property", "residual"):
        p = params("PERM", transform={"log": True}, secondary={"property": "PHI_SEC", "correlation": 0.7, "variogramOf": of})
        r = api.invoke("modeling_run", params=p, name="PERM_CO")
        sv = r["secondary"][0]["variogram"]
        assert sv["variogramOf"] == of and set(sv["axes"]["i"]) == {"h", "entered", "secondary", "expected"}
        assert (sv["admissible"] is None) == (of == "residual")
        ri = r["variograms"]["result"]["i"]
        assert {"model", "entered"} <= set(ri)
        np.testing.assert_allclose(arr(ri["model"])[:4], arr(sv["axes"]["i"]["expected"])[:4], atol=1e-6)
        assert np.abs(arr(ri["gamma"])[:4] - arr(ri["model"])[:4]).max() < 0.2
        d = api.invoke("modeling_data", params=p)
        assert d["groups"][0]["secondary"]["variogram"]["variogramOf"] == of
    with pytest.raises(ApiError, match="variogramOf"):
        api.invoke("modeling_preview", params=params("PERM", secondary={"property": "PHI_SEC", "correlation": 0.5, "variogramOf": "x"}))
    # SGS samples the residual covariance too
    p = params("PERM", transform={"log": True}, algorithm="sgs", secondary={"property": "PHI_SEC", "correlation": 0.7})
    r = api.invoke("modeling_run", params=p, name="PERM_SGS_CO")
    assert r["secondaryResult"]["normalScoreCorrelation"] > 0.5


def test_per_facies_modelling_and_bias(case):
    api, _, model, truth = case
    p = params(perFacies={"property": "TRUE_FAC"}, scaleUp={"biasCurve": "FAC"})
    r = api.invoke("modeling_run", params=p, name="PHI_FAC")
    assert [t["facies"] for t in r["transforms"]] == [0, 1]
    phi, fac = model.props["PHI_FAC"].values[:, :, :6], truth["FAC"][:, :, :6]
    true_phi = truth["PHI"][:, :, :6]
    for code in (0, 1):
        m = fac == code
        assert phi[m].mean() == pytest.approx(true_phi[m].mean(), abs=0.03)
    assert phi[fac == 1].mean() - phi[fac == 0].mean() > 0.1  # the facies contrast is carried into the property
    assert r["conditioning"]["maxAbsError"] < 1e-5
    # per-facies overrides: another variogram for the sand
    o = params(perFacies={"property": "TRUE_FAC", "overrides": {"1": {"variogram": {**VARIO, "majorRange": 1500.0, "minorRange": 300.0}}}})
    d = api.invoke("modeling_data", params=o)
    assert d["groups"][1]["variogram"]["majorRange"] == 1500.0 and d["groups"][0]["variogram"]["majorRange"] == 600.0
    with pytest.raises(ApiError, match="not a discrete"):
        api.invoke("modeling_preview", params=params(perFacies={"property": "TRUE_PHI"}))


def test_realisations_summaries_and_sets(case):
    api, _, model, _ = case
    p = params(seed=3)
    r = api.invoke("modeling_realizations", params=p, name="PHISET", n=24, keep=3)
    assert r["summaries"] == {k: f"PHISET_{k}" for k in ("mean", "std", "p10", "p50", "p90")}
    assert r["realizations"] == ["PHISET_r001", "PHISET_r002", "PHISET_r003"]
    get = lambda n: model.props[n].values[:, :, :6]  # noqa: E731
    assert np.all(get("PHISET_p10") <= get("PHISET_p50") + 1e-7) and np.all(get("PHISET_p50") <= get("PHISET_p90") + 1e-7)
    b = blocked(api, p)
    wi = (b["i"] - 1, b["j"] - 1, b["k"] - 1)
    assert get("PHISET_std")[wi].max() < 1e-6 and get("PHISET_std").max() > 0.02
    np.testing.assert_allclose(get("PHISET_mean")[wi], b["value"], atol=1e-6)
    # realisation r of the set is the run with realization = r
    one = api.invoke("modeling_preview", params=p, axis="k", index=2, realization=1)
    np.testing.assert_array_equal(arr(one["values"]), get("PHISET_r002")[:, :, 1])
    # ergodic fluctuation between realisations is reported
    assert 0 < r["stats"]["stdOfMeans"] < 0.02 and len(r["stats"]["realizations"]) == 24
    listing = api.invoke("modeling_properties")
    sets = {s["name"]: s for s in listing["sets"]}
    assert sets["PHISET"]["realizations"] == r["realizations"] and set(sets["PHISET"]["summaries"]) == {"mean", "std", "p10", "p50", "p90"}
    members = [p_["name"] for p_ in listing["properties"] if p_["set"] == "PHISET"]
    assert len(members) == 8 and all(model.props[m].meta["set"] == "PHISET" for m in members)
    # F7: unambiguous percentile labels, and the summaries flagged as not being realisations
    assert r["labels"]["p10"].startswith("P10 (low: 10 % of realisations lower)") and "not a realisation" in r["labels"]["p10"]
    assert "exceedance" in r["labels"]["p90"] and "ddof = 0" in r["labels"]["std"]
    assert any("not realisations" in n for n in r["notes"])
    flags = {p_["name"]: (p_["isSummary"], p_["label"]) for p_ in listing["properties"] if p_["set"] == "PHISET"}
    assert flags["PHISET_p90"][0] and flags["PHISET_p90"][1] == r["labels"]["p90"] and flags["PHISET_r001"] == (False, None)
    # std is the population standard deviation of the realisations (ddof = 0)
    stack = np.stack([arr(api.invoke("modeling_preview", params=p, axis="k", index=2, realization=k)["values"]) for k in range(24)])
    np.testing.assert_allclose(get("PHISET_std")[:, :, 1].ravel(), stack.std(axis=0).ravel(), atol=1e-5)
    # the mean of many realisations approaches the kriging estimate (both back-transformed medians aside)
    api.invoke("modeling_run", params=params(algorithm="kriging", kriging={"variance": "none"}), name="PHI_K2")
    assert np.corrcoef(get("PHISET_mean").ravel(), get("PHI_K2").ravel())[0, 1] > 0.9
    renamed = api.invoke("modeling_rename", name="PHISET", newName="POR")["renamed"]
    assert renamed["PHISET_p50"] == "POR_p50" and model.props["POR_r001"].meta["set"] == "POR"
    assert set(api.invoke("modeling_remove", name="POR")["removed"]) == set(renamed.values())
    assert not [n for n in model.props if n.startswith("POR_")]


def test_zone_by_zone_into_one_property_and_protection_of_imported_properties(case):
    api, _, model, _ = case
    api.invoke("modeling_run", params=params(zone="Upper", seed=2), name="PHI_ALL")
    upper = model.props["PHI_ALL"].values[:, :, :6].copy()
    api.invoke("modeling_run", params=params(zone="Lower", seed=2), name="PHI_ALL")
    vals = model.props["PHI_ALL"].values
    np.testing.assert_array_equal(vals[:, :, :6], upper)
    assert np.isfinite(vals).all()
    assert set(model.props["PHI_ALL"].meta["intervals"]) == {"Upper", "Lower"}
    assert set(api.invoke("modeling_qc", property="PHI_ALL")["intervals"]) == {"Upper", "Lower"}
    # same seed, different zones: independent noise although the boxes have the same shape
    assert abs(np.corrcoef(vals[:, :, 2].ravel(), vals[:, :, 8].ravel())[0, 1]) < 0.5
    kr = api.invoke("modeling_run", params={"curve": "PHI", "kRange": [3, 8], "variogram": VARIO}, name="PHI_K")
    assert kr["interval"] == "K3-8" and np.isfinite(model.props["PHI_K"].values[:, :, 2:8]).all()
    with pytest.raises(ApiError, match="not a modelling result"):
        api.invoke("modeling_run", params=params(), name="TRUE_PHI")
    with pytest.raises(ApiError, match="exists as a continuous"):
        api.invoke("modeling_run", params=params("FAC"), name="PHI_ALL")
    with pytest.raises(ApiError, match="not made by the modelling engine"):
        api.invoke("modeling_remove", name="TRUE_PHI")


def test_export_round_trip(case, tmp_path):
    api, _, model, _ = case
    api.invoke("modeling_run", params=params(seed=4), name="PHI_EXP")
    out = api.invoke("modeling_export", names=["PHI_EXP"], directory=str(tmp_path), format="roff")
    path = out["files"][0]["path"]
    back = xtgeo.gridproperty_from_file(path, fformat="roff", grid=model.xgrid, name="PHI_EXP")
    v = np.ma.filled(back.values.astype(float), np.nan)
    np.testing.assert_allclose(v[:, :, :6], model.props["PHI_EXP"].values[:, :, :6], rtol=1e-6)
    assert np.isnan(v[:, :, 6:]).all()  # undefined cells stay undefined in ROFF
    g = api.invoke("modeling_export", names=["PHI_EXP"], directory=str(tmp_path), format="grdecl")
    assert open(g["files"][0]["path"]).read().lstrip().startswith("PHI_EXP")
    with pytest.raises(ApiError):
        api.invoke("modeling_export", names=["NOPE"], directory=str(tmp_path))


def test_rotated_grid_keeps_geographic_azimuth():
    api, _, model, _ = make_case(shape=(36, 36, 6), rotation=30.0, n_wells=6, lateral=False, two_zones=False)
    box = api.invoke("modeling_describe")["intervals"][0]["simbox"]
    assert box["iAzimuth"] == pytest.approx(60.0, abs=0.01)  # xtgeo rotation is anticlockwise from east
    v = {"type": "exponential", "nugget": 0.0, "majorRange": 900.0, "minorRange": 200.0, "verticalRange": 3.0, "azimuth": 60.0}
    r = api.invoke("modeling_run", params={"curve": "PHI", "zone": "Upper", "variogram": v}, name="ROT")
    res = r["variograms"]["result"]
    assert res["i"]["range"] == pytest.approx(900.0, rel=1e-3) and res["j"]["range"] == pytest.approx(200.0, rel=1e-3)
    gi, gj = arr(res["i"]["gamma"]), arr(res["j"]["gamma"])
    assert gi[3] < gj[3] - 0.2  # far more continuous along I (= azimuth 60) than across it


def test_engine_caches_and_parameter_errors(case):
    api, project, model, _ = case
    session = api.state["modeling"]["session"]
    p = parse(params(), project, model)
    assert eng.prepare(session, p) is eng.prepare(session, p)
    longer = params()
    longer["variogram"]["majorRange"] = 800.0
    p2 = parse(longer, project, model)
    assert eng.prepare(session, p2).scaled is eng.prepare(session, p).scaled  # blocked data are reused
    for bad, match in (
        ({"zone": "Upper", "variogram": VARIO}, "Choose the log curve"),
        (params(zone="Nope"), "not mapped"),
        (params(algorithm="magic"), "Unknown algorithm"),
        ({"curve": "PHI", "zone": "Upper"}, "variogram model is required"),
        (params(scaleUp={"method": "mode"}), "scale-up method"),
        (params(secondary={"property": "TRUE_PHI", "correlation": 2}), "between -1 and 1"),
        (params(kind="facies"), "discrete log"),
        ({"curve": "PHI", "variogram": VARIO}, "Choose the grid zone"),
    ):
        with pytest.raises(ModelingError, match=match):
            parse(bad, project, model)
    with pytest.raises(ApiError, match="No QC is stored"):
        api.invoke("modeling_qc", property="TRUE_PHI")


def test_no_grid_and_endpoint_registration():
    from logatlas.api.core import Api, list_endpoints
    from logatlas.model import Project

    eps = list_endpoints()
    for name in ("modeling_run", "modeling_realizations", "modeling_rename", "modeling_remove", "modeling_net_to_gross"):
        assert eps[name]["mutates"], name
    assert not eps["modeling_preview"]["mutates"] and "state" not in eps["modeling_preview"]["params"]
    api = Api()
    api.set_project(Project("empty"))
    env = json.loads(api.call("modeling_describe", "{}"))
    assert not env["ok"] and env["error"]["kind"] == "user" and "No 3D grid" in env["error"]["message"]


def test_interactive_timing_on_a_drogon_sized_zone():
    """A 92 x 146 x 20 zone (268 640 cells) with ~200 conditioning cells: a preview after a
    variogram change and a full run with QC both stay interactive. Limits are several times
    the timings measured on a quiet 4-core machine (0.05 s and 0.15 s) to survive a busy one."""
    api, _, _, _ = make_case(shape=(92, 146, 20), inc=(75.0, 75.0, 1.0), n_wells=9, two_zones=False, sample_step=0.5)
    p = {"curve": "PHI", "zone": "Upper", "variogram": {**VARIO, "majorRange": 2000.0, "minorRange": 1000.0, "verticalRange": 8.0}}
    api.invoke("modeling_preview", params=p)  # cold: sample location, blocking, first spectrum
    best_preview, best_run = np.inf, np.inf
    for major in (2100.0, 2300.0, 2500.0):
        p["variogram"]["majorRange"] = major
        t = time.perf_counter()
        api.invoke("modeling_preview", params=p)
        best_preview = min(best_preview, time.perf_counter() - t)
        t = time.perf_counter()
        api.invoke("modeling_run", params=p, name="TIMED")
        best_run = min(best_run, time.perf_counter() - t)
    assert best_preview < 1.0, best_preview
    assert best_run < 3.0, best_run
