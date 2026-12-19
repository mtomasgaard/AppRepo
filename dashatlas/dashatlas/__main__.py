"""``python -m dashatlas [--dashboard ID] [--stdio] [--no-gpu]``, ``python -m dashatlas samples [FOLDER]``,
``python -m dashatlas canvas FILE OP ['JSON args']`` (build a dashboard from a shell; see dashatlas/ai/cli.py)."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "canvas":
        from .ai.cli import main as canvas_main

        return canvas_main(argv[1:])
    if argv and argv[0] == "samples":
        from . import synth
        from .store import samples_dir

        folder = argv[1] if len(argv) > 1 else str(samples_dir() / "datasets")
        print(", ".join(synth.write_all(folder)), "->", folder)
        return 0
    ap = argparse.ArgumentParser(prog="dashatlas", description="DashAtlas: subsurface dashboards (no network port)")
    ap.add_argument("--dashboard", help="open this dashboard id at start")
    ap.add_argument("--stdio", action="store_true", help="serve the API as newline-delimited JSON on stdin/stdout")
    ap.add_argument("--no-gpu", action="store_true", help="keep the webview off the GPU")
    ap.add_argument("--debug", action="store_true", help="webview inspector (may open a local debug port)")
    a = ap.parse_args(argv)
    if a.stdio:
        from .bridge_stdio import serve

        serve()
        return 0
    from . import app

    return app.run(dashboard=a.dashboard, debug=a.debug, no_gpu=a.no_gpu)


if __name__ == "__main__":
    sys.exit(main())
