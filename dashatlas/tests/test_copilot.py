"""The real Copilot SDK and its real runtime, with a scripted stand-in for the language model. Skipped where the runtime is not
installed (`python -m copilot download-runtime`, about 250 MB); nothing is downloaded here."""

import json

import pytest

from dashatlas.ai import config

from . import model_stand_in

pytest.importorskip("copilot")
pytestmark = pytest.mark.skipif(not config.settings().runtime, reason="the Copilot runtime is not on this machine")


@pytest.fixture()
def api(tmp_path, monkeypatch):
    from dashatlas.api import Api

    model = model_stand_in.start()
    for k, v in {"DASHATLAS_HOME": str(tmp_path), "DASHATLAS_AI": "copilot", "DASHATLAS_AI_BYOK_URL": model.url, "DASHATLAS_AI_BYOK_KEY_ENV": "DASHATLAS_TEST_MODEL_KEY",
                 "DASHATLAS_TEST_MODEL_KEY": "not-a-secret", "DASHATLAS_AI_MODEL": "stand-in", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "DASHATLAS_AI_TIMEOUT": "40"}.items():
        monkeypatch.setenv(k, v)
    a = Api()
    a.model = model
    yield a
    from dashatlas.api.endpoints_ai import _svc

    p = _svc(a)._provider
    if p is not None:
        p.close()
    model.shutdown()


def ask(api, prompt, doc=None):
    return json.loads(api.call("ai_ask", json.dumps({"prompt": prompt, "doc": doc or {}, "page": 0})))


def test_a_request_through_the_real_runtime(api):
    from dashatlas.ai.service import SYSTEM
    from dashatlas.ai.tools import catalogue

    status = json.loads(api.call("ai_status", "{}"))["result"]
    assert status["enabled"] and status["provider"] == "copilot" and "Company model endpoint" in status["label"]
    r = ask(api, "Review the field")
    assert r["ok"], r
    r = r["result"]
    assert r["reply"] == "Done after 6 calls; 1 refused."
    assert [o["op"] for o in r["ops"]] and len(r["doc"]["pages"][0]["widgets"]) == 2 and r["doc"]["palette"] == "jewel"
    first = api.model.requests[0]
    assert first["key"] == "Bearer not-a-secret" and first["body"]["messages"][0] == {"role": "system", "content": SYSTEM}
    assert {t["function"]["name"] for t in first["body"]["tools"]} == set(catalogue()) | {"skill"}  # no shell, no files
    n = len(api.model.requests)
    assert ask(api, "Again", r["doc"])["ok"]  # the conversation goes on
    assert "Review the field" in json.dumps(api.model.requests[n]["body"]["messages"])
    api.call("ai_reset", "{}")
    n = len(api.model.requests)
    assert ask(api, "Once more", r["doc"])["ok"]
    assert "Review the field" not in json.dumps(api.model.requests[n]["body"]["messages"])


def test_a_model_that_fails_is_said_and_the_next_request_works(api):
    r = ask(api, "#fail")
    assert not r["ok"] and "error" in r["error"]["message"] and "not-a-secret" not in json.dumps(r)
    assert ask(api, "Review the field")["ok"]


def test_a_missing_key_is_named(api, monkeypatch):
    monkeypatch.delenv("DASHATLAS_TEST_MODEL_KEY")
    r = ask(api, "Review the field")
    assert not r["ok"] and "DASHATLAS_TEST_MODEL_KEY" in r["error"]["message"]


def test_a_model_that_is_too_slow(api, monkeypatch):
    api.call("ai_status", "{}")
    from dashatlas.api.endpoints_ai import _svc

    _svc(api).settings.timeout = 3
    r = ask(api, "#slow")
    assert not r["ok"] and "within 3 seconds" in r["error"]["message"]
    _svc(api).settings.timeout = 40
    r = ask(api, "Review the field")
    assert r["ok"] and r["result"]["reply"].startswith("Done")
