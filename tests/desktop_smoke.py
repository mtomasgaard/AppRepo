"""Smoke test of the real desktop shell (pywebview), headless.

Run directly (not collected by pytest - it needs a GUI toolkit)::

    QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox \
        python tests/desktop_smoke.py [path/to/index.html]

It opens the application window on the UI bundle (or a given HTML file), calls
the Python API from JavaScript through the pywebview bridge, drives the real UI
(opens a bundled sample, visits every view, applies a data-quality filter) and
verifies that neither this process nor any of its children listens on a TCP port.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import webview

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # the checkout this file is in, not an installed copy

from logatlas.api import Api
from logatlas.app import WEB_INDEX, create_window

FALLBACK_HTML = "<!doctype html><meta charset=utf-8><title>LogAtlas bridge smoke</title><p>bridge smoke page</p>"


def process_tree(root: int) -> set[int]:
    """PIDs of ``root`` and all its descendants (Linux /proc)."""
    parents: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                stat = (entry / "stat").read_text()
                parents[int(entry.name)] = int(stat.rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                pass
    tree = {root}
    grew = True
    while grew:
        grew = False
        for pid, ppid in parents.items():
            if ppid in tree and pid not in tree:
                tree.add(pid)
                grew = True
    return tree


def listening_sockets(pids: set[int]) -> list[str]:
    """TCP sockets in LISTEN state held by any of ``pids`` (from /proc, no external tools)."""
    listening: dict[str, str] = {}  # socket inode -> "addr:port"
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            f = line.split()
            if f[3] == "0A":  # TCP_LISTEN
                addr, port = f[1].rsplit(":", 1)
                listening[f[9]] = f"{addr}:{int(port, 16)}"
    found = []
    for pid in pids:
        try:
            fds = list(Path(f"/proc/{pid}/fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target.startswith("socket:[") and target[8:-1] in listening:
                found.append(f"pid {pid} listens on {listening[target[8:-1]]}")
    return found


def drive_ui(window, deadline: float) -> dict:
    """Use the real UI inside the desktop shell: open a bundled sample, visit every view,
    apply a data-quality filter. Returns what the app reports about itself."""

    def js(expr: str):
        return window.evaluate_js(expr)

    def wait_for(expr: str, what: str):
        while time.time() < deadline:
            if js(expr):
                return
            time.sleep(0.2)
        raise RuntimeError(f"timed out waiting for {what}")

    def settle():
        time.sleep(0.4)
        wait_for("window.__logatlas.pending() === 0", "API calls to settle")

    wait_for("window.__logatlas.ready === true", "app startup")
    samples = json.loads(js("JSON.stringify(window.__logatlas.state().samples)"))
    sample = next((s["id"] for s in samples if s.get("available")), None)
    if sample is None:
        return {"skipped": "no bundled sample available"}
    js(f"void window.__logatlas.openSample({json.dumps(sample)})")
    wait_for("window.__logatlas.state().project !== null", f"sample {sample} to open")
    settle()
    visited = []
    for view in json.loads(js("JSON.stringify(window.__logatlas.views)")):
        js(f"window.__logatlas.setView({json.dumps(view)})")
        settle()
        visited.append(view)
    js("window.__logatlas.setView('statistics'); window.__logatlas.setFilter({maxInclination: 60, weighting: 'tvd'})")
    settle()
    state = json.loads(js("JSON.stringify(window.__logatlas.state())"))
    return {
        "sample": sample,
        "project": state["project"],
        "wells": state["wells"],
        "views": visited,
        "filter": state["filter"],
        "failedCalls": js("window.__logatlas.failedCalls()"),
        "errorNotices": js("document.querySelectorAll('[role=alert]').length"),
    }


def main() -> int:
    index = Path(sys.argv[1]) if len(sys.argv) > 1 else WEB_INDEX
    tmp = None
    if not index.exists():
        tmp = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False)
        tmp.write(FALLBACK_HTML)
        tmp.close()
        index = Path(tmp.name)
        print(f"UI bundle not built; using a bare page: {index}")

    api = Api()
    window = create_window(api, index=index)
    result: dict = {}

    def probe() -> None:
        try:
            deadline = time.time() + 150
            while time.time() < deadline:
                if window.evaluate_js("!!(window.pywebview && window.pywebview.api && window.pywebview.api.call)"):
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError("window.pywebview.api.call never appeared")
            window.evaluate_js(
                "window.__smoke = null;"
                "window.pywebview.api.call('ping', JSON.stringify({echo: [1, 2.5, 'bridge']}))"
                ".then(function (r) { window.__smoke = r; })"
                ".catch(function (e) { window.__smoke = JSON.stringify({ok: false, error: String(e)}); });"
            )
            raw = None
            while time.time() < deadline and not raw:
                raw = window.evaluate_js("window.__smoke")
                time.sleep(0.1)
            if not raw:
                raise RuntimeError("no response from the Python bridge")
            result["response"] = json.loads(raw)
            result["url"] = window.evaluate_js("location.href")
            result["title"] = window.evaluate_js("document.title")
            if window.evaluate_js("!!window.__logatlas"):
                result["ui"] = drive_ui(window, deadline)
            result["listening"] = listening_sockets(process_tree(os.getpid()))
        except Exception as exc:  # noqa: BLE001
            result["error"] = repr(exc)
        finally:
            window.destroy()

    watchdog = threading.Timer(200, lambda: os._exit(3))
    watchdog.daemon = True
    watchdog.start()
    webview.start(probe, http_server=False, private_mode=False)
    if tmp:
        os.unlink(tmp.name)

    print(json.dumps(result, indent=2))
    ok = (
        "error" not in result
        and result.get("response", {}).get("ok") is True
        and result["response"]["result"]["echo"] == [1, 2.5, "bridge"]
        and str(result.get("url", "")).startswith("file://")
        and result.get("listening") == []
        and ("ui" not in result or "skipped" in result["ui"] or (result["ui"]["wells"] > 0 and result["ui"]["failedCalls"] == 0))
    )
    print("DESKTOP SMOKE:", "PASS - JS->Python bridge works from file:// with no listening TCP socket" if ok else "FAIL")
    if ok and WEB_INDEX.exists():  # logatlas.show() from a script, in its own process (one window per process)
        import subprocess

        shown = subprocess.run([sys.executable, __file__, "--show"], capture_output=True, text=True, timeout=240)
        print(shown.stdout.strip()[-2000:])
        ok = shown.returncode == 0
    return 0 if ok else 1


def show_main() -> int:
    """``logatlas.show(project)`` from a plain script: a project built from DataFrames is saved and
    the window opens on it in this process (blocking); the probe checks the UI shows its wells."""
    import numpy as np
    import pandas as pd

    import logatlas
    import logatlas.app as app

    rows = []
    for k in range(3):
        md = 1000 + np.arange(200) * 0.5
        rows.append(pd.DataFrame({"WELL": f"F-{k + 1}", "MD": md, "X": 100.0 * k + 0 * md, "Y": 0 * md, "TVDSS": md - 20,
                                  "GR": 50 + 30 * np.sin(md / 7 + k), "PHIT": 0.2 + 0.05 * np.cos(md / 5)}))
    tops = pd.DataFrame({"WELL": ["F-1", "F-2", "F-3"] * 2, "PICK": ["Upper"] * 3 + ["Lower"] * 3,
                         "MD": [1000.0] * 3 + [1050.0] * 3})
    project = logatlas.from_frames(pd.concat(rows), tops=tops, name="Show smoke")
    result: dict = {}

    def probe(window) -> None:
        try:
            deadline = time.time() + 150
            while time.time() < deadline and not window.evaluate_js(
                    "!!(window.__logatlas && window.__logatlas.ready && window.__logatlas.state().project)"):
                time.sleep(0.25)
            state = json.loads(window.evaluate_js("JSON.stringify(window.__logatlas.state())"))
            result.update(project=state["project"], wells=state["wells"],
                          failedCalls=window.evaluate_js("window.__logatlas.failedCalls()"),
                          listening=listening_sockets(process_tree(os.getpid())))
        except Exception as exc:  # noqa: BLE001
            result["error"] = repr(exc)
        finally:
            window.destroy()

    real_run = app.run
    app.run = lambda **kw: real_run(**kw, on_start=probe)
    watchdog = threading.Timer(200, lambda: os._exit(3))
    watchdog.daemon = True
    watchdog.start()
    with tempfile.TemporaryDirectory() as tmp:
        logatlas.show(project, path=Path(tmp) / "smoke", block=True)
        saved = (Path(tmp) / "smoke.logatlas" / "manifest.json").is_file()
    print(json.dumps({**result, "saved": saved}))
    ok = "error" not in result and result.get("wells") == 3 and result.get("failedCalls") == 0 and saved \
        and result.get("listening") == []
    print("SHOW SMOKE:", "PASS - logatlas.show(project) from a script opens the window on it" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(show_main() if sys.argv[1:] == ["--show"] else main())
