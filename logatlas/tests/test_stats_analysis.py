"""Numeric truth of the statistics / trend functions on synthetic data with planted answers."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from helpers_stats import make_irregular_project, make_project, middle_phit
from logatlas.analysis import stats as st
from logatlas.analysis import trends
from logatlas.model import CurveMeta, Filter, Project, Well, Zone


# ------------------------------------------------------------- percentiles
def test_unweighted_percentiles_are_hazen_and_increasing():
    rng = np.random.default_rng(1)
    v = rng.normal(size=501)
    q = st.weighted_quantiles(v, None, [0.1, 0.5, 0.9])
    np.testing.assert_allclose(q, np.percentile(v, [10, 50, 90], method="hazen"))
    assert q[0] < q[1] < q[2]  # statistical convention: p10 < p90


def test_weighted_percentile_respects_weights():
    v = np.array([0.0, 1.0])
    # weights 1 and 3: samples sit at CDF positions 0.5/4 and 2.5/4 -> median at 0.75
    assert st.weighted_quantiles(v, np.array([1.0, 3.0]), [0.5])[0] == pytest.approx(0.75)
    # equal weights -> midpoint
    assert st.weighted_quantiles(v, np.array([1.0, 1.0]), [0.5])[0] == pytest.approx(0.5)
    # beyond the outer sample positions -> clamp to min / max
    assert st.weighted_quantiles(v, None, [0.0, 1.0]).tolist() == [0.0, 1.0]


def test_weighted_vs_unweighted_on_irregular_sampling():
    p = make_irregular_project()
    s = p.samples(["PHIT"])
    w = st.describe(s["PHIT"].to_numpy(), s["DMD"].to_numpy())
    u = st.describe(s["PHIT"].to_numpy(), None)
    assert w["n"] == u["n"] == 101 + 11
    assert w["mean"] == pytest.approx(0.5)  # 10 m of 1.0 and 10 m of 0.0
    assert u["mean"] == pytest.approx(101 / 112)
    assert w["weight"] == pytest.approx(20.0)
    assert u["weight"] == 112


def test_log_curve_means():
    d = st.describe(np.array([1.0, 10.0, 100.0, np.nan, -1.0]), None, log=True, harmonic=True)
    assert d["n"] == 4 and d["nMissing"] == 1 and d["nNonPositive"] == 1
    # geometric / harmonic means over the positive values only
    assert d["geomean"] == pytest.approx(10.0)
    assert d["harmean"] == pytest.approx(3 / 1.11)


def test_describe_empty_is_nan_with_zero_n():
    d = st.describe(np.array([np.nan, np.nan]), np.array([1.0, 1.0]), log=True)
    assert d["n"] == 0 and d["nMissing"] == 2 and math.isnan(d["mean"]) and math.isnan(d["p50"])


# --------------------------------------------------------------- fits
def test_rma_vs_ols_on_known_errors_in_both_variables():
    rng = np.random.default_rng(7)
    t = rng.normal(size=200_000)
    x = t + rng.normal(scale=0.5, size=t.size)  # var(x) = 1.25
    y = 2 * t + 3 + rng.normal(scale=1.0, size=t.size)  # var(y) = 5
    ols = st.fit_line(x, y, None, "linear")
    rma = st.fit_line(x, y, None, "rma")
    assert ols["slope"] == pytest.approx(2 / 1.25, rel=0.01)  # attenuated by noise in x
    assert rma["slope"] == pytest.approx(math.sqrt(5 / 1.25), rel=0.01)  # = 2
    assert rma["intercept"] == pytest.approx(3, abs=0.02)
    assert ols["r"] == pytest.approx(rma["r"]) and ols["r2"] == pytest.approx(ols["r"] ** 2)
    assert st.equation_text(rma, "PHIT", "K", False, True).startswith("log10(K) = ")


def test_correlations():
    x = np.arange(100.0)
    assert st.weighted_pearson(x, 2 * x + 1) == pytest.approx(1.0)
    assert st.spearman(x, np.exp(x / 10)) == pytest.approx(1.0)  # monotonic, non-linear
    assert st.weighted_pearson(x, np.exp(x / 10)) < 0.9


# ------------------------------------------------------------ grouping
def test_group_order_and_labels():
    p = make_project()
    s = p.samples(["PHIT", "FACIES"])
    zg = st.group_samples(p, s, "zone")
    assert [g.key for g in zg.groups] == ["Upper", "Middle", "Lower"]
    assert zg.n_ungrouped == int((s["ZONE"] == -1).sum()) > 0
    wg = st.group_samples(p, s, "well")
    assert [g.key for g in wg.groups] == ["W1", "W2", "W3", "W4"]
    wz = st.group_samples(p, s, "well_zone")
    assert [g.key for g in wz.groups][:4] == ["W1|Upper", "W1|Middle", "W1|Lower", "W2|Upper"]
    fg = st.group_samples(p, s, "FACIES")
    assert [(g.code, g.label) for g in fg.groups] == [(0, "Shale"), (1, "Sand"), (2, "Carbonate")]
    with pytest.raises(ValueError):
        st.group_samples(p, s, "PHIT")  # continuous curve is not a grouping


def test_statistics_by_zone_known_means():
    p = make_project()
    s = p.samples(["PHIT", "KLOGH"])
    res = st.statistics(p, s, ["PHIT", "KLOGH"], "zone")
    by = {g["key"]: g["stats"] for g in res["groups"]}
    assert by["Upper"]["PHIT"]["mean"] == pytest.approx(0.20)
    assert by["Lower"]["PHIT"]["mean"] == pytest.approx(0.15)
    # Middle: linear 0.10 -> 0.20 in every well -> thickness-weighted mean 0.15
    assert by["Middle"]["PHIT"]["mean"] == pytest.approx(0.15, abs=2e-3)
    assert by["Middle"]["PHIT"]["p10"] < by["Middle"]["PHIT"]["p50"] < by["Middle"]["PHIT"]["p90"]
    assert by["Lower"]["KLOGH"]["geomean"] == pytest.approx(10 ** 0.5)
    assert "harmean" in by["Lower"]["KLOGH"] and "geomean" not in by["Lower"]["PHIT"]
    assert res["overall"]["stats"]["PHIT"]["n"] == sum(g["stats"]["PHIT"]["n"] for g in res["groups"])


# ------------------------------------------------------------ histogram
def test_histogram_continuous_shared_edges_and_fractions():
    p = make_project()
    s = p.samples(["PHIT"])
    h = st.histogram(p, s, "PHIT", "well")
    nb = len(h["edges"]) - 1
    assert st.MIN_BINS <= nb <= st.MAX_BINS
    for b in [h["overall"], *h["groups"]]:
        assert len(b["counts"]) == nb
        assert sum(b["fraction"]) + b["fractionBelow"] + b["fractionAbove"] == pytest.approx(1.0)
        assert len(b["cdf"]["x"]) <= 200 and np.all(np.diff(b["cdf"]["x"]) >= 0)
    assert sum(sum(g["counts"]) for g in h["groups"]) == sum(h["overall"]["counts"])
    hk = st.histogram(p, p.samples(["KLOGH"]), "KLOGH", bins=12)
    assert hk["log"] and len(hk["edges"]) == 13
    np.testing.assert_allclose(np.diff(np.log10(hk["edges"])), np.diff(np.log10(hk["edges"]))[0])


def test_histogram_user_range_counts_outside():
    p = make_project()
    h = st.histogram(p, p.samples(["PHIT"]), "PHIT", value_range=(0.12, 0.18), bins=6, weighted=False)
    o = h["overall"]
    s = p.samples(["PHIT"], dropna="any")["PHIT"]
    assert o["fractionBelow"] == pytest.approx((s < 0.12).mean())
    assert o["fractionAbove"] == pytest.approx((s > 0.18).mean())


def test_histogram_robust_range_ignores_single_spike():
    t = np.r_[np.linspace(0, 1, 1000), 50.0]
    lo, hi = st.robust_range(t)
    assert lo == 0 and hi < 2


def test_histogram_discrete_proportions_sum_to_one():
    p = make_project()
    h = st.histogram(p, p.samples(["FACIES"]), "FACIES", "zone")
    assert h["kind"] == "discrete" and [c["name"] for c in h["codes"]] == ["Shale", "Sand", "Carbonate"]
    for b in [h["overall"], *h["groups"]]:
        assert sum(b["fraction"]) == pytest.approx(1.0)
    middle = next(g for g in h["groups"] if g["key"] == "Middle")
    assert middle["fraction"][0] == pytest.approx(0.5, abs=0.02)  # Shale in the upper half
    lower = next(g for g in h["groups"] if g["key"] == "Lower")
    assert lower["fraction"] == pytest.approx([0, 0, 1])


# ------------------------------------------------------------- crossplot
def test_crossplot_fit_is_on_all_samples_and_subsample_keeps_every_stratum():
    p = make_project()
    s = p.samples(["PHIT", "KLOGH"])
    r = st.crossplot(p, s, "PHIT", "KLOGH", group_by="zone", max_points=120, fit="rma")
    assert r["y"]["log"] and not r["x"]["log"]
    assert r["decimated"] and r["nShown"] <= 120 and r["fit"]["n"] == r["nTotal"]
    # planted exactly: log10(K) = 10*PHIT - 1
    assert r["fit"]["slope"] == pytest.approx(10) and r["fit"]["intercept"] == pytest.approx(-1)
    assert r["fit"]["equation"] == "log10(KLOGH) = 10*PHIT - 1"
    strata = set(zip(r["points"]["well"].tolist(), r["points"]["zone"].tolist()))
    full = set(zip(s.dropna(subset=["PHIT"])["WELL"].cat.codes, s.dropna(subset=["PHIT"])["ZONE"]))
    assert strata == full
    again = st.crossplot(p, s, "PHIT", "KLOGH", group_by="zone", max_points=120, fit="rma")
    np.testing.assert_array_equal(again["points"]["md"], r["points"]["md"])  # reproducible
    assert r["density"]["counts"].sum() == r["nTotal"]
    assert r["pearson"] == pytest.approx(1.0) and r["spearman"] == pytest.approx(1.0)


def test_stratified_subsample_bounds():
    strata = np.r_[np.zeros(10_000, int), np.ones(5, int), np.full(300, 2)]
    k = st.stratified_subsample(strata, 1000)
    assert k.size <= 1000 and np.all(np.diff(k) > 0)
    assert (strata[k] == 1).sum() == 5  # small stratum kept whole
    assert (strata[k] == 2).sum() >= 25


# ------------------------------------------------------- correlation matrix
def test_correlation_matrix_pairwise_n():
    p = make_project()
    s = p.samples(["PHIT", "KLOGH", "VSH"])
    s.loc[s.index[:50], "VSH"] = np.nan
    r = st.correlation_matrix(s, ["PHIT", "KLOGH", "VSH"], log=["KLOGH"])
    n_phit = int(s["PHIT"].notna().sum())
    assert r["n"][0][1] == n_phit
    assert r["n"][0][2] == int((s["PHIT"].notna() & s["VSH"].notna()).sum())
    assert r["matrix"][0][1] == pytest.approx(1.0)  # log10(K) is linear in PHIT
    assert r["matrix"][0][2] == pytest.approx(-1.0)
    sp = st.correlation_matrix(s, ["PHIT", "KLOGH"], method="spearman")
    assert sp["matrix"][0][1] == pytest.approx(1.0)


# --------------------------------------------------------- vertical trend
def test_vertical_trend_recovers_planted_trend_across_thicknesses():
    p = make_project()
    r = trends.vertical_trend(p, "PHIT", "Middle", n_layers=10)
    centres = np.array(r["layerCentre"])
    np.testing.assert_allclose(r["mean"], middle_phit(centres), atol=2e-3)
    assert r["nWells"] == [4] * 10 and r["nWellsExcluded"] == 0
    # every well (Middle is 20, 35, 40, 60 m thick) shows the same proportional profile
    np.testing.assert_allclose(r["perWell"], np.tile(middle_phit(centres), (4, 1)), atol=6e-3)
    assert sum(r["n"]) == r["nSamples"]


def test_vertical_trend_excludes_wells_without_base():
    p = make_project()
    r = trends.vertical_trend(p, "PHIT", "Lower", n_layers=5)
    assert r["nWellsExcluded"] == 1 and r["excludedWells"][0]["well"] == "W4"
    assert "base" in r["excludedWells"][0]["reason"]
    assert r["wells"] == ["W1", "W2", "W3"]
    # measured from the top, W4's open-base run is still usable
    top = trends.vertical_trend(p, "PHIT", "Lower", reference="top", layer_thickness=5)
    assert top["nWellsExcluded"] == 0 and top["layerThickness"] == 5
    assert top["layerTop"][:3] == [0, 5, 10]


def test_vertical_proportion_curve_for_facies():
    p = make_project()
    r = trends.vertical_trend(p, "FACIES", "Middle", n_layers=10)
    props = np.asarray(r["proportions"])  # [code, layer]
    np.testing.assert_allclose(np.nansum(props, axis=0), 1.0)
    np.testing.assert_allclose(props[0, :5], 1.0)  # Shale in the upper half
    np.testing.assert_allclose(props[1, 5:], 1.0)  # Sand in the lower half
    assert r["perWell"].shape == (4, 3, 10)
    assert sum(r["globalProportions"]) == pytest.approx(1.0)


def test_vertical_trend_empty_selection():
    p = make_project()
    r = trends.vertical_trend(p, "PHIT", "Middle", Filter(wells=["nope"]))
    assert r["nSamples"] == 0 and r["wells"] == [] and all(n == 0 for n in r["n"])


# ------------------------------------------------------------ depth trend
def test_depth_trend_recovers_exponential_compaction():
    z = np.arange(1000.0, 3000.0, 1.0)
    phi = 0.35 * np.exp(-0.0004 * z)
    data = pd.DataFrame({"MD": z, "X": 0.0, "Y": 0.0, "TVDSS": z, "ZONE": 0, "PHIT": phi})
    p = Project("c", wells=[Well("A", 0, 0, data=data)], curves=[CurveMeta("PHIT", family="porosity")],
                zones=[Zone(0, "Z")])
    r = trends.depth_trend(p, "PHIT", bin_size=100)
    e = r["fits"]["exponential"]
    assert e["phi0"] == pytest.approx(0.35) and e["c"] == pytest.approx(0.0004) and e["r2"] == pytest.approx(1.0)
    assert r["fits"]["linear"]["slope"] < 0
    assert len(r["bins"]["n"]) == 20 and sum(r["bins"]["n"]) == r["nTotal"]
    assert r["perWell"][0]["n"] == z.size


def test_depth_trend_empty():
    p = make_project()
    r = trends.depth_trend(p, "PHIT", Filter(wells=["nope"]))
    assert r["nTotal"] == 0 and r["fits"] == {}
