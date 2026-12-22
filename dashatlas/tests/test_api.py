import base64
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

import dashatlas
from dashatlas import synth
from dashatlas.store import Catalog, Dataset, cat, date, num

from .conftest import call


def decode(nd):
    d = nd["$nd"]
    return np.frombuffer(base64.b64decode(d["b64"]), dtype={"f4": "<f4", "f8": "<f8", "i2": "<i2", "i4": "<i4", "u1": "u1"}[d["dtype"]])


def test_samples_load_and_cover_the_library(api):
    metas = call(api, "datasets")
    ids = {m["id"] for m in metas}
    for need in ("wells", "logs", "tops", "production", "volumetrics", "sensitivity", "surfaces", "trajectories",
                 "pressure", "scal", "ensemble", "fractures", "gasfield", "geomech", "npv", "schedule", "petrography"):
        assert need in ids
    surf = next(m for m in metas if m["id"] == "surfaces")
    assert surf["kind"] == "grid" and surf["grid"]["nx"] * surf["grid"]["ny"] == surf["rows"]
    logs = next(m for m in metas if m["id"] == "logs")
    kinds = {c["name"]: c["kind"] for c in logs["columns"]}
    assert kinds["well"] == "cat" and kinds["PHIE"] == "num"
    well = next(c for c in logs["columns"] if c["name"] == "well")
    assert "EXP-1" in well["labels"]


def test_samples_are_reproducible(tmp_path):
    a = {ds.id: ds for ds in synth.build()}
    disk = Catalog()
    for id in ("logs", "production", "volumetrics"):
        for c in a[id].columns:
            np.testing.assert_array_equal(np.asarray(c.data), np.asarray(disk.get(id).column(c.name).data))


def test_dataset_columns_binary(api):
    r = call(api, "dataset_columns", id="production", columns=["date", "well", "oil_rate"])
    assert r["rows"] > 1000
    d = decode(r["columns"]["date"])
    assert d.dtype == np.float64 and np.nanmin(d) >= 1.4e12  # ms since epoch, 2015+
    w = decode(r["columns"]["well"])
    assert w.dtype == np.uint8 and w.size == r["rows"]
    env = json.loads(api.call("dataset_columns", json.dumps({"id": "production", "columns": ["nope"]})))
    assert not env["ok"] and env["error"]["kind"] == "user"


def test_physics_is_consistent():
    ds = {d.id: d for d in synth.build()}
    logs = ds["logs"]
    sw, z = logs.column("SW").data, logs.column("tvdss").data
    assert np.all(sw[z > synth.OWC + 1] > 0.99)  # water leg
    p = ds["pressure"]
    fl = p.column("fluid")
    pr = p.column("pressure").data.astype(float)
    tv = p.column("tvdss").data.astype(float)
    init = np.array(p.column("survey").labels)[p.column("survey").data] == "Initial"
    water = init & (np.array(fl.labels)[fl.data] == "Water") & np.isfinite(pr)
    good = water & (np.array(p.column("quality").labels)[p.column("quality").data] == "Good")
    slope = np.polyfit(tv[good], pr[good], 1)[0]
    assert abs(slope - 0.101) < 0.01  # water gradient bar/m
    vol = ds["volumetrics"]
    stoiip = vol.column("stoiip").data
    sens = ds["sensitivity"]
    base = sens.column("base").data[0]
    assert np.percentile(stoiip, 10) < base < np.percentile(stoiip, 90)


def test_import_csv_infers_kinds(api, tmp_path):
    f = tmp_path / "rates.csv"
    f.write_text("Well,Date,Oil rate,Comment\nA-1,2020-01-01,100.5,ok\nA-2,2020-02-01,,flow\nA-1,2020-03-01,90,ok\n")
    meta = call(api, "dataset_import", path=str(f))
    kinds = {c["name"]: c["kind"] for c in meta["columns"]}
    assert kinds == {"Well": "cat", "Date": "date", "Oil rate": "num", "Comment": "cat"}
    assert meta["id"] == "rates" and meta["source"] == "import"
    r = call(api, "dataset_columns", id="rates")
    v = decode(r["columns"]["Oil rate"])
    assert np.isnan(v[1]) and v[0] == pytest.approx(100.5)
    call(api, "dataset_remove", id="rates")
    assert "rates" not in {m["id"] for m in call(api, "datasets")}
    env = json.loads(api.call("dataset_remove", json.dumps({"id": "wells"})))
    assert not env["ok"]


