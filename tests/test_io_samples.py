"""The bundled samples load and satisfy the model invariants; every project endpoint
returns a JSON envelope with ok=true through Api.call."""

from __future__ import annotations

import json

import numpy as np
import pytest

from logatlas.api import Api
from logatlas.io import load_project
from logatlas.samples import list_samples, sample_path

AVAILABLE = {s["id"]: s for s in list_samples() if s["available"]}
pytestmark = pytest.mark.skipif(len(AVAILABLE) < 2, reason="bundled sample data not present")


@pytest.fixture(scope="module", params=["volve", "drogon"])
def project(request):
    return load_project(sample_path(request.param))


def test_invariants(project):
    assert project.wells and project.zones
    codes = {z.code for z in project.zones} | {-1}
    assert [z.code for z in project.zones] == list(range(len(project.zones)))
    assert not project.meta["warnings"], project.meta["warnings"]
    for w in project.wells.values():
        d = w.data
        assert list(d.columns[:5]) == ["MD", "X", "Y", "TVDSS", "ZONE"]
        md = d["MD"].to_numpy()
        assert np.all(np.diff(md) > 0), w.name
        logged = d[w.curve_names].notna().any(axis=1).to_numpy() if w.curve_names else np.ones(len(d), bool)
        for c in ("X", "Y", "TVDSS"):
            assert np.isfinite(d[c].to_numpy()[logged]).all(), (w.name, c)
        assert set(np.unique(d["ZONE"])) <= codes
        assert all(np.isfinite(t.tvdss) and np.isfinite(t.x) for t in w.tops), w.name
    assert set(project.meta["focusZones"]) <= {z.name for z in project.zones}
    assert project.meta["grid"]["geometry"].endswith(".roff")


def test_volve_specifics():
    p = load_project(sample_path("volve"))
    assert len(p.wells) == 33
    with_logs = sorted(w.name for w in p.wells.values() if w.curve_names)
    assert with_logs == sorted(["15/9-19 SR", "15/9-F-1 A", "15/9-F-1 B", "15/9-F-1 C", "15/9-F-11 A", "15/9-F-11 B", "15/9-F-4"])
    for c in ("GR", "RHOB", "NPHI", "RDEP", "VSH", "PHIT", "PHIE", "SW", "KLOGH", "NET"):
        assert c in p.curves
    assert p.wells["15/9-F-12"].meta["trajectory"] == "survey (minimum curvature)"
    zi = p.zone_intervals()
    assert not zi[zi.zone == "Hugin Fm."][["open_top", "open_base"]].any().any()
    hugin = zi[zi.zone == "Hugin Fm."]
    tvt = hugin.groupby("well")["tvd_thickness"].sum()
    # Hugin is a few to ~150 m thick (vertical thickness along hole; horizontal wells re-enter)
    assert (tvt > 0).all() and tvt.median() == pytest.approx(90, abs=60)
    s = p.samples(["PHIE", "NET"], None, dropna="any")
    s = s[s.ZONE == p.zone_by_name("Hugin Fm.").code]
    phie_net = np.average(s.PHIE[s.NET == 1], weights=s.DMD[s.NET == 1])
    assert 0.17 < phie_net < 0.27


def test_drogon_specifics():
    p = load_project(sample_path("drogon"))
    assert [z.name for z in p.zones] == ["Valysar", "Therys", "Volon"]
    assert p.curves["FACIES"].kind == "discrete" and p.curves["FACIES"].codes[1] == "Channel"
    assert p.meta["grid"]["zones"][0] == {"zone": "Valysar", "k0": 1, "k1": 20}
    zi = p.zone_intervals()
    assert set(zi.zone) == {"Valysar", "Therys", "Volon"}
    # position rows are kept above/below the logged interval: zone tops/bases are real boundaries
    assert not zi.open_top.any()
    assert zi[zi.open_base].well.tolist() == ["55_33-A-4"]  # the horizontal well reaches TD in Volon
    assert len(p.meta["polylines"]) == 2


def _call(api, method, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], (method, env.get("error"))
    return env["result"]


