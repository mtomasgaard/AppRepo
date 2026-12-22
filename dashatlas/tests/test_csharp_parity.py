"""The Python and the C# engine, asked the same questions, give the same answers.

Needs the built host: ``dotnet build -c Release csharp/DashAtlas.Stdio``. Skipped without it.
"""

import base64
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from dashatlas.api import Api

ROOT = Path(__file__).resolve().parents[1]
DLL = ROOT / "csharp/DashAtlas.Stdio/bin/Release/net8.0/DashAtlas.Stdio.dll"
DOTNET = "/root/.dotnet/dotnet" if Path("/root/.dotnet/dotnet").exists() else shutil.which("dotnet")
pytestmark = pytest.mark.skipif(not DOTNET or not DLL.exists(), reason="the C# host is not built")


class CSharp:
    def __init__(self, home: Path):
        self.p = subprocess.Popen([DOTNET, str(DLL)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                  env={**os.environ, "DASHATLAS_HOME": str(home), "DASHATLAS_PYTHON": sys.executable})
        self.n = 0

    def call(self, method, params_json):
        self.n += 1
        self.p.stdin.write(json.dumps({"id": self.n, "method": method, "params": params_json}) + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline()


@pytest.fixture()
def both(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "py"))
    cs = CSharp(tmp_path / "cs")
    py = Api()

    def ask(method, **params):
        text = json.dumps(params)
        return json.loads(py.call(method, text)), json.loads(cs.call(method, text))

    yield ask
    cs.p.stdin.close()
    cs.p.wait(10)


def same(a, b, at="", skip=()):
    """equal, numbers to 9 digits; ``skip`` names keys that may differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) - set(skip) == set(b) - set(skip), at
        for k in a:
            if k not in skip:
                same(a[k], b[k], f"{at}.{k}", skip)
    elif isinstance(a, list) and isinstance(b, list):
        assert len(a) == len(b), at
        for i, (x, y) in enumerate(zip(a, b)):
            same(x, y, f"{at}[{i}]", skip)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12), (at, a, b)
    else:
        assert a == b, (at, a, b)


def test_samples_and_dashboards(both):
    a, b = both("datasets")
    same(a["result"], b["result"], "datasets")
    for m in a["result"]:
        x, y = both("dataset_columns", id=m["id"])
        same(x["result"], y["result"], m["id"])  # the same bytes, as base64
    a, b = both("dashboards_list")
    same(a["result"], b["result"], "dashboards")
    for d in a["result"]:
        if d["id"] != "from-apps":
            x, y = both("dashboard_load", id=d["id"])
            same(x["result"], y["result"], d["id"])


def test_a_dashboard_saved_by_one_opens_in_the_other(both, tmp_path):
    doc = {"name": "Brønn-oversikt æøå", "pages": [{"id": "p1", "name": "Én", "widgets": []}], "calc": [{"dataset": "wells", "name": "a", "expr": "1e-7"}]}
    x, y = both("dashboard_save", doc=doc)
    assert x["result"]["id"] == y["result"]["id"]
    for frm, to in (("py", "cs"), ("cs", "py")):
        shutil.copy(tmp_path / frm / "dashboards" / f"{x['result']['id']}.json", tmp_path / to / "dashboards" / f"from-{frm}.json")
    a, b = both("dashboard_load", id="from-cs")
    assert a["result"]["pages"] == doc["pages"] and a["result"]["calc"] == doc["calc"]
    a, b = both("dashboard_load", id="from-py")
    assert b["result"]["name"] == doc["name"] and b["result"]["calc"] == doc["calc"]


@pytest.mark.parametrize("method,params", [
    ("nope", {}), ("datasets", {"x": 1}), ("dataset_columns", {"id": "zz"}), ("dataset_columns", {"id": "wells", "columns": ["zz"]}),
    ("dataset_remove", {"id": "wells"}), ("dashboard_load", {"id": "../x"}), ("dashboard_load", {"id": "none"}), ("dashboard_save", {"doc": {}}),
    ("dashboard_delete", {"id": "field-overview"}), ("dataset_import", {"path": "/no/such.csv"}), ("pick_path", {"kind": "x"}),
    ("source_open", {"app": "zz", "sample": "a"}), ("source_open", {"app": "simatlas"}),
])
def test_both_refuse_the_same_calls(both, method, params):
    a, b = both(method, **params)
    assert not a["ok"] and not b["ok"] and a["error"]["kind"] == b["error"]["kind"] == "user", (a, b)


FILES = {
    "plain.csv": "Well,Date,Oil rate,Comment\nA-10,2020-01-01,100.5,ok\nA-2,2020-02-01,,flow\nA-1,2020-03-01,90,ok\n",
    "norsk.csv": "Brønn;Dato;Startdato;Rate\nÅ-1;x;31.12.2020;1234,5\nÅ-2;y;01.02.2021;-0,25\n".encode("cp1252"),
    "bom.csv": "\ufeffname,v\nx,1\n",
    "tabs.tsv": "a\tb\n1\tx\n2\ty\n",
    "spaces.txt": "DEPTH  GR   zone\n 100  10.5 A \n 200  20  B\n",
    "gaps.csv": "a,b,c\n1,NA,\n,null,x\n3,2.5,N/A\n",
    "flags.csv": "on,maybe\ntrue,True\nfalse,\nTRUE,False\n",
    "big.csv": "x,utm\n1,6721300.25\n2,6721301.5\n",
    "names.csv": "x,x,,y \n1,2,3,4\n",
    "strays.csv": "v,w\n" + "".join(f"{i if i % 60 else '?'},{'a' if i % 3 else i}\n" for i in range(600)),
    "quotes.csv": 'a,b\n"x, ""y""",1\n"two\nlines",2\n',
    "crlf.csv": "a,b\r\n1,2\r\n\r\n3,4\r\n",
    "months.csv": "date;q\n01/01/2020;1\n01/02/2020;2\n01/03/2020;3\n",
    "us.csv": "date;q\n01/02/2020;1\n02/13/2020;2\n",
    "eclipse.csv": "time;q\n1 JAN 2020;1\n1 FEB 2020;2\n",
    "short.csv": "month;q\nJan 2020;1\nFeb-2020;2\n",
    "stamps.csv": "start time,q\n2020-01-01T12:30:00Z,1\n2020-01-01 14:30:15.5,2\n2020-01-01T14:30:00+02:00,3\n",
    "ampm.csv": "time,q\n01/20/2020 1:00 AM,1\n01/01/2020 12:30 PM,2\n",
    "daycount.csv": "day,q\n1,5\n2,6\n",
    "notadate.csv": "end member,q\nsand,5\nshale,6\n",
}


