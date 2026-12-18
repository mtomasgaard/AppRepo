"""The modelling engine on the bundled sample projects (skipped when a sample or its grid
is not on disk). Numbers quoted in docs/modeling.md come from these runs."""

from __future__ import annotations

import time

import numpy as np
import pytest

pytest.importorskip("xtgeo")

from logatlas.api.core import Api  # noqa: E402
from logatlas.samples import get_sample  # noqa: E402

from helpers_modeling import arr  # noqa: E402


def _open(sample_id: str) -> Api:
    s = get_sample(sample_id)
    if s is None or not s["available"] or not s["hasGrid"]:
        pytest.skip(f"sample {sample_id} (with its grid) is not available")
    api = Api()
    api.invoke("open_sample", id=sample_id)
    api.invoke("grid_load")
    return api


@pytest.fixture(scope="module")
def drogon() -> Api:
    return _open("drogon")


@pytest.fixture(scope="module")
def volve() -> Api:
    return _open("volve")


def _best(api, method, repeats=3, **kw):
    best, result = np.inf, None
    for _ in range(repeats):
        t = time.perf_counter()
        result = api.invoke(method, **kw)
        best = min(best, time.perf_counter() - t)
    return result, best


def test_drogon_valysar_porosity_against_the_geogrid(drogon):
    """PHIT modelled per facies of the existing FACIES property, from the 9 wells alone,
    reproduces the statistics of the geogrid's own PHIT in Valysar facies by facies."""
    api = drogon
    model = api.project.grid
    d = api.invoke("modeling_defaults", curve="PHIT", zone="Valysar")
    assert d["diagnostics"]["lateralWells"] == ["55_33-A-4"]  # the horizontal producer is recognised
    p = d["params"]
    p["perFacies"] = {"property": "FACIES"}
    p["scaleUp"]["biasCurve"] = "FACIES"
    p["transform"]["verticalTrend"] = {"mode": "none"}
    r = api.invoke("modeling_run", params=p, name="PHIT_MODEL")
    assert r["conditioning"]["n"] > 150 and r["conditioning"]["maxAbsError"] < 1e-5
    ref, mine = model.props["PHIT"].values[:, :, :20], model.props["PHIT_MODEL"].values[:, :, :20]
    fac = model.props["FACIES"].values[:, :, :20]
    assert np.isfinite(mine).sum() == np.isfinite(ref).sum() == 268_640
    assert mine.mean() == pytest.approx(ref.mean(), abs=0.01)
    assert mine.std() == pytest.approx(ref.std(), rel=0.08)
    for code in np.unique(fac):
        m = fac == code
        assert mine[m].mean() == pytest.approx(ref[m].mean(), abs=0.015), int(code)
    c = {k: arr(v) for k, v in api.invoke("modeling_data", params=p)["cells"].items()}
    in_facies = mine[c["i"] - 1, c["j"] - 1, c["k"] - 1]
    assert np.mean(np.isclose(in_facies, c["value"], atol=1e-6)) > 0.95  # all but the cells the facies log disputes


def test_drogon_timings_and_horizontal_well(drogon):
    api = drogon
    p = api.invoke("modeling_defaults", curve="PHIT", zone="Valysar")["params"]
    api.invoke("modeling_preview", params=p)
    times = []
    for factor in (1.2, 1.4, 1.6):  # drag the range slider
        q = {**p, "variogram": {**p["variogram"], "majorRange": p["variogram"]["majorRange"] * factor}}
        t = time.perf_counter()
        out = api.invoke("modeling_preview", params=q)
        times.append(time.perf_counter() - t)
    assert out["shape"] == [92, 146] and min(times) < 1.0, times
    _, t_run = _best(api, "modeling_run", params=p, name="PHIT_TIMED")
    assert t_run < 3.0, t_run
    # the lateral: many cells per layer, down-weighted, and removable with the inclination filter
    d = api.invoke("modeling_data", params=p)
    wells = {w["well"]: w for w in d["blocked"]["wells"]}
    a4 = wells["55_33-A-4"]
    assert a4["cellsPerLayer"] > 3 and a4["declusteredShare"] < a4["nCells"] / d["blocked"]["counts"]["nCells"]
    assert d["blocked"]["counts"]["nZoneMismatch"] > 0  # samples whose zone log disagrees with the grid zone
    m = d["groups"][0]["transform"]["workingMoments"]
    assert m["declustered"]["mean"] < m["naive"]["mean"] - 0.005  # the lateral sits in above-average rock
    steep = api.invoke("modeling_data", params={**p, "filter": {"cutoffs": [{"curve": "INCL", "max": 70}]}})
    assert "55_33-A-4" not in {w["well"] for w in steep["blocked"]["wells"]}
    assert abs(steep["groups"][0]["transform"]["workingMoments"]["naive"]["mean"] - m["declustered"]["mean"]) < 0.01


