"""Facies simulation (truncated Gaussian fields with vertical proportion curves), the
facies -> porosity -> permeability -> N/G chain and coupled realisation sets."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import linalg

xtgeo = pytest.importorskip("xtgeo")

from logatlas.api.core import ApiError  # noqa: E402
from logatlas.modeling import facies as fc  # noqa: E402
from logatlas.modeling import gaussian as g  # noqa: E402
from logatlas.modeling.simbox import SimBox  # noqa: E402
from logatlas.modeling.variogram import ModelingError, Variogram  # noqa: E402

from helpers_modeling import VARIO, arr, make_case, params  # noqa: E402

BOX = SimBox((60, 60, 10), 50.0, 50.0, 1.0, (1.0, 0.0), (0.0, 1.0))


def spec(truncation=None, proportions=None) -> fc.FaciesSpec:
    return fc.FaciesSpec.from_dict(truncation, proportions)


@pytest.fixture(scope="module")
def case():
    return make_case()


# ----------------------------------------------------------- proportion curves
def test_proportion_curves_from_blocked_facies():
    rng = np.random.default_rng(0)
    nk = 10
    bk = np.repeat(np.arange(nk), 30)
    p_true = np.linspace(0.8, 0.2, nk)  # facies 0 thins downwards
    index = (rng.random(bk.size) > p_true[bk]).astype(int)
    w = np.ones(bk.size)
    p = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"smooth": 1, "prior": 0}), [0, 1])
    assert p.shape == (nk, 2) and np.allclose(p.sum(axis=1), 1.0)
    assert np.abs(p[:, 0] - p_true).max() < 0.15 and p[0, 0] > p[-1, 0] + 0.3
    raw = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"smooth": 0, "prior": 0}), [0, 1])
    np.testing.assert_allclose(raw[:, 0], [(index[bk == k] == 0).mean() for k in range(nk)])
    # the prior pulls every layer towards the global proportions; an empty layer gets them outright
    heavy = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"smooth": 0, "prior": 1e6}), [0, 1])
    np.testing.assert_allclose(heavy[:, 0], (index == 0).mean(), atol=1e-3)
    keep = bk != 3
    gap = fc.proportion_curves(bk[keep], index[keep], w[keep], 2, nk, spec(proportions={"smooth": 0, "prior": 2}), [0, 1])
    assert gap[3, 0] == pytest.approx((index[keep] == 0).mean())
    const = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"mode": "constant"}), [0, 1])
    assert np.allclose(const, const[0])
    # weights (declustering) enter the counts
    ww = np.where(index == 0, 3.0, 1.0)
    assert fc.proportion_curves(bk, index, ww, 2, nk, spec(proportions={"mode": "constant"}), [0, 1])[0, 0] > const[0, 0]
    # target global fractions are honoured while the vertical shape is kept
    t = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"smooth": 1, "prior": 0, "target": {"0": 0.3, "1": 0.7}}), [0, 1])
    assert t[:, 0].mean() == pytest.approx(0.3, abs=1e-6) and np.allclose(t.sum(axis=1), 1.0) and t[0, 0] > t[-1, 0]
    user = fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"mode": "user", "values": [[1, 1], [1, 3]]}), [0, 1])
    np.testing.assert_allclose(user[[0, -1], 0], [0.5, 0.25])
    with pytest.raises(ModelingError):
        fc.proportion_curves(bk, index, w, 2, nk, spec(proportions={"mode": "user", "values": [[1, 1, 1]]}), [0, 1])


@pytest.mark.parametrize("rule", ["ordered", "hierarchical"])
def test_unconditional_truncation_follows_the_proportion_curves(rule):
    nk = BOX.shape[2]
    top = np.array([0.5, 0.3, 0.2])
    base = np.array([0.1, 0.3, 0.6])
    p = top[None, :] + (base - top)[None, :] * np.linspace(0, 1, nk)[:, None]
    t = fc.thresholds(p, rule)
    v = Variogram.from_dict({"type": "spherical", "majorRange": 400, "minorRange": 400, "verticalRange": 3})
    f = g.GaussianField(BOX, v)
    counts = np.zeros((nk, 3))
    for seed in range(6):
        fields = [f.simulate((seed, level)) for level in range(fc.n_fields(3, rule))]
        index = fc.truncate(fields, t, rule)
        for c in range(3):
            counts[:, c] += (index == c).reshape(-1, nk).sum(axis=0)
    frac = counts / counts.sum(axis=1, keepdims=True)
    assert np.abs(frac - p).max() < 0.06, np.abs(frac - p).max()


def test_ordered_rule_keeps_the_order_and_hierarchical_lets_any_facies_touch():
    p = np.tile([0.3, 0.4, 0.3], (BOX.shape[2], 1))
    v = Variogram.from_dict({"type": "gaussian", "nugget": 0.0, "majorRange": 600, "minorRange": 600, "verticalRange": 5})
    f = g.GaussianField(BOX, v)

    def contacts(index, a, b):
        n = 0
        for axis in range(3):
            lo = np.take(index, range(0, index.shape[axis] - 1), axis=axis)
            hi = np.take(index, range(1, index.shape[axis]), axis=axis)
            n += int((((lo == a) & (hi == b)) | ((lo == b) & (hi == a))).sum())
        return n

    ordered = fc.truncate([f.simulate(1)], fc.thresholds(p, "ordered"), "ordered")
    # 0 | 1 | 2 along the field: 0 and 2 meet only where the field crosses the whole band of
    # facies 1 between two neighbouring cells - a few per cent of the ordinary contacts
    assert contacts(ordered, 0, 1) > 1000 and contacts(ordered, 1, 2) > 1000
    assert contacts(ordered, 0, 2) < 0.05 * min(contacts(ordered, 0, 1), contacts(ordered, 1, 2))
    hier = fc.truncate([f.simulate((1, 0)), f.simulate((1, 1))], fc.thresholds(p, "hierarchical"), "hierarchical")
    assert min(contacts(hier, 0, 2), contacts(hier, 0, 1), contacts(hier, 1, 2)) > 1000
    assert contacts(hier, 0, 2) > 10 * contacts(ordered, 0, 2)


# ------------------------------------------------------ truncated normal sampler
def test_truncated_multivariate_normal_sampler():
    """Bounds are always honoured and the sample moments match plain rejection sampling."""
    c = np.array([[1.0, 0.8, 0.5], [0.8, 1.0, 0.8], [0.5, 0.8, 1.0]])
    chol = linalg.cholesky(c, lower=True)
    lo = np.array([0.3, -np.inf, -0.5])
    hi = np.array([np.inf, 0.2, 0.4])
    draws = np.array([fc.sample_truncated(chol, lo, hi, np.random.default_rng(s), sweeps=15) for s in range(1500)])
    assert np.all(draws >= lo) and np.all(draws <= hi)
    ref = np.random.default_rng(99).standard_normal((2_000_000, 3)) @ chol.T
    ref = ref[np.all((ref >= lo) & (ref <= hi), axis=1)]
    assert len(ref) > 5000
    np.testing.assert_allclose(draws.mean(axis=0), ref.mean(axis=0), atol=0.04)
    np.testing.assert_allclose(draws.std(axis=0), ref.std(axis=0), atol=0.04)
    assert np.corrcoef(draws[:, 0], draws[:, 2])[0, 1] == pytest.approx(np.corrcoef(ref[:, 0], ref[:, 2])[0, 1], abs=0.08)
    # fewer sweeps than the minimum are not run: the sequential start alone is biased (F5)
    diag: dict = {}
    start = fc.sample_truncated(chol, lo, hi, np.random.default_rng(0), sweeps=0, diagnostics=diag)
    assert np.all(start >= lo) and np.all(start <= hi)
    assert diag["sweeps"] == fc.MIN_SWEEPS and diag["sweepsRun"] >= fc.MIN_SWEEPS and diag["converged"]
    # far-tail intervals do not break the inverse-CDF draw
    far = fc.sample_truncated(np.eye(2), np.array([9.0, -np.inf]), np.array([np.inf, -12.0]), np.random.default_rng(1))
    assert far[0] >= 9.0 and far[1] <= -12.0 and np.isfinite(far).all()


def test_background_facies_rule():
    """F7: on Drogon Valysar the wells see 42 % channel (declustered), so 'most abundant is the
    background' made channel sand the matrix of floodplain bodies. The background is now the
    facies whose name denotes the matrix; the user can set it; abundance is the last resort."""
    names = {0: "Floodplain", 1: "Channel", 2: "Crevasse", 5: "Coal"}
    w = {0: 0.278, 1: 0.424, 2: 0.169, 5: 0.128}
    assert fc.background_facies([5, 2, 0, 1], names, w) == (0, "name")
    assert fc.background_facies([6, 12, 11, 10], {6: "Calcite", 12: "Uppershoreface", 11: "Lowershoreface", 10: "Offshore"},
                                {6: .1, 12: .4, 11: .3, 10: .2}) == (10, "name")
    assert fc.background_facies([1, 2], {1: "Sand A", 2: "Sand B"}, {1: 0.3, 2: 0.7}) == (2, "abundance")
    assert fc.background_facies([5, 2, 0, 1], names, w, chosen=1) == (1, "user")
    with pytest.raises(ModelingError, match="not among"):
        fc.background_facies([0, 1], names, w, chosen=7)


def _well_string(vtype, nugget, pattern, vrange=6.0, dz=0.5):
    n = len(pattern)
    bx = SimBox((6, 6, n + 10), 50.0, 50.0, dz, (1.0, 0.0), (0.0, 1.0))
    v = Variogram.from_dict({"type": vtype, "nugget": nugget, "majorRange": 500, "minorRange": 500, "verticalRange": vrange})
    kr = g.Kriger(g.GaussianField(bx, v), np.column_stack([np.full(n, 3), np.full(n, 3), np.arange(5, 5 + n)]))
    pat = np.asarray(pattern)
    return v, kr.L, np.where(pat == 1, 0.0, -np.inf), np.where(pat == 1, np.inf, 0.0)


def test_gibbs_sampler_against_exact_rejection_sampling_and_its_convergence_diagnostic():
    """F5 of the review. Ten consecutive well cells 0.5 m apart, spherical 6 m vertical range:
    the Gibbs draws match exact rejection sampling. A gaussian model without nugget makes the
    sampler stick (off by > 1 std after 500 sweeps): the diagnostic says so and the engine
    refuses such a facies variogram."""
    v, chol, lo, hi = _well_string("spherical", 0.0, [0, 0, 0, 1, 1, 1, 1, 0, 0, 0])
    rng = np.random.default_rng(0)
    ref = []
    while len(ref) < 1500:
        y = (chol @ rng.standard_normal((len(lo), 100_000))).T
        ref.extend(y[np.all((y >= lo) & (y <= hi), axis=1)])
    ref = np.array(ref[:1500])
    diags = [{} for _ in range(600)]
    draws = np.array([fc.sample_truncated(chol, lo, hi, np.random.default_rng(s), 20, diags[s]) for s in range(600)])
    np.testing.assert_allclose(draws.mean(axis=0), ref.mean(axis=0), atol=0.06)
    np.testing.assert_allclose(draws.std(axis=0), ref.std(axis=0), atol=0.05)
    assert np.mean([d["converged"] for d in diags]) > 0.95
    # the sequential start alone (what sweeps = 0 used to return) is far off
    starts = np.array([fc._Chain(chol, lo, hi, np.random.default_rng(s)).y for s in range(600)])
    assert np.abs(starts.mean(axis=0) - ref.mean(axis=0)).max() > 0.3
    # gaussian without nugget: refused for facies, and the sampler's diagnostic flags it
    vg, chol_g, lo_g, hi_g = _well_string("gaussian", 0.0, [0, 0, 1, 1, 0, 1, 1, 1])
    with pytest.raises(ModelingError, match="nugget of at least"):
        fc.check_facies_variogram(vg)
    fc.check_facies_variogram(Variogram.from_dict({**vg.to_dict(), "nugget": fc.GAUSSIAN_MIN_NUGGET}))
    d: dict = {}
    fc.sample_truncated(chol_g, lo_g, hi_g, np.random.default_rng(3), 20, d)
    assert not d["converged"] and d["sweepsRun"] == fc.MAX_SWEEPS and d["rhatMax"] > fc.RHAT_LIMIT
    with pytest.raises(ModelingError, match="sweeps"):
        fc.FaciesSpec.from_dict({"sweeps": 3}, None)


# ------------------------------------------------------------- through the API
def facies_params(**kw) -> dict:
    return params("FAC", **kw)


@pytest.mark.parametrize("rule", ["ordered", "hierarchical"])
def test_facies_simulation_honours_wells_and_proportions(case, rule):
    api, _, model, truth = case
    p = facies_params(truncation={"rule": rule})
    r = api.invoke("modeling_run", params=p, name=f"FAC_{rule}")
    prop = model.props[f"FAC_{rule}"]
    assert prop.discrete and prop.codes == {0: "shale", 1: "sand"} and prop.curve == "FAC"
    d = api.invoke("modeling_data", params=p)
    c = {k: arr(v) for k, v in d["cells"].items()}
    np.testing.assert_array_equal(prop.values[c["i"] - 1, c["j"] - 1, c["k"] - 1], c["value"])
    assert r["conditioning"]["nMismatchBeforeOverwrite"] == 0  # the Gaussian values already honoured the wells
    f = r["facies"]
    if rule == "hierarchical":  # F7: the background is the facies whose name denotes the matrix, not the most abundant
        assert [x["code"] for x in f["codes"]] == [1, 0] and f["background"] == {"code": 0, "name": "shale", "rule": "name"}
        assert any("background facies shale" in note for note in r["notes"])
    else:
        assert [x["code"] for x in f["codes"]] == [0, 1] and f["background"] is None
    assert set(np.unique(prop.values[:, :, :6])) == {0.0, 1.0} and np.isnan(prop.values[:, :, 6:]).all()
    # realisation-averaged proportions follow the target curves
    frac = []
    for seed in range(8):
        v = arr(api.invoke("modeling_preview", params={**p, "seed": seed}, axis="i", index=20)["values"])
        frac.append((v == 1).mean())
    si = [x["code"] for x in f["codes"]].index(1)  # position of sand in the truncation order
    target_sand = float(arr(f["targetFraction"])[si])
    assert arr(f["targetFraction"]).sum() == pytest.approx(1.0)
    assert abs(np.mean(frac) - target_sand) < 0.12
    assert abs(float(arr(f["resultFraction"])[si]) - target_sand) < 0.15
    assert arr(d["facies"]["proportions"]).shape == (6, 2)
    # the declustered fraction of the preferentially sampled sand is below the naive one
    assert float(arr(d["facies"]["declusteredFraction"])[si]) < float(arr(d["facies"]["blockedFraction"])[si])


def test_facies_parameters_and_errors(case):
    api, _, model, _ = case
    tgt = facies_params(proportions={"mode": "constant", "target": {"0": 0.8, "1": 0.2}})
    fr = []
    for seed in range(6):
        v = arr(api.invoke("modeling_preview", params={**tgt, "seed": seed}, axis="k", index=2)["values"])
        fr.append((v == 0).mean())
    assert np.mean(fr) > 0.55  # mostly shale now, apart from where the wells say sand
    own = facies_params(truncation={"rule": "hierarchical", "order": [1, 0], "variograms": {"1": {**VARIO, "majorRange": 1200.0}}})
    out = api.invoke("modeling_preview", params=own)
    assert [c["code"] for c in out["codes"]] == [1, 0] and out["fractions"]["target"] is not None
    with pytest.raises(ApiError, match="lacks facies code"):
        api.invoke("modeling_preview", params=facies_params(truncation={"order": [1]}))
    with pytest.raises(ApiError, match="truncated Gaussian"):
        api.invoke("modeling_preview", params=facies_params(algorithm="kriging"))
    with pytest.raises(ApiError, match="exists as a discrete"):
        api.invoke("modeling_run", params=facies_params(), name="FAC_X") and api.invoke("modeling_run", params=params(), name="FAC_X")


def test_facies_realisations_give_probabilities(case):
    api, _, model, _ = case
    p = facies_params(seed=2)
    r = api.invoke("modeling_realizations", params=p, name="FACSET", n=20, keep=20)
    assert set(r["summaries"]) == {"prob_0", "prob_1", "mode"} and len(r["realizations"]) == 20
    p0, p1 = (model.props[f"FACSET_prob_{c}"].values[:, :, :6] for c in (0, 1))
    np.testing.assert_allclose(p0 + p1, 1.0, atol=1e-6)
    d = api.invoke("modeling_data", params=p)
    c = {k: arr(v) for k, v in d["cells"].items()}
    wi = (c["i"] - 1, c["j"] - 1, c["k"] - 1)
    np.testing.assert_array_equal(p1[wi], (c["value"] == 1).astype(np.float32))  # certain at the wells
    assert 0.02 < ((p1 > 0.1) & (p1 < 0.9)).mean()  # uncertain away from them
    mode = model.props["FACSET_mode"]
    assert mode.discrete and mode.meta["role"] == "mode" and mode.meta["set"] == "FACSET"
    clear = p1 != p0  # ties (10 of 20) go to the first facies of the truncation order
    np.testing.assert_array_equal((mode.values[:, :, :6] == 1)[clear], (p1 > p0)[clear])


def test_facies_porosity_permeability_ntg_chain_with_coupled_realisations(case):
    """Each step uses the property made by the previous one; naming a realisation set as the
    input makes realisation r of every step use realisation r of the step before."""
    api, _, model, truth = case
    api.invoke("modeling_realizations", params=facies_params(seed=2), name="FACSET", n=4, keep=4)
    phi_p = params(perFacies={"property": "FACSET"}, scaleUp={"biasCurve": "FAC"}, seed=2)
    api.invoke("modeling_realizations", params=phi_p, name="PHISET", n=4, keep=4)
    perm_p = params("PERM", transform={"log": True}, perFacies={"property": "FACSET"},
                    secondary={"property": "PHISET", "correlation": 0.8}, seed=2)
    api.invoke("modeling_realizations", params=perm_p, name="PERMSET", n=4, keep=4)
    for r in range(1, 5):
        fac = model.props[f"FACSET_r{r:03d}"].values[:, :, :6]
        phi = model.props[f"PHISET_r{r:03d}"].values[:, :, :6]
        perm = model.props[f"PERMSET_r{r:03d}"].values[:, :, :6]
        assert phi[fac == 1].mean() > phi[fac == 0].mean() + 0.1  # porosity follows ITS facies realisation
        assert np.median(perm[fac == 1]) > 20 * np.median(perm[fac == 0])
        for code in (0, 1):
            m = fac == code
            assert np.corrcoef(np.log10(perm[m]), phi[m])[0, 1] > 0.4
    f1, f2 = (model.props[f"FACSET_r00{r}"].values[:, :, :6] for r in (1, 2))
    phi1 = model.props["PHISET_r001"].values[:, :, :6]
    swapped = f1 != f2
    assert swapped.mean() > 0.05
    # where the two facies realisations differ, porosity r1 sides with facies r1
    assert phi1[swapped & (f1 == 1)].mean() > phi1[swapped & (f1 == 0)].mean() + 0.08
    # N/G three ways: from a facies property, from an upscaled net flag, from cutoffs on logs
    ntg = api.invoke("modeling_net_to_gross", facies="FACSET_r001", netCodes=[1], name="NTG_FAC")
    v = model.props["NTG_FAC"].values[:, :, :6]
    np.testing.assert_array_equal(v, (f1 == 1).astype(np.float32))
    assert ntg["netFraction"] == pytest.approx(float((f1 == 1).mean()))
    # the N/G result carries QC: per zone, model vs the facies log of the wells and the model at the well cells
    qc = ntg["qc"]
    assert qc["curve"] == "FAC" and qc["netCodes"] == [1] and [z["zone"] for z in qc["zones"]] == ["Upper", "Lower"]
    up = qc["zones"][0]
    assert up["model"] == pytest.approx(float((f1 == 1).mean())) and up["nSamples"] > 0
    # the facies realisation honours the blocked facies, so at the well cells model and log agree closely
    assert up["modelAtWells"] == pytest.approx(up["log"], abs=0.08)
    assert qc["zones"][1]["model"] is None and len(qc["wells"]) >= 8
    flag = api.invoke("modeling_run", params=params("NET"), name="NTG_FLAG")
    assert flag["kind"] == "continuous"
    cut = api.invoke("modeling_run", params={"netCutoffs": [{"curve": "PHI", "min": 0.16}], "zone": "Upper", "variogram": VARIO}, name="NTG_CUT")
    for name in ("NTG_FLAG", "NTG_CUT"):
        v = model.props[name].values[:, :, :6]
        assert v.min() >= 0.0 and v.max() <= 1.0 and 0.3 < v.mean() < 0.9
        assert np.mean((v == 0) | (v == 1)) > 0.5  # mostly all-net or all-non-net cells, as the blocked data are
    assert model.props["NTG_CUT"].curve is None and cut["blocked"]["counts"]["nCells"] > 0
    with pytest.raises(ApiError, match="no property"):
        api.invoke("modeling_preview", params=params(perFacies={"property": "NOSET"}))
    with pytest.raises(ApiError, match="keep >= 5"):
        api.invoke("modeling_realizations", params=phi_p, name="TOO_MANY", n=5)
    # re-making the facies set under the same name is picked up (no stale cache of the old arrays)
    before = arr(api.invoke("modeling_preview", params=phi_p, axis="k", index=3)["values"])
    api.invoke("modeling_realizations", params=facies_params(seed=9), name="FACSET", n=4, keep=4)
    after = arr(api.invoke("modeling_preview", params=phi_p, axis="k", index=3)["values"])
    new_fac = model.props["FACSET_r001"].values[:, :, 2]
    assert np.abs(after - before).max() > 0.05
    assert after[new_fac == 1].mean() > after[new_fac == 0].mean() + 0.1
