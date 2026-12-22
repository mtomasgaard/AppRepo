"""Agent-facing canvas ops: layout modes, new tile kinds, custom plot specs, app visuals and
`find` (reuse -> template -> new), plus the `python -m dashatlas canvas` command line."""

import copy
import json
import shutil
import subprocess
import sys

import pytest

from dashatlas.ai.canvas import Canvas, OpError, arrange_list, calc_kind, load_catalog

from .conftest import call


class FakeSources:
    """one app with one sample: a wells dataset (two runs) and a ready-made rate plot"""

    meta = {"id": "app_wells", "name": "App wells", "rows": 10, "kind": "table", "columns": [
        {"name": "date", "kind": "date"}, {"name": "well", "kind": "cat", "labels": ["W1", "W2"]}, {"name": "run", "kind": "cat", "labels": ["base", "hi"]},
        {"name": "WOPR", "kind": "num"}]}

    def apps(self):
        return [{"id": "simatlas", "name": "SimAtlas", "available": True, "samples": [{"id": "demo", "name": "Demo"}]}]

    def visuals(self, app, sample=None, path=None):
        return {"source": {"app": app, "sample": sample}, "metas": [self.meta],
                "visuals": [{"id": "well_wopr", "name": "Well oil rates", "plot": "line", "dataset": "app_wells",
                             "bind": {"x": "date", "y": ["WOPR"], "series": "well"}, "w": 12, "h": 9,
                             "where": [{"col": "run", "kind": "set", "values": ["base"]}]}]}


@pytest.fixture()
def cv(api):
    return Canvas(None, catalog=load_catalog(), datasets=call(api, "datasets"), sources=FakeSources())


def boxes(*specs):
    return [{"id": i, "kind": k, "x": x, "y": y, "w": w, "h": h} for i, k, x, y, w, h in specs]


def test_layout_modes_match_the_ui():
    ws = boxes(("a", "plot", 0, 0, 8, 4), ("b", "plot", 0, 10, 8, 4), ("s", "section", 0, 0, 24, 30))
    arrange_list(ws, "free")
    assert ws[1]["y"] == 10  # free keeps the gap
    arrange_list(ws, "packed")
    assert ws[1]["y"] == 4  # packed floats up; the section does not count
    ws[0]["y"] = 4  # a moved onto b
    arrange_list(ws, "free", ["a"])
    assert ws[0]["y"] == 4 and ws[1]["y"] == 8  # what is in the way moves down
    ws[1]["y"] = 5
    arrange_list(ws, "layered", ["b"])
    assert ws[1]["y"] == 5  # overlap allowed


def test_page_layout_align_order_and_kinds(cv):
    cv.set_page_layout(layout="layered", fit=True)
    a = cv.add_widget(kind="plot", plot="scatter", dataset="logs", bind={"x": "PHIE", "y": "SW"}, x=0, y=0, w=10, h=8)
    b = cv.add_widget(kind="kpi", dataset="production", bind={"value": "oil_rate"}, x=2, y=2, w=4, h=4)
    pg = cv.doc["pages"][0]
    assert pg["layout"] == "layered" and pg["fit"]
    assert next(w for w in pg["widgets"] if w["id"] == b["id"])["y"] == 2  # overlaps a
    cv.order_widget(a["id"], "front")
    assert next(w for w in pg["widgets"] if w["id"] == a["id"])["z"] > next(w for w in pg["widgets"] if w["id"] == b["id"]).get("z", 0)
    cv.set_page_layout(layout="free")
    cv.align_widgets([a["id"], b["id"]], "top")
    h = cv.add_heading("Field", subtitle="All wells")
    assert h["frame"] == "none" and h["hideTitle"] and h["opts"]["size"] == "l"
    s = cv.add_section("Wells", note="per well")
    assert s["kind"] == "section" and s["frame"] == "flat"
    img = cv.add_widget(kind="image", image="data:image/png;base64,iVBORw0KGgo=")
    assert img["kind"] == "image"
    with pytest.raises(OpError, match="image must be"):
        cv.add_widget(kind="image", image="nowhere.png")
    t = cv.add_widget(kind="text", dataset="wells", text="**{{count()}}** wells, {{sum(cum_oil)}}")
    assert t["dataset"] == "wells"
    with pytest.raises(OpError, match="not in 'wells'"):
        cv.add_widget(kind="text", dataset="wells", text="{{sum(nope)}}")
    with pytest.raises(OpError, match="need the text's `dataset`"):
        cv.add_widget(kind="text", text="{{count()}}")
    assert cv.validate()["ok"], cv.validate()


