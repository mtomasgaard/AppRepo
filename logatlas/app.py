"""Desktop window: the Svelte UI in a native webview, talking to Python in-process.

No network port is opened anywhere:

* the UI is a single self-contained ``web/index.html`` loaded from ``file://``
  (pywebview only starts its internal HTTP server for relative/local paths, so
  we always hand it an absolute ``file://`` URL);
* UI -> Python calls go through pywebview's native JS bridge
  (``window.pywebview.api.call(method, paramsJson)``).
"""

from __future__ import annotations

import sys
from pathlib import Path

from .api import Api, warm_up

WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"


class JsBridge:
    """The only object exposed to JavaScript.

    pywebview introspects the ``js_api`` object and exposes its public methods;
    keeping application state behind an underscore attribute stops it from
    walking (and trying to serialise) the whole project.
    """

    def __init__(self, api: Api):
        self._api = api

    def call(self, method, params_json=None):
        return self._api.call(method, params_json)


def create_window(api: Api, index: Path = WEB_INDEX):
    """Create (but do not show) the application window bound to ``api``."""
    import webview

    window = webview.create_window(
        "LogAtlas",
        url=Path(index).resolve().as_uri(),  # absolute file:// URL -> pywebview starts no HTTP server
        js_api=JsBridge(api),
        width=1480,
        height=940,
        min_size=(1080, 680),
        background_color="#0b0b0b",
    )
    api.window = window
    return window


def disable_gpu() -> None:
    """Keep the webview off the GPU (``--no-gpu`` / ``LOGATLAS_NO_GPU=1``): for machines whose
    GPU or driver misbehaves (remote desktops). Must run before the webview starts. Qt:
    QtWebEngine reads ``QTWEBENGINE_CHROMIUM_FLAGS``; Windows: the WebView2 runtime reads
    ``WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`` (untested here - no Windows machine)."""
    import os

    for var in ("QTWEBENGINE_CHROMIUM_FLAGS", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"):
        flags = os.environ.get(var, "")
        if "--disable-gpu" not in flags.split():
            os.environ[var] = (flags + " --disable-gpu").strip()


def run(project: str | None = None, sample: str | None = None, debug: bool = False, opened=None, on_start=None,
        no_gpu: bool = False) -> int:
    """Run the desktop window until it is closed. ``project``: a folder to open at start-up;
    ``opened``: a :class:`~logatlas.model.Project` already in memory, shown as it is;
    ``on_start(window)``: called in a thread once the window runs (tests drive it from there);
    ``no_gpu``: keep the webview off the GPU (also ``LOGATLAS_NO_GPU=1``)."""
    import os

    if no_gpu or os.environ.get("LOGATLAS_NO_GPU", "").strip().lower() in ("1", "true", "yes", "on"):
        disable_gpu()
    try:
        import webview
    except ImportError:
        print(
            "pywebview is not installed. Install the desktop extra:\n"
            '    pip install "logatlas[desktop]"      (Linux: also `pip install "pywebview[qt]"`)',
            file=sys.stderr,
        )
        return 2
    if not WEB_INDEX.exists():
        print(
            f"UI bundle not found at {WEB_INDEX}.\nBuild it once:  cd frontend && npm install && npm run build",
            file=sys.stderr,
        )
        return 2

    api = Api()
    api.state["startup"] = {"project": project, "sample": sample}
    if opened is not None:
        api.set_project(opened)
    warm_up()
    window = create_window(api)
    # debug=True enables the webview inspector, which on some backends listens on a local
    # debugging port - it is strictly opt-in.
    if on_start is not None:
        webview.start(on_start, window, debug=debug, http_server=False, private_mode=False)
    else:
        webview.start(debug=debug, http_server=False, private_mode=False)
    return 0
