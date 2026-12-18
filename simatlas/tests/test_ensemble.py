import base64
import json

import numpy as np
import pytest

from simatlas.api import Api


@pytest.fixture(scope="module")
def ens_api(tmp_path_factory):
    from simatlas import synth

    path = synth.make(tmp_path_factory.mktemp("ens") / "ens.simatlas", "XS", runs=1, ensemble=5)
    a = Api()
    out = json.loads(a.call("open_project", json.dumps({"path": str(path)})))
    assert out["ok"], out
    return a


def call(api, m, **p):
    out = json.loads(api.call(m, json.dumps(p)))
    assert out["ok"], out.get("error")
    return out["result"]


def arr(d):
    d = d["$nd"]
    dt = {"f4": np.float32, "f8": np.float64, "i4": np.int32}[d["dtype"]]
    return np.frombuffer(base64.b64decode(d["b64"]), dtype=dt).reshape(d["shape"])


def test_project_lists_ensemble(ens_api):
    s = call(ens_api, "project_summary")
    assert s["ensembles"] == [{"name": "prior", "members": [f"prior-r{i:03d}" for i in range(5)]}]
    real = [r for r in s["runs"] if r["ensemble"]]
    assert [r["realization"] for r in real] == list(range(5))
    assert [r["id"] for r in s["runs"] if not r["ensemble"]] == ["base"]


def test_ensemble_series_fan_is_ordered(ens_api):
    e = call(ens_api, "ensemble_series", ensemble="prior", vectors=["FOPT", "FPR"])
    assert e["members"] == [f"prior-r{i:03d}" for i in range(5)]
    f = e["vectors"]["FOPT"]
    p10, p50, p90 = arr(f["p10"]), arr(f["p50"]), arr(f["p90"])
    m = arr(f["members"])
    assert m.shape == (5, arr(e["t"]).size)
    ok = np.isfinite(p50)
    # petroleum convention: P10 is the high case
    assert np.all(p10[ok] >= p50[ok] - 1e-3) and np.all(p50[ok] >= p90[ok] - 1e-3)
    assert np.all(arr(f["max"])[ok] >= p10[ok] - 1e-3) and np.all(arr(f["min"])[ok] <= p90[ok] + 1e-3)
    assert p50[-1] > 0 and "FOPT" in e["history"]


def test_ensemble_map_and_kpis(ens_api):
    s = call(ens_api, "project_summary")
    nz = s["grid"]["nz"]
    one = call(ens_api, "map_values", run="prior-r000", prop="PRESSURE", k0=0, k1=nz - 1, step=3)
    lo = arr(call(ens_api, "ensemble_map", ensemble="prior", prop="PRESSURE", k0=0, k1=nz - 1, step=3, stat="p90")["values"])
    hi = arr(call(ens_api, "ensemble_map", ensemble="prior", prop="PRESSURE", k0=0, k1=nz - 1, step=3, stat="p10")["values"])
    sp = arr(call(ens_api, "ensemble_map", ensemble="prior", prop="PRESSURE", k0=0, k1=nz - 1, step=3, stat="spread")["values"])
    assert lo.shape == arr(one["values"]).shape
    ok = np.isfinite(lo)
    assert ok.any() and np.all(hi[ok] >= lo[ok] - 1e-3)
    assert np.allclose(sp[ok], hi[ok] - lo[ok], atol=1e-3) and sp[ok].max() > 0
    r = call(ens_api, "ensemble_map_range", ensemble="prior", prop="PRESSURE", k0=0, k1=nz - 1, stat="spread")
    assert r["min"] == 0.0 and r["max"] > 0
    with pytest.raises(AssertionError):
        call(ens_api, "ensemble_map", ensemble="prior", prop="PRESSURE", k0=0, k1=0, stat="bogus")
    with pytest.raises(AssertionError):
        call(ens_api, "ensemble_series", ensemble="nope", vectors=["FOPT"])

    k = call(ens_api, "ensemble_kpis", ensemble="prior")
    rf = k["kpis"]["RF"]
    v = arr(rf["values"])
    assert v.size == 5 and rf["p10"] >= rf["p50"] >= rf["p90"]
    assert np.isclose(rf["p50"], np.median(v), atol=1e-6) and 0 < rf["min"] <= rf["max"] < 1


def test_percentiles_match_numpy():
    import warnings

    from simatlas.api.endpoints_ensemble import _percentiles

    rng = np.random.default_rng(3)
    for shape in [(40, 500), (5, 60), (1, 20), (2, 9)]:
        a = rng.normal(size=shape)
        a[:, :3] = np.nan  # all-NaN columns
        if shape[0] > 1:
            a[0, 5] = np.nan
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            ref = np.nanpercentile(a, [90, 50, 10], axis=0)
        assert np.allclose(_percentiles(a, (90, 50, 10)), ref, equal_nan=True)