def test_custom_plot_spec(cv):
    w = cv.add_custom_plot("logs", {"mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE", "agg": "mean"}}, title="Mean PHIE")
    assert w["plot"] == "custom" and w["bind"] == {"fields": ["zone", "PHIE"]}
    layered = {"layers": [{"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "PERM", "scale": "log"}, "color": {"field": "facies"}},
                          {"mark": "line", "x": {"field": "PHIE", "bin": 12}, "y": {"field": "PERM", "agg": "median"}, "color": {"value": "red"}}],
               "rules": [{"x": 0.08, "label": "Cut-off"}]}
    w2 = cv.add_custom_plot("logs", layered)
    assert w2["bind"]["fields"] == ["PHIE", "PERM", "facies"]
    for bad, msg in [({"mark": "pie"}, "mark must be one of"), ({"mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE"}}, "need an aggregate"),
                     ({"mark": "point", "x": {"field": "PHIX"}, "y": {"field": "SW"}}, "no column 'PHIX'"),
                     ({"mark": "rect", "x": {"field": "zone"}, "y": {"field": "well"}}, "need a color"),
                     ({"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "SW"}, "color": {"value": "teal"}}, "color.value"),
                     ({"mark": "bar", "x": {"field": "zone", "bin": 5}, "y": {"agg": "count"}}, "bin needs a numeric")]:
        with pytest.raises(OpError, match=msg):
            cv.add_custom_plot("logs", bad)
    cv.update_widget(w["id"], options={"spec": {"mark": "bar", "y": {"field": "well"}, "x": {"agg": "count"}}})
    assert cv._find(w["id"])[1]["bind"] == {"fields": ["well"]}
    assert cv.validate()["ok"]


def test_reuse_template_new(cv):
    r = cv.find("oil rate per well over time")
    assert r["1_reuse"][0]["call"] == {"op": "add_app_visual", "args": {"app": "simatlas", "sample": "demo", "visual": "well_wopr"}}
    assert any(c["plot"] == "decline" for c in r["2_template"])
    assert r["3_new"]["call"]["op"] == "add_custom_plot"
    bar = next(c for c in cv.find("average porosity by zone")["2_template"] if c["plot"] == "bar")
    assert bar["bind"]["category"] == "zone" and bar["call"]["args"]["options"] == {"agg": "mean"}
    w = cv.add_app_visual(**r["1_reuse"][0]["call"]["args"])
    assert w["origin"] == "app:simatlas/demo/well_wopr" and w["dataset"] == "app_wells"
    assert cv.doc["sources"] == [{"app": "simatlas", "sample": "demo"}]
    assert cv.add_widget(kind="plot", plot="scatter", dataset="logs", bind={"x": "PHIE", "y": "SW"})["origin"] == "library"


def test_where_kpi_calc_and_describe(cv):
    # a tile's own filters: short form, checked against the columns and labels
    t = cv.add_widget(kind="plot", plot="line", dataset="production", bind={"x": "date", "y": ["oil_rate"], "series": "well"},
                      where={"well": "A-01"}, x=0, y=0)
    assert t["where"] == [{"col": "well", "kind": "set", "values": ["A-01"]}] and t["x"] == 0 and t["y"] == 0
    with pytest.raises(OpError, match="no label"):
        cv.update_widget(t["id"], where={"well": "nope"})
    with pytest.raises(OpError, match="no column"):
        cv.update_widget(t["id"], where={"zzz": 1})
    r = cv.update_widget(t["id"], where={"oil_rate": [10, 500]})
    assert r["where"] == [{"col": "oil_rate", "kind": "range", "min": 10.0, "max": 500.0}]
    assert "where" not in cv.update_widget(t["id"], where={})
    # options back to their default with null; the common look options exist on every plot
    cv.update_widget(t["id"], options={"legend": "off", "xtitle": "Date", "ytitle": "none"})
    assert cv.update_widget(t["id"], options={"legend": None})["opts"] == {"xtitle": "Date", "ytitle": "none"}
    # KPI: distinct on a category; sums on a category are refused
    k = cv.add_widget(kind="kpi", dataset="production", bind={"value": "well"}, options={"agg": "distinct", "format": "int", "caption": "wells"})
    assert k["opts"]["agg"] == "distinct"
    with pytest.raises(OpError, match="category"):
        cv.add_widget(kind="kpi", dataset="production", bind={"value": "well"})
    assert cv.describe_plot("kpi")["kind"] == "kpi"
    d = cv.describe_widget(k["id"])
    assert d["kind_options"] and d["page"] == 0
    # calculated columns: text results are categories, with their labels in natural order
    assert calc_kind("if([PHIE] > 0.2, 'P10', if([PHIE] > 0.1, 'P2', 'P1'))", {}) == ("cat", ["P1", "P2", "P10"])
    assert calc_kind("if([zone] == 'A', 1, 0)", {"zone": {"kind": "cat"}})[0] == "num"
    cv.add_calculated_column("logs", "pay", "if([PHIE] > 0.1, 'pay', 'non-pay')")
    assert cv.columns("logs")["pay"]["labels"] == ["non-pay", "pay"]
    dash = cv.get_dashboard()
    assert dash["pages"][0]["layout"] == "free" and "fit" in dash["pages"][0]


def test_sources_persist_and_find_extras(api):
    src = FakeSources()
    cv1 = Canvas(None, catalog=load_catalog(), datasets=call(api, "datasets"), sources=src)
    cv1.list_app_visuals("simatlas", "demo")
    # a later command knows the dataset (canvas_for passes the cached listings) and a tile on it records the source
    cv2 = Canvas(cv1.doc, catalog=load_catalog(), datasets=call(api, "datasets"), sources=src)
    cv2.know_source({"app": "simatlas", "sample": "demo"}, [FakeSources.meta])
    cv2.add_widget(kind="plot", plot="bar", dataset="app_wells", bind={"category": "well", "value": "WOPR"})
    assert cv2.doc["sources"] == [{"app": "simatlas", "sample": "demo"}]
    # an app visual brings its own filter (one run); where={} drops it
    v = cv2.add_app_visual("simatlas", "well_wopr", "demo")
    assert v["where"] == [{"col": "run", "kind": "set", "values": ["base"]}]
    assert "where" not in cv2.add_app_visual("simatlas", "well_wopr", "demo", where={})
    # rankings sort, headline numbers propose a KPI
    f = cv2.find("largest oil producers ranked", dataset="production")
    bar = next(c for c in f["2_template"] if c["plot"] == "bar")
    assert bar["call"]["args"]["options"]["sort"] == "desc"
    f = cv2.find("how many wells", dataset="production")
    assert f["2_template"][0]["plot"] == "kpi" and f["2_template"][0]["call"]["args"]["options"]["agg"] == "distinct"
    # with an app named, templates are bound to that app's datasets only
    f = cv2.find("oil rate per well", app="simatlas")
    assert {c["dataset"] for c in f["2_template"]} <= {"app_wells"}


def test_runs_are_never_added_together(api):
    """every simulation run holds a full set of rows: a number that does not tell runs apart is that of one run"""
    pytest.importorskip("simatlas")
    import numpy as np

    from dashatlas.ai.sources import canvas_for
    from dashatlas.store import Dataset, StoreError

    api.invoke("source_open", app="simatlas", sample="synthetic")
    cv = canvas_for(api, None)
    ds = api.catalog.get("sim_synthetic_field")
    runs = ds.column("run").labels
    assert ds.meta()["case"] == "run" and len(runs) == 3 and "'run'" in cv.describe_dataset("sim_synthetic_field")["case"]
    fopr, code = np.asarray(ds.column("FOPR").data, dtype=np.float64), np.asarray(ds.column("run").data)
    one = cv.peek("sim_synthetic_field", value="FOPR")
    assert one["case"] == {"run": runs[0]} and one["value"] == pytest.approx(fopr[code == 0].sum())
    # the shared filter picks the run; naming the column, or a filter of the tile's own, leaves the choice to the caller
    assert cv.peek("sim_synthetic_field", value="FOPR", where={"run": runs})["value"] == pytest.approx(fopr.sum())
    assert list(cv.peek("sim_synthetic_field", value="FOPR", by="run")["by"]) and "case" not in cv.peek("sim_synthetic_field", value="FOPR", by="run")
    cv.set_filter("run", values=runs[1:])
    assert cv.peek("sim_synthetic_field", value="FOPR")["value"] == pytest.approx(fopr[code == 1].sum())
    assert "case" not in api.catalog.get("production").meta()
    with pytest.raises(StoreError, match="case"):
        Dataset("x", "x", ds.columns, case="FOPR")


def test_peek_bins_and_pages(api):
    from dashatlas.ai.sources import canvas_for

    cv = canvas_for(api, None)
    r = cv.peek("production", value="well", agg="distinct")
    import numpy as np

    assert r["value"] == np.unique(api.catalog.get("production").column("well").data).size == 31  # wells with rows
    last = cv.peek("production", value="oil_cum", agg="sum", x="date", where={"well": "A-01"})
    assert last["rows"] == 1 and last["at"] and last["value"] > 0
    by = cv.peek("production", value="oil_cum", agg="max", by="well")["by"]
    assert list(by.values()) == sorted(by.values(), reverse=True)
    cv.add_calculated_column("production", "boe", "[oil_rate] + [gas_rate] / 6")
    with pytest.raises(OpError, match="calculated"):
        cv.peek("production", value="boe")
    # open-ended ranges stay open
    t = cv.add_widget(kind="kpi", dataset="production", bind={"value": "oil_rate"}, where={"oil_rate": {"min": 1}})
    assert t["where"][0]["max"] >= 1e299
    # bins by width
    spec, _ = cv.check_spec("logs", {"mark": "rect", "x": {"field": "PHIE", "bin": {"step": 0.05}}, "y": {"field": "SW", "bin": {"count": 8}},
                                     "color": {"field": "PERM", "agg": "mean"}})
    assert spec["x"]["bin"] == {"step": 0.05}
    with pytest.raises(OpError, match="step"):
        cv.check_spec("logs", {"mark": "bar", "x": {"field": "PHIE", "bin": {"width": 1}}})
    # rename the current page without naming it
    assert cv.rename_page(name="Field")["name"] == "Field" and cv.doc["pages"][0]["name"] == "Field"


def test_command_line(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "home"))
    f = tmp_path / "work.json"

    def run(*args):
        p = subprocess.run([sys.executable, "-m", "dashatlas", "canvas", str(f), *args], capture_output=True, text=True, timeout=120)
        return json.loads(p.stdout), p.returncode

    out, code = run("add_heading", '{"text": "Hello"}')
    assert code == 0 and out["ok"] and f.exists()
    steps = json.dumps([{"op": "add_widget", "args": {"kind": "kpi", "dataset": "production", "bind": {"value": "oil_rate"}}},
                        {"op": "add_custom_plot", "args": {"dataset": "logs", "spec": {"mark": "pie"}}}])
    out, code = run("batch", steps)
    # all or nothing: the failing step is named, nothing was saved
    assert code == 1 and not out["ok"] and "step 1" in out["error"] and out["steps"][0]["ok"] and not out["steps"][1]["ok"]
    assert len(json.loads(f.read_text())["pages"][0]["widgets"]) == 1
    out, code = run("batch", "--keep-going", steps)  # flags before or after the JSON
    assert code == 0 and out["result"][0]["ok"] and not out["result"][1]["ok"]
    out, code = run("move_widget", '{"id": "nope", "x": 1, "y": 1}')
    assert code == 1 and "no widget" in out["error"]
    doc = json.loads(f.read_text())
    assert len(doc["pages"][0]["widgets"]) == 2
    out, _ = run("ops")
    assert "find" in out["result"] and out["result"]["find"]["changes"] is False and out["result"]["peek"]["changes"] is False
    out, code = run("describe_plot", "kpi")  # a bare word for the first argument
    assert code == 0 and out["result"]["kind"] == "kpi"


@pytest.mark.skipif(shutil.which("node") is None, reason="render needs node with Playwright")
def test_render_lists_empty_tiles(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "home"))
    f = tmp_path / "e.json"

    def run(*args):
        p = subprocess.run([sys.executable, "-m", "dashatlas", "canvas", str(f), *args], capture_output=True, text=True, timeout=300)
        return json.loads(p.stdout)

    run("add_widget", json.dumps({"kind": "plot", "plot": "bar", "dataset": "production", "title": "Fine",
                                  "bind": {"category": "well", "value": "oil_rate"}}))
    run("add_widget", json.dumps({"kind": "plot", "plot": "bar", "dataset": "production", "title": "Nothing",
                                  "bind": {"category": "well", "value": "oil_rate"}, "where": [{"col": "oil_rate", "min": 1e12}]}))
    out = run("render", str(tmp_path / "e.png"), "--width", "900")
    if not out["ok"] and "Playwright" in out["error"]:
        pytest.skip(out["error"])
    assert out["ok"], out
    assert [t["title"] for t in out["result"].get("empty_tiles", [])] == ["Nothing"]
    assert out["result"]["empty_tiles"][0]["message"] == "No rows"


