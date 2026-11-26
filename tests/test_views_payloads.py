"""Bounded payloads for the views (docs/performance-views.md): `wells_curve` with a total budget."""

import json

import pytest

from logatlas.api import Api


@pytest.fixture(scope="module")
def api():
    a = Api()
    env = json.loads(a.call("open_sample", json.dumps({"id": "drogon"})))
    assert env["ok"], env
    return a


def _call(api, method, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env
    return env["result"]


def test_total_budget_bounds_every_well(api):
    full = _call(api, "wells_curve", curve="PHIT", maxPointsPerWell=2000)
    n_wells = len(full["wells"])
    budget = 100 * n_wells
    small = _call(api, "wells_curve", curve="PHIT", maxPointsPerWell=2000, maxPoints=budget)
    assert small["maxPointsPerWell"] == 100
    sizes = [w["value"]["$nd"]["shape"][0] for w in small["wells"]]
    assert all(s <= 100 for s in sizes)
    assert small["nReturned"] == sum(sizes) < full["nReturned"]
    # the statistics are over every passing sample, whatever is sent
    assert (small["n"], small["min"], small["max"]) == (full["n"], full["min"], full["max"])


def test_small_projects_keep_the_per_well_cap(api):
    a = _call(api, "wells_curve", curve="PHIT", maxPointsPerWell=800)
    b = _call(api, "wells_curve", curve="PHIT", maxPointsPerWell=800, maxPoints=240_000)
    assert b["maxPointsPerWell"] == 800
    assert a["wells"] == b["wells"]
