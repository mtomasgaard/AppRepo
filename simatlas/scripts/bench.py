"""Benchmark the API on synthetic fields of growing size.

    python scripts/bench.py                      # tiers S, M (built once into the sample cache)
    python scripts/bench.py --tiers L,XL --steps 24
    python scripts/bench.py --json docs/bench.json

Times each endpoint the views call, cold (first call: reads, derived arrays) and warm (the engine's
response cache cleared, the store's own caches kept), in ms, plus response size in MB. Large tiers
take a few minutes and a few GB to build: use --steps to cut report steps (per-step costs, which
the map, section and 3D views pay while playing, do not depend on the number of steps).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simatlas import synth  # noqa: E402
from simatlas.api import Api  # noqa: E402

CACHE = Path(os.environ.get("SIMATLAS_CACHE_DIR", Path.home() / ".cache" / "simatlas"))


def store_for(tier: str, steps: int | None) -> Path:
    from simatlas import samples

    if tier in ("S", "M") and not steps:  # the app's own samples (already built for the UI)
        return samples.sample_path("synthetic" if tier == "S" else "synthetic-m")
    p = CACHE / f"bench-{tier}{'-' + str(steps) if steps else ''}.simatlas"
    if not (p / "manifest.json").exists():
        t0 = time.time()
        print(f"building {tier} ({synth.TIERS[tier]}) -> {p}", flush=True)
        synth.make(p, tier, nsteps=steps, runs=2 if tier in ("S", "M") else 1,
                   progress=lambda s, f: print(f"  {time.time() - t0:6.1f}s {s} {f:.0%}", end="\r", flush=True))
        print(f"\n  built in {time.time() - t0:.0f} s")
    return p


def bench(path: Path) -> list[dict]:
    api = Api()
    api.invoke("open_project", path=str(path))
    s = api.invoke("project_summary")
    g = s["grid"]
    runs = [r["id"] for r in s["runs"]]
    run = runs[0]
    last = s["runs"][0]["nsteps"] - 1
    wells = api.invoke("wells", run=run)["wells"]
    names = [w["name"] for w in wells if w["type"] == "prod"][:3]
    rows = []
    cases = [
        ("map_geometry", dict(k=g["nz"] // 2)),
        ("map_values SOIL all layers", dict(_m="map_values", prop="SOIL", k0=0, k1=g["nz"] - 1, run=run, step=last)),
        ("map_values PRESSURE layer", dict(_m="map_values", prop="PRESSURE", k0=0, k1=0, run=run, step=last)),
        ("map_range", dict(prop="PRESSURE", k0=0, k1=g["nz"] - 1, run=run)),
        ("wells", dict(run=run)),
        ("section_geometry row", dict(_m="section_geometry", mode="index", axis="i", index=g["ny"] // 2, run=run)),
        ("section_values row", dict(_m="section_values", prop="SWAT", mode="index", axis="i", index=g["ny"] // 2, run=run, step=last)),
        ("section_geometry wells", dict(_m="section_geometry", mode="wells", wells=names, run=run)),
        ("grid3d_geometry shell", dict(_m="grid3d_geometry")),
        ("grid3d_values step", dict(_m="grid3d_values", prop="SWAT", run=run, step=last)),
        ("grid3d_geometry threshold", dict(_m="grid3d_geometry", prop="SOIL", run=run, step=last, lo=0.5, hi=1.0)),
        ("series 6 field vectors", dict(_m="series", vectors=["FOPR", "FWPR", "FGPR", "FPR", "FWCT", "FOPT"], runs=runs)),
        ("hm_misfit", dict(run=run)),
        ("run_kpis", dict(runs=runs)),
        ("region_inplace ZONE (cells)", dict(_m="region_inplace", region="ZONE", runs=runs[:1])),
        ("dca field", dict(_m="dca", run=run)),
        ("crm_fit", dict(run=run)),
    ]
    for label, params in cases:
        params = dict(params)
        method = params.pop("_m", label)
        t0 = time.perf_counter()
        out = api.call(method, json.dumps(params))
        cold = (time.perf_counter() - t0) * 1000
        env = json.loads(out)
        if not env.get("ok"):
            rows.append({"case": label, "error": env.get("error", {}).get("message")})
            continue
        api._cache.clear()  # the engine's encoded-response cache; store caches stay warm
        t0 = time.perf_counter()
        api.call(method, json.dumps(params))
        warm = (time.perf_counter() - t0) * 1000
        rows.append({"case": label, "cold": round(cold, 1), "warm": round(warm, 1), "mb": round(len(out) / 1e6, 2)})
    return rows, s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiers", default="S,M")
    ap.add_argument("--steps", type=int, help="report steps for tiers L and XL (default: the tier's)")
    ap.add_argument("--json", help="write results here")
    ap.add_argument("--md", help="write a markdown table here (docs/PERFORMANCE.md)")
    a = ap.parse_args()
    results = {}
    for tier in a.tiers.split(","):
        steps = a.steps if tier in ("L", "XL") else None
        path = store_for(tier, steps)
        rows, s = bench(path)
        g = s["grid"]
        head = f"{tier}: {g['nx']}x{g['ny']}x{g['nz']}, {g['nactive']:,} active cells, {s['runs'][0]['wells']} wells, " \
               f"{s['runs'][0]['nsteps']} steps, {len(s['runs'])} runs"
        print(f"\n{head}\n{'case':34} {'cold ms':>9} {'warm ms':>9} {'MB':>7}")
        for r in rows:
            if "error" in r:
                print(f"{r['case']:34} ERROR {r['error']}")
            else:
                print(f"{r['case']:34} {r['cold']:9.1f} {r['warm']:9.1f} {r['mb']:7.2f}")
        results[tier] = {"summary": head, "rows": rows}
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=1))
    if a.md:
        Path(a.md).write_text(markdown(results, a))


def markdown(r: dict, a) -> str:
    tiers = list(r)
    cases = [row["case"] for row in r[tiers[0]]["rows"]]
    lines = ["# SimAtlas performance", "",
             f"Measured with `python scripts/bench.py --tiers {a.tiers}{' --steps ' + str(a.steps) if a.steps else ''} --md docs/PERFORMANCE.md`",
             "in a Linux cloud container. **cold** = first call (memory-mapped reads,",
             "derived arrays); **warm** = the engine's response cache cleared, the store's own caches kept (what a",
             "view pays when it comes back to a state). MB = encoded response size sent over the JS bridge.", ""]
    lines += [f"- **{t}**: {r[t]['summary'].split(': ', 1)[1]}" for t in tiers]
    lines += ["", "| Call | " + " | ".join(f"{t} cold | {t} warm | {t} MB" for t in tiers) + " |",
              "|---|" + "---:|" * (3 * len(tiers))]
    for c in cases:
        cells = []
        for t in tiers:
            row = next(x for x in r[t]["rows"] if x["case"] == c)
            cells += [f"{row['cold']:.1f}", f"{row['warm']:.1f}", f"{row['mb']:.2f}"] if "error" not in row else ["err", "", ""]
        lines.append(f"| {c} | " + " | ".join(cells) + " |")
    lines += ["", "Per-step calls (map, section and 3D values) are what playing through time costs; the map also",
              "prefetches the next step while playing. Large tiers are built with fewer report steps (`--steps`):",
              "per-step costs do not depend on the number of steps.", "",
              "Frontend: the 3D CPU renderer draws about 108 k faces in ~25 ms (M) and 14 k in ~10 ms (Reek) per",
              "frame, at half resolution while dragging. 3D geometry is sent as 16-bit quantised corners.", "",
              "Heavier calls: `region_inplace` for a cell-based region property (pore volume x saturation at up to",
              "48 steps) and `crm_fit` (once per run, cached)."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
