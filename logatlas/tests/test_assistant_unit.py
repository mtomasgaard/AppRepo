"""Assistant units: result reduction and caps, the permission policy and tool / endpoint
coverage, chart specs -> well-formed SVG with the right number of marks, the report file, skills,
manual coverage of every view and endpoint, settings, and the scripted model's router."""

from __future__ import annotations

import base64
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

from logatlas.api.core import list_endpoints
from logatlas.assistant import charts, config as cfg, manual, policy, reports, skills
from logatlas.assistant.reduce import decode_nd, reduce_value, to_text
from logatlas.assistant.simulated import policy as sim
from logatlas.assistant.tools import CHANGE, READ, VIEW, catalogue, reachable_endpoints
from logatlas.encoding import dumps, nd

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- reducers
def test_nd_arrays_become_summaries_never_samples():
    a = np.linspace(0, 1, 5000).astype("f4")
    a[3] = np.nan
    enc = json.loads(dumps({"values": nd(a), "short": [1, 2, 3]}))
    assert np.allclose(decode_nd(enc)["values"][:3], a[:3])
    red = reduce_value(enc)
    info = red["values"]["array"]
    assert info["n"] == 5000 and info["nMissing"] == 1 and info["min"] == 0 and info["max"] == 1
    assert len(info["head"]) == 6 and red["short"] == [1, 2, 3]
    assert len(json.dumps(red)) < 400  # vs ~27 kB of base64


def test_long_lists_are_cut_with_their_length_and_floats_rounded():
    rows = [{"well": f"W{i}", "mean": 1 / 3} for i in range(100)]
    red = reduce_value({"rows": rows}, rows=10)
    assert len(red["rows"]) == 11 and red["rows"][-1] == {"_truncated": "90 more of 100"}
    assert red["rows"][0]["mean"] == 0.33333
    nums = reduce_value(list(range(50)))
    assert nums["array"]["n"] == 50  # a long plain number list is summarised too


def test_byte_cap_cuts_tables_then_text():
    big = {"rows": [{"k": "x" * 50, "i": i} for i in range(200)]}
    text, info = to_text(big, 2000, rows=40)
    assert len(text.encode()) <= 2000 and info["truncated"]
    assert json.loads(text)["rows"][-1]["_truncated"].endswith("of 200")
    text, info = to_text("y" * 5000, 1000)
    assert len(text.encode()) <= 1000 and "cut at 1000 bytes" in text and info["truncated"]


# ------------------------------------------------- policy and tool coverage
def test_every_endpoint_is_reachable_or_excluded_with_a_reason():
    reach = reachable_endpoints()
    missing = [e for e in list_endpoints() if e not in reach and not policy.is_excluded(e)]
    assert not missing, f"endpoints no tool can reach (add a tool or an EXCLUDED reason): {missing}"
    assert all(policy.is_excluded(e) for e in list_endpoints() if e.startswith("assistant_"))
    assert not any(e.startswith("assistant_") for e in reach)  # it cannot drive or approve itself


def test_no_state_changing_endpoint_is_reachable_without_approval():
    reach = reachable_endpoints()
    eps = list_endpoints()
    mutating = [e for e, m in eps.items() if m["mutates"] and not policy.is_excluded(e)]
    assert len(mutating) >= 23
    assert all(not policy.is_excluded(e) or e.startswith("_") for e, m in eps.items() if m["mutates"])
    for e in mutating + list(policy.FILE_WRITERS):
        assert e in reach, e
        assert reach[e] == {CHANGE}, f"{e} reachable by {reach[e]} tools"
        assert policy.endpoint_kind(e) == CHANGE
    for name, t in catalogue().items():
        if t.kind != CHANGE:
            assert not any(eps.get(e, {}).get("mutates") for e in t.endpoints), name
    # the generic reader refuses change endpoints at run time too
    from logatlas.assistant.tools.base import ToolContext, ToolError

    with pytest.raises(ToolError, match="api_change"):
        catalogue()["api_call"].handler(ToolContext(api=None, settings=None), {"method": "modeling_run"})
    with pytest.raises(ToolError, match="not available"):
        catalogue()["api_call"].handler(ToolContext(api=None, settings=None), {"method": "pick_path"})
    # a name that is no endpoint is refused by both generic tools, not passed on
    assert policy.endpoint_kind("no_such_endpoint") is None
    with pytest.raises(ToolError, match="not available"):
        catalogue()["api_call"].handler(ToolContext(api=None, settings=None), {"method": "no_such_endpoint"})
    with pytest.raises(ToolError, match="not a change endpoint"):
        catalogue()["api_change"].handler(ToolContext(api=None, settings=None), {"method": "no_such_endpoint"})