@pytest.mark.parametrize("name", FILES)
def test_text_files_import_alike(both, tmp_path, name):
    f = tmp_path / name
    data = FILES[name]
    f.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    a, b = both("dataset_import", path=str(f))
    assert a["ok"] and b["ok"], (a.get("error"), b.get("error"))
    same(a["result"], b["result"], name)
    x, y = both("dataset_columns", id=a["result"]["id"])
    for c in x["result"]["columns"]:
        p, q = (np.frombuffer(base64.b64decode(r["result"]["columns"][c]["$nd"]["b64"]), dtype="<" + r["result"]["columns"][c]["$nd"]["dtype"]) for r in (x, y))
        np.testing.assert_array_equal(p, q, err_msg=f"{name}: {c}")


@pytest.mark.parametrize("app,sample", [("simatlas", "synthetic"), ("logatlas", "volve")])
def test_app_sources_alike(both, app, sample):
    pytest.importorskip(app)
    a, b = both("source_visuals", app=app, sample=sample)
    same(a["result"], b["result"], app)
    a, b = both("source_open", app=app, sample=sample)
    same(a["result"], b["result"], app)
    m = a["result"][0]
    x, y = both("dataset_columns", id=m["id"], columns=[c["name"] for c in m["columns"][:4]])
    same(x["result"], y["result"], m["id"])


