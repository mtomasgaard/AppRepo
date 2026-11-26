"""``python -m logatlas`` / ``logatlas`` command line."""

from __future__ import annotations

import argparse
import sys


def convert(argv: list[str]) -> int:
    """``logatlas convert <source> <destination>``: any project folder to a columnar folder."""
    parser = argparse.ArgumentParser(
        prog="logatlas convert",
        description="Convert a project folder (LAS / CSV / RMS files, or a columnar folder) to a columnar "
                    "project folder (<name>.logatlas) that opens in seconds.",
    )
    parser.add_argument("source", help="project folder to read")
    parser.add_argument("destination", help="columnar folder to write (.logatlas is added when missing)")
    args = parser.parse_args(argv)

    import time

    from . import save
    from .io.project import load_project

    t0 = time.perf_counter()
    try:
        project = load_project(args.source)
        if not project.wells:
            print(f"No wells found in {args.source}: " + " ".join(project.meta.get("warnings", [])[:5]), file=sys.stderr)
            return 1
        out = save(project, args.destination)
    except (OSError, ValueError) as exc:
        print(f"logatlas convert: {exc}", file=sys.stderr)
        return 1
    rows = sum(len(w.data) for w in project.wells.values())
    size = sum(f.stat().st_size for f in out.iterdir() if f.is_file())
    print(f"{out}: {len(project.wells)} wells, {rows:,} samples, {len(project.meta.get('warnings') or [])} load "
          f"warnings, {size / 1e6:,.0f} MB, {time.perf_counter() - t0:.1f} s")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["convert"]:
        return convert(argv[1:])
    parser = argparse.ArgumentParser(
        prog="logatlas",
        description="Geospatial analysis of well-log data. Opens a desktop window; no network port is used. "
                    "'logatlas convert <source> <destination>' converts a project folder to a columnar folder.",
    )
    parser.add_argument("project", nargs="?", help="project folder (or columnar .logatlas folder) to open at startup")
    parser.add_argument("--sample", help="open a bundled sample project (e.g. volve, drogon)")
    parser.add_argument("--debug", action="store_true", help="enable the webview developer tools")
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

    return run(project=args.project, sample=args.sample, debug=args.debug)


if __name__ == "__main__":
    sys.exit(main())