def test_imported_file_travels_with_its_dashboard(api, tmp_path):
    f = tmp_path / "Test wells.csv"
    f.write_text("well,oil\nA,1\nB,2\n")
    meta = call(api, "dataset_import", path=str(f))
    assert meta["path"] == str(f.resolve())
    src = {"app": "file", "path": meta["path"], "id": meta["id"], "name": meta["name"]}
    doc = {"name": "With a file", "sources": [src], "pages": [{"id": "p1", "name": "One", "widgets": []}]}
    saved = call(api, "dashboard_save", doc=doc)
    # read again: the same dataset with the new rows
    f.write_text("well,oil\nA,1\nB,2\nC,3\n")
    again = call(api, "dataset_import", path=str(f))
    assert again["id"] == meta["id"] and again["rows"] == 3
    # another session: the dataset is gone, opening the dashboard brings it back under its id
    call(api, "dataset_remove", id=meta["id"])
    assert "missingSources" not in call(api, "dashboard_load", id=saved["id"])
    back = next(m for m in call(api, "datasets") if m["id"] == meta["id"])
    assert back["rows"] == 3 and back["name"] == "Test wells"
    # the file is gone: said, not raised
    call(api, "dataset_remove", id=meta["id"])
    f.unlink()
    missing = call(api, "dashboard_load", id=saved["id"])["missingSources"]
    assert missing[0]["path"] == meta["path"] and "not found" in missing[0]["error"]
    call(api, "dashboard_delete", id=saved["id"])


def test_agent_canvas_reads_file_sources(api, tmp_path):
    from dashatlas.ai.sources import canvas_for

    f = tmp_path / "agentwells.csv"
    f.write_text("well,oil\nA,1\nB,2\n")
    doc = {"name": "x", "sources": [{"app": "file", "path": str(f), "id": "agentwells", "name": "Agent wells"}],
           "pages": [{"id": "p1", "name": "One", "widgets": []}]}
    warned: list[str] = []
    cv = canvas_for(api, doc, warn=warned.append)
    assert not warned and any(d["id"] == "agentwells" for d in cv.list_datasets())
    call(api, "dataset_remove", id="agentwells")
    f.unlink()
    canvas_for(api, doc, warn=warned.append)
    assert len(warned) == 1 and "agentwells.csv" in warned[0]


def test_a_new_dashboard_never_replaces_another(api):
    doc = {"name": "Untitled dashboard", "pages": [{"id": "p1", "name": "One", "widgets": []}]}
    a, b = call(api, "dashboard_save", doc=doc), call(api, "dashboard_save", doc=doc)
    assert a["id"] == "untitled-dashboard" and b["id"] == "untitled-dashboard-2"
    assert call(api, "dashboard_save", doc=doc, id=a["id"])["id"] == a["id"]  # its own id writes over itself
    for r in (a, b):
        call(api, "dashboard_delete", id=r["id"])


def test_dashboards_round_trip(api):
    examples = call(api, "dashboards_list")
    doc = {"name": "My field view", "pages": [{"id": "p1", "name": "Map", "widgets": []}]}
    saved = call(api, "dashboard_save", doc=doc)
    assert saved["id"] == "my-field-view"
    got = call(api, "dashboard_load", id="my-field-view")
    assert got["name"] == "My field view" and got["format"] == "dashatlas/1"
    lst = call(api, "dashboards_list")
    assert lst[0]["id"] == "my-field-view" and lst[0]["source"] == "user"
    assert len(lst) == len(examples) + 1
    call(api, "dashboard_delete", id="my-field-view")
    env = json.loads(api.call("dashboard_load", json.dumps({"id": "../etc"})))
    assert not env["ok"]


def test_example_dashboards_bind_existing_columns(api):
    """Every widget in the bundled examples points at datasets and columns that exist."""
    examples = [d for d in call(api, "dashboards_list") if d["source"] == "example"]
    assert len(examples) >= 3
    for e in examples:
        doc = call(api, "dashboard_load", id=e["id"])  # opens the app sources it uses
        if doc.get("missingSources"):
            continue  # an app is not installed here
        metas = {m["id"]: {c["name"] for c in m["columns"]} for m in call(api, "datasets")}
        calc = {(c["dataset"], c["name"]) for c in doc.get("calc", [])}
        for page in doc["pages"]:
            for w in page["widgets"]:
                for key, bind in (("dataset", "bind"), ("dataset2", "bind2")):
                    ds = w.get(key)
                    if not ds:
                        continue
                    assert ds in metas, (e["id"], w["id"], ds)
                    for role, cols in (w.get(bind) or {}).items():
                        for c in cols if isinstance(cols, list) else [cols]:
                            if c:
                                assert c in metas[ds] or (ds, c) in calc, (e["id"], w["id"], role, c)


