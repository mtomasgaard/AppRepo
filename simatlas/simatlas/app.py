"""Desktop window: the Svelte UI in a native webview, talking to Python in-process.

No network port anywhere: the UI is one self-contained ``web/index.html`` loaded from an absolute
``file://`` URL (pywebview starts no HTTP server for that), and UI -> Python calls go through
pywebview's JS bridge (``window.pywebview.api.call(method, paramsJson)``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .api import Api, warm_up

WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"


class JsBridge:
    """The only object exposed to JavaScript (state behind an underscore so pywebview does not walk it)."""

    def __init__(self, api: Api):
        self._api = api

    def call(self, method, params_json=None):
        return self._api.call(method, params_json)


def disable_gpu() -> None:
    """Keep the webview off the GPU (``--no-gpu`` / ``SIMATLAS_NO_GPU=1``), for unstable VDI GPUs."""
    for var in ("QTWEBENGINE_CHROMIUM_FLAGS", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"):
        flags = os.environ.get(var, "")
        if "--disable-gpu" not in flags.split():
            os.environ[var] = (flags + " --disable-gpu").strip()


def create_window(api: Api, index: Path = WEB_INDEX):
    import webview

    window = webview.create_window(
        "SimAtlas", url=Path(index).resolve().as_uri(), js_api=JsBridge(api),
        width=1560, height=960, min_size=(1100, 700), background_color="#0b0b0b",
    )
    api.window = window
    return window


def run(project: str | None = None, sample: str | None = None, debug: bool = False, on_start=None,
        no_gpu: bool = False) -> int:
    if no_gpu or os.environ.get("SIMATLAS_NO_GPU", "").strip().lower() in ("1", "true", "yes", "on"):
        disable_gpu()
    try:
        import webview
    except ImportError:
        print('pywebview is not installed: pip install "simatlas[desktop]" (Linux: also "pywebview[qt]")', file=sys.stderr)
        return 2
    if not WEB_INDEX.exists():
        print(f"UI bundle not found at {WEB_INDEX}. Build it: cd simatlas/frontend && npm install && npm run build",
              file=sys.stderr)
        return 2
    api = Api()
    api.state["startup"] = {"project": project, "sample": sample}
    warm_up()
    window = create_window(api)
    if on_start is not None:
        webview.start(on_start, window, debug=debug, http_server=False, private_mode=False)
    else:
        webview.start(debug=debug, http_server=False, private_mode=False)
    return 0


def show(project, block: bool | None = None):
    """Open the window on a store folder (``simatlas.show(path)``); from Jupyter it does not block."""
    import subprocess

    path = str(getattr(project, "path", project))
    if block is None:
        block = not (hasattr(sys, "ps1") or "IPython" in sys.modules)
    if block:
        return run(project=path)
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform.startswith("win"):
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    return subprocess.Popen([sys.executable, "-m", "simatlas", path], **kw)
