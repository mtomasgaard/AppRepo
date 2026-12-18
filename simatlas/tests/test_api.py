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


def test_column_history_matches_cell_by_cell(api):
    import base64

    from simatlas.analysis import props

    p = api.require_project()
    g, r = p.grid, p.run("base")
    ai = g.active_index
    i, j = 12, 15
    cells = [int(ai[(k * g.ny + j) * g.nx + i]) for k in range(g.nz)]
    cells = [c for c in cells if c >= 0]
    assert cells
    w = np.asarray(p.static("PORV")[cells], dtype=np.float64)
    for prop, agg in [("SOIL", "mean"), ("PRESSURE", "max"), ("SWAT", "top"), ("SWAT", "bottom"),
                      ("@HCPV", "sum"), ("SGAS", "min"), ("PORO", "mean")]:
        res = call(api, "column_history", i=i, j=j, prop=prop, k0=0, k1=g.nz - 1, run="base", agg=agg)
        got = np.frombuffer(base64.b64decode(res["a"]["v"]["$nd"]["b64"]), dtype=np.float32)
        n = r.nsteps if props.is_dynamic(p, r, prop) else 1
        assert got.shape == (n,)
        for s_ in range(n):
            v = np.array([props.values(p, r, prop, s_, slice(c, c + 1))[0] for c in cells], dtype=np.float64)
            want = {"mean": lambda: (v * w).sum() / w.sum(), "sum": v.sum, "max": v.max, "min": v.min,
                    "top": lambda: v[0], "bottom": lambda: v[-1]}[agg]()
            assert np.isclose(got[s_], want, rtol=1e-5), (prop, agg, s_)
    # all-NaN rows stay NaN
    out = props.aggregate_rows(np.array([[np.nan, np.nan], [1.0, np.nan]]), "top")
    assert np.isnan(out[0]) and out[1] == 1.0


def test_rft_and_plt(api):
    import base64

    def arr(x):
        d = x["$nd"]
        return np.frombuffer(base64.b64decode(d["b64"]), dtype={"f4": np.float32, "f8": np.float64, "i4": np.int32,
                                                                 "i2": np.int16, "u1": np.uint8}[d["dtype"]])

    p = api.require_project()
    obs = p.observed_rft
    assert len(obs) and {"well", "date", "depth", "pressure"} <= set(obs.columns)
    m = call(api, "rft_misfit", run="base")
    assert m["available"] and m["points"] == len(obs) and m["totalRms"] > 0
    hm = call(api, "hm_misfit", run="base")
    assert hm["keywords"][-1] == "RFT" and hm["rftScale"] > 0
    # the run's own RFT output is used at the survey dates: simulated equals it exactly there
    well = obs["well"].iloc[0]
    prof = call(api, "well_profile", well=well, runs=["base", "lowaq"], step=5)
    assert prof["surveys"] and prof["observed"] and len(prof["runs"]) == 2
    a = prof["runs"][0]
    at = arr(a["atObs"])
    o = obs[obs["well"] == well].reset_index(drop=True)
    sim = p.run("base").rft
    s0 = sim.merge(o, on=["well", "date", "i", "j", "k"], suffixes=("", "_o"))
    np.testing.assert_allclose(np.sort(at[np.isfinite(at)]), np.sort(s0["pressure"].to_numpy()), rtol=1e-6)
    assert "plt" in a and arr(a["depth"]).size == arr(a["plt"]["orat"]).size
    # flow per zone adds up to the well's rates (report-step month)
    zf = call(api, "well_zone_flow", well=well, run="base")
    assert zf["available"]
    oil = arr(zf["orat"]).reshape(-1, len(zf["names"])).sum(1)
    from simatlas.analysis.summary import report_ms, value_at

    r = p.run("base")
    t = report_ms(r)
    for st in range(r.nsteps):
        want = value_at(r, f"WOPR:{well}", float(t[st])) or 0.0
        assert oil[st] == pytest.approx(want, rel=1e-3, abs=1e-3)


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


def test_shell_faces_point_outward(api):
    from simatlas.analysis import shell

    geo = call(api, "grid3d_geometry", run="base")
    n = geo["n"]
    assert n > 0 and geo["quads"]["$nd"]["dtype"] == "i2" and geo["quads"]["$nd"]["shape"] == [n * 12]
    grid = api.require_project().grid
    vis = shell.visibility(grid, (0, grid.nx - 1, 0, grid.ny - 1, 0, grid.nz - 1))
    g, f = shell.visible_faces(grid, vis)
    assert g.size == n
    q = shell.face_quads(grid, g, f, (0.0, 0.0)).astype(np.float64)
    q[..., 2] *= -1  # depth -> up
    nrm = np.cross(q[:, 2] - q[:, 0], q[:, 3] - q[:, 1])
    assert np.all(nrm[f == 0, 2] > 0) and np.all(nrm[f == 1, 2] < 0)
    # side faces point away from their cell's centre
    cen = grid.centres[grid.active_index[g]]
    side = f >= 2
    mid = q[side].mean(1)
    out = mid[:, :2] - cen[side, :2]
    assert (np.einsum("ij,ij->i", nrm[side, :2], out) > 0).mean() > 0.99
    v = call(api, "grid3d_values", prop="PRESSURE", run="base", step=-1)
    assert v["values"]["$nd"]["shape"] == [n]


def test_compare(api):
    k = call(api, "run_kpis")
    assert [r["id"] for r in k["runs"]] == ["base", "hm2", "lowaq"]
    assert all(r["kpis"]["FOPT"] > 0 and 0 < r["kpis"]["RF"] < 1 for r in k["runs"])
    a = call(api, "region_inplace", region="FIPNUM", runs=["base", "lowaq"])
    assert a["runs"]["base"]["source"] == "summary" and len(a["ids"]) == len(a["labels"])
    z = call(api, "region_inplace", region="ZONE", runs=["base"])
    assert z["runs"]["base"]["source"] == "cells" and z["labels"][0] == "Upper"
    v = z["runs"]["base"]["v"]["$nd"]["shape"]
    assert v[0] == len(z["ids"]) and v[1] >= 2
