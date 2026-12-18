"""The assistant service with the in-process simulated backend (the scripted stand-in for a
model, NO language model): every scripted scenario through ``Api.call`` like the panel, approvals
allowed / denied / for the conversation / timed out, questions, cancel, reset, what a change
refreshes, the panel's poll never blocked by a running change, the stdio bridge, and the app
without the assistant (no SDK / pydantic / httpx import, no thread)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from helpers_assistant import (CTX, call, final_text, make_api, of, run_turn, sample_copy, settings,
                               tools_called)

pytest.importorskip("xtgeo")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def drogon_dir(tmp_path_factory):
    return sample_copy(tmp_path_factory.mktemp("assistant"))


@pytest.fixture()
def sim(drogon_dir, tmp_path):
    api, svc = make_api(drogon_dir, settings(tmp_path, mode="simulated"))
    yield api, svc
    svc.shutdown()


def test_status_says_simulated_everywhere(sim):
    api, svc = sim
    st = call(api, "assistant_status")
    assert st["backend"] == "simulated" and st["label"] == "Simulated - no language model" and st["state"] == "idle"
    assert st["loopStarted"] is False  # no thread before the first message
    ev = run_turn(api, "What is the average porosity in Valysar?")
    assert all(e["label"] == "Simulated - no language model" for e in of(ev, "status"))
    assert final_text(ev).endswith("(scripted)")
    assert call(api, "assistant_models")["models"][0]["id"] == "scripted"


def test_data_question_numbers_come_from_the_app(sim):
    api, _ = sim
    ev = run_turn(api, "What is the average porosity in Valysar?")
    assert tools_called(ev) == ["app_state", "curve_statistics"]
    stats = call(api, "statistics", curves=["PHIT"], filter={"zones": ["Valysar"]}, groupBy="zone")
    mean = stats["groups"][0]["stats"]["PHIT"]["mean"]
    assert f"{mean:.3g}" in final_text(ev) and "6,372" in final_text(ev) and "Filter: zones Valysar" in final_text(ev)
    sent = of(ev, "tool_end")[1]["sent"]
    assert json.loads(sent)["rows"][0]["n"] == 6372  # exactly what the model saw is in the log
    start = of(ev, "turn_start")[0]
    assert "<app_context>" in start["context"] and "view: statistics" in start["context"]


def test_howto_through_a_skill_and_the_manual(sim):
    api, svc = sim
    ev = run_turn(api, "How do I build a porosity model?")
    assert tools_called(ev) == ["skill", "app_guide"]
    assert "model_status" in final_text(ev) and "run_model" in final_text(ev)
    # the skill's text reached the "model" as the runtime injects it
    msgs = svc.backend.messages
    assert any(m["role"] == "user" and (m.get("content") or "").startswith('<skill-context name="property-model">') for m in msgs)


def test_view_actions_are_events_and_change_nothing(sim):
    api, _ = sim
    gen = api.generation
    ev = run_turn(api, "Show me the Valysar on the map")
    acts = [e["action"] for e in of(ev, "ui_action")]
    assert acts == [{"kind": "navigate", "view": "map"}, {"kind": "set_filter", "patch": {"zones": ["Valysar"]}}]
    assert all(e["undoable"] and e["previous"]["view"] == "statistics" for e in of(ev, "ui_action"))
    assert not of(ev, "approval_request") and api.generation == gen


def test_chart_and_report(sim, tmp_path):
    api, svc = sim
    ev = run_turn(api, "Plot a histogram of PHIT by zone")
    ch = of(ev, "chart")[0]
    assert ch["marks"] == 90 and ch["svg"].startswith("<svg") and ch["provenance"]["n"] == 11342
    assert call(api, "assistant_chart", chartId=ch["chartId"], theme="file")["svg"].count('class="mark"') == 90
    ev = run_turn(api, "Write a report on porosity in Valysar")
    rep = of(ev, "report")[0]
    p = Path(rep["path"])
    assert p.is_file() and p.parent == tmp_path / "reports"
    html = call(api, "assistant_report", reportId=rep["reportId"])["html"]
    assert "Drafted by an AI assistant" in html and "<svg" in html and "zones Valysar" in html
    saved = call(api, "assistant_report_save", reportId=rep["reportId"], path=str(tmp_path / "out" / "mine"))
    assert saved["saved"] and Path(saved["path"]).read_text() == html and saved["path"].endswith("mine.html")
    assert not of(ev, "approval_request")  # drafting asks nothing; saving is the user's click


def test_chain_change_with_approval_and_volumes_read_back(sim):
    api, svc = sim
    gen = api.generation
    ev = run_turn(api, "Run porosity modelling for Valysar with range 800 m", decision="once")
    asks = of(ev, "approval_request")
    assert [a["tool"] for a in asks] == ["api_change", "run_model"]
    assert asks[0]["sentence"] == "Load the 3D grid the project declares."
    assert "Valysar" in asks[1]["sentence"] and "major range 800 m (proposal 1,700 m)" in asks[1]["sentence"]
    assert tools_called(ev) == ["app_state", "api_change", "app_state", "run_model", "volumes_summary"]
    refresh = of(ev, "refresh")
    assert [r["method"] for r in refresh] == ["grid_load", "run_model"]
    assert "grid" in refresh[0]["scopes"] and "workflow" in refresh[1]["scopes"] and refresh[1]["changedGeneration"]
    assert api.generation > gen and "PHIT_model" in api.project.grid.props
    vol = call(api, "simready_volumetrics", porosity="PHIT_model", groupBy=["zone"])
    pv = next(r for r in vol["rows"] if r["keys"]["zone"] == "Valysar")["pv"]
    assert f"{pv:,.0f}"[:6] in final_text(ev)
    st = call(api, "workflow_status")
    node = next(n for n in st["nodes"] if "PHIT_model" in n["outputs"])
    assert node["calls"][0]["params"]["params"]["variogram"]["majorRange"] == 800


def test_denied_change_changes_nothing_and_is_not_retried(sim):
    api, _ = sim
    gen = api.generation
    ev = run_turn(api, "Run porosity modelling for Valysar", decision="deny")
    assert [e["decision"] for e in of(ev, "approval_result")] == ["deny"]
    assert of(ev, "tool_end")[-1]["status"] == "denied" and "nothing was changed" in of(ev, "tool_end")[-1]["sent"]
    assert api.project.grid is None and api.generation == gen
    assert "nothing" in final_text(ev).lower() and len(of(ev, "approval_request")) == 1


def test_allow_for_the_conversation_and_timeout(sim):
    api, svc = sim
    # a change that reads files from a path is approved one call at a time: the card offers no
    # "for this conversation", and that answer is taken as "once"
    ev = run_turn(api, "Load the 3D grid", decision="session")
    assert of(ev, "approval_request")[0]["sessionAllowed"] is False
    assert of(ev, "approval_result")[0]["decision"] == "once" and svc.grants.list() == []
    assert api.project.grid is not None
    # a model run may be allowed for the rest of the conversation (sensitivity runs)
    ev = run_turn(api, "Run porosity modelling for Valysar with range 900 m", decision="session")
    assert [a["sessionAllowed"] for a in of(ev, "approval_request")] == [True]
    assert of(ev, "approval_result")[0]["decision"] == "session" and svc.grants.list() == ["run_model"]
    ev = run_turn(api, "Run porosity modelling for Valysar with range 700 m", decision=None)  # granted: no question
    assert not of(ev, "approval_request") and "run_model" in tools_called(ev)
    assert all(e["status"] == "ok" for e in of(ev, "tool_end"))
    call(api, "assistant_reset")
    assert svc.grants.list() == []
    call(api, "grid_unload")
    svc.settings.approval_timeout = 0.4
    ev = run_turn(api, "Load the 3D grid", decision=None)  # nobody answers
    assert of(ev, "approval_result")[0]["decision"] == "timeout" and api.project.grid is None
    assert "declined" in final_text(ev) or "nothing" in final_text(ev)


def test_an_approval_covers_one_call_with_exactly_those_arguments(sim):
    """Call ids come from the model's service and may repeat (some endpoints number them from
    zero in every answer). An approval must never carry over to another call: it holds for the
    same id AND the same tool and arguments, is used once, and is forgotten when the turn ends."""
    api, svc = sim
    turn = {"id": "t-test", "ui": {}, "cancelled": False}

    def requests() -> int:
        return len(of(svc.log.since(0, 0)[0], "approval_request"))

    def play(coro, decision):
        """Run a service coroutine on its loop, answering any approval it raises."""
        fut = svc._loop.submit(coro)
        t0 = time.time()
        while not fut.done() and time.time() - t0 < 20:
            for pid in list(svc.pending):
                svc.respond(pid, decision=decision)
            time.sleep(0.01)
        return fut.result(timeout=20)

    a = {"method": "set_position_uncertainty", "params": {"inclinationDeg": 0.5}}
    b = {"method": "set_position_uncertainty", "params": {"inclinationDeg": 9.0}}
    gen = api.generation
    # the runtime asks for permission, then runs the tool under the same call id: one question
    assert play(svc.authorize(turn, "api_change", a, "call_0"), "once") == "once" and requests() == 1
    assert play(svc.authorize(turn, "api_change", a, "call_0"), "deny") == "once" and requests() == 1
    # the same id with other arguments is another change: the user is asked again
    assert play(svc.authorize(turn, "api_change", b, "call_0"), "deny") == "deny" and requests() == 2
    # ... and with another tool
    assert play(svc.authorize(turn, "update_model", {}, "call_0"), "deny") == "deny" and requests() == 3
    # running the call uses its decision up: the id cannot run a second change on it
    status, text = play(svc.execute_tool(turn, "update_model", {}, "call_0"), "deny")
    assert status == "denied" and requests() == 3 and "call_0" not in svc._decisions
    assert play(svc.authorize(turn, "update_model", {}, "call_0"), "deny") == "deny" and requests() == 4
    assert api.generation == gen  # nothing ran
    # a finished turn leaves no decision behind
    run_turn(api, "What is the average porosity in Valysar?")
    assert svc._decisions == {} and svc._started == set()


def test_question_card_and_tool_error_and_unknown(sim):
    api, _ = sim
    call(api, "grid_load")
    ev = run_turn(api, "#ask Model porosity", answer="Volon")
    q = of(ev, "question")[0]
    assert q["choices"] == ["Valysar", "Therys", "Volon"] and of(ev, "question_answer")[0]["answer"] == "Volon"
    assert of(ev, "approval_request")[0]["args"]["zone"] == "Volon"
    ev = run_turn(api, "Statistics of curve NOPE")
    end = [e for e in of(ev, "tool_end") if e["tool"] == "curve_statistics"][0]
    assert end["status"] == "error" and "Unknown curve" in end["sent"] and "NOPE" in final_text(ev)
    ev = run_turn(api, "What is the weather like?")
    assert not of(ev, "tool_start") and "outside what I can answer" in final_text(ev)


def test_qc_sweep_and_explain_view(sim):
    api, _ = sim
    ev = run_turn(api, "QC my data")
    assert tools_called(ev)[0] == "skill" and "data_summary" in tools_called(ev)
    assert "55_33-A-4" in final_text(ev)  # the horizontal producer dominates the along-hole weight
    ev = run_turn(api, "Explain this view", context={**CTX, "view": "spatial"})
    assert [e["args"] for e in of(ev, "tool_start")][1] == {"topic": "view:spatial"}
    assert "variogram" in final_text(ev).lower()


def test_cancel_and_reset(sim):
    api, svc = sim
    holder = {}

    def on_event(e):
        if e["type"] == "approval_request":
            holder["cancel"] = call(api, "assistant_cancel")

    ev = run_turn(api, "Load the 3D grid", decision=None, on_event=on_event)
    assert holder["cancel"]["cancelled"] and of(ev, "turn_end")[0]["status"] == "cancelled"
    assert of(ev, "approval_result")[0]["decision"] == "cancelled" and api.project.grid is None
    with pytest.raises(AssertionError):
        call(api, "assistant_respond", id=of(ev, "approval_request")[0]["approvalId"], decision="once")
    call(api, "assistant_reset")
    r = call(api, "assistant_poll", after=0)
    assert [e["type"] for e in r["events"]] == ["status"] and not svc.charts and svc.backend.messages[0]["role"] == "system"
    assert len(svc.backend.messages) == 1


def test_poll_and_other_reads_are_not_blocked_by_a_running_change(sim):
    """While the assistant's grid_load holds the project write lock, the panel's poll answers at
    once (lock-free), and the change went through Api.call (the write lock was really held)."""
    api, svc = sim
    durations, overlap = [], []
    stop = threading.Event()

    def poller():
        while not stop.is_set():
            t = time.perf_counter()
            json.loads(api.call("assistant_poll", json.dumps({"after": 10**9})))
            durations.append(time.perf_counter() - t)
            overlap.append(api._state_lock._writer)
            time.sleep(0.005)

    th = threading.Thread(target=poller, daemon=True)
    th.start()
    try:
        run_turn(api, "Load the 3D grid", decision="once")
    finally:
        stop.set()
        th.join()
    assert any(overlap), "no poll happened while the change held the write lock"
    assert max(d for d, w in zip(durations, overlap) if w) < 0.25, max(durations)
    assert api.project.grid is not None


def test_send_while_busy_and_off_mode(sim, drogon_dir, tmp_path, monkeypatch):
    for var in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    api, svc = sim
    holder = {}

    def on_event(e):
        if e["type"] == "approval_request":
            env = json.loads(api.call("assistant_send", json.dumps({"text": "again"})))
            holder["busy"] = env
            call(api, "assistant_respond", id=e["approvalId"], decision="deny")

    run_turn(api, "Load the 3D grid", decision=None, on_event=on_event)
    assert not holder["busy"]["ok"] and "still answering" in holder["busy"]["error"]["message"]
    api2, svc2 = make_api(None, settings(tmp_path, mode="off"))
    st = call(api2, "assistant_status")
    assert st["state"] == "off" and st["backend"] is None
    env = json.loads(api2.call("assistant_send", json.dumps({"text": "hi"})))
    assert not env["ok"] and "not available" in env["error"]["message"]
    s3 = settings(tmp_path, mode="auto")  # no authentication configured: unavailable, says what is missing
    api3, svc3 = make_api(None, s3)
    st = call(api3, "assistant_status")
    if st["sdkVersion"]:
        assert st["state"] == "unavailable" and any("authentication" in m for m in st["missing"])
    patched = call(api3, "assistant_settings", patch={"mode": "simulated"})
    assert patched["status"]["backend"] == "simulated"


TOOL_ARGS = {
    "app_guide": {"topic": "concept:filter"}, "skill": {"skill": "custom-chart"}, "app_state": {},
    "data_summary": {"zones": ["Valysar"]}, "curve_statistics": {"curves": ["PHIT", "KLOGH"], "groupBy": "FACIES"},
    "well_info": {"well": "55_33-A-4"}, "zone_table": {"curves": ["PHIT"]},
    "compare": {"curve": "PHIT", "by": "zone", "items": ["Valysar", "Volon"]},
    "variogram_summary": {"curve": "PHIT", "zone": "Valysar", "direction": "horizontal"},
    "model_status": {}, "volumes_summary": {}, "api_search": {"query": "variogram"},
    "api_describe": {"method": "declustering"}, "api_call": {"method": "declustering", "params": {"curve": "PHIT", "zone": "Valysar"}},
    "navigate": {"view": "spatial"}, "set_filter": {"maxInclination": 60, "weighting": "tvd"},
    "set_marking": {"range": {"curve": "PHIT", "min": 0.25}}, "view_state": {"view": "logs", "patch": {"well": "55_33-1"}},
    "dock": {"panels": ["dist", "xplot"], "x": "PHIT", "y": "KLOGH"}, "highlight_well": {"well": "55_33-A-4"},
    "show_chart": {"spec": {"kind": "scatter", "x": "PHIT", "y": "KLOGH"}},
    "create_report": {"title": "t", "sections": [{"heading": "h", "text": "x"}]},
    "run_model": {"curve": "PHIT", "zone": "Volon", "name": "PHIT_v"}, "update_model": {},
    "api_change": {"method": "set_position_uncertainty", "params": {"inclinationDeg": 1.5}},
}


def test_every_tool_runs_on_drogon(sim):
    """Each catalogue tool once, through the service (policy, handler, reduction, events)."""
    import asyncio

    from logatlas.assistant.tools import catalogue

    api, svc = sim
    assert set(TOOL_ARGS) == set(catalogue()) - {"ask_user"}
    call(api, "grid_load")
    for spec in catalogue().values():
        if spec.kind == "change":
            svc.grants.add(spec.key_for(TOOL_ARGS[spec.name]))
    turn = {"id": "tx", "ui": CTX, "cancelled": False}
    out = {}
    for name, args in TOOL_ARGS.items():
        fut = asyncio.run_coroutine_threadsafe(svc.execute_tool(turn, name, args, f"c-{name}"), svc._loop.ensure())
        status, text = fut.result(timeout=120)
        out[name] = (status, text)
        assert status == "ok", (name, text)
        assert len(text.encode()) <= svc.settings.result_bytes, name
    assert json.loads(out["variogram_summary"][1])["model"]["range"] > 0
    assert json.loads(out["compare"][1])["rows"][1]["meanMinusFirst"] < 0
    assert "55_33-A-4" in out["well_info"][1] and "horizontal" in out["well_info"][1]
    assert "PHIT_v" in api.project.grid.props
    assert json.loads(out["api_search"][1])["matches"][0]["method"].startswith("variogram")
    kinds = [e["action"]["kind"] for e in svc.log.all() if e["type"] == "ui_action"]
    assert kinds == ["navigate", "set_filter", "set_marking", "view_state", "dock", "highlight_well"]
    assert any(e["type"] == "refresh" and e["method"] == "set_position_uncertainty" for e in svc.log.all())


def test_statistics_rank_all_groups_before_a_table_is_cut(sim):
    """On a field with hundreds of wells a per-well table reaches the model cut after a few dozen
    rows (docs/assistant-results/tool-sizes-L.md: 40 of 504). "Which wells are highest" must
    not be answered from the first 40 by name: sortBy + top rank every group first."""
    from logatlas.assistant.tools import catalogue
    from logatlas.assistant.tools.base import ToolContext, ToolError

    api, svc = sim
    ctx = ToolContext(api=api, settings=svc.settings, ui={"filter": {}})
    tool = catalogue()["curve_statistics"].handler
    every = tool(ctx, {"curves": ["PHIT"], "groupBy": "well"}).result
    means = {r["group"]: r["mean"] for r in every["rows"][:-1]}
    assert every["groups"] == {"total": 9, "shown": 9, "order": "as in the project"} and len(means) == 9
    top = tool(ctx, {"curves": ["PHIT"], "groupBy": "well", "sortBy": "mean", "top": 3}).result
    assert top["groups"] == {"total": 9, "shown": 3, "order": "mean of PHIT, highest first"}
    best = sorted(means, key=means.get, reverse=True)[:3]
    assert [r["group"] for r in top["rows"][:3]] == best and len(top["rows"]) == 4  # + the overall row
    assert top["rows"][-1] == every["rows"][-1]
    low = tool(ctx, {"curves": ["PHIT"], "groupBy": "well", "sortBy": "mean", "ascending": True, "top": 1}).result
    assert low["rows"][0]["group"] == min(means, key=means.get)
    with pytest.raises(ToolError, match="sortBy is one of"):
        tool(ctx, {"curves": ["PHIT"], "groupBy": "well", "sortBy": "best"})


def test_tools_catalogue_endpoint_and_system_message(sim):
    api, _ = sim
    cat = call(api, "assistant_tools")
    kinds = {t["name"]: t["kind"] for t in cat["tools"]}
    assert kinds["run_model"] == "change" and kinds["navigate"] == "view" and kinds["app_state"] == "read"
    assert len(cat["skills"]) >= 11
    text = call(api, "assistant_system")["text"]
    assert "Never invent a number" in text and "view:map" in text


def test_through_the_stdio_bridge(drogon_dir, tmp_path):
    env = {**os.environ, "LOGATLAS_ASSISTANT": "simulated", "LOGATLAS_ASSISTANT_REPORTS": str(tmp_path / "r"),
           "LOGATLAS_ASSISTANT_CONFIG": str(tmp_path / "none.json"), "PYTHONPATH": str(ROOT)}
    p = subprocess.Popen([sys.executable, "-m", "logatlas", "--stdio"], cwd=ROOT, env=env, text=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = 0

    def rpc(method, **params):
        nonlocal n
        n += 1
        p.stdin.write(json.dumps({"id": n, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        while True:
            r = json.loads(p.stdout.readline())
            if r["id"] == n:
                return r

    try:
        assert rpc("open_project", path=str(drogon_dir))["ok"]
        assert rpc("assistant_send", text="What is the average porosity in Valysar?", context=CTX)["ok"]
        seq, types = 0, []
        t0 = time.time()
        while "turn_end" not in types and time.time() - t0 < 60:
            r = rpc("assistant_poll", after=seq, waitMs=300)["result"]
            for e in r["events"]:
                seq = e["seq"]
                types.append(e["type"])
        assert "turn_end" in types and types.count("tool_end") == 2 and "message" in types, types
        assert rpc("assistant_status")["result"]["backend"] == "simulated"
    finally:
        p.stdin.close()
        p.wait(timeout=30)


def test_app_start_imports_no_sdk_and_starts_no_thread():
    code = (
        "import sys, json, threading\n"
        "from logatlas.api.core import Api, list_endpoints\n"
        "import logatlas.app, logatlas.bridge_stdio, logatlas.desktop\n"
        "list_endpoints()\n"
        "a = Api(); a.call('app_info'); st = json.loads(a.call('assistant_status'))['result']\n"
        "mods = [m for m in ('copilot', 'pydantic', 'httpx') if m in sys.modules]\n"
        "threads = [t.name for t in threading.enumerate() if 'assistant' in t.name]\n"
        "print(json.dumps({'mods': mods, 'threads': threads, 'state': st['state']}))\n"
    )
    for mode in ("off", "auto"):
        env = {**os.environ, "LOGATLAS_ASSISTANT": mode, "PYTHONPATH": str(ROOT)}
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr
        r = json.loads(out.stdout.strip().splitlines()[-1])
        assert r["mods"] == [] and r["threads"] == [], (mode, r)
        if mode == "off":
            assert r["state"] == "off"