def test_assistant_endpoints_scripted(api, monkeypatch):
    monkeypatch.setenv("DASHATLAS_AI", "scripted")
    api.state.pop("ai", None)
    st = call(api, "ai_status")
    assert st["enabled"] and st["provider"] == "scripted"
    doc = {"name": "X", "pages": [{"id": "p1", "name": "A", "widgets": []}], "calc": [], "filters": []}
    r = call(api, "ai_ask", prompt="heading Field review; oil rate per well over time; theme ember", doc=doc)
    ws = r["doc"]["pages"][0]["widgets"]
    assert ws[0]["kind"] == "text" and ws[1]["origin"].startswith("app:simatlas/") and r["doc"]["palette"] == "ember"
    assert "reused: Well oil rates" in r["reply"] and r["doc"]["sources"][0]["app"] == "simatlas"


def test_assistant_off(api, monkeypatch):
    monkeypatch.setenv("DASHATLAS_AI", "off")
    api.state.pop("ai", None)
    assert not call(api, "ai_status")["enabled"]
    env = json.loads(api.call("ai_ask", json.dumps({"prompt": "hi", "doc": {"name": "X", "pages": []}})))
    assert not env["ok"] and "not available" in env["error"]["message"]


def test_tool_schemas():
    from dashatlas.ai.tools import catalogue

    tools = catalogue()
    assert tools["find"].parameters["required"] == ["need"] and not tools["find"].mutates
    assert tools["add_custom_plot"].parameters["properties"]["x"] == {"type": "integer"}
    assert tools["align_widgets"].parameters["properties"]["ids"]["type"] == "array"


