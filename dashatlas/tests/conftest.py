import json

import pytest

from dashatlas.api import Api


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHATLAS_HOME", str(tmp_path / "home"))
    return Api()


def call(api, method, **params):
    """Through the JSON boundary, like the UI."""
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]