def test_changes_that_name_files_replace_the_project_or_remove_are_approved_one_at_a_time():
    """"Allow for this conversation" would let a model pick the next path by itself."""
    eps = list_endpoints()
    path_like = {"path", "paths", "directory", "folder", "geometry"}
    for e, m in eps.items():
        if policy.endpoint_kind(e) == CHANGE and path_like & set(m["params"]):
            assert e in policy.ASK_EVERY_TIME, f"{e} takes a path: add it to ASK_EVERY_TIME"
    assert set(policy.FILE_WRITERS) <= policy.ASK_EVERY_TIME
    assert policy.ASK_EVERY_TIME <= set(eps), "ASK_EVERY_TIME names an endpoint that does not exist"
    assert not policy.session_allowed("api_change:export_file")
    assert not policy.session_allowed("api_change:open_project")
    assert policy.session_allowed("api_change:set_exclusions") and policy.session_allowed("run_model")
    # the sentence the user approves shows the files themselves
    s = policy.change_sentence("import_data", {"paths": ["/a/x.las", "/b/y.las", "/c/1", "/c/2"], "mode": "extend"})
    assert "/a/x.las" in s and "/b/y.las" in s and "1 more" in s and "added to the open project" in s
    assert "/g/grid.roff" in policy.change_sentence("grid_load", {"geometry": "/g/grid.roff"})
    assert policy.change_sentence("grid_load", {}) == "Load the 3D grid the project declares."
    assert "/out/t.csv" in policy.change_sentence("export_csv", {"defaultName": "t.csv", "path": "/out/t.csv"})
    assert "where you choose" in policy.change_sentence("export_csv", {"defaultName": "t.csv"})
    assert "/x/p" in policy.change_sentence("open_project", {"path": "/x/p"})
    assert "/x/f" in policy.change_sentence("simready_export", {"folder": "/x/f"})
    assert "/x/d" in policy.change_sentence("modeling_export", {"directory": "/x/d", "names": ["a"]})
    assert "/x/q.roff" in policy.change_sentence("grid_property_export", {"name": "a", "path": "/x/q.roff"})


def test_tool_definitions_are_complete_and_kinds_are_known():
    names = set()
    for name, t in catalogue().items():
        assert re.fullmatch(r"[a-z_]+", name) and name not in names
        names.add(name)
        assert t.kind in (READ, VIEW, CHANGE)
        assert len(t.description) > 40, name
        assert t.parameters["type"] == "object"
        json.dumps(t.parameters)
        if t.kind == CHANGE:
            assert t.sentence is not None, f"{name}: a change needs its approval sentence"
    assert {t.name for t in catalogue().values() if t.sdk_builtin} == {"skill", "ask_user"}


def test_change_sentences_say_what_changes():
    assert policy.change_sentence("set_exclusions", {"exclusions": [{}, {}]}) == \
        "Replace the manual exclude-intervals (2 interval(s))."
    s = policy.change_sentence("modeling_run", {"name": "PHIT_m", "params": {"curve": "PHIT", "zone": "Valysar",
                                                                           "variogram": {"majorRange": 800}}})
    assert "PHIT_m" in s and "Valysar" in s and "800 m" in s
    assert set(policy.CHANGE_VERBS) >= {e for e, m in list_endpoints().items()
                                        if m["mutates"] and not policy.is_excluded(e)} | set(policy.FILE_WRITERS)
    assert policy.is_excluded("_test_set_value")  # private endpoints (test_core registers one) are not reachable
    g = policy.Grants()
    g.add("run_model")
    assert g.has("run_model") and not g.has("api_change:grid_load")
    g.clear()
    assert not g.list()


