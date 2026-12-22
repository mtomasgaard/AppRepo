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
