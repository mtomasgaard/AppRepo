"""``python -m logatlas`` / ``logatlas`` command line."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["assistant-check"]:
        from .assistant.check import main as check

        return check(argv[1:])
    if argv[:1] == ["convert"]:
        from .desktop import convert

        return convert(argv[1:])
    parser = argparse.ArgumentParser(
        prog="logatlas",
        description="Geospatial analysis of well-log data. Opens a desktop window; no network port is used. "
                    "'logatlas convert <source> <destination>' converts a project folder to a columnar folder; "
                    "'logatlas assistant-check' checks the optional AI assistant on this machine.",
    )
    parser.add_argument("project", nargs="?", help="project folder (or columnar .logatlas folder) to open at startup")
    parser.add_argument("--sample", help="open a bundled sample project (e.g. volve, drogon)")
    parser.add_argument("--debug", action="store_true", help="enable the webview developer tools")
    parser.add_argument(
        "--no-gpu",
        action="store_true",
        help="draw without the GPU (unstable GPU drivers, remote desktops); also LOGATLAS_NO_GPU=1",
    )
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="serve the API as newline-delimited JSON on stdin/stdout instead of opening a window",
    )
    args = parser.parse_args(argv)

    if args.stdio:
        from .api import Api
        from .bridge_stdio import serve

        api = Api()
        api.state["startup"] = {"project": args.project, "sample": args.sample}
        serve(api)
        return 0

    from .app import run

    return run(project=args.project, sample=args.sample, debug=args.debug, no_gpu=args.no_gpu)


if __name__ == "__main__":
    sys.exit(main())
