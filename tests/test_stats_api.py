"""Stats endpoints through the JSON boundary (Api.call): shapes, camelCase keys, errors, empties."""

from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from helpers_stats import make_project
from logatlas.api import Api


@pytest.fixture()
def api():
    a = Api()
    a.set_project(make_project())
    return a


def call(api, _method, **params):
    env = json.loads(api.call(_method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]


def call_error(api, _method, **params):
    env = json.loads(api.call(_method, json.dumps(params)))
    assert not env["ok"]
    return env["error"]


def decode(obj):
    d = obj["$nd"]
    dt = {"f4": "<f4", "f8": "<f8", "i4": "<i4", "i2": "<i2", "u1": "u1", "u4": "<u4"}[d["dtype"]]
    return np.frombuffer(base64.b64decode(d["b64"]), dtype=dt).reshape(d["shape"])


def test_zone_table_records(api):
    r = call(api, "zone_table", net=[{"curve": "VSH", "max": 0.32}])
    assert r["n"] == len(r["rows"]) == 12  # 4 wells x 3 zones
    row = r["rows"][0]
    assert row["well"] == "W1" and row["zone"] == "Upper" and row["complete"] is True
    assert set(row["curves"]) == {"PHIT", "KLOGH", "VSH"}  # default: all continuous curves
    assert set(row["curves"]["PHIT"]) == {"mean", "std", "min", "max", "n", "coverage", "meanNet"}
    assert row["curves"]["PHIT"]["mean"] == pytest.approx(0.2)
    assert row["ntg"] == pytest.approx(1.0)  # VSH = 0.3 in Upper
    lower_w4 = next(x for x in r["rows"] if x["well"] == "W4" and x["zone"] == "Lower")
    assert lower_w4["openBase"] is True and lower_w4["complete"] is False
    keys = [c["key"] for c in r["columns"]]
    assert "tvdThickness" in keys and "curves.PHIT.mean" in keys and "ntg" in keys
    assert call_error(api, "zone_table", curves=["FACIES"])["kind"] == "user"


def test_statistics_endpoint(api):
    r = call(api, "statistics", curves=["PHIT", "KLOGH"], groupBy="zone", filter={"wells": ["W1", "W2"]})
    assert [g["key"] for g in r["groups"]] == ["Upper", "Middle", "Lower"]
    s = r["groups"][0]["stats"]["PHIT"]
    for k in ("n", "nMissing", "mean", "std", "min", "p10", "p25", "p50", "p75", "p90", "max"):
        assert k in s
    assert "geomean" in r["groups"][0]["stats"]["KLOGH"] and "harmean" in r["groups"][0]["stats"]["KLOGH"]
    assert r["curves"][1]["log"] is True
    fac = call(api, "statistics", curves=["PHIT"], groupBy="FACIES", weighted=False)
    assert fac["groupCurve"] == "FACIES" and [g["label"] for g in fac["groups"]] == ["Shale", "Sand", "Carbonate"]


def test_statistics_errors(api):
    assert "Unknown curve" in call_error(api, "statistics", curves=["NOPE"])["message"]
    assert call_error(api, "statistics", curves=["FACIES"])["kind"] == "user"
    assert call_error(api, "statistics", curves=["PHIT"], groupBy="VSH")["kind"] == "user"
    assert call_error(api, "statistics", curves=["PHIT"], filter={"cutoffs": [{"curve": "X", "min": 1}]})["kind"] == "user"


def test_histogram_endpoint(api):
    r = call(api, "histogram", curve="PHIT", groupBy="zone")
    assert r["kind"] == "continuous" and len(r["groups"]) == 3
    cdf = decode(r["overall"]["cdf"]["x"])
    assert cdf.size <= 200 and np.all(np.diff(cdf) >= 0)
    d = call(api, "histogram", curve="FACIES")
    assert d["kind"] == "discrete" and sum(d["overall"]["fraction"]) == pytest.approx(1)
    assert call_error(api, "histogram", curve="PHIT", range=[1, 0])["kind"] == "user"


def test_crossplot_endpoint(api):
    r = call(api, "crossplot", x="PHIT", y="KLOGH", color="FACIES", groupBy="zone", fit="linear", maxPoints=200)
    x = decode(r["points"]["x"])
    assert x.size == r["nShown"] <= 200 and r["decimated"]
    assert decode(r["points"]["color"]).size == x.size and r["color"]["kind"] == "discrete"
    assert decode(r["density"]["counts"]).shape == (60, 60)
    assert r["fit"]["equation"] == "log10(KLOGH) = 10*PHIT - 1"
    assert [g["fit"]["n"] for g in r["groups"]] == [g["n"] for g in r["groups"]]
    z = call(api, "crossplot", x="PHIT", y="VSH", color="zone")
    assert not z["decimated"] and z["fit"] is None and z["color"]["codes"][0]["name"] == "Upper"
    assert call_error(api, "crossplot", x="PHIT", y="FACIES")["kind"] == "user"


def test_correlation_matrix_endpoint(api):
    r = call(api, "correlation_matrix", curves=["VSH", "PHIT", "KLOGH"], coefficient="spearman")
    assert r["curves"] == ["VSH", "PHIT", "KLOGH"]
    assert r["matrix"][0][1] == pytest.approx(-1, abs=1e-2) and r["n"][1][1] > 0  # float ties
    assert call_error(api, "correlation_matrix", curves=["PHIT"])["kind"] == "user"


def test_vertical_trend_endpoint(api):
    r = call(api, "vertical_trend", curve="PHIT", zone="Lower", nLayers=8)
    assert len(r["mean"]) == 8 and r["nWellsExcluded"] == 1
    assert decode(r["perWell"]).shape == (3, 8)
    f = call(api, "vertical_trend", curve="FACIES", zone="Middle", reference="base", layerThickness=5)
    assert decode(f["proportions"]).shape[0] == 3 and f["reference"] == "base"
    assert call_error(api, "vertical_trend", curve="PHIT", zone="Nope")["kind"] == "user"
    assert call_error(api, "vertical_trend", curve="PHIT", zone="Lower", reference="middle")["kind"] == "user"


def test_depth_trend_endpoint(api):
    r = call(api, "depth_trend", curve="PHIT", binSize=10)
    assert r["binSize"] == 10 and "exponential" in r["fits"] and "linear" in r["fits"]
    assert decode(r["scatter"]["tvdss"]).size == r["nShown"]
    k = call(api, "depth_trend", curve="KLOGH", fit="linear")
    assert k["fits"]["linear"]["transform"] == "log10" and "exponential" not in k["fits"]


def test_empty_selections_do_not_crash(api):
    empty = {"wells": ["nope"]}
    assert call(api, "zone_table", filter=empty)["rows"] == []
    assert call(api, "statistics", curves=["PHIT"], filter=empty, groupBy="zone")["groups"] == []
    h = call(api, "histogram", curve="PHIT", filter=empty)
    assert sum(h["overall"]["counts"]) == 0
    assert call(api, "crossplot", x="PHIT", y="KLOGH", filter=empty, fit="rma")["nTotal"] == 0
    assert call(api, "correlation_matrix", curves=["PHIT", "VSH"], filter=empty)["n"][0][1] == 0
    assert call(api, "vertical_trend", curve="FACIES", zone="Middle", filter=empty)["nSamples"] == 0
    assert call(api, "depth_trend", curve="PHIT", filter=empty)["nTotal"] == 0