def test_agent_json_is_current():
    """the file hosts in other languages read; refresh with: python -m dashatlas.ai.export"""
    from dashatlas.ai import export

    assert export.FILE.read_text(encoding="utf-8") == export.text(), "run: python -m dashatlas.ai.export"


def test_refused_update_changes_nothing(cv):
    t = cv.add_widget(kind="kpi", dataset="wells", bind={"value": "cum_oil"})
    before, n = copy.deepcopy(cv.doc), len(cv.log)
    with pytest.raises(OpError, match="counts"):
        cv.update_widget(t["id"], title="Wells", bind={"value": "well"})
    assert cv.doc == before and len(cv.log) == n


def test_arguments_are_checked_by_the_schema(cv):
    from dashatlas.ai.tools import call, catalogue

    tools = catalogue()
    ok, out = call(cv, tools, "add_widget", {"kind": "kpi", "dataset": "wells", "w": "6", "bind": '{"value": "cum_oil"}'})
    assert ok and json.loads(out)["w"] == 6
    for args, says in (({"kind": "kpi", "dataset": "wells", "w": "wide"}, "w takes a whole number"), ({"dataset": "wells"}, "missing argument"), ({"kind": "kpi", "size": 3}, "unknown argument")):
        ok, out = call(cv, tools, "add_widget", args)
        assert not ok and says in json.loads(out)["error"]
    ok, _ = call(cv, tools, "set_filter", {"column": "well", "values": "A-01"})  # one name for a list of one
    assert ok and cv.doc["filters"][0]["values"] == ["A-01"]


def test_an_unknown_app_is_refused():
    from dashatlas.api import Api

    r = Api().call("canvas_ops", json.dumps({"doc": {}, "ops": [{"op": "add_app_visual", "args": {"app": "zz", "sample": "a", "visual": "b"}}]}))
    d = json.loads(r)
    assert d["ok"] and not d["result"]["ok"] and "not connected" in d["result"]["results"][0]["error"]


def test_skill_headers_are_plain_yaml():
    """a colon and a space inside an unquoted value makes the header invalid, and the runtime then drops the skill without a word"""
    from dashatlas.ai.service import SKILL

    for f in SKILL.parent.parent.glob("*/SKILL.md"):
        head = dict(line.split(": ", 1) for line in f.read_text(encoding="utf-8").split("---")[1].strip().splitlines())
        assert head["name"] == f.parent.name and all(": " not in v and " #" not in v for v in head.values()) and len(head["description"]) <= 1024
