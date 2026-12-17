"""Write a synthetic field store: python scripts/make_synthetic.py --tier M --out /data/M.simatlas"""
import argparse
import time

from simatlas import synth

ap = argparse.ArgumentParser()
ap.add_argument("--tier", default="S", choices=list(synth.TIERS))
ap.add_argument("--out", required=True)
ap.add_argument("--runs", type=int)
ap.add_argument("--steps", type=int)
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
t0 = time.time()
synth.make(a.out, a.tier, runs=a.runs, nsteps=a.steps, seed=a.seed,
           progress=lambda s, f: print(f"{time.time() - t0:7.1f}s {s} {f:.0%}", flush=True))
print(f"done in {time.time() - t0:.1f}s -> {a.out}")