# ------------------------------------------------------------------ charts
def _svg_ok(svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg") and root.find("{http://www.w3.org/2000/svg}title") is not None
    return root


def _marks(svg: str) -> int:
    return len(re.findall(r'class="mark"', svg))


@pytest.mark.parametrize("theme", ["app", "file"])
def test_charts_render_well_formed_svg_with_one_mark_per_datum(theme):
    edges = np.linspace(0, 0.4, 11)
    svg, n = charts.render("histogram", {"edges": edges, "series": [("A", np.full(10, 0.1)), ("B", np.full(10, 0.05))],
                                         "xlabel": "PHIT"}, "h", theme=theme)
    _svg_ok(svg)
    assert n == _marks(svg) == 20
    groups = [{"label": z, "p10": 0.1, "p25": 0.15, "p50": 0.2, "p75": 0.25, "p90": 0.3, "mean": 0.2, "n": 100}
              for z in ("Valysar", "Therys", "Volon")]
    svg, n = charts.render("box", {"groups": groups, "xlabel": "zone", "ylabel": "PHIT"}, "b", theme=theme)
    _svg_ok(svg)
    assert n == _marks(svg) == 3
    svg, n = charts.render("bar", {"labels": ["800", "1700", "3000"], "series": [("STOIIP", [1.0, 1.1, 1.3])],
                                   "xlabel": "range", "ylabel": "Sm3"}, "s", theme=theme)
    assert n == _marks(svg) == 3
    pts = np.random.default_rng(1).random((3, 300))
    svg, n = charts.render("scatter", {"x": pts[0], "y": pts[1] + 0.1, "group": np.floor(pts[2] * 3), "xlabel": "x",
                                       "ylabel": "y", "groupNames": {0: "A", 1: "B", 2: "C"}}, "x", theme=theme)
    _svg_ok(svg)
    assert n == _marks(svg) == 300
    svg, n = charts.render("depth", {"x": [1600, 1605, 1610], "series": [("mean", [0.2, 0.25, None], ([0.1] * 3, [0.3] * 3))],
                                     "xlabel": "TVDSS", "ylabel": "PHIT"}, "d", theme=theme)
    assert n == 1
    svg, n = charts.render("map", {"x": [1.0, 2.0, 3.0], "y": [1.0, 3.0, 2.0], "value": [0.1, None, 0.3],
                                   "label": ["a", "b", "c"]}, "m", theme=theme)
    assert n == _marks(svg) == 3
    if theme == "app":
        assert "var(--ink" in svg and "#ffffff" not in svg
    else:
        assert "var(" not in svg


def test_chart_text_is_escaped_and_errors_are_clear():
    svg, _ = charts.render("bar", {"labels": ["<b>&"], "series": [("s", [1])], "xlabel": "", "ylabel": ""}, 'a "quote" <x>')
    _svg_ok(svg)
    with pytest.raises(charts.ChartError):
        charts.render("pie", {}, "t")
    with pytest.raises(charts.ChartError):
        charts.render("box", {"groups": [], "xlabel": "", "ylabel": ""}, "t")
    assert charts.nice_ticks(0, 0.37)[:3] == [0.0, 0.1, 0.2]


# ------------------------------------------------------------------ report
def test_report_is_self_contained_and_says_an_assistant_drafted_it(tmp_path):
    svg, _ = charts.render("bar", {"labels": ["a"], "series": [("s", [1])], "xlabel": "", "ylabel": ""}, "t", theme="file")
    html = reports.build_html("Valysar <summary>", [
        {"heading": "Porosity", "text": "First para.\n\n- one\n- two", "charts": ["c1"],
         "table": {"columns": ["zone", "mean"], "rows": [["Valysar", 0.2432]]}}],
        {"c1": {"svgFile": svg, "title": "t", "provenance": {"filter": "zones Valysar", "source": "app endpoints", "n": 6372}}},
        {"project": "Drogon", "path": "/x", "date": "2026-11-27", "filter": "zones Valysar", "version": "0.1", "backend": "Simulated"})
    p = reports.write_draft(tmp_path, "r1", "Valysar <summary>", html)
    text = p.read_text()
    assert p.suffix == ".html" and "<script" not in text and "http" not in text.replace("http://www.w3.org", "")
    assert "Drafted by an AI assistant" in text and "&lt;summary&gt;" in text and "<li>one</li>" in text
    assert "n = 6,372" in text and "0.2432" in text and "<svg" in text


# ------------------------------------------------------------------ skills
def test_skills_load_with_names_and_descriptions():
    sk = skills.load()
    want = {"data-qc-sweep", "explain-view", "compare-wells-zones", "spatial-analysis", "property-model",
            "saturation-contacts", "simulation-ready", "write-report", "custom-chart", "parameter-sensitivity",
            "method-research"}
    assert want <= set(sk)
    tool_names = set(catalogue())
    for name, s in sk.items():
        assert Path(s["path"]).parent.name == name and len(s["description"]) > 30
        for section in ("## When to use", "## Tools, in order", "## How to present"):
            assert section in s["body"], (name, section)
        used = set(re.findall(r"`([a-z_]+)`", s["body"]))
        assert used & tool_names, name  # every skill names real tools
        unknown = {u for u in used if "_" in u} - tool_names - set(list_endpoints())
        assert not unknown, (name, unknown)  # every `name_with_underscores` is a tool or an endpoint
    assert skills.read("property-model").startswith("---") and skills.read("nope") is None


# ------------------------------------------------------------------ manual
def test_manual_covers_every_view_and_endpoint():
    ids = re.findall(r"\{ id: '([a-z0-9]+)'", (ROOT / "frontend/src/views/index.ts").read_text())
    assert len(ids) == 9
    s = manual.sections()
    for v in ids:
        assert f"view:{v}" in s, f"the manual has no page for view {v}"
        assert len(s[f"view:{v}"][1]) > 150
    from logatlas.assistant.tools.view import VIEW_IDS

    assert set(VIEW_IDS) == set(ids)
    for e in list_endpoints():
        if not policy.is_excluded(e):
            assert f"api:{e}" in s, e
    for k in ("method:modeling", "method:saturation", "method:simulation-ready", "method:model-chain",
              "method:linked-views", "concept:filter", "concept:marking", "glossary", "settings", "workflows"):
        assert k in s, k
    assert "view:map" in manual.lookup(None)["text"]
    hit = manual.lookup("declustering")
    assert hit["topic"] and "declust" in hit["text"].lower()
    assert manual.lookup("view:logs")["title"] == "Log viewer"


# ---------------------------------------------------------------- settings
def test_settings_env_over_file_over_defaults_and_no_secrets_in_files(tmp_path):
    f = tmp_path / "assistant.json"
    f.write_text(json.dumps({"mode": "simulated", "model": "m1", "resultBytes": 5000, "apiKey": "sk-123",
                             "byokKeyEnv": "MY_KEY", "bogus": 1}))
    s = cfg.load(environ={"LOGATLAS_ASSISTANT_MODEL": "m2", "LOGATLAS_ASSISTANT_WEB": "1"}, file=f)
    assert s.mode == "simulated" and s.sources["mode"] == "file"
    assert s.model == "m2" and s.sources["model"] == "env" and s.web is True and s.result_bytes == 5000
    assert any("apiKey" in w and "environment variable" in w for w in s.warnings)
    assert any("bogus" in w for w in s.warnings)
    assert "sk-123" not in json.dumps(s.public())
    s2 = cfg.load(environ={"LOGATLAS_ASSISTANT": "nonsense", "LOGATLAS_ASSISTANT_RESULT_BYTES": "5"}, file=tmp_path / "x")
    assert s2.mode == cfg.DEFAULT_MODE and s2.result_bytes == 1000 and s2.warnings
    changed = cfg.apply_patch(s2, {"mode": "off", "web": True})
    assert changed == ["mode", "web"] and s2.mode == "off"
    with pytest.raises(ValueError):
        cfg.apply_patch(s2, {"byokBaseUrl": "http://elsewhere"})  # restart-only, and never from the panel


def test_token_is_read_from_the_named_variable_only(monkeypatch):
    s = cfg.Settings()
    monkeypatch.delenv("COPILOT_GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", "git0")
    monkeypatch.setenv("GITHUB_TOKEN", "ci0")
    assert s.github_token() == (None, None)  # a git / CI token is not used unless it is named
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "c0")
    assert s.github_token() == ("c0", "COPILOT_GITHUB_TOKEN")
    s.github_token_env = "GH_TOKEN"
    assert s.github_token() == ("git0", "GH_TOKEN")
    s.github_token_env = "OTHER"
    assert s.github_token() == (None, None)
    assert s.public()["githubTokenSet"] is False


def test_text_from_a_model_cannot_become_markup(tmp_path):
    """Chart titles, labels, report text and table cells come from the model (and through it from
    file headers and names in the data). The panel inserts chart SVG as markup and the report is
    HTML: every such string must arrive as text, never as an element or an attribute."""
    bad = '"><script>alert(1)</script><img src=x onerror=alert(2)>'
    data = {"labels": [bad, "b"], "series": [(bad, [1.0, 2.0]), (bad + "2", [2.0, 1.0])], "xlabel": bad, "ylabel": bad}
    for kind, d in (("bar", data), ("line", {"x": [0, 1], "series": [(bad, [1.0, 2.0], None), ("s2", [2.0, 1.0], None)],
                                             "xlabel": bad, "ylabel": bad})):
        for theme in ("app", "file"):
            svg, _ = charts.render(kind, d, bad, bad, theme=theme)
            root = ET.fromstring(svg)  # well formed
            tags = {el.tag.rsplit("}", 1)[-1] for el in root.iter()}
            assert not tags & {"script", "img", "foreignObject", "iframe", "a", "use", "image"}, tags
            assert not [k for el in root.iter() for k in el.attrib if k.lower().startswith("on")]
            assert "<script" not in svg and "<img" not in svg
    html_text = reports.build_html(bad, [{"heading": bad, "text": bad + "\n\n- " + bad,
                                          "table": {"columns": [bad], "rows": [[bad]], "caption": bad}}],
                                   {}, {"project": bad, "path": bad, "date": bad, "filter": bad, "backend": bad,
                                        "version": bad})
    assert "<script" not in html_text and "<img" not in html_text and html_text.count("&lt;script&gt;") >= 6
    # a zone colour from a project file goes into an attribute: only a plain colour passes
    assert charts.safe_color("#1f77b4") == "#1f77b4" and charts.safe_color("steelblue") == "steelblue"
    assert charts.safe_color("rgb(10, 20, 30)") == "rgb(10, 20, 30)"
    assert charts.safe_color('red" onload="alert(1)') is None and charts.safe_color("url(#x)") is None
    assert charts.safe_color(None) is None


def test_model_listing_keeps_what_choosing_a_model_needs():
    from types import SimpleNamespace as NS

    from logatlas.assistant.backends.copilot_sdk import model_row  # imports no SDK

    m = NS(id="m-1", name="Model One", billing=NS(multiplier=0.33), policy=NS(state=NS(value="enabled")),
           capabilities=NS(supports=NS(tool_calls=True, vision=False, reasoning_effort=None),
                           limits=NS(max_context_window_tokens=128000, max_prompt_tokens=100000, max_output_tokens=16000)))
    assert model_row(m) == {"id": "m-1", "name": "Model One", "toolCalls": True, "vision": False, "reasoningEffort": None,
                            "contextWindow": 128000, "maxPrompt": 100000, "maxOutput": 16000, "multiplier": 0.33,
                            "policy": "enabled"}
    bare = model_row(NS(id="m-2"))  # a listing without the details still lists
    assert bare["id"] == bare["name"] == "m-2" and bare["toolCalls"] is None and bare["policy"] is None


# ------------------------------------------------------- the scripted model
def test_router_and_parse_are_deterministic():
    assert sim.route("#report anything") == "report"
    assert sim.route("What is the average porosity in Valysar?") == "data"
    assert sim.route("Plot a histogram of PHIT") == "chart"
    assert sim.route("How do I build a porosity model?") == "howto"
    assert sim.route("Run porosity modelling for Valysar") == "chain"
    assert sim.route("Load the 3D grid") == "grid"
    assert sim.route("What is the weather?") == "unknown"
    msgs = [{"role": "system", "content": "s"},
            {"role": "user", "content": "<current_datetime>x</current_datetime>\n\n<app_context>\nview: map\n</app_context>\n\nhi there"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "function": {"name": "app_state", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "content": "{\"a\": 1}"},
            {"role": "user", "content": "<skill-context name=\"x\">body</skill-context>"}]
    h = sim.parse(msgs)
    assert h.text == "hi there" and h.context == {"view": "map"} and h.steps[0].data == {"a": 1} and h.extra
    assert sim.next_step(msgs) == sim.next_step(msgs)
    step = sim.next_step([{"role": "user", "content": "What is the average porosity?"}])
    assert step == {"tool_calls": [{"name": "app_state", "arguments": {}}]}
    assert sim.next_step([{"role": "user", "content": "weather?"}])["content"].endswith("(scripted)")


def test_assistant_is_off_by_default_and_one_setting_turns_it_on(tmp_path):
    """Switched off at the user's request (2026-12-18); config.DEFAULT_MODE, LOGATLAS_ASSISTANT or
    the file's "mode" brings it back (docs/assistant.md, "Off by default")."""
    assert cfg.DEFAULT_MODE == "off"
    assert cfg.load(environ={}, file=tmp_path / "none.json").mode == "off"
    assert cfg.load(environ={"LOGATLAS_ASSISTANT": "auto"}, file=tmp_path / "none.json").mode == "auto"
    f = tmp_path / "assistant.json"
    f.write_text(json.dumps({"mode": "simulated"}))
    assert cfg.load(environ={}, file=f).mode == "simulated"