def test_drogon_facies_porosity_permeability_chain(drogon):
    api = drogon
    model = api.project.grid
    fp = api.invoke("modeling_defaults", curve="FACIES", zone="Valysar")["params"]
    r, t_fac = _best(api, "modeling_run", params=fp, name="FAC_MODEL")
    assert t_fac < 3.0 and r["conditioning"]["nMismatchBeforeOverwrite"] == 0
    f = r["facies"]
    assert np.abs(arr(f["resultFraction"]) - arr(f["targetFraction"])).max() < 0.1
    pp = api.invoke("modeling_defaults", curve="PHIT", zone="Valysar", perFacies={"property": "FAC_MODEL"}, scaleUp={"biasCurve": "FACIES"})["params"]
    api.invoke("modeling_run", params=pp, name="PHIT_CHAIN")
    kp = api.invoke("modeling_defaults", curve="KLOGH", zone="Valysar", perFacies={"property": "FAC_MODEL"})["params"]
    assert kp["transform"]["log"] is True
    kp["secondary"] = {"property": "PHIT_CHAIN", "correlation": 0.8}
    k = api.invoke("modeling_run", params=kp, name="KLOGH_CHAIN")
    assert k["secondaryResult"]["normalScoreStd"] == pytest.approx(1.0, abs=0.06)
    assert k["secondaryResult"]["normalScoreCorrelation"] == pytest.approx(0.8, abs=0.08)
    fac, phi, perm = (model.props[n].values[:, :, :20] for n in ("FAC_MODEL", "PHIT_CHAIN", "KLOGH_CHAIN"))
    channel, floodplain = fac == 1, fac == 0
    assert phi[channel].mean() > phi[floodplain].mean() + 0.1
    assert np.median(perm[channel]) > 10 * np.median(perm[floodplain])
    ntg = api.invoke("modeling_net_to_gross", facies="FAC_MODEL", netCodes=[1, 2], name="NTG_MODEL")
    assert 0.3 < ntg["netFraction"] < 0.9


def test_volve_hugin_porosity_and_permeability(volve):
    api = volve
    model = api.project.grid
    p = api.invoke("modeling_defaults", curve="PHIE", zone="Hugin Fm.")["params"]
    api.invoke("modeling_preview", params=p)
    _, t_prev = _best(api, "modeling_preview", params={**p, "seed": 2})
    r, t_run = _best(api, "modeling_run", params=p, name="PHIE_MODEL")
    assert t_prev < 1.0 and t_run < 3.0, (t_prev, t_run)
    pops = r["distribution"]["populations"]
    assert pops["result"]["stats"]["n"] == 215_114
    assert pops["result"]["stats"]["mean"] == pytest.approx(pops["blocked"]["stats"]["mean"], abs=0.02)
    assert pops["result"]["stats"]["std"] == pytest.approx(pops["blocked"]["stats"]["std"], rel=0.15)
    assert r["conditioning"]["maxAbsError"] < 1e-5 and abs(r["normalScores"]["mean"]) < 0.2
    for axis in "ijk":
        v = r["variograms"]["result"][axis]
        assert np.abs(arr(v["gamma"]) - arr(v["model"])).max() < 0.15, axis
    # the simulation model's PHIF is another interpretation on another scale: same order, not the same numbers
    ref = model.props["PHIF"].values
    mine = model.props["PHIE_MODEL"].values
    assert abs(np.nanmean(mine) - np.nanmean(ref)) < 0.05
    kp = api.invoke("modeling_defaults", curve="KLOGH", zone="Hugin Fm.")["params"]
    kp["secondary"] = {"property": "PHIE_MODEL", "correlation": 0.7}
    k = api.invoke("modeling_run", params=kp, name="KLOGH_MODEL")
    assert k["secondaryResult"]["normalScoreStd"] == pytest.approx(1.0, abs=0.05)
    perm = model.props["KLOGH_MODEL"].values
    ok = np.isfinite(perm) & np.isfinite(mine)
    assert np.corrcoef(np.log10(perm[ok]), mine[ok])[0, 1] > 0.5