# ---------------------------------------------------------------- the agent layer
@pytest.fixture()
def ops(tmp_path, monkeypatch):
    """run(ops, doc) on both engines, step by step and with the same ids; compares every answer and the document"""
    from dashatlas.ai import canvas

    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "py"))
    monkeypatch.setenv("DASHATLAS_TEST_IDS", "1")
    n = iter(range(1, 10**6))
    monkeypatch.setattr(canvas, "_uid", lambda prefix="w": f"{prefix}{next(n):06d}")
    cs = CSharp(tmp_path / "cs")
    py = Api()

    def run(steps, doc=None):
        params = json.dumps({"doc": doc or {}, "ops": [{"op": o, "args": a} for o, a in steps], "keep_going": True})
        a, b = json.loads(py.call("canvas_ops", params)), json.loads(cs.call("canvas_ops", params))
        assert a["ok"] and b["ok"], (a.get("error"), b.get("error"))
        for i, (x, y) in enumerate(zip(a["result"]["results"], b["result"]["results"])):
            at = f"step {i} {steps[i]}"
            assert x["ok"] == y["ok"], (at, x, y)
            if x["ok"]:
                same(x["result"], y["result"], at)
            else:
                assert plain(x["error"]) == plain(y["error"]), at
        same(a["result"]["doc"], b["result"]["doc"], "doc")
        assert a["result"]["page"] == b["result"]["page"]
        return a["result"]

    yield run
    cs.p.stdin.close()
    cs.p.wait(20)


def plain(message):
    """a message without what the two languages say differently: the JSON parser's own words, 5.0 for 5"""
    import re

    message = re.sub(r"((?:takes|not) JSON): .*", r"\1", message, flags=re.S)
    return re.sub(r"(\d)\.0\b", r"\1", message)


NEEDS = ["oil rate per well over time", "top 10 wells by cumulative oil", "how many wells", "total oil produced", "porosity histogram by zone", "poro perm crossplot",
         "map of wells", "water cut trend", "decline of the field", "lorenz plot", "hall plot for the injector", "tornado", "net pay per zone", "log track for one well",
         "average porosity", "uncertainty of cumulative oil", "biggest contributors", "relative permeability", "rose diagram of fractures", "drilling days vs depth", "cash flow"]


@pytest.mark.parametrize("app", [None, "simatlas"])
def test_find_alike(ops, app):
    if app:
        pytest.importorskip(app)
    steps = [("find", {"need": n, **({"app": app, "sample": "synthetic"} if app else {})}) for n in NEEDS]
    steps += [("add_widget", {"kind": "kpi", "dataset": "wells"}), *steps[:6], ("find", {"need": NEEDS[0], "dataset": "logs"}), ("find", {"need": "the of"})]
    ops(steps)


def test_every_plot_and_reading_alike(ops):
    plots = [p["id"] for p in json.loads((ROOT / "dashatlas/plots.json").read_text())["plots"]]
    r = ops([("add_widget", {"kind": "plot", "plot": p}) for p in plots if p != "custom"])
    doc = r["doc"]
    ids = [w["id"] for w in doc["pages"][0]["widgets"]]
    ops([("validate", {}), ("get_dashboard", {}), ("list_datasets", {}), ("list_plots", {}), ("list_plots", {"group": "reservoir"}), ("spec_help", {}), ("list_app_sources", {}),
         *[("describe_plot", {"plot": p}) for p in [*plots, "kpi", "table", "text", "image", "section", "crosstab", "filter", "nope"]],
         *[("describe_dataset", {"dataset": d}) for d in ("wells", "logs", "production", "nope")], *[("describe_widget", {"id": i}) for i in [*ids[:8], "nope"]],
         *[("update_widget", {"id": i, "plot": p}) for i, p in zip(ids, reversed(plots))], ("arrange", {"columns": 3}), ("validate", {})], doc)


