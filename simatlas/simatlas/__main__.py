"""``python -m simatlas [store | --sample ID] [--stdio] [--no-gpu]``, ``python -m simatlas convert ...``,
``python -m simatlas convert-ensemble ...``, ``python -m simatlas synth ...``."""

from __future__ import annotations

import argparse
import sys
import time


def _convert(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="simatlas convert", description="Eclipse / OPM output -> SimAtlas store")
    ap.add_argument("case", help="CASE.DATA or the case base name (EGRID, INIT, UNRST, SMSPEC/UNSMRY beside it)")
    ap.add_argument("store", help="store folder to write (<name>.simatlas)")
    ap.add_argument("--append", action="store_true", help="add the case as another run of an existing store")
    ap.add_argument("--run-id")
    ap.add_argument("--run-name")
    ap.add_argument("--name", help="project name")
    ap.add_argument("--crs")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--ensemble", help="tag the run as a realisation of this ensemble")
    ap.add_argument("--realization", type=int, help="its realisation number")
    a = ap.parse_args(argv)
    from .io import eclipse
    from .store import StoreError

    t0 = time.perf_counter()
    try:
        out = eclipse.convert(a.case, a.store, name=a.name, run_id=a.run_id, run_name=a.run_name, append=a.append,
                              overwrite=a.overwrite, crs=a.crs, ensemble=a.ensemble, realization=a.realization,
                              progress=lambda s, f: print(f"  {s} {f:.0%}", file=sys.stderr))
    except (StoreError, OSError) as exc:
        print(f"simatlas convert: {exc}", file=sys.stderr)
        return 1
    print(f"{out} ({time.perf_counter() - t0:.1f} s)")
    return 0


def _convert_ensemble(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="simatlas convert-ensemble",
                                 description="every case matching a glob -> realisations of one ensemble")
    ap.add_argument("pattern", help="quoted glob, e.g. 'runs/realization-*/iter-0/eclipse/model/CASE.DATA'")
    ap.add_argument("store")
    ap.add_argument("--ensemble", required=True, help="ensemble name (run ids <name>-r000, ...)")
    ap.add_argument("--append", action="store_true", help="add to an existing store with the same grid")
    ap.add_argument("--name", help="project name")
    ap.add_argument("--crs")
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args(argv)
    from .io import eclipse
    from .store import StoreError

    t0 = time.perf_counter()
    try:
        out = eclipse.convert_ensemble(a.pattern, a.store, ensemble=a.ensemble, name=a.name, append=a.append,
                                       overwrite=a.overwrite, crs=a.crs,
                                       progress=lambda s, f: print(f"  {s} {f:.0%}", file=sys.stderr))
    except (StoreError, OSError) as exc:
        print(f"simatlas convert-ensemble: {exc}", file=sys.stderr)
        return 1
    print(f"{out} ({time.perf_counter() - t0:.1f} s)")
    return 0


def _synth(argv: list[str]) -> int:
    from . import synth

    ap = argparse.ArgumentParser(prog="simatlas synth", description="write a synthetic field store")
    ap.add_argument("store")
    ap.add_argument("--tier", default="S", choices=list(synth.TIERS))
    ap.add_argument("--runs", type=int)
    ap.add_argument("--steps", type=int)
    ap.add_argument("--ensemble", type=int, help="also add this many prior realisations (ensemble 'prior')")
    a = ap.parse_args(argv)
    t0 = time.perf_counter()
    synth.make(a.store, a.tier, runs=a.runs, nsteps=a.steps, ensemble=a.ensemble,
               progress=lambda s, f: print(f"{time.perf_counter() - t0:7.1f}s {s} {f:.0%}", file=sys.stderr))
    print(a.store)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "convert":
        return _convert(argv[1:])
    if argv and argv[0] == "convert-ensemble":
        return _convert_ensemble(argv[1:])
    if argv and argv[0] == "synth":
        return _synth(argv[1:])
    ap = argparse.ArgumentParser(prog="simatlas", description="SimAtlas: simulation results analysis (no network port)")
    ap.add_argument("store", nargs="?", help="a .simatlas store folder to open")
    ap.add_argument("--sample", help="open a sample: synthetic, synthetic-m, synthetic-ens, reek")
    ap.add_argument("--stdio", action="store_true", help="serve the API as newline-delimited JSON on stdin/stdout")
    ap.add_argument("--no-gpu", action="store_true", help="keep the webview off the GPU")
    ap.add_argument("--debug", action="store_true", help="webview inspector (may open a local debug port)")
    a = ap.parse_args(argv)
    if a.stdio:
        from .bridge_stdio import serve

        serve()
        return 0
    from . import app

    return app.run(project=a.store, sample=a.sample, debug=a.debug, no_gpu=a.no_gpu)


if __name__ == "__main__":
    sys.exit(main())
