import json

import numpy as np
import pytest

from simatlas.api import Api


@pytest.fixture()
def api(xs_store):
    a = Api()
    out = json.loads(a.call("open_project", json.dumps({"path": str(xs_store)})))
    assert out["ok"], out
    return a


def call(api, m, **p):
    out = json.loads(api.call(m, json.dumps(p)))
    assert out["ok"], out.get("error")
    return out["result"]


def test_summary_and_maps(api):
    s = call(api, "project_summary")
    assert s["grid"]["nz"] == 8 and len(s["runs"]) == 3
    assert s["grid"]["affine"] is not None  # rotated regular lattice
    g = call(api, "map_geometry", k=0)
    assert g["pillars"]["$nd"]["shape"] == [31, 25, 2]
    v = call(api, "map_values", prop="SOIL", k0=0, k1=7, run="base", step=-1)
    assert v["values"]["$nd"]["shape"] == [30, 24] and v["stats"]["count"] > 0
    d = call(api, "map_values", prop="PRESSURE", k0=0, k1=7, run="base", step=-1, diff="run", runB="lowaq")
    assert d["stats"]["mean"] > 0  # base minus weak aquifer: the weak-aquifer run has depleted more
    r = call(api, "map_range", prop="SWAT", k0=0, k1=7, run="base", diff="step")
    assert r["symmetric"] and r["min"] == -r["max"]


def test_wells_series_misfit(api):
    w = call(api, "wells", run="base")["wells"]
    assert w and {x["type"] for x in w} <= {"prod", "winj"}
    s = call(api, "series", vectors=["FOPR", "WOPR:P001"], runs=["base", "hm2"])
    assert set(s["runs"]) == {"base", "hm2"} and "FOPR" in s["history"]
    m = call(api, "hm_misfit", run="base")
    assert len(m["wells"]) == len(w)


def test_cell_info(api):
    c = call(api, "cell_info", i=12, j=15, run="base", step=3)
    if c["active"]:
        assert set(c["dynamic"]) >= {"PRESSURE", "SWAT"}
        assert c["history"]["PRESSURE"]["$nd"]["shape"] == [12]


def test_section(api):
    from simatlas.analysis import section

    g = call(api, "project_summary")["grid"]
    q = dict(mode="index", axis="i", index=g["ny"] // 2, run="base")
    geo = call(api, "section_geometry", **q)
    assert 0 < geo["S"] <= g["nx"] and geo["nz"] == g["nz"]
    assert geo["zt0"]["$nd"]["shape"] == [g["nz"], geo["S"]]
    v = call(api, "section_values", prop="PRESSURE", step=-1, **q)
    assert v["stats"]["count"] > 0
    w = call(api, "section_geometry", mode="wells", wells=["P001", "P002"], run="base")
    assert {x["name"] for x in w["wells"]} >= {"P001", "P002"}
    # a polyline across the field locates columns, and its trapezoids are ordered and not inverted
    grid = api.require_project().grid
    b = grid.bbox
    ym = (b["ymin"] + b["ymax"]) / 2
    sec = section.polyline(grid, np.array([[b["xmin"], ym], [b["xmax"], ym]]))
    assert sec["S"] > 3
    assert np.all(sec["d1"] >= sec["d0"]) and np.all(np.diff(sec["d0"]) > 0)
    act = sec["cells"] >= 0
    assert act.any() and np.all(sec["zb0"][act] >= sec["zt0"][act] - 1e-6)
