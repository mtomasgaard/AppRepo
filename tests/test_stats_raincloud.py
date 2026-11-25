"""Raincloud layers: kernel density, box statistics, raw-value subsample."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from logatlas.analysis import stats as st
from logatlas.api import Api
from logatlas.model import CurveMeta, Filter, Project, Well, Zone


def project(seed: int = 3) -> Project:
    """Two wells; zone A is unimodal (0.20 +- 0.02), zone B is bimodal (0.10 and 0.30)."""
    rng = np.random.default_rng(seed)
    wells = []
    for k in range(2):
        n = 4000
        md = 1000 + 0.25 * np.arange(n)
        zone = np.where(np.arange(n) < n // 2, 0, 1)
        a = rng.normal(0.20, 0.02, n)
        b = np.where(rng.random(n) < 0.5, rng.normal(0.10, 0.015, n), rng.normal(0.30, 0.015, n))
        phit = np.where(zone == 0, a, b)
        perm = 10 ** rng.normal(2.0, 0.5, n)
        facies = (rng.random(n) < 0.3).astype(float)
        df = pd.DataFrame({"MD": md, "X": 100.0 * k, "Y": 0.0, "TVDSS": md, "ZONE": zone,
                           "PHIT": phit, "KLOGH": perm, "FACIES": facies})
        wells.append(Well(f"W{k}", 100.0 * k, 0.0, 0.0, df))
    return Project(
        "rc", wells=wells,
        curves=[CurveMeta("PHIT", "porosity", unit="v/v"), CurveMeta("KLOGH", "perm", unit="mD", scale="log"),
                CurveMeta("FACIES", "facies", kind="discrete", codes={0: "Shale", 1: "Sand"})],
        zones=[Zone(0, "A"), Zone(1, "B")],
    )


def test_kernel_density_integrates_to_one_and_follows_weights():
    rng = np.random.default_rng(0)
    t = rng.normal(5.0, 1.0, 20000)
    grid = np.linspace(0, 10, 160)
    dens, h = st.kernel_density(t, np.ones(t.size), 0.0, 10.0)
    assert np.trapezoid(dens, grid) == pytest.approx(1.0, abs=0.01)
    assert np.trapezoid(grid * dens, grid) == pytest.approx(5.0, abs=0.03)  # centre of mass
    assert abs(grid[np.argmax(dens)] - 5.0) < 0.4  # the peak of a noisy estimate wobbles a little
    assert dens.max() == pytest.approx(1 / np.sqrt(2 * np.pi), rel=0.05)  # N(5,1) peak, barely smoothed at n=20000
    assert 0.05 < h < 0.25
    # weights: all the weight on the upper half moves the mode there
    w = np.where(t > 6.0, 1.0, 1e-9)
    dens_w, _ = st.kernel_density(t, w, 0.0, 10.0)
    assert grid[np.argmax(dens_w)] > 6.0
    # a range narrower than the data: the density integrates to the mass inside it
    part, _ = st.kernel_density(t, np.ones(t.size), 5.0, 10.0)
    assert np.trapezoid(part, np.linspace(5, 10, 160)) == pytest.approx(0.5, abs=0.02)
    assert st.kernel_density(np.array([1.0, 1.0, 1.0]), np.ones(3), 0.0, 2.0)[0] is None  # no spread
    assert st.kernel_density(np.array([1.0, 2.0]), np.ones(2), 0.0, 3.0)[0] is None  # too few


def test_raincloud_shows_the_bimodality_a_box_plot_hides():
    p = project()
    res = st.raincloud(p, p.samples(["PHIT"]), "PHIT", "zone")
    a, b = res["groups"]
    assert [a["label"], b["label"]] == ["A", "B"]
    grid = np.asarray(res["grid"])
    # zone A: one mode at 0.20; zone B: two modes near 0.10 and 0.30 with a trough between
    assert grid[np.argmax(a["density"])] == pytest.approx(0.20, abs=0.01)
    low, high = grid < 0.20, grid >= 0.20
    assert grid[low][np.argmax(b["density"][low])] == pytest.approx(0.10, abs=0.015)
    assert grid[high][np.argmax(b["density"][high])] == pytest.approx(0.30, abs=0.015)
    trough = b["density"][np.argmin(np.abs(grid - 0.20))]
    assert trough < 0.2 * b["density"].max()
    # ...while the two zones have nearly the same mean and median: the case for a raincloud
    assert a["stats"]["mean"] == pytest.approx(b["stats"]["mean"], abs=0.01)
    for g in (a, b):
        assert np.trapezoid(g["density"], grid) == pytest.approx(1.0, abs=0.02)
        assert g["stats"]["n"] == 4000


def test_rain_is_a_reproducible_stratified_subsample():
    p = project()
    s = p.samples(["PHIT"])
    r1 = st.raincloud(p, s, "PHIT", "zone", max_points=300)
    r2 = st.raincloud(p, s, "PHIT", "zone", max_points=300)
    for g1, g2 in zip(r1["groups"], r2["groups"]):
        pts = g1["points"]
        assert g1["nShown"] <= 300 and g1["decimated"] is True
        assert np.array_equal(pts["value"], g2["points"]["value"]) and np.array_equal(pts["jitter"], g2["points"]["jitter"])
        assert set(np.unique(pts["well"])) == {0, 1}  # both wells represented
        assert ((pts["jitter"] >= 0) & (pts["jitter"] < 1)).all()
        assert len(pts["value"]) == len(pts["md"]) == len(pts["well"]) == len(pts["jitter"])
    everything = st.raincloud(p, s, "PHIT", "none", max_points=100000)["overall"]
    assert everything["nShown"] == 8000 and everything["decimated"] is False


def test_log_axis_for_permeability_and_user_errors():
    p = project()
    res = st.raincloud(p, p.samples(["KLOGH"]), "KLOGH", "none")
    assert res["log"] is True
    grid = np.asarray(res["grid"])
    assert np.allclose(np.diff(np.log10(grid)), np.diff(np.log10(grid))[0])  # log-spaced
    assert grid[np.argmax(res["overall"]["density"])] == pytest.approx(100.0, rel=0.25)  # median 10^2 mD
    assert np.trapezoid(res["overall"]["density"], np.log10(grid)) == pytest.approx(1.0, abs=0.02)  # per log10 unit
    assert res["overall"]["stats"]["geomean"] == pytest.approx(100.0, rel=0.05)
    with pytest.raises(ValueError):
        st.raincloud(p, p.samples(["FACIES"]), "FACIES")
    with pytest.raises(ValueError):
        st.raincloud(p, p.samples(["KLOGH"]), "KLOGH", value_range=(-1.0, 10.0))


def test_raincloud_endpoint_and_empty_selection():
    api = Api()
    api.set_project(project())

    def call(**params):
        return json.loads(api.call("raincloud", json.dumps(params)))

    res = call(curve="PHIT", groupBy="FACIES", maxPoints=50)
    assert res["ok"], res
    r = res["result"]
    assert [g["label"] for g in r["groups"]] == ["Shale", "Sand"] and r["groupCurve"] == "FACIES"
    assert r["grid"]["$nd"]["shape"] == [160] and r["groups"][0]["points"]["value"]["$nd"]["shape"][0] <= 50
    assert r["wells"] == ["W0", "W1"]
    by_well = call(curve="PHIT", groupBy="well", filter={"zones": ["A"], "cutoffs": [{"curve": "PHIT", "min": 0.2}]})["result"]
    assert len(by_well["groups"]) == 2 and by_well["range"][0] >= 0.2
    empty = call(curve="PHIT", filter={"wells": []})["result"]
    assert empty["groups"] == [] and empty["overall"]["density"] is None and empty["overall"]["stats"]["n"] == 0
    assert call(curve="FACIES")["error"]["kind"] == "user"
    assert call(curve="PHIT", maxPoints=0)["error"]["kind"] == "user"