def test_store_round_trip(tmp_path):
    ds = Dataset("t", "T", [num("a", [1.0, np.nan, 3.0]), cat("b", ["x", None, "y"]),
                            date("c", np.array(["2020-01-01", "NaT", "2021-06-30"], dtype="datetime64[D]")),
                            num("big", [6.7e6, 6.8e6, 6.9e6])])
    ds.write(tmp_path / "t")
    back = Dataset.read(tmp_path / "t")
    assert back.column("big").dtype == "f8" and back.column("a").dtype == "f4"
    assert back.column("b").labels == ["x", "y"] and back.column("b").data[1] == 255
    assert np.isnan(back.column("c").data[1])


@pytest.mark.skipif(importlib.util.find_spec("logatlas") is None, reason="LogAtlas not installed")
def test_logatlas_source_and_visuals(api):
    apps = {a["id"]: a for a in call(api, "source_apps")}
    assert apps["logatlas"]["available"] and "volve" in {s["id"] for s in apps["logatlas"]["samples"]}
    made = call(api, "source_open", app="logatlas", sample="volve")
    ids = [m["id"] for m in made]
    assert ids[:2] == ["log_volve_wells", "log_volve_logs"]
    logs = made[1]
    assert logs["rows"] > 10_000 and {"well", "md", "GR"} <= {c["name"] for c in logs["columns"]}
    # visuals are plot specs on those datasets; the source is opened once
    r = call(api, "source_visuals", app="logatlas", sample="volve")
    assert r["datasets"] == ids and r["source"] == {"app": "logatlas", "sample": "volve"}
    plots = {p["id"]: p for p in json.loads((Path(dashatlas.__file__).parent / "plots.json").read_text())["plots"]}
    metas = {m["id"]: {c["name"] for c in m["columns"]} for m in call(api, "datasets")}
    assert {"log_tracks", "well_map"} <= {v["id"] for v in r["visuals"]}
    for v in r["visuals"]:
        assert v["plot"] in plots, v
        for cols in v["bind"].values():
            assert set(cols if isinstance(cols, list) else [cols]) <= metas[v["dataset"]], v


@pytest.mark.skipif(importlib.util.find_spec("simatlas") is None, reason="SimAtlas not installed")
def test_simatlas_source(api):
    made = call(api, "source_open", app="simatlas", sample="synthetic")
    by = {m["id"]: m for m in made}
    field = by["sim_synthetic_field"]
    assert {"run", "date", "FOPR"} <= {c["name"] for c in field["columns"]}
    assert {"run", "well", "date", "WOPR"} <= {c["name"] for c in by["sim_synthetic_wells"]["columns"]}
    assert by["sim_synthetic_cells"]["rows"] > 100
    # vectors say what people read, with the unit people write; the name stays the key
    wells = {c["name"]: c for c in by["sim_synthetic_wells"]["columns"]}
    assert (wells["WOPR"]["title"], wells["WOPR"]["unit"]) == ("Oil rate", "Sm3/d")
    assert wells["WOPT"]["title"] == "Cumulative oil" and "title" not in wells["well"]


def test_column_title_is_kept(tmp_path):
    from dashatlas.store import Dataset, cat, num

    ds = Dataset("t", "T", [cat("well", ["A", "B"]), num("q", [1, 2], "Sm3/d", title="Oil rate, test")])
    back = Dataset.read(ds.write(tmp_path / "t"))
    assert [c.get("title") for c in back.meta()["columns"]] == [None, "Oil rate, test"]


def test_cli_install_updates_its_own_dashboard(tmp_path, monkeypatch, capsys):
    from dashatlas import dashboards
    from dashatlas.ai.cli import main

    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "home"))
    f = tmp_path / "board.json"
    for _ in range(2):
        if not f.exists():
            main([str(f), "new", "Board"])
        main([str(f), "install"])
    mine = [d["id"] for d in dashboards.list_all() if d["source"] == "user"]
    assert mine == ["board"]