def test_app_visuals_alike(ops):
    pytest.importorskip("simatlas")
    vis = ops([("list_app_visuals", {"app": "simatlas", "sample": "synthetic"})])["results"][0]["result"]["visuals"]
    r = ops([("add_app_visual", {"app": "simatlas", "sample": "synthetic", "visual": v["visual"]}) for v in vis]
            + [("add_app_visual", {"app": "simatlas", "sample": "synthetic", "visual": "zz"}), ("add_app_visual", {"app": "zz", "sample": "a", "visual": "b"})])
    ds = r["doc"]["pages"][0]["widgets"][0]["dataset"]
    ops([("list_app_sources", {}), ("add_widget", {"kind": "kpi", "dataset": "wells"}), ("validate", {}), ("find", {"need": "oil rate"}), ("peek", {"dataset": ds})], r["doc"])
    # several simulation runs: one run at a time unless the call tells them apart
    f = {"dataset": "sim_synthetic_field", "value": "FOPR"}
    same = ops([("describe_dataset", {"dataset": f["dataset"]}), ("peek", f), ("peek", {**f, "by": "run"}), ("peek", {**f, "where": {"run": ["base", "hm2"]}}), ("peek", {**f, "x": "date"}),
                ("set_filter", {"column": "run", "values": ["hm2", "lowaq"]}), ("peek", f)], r["doc"])["results"]
    assert same[0]["result"]["case"] and same[1]["result"]["case"] == {"run": "base"} and same[6]["result"]["case"] == {"run": "hm2"}


