"""Benchmark of the seismic engine, method "1d" (``logatlas.seismic``).

What it measures: wall time of ``synthesize`` per batch element (one realisation at one time step)
for synthetic layered models of ``traces`` x ``layers`` with 3 angle stacks, Numba kernels on and
off, angle stretch on (the default: one synthesis per Gauss-Legendre sub-angle) and off (R averaged
over the sub-angles first: one synthesis per stack); and a 4D case where only part of the columns
change between time steps (the unchanged-trace skip). Rates:

* placements/s = traces x interfaces x stacks x syntheses-per-stack / synthesis seconds; one
  placement adds one reflection coefficient's wavelet to a trace (``taps`` output samples each);
* zoeppritz/s = traces x interfaces x stacks x sub-angles / reflectivity seconds.

Why: the user runs many realisations x time steps; this gives seconds per realisation-step for a
given grid size, so a run time can be budgeted (docs/seismic/methods.md, "Performance").

How: ``.venv/bin/python scripts/bench_seismic.py`` (``--quick`` for a smoke run); writes
``docs/seismic/bench/bench_<date>.json`` with the environment (cores, memory, library versions,
Numba threading layer) and every configuration's numbers.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import logatlas.seismic as seis  # noqa: E402
from logatlas import kernels  # noqa: E402

STACKS = [(5, 15), (15, 25), (25, 35)]


def model(ntr: int, nk: int, n_el: int, seed: int = 0, changed: float | None = None):
    """Random layered model, ``n_el`` batch elements along a step axis. Without ``changed`` every
    element is independent; with it, each step changes the reservoir properties of that fraction of
    the columns (the rest is copied from the previous step)."""
    rng = np.random.default_rng(seed)
    ni = int(round(np.sqrt(ntr)))
    nj = ntr // ni
    shape = (n_el, ni, nj, nk)
    vp = rng.uniform(2400, 3400, shape)
    if changed is not None:
        vp[:] = vp[0]
        for s in range(1, n_el):
            vp[s] = vp[s - 1]
            m = rng.random((ni, nj)) < changed
            vp[s][m] *= rng.uniform(0.97, 1.03, (int(m.sum()), nk))
    vs = vp / rng.uniform(1.6, 2.1, shape[1:])
    rho = rng.uniform(2.1, 2.5, shape[1:])
    hmean = 300.0 / nk  # a 300 m thick reservoir interval
    h = rng.uniform(0.2 * hmean, 1.8 * hmean, (ni, nj, nk))
    zi = 2000.0 + np.concatenate([np.zeros((ni, nj, 1)), np.cumsum(h, axis=-1)], axis=-1)
    geom = seis.TraceGeometry.from_interfaces(zi, 25.0, 25.0)
    return seis.Earth(geom, vp, vs, rho, above=(2300, 1000, 2.2), below=(3900, 2100, 2.55),
                      v_overburden=2000.0, step_axis=0)


def run(earth, stretch: bool, dt_s: float, n_q: int = 3) -> dict:
    w = seis.Wavelet.ricker(30.0)
    t0 = time.perf_counter()
    out = seis.synthesize(earth, w, stacks=STACKS, n_q=n_q, angle_stretch=stretch, dt=dt_s)
    total = time.perf_counter() - t0
    r = out.report
    n_el = earth.n_elements
    ntr, ni = earth.ntr, earth.nk + 1
    computed = r["counts"]["traces_computed"]
    syn = n_q if stretch else 1
    tm = r["timings"]
    lo, hi = w.support
    taps = (hi - lo) / dt_s
    return {
        "seconds_total": round(total, 3),
        "seconds_per_element": round(total / n_el, 4),
        "timings": tm,
        "traces_computed": computed, "traces_copied": r["counts"]["traces_copied"],
        "placements": computed * ni * len(STACKS) * syn,
        "placements_per_s": round(computed * ni * len(STACKS) * syn / max(tm["synthesis_s"], 1e-9), 1),
        "zoeppritz_per_s": round(computed * ni * len(STACKS) * n_q / max(tm["reflectivity_s"], 1e-9), 1),
        "taps_per_placement_unstretched": round(taps, 2),
        "samples": int(out.axis.size), "kernels": r["kernels"],
    }


def environment() -> dict:
    mem = None
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal"):
                mem = round(int(line.split()[1]) / 1024 ** 2, 1)
    except OSError:
        pass
    cpu = platform.processor()
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    import numba
    import scipy

    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True,
                                text=True).stdout.strip()
    except OSError:
        commit = None
    k = kernels.require("seismic")
    layer = None
    if k is not None:
        try:
            layer = numba.threading_layer()
        except Exception:  # noqa: BLE001 - only known after a parallel kernel ran
            layer = None
    return {"date": dt.datetime.now().isoformat(timespec="seconds"), "commit": commit, "cpu": cpu,
            "cores": os.cpu_count(), "memory_gb": mem, "python": platform.python_version(),
            "numpy": np.__version__, "scipy": scipy.__version__, "numba": numba.__version__,
            "numba_threads": numba.get_num_threads(), "numba_threading_layer": layer,
            "command": " ".join([".venv/bin/python"] + [Path(sys.argv[0]).as_posix()] + sys.argv[1:])}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="small sizes only")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--numpy-max-traces", type=int, default=10_000,
                    help="largest trace count run with the numpy path (it is the reference, ~30x slower)")
    a = ap.parse_args()
    traces = [2_000] if a.quick else [10_000, 100_000]
    layers = [50] if a.quick else [50, 150]
    env = environment()
    records = []
    w = seis.Wavelet.ricker(30.0)
    # warm: compile / load the kernels and touch every code path once
    seis.synthesize(model(400, 10, 1), w, stacks=STACKS, dt=0.004)
    for ntr in traces:
        for nk in layers:
            for numba_on in (True, False):
                if not numba_on and ntr > a.numpy_max_traces:
                    continue
                os.environ["LOGATLAS_NUMBA"] = "1" if numba_on else "0"
                n_el = 2 if numba_on else 1
                e = model(ntr, nk, n_el)
                for stretch in (True, False):
                    rec = {"case": "independent elements", "traces": e.ntr, "layers": nk, "interfaces": nk + 1,
                           "stacks": len(STACKS), "n_q": 3, "angle_stretch": stretch, "dt": 0.004,
                           "elements": n_el, "numba": numba_on}
                    rec.update(run(e, stretch, 0.004))
                    print(json.dumps({k: rec[k] for k in ("traces", "layers", "numba", "angle_stretch",
                                                          "seconds_per_element", "placements_per_s",
                                                          "zoeppritz_per_s")}), flush=True)
                    records.append(rec)
    os.environ["LOGATLAS_NUMBA"] = "1"
    if not a.quick:
        # dt = 2 ms: twice the taps per placement
        e = model(100_000, 150, 1)
        rec = {"case": "dt 2 ms", "traces": e.ntr, "layers": 150, "interfaces": 151, "stacks": 3, "n_q": 3,
               "angle_stretch": True, "dt": 0.002, "elements": 1, "numba": True}
        rec.update(run(e, True, 0.002))
        print(json.dumps({k: rec[k] for k in ("case", "seconds_per_element", "placements_per_s")}), flush=True)
        records.append(rec)
        # 4D: 5 time steps, 20 % of the columns change per step
        e = model(100_000, 150, 5, changed=0.2)
        rec = {"case": "4D, 20 % of columns change per step", "traces": e.ntr, "layers": 150, "interfaces": 151,
               "stacks": 3, "n_q": 3, "angle_stretch": True, "dt": 0.004, "elements": 5, "numba": True}
        rec.update(run(e, True, 0.004))
        print(json.dumps({k: rec[k] for k in ("case", "seconds_per_element", "traces_copied")}), flush=True)
        records.append(rec)
    out = a.out or REPO / "docs" / "seismic" / "bench" / f"bench_{dt.date.today().isoformat()}{'_quick' if a.quick else ''}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"environment": env, "kernels": kernels.status(), "records": records}, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
