"""Agent-facing canvas ops: layout modes, new tile kinds, custom plot specs, app visuals and
`find` (reuse -> template -> new), plus the `python -m dashatlas canvas` command line."""

import json
import subprocess
import sys

import pytest

from dashatlas.ai.canvas import Canvas, OpError, arrange_list, load_catalog

from .conftest import call


class FakeSources:
    """one app with one sample: a wells dataset and a ready-made rate plot"""

    meta = {"id": "app_wells", "name": "App wells", "rows": 10, "kind": "table", "columns": [
        {"name": "date", "kind": "date"}, {"name": "well", "kind": "cat", "labels": ["W1", "W2"]}, {"name": "WOPR", "kind": "num"}]}

    def apps(self):
        return [{"id": "simatlas", "name": "SimAtlas", "available": True, "samples": [{"id": "demo", "name": "Demo"}]}]

    def visuals(self, app, sample=None, path=None):
        return {"source": {"app": app, "sample": sample}, "metas": [self.meta],
                "visuals": [{"id": "well_wopr", "name": "Well oil rates", "plot": "line", "dataset": "app_wells",
                             "bind": {"x": "date", "y": ["WOPR"], "series": "well"}, "w": 12, "h": 9}]}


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


def test_command_line(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "home"))
    f = tmp_path / "work.json"

    def run(*args):
        p = subprocess.run([sys.executable, "-m", "dashatlas", "canvas", str(f), *args], capture_output=True, text=True, timeout=120)
        return json.loads(p.stdout), p.returncode

    out, code = run("add_heading", '{"text": "Hello"}')
    assert code == 0 and out["ok"] and f.exists()
    out, code = run("batch", json.dumps([{"op": "add_widget", "args": {"kind": "kpi", "dataset": "production", "bind": {"value": "oil_rate"}}},
                                         {"op": "add_custom_plot", "args": {"dataset": "logs", "spec": {"mark": "pie"}}}]))
    assert out["result"][0]["ok"] and not out["result"][1]["ok"] and "stopped" in out["result"][2]
    out, code = run("move_widget", '{"id": "nope", "x": 1, "y": 1}')
    assert code == 1 and "no widget" in out["error"]
    doc = json.loads(f.read_text())
    assert len(doc["pages"][0]["widgets"]) == 2
    out, _ = run("ops")
    assert "find" in out["result"] and out["result"]["find"]["changes"] is False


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
