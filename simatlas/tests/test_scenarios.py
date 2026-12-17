import json

import numpy as np
import pytest

from simatlas.analysis import crm, dca
from simatlas.api import Api


def test_arps_fit_recovers_parameters():
    t = np.linspace(0, 3000, 200)
    q = dca.arps(t, 5000, 0.0015, 0.6) * np.exp(np.random.default_rng(1).normal(0, 0.02, t.size))
    p = dca.fit(t, q)
    assert abs(p["qi"] / 5000 - 1) < 0.03 and abs(p["di"] / 0.0015 - 1) < 0.1 and abs(p["b"] - 0.6) < 0.1
    e = dca.fit(t, dca.arps(t, 100, 0.001, 0.0), b=0.0)
    assert abs(e["di"] / 0.001 - 1) < 0.02


def test_nnls_matches_known_solution():
    rng = np.random.default_rng(0)
    A = rng.random((60, 5))
    x = np.array([0.5, 0.0, 1.2, 0.0, 0.3])
    got = crm.nnls(A, A @ x)
    assert np.allclose(got, x, atol=1e-8)


@pytest.fixture()
def api(xs_store):
    a = Api()
    assert json.loads(a.call("open_project", json.dumps({"path": str(xs_store)})))["ok"]
    return a


def test_dca_and_crm_endpoints(api):
    d = api.invoke("dca", run="base", vector="FOPR", horizonYears=5)
    assert d["eur"] >= d["cumAtEnd"] > 0 and d["remaining"] >= 0
    f = api.invoke("crm_fit", run="base")
    assert len(f["producers"]) and len(f["injectors"])
    base = api.invoke("crm_forecast", run="base", horizonYears=3)
    shut = api.invoke("crm_forecast", run="base", horizonYears=3, multipliers={n: 0.0 for n in f["injectors"]})
    assert shut["scenario"]["cumOil"] <= base["scenario"]["cumOil"] + 1e-6
