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


def run(project: str | None = None, sample: str | None = None, debug: bool = False, opened=None, on_start=None) -> int:
    """Run the desktop window until it is closed. ``project``: a folder to open at start-up;
    ``opened``: a :class:`~logatlas.model.Project` already in memory, shown as it is;
    ``on_start(window)``: called in a thread once the window runs (tests drive it from there)."""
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


def interactive_session() -> bool:
    """Whether this is an interactive Python session (IPython / Jupyter / ``python -i``)."""
    ipython = sys.modules.get("IPython")
    if ipython is not None and getattr(ipython, "get_ipython", lambda: None)() is not None:
        return True
    return hasattr(sys, "ps1") or bool(sys.flags.interactive)


def shown_folder(name: str) -> Path:
    """Where :func:`show` saves a project that was given no path."""
    import re

    from .io.cache import cache_dir

    base = cache_dir()
    base = base.parent if base is not None else Path.home() / ".logatlas"
    safe = re.sub(r"[^\w.\- ]+", "_", name).strip(" .") or "project"
    return base / "shown" / f"{safe}.logatlas"


def show(project, path=None, block: bool | None = None):
    """See :func:`logatlas.show`."""
    import subprocess

    from . import save
    from .model import Project

    if isinstance(project, Project):
        folder = save(project, path or shown_folder(project.name))
        project.path = str(folder)  # its edits are kept in that folder
    else:
        folder, project = Path(project).expanduser().resolve(), None
        if not folder.is_dir():
            raise FileNotFoundError(f"Project folder not found: {folder}")
    if block is None:
        block = not interactive_session()
    if block:
        code = run(project=None if project is not None else str(folder), opened=project)
        if code:
            raise RuntimeError("the LogAtlas window could not start (see the message above)")
        return None
    log_file = folder.parent / f"{folder.name}.log" if folder.parent.is_dir() else None
    err = open(log_file, "ab") if log_file else subprocess.DEVNULL  # noqa: SIM115 - handed to the child
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": err}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        return subprocess.Popen([sys.executable, "-m", "logatlas", str(folder)], **kwargs)
    finally:
        if err is not subprocess.DEVNULL:
            err.close()
