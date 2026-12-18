#!/usr/bin/env python
"""Rebuild the optional sample grids (data/volve/grid, data/drogon/grid) from public sources.

    python scripts/fetch_sample_grids.py            # fetch (network, once) + convert both
    python scripts/fetch_sample_grids.py --offline  # use what is already in data/_raw

Needs network access once: anonymous git (blob-less clone) of
https://github.com/dabiged/Volve2OPM (Volve Eclipse grid, ~70 MB of grid includes)
and https://github.com/equinor/xtgeo-testdata (Drogon ROFF grid). Needs the
optional ``xtgeo`` package. The well/pick part of each sample is not touched;
only the grid files and the "grid" section of project.json are rewritten.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prepare_samples as ps  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default=str(ps.REPO / "data" / "_raw"))
    ap.add_argument("--out", default=str(ps.REPO / "data"))
    ap.add_argument("--offline", action="store_true", help="do not fetch; use the raw folder as it is")
    args = ap.parse_args(argv)
    raw, out = Path(args.raw), Path(args.out)
    if not args.offline:
        # the Volve depth check also needs the picks
        ps.fetch(raw, ps.GRID_REPOS + ("yohanesnuwara/volve-machine-learning", "andymcdgeo/petrophysics-python-series", "equinor/webviz-subsurface-testdata"))
    report = {}
    for sample, build in (("volve", _volve), ("drogon", _drogon)):
        mf = out / sample / "project.json"
        if not mf.exists():
            ps.log(f"{mf} missing - run scripts/prepare_samples.py first")
            return 1
        manifest = json.loads(mf.read_text(encoding="utf-8"))
        report[sample] = build(raw, out / sample, manifest)
        mf.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, default=str))
    return 0


def _volve(raw: Path, out: Path, manifest: dict) -> dict:
    return ps.build_volve_grid(raw, out, ps.read_volve_picks(raw), manifest)


def _drogon(raw: Path, out: Path, manifest: dict) -> dict:
    import pandas as pd

    samples = []
    for f in sorted((out / "wells").glob("*.rmswell")):
        rw = ps.read_rms_well(f)
        samples.append(pd.DataFrame({"x": rw.pos_x, "y": rw.pos_y, "z": rw.pos_tvdss, "zone": rw.curves["Zone"].values}))
    return ps.build_drogon_grid(raw, out, pd.concat(samples, ignore_index=True), manifest)


if __name__ == "__main__":
    sys.exit(main())
