"""Key UI timings in the REAL desktop window (pywebview; QtWebEngine here, WebView2 on Windows).

Run directly (needs a GUI toolkit; offscreen works)::

    QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox \\
        python tests/desktop_perf.py <project folder> [--no-gpu] [--out result.json] [--views map,logs,...]

The same in-page measurement as ``tests/e2e/perf.mjs`` (a requestAnimationFrame recorder and the
bridge's call log), driven from Python through ``window.evaluate_js`` because there is no
Playwright / DevTools protocol in the desktop window. Per view: time to the settled frame and the
worst frame while it opened. On the map: 8 wheel-zoom steps (synthetic WheelEvents, which d3-zoom
handles like real ones), worst frame. In 3D: the WebGL renderer obtained and whether it is
software. Not measurable here: real pointer drags, the JS heap, DOM metrics of detached nodes.

``--no-gpu`` applies the app's own switch (``logatlas.app.disable_gpu``) before the window opens,
so a run with and without it shows what the switch does to this webview.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import threading
import time
from pathlib import Path

# the checkout this script belongs to, not whatever `logatlas` is installed (the window loads its bundle)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

INSTRUMENT = r"""
(function () {
  if (window.__dperf) return;
  const P = (window.__dperf = { frames: [], rec: false, last: 0, calls: 0, inflight: 0, lastAct: 0 });
  const api = window.pywebview.api;
  const orig = api.call.bind(api);
  api.call = function (m, p) {
    P.calls++; P.inflight++; P.lastAct = performance.now();
    return Promise.resolve(orig(m, p)).finally(function () { P.inflight--; P.lastAct = performance.now(); });
  };
  function loop(t) { if (!P.rec) return; if (P.last) P.frames.push(t - P.last); P.last = t; requestAnimationFrame(loop); }
  P.start = function () { P.frames = []; P.last = 0; P.rec = true; P.t0 = performance.now(); P.c0 = P.calls; requestAnimationFrame(loop); };
  P.quiet = function (ms) { return P.inflight === 0 && window.__logatlas.pending() === 0 && performance.now() - P.lastAct > ms; };
  P.stop = function () {
    P.rec = false;
    const f = P.frames;
    return JSON.stringify({ settleMs: Math.round(Math.max(P.lastAct, P.t0) - P.t0), calls: P.calls - P.c0, frames: f.length,
      long50: f.filter(function (d) { return d > 50; }).length, worstFrame: Math.round(Math.max.apply(null, [0].concat(f))) });
  };
})();
"""


def run(project: str, views: list[str], deadline: float, window) -> dict:
    def js(expr: str):
        return window.evaluate_js(expr)

    def wait_for(expr: str, what: str, poll: float = 0.1):
        while time.time() < deadline:
            if js(expr):
                return
            time.sleep(poll)
        raise RuntimeError(f"timed out waiting for {what}")

    def measure(action: str, quiet_ms: int = 500) -> dict:
        js("window.__dperf.start()")
        js(action)
        time.sleep(0.2)
        wait_for(f"window.__dperf.quiet({quiet_ms})", "the view to settle", 0.05)
        return json.loads(js("window.__dperf.stop()"))

    wait_for("window.__logatlas && window.__logatlas.ready === true", "app startup")
    js(INSTRUMENT)
    out: dict = {"views": {}}
    t0 = time.time()
    js(f"void window.__logatlas.openProject({json.dumps(project)})")
    wait_for("window.__logatlas.state().project !== null", "the project to open", 0.5)
    wait_for("window.__dperf.quiet(1000)", "the project to settle", 0.5)
    out["openS"] = round(time.time() - t0, 1)
    out["webgl"] = json.loads(js(
        "(function(){var c=document.createElement('canvas');var g=c.getContext('webgl2')||c.getContext('webgl');"
        "if(!g) return JSON.stringify({renderer:'none'});var e=g.getExtension('WEBGL_debug_renderer_info');"
        "var r=String(e?g.getParameter(e.UNMASKED_RENDERER_WEBGL):g.getParameter(g.RENDERER));"
        "return JSON.stringify({renderer:r,software:/swiftshader|llvmpipe|softpipe|software|basic render/i.test(r)});})()"
    ))
    out["userAgent"] = js("navigator.userAgent")
    for v in views:
        out["views"][v] = {"open": measure(f"window.__logatlas.setView({json.dumps(v)})")}
        if v == "map":
            out["views"][v]["zoom"] = measure(
                "(function(){var c=document.querySelector('canvas[aria-label^=\"Map of wells\"]');var r=c.getBoundingClientRect();"
                "var i=0;var t=setInterval(function(){c.dispatchEvent(new WheelEvent('wheel',{deltaY:i<4?-240:240,clientX:r.left+r.width/2,"
                "clientY:r.top+r.height/2,bubbles:true,cancelable:true}));if(++i>=8)clearInterval(t);},30);})()",
                quiet_ms=400,
            )
        print(f"{v}: {out['views'][v]}", file=sys.stderr, flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--no-gpu", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--views", default="overview,map,logs,statistics,spatial,view3d")
    a = ap.parse_args()

    from logatlas.app import create_window, disable_gpu

    if a.no_gpu:
        disable_gpu()
    import webview

    from logatlas.api import Api

    api = Api()
    window = create_window(api)
    result: dict = {
        "config": "desktop",
        "noGpu": a.no_gpu,
        "qtFlags": os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""),
        "machine": {"os": platform.platform(), "cpus": os.cpu_count(), "python": platform.python_version()},
        "project": str(Path(a.project).resolve()),
    }

    def probe() -> None:
        try:
            deadline = time.time() + 1500
            while time.time() < deadline and not window.evaluate_js("!!(window.pywebview && window.pywebview.api && window.pywebview.api.call)"):
                time.sleep(0.25)
            result.update(run(str(Path(a.project).resolve()), a.views.split(","), deadline, window))
        except Exception as exc:  # noqa: BLE001
            result["error"] = repr(exc)
        finally:
            window.destroy()

    watchdog = threading.Timer(1600, lambda: os._exit(3))
    watchdog.daemon = True
    watchdog.start()
    webview.start(probe, http_server=False, private_mode=False)
    text = json.dumps(result, indent=1)
    print(text)
    if a.out:
        Path(a.out).write_text(text)
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
