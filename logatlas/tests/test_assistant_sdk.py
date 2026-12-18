"""The REAL GitHub Copilot SDK and the REAL native runtime, end to end, with the scripted stand-in
for a language model as the runtime's model (a BYOK provider pointing at
``logatlas.assistant.simulated.server`` on 127.0.0.1). Only the model's choices are simulated:
the request the runtime builds, its tool calls into our handlers, permission requests, the
user-input request, skills, streaming, cancel, errors and the process lifecycle are the real thing.

Skipped (reason in the test header) when the SDK or its runtime is not installed; never downloads.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

import pytest

from helpers_assistant import call, final_text, make_api, of, run_turn, sample_copy, settings, tools_called

pytestmark = pytest.mark.needs_copilot_runtime
pytest.importorskip("xtgeo")

MODEL = "scripted-stand-in"


@pytest.fixture(scope="module", autouse=True)
def local_no_proxy():
    old = {k: os.environ.get(k) for k in ("NO_PROXY", "no_proxy", "LOGATLAS_TEST_MODEL_KEY")}
    for k in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(k, "")
        os.environ[k] = ",".join(x for x in (cur, "127.0.0.1", "localhost") if x)
    os.environ["LOGATLAS_TEST_MODEL_KEY"] = "not-a-secret"
    yield
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(scope="module")
def model():
    from logatlas.assistant.simulated import server

    srv = server.start()
    yield srv
    srv.shutdown()


@pytest.fixture(scope="module")
def drogon_dir(tmp_path_factory):
    return sample_copy(tmp_path_factory.mktemp("assistant-sdk"))


def sdk_settings(tmp_path, base_url, **over):
    return settings(tmp_path, mode="copilot", provider="byok", byok_type="openai", byok_base_url=base_url,
                    model=MODEL, byok_key_env="LOGATLAS_TEST_MODEL_KEY", runtime_home=str(tmp_path / "home"),
                    **over)


@pytest.fixture()
def sdk(drogon_dir, tmp_path, model):
    api, svc = make_api(drogon_dir, sdk_settings(tmp_path, model.base_url))
    model.requests.clear()
    yield api, svc, model
    svc.shutdown()


def runtime_children() -> list[str]:
    """copilot-runtime processes that are children of this test process."""
    try:
        import psutil  # optional; used where pgrep is missing (Windows)

        out = []
        for p in psutil.Process().children(recursive=True):
            try:
                cmd = " ".join(p.cmdline())
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if "copilot-runtime" in cmd:
                out.append(cmd)
        return out
    except ImportError:
        pass
    out = subprocess.run(["pgrep", "-P", str(os.getpid()), "-fa", "copilot-runtime"], capture_output=True, text=True)
    return [ln for ln in out.stdout.splitlines() if ln.strip()]


def test_the_runtime_sends_the_model_our_system_message_and_tools_only(sdk):
    from logatlas.assistant.prompt import system_message
    from logatlas.assistant.tools import catalogue

    api, svc, srv = sdk
    ev = run_turn(api, "What is the average porosity in Valysar?")
    assert tools_called(ev) == ["app_state", "curve_statistics"]
    assert of(ev, "turn_end")[0]["status"] == "done" and not of(ev, "error")
    first = srv.chat_requests()[0]
    assert first["model"] == MODEL and first["stream"] is True
    assert first["messages"][0] == {"role": "system", "content": system_message()}
    assert [m["role"] for m in first["messages"]] == ["system", "user"]
    user = first["messages"][1]["content"]
    assert user.startswith("<current_datetime>") and "<app_context>\nview: statistics" in user
    assert user.endswith("What is the average porosity in Valysar?")
    ours = {n for n, t in catalogue().items() if not t.sdk_builtin}
    offered = {t["function"]["name"] for t in first["tools"]}
    assert offered == ours | {"skill", "ask_user"}, offered ^ (ours | {"skill", "ask_user"})
    assert not offered & {"bash", "shell", "view", "edit", "create", "web_fetch", "web_search", "grep", "glob"}
    # the tool result the runtime passed back is exactly what our log says was sent
    third = srv.chat_requests()[2]
    tool_msgs = [m for m in third["messages"] if m["role"] == "tool"]
    assert [m["content"] for m in tool_msgs] == [e["sent"] for e in of(ev, "tool_end")]
    # streaming: deltas add up to the final message
    deltas = "".join(e["text"] for e in of(ev, "message_delta"))
    assert len(of(ev, "message_delta")) > 3 and deltas.strip() == final_text(ev).strip()
    assert "6,372" in final_text(ev)
    assert svc.status()["backend"] == "copilot" and "Company model endpoint" in svc.status()["label"]


def test_change_asks_through_the_runtime_permission_request_approved_and_denied(sdk):
    api, svc, srv = sdk
    call(api, "grid_load")
    ev = run_turn(api, "Run porosity modelling for Valysar with range 800 m", decision="once")
    asks = of(ev, "approval_request")
    assert len(asks) == 1 and asks[0]["tool"] == "run_model" and asks[0]["callId"].startswith("call_")
    assert "800 m" in asks[0]["sentence"] and "PHIT_model" in api.project.grid.props
    assert [r["method"] for r in of(ev, "refresh")] == ["run_model"]
    assert "Pore volume in Valysar" in final_text(ev)
    gen = api.generation
    srv.requests.clear()
    ev = run_turn(api, "Run porosity modelling for Valysar with range 3000 m", decision="deny")
    assert of(ev, "approval_result")[0]["decision"] == "deny" and api.generation == gen
    assert of(ev, "tool_end")[-1]["status"] == "denied"
    after = srv.chat_requests()[-1]["messages"]
    denial = [m for m in after if m["role"] == "tool"][-1]["content"]
    assert "declined" in denial.lower() or "denied" in denial.lower() or "rejected" in denial.lower(), denial
    assert "nothing was changed" in final_text(ev)
    node = next(n for n in call(api, "workflow_status")["nodes"] if "PHIT_model" in n["outputs"])
    assert node["calls"][0]["params"]["params"]["variogram"]["majorRange"] == 800  # unchanged by the denial


def test_user_input_question_through_the_runtime(sdk):
    api, svc, srv = sdk
    call(api, "grid_load")
    ev = run_turn(api, "#ask Model porosity", answer="Therys")
    q = of(ev, "question")
    assert len(q) == 1 and q[0]["choices"] == ["Valysar", "Therys", "Volon"]
    assert [e for e in of(ev, "tool_end") if e["tool"] == "ask_user"][0]["status"] == "ok"
    assert of(ev, "approval_request")[0]["args"]["zone"] == "Therys"
    assert "Therys" in final_text(ev)


def test_skills_load_through_the_runtime(sdk):
    from logatlas.assistant import skills

    api, svc, srv = sdk
    ev = run_turn(api, "How do I build a porosity model?")
    assert tools_called(ev) == ["skill", "app_guide"]
    first = srv.chat_requests()[0]
    desc = next(t for t in first["tools"] if t["function"]["name"] == "skill")["function"]["description"]
    for name in skills.load():
        assert f"<name>{name}</name>" in desc, name
    later = srv.chat_requests()[1]["messages"]
    ctx = [m for m in later if m["role"] == "user" and m["content"].startswith('<skill-context name="property-model">')]
    assert ctx and "## Tools, in order" in ctx[0]["content"]
    assert "run_model" in final_text(ev)


def test_cancel_mid_turn_then_continue(sdk):
    from logatlas.assistant.simulated.server import SLOW_SECONDS

    api, svc, srv = sdk
    t0 = time.time()
    cancelled = {}

    def on_event(e):
        if e["type"] == "turn_start":
            time.sleep(1.0)
            cancelled["r"] = call(api, "assistant_cancel")

    ev = run_turn(api, "#slow What is the average porosity in Valysar?", on_event=on_event)
    assert cancelled["r"]["cancelled"] and of(ev, "turn_end")[0]["status"] == "cancelled"
    assert time.time() - t0 < SLOW_SECONDS + 12
    ev = run_turn(api, "What is the average porosity in Valysar?")
    assert of(ev, "turn_end")[0]["status"] == "done" and "6,372" in final_text(ev)


def test_two_turns_share_one_session(sdk):
    api, svc, srv = sdk
    run_turn(api, "What is the average porosity in Valysar?")
    sid = svc.backend.session.session_id
    srv.requests.clear()
    ev = run_turn(api, "Plot a histogram of PHIT by zone")
    assert svc.backend.session.session_id == sid and of(ev, "chart")[0]["marks"] == 90
    msgs = srv.chat_requests()[0]["messages"]
    users = [m["content"] for m in msgs if m["role"] == "user"]
    assert users[0].endswith("average porosity in Valysar?") and users[-1].endswith("by zone")


def test_token_use_and_context_size_reach_the_event_log(sdk):
    """What a question costs is measured, not guessed: the runtime's per-call usage and its
    context-window figures are forwarded as 'usage' / 'context' events (docs/assistant.md,
    decisions D5 and D6 are taken from these numbers)."""
    api, svc, srv = sdk
    ev = run_turn(api, "What is the average porosity in Valysar?")
    usage = of(ev, "usage")
    assert len(usage) == len(srv.chat_requests()) >= 3  # one per call to the model
    assert all(u["model"] == MODEL and u["inputTokens"] > 0 and u["outputTokens"] > 0 for u in usage)
    assert usage[-1]["inputTokens"] > usage[0]["inputTokens"]  # the tool results came back in
    ctx = of(ev, "context")
    print("usage:", [(u["inputTokens"], u["outputTokens"], u["ms"]) for u in usage])
    print("context:", [(c["tokens"], c["limit"], c["systemTokens"], c["toolDefinitionsTokens"]) for c in ctx])
    assert ctx and all(c["limit"] and c["tokens"] is not None for c in ctx)


def test_model_endpoint_down_is_an_error_not_a_hang(drogon_dir, tmp_path):
    from logatlas.assistant.simulated import server

    dead = server.start()
    url = dead.base_url
    dead.shutdown()
    dead.server_close()
    api, svc = make_api(drogon_dir, sdk_settings(tmp_path, url, turn_timeout=120.0))
    try:
        t0 = time.time()
        ev = run_turn(api, "What is the average porosity in Valysar?", timeout=180)
        dt = time.time() - t0
        errs = of(ev, "error")
        assert errs and of(ev, "turn_end")[0]["status"] in ("done", "error", "timeout"), [e["type"] for e in ev]
        assert not of(ev, "tool_start")
        print(f"endpoint down: error after {dt:.1f} s: {errs[0]['message'][:200]}")
    finally:
        svc.shutdown()


def runtime_environments() -> list[dict]:
    """The environment of each copilot-runtime child process (Linux: /proc)."""
    out = []
    kids = subprocess.run(["pgrep", "-P", str(os.getpid()), "-f", "copilot-runtime"], capture_output=True, text=True)
    for pid in kids.stdout.split():
        try:
            raw = open(f"/proc/{pid}/environ", "rb").read()
        except OSError:
            continue
        out.append(dict(kv.split("=", 1) for kv in raw.decode(errors="replace").split("\0") if "=" in kv))
    return out


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="reads the child's environment from /proc")
def test_the_runtime_process_gets_no_github_token_it_was_not_given(sdk, monkeypatch):
    """A GH_TOKEN / GITHUB_TOKEN set for git or CI must not reach the runtime, which would sign in
    to GitHub Copilot with it on its own: the runtime's environment has none of the token
    variables (the token the settings choose is handed over explicitly)."""
    api, svc, srv = sdk
    for var in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.setenv(var, "not-a-real-token")
    run_turn(api, "What is the average porosity in Valysar?")
    envs = runtime_environments()
    assert envs, "the stdio transport should run the runtime as a child process"
    for env in envs:
        assert not {"COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"} & set(env)
        assert env.get("COPILOT_TELEMETRY_DISABLED") == "true"
        assert "not-a-real-token" not in "\0".join(env.values())


def test_shutdown_leaves_no_runtime_process(sdk):
    api, svc, srv = sdk
    run_turn(api, "What is the average porosity in Valysar?")
    assert runtime_children(), "the stdio transport should run the runtime as a child process"
    svc.shutdown()
    t0 = time.time()
    while runtime_children() and time.time() - t0 < 15:
        time.sleep(0.2)
    assert runtime_children() == []


def test_inprocess_transport(drogon_dir, tmp_path, model):
    api, svc = make_api(drogon_dir, sdk_settings(tmp_path, model.base_url, transport="inprocess"))
    try:
        ev = run_turn(api, "What is the average porosity in Valysar?")
        assert tools_called(ev) == ["app_state", "curve_statistics"] and "6,372" in final_text(ev)
        assert runtime_children() == []  # no child process: the runtime is loaded into this process
    finally:
        svc.shutdown()