@pytest.mark.parametrize("sample", ["volve", "drogon"])
def test_endpoints(sample, tmp_path, monkeypatch):
    api = Api()
    api.state["startup"] = {"project": None, "sample": sample}
    info = _call(api, "app_info")
    assert info["capabilities"]["dialogs"] is False and info["project"] is None
    summary = _call(api, "open_sample", id=sample)
    assert summary["gridDeclared"] is True and summary["grid"] is None
    well = next(w["name"] for w in summary["wells"] if w["nSamples"] > 0)
    logs = _call(api, "well_logs", well=well, maxSamples=200)
    assert logs["md"]["$nd"]["shape"][0] <= 200
    _call(api, "well_logs", well=well, curves=["PHIT"], mdRange=[0, 1e5])
    trj = _call(api, "trajectories", maxPointsPerWell=300)
    assert all(w["md"]["$nd"]["shape"][0] <= 300 for w in trj["wells"])
    wc = _call(api, "wells_curve", curve="PHIT", filter={"zones": summary["focusZones"]}, maxPointsPerWell=100)
    assert wc["n"] > 0
    ps = _call(api, "project_summary")
    assert all("ZONELOG" not in w["curves"] and set(w["curveSamples"]) == set(w["curves"]) for w in ps["wells"])
    assert "ZONELOG" not in [c["name"] for c in ps["curves"]]
    geo = {c["name"]: c["family"] for c in ps["curves"] if c["name"] in ("INCL", "TVDUNC")}
    assert geo == {"INCL": "geometry", "TVDUNC": "geometry"}
    assert all(not {"INCL", "TVDUNC"} & (set(w["curves"]) | set(w["curveSamples"])) for w in ps["wells"])
    g = _call(api, "well_logs", well=well, curves=["INCL", "TVDUNC"])
    assert set(g["curves"]) == {"INCL", "TVDUNC"}
    assert ps["zoneCurves"] == (["ZONELOG"] if sample == "drogon" else [])
    fs_all = _call(api, "filter_summary")
    fs = _call(api, "filter_summary", filter={"zones": summary["focusZones"][:1]})
    assert 0 < fs["nSamples"] < fs_all["nSamples"] and fs["nZones"] == 1 and fs["loggedMetres"] > 0
    assert fs_all["nWells"] == sum(1 for w in summary["wells"] if w["nSamples"] > 0)
    zs = _call(api, "set_zonation", **({"source": "tops", "exclude": ["Seabed"]} if sample == "volve"
                                  else {"source": "curve", "curve": "Zone", "exclude": ["Above", "Below"]}))
    assert "TVDUNC" in {c["name"] for c in zs["curves"]}
    assert _call(api, "pick_path", kind="files") == {"paths": []}
    monkeypatch.setenv("HOME", str(tmp_path))
    out = _call(api, "export_csv", defaultName="table", columns=["a", "b"], rows=[[1, None], [2.5, "x"]])
    assert out["path"].startswith(str(tmp_path)) and open(out["path"]).read().splitlines() == ["a,b", "1,", "2.5,x"]
    summary2 = _call(api, "import_data", paths=[str(sample_path(sample) / "tops.csv")], mode="extend")
    assert len(summary2["wells"]) == len(summary["wells"])
    assert {"INCL", "TVDUNC"} <= {c["name"] for c in summary2["curves"]}
    assert "INCL" in api.project.wells[well].data.columns
    bad = json.loads(api.call("well_logs", json.dumps({"well": "no such well"})))
    assert bad["ok"] is False and bad["error"]["kind"] == "user"


def test_decimation_preserves_spike():
    from logatlas.api.endpoints_project import _bucket_minmax, _minmax_decimate

    v = np.zeros(10000)
    v[5003] = 100.0
    first, last = _minmax_decimate(v.size, 100)
    a, b = _bucket_minmax(v, first, last)
    assert max(a.max(), b.max()) == 100.0


def test_drogon_density_is_g_cm3():
    p = load_project(sample_path("drogon"))
    med = np.nanmedian(np.concatenate([w.data["RHOB"].to_numpy() for w in p.wells.values()]))
    assert 1.9 < med < 2.9


def test_export_file_writes_binary(tmp_path):
    import base64

    api = Api()
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(32))
    target = tmp_path / "sub" / "snap.png"
    res = _call(api, "export_file", defaultName="snap.png", dataBase64="data:image/png;base64," + base64.b64encode(png).decode(), path=str(target))
    assert res == {"path": str(target), "bytes": len(png)} and target.read_bytes() == png
    bad = json.loads(api.call("export_file", json.dumps({"defaultName": "x.png", "dataBase64": "not base64!!", "path": str(target)})))
    assert bad["ok"] is False and bad["error"]["kind"] == "user"
