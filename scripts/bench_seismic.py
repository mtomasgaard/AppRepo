"""Benchmark of the seismic engine, methods "1d" and "psf" (``logatlas.seismic``).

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

Method psf (``--method psf``, writes ``bench_psf_<date>.json``): lattices 100 x 100 and 316 x 316 at
25 m, 50 and 150 layers, the same 3 stacks, max dip 45 deg (taper 5), angle stretch on and off, double
precision, Numba on (numpy reference at 1e4 traces); plus single precision, the 1d method on the same
model for comparison, and a 1000 x 1000 lattice x 50 layers (1e6 traces) for the memory plan. Every
case runs in its own process: ``peak_rss_gb`` is that process's peak resident memory during
``synthesize`` (the high-water mark is reset after the model is built and the kernels are warm; it
includes the model arrays and the output), ``model_gb`` the bytes of vp, vs, rho and the interfaces.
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


# ------------------------------------------------------------------------------------------ psf
def _rss_gb(key: str) -> float | None:
    try:
        for line in open("/proc/self/status"):
            if line.startswith(key):
                return round(int(line.split()[1]) / 1024 ** 2, 3)
    except OSError:
        pass
    return None


def psf_case(spec: dict) -> dict:
    """One psf (or 1d) case, run in this process; returns the record."""
    os.environ["LOGATLAS_NUMBA"] = "1" if spec["numba"] else "0"
    w = seis.Wavelet.ricker(30.0)
    ill = seis.Illumination(max_dip=45.0, taper=5.0, precision=spec.get("precision", "double"))
    method = spec.get("method", "psf")
    kw = dict(stacks=STACKS, n_q=3, angle_stretch=spec["angle_stretch"], dt=0.004, method=method)
    if method == "psf":
        kw["psf"] = ill
    seis.synthesize(model(400, 10, 1), w, **kw)  # warm: load the kernels, touch every path
    e = model(spec["traces"], spec["layers"], spec["elements"])
    model_gb = sum(a.nbytes for a in (e.vp, e.vs, e.rho, e.geom.zi)) / 1024 ** 3
    try:  # reset the peak-RSS high-water mark (Linux)
        with open("/proc/self/clear_refs", "w") as fh:
            fh.write("5")
        reset = True
    except OSError:
        reset = False
    rss0 = _rss_gb("VmRSS")
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        t0 = time.perf_counter()
        out = seis.synthesize(e, w, **kw)
        total = time.perf_counter() - t0
    import resource

    peak = _rss_gb("VmHWM") if reset else resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2
    r = out.report
    rec = {"method": method, "precision": "double", **spec}
    rec.update({"traces": e.ntr, "lattice": list(e.geom.shape), "interfaces": e.nk + 1, "stacks": len(STACKS),
                "n_q": 3, "dt": 0.004, "samples": int(out.axis.size),
                "seconds_total": round(total, 3), "seconds_per_element": round(total / e.n_elements, 3),
                "timings": r["timings"], "model_gb": round(model_gb, 3), "output_gb": round(out.data.nbytes / 1024 ** 3, 3),
                "rss_before_gb": rss0, "peak_rss_gb": peak, "peak_is_during_synthesize": reset,
                "kernels": r["kernels"]})
    if method == "psf":
        p = r["psf"]
        rec["psf"] = {k: p[k] for k in ("velocity_m_s", "padded_lattice", "period_s", "n_time", "n_freq", "f_band_hz",
                                        "passes", "freq_block", "spectra_bytes_per_pass", "lateral_sampling")}
    return rec


def psf_main(a) -> None:
    env = environment()
    cases = []
    traces = [2_000] if a.quick else [10_000, 100_000]
    layers = [50] if a.quick else [50, 150]
    for ntr in traces:
        for nk in layers:
            for stretch in (True, False):
                cases.append({"case": "psf", "traces": ntr, "layers": nk, "angle_stretch": stretch, "numba": True,
                              "elements": 2})
                if ntr <= a.numpy_max_traces:
                    cases.append({"case": "psf numpy reference", "traces": ntr, "layers": nk,
                                  "angle_stretch": stretch, "numba": False, "elements": 1})
    if not a.quick:
        cases.append({"case": "psf single precision", "traces": 100_000, "layers": 150, "angle_stretch": True,
                      "numba": True, "elements": 2, "precision": "single"})
        cases.append({"case": "1d on the same model", "method": "1d", "traces": 100_000, "layers": 150,
                      "angle_stretch": True, "numba": True, "elements": 2})
        for prec in ("double", "single"):
            cases.append({"case": "psf 1e6 traces", "traces": 1_000_000, "layers": 50, "angle_stretch": True,
                          "numba": True, "elements": 1, "precision": prec})
    records = []
    stem = f"bench_psf_{dt.date.today().isoformat()}{'_quick' if a.quick else ''}.json"
    out = a.out or REPO / "docs" / "seismic" / "bench" / stem
    out.parent.mkdir(parents=True, exist_ok=True)
    for c in cases:
        res = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--psf-case", json.dumps(c)],
                             cwd=REPO, capture_output=True, text=True)
        if res.returncode != 0:
            print("case failed:", c, res.stderr[-2000:], flush=True)
            continue
        rec = json.loads(res.stdout.strip().splitlines()[-1])
        print(json.dumps({k: rec.get(k) for k in ("case", "traces", "layers", "angle_stretch", "precision",
                                                  "seconds_per_element", "peak_rss_gb")}), flush=True)
        records.append(rec)
        # written after every case: a run cut short keeps what it measured
        out.write_text(json.dumps({"environment": env, "kernels": kernels.status(), "records": records}, indent=1))
    print("wrote", out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="small sizes only")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--method", choices=("1d", "psf"), default="1d")
    ap.add_argument("--psf-case", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--numpy-max-traces", type=int, default=10_000,
                    help="largest trace count run with the numpy path (it is the reference, ~30x slower)")
    a = ap.parse_args()
    if a.psf_case is not None:
        print(json.dumps(psf_case(json.loads(a.psf_case))))
        return
    if a.method == "psf":
        psf_main(a)
        return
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
