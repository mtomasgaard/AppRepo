"""`--no-gpu` / LOGATLAS_NO_GPU: the webview's Chromium is told not to use the GPU."""

from logatlas.app import disable_gpu
from logatlas.__main__ import main


def test_disable_gpu_sets_both_backends(monkeypatch):
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox")
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    disable_gpu()
    disable_gpu()  # idempotent
    import os

    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--no-sandbox --disable-gpu"
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == "--disable-gpu"


def test_no_gpu_flag_reaches_run(monkeypatch):
    seen = {}
    import logatlas.app as app

    monkeypatch.setattr(app, "run", lambda **kw: seen.update(kw) or 0)
    assert main(["--no-gpu"]) == 0
    assert seen["no_gpu"] is True