SPECS = [
    {"mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE", "agg": "mean"}}, {"mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE"}},
    {"mark": "bar", "x": {"field": "PHIE", "bin": 25}, "color": {"field": "facies"}, "stack": True}, {"mark": "bar", "x": {"field": "PHIE"}, "y": {"field": "SW"}},
    {"layers": [{"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "PERM", "scale": "log"}, "opacity": 0.6}, {"mark": "line", "x": {"field": "PHIE", "bin": 12}, "y": {"field": "PERM", "agg": "median"}, "color": {"value": "red"}}],
     "rules": [{"x": 0.08, "label": "Cut-off"}]},
    {"layers": []}, {"layers": [1]}, {"x": 1}, {"mark": "pie"}, {"mark": "point", "x": {"field": "nope"}}, {"mark": "point", "x": {"field": "PHIE"}}, {"mark": "point", "z": 1}, "{bad", '{"mark": "rect"}', [1],
    {"mark": "rect", "x": {"field": "zone"}, "y": {"field": "well"}}, {"mark": "rect", "x": {"field": "zone"}, "y": {"field": "well"}, "color": {"agg": "count"}},
    {"mark": "point", "x": {"field": "PHIE", "bin": 1}, "y": {"field": "SW"}}, {"mark": "point", "x": {"field": "PHIE", "bin": {"step": 0.00001}}, "y": {"field": "SW"}},
    {"mark": "point", "x": {"field": "PHIE", "bin": {"step": 0.05, "anchor": 1}}, "y": {"agg": "count"}}, {"mark": "point", "x": {"field": "PHIE", "bin": {"count": 12, "step": 1}}, "y": {"agg": "count"}},
    {"mark": "line", "x": {"field": "PHIE"}, "y": {"field": "zone"}}, {"mark": "text", "x": {"field": "PHIE"}, "y": {"field": "SW"}}, {"mark": "rule"}, {"mark": "rule", "x": {"field": "PHIE"}},
    {"mark": "point", "x": {"field": "PHIE", "what": 1}, "y": {"field": "SW"}}, {"mark": "point", "x": {"field": "zone", "agg": "mean"}, "y": {"field": "SW"}}, {"mark": "point", "x": {"value": 1}, "y": {"field": "SW"}},
    {"mark": "point", "x": {"field": "PHIE", "scale": "cubic"}, "y": {"field": "SW"}}, {"mark": "point", "x": {"field": "PHIE", "sort": "up"}, "y": {"field": "SW"}}, {"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "SW"}, "color": {"value": "pink"}},
    {"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "SW"}, "rules": [{"x": "a"}]}, {"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "SW"}, "rules": {"x": 1}},
    {"layers": [{"mark": "point", "x": {"field": "zone"}, "y": {"field": "SW"}}, {"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "SW"}}]}, {"mark": "point", "x": {"field": "PHIE"}, "y": {}},
]


def test_specs_filters_and_checks_alike(ops):
    where = [{"well": "A-01"}, {"well": ["A-01", "A-02"]}, {"well": "zz"}, {"PHIE": [0.1, 0.3]}, {"PHIE": {"min": 0.1}}, {"PHIE": {"min": "a"}}, {"PHIE": 0.1}, {"nope": 1}, [{"col": "well", "in": ["A-01"]}], [{"col": "well", "x": 1}],
             [1], '{"well": "A-01"}', "{bad", 5, {"well": []}, {}]
    peek = [{"dataset": "wells"}, {"dataset": "wells", "value": "cum_oil"}, {"dataset": "wells", "value": "well", "agg": "distinct"}, {"dataset": "wells", "value": "well"}, {"dataset": "production", "value": "oil_rate", "x": "date"},
            {"dataset": "production", "value": "oil_rate", "agg": "mean", "by": "well", "x": "date", "at": "all"}, {"dataset": "logs", "value": "PHIE", "agg": "median", "by": "zone"}, {"dataset": "logs", "value": "PHIE", "agg": "last"},
            {"dataset": "logs", "value": "zz"}, {"dataset": "logs", "value": "PHIE", "agg": "p10"}, {"dataset": "logs", "value": "PHIE", "by": "SW"}, {"dataset": "logs", "value": "PHIE", "agg": "max", "where": {"PHIE": {"max": 0.2}}},
            {"dataset": "logs", "value": "PHIE", "agg": "distinct"}]
    ops([*[("add_custom_plot", {"dataset": "logs", "spec": s}) for s in SPECS],
         *[("add_widget", {"kind": "plot", "plot": "scatter", "dataset": "logs", "bind": {"x": "PHIE", "y": "SW"}, "where": w}) for w in where],
         *[("peek", p) for p in peek], ("set_filter", {"column": "well", "values": ["A-01", "A-02"]}), ("set_filter", {"column": "PHIE", "min": 0.1}), *[("peek", p) for p in peek], ("summary", {})])


def test_arguments_alike(ops):
    add = {"kind": "plot", "plot": "scatter", "dataset": "logs", "bind": {"x": "PHIE", "y": "SW"}}
    ops([("nope", {}), ("add_widget", {}), ("add_widget", {"kind": "plot", "wat": 1, "x": 2}), ("add_widget", {**add, "w": "12", "h": 8.0}), ("add_widget", {**add, "w": "wide"}), ("add_widget", {**add, "w": 3.5}),
         ("add_widget", {**add, "bind": '{"x": "PHIE", "y": "SW"}'}), ("add_widget", {**add, "bind": "x"}), ("add_widget", {**add, "limit": "true"}), ("add_widget", {**add, "limit": "maybe"}), ("add_widget", {**add, "title": 5}),
         ("add_widget", {**add, "title": None, "w": None}), ("find", None), ("find", [1]), ("set_filter", {"column": "well", "values": "A-01"}), ("set_filter", {"column": "PHIE", "min": "0.1"}), ("set_filter", {"column": "PHIE", "min": "x"}),
         ("align_widgets", {"ids": "w1", "how": "left"}), ("set_category_color", {"column": "zone", "label": "A"}), ("set_category_color", {"column": "zone", "label": "A", "color": None}),
         ("set_category_color", {"column": "zone", "label": "A", "color": "red"}), ("set_category_color", {"column": "zone", "label": "A", "color": "pink"}), ("set_category_color", {"column": "PHIE", "label": "A", "color": "red"}),
         ("show_page", {"page": "0"}), ("show_page", {"page": 4}), ("show_page", {"page": "nope"}), ("show_page", {"page": {}}), ("arrange", {"columns": None, "order": '["w000001"]'}), ("add_page", {"name": ""}),
         ("rename_page", {"name": "It's a \"page\""}), ("show_page", {"page": "zz"}), ("remove_page", {"page": 1}), ("remove_page", {"page": 0})])


def test_random_edits_alike(ops):
    """a few hundred edits, right and wrong ones, from fixed seeds"""
    import random

    catalog = json.loads((ROOT / "dashatlas/plots.json").read_text())["plots"]
    metas = {m["id"]: m for m in Api().invoke("datasets")}
    columns = sorted({c["name"] for m in metas.values() for c in m["columns"]})
    for seed in range(12):
        r = random.Random(seed)
        ids: list[str] = []

        def bind(roles, ds):
            cols = metas[ds]["columns"]
            out = {}
            for role in roles:
                if role["required"] or r.random() < 0.3:
                    ok = [c["name"] for c in cols if role["kind"] in ("any", c["kind"]) or role["kind"] == "numdate" and c["kind"] != "cat"]
                    pick = r.choice(ok) if ok and r.random() < 0.95 else r.choice(columns)
                    out[role["key"]] = [pick] if role["multi"] and r.random() < 0.5 else pick
            return out

        def options(defs):
            out = {}
            for o in r.sample(defs, min(len(defs), r.randint(0, 3))):
                t = o["type"]
                out[o["key"]] = (r.choice([*o.get("choices", []), "nope"]) if t == "select" else r.random() < 0.5 if t == "bool" else r.choice([0, 1, 5, 12.5, 1e6, "3", "x"]) if t == "number"
                                 else r.choice(["", "A-01", "well", "zone", "Reek", "a, b"]) if t == "text" else r.choice([[], [{"y": 0.2}], [{"x": "2030-01-01", "label": "L"}], [{"y": "p50"}], [{"y": "zz"}], {"y": 1}]))
            return out

        def step():
            wid = r.choice(ids or ["none"])
            box = {k: r.randint(-2, 30) for k in "xywh" if r.random() < 0.4}
            look = {k: v for k, v in (("frame", r.choice(["card", "flat", "none", "x"])), ("hide_title", r.random() < 0.5), ("locked", r.random() < 0.5), ("subtitle", r.choice(["", "Sm3/d"]))) if r.random() < 0.15}
            p, ds = r.choice(catalog), r.choice([*metas, "nope"] if r.random() < 0.05 else list(metas))
            second = {"dataset2": r.choice(list(metas))} if r.random() < 0.05 else {}
            return r.choice([
                lambda: ("add_widget", {"kind": "plot", "plot": p["id"], **({"dataset": ds, "bind": bind(p["roles"], ds)} if ds in metas and r.random() < 0.7 else {}), "options": options(p["options"]), **box, **look, **second}),
                lambda: ("add_widget", {"kind": "plot", "plot": p["id"], **box, **look}),
                lambda: ("add_widget", {"kind": r.choice(["kpi", "table", "crosstab", "filter"]), "dataset": ds, "bind": {r.choice(["value", "columns", "rows", "x"]): r.choice(columns)}, "options": r.choice([{}, {"agg": "distinct"}, {"agg": "mean"}, {"bars": [r.choice(columns)]}]), **box}),
                lambda: ("add_widget", {"kind": "text", "text": r.choice(["# A", "{{sum(cum_oil) | int}}", "{{mean(PHIE)}} {{nope(x)}}", "{{sum()}}", "{{count()}}"]), "dataset": ds, **box, **look}),
                lambda: ("add_section", {"title": "S", **box}), lambda: ("add_heading", {"text": "H", "subtitle": r.choice(["", "s"]), **box}),
                lambda: ("update_widget", {"id": wid, **r.choice([{"plot": p["id"]}, {"dataset": ds}, {"title": r.choice(["", "T field"])}, {"options": options(p["options"])}, {"bind": {r.choice(["x", "y", "value", "color"]): r.choice([None, *columns])}},
                                                                   {"plot": p["id"], "dataset": ds}, {"text": "{{max(PHIE)}}"}, {"dataset2": r.choice(["", *metas])}, {"where": r.choice([{}, {"well": "A-01"}, {"zz": 1}])}, {"limit": r.random() < 0.5}]), **look}),
                lambda: ("move_widget", {"id": wid, "x": r.randint(-3, 26), "y": r.randint(0, 40), **({"page": 0} if r.random() < 0.2 else {})}), lambda: ("resize_widget", {"id": wid, "w": r.randint(0, 30), "h": r.randint(0, 90)}),
                lambda: ("remove_widget", {"id": wid}), lambda: ("arrange", {"columns": r.randint(0, 6), **({"order": r.sample(ids, min(3, len(ids)))} if r.random() < 0.3 else {})}),
                lambda: ("set_page_layout", {"layout": r.choice(["free", "packed", "layered", "x"]), "fit": r.random() < 0.3}),
                lambda: ("align_widgets", {"ids": r.sample(ids, min(len(ids), r.randint(1, 3))), "how": r.choice(["left", "right", "top", "bottom", "width", "height", "size", "hspread", "x"])}),
                lambda: ("order_widget", {"id": wid, "where": r.choice(["front", "back"])}),
                lambda: ("add_page", {"name": r.choice(["Wells", "Zones"])}), lambda: ("show_page", {"page": r.choice([0, 1, "Wells"])}), lambda: ("remove_page", {"page": r.choice([0, 1, 9])}),
                lambda: ("set_filter", {"column": r.choice(columns), **r.choice([{"values": ["A-01"]}, {"min": 1}, {"max": 5}, {}])}), lambda: ("clear_filters", r.choice([{}, {"column": r.choice(columns)}])),
                lambda: ("add_calculated_column", {"dataset": ds, "name": r.choice(["c1", "c2", "1x"]), "expression": r.choice(["[PHIE] * 2", "if([PHIE] > 0.1, 'net', 'non-net')", "coalesce(zone, 'x')", "nope + 1", "cum_oil / 1e3", "('a')"])}),
                lambda: ("remove_calculated_column", {"dataset": ds, "name": "c1"}), lambda: ("set_theme", r.choice([{"palette": "jewel"}, {"palette": "basin"}, {"palette": "x"}, {"domain_colors": False}, {}])),
                lambda: ("validate", {}), lambda: ("get_dashboard", {}), lambda: ("find", {"need": r.choice(NEEDS)}),
            ])()

        doc: dict = {}
        for _ in range(5):  # ids of tiles are known after each round
            doc = ops([step() for _ in range(40)], doc)["doc"]
            ids = [w["id"] for p in doc["pages"] for w in p["widgets"]]


def test_command_lines_alike(tmp_path):
    """dashatlas canvas FILE ... and DashAtlas.Stdio canvas FILE ..., step by step on a file each"""
    batch = [{"op": "add_heading", "args": {"text": "Field review"}}, {"op": "add_widget", "args": {"kind": "kpi", "dataset": "wells", "bind": {"value": "cum_oil"}}}]
    steps = [["new", '{"name": "Review"}'], ["new"], ["add_widget", '{"kind": "nope"}'], ["batch", json.dumps(batch)], ["batch", json.dumps([*batch, {"op": "zz", "args": {}}])], ["find", "oil rate per well"], ["describe_plot", "kpi"],
             ["describe_dataset", "logs"], ["validate"], ["nope"], ["add_widget", "{bad"], ["help", "nope"], ["install"]]

    def run(kind, cmd):
        file, out = tmp_path / kind / "review.json", []
        file.parent.mkdir()
        env = {**os.environ, "DASHATLAS_HOME": str(tmp_path / kind / "home"), "DASHATLAS_TEST_IDS": "1"}
        for s in steps:
            r = subprocess.run([*cmd, "canvas", str(file), *s], capture_output=True, text=True, encoding="utf-8", env=env, timeout=60, cwd=ROOT)
            assert r.stdout.startswith("{"), (kind, s, r.stdout, r.stderr)
            out.append((r.returncode, json.loads(r.stdout)))
        return out, json.loads(file.read_text(encoding="utf-8"))

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(2) as pool:
        (a, da), (b, db) = pool.map(lambda x: run(*x), [("py", [sys.executable, "-m", "dashatlas"]), ("cs", [DOTNET, str(DLL)])])
    for s, (ca, x), (cb, y) in zip(steps, a, b):
        assert ca == cb and x["ok"] == y["ok"], (s, x, y)
        assert bool(x["ok"]) == (ca == 0), s
    assert [w["kind"] for w in da["pages"][0]["widgets"]] == [w["kind"] for w in db["pages"][0]["widgets"]] and da["name"] == db["name"] == "Review" and da["id"] == db["id"]
