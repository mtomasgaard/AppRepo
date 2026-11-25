"""Scale-up, declustering and the transformation sequence of the modelling engine."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from logatlas.modeling import scaleup as su
from logatlas.modeling.simbox import SimBox
from logatlas.modeling.transform import NormalScoreTable, Transform, TransformSpec, physical_bounds
from logatlas.modeling.variogram import ModelingError

BOX = SimBox((20, 16, 10), 50.0, 50.0, 1.0, (1.0, 0.0), (0.0, 1.0))


def spec(**kw) -> TransformSpec:
    return TransformSpec.from_dict(kw)


def cells(n=300, seed=0):
    rng = np.random.default_rng(seed)
    flat = rng.choice(BOX.n_cells, n, replace=False)
    bi, bj, bk = np.unravel_index(flat, BOX.shape)
    return rng, bi, bj, bk


# ------------------------------------------------------------- normal scores
def test_normal_score_table_round_trip_and_weights():
    rng = np.random.default_rng(1)
    v = rng.lognormal(0.0, 1.0, 400)
    w = rng.uniform(0.2, 3.0, 400)
    t = NormalScoreTable(v, w)
    y = t.own_scores
    np.testing.assert_allclose(t.backward(y), v, rtol=1e-12)  # exact round trip at the data
    np.testing.assert_allclose(t.backward(t.forward(v)), v, rtol=1e-9)
    # the scores are N(0, 1) under the weights, not under equal counting
    wn = w / w.sum()
    assert abs(wn @ y) < 0.02 and (wn @ y**2) == pytest.approx(1.0, abs=0.05)
    assert np.all(np.diff(y[np.argsort(v)]) > 0)  # monotone
    # a standard normal field back-transforms to the WEIGHTED distribution of the data
    back = t.backward(np.random.default_rng(2).standard_normal(200_000))
    order = np.argsort(v)
    cdf = np.cumsum(w[order]) / w.sum()
    for q in (0.1, 0.5, 0.9):
        target = v[order][np.searchsorted(cdf, q)]
        assert np.quantile(back, q) == pytest.approx(target, rel=0.08)
    assert back.min() >= v.min() and back.max() <= v.max()  # tails stop at the data extremes
    mean, std = t.moments()
    assert mean == pytest.approx(float(wn @ v), rel=0.02)


def test_tied_values_get_distinct_scores_but_one_value_back():
    v = np.array([0.0] * 50 + [1.0] * 30 + list(np.linspace(0.1, 0.9, 20)))
    t = NormalScoreTable(v)
    assert np.unique(t.own_scores).size == v.size
    # ties are ranked at random: no pattern follows the order of the cells
    assert abs(np.corrcoef(np.arange(50), t.own_scores[:50])[0, 1]) < 0.4
    np.testing.assert_allclose(t.backward(t.own_scores), v, atol=1e-12)
    # half of a standard normal field falls in the spike at 0, 30 % in the spike at 1
    back = t.backward(np.random.default_rng(0).standard_normal(100_000))
    assert np.mean(back == 0.0) == pytest.approx(0.495, abs=0.01)
    assert np.mean(back == 1.0) == pytest.approx(0.295, abs=0.01)


# -------------------------------------------------------------------- trends
def test_trends_are_removed_and_restored():
    rng, bi, bj, bk = cells(600)
    vertical = 0.25 - 0.012 * np.arange(10)
    lateral = 0.0008 * (bi - 10) * 50.0 / 50.0  # +0.0008 per cell along I
    noise = 0.01 * rng.standard_normal(600)
    v = vertical[bk] + lateral + noise
    tr = Transform(spec(verticalTrend={"mode": "data", "smooth": 1}, lateralTrend={"order": 1}), BOX, bi, bj, bk, v, np.ones(600))
    # the fitted trends are the ones put in
    assert np.abs(tr.vertical - tr.vertical.mean() - (vertical - vertical.mean())).max() < 0.004
    grad = (tr.lateral[15, 8] - tr.lateral[5, 8]) / 10
    assert grad == pytest.approx(0.0008, rel=0.1)
    # the normal scores carry no trend any more
    assert abs(np.corrcoef(tr.y, bk)[0, 1]) < 0.05 and abs(np.corrcoef(tr.y, bi)[0, 1]) < 0.05
    assert tr.y.mean() == pytest.approx(0.0, abs=1e-9) and tr.y.std() == pytest.approx(1.0, abs=0.01)
    # back-transform: exact at the data, and a zero field returns trend + median residual
    np.testing.assert_allclose(tr.backward_at(tr.y, bi, bj, bk), v, atol=1e-6)
    zero = tr.backward(np.zeros(BOX.shape))
    assert np.abs(zero[10, 8, :] - vertical).max() < 0.005
    assert zero[18, 8, 5] - zero[2, 8, 5] == pytest.approx(16 * 0.0008, rel=0.15)
    d = tr.describe()
    assert d["verticalTrend"]["k"] == list(range(1, 11)) and len(d["verticalTrend"]["values"]) == 10


def test_vertical_trend_modes_and_lateral_extrapolation_guard():
    rng, bi, bj, bk = cells(200)
    v = 0.3 - 0.02 * bk + 0.005 * rng.standard_normal(200)
    lin = Transform(spec(verticalTrend={"mode": "linear"}), BOX, bi, bj, bk, v, np.ones(200))
    assert np.diff(lin.vertical).mean() == pytest.approx(-0.02, rel=0.03)
    user = Transform(spec(verticalTrend={"mode": "user", "values": [0.3, 0.12]}), BOX, bi, bj, bk, v, np.ones(200))
    np.testing.assert_allclose(user.vertical, np.linspace(0.3, 0.12, 10))
    # layers without data are filled from their neighbours
    keep = bk != 4
    gap = Transform(spec(verticalTrend={"mode": "data", "smooth": 0}), BOX, bi[keep], bj[keep], bk[keep], v[keep], np.ones(keep.sum()))
    assert gap.vertical[4] == pytest.approx((gap.vertical[3] + gap.vertical[5]) / 2)
    # a lateral trend is never extrapolated beyond the values it takes at the data
    west = bi < 8
    lat = Transform(spec(lateralTrend={"order": 1}), BOX, bi[west], bj[west], bk[west], (v + 0.01 * bi)[west], np.ones(west.sum()))
    assert lat.lateral.max() <= lat.lateral[:8].max() + 1e-12
    with pytest.raises(ModelingError, match="grid columns"):
        Transform(spec(lateralTrend={"order": 2}), BOX, bi[:5], bj[:5], bk[:5], v[:5], np.ones(5))


def test_log_transform_truncation_and_output_range():
    rng, bi, bj, bk = cells(300)
    k = rng.lognormal(3.0, 1.5, 300)
    k[:3] = [0.0, -1.0, 1e6]
    tr = Transform(spec(log=True, truncate={"max": 20000.0}), BOX, bi, bj, bk, k, np.ones(300))
    assert tr.n_dropped == 2 and (~tr.valid[:2]).all() and tr.n_clipped == 1
    ok = tr.valid
    back = tr.backward_at(tr.y[ok], bi[ok], bj[ok], bk[ok])
    np.testing.assert_allclose(back, np.minimum(k[ok], 20000.0), rtol=1e-5)
    field = tr.backward(np.random.default_rng(3).standard_normal(BOX.shape))
    assert field.min() >= tr.out_min > 0 and field.max() <= 20000.0
    assert np.median(np.log10(field)) == pytest.approx(np.median(np.log10(k[ok])), abs=0.15)
    clipped = Transform(spec(outputRange={"min": 0.0, "max": 0.3}), BOX, bi, bj, bk, rng.uniform(0, 0.5, 300), np.ones(300))
    assert clipped.backward(np.full(BOX.shape, 3.0)).max() == pytest.approx(0.3)


# ------------------------------------------------------ target distributions
def test_declustered_target_distribution_changes_the_histogram_not_the_data():
    rng, bi, bj, bk = cells(300)
    v = np.where(np.arange(300) < 150, rng.normal(0.25, 0.02, 300), rng.normal(0.10, 0.02, 300))
    w = np.where(np.arange(300) < 150, 0.2, 1.8)  # the high half is over-sampled
    naive = Transform(spec(distribution={"source": "blocked"}), BOX, bi, bj, bk, v, w)
    decl = Transform(spec(distribution={"source": "declustered"}), BOX, bi, bj, bk, v, w)
    z = np.random.default_rng(4).standard_normal(BOX.shape)
    assert naive.backward(z).mean() == pytest.approx(v.mean(), abs=0.006)
    assert decl.backward(z).mean() == pytest.approx(np.average(v, weights=w), abs=0.006)
    assert decl.backward(z).mean() < naive.backward(z).mean() - 0.04
    for tr in (naive, decl):  # both honour every datum exactly
        np.testing.assert_allclose(tr.backward_at(tr.y, bi, bj, bk), v, atol=1e-6)
    assert decl.declustered[0] == pytest.approx(np.average(v, weights=w)) and decl.naive[0] == pytest.approx(v.mean())


def test_raw_log_target_keeps_log_scale_variability():
    rng, bi, bj, bk = cells(200)
    cell_mean = rng.normal(0.2, 0.03, 200)
    rep = 12
    raw = {
        "bi": np.repeat(bi, rep), "bj": np.repeat(bj, rep), "bk": np.repeat(bk, rep),
        "value": np.repeat(cell_mean, rep) + rng.normal(0, 0.04, 200 * rep), "W": np.full(200 * rep, 0.15),
    }
    blocked = raw["value"].reshape(200, rep).mean(axis=1)
    tr = Transform(spec(distribution={"source": "logs"}), BOX, bi, bj, bk, blocked, np.ones(200), raw)
    np.testing.assert_allclose(tr.backward_at(tr.y, bi, bj, bk), blocked, atol=1e-6)  # still exact at the wells
    assert tr.y.std() < 0.85  # block averages are less variable than the logs they came from
    field = tr.backward(np.random.default_rng(5).standard_normal(BOX.shape))
    assert field.std() == pytest.approx(raw["value"].std(), rel=0.06)
    assert field.std() > blocked.std() * 1.2


def test_raw_log_target_counts_every_cell_once_whatever_its_number_of_samples():
    """F1 of the review: a lateral cell holding 150 log samples must weigh as one cell (its
    declustering weight), not as 150 samples, or one horizontal well takes over the target."""
    rng, bi, bj, bk = cells(100, seed=3)
    lateral = np.arange(100) < 20  # 20 cells of a horizontal well in good rock
    per_cell = np.where(lateral, 150, 6)
    cell_of = np.repeat(np.arange(100), per_cell)
    level = np.where(lateral, 0.30, 0.15)
    raw = {
        "bi": bi[cell_of], "bj": bj[cell_of], "bk": bk[cell_of],
        "value": level[cell_of] + rng.normal(0, 0.01, cell_of.size), "W": np.full(cell_of.size, 0.15),
        "well": np.where(lateral[cell_of], 1, 0),
    }
    blocked = np.bincount(cell_of, raw["value"]) / per_cell
    w = np.where(lateral, 0.5, 1.125)  # declustering weights, mean 1: the lateral cells are down-weighted
    tr = Transform(spec(distribution={"source": "logs"}), BOX, bi, bj, bk, blocked, w, raw,
                   wells=lateral.astype(int), well_names=["V", "H"])
    want = np.average(level, weights=w)  # 0.30 x 10 / 100 + 0.15 x 90 / 100 = 0.165
    assert tr.target_moments[0] == pytest.approx(want, abs=0.002)
    # before the fix the samples weighed W x w_cell: (3000 x 0.5 x 0.30 + 480 x 1.125 x 0.15) / ... = 0.26
    assert np.average(raw["value"], weights=raw["W"] * w[cell_of]) > 0.25
    shares = {e["well"]: e["share"] for e in tr.describe()["distribution"]["wellShares"]}
    assert shares["H"] == pytest.approx(0.10, abs=1e-9) and shares["V"] == pytest.approx(0.90, abs=1e-9)
    field = tr.backward(np.random.default_rng(1).standard_normal(BOX.shape))
    assert field.mean() == pytest.approx(want, abs=0.006)
    np.testing.assert_allclose(tr.backward_at(tr.y, bi, bj, bk), blocked, atol=1e-6)


def test_parametric_distributions():
    rng, bi, bj, bk = cells(300)
    v = rng.normal(0.18, 0.04, 300)
    z = np.random.default_rng(6).standard_normal(BOX.shape)
    data = Transform(spec(distribution={"source": "normal"}), BOX, bi, bj, bk, v, np.ones(300))
    assert data.backward(z).mean() == pytest.approx(v.mean(), abs=0.004)
    np.testing.assert_allclose(data.backward_at(data.y, bi, bj, bk), v, atol=1e-6)
    user = Transform(spec(distribution={"source": "normal", "mean": 0.25, "std": 0.02}, outputRange={"min": 0, "max": 1}), BOX, bi, bj, bk, v, np.ones(300))
    f = user.backward(z)
    assert f.mean() == pytest.approx(0.25, abs=0.002) and f.std() == pytest.approx(0.02, rel=0.05)
    # with a trend, the requested moments are those of the whole field: the trend carries part of the variance
    trend = Transform(
        spec(distribution={"source": "normal", "mean": 0.25, "std": 0.05}, verticalTrend={"mode": "user", "values": [0.2, 0.3]},
             outputRange={"min": -1, "max": 1}),
        BOX, bi, bj, bk, v, np.ones(300),
    )
    f = trend.backward(z)
    assert f.mean() == pytest.approx(0.25, abs=0.003) and f.std() == pytest.approx(0.05, rel=0.06)
    assert f[:, :, 9].mean() - f[:, :, 0].mean() == pytest.approx(0.1, abs=0.01)
    # lognormal: mean and std are the ARITHMETIC moments of the property
    k = rng.lognormal(4.0, 1.0, 300)
    ln = Transform(spec(distribution={"source": "lognormal", "mean": 100.0, "std": 150.0}, outputRange={"min": 1e-6, "max": 1e9}), BOX, bi, bj, bk, k, np.ones(300))
    big = ln.backward(np.random.default_rng(7).standard_normal((200, 200, 10))[:20, :16, :])
    sample = ln._back(np.random.default_rng(7).standard_normal(400_000), 0.0)
    assert sample.mean() == pytest.approx(100.0, rel=0.05) and sample.std() == pytest.approx(150.0, rel=0.15)
    assert big.min() > 0
    with pytest.raises(ModelingError):
        TransformSpec.from_dict({"distribution": {"source": "weibull"}})


def test_parametric_law_is_truncated_to_the_physical_range():
    """F2 of the review: N(0.18, 0.09) for porosity used to write negative porosity (the output
    range was widened to +-4 sigma). The law is now truncated to [0, 1]: no value leaves the
    physical range and the field follows the truncated normal law, whose moments are reported."""
    from scipy.special import ndtr
    from scipy.stats import norm

    rng, bi, bj, bk = cells(300)
    v = np.clip(rng.normal(0.18, 0.09, 300), 0.0, None)
    assert physical_bounds("porosity", v) == (0.0, 1.0) and physical_bounds("perm", [1.0, 5000.0]) == (0.0, None)
    assert physical_bounds("gr", v) == (None, None) and physical_bounds("porosity", [3.0, 25.0]) == (None, None)
    tr = Transform(spec(distribution={"source": "normal", "mean": 0.18, "std": 0.09}), BOX, bi, bj, bk, v, np.ones(300),
                   bounds=(0.0, 1.0))
    assert (tr.out_min, tr.out_max) == (0.0, 1.0)
    y = np.random.default_rng(8).standard_normal(400_000)
    f = tr._back(y, 0.0)
    assert f.min() >= 0.0 and (f == 0).mean() < 1e-4  # no negative porosity and no spike at the bound
    a = -0.18 / 0.09  # truncated N(0.18, 0.09) on [0, 1]: mean = mu + sigma phi(a) / (1 - G(a))
    lam = norm.pdf(a) / (1 - ndtr(a))
    mean = 0.18 + 0.09 * lam
    std = 0.09 * np.sqrt(1 + a * lam - lam**2)
    assert f.mean() == pytest.approx(mean, abs=6e-4) and f.std() == pytest.approx(std, abs=6e-4)
    expected = tr.describe()["distribution"]["expected"]
    assert expected["mean"] == pytest.approx(mean, abs=2e-4) and expected["std"] == pytest.approx(std, abs=2e-4)
    # the quantiles are those of the truncated law, and the wells are still exact
    assert np.quantile(f, 0.5) == pytest.approx(0.18 + 0.09 * norm.ppf(ndtr(a) + 0.5 * (1 - ndtr(a))), abs=1e-3)
    np.testing.assert_allclose(tr.backward_at(tr.y, bi, bj, bk), v, atol=1e-6)
    # the old default (+-4 sigma) would have put ~2.3 % of the cells below zero
    assert ndtr(a) > 0.02
    # without a physical bound the law is truncated to the data range
    other = Transform(spec(distribution={"source": "normal", "mean": 0.18, "std": 0.09}), BOX, bi, bj, bk, v, np.ones(300))
    g = other._back(y, 0.0)
    assert g.min() >= v.min() - 1e-7 and g.max() <= v.max() + 1e-7
    # with a trend the bound holds cell by cell
    tt = Transform(spec(distribution={"source": "normal", "mean": 0.15, "std": 0.1}, verticalTrend={"mode": "user", "values": [0.05, 0.3]}),
                   BOX, bi, bj, bk, v, np.ones(300), bounds=(0.0, 1.0))
    field = tt.backward(np.random.default_rng(9).standard_normal(BOX.shape))
    assert field.min() >= 0.0 and field[:, :, 0].mean() < field[:, :, -1].mean()
    # lognormal permeability: bounded below by 0 only, the arithmetic moments are kept
    k = rng.lognormal(4.0, 1.0, 300)
    ln = Transform(spec(distribution={"source": "lognormal", "mean": 300.0, "std": 600.0}), BOX, bi, bj, bk, k, np.ones(300),
                   bounds=(0.0, None))
    assert ln.out_max == np.inf and ln.describe()["outputRange"]["max"] is None
    e = ln.describe()["distribution"]["expected"]
    assert e["mean"] == pytest.approx(300.0, rel=1e-3) and e["std"] == pytest.approx(600.0, rel=1e-2)


# ------------------------------------------------------------------ scale-up
def _samples(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["WELL", "I", "J", "K", "DMD", "V", "ZONE", "FAC"])
    df["WELL"] = pd.Categorical(df["WELL"], categories=["A", "B"])
    df["W"] = df["DMD"]
    for c in ("X", "Y", "TVDSS", "MD"):
        df[c] = np.arange(len(df), dtype=float)
    return df


def test_scale_up_methods_weighting_bias_zone_match_and_coverage():
    rows = [
        # cell (1,1,1): three samples, lengths 0.6 / 0.2 / 0.2
        ("A", 1, 1, 1, 0.6, 100.0, 0, 1), ("A", 1, 1, 1, 0.2, 10.0, 0, 1), ("A", 1, 1, 1, 0.2, 1.0, 0, 0),
        # cell (2,1,1): one sample from each well
        ("A", 2, 1, 1, 0.2, 4.0, 0, 1), ("B", 2, 1, 1, 0.6, 8.0, 0, 1),
        # cell (3,1,1): its only sample carries another zone's log
        ("B", 3, 1, 1, 1.0, 5.0, 1, 0),
        # cell (4,1,1): barely clipped
        ("B", 4, 1, 1, 0.05, 7.0, 0, 0),
    ]
    s = _samples(rows)
    dz = np.ones(BOX.shape)

    def run(discrete=False, **kw):
        return su.scale_up(s, s["FAC" if discrete else "V"].to_numpy(float), BOX, dz, su.ScaleUpSpec.from_dict(kw), ["A", "B"], zone_code=0, discrete=discrete)

    def value(res, i):
        c = res.cells
        return float(c.loc[c["bi"] == i, "VALUE"].iloc[0])

    r = run()
    assert r.counts["nZoneMismatch"] == 1 and set(r.cells["bi"]) == {1, 2, 4}
    assert value(r, 1) == pytest.approx(0.6 * 100 + 0.2 * 10 + 0.2 * 1)  # length-weighted arithmetic
    assert value(r, 2) == pytest.approx((0.2 * 4 + 0.6 * 8) / 0.8)
    assert int(r.cells.loc[r.cells["bi"] == 2, "WELL"].iloc[0]) == 1  # well B has most length there
    assert value(run(weighting="equal"), 1) == pytest.approx(37.0)
    assert value(run(method="harmonic"), 1) == pytest.approx(1 / (0.6 / 100 + 0.2 / 10 + 0.2 / 1))
    assert value(run(method="geometric"), 1) == pytest.approx(10 ** (0.6 * 2 + 0.2 * 1 + 0.2 * 0))
    assert value(run(method="median"), 1) == pytest.approx(100.0)  # more than half the length is at 100
    assert value(run(method="median", weighting="equal"), 1) == pytest.approx(10.0)
    assert value(run(method="minimum"), 1) == 1.0 and value(run(method="maximum"), 1) == 100.0
    assert value(run(method="rms"), 1) == pytest.approx(np.sqrt(0.6 * 1e4 + 0.2 * 100 + 0.2))
    # bias to the facies log: cell (1,1,1) is facies 1 by length, so the facies-0 sample is left out
    b = run(biasCurve="FAC")
    assert value(b, 1) == pytest.approx((0.6 * 100 + 0.2 * 10) / 0.8) and b.counts["nBiasDropped"] == 1
    assert float(b.cells.loc[b.cells["bi"] == 1, "BIAS"].iloc[0]) == 1.0
    # discrete logs: most-of by length
    assert value(run(discrete=True), 1) == 1.0
    # zone match off keeps the foreign-zone sample; coverage / sample-count thresholds drop clipped cells
    assert set(run(zoneMatch=False).cells["bi"]) == {1, 2, 3, 4}
    assert set(run(minCoverage=0.25).cells["bi"]) == {1, 2}
    assert set(run(minSamples=2).cells["bi"]) == {1, 2}
    assert len(r.samples) == r.counts["nUsed"] == 6
    with pytest.raises(ModelingError):
        su.ScaleUpSpec.from_dict({"method": "mode"})


def test_declustering_weights_stop_a_lateral_from_dominating():
    # 6 vertical wells through 10 layers, plus a lateral placing 12 cells in layer 3
    vi = np.repeat([2, 6, 10, 14, 18, 4], 10)
    vj = np.repeat([3, 12, 5, 10, 2, 14], 10)
    vk = np.tile(np.arange(10), 6)
    li, lj, lk = np.arange(4, 16), np.full(12, 8), np.full(12, 3)
    bi, bj, bk = np.r_[vi, li], np.r_[vj, lj], np.r_[vk, lk]
    w = su.decluster_weights(bi, bj, bk, 8.0, 8.0, 1.0)
    assert w.mean() == pytest.approx(1.0)
    lateral_share, naive_share = w[60:].sum() / w.sum(), 12 / 72
    assert lateral_share < 0.5 * naive_share  # 12 cells count for about 2 declustering cells
    assert w[60:].mean() < 0.3 * w[:60].mean()
    # in the lateral's layer it weighs about as much as two of the six vertical wells, not twelve
    layer3 = bk == 3
    assert w[layer3][6:].sum() / w[layer3][:6].sum() == pytest.approx(2 / 6, abs=0.2)
    # a huge declustering cell gives every layer the same total weight; a one-cell lattice changes nothing
    np.testing.assert_allclose(su.decluster_weights(bi, bj, bk, 1.0, 1.0, 1.0), 1.0)
    assert su.default_decluster_cell(BOX, 4) == pytest.approx(np.sqrt(20 * 16 * 2500 / 4))
