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

Step 5 (``--suite step5``, writes ``bench_step5_<date>.json``): 1e6 traces, 1 / 2 / 4 threads, 4
one-thread processes, chunk, psf passes, the Drogon grid with 10 realisations x 4 steps
(docs/seismic/performance.md). A new machine: ``--only 1d_1e5x150_threads1,psf_1e5x150_threads1,
1d_1e5x150_allcores,psf_1e5x150_allcores`` (~2 minutes; ``_only`` file). On Windows and macOS the
high-water mark cannot be reset, so ``peak_rss_gb`` there is the whole process's peak
(``peak_is_during_synthesize`` false).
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


def model(ntr: int, nk: int, n_el: int, seed: int = 0, changed: float | None = None, dtype=np.float64):
    """Random layered model, ``n_el`` batch elements along a step axis. Without ``changed`` every
    element is independent; with it, each step changes the reservoir properties of that fraction of
    the columns (the rest is copied from the previous step). ``dtype``: of vp, vs, rho (float32 as a
    simulator export; the engine works in float64 per chunk); the same draws either way."""
    rng = np.random.default_rng(seed)
    ni = int(round(np.sqrt(ntr)))
    nj = ntr // ni
    shape = (n_el, ni, nj, nk)
    vp = rng.uniform(2400, 3400, shape).astype(dtype, copy=False)
    if changed is not None:
        vp[:] = vp[0]
        for s in range(1, n_el):
            vp[s] = vp[s - 1]
            m = rng.random((ni, nj)) < changed
            vp[s][m] *= rng.uniform(0.97, 1.03, (int(m.sum()), nk))
    vs = vp / rng.uniform(1.6, 2.1, shape[1:]).astype(dtype, copy=False)
    rho = rng.uniform(2.1, 2.5, shape[1:]).astype(dtype, copy=False)
    hmean = 300.0 / nk  # a 300 m thick reservoir interval
    h = rng.uniform(0.2 * hmean, 1.8 * hmean, (ni, nj, nk))
    zi = np.empty((ni, nj, nk + 1))  # 2000 + [0, cumsum(h)], built in place (1e6 x 300: 2.4 GB each)
    zi[..., 0] = 0.0
    np.cumsum(h, axis=-1, out=zi[..., 1:])
    del h
    zi += 2000.0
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
        mem = _windows_memory_gb()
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
        if subprocess.run(["git", "status", "--porcelain", "--", "logatlas", "scripts"], cwd=REPO,
                          capture_output=True, text=True).stdout.strip():
            commit += " + uncommitted changes"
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


def _windows_memory_gb() -> float | None:
    """Installed memory on Windows (GlobalMemoryStatusEx), None elsewhere or on failure."""
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32)] + [
                (n, ctypes.c_uint64) for n in ("total", "avail", "page_total", "page_avail", "virt_total",
                                               "virt_avail", "ext_avail")]

        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return round(m.total / 1024 ** 3, 1)
    except (AttributeError, OSError):
        pass
    return None


def _peak_rss_gb(reset: bool) -> float | None:
    """Peak resident memory of this process (GB). Linux: VmHWM, reset before the timed call when ``reset``;
    elsewhere the peak since the process started (model build and warm-up included): ``ru_maxrss`` on
    macOS, the peak working set on Windows."""
    if reset or sys.platform.startswith("linux"):
        return _rss_gb("VmHWM")
    try:
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 3, 3)  # bytes on macOS
    except ImportError:
        pass
    try:  # Windows: GetProcessMemoryInfo -> PeakWorkingSetSize
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                               "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                               "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        if k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return round(c.PeakWorkingSetSize / 1024 ** 3, 3)
    except (AttributeError, OSError):
        pass
    return None


def psf_case(spec: dict) -> dict:
    """One psf (or 1d) case, run in this process; returns the record."""
    os.environ["LOGATLAS_NUMBA"] = "1" if spec["numba"] else "0"
    w = seis.Wavelet.ricker(30.0)
    ill = seis.Illumination(max_dip=45.0, taper=5.0, precision=spec.get("precision", "double"),
                            memory_gb=spec.get("memory_gb", 4.0))
    method = spec.get("method", "psf")
    kw = dict(stacks=STACKS, n_q=3, angle_stretch=spec["angle_stretch"], dt=0.004, method=method,
              chunk=spec.get("chunk", 16384))
    if method == "psf":
        kw["psf"] = ill
    seis.synthesize(model(400, 10, 1), w, **kw)  # warm: load the kernels, touch every path
    e = model(spec["traces"], spec["layers"], spec["elements"], dtype=np.dtype(spec.get("model_dtype", "float64")))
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
    peak = _peak_rss_gb(reset)
    r = out.report
    rec = {"method": method, "precision": "double", **spec}
    try:
        import numba

        rec["numba_threads"] = numba.get_num_threads()
    except ImportError:
        pass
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


# ------------------------------------------------------------------------------------------ step 5: large runs
def estimate_gb(spec: dict) -> float:
    """Rough peak memory of a case (GB), to skip what cannot fit: model arrays, output, and for psf the
    spectra of one stack pass (3 sub-angles x n_freq x traces) plus the frequency blocks."""
    item = 4 if spec.get("model_dtype") == "float32" else 8
    ntr, nk = spec["traces"], spec["layers"]
    model_b = 3 * spec["elements"] * ntr * nk * item + ntr * (nk + 1) * 8
    out_b = spec["elements"] * 3 * ntr * 100 * 4
    chunk_b = 16384 * (nk + 2) * 8 * 12
    spec_b = 0
    if spec.get("method", "psf") == "psf":
        per_set = 100 * ntr * (8 if spec.get("precision") == "single" else 16)
        sets = 9 if 9 * per_set <= spec.get("memory_gb", 4.0) * 1024 ** 3 else 3  # one pass, or one per stack
        spec_b = sets * per_set + 0.6 * 1024 ** 3
    return (model_b + out_b + chunk_b + spec_b) / 1024 ** 3 + 0.6


def drogon_case(spec: dict) -> dict:
    """Drogon demo size (12.5 m lattice, 485070 traces, 92 segments), ``realisations`` x 4 steps streamed
    through ``batch_callback`` (40 cubes would not fit in memory): total time, time per realisation-step.
    Realisation r scales porosity by 0.95 + 0.1 r / (n - 1) (the demo's waterflood and illustrative rock
    physics); ``pressure=False`` keeps the pore pressure constant (only saturation changes: the
    unchanged-trace skip then has something to skip)."""
    os.environ["LOGATLAS_NUMBA"] = "1"
    sys.path.insert(0, str(REPO / "scripts"))
    import warnings

    import seismic_demo_4d as demo

    t0 = time.perf_counter()
    grid, phi, fac = demo.read_grid()
    coords, zcorn = seis.geometry.xtgeo_arrays(grid)
    x, y, z = demo.cell_centres(coords, zcorn)
    sw, dp = demo.scenario(x, y, z, np.isin(fac, [1, 2, 11, 12]))
    if not spec["pressure"]:
        dp = np.zeros_like(dp)
    nr = spec["realisations"]
    arrs = [[], [], []]
    for r in range(nr):
        f = 0.95 + 0.1 * r / max(nr - 1, 1)
        for i, a in enumerate(demo.rock_physics(phi * f, fac, sw, dp)):
            arrs[i].append(np.moveaxis(a, -1, 0))
    vp, vs, rho = (np.ascontiguousarray(np.stack(a)) for a in arrs)  # (realisation, step, ni, nj, nk)
    t_inputs = time.perf_counter() - t0
    t0 = time.perf_counter()
    lat = seis.Lattice.covering(coords, zcorn, 12.5)
    geom = seis.TraceGeometry.from_xtgeo(grid, lattice=lat)
    t_geom = time.perf_counter() - t0
    earth = seis.Earth(geom, vp, vs, rho, above=(2700, 1250, 2.35), below=(3300, 1700, 2.45), active=geom.active,
                       fill="copy", v_overburden=2200.0, step_axis=1)
    w = seis.Wavelet.ricker(30.0)
    kw = dict(stacks=[(5, 25)], dt=0.004, timeshift=True, skip_unchanged=spec["skip_unchanged"],
              method=spec["method"])
    if spec["method"] == "psf":
        kw["psf"] = seis.Illumination(max_dip=30.0, taper=5.0)
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", seis.SeismicWarning)
        seis.synthesize(model(400, 10, 1), w, stacks=[(5, 25)], dt=0.004)  # warm
        try:
            with open("/proc/self/clear_refs", "w") as fh:
                fh.write("5")
            reset = True
        except OSError:
            reset = False
        t0 = time.perf_counter()
        out = seis.synthesize(earth, w, batch_callback=lambda idx, cube, *rest: seen.append(idx), **kw)
        total = time.perf_counter() - t0
    r = out.report
    n_el = earth.n_elements
    return {**spec, "traces": earth.ntr, "segments": earth.nk, "elements": n_el, "elements_seen": len(seen),
            "samples": int(r["window"]["n"]), "seconds_inputs_and_rock_physics": round(t_inputs, 2),
            "seconds_geometry": round(t_geom, 2), "seconds_synthesize": round(total, 2),
            "seconds_per_element": round(total / n_el, 3), "seconds_per_realisation_4_steps": round(total / nr, 2),
            "counts": r["counts"], "timings": r["timings"], "peak_rss_gb": _peak_rss_gb(reset), "kernels": r["kernels"],
            "peak_is_during_synthesize": reset}


def step5_cases(quick: bool) -> list[dict]:
    """The large runs of step 5 (docs/seismic/performance.md)."""
    if quick:
        return [{"id": "1d_2e3x50", "method": "1d", "traces": 2_000, "layers": 50, "elements": 1,
                 "angle_stretch": True, "numba": True},
                {"id": "psf_2e3x50_t1", "method": "psf", "traces": 2_000, "layers": 50, "elements": 1,
                 "angle_stretch": True, "numba": True, "threads": 1}]
    c = []
    for nk in (150, 300):
        c.append({"id": f"1d_1e6x{nk}", "method": "1d", "traces": 1_000_000, "layers": nk, "elements": 1,
                  "angle_stretch": True, "numba": True, "model_dtype": "float32"})
    for prec in ("double", "single"):
        c.append({"id": f"psf_1e6x150_{prec}", "method": "psf", "traces": 1_000_000, "layers": 150, "elements": 1,
                  "angle_stretch": True, "numba": True, "precision": prec, "model_dtype": "float32"})
    c.append({"id": "psf_1e6x150_single_1pass", "method": "psf", "traces": 1_000_000, "layers": 150, "elements": 1,
              "angle_stretch": True, "numba": True, "precision": "single", "model_dtype": "float32", "memory_gb": 8.0})
    for th in (1, 2, 4):
        c.append({"id": f"1d_1e5x150_threads{th}", "method": "1d", "traces": 100_000, "layers": 150, "elements": 2,
                  "angle_stretch": True, "numba": True, "threads": th})
        c.append({"id": f"psf_1e5x150_threads{th}", "method": "psf", "traces": 100_000, "layers": 150,
                  "elements": 1, "angle_stretch": True, "numba": True, "threads": th})
    for ch in (2048, 65536):  # traces per layer-build block (default 16384: the threads4 cases)
        c.append({"id": f"1d_1e5x150_chunk{ch}", "method": "1d", "traces": 100_000, "layers": 150, "elements": 2,
                  "angle_stretch": True, "numba": True, "chunk": ch})
        c.append({"id": f"psf_1e5x150_chunk{ch}", "method": "psf", "traces": 100_000, "layers": 150,
                  "elements": 1, "angle_stretch": True, "numba": True, "chunk": ch})
    for passes, mem in ((1, 8.0), (3, 0.5)):  # all stacks in one pass vs one stack per pass (memory_gb)
        c.append({"id": f"psf_1e5x150_passes{passes}", "method": "psf", "traces": 100_000, "layers": 150,
                  "elements": 1, "angle_stretch": True, "numba": True, "memory_gb": mem})
    # a new machine (performance.md, recipe; only with --only): every core, NUMBA_NUM_THREADS if set
    th_all = int(os.environ.get("NUMBA_NUM_THREADS") or os.cpu_count() or 1)
    c.append({"id": "1d_1e5x150_allcores", "method": "1d", "traces": 100_000, "layers": 150, "elements": 2,
              "angle_stretch": True, "numba": True, "threads": th_all, "on_request": True})
    c.append({"id": "psf_1e5x150_allcores", "method": "psf", "traces": 100_000, "layers": 150, "elements": 1,
              "angle_stretch": True, "numba": True, "threads": th_all, "on_request": True})
    # throughput: 4 one-thread processes at once (each its own element) vs one 4-thread process (threads4)
    c.append({"id": "1d_1e5x150_4procs_x_1thread", "method": "1d", "traces": 100_000, "layers": 150, "elements": 2,
              "angle_stretch": True, "numba": True, "threads": 1, "concurrent": 4})
    c.append({"id": "psf_1e5x150_4procs_x_1thread", "method": "psf", "traces": 100_000, "layers": 150, "elements": 1,
              "angle_stretch": True, "numba": True, "threads": 1, "concurrent": 4})
    for pressure in (True, False):
        for skip in (True, False):
            c.append({"id": f"drogon_1d_10x4_{'pressure' if pressure else 'saturation_only'}_skip{int(skip)}",
                      "drogon": True, "method": "1d", "realisations": 10, "pressure": pressure, "skip_unchanged": skip})
    c.append({"id": "drogon_psf_10x4_pressure_skip1", "drogon": True, "method": "psf", "realisations": 10,
              "pressure": True, "skip_unchanged": True})
    return c


def step5_main(a) -> None:
    """Every case in its own process (threads set before Numba loads; peak memory per case); the JSON is
    rewritten after every case, and ``--resume`` skips the ids already in it (the machine may restart)."""
    tag = "_quick" if a.quick else ("_only" if a.only and not a.resume else "")  # --only never overwrites a full run
    out = a.out or REPO / "docs" / "seismic" / "bench" / f"bench_step5_{dt.date.today().isoformat()}{tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    records, env = [], environment()
    if a.resume and out.exists():
        old = json.loads(out.read_text())
        records, env = old["records"], old.get("environment", env)
    done = {r["id"] for r in records}
    mem_gb = env.get("memory_gb") or 0.0
    only = set(a.only.split(",")) if a.only else None
    for c in step5_cases(a.quick):
        if c["id"] in done or (only and c["id"] not in only) or (c.get("on_request") and not only):
            continue
        if not c.get("drogon"):
            est = estimate_gb(c)
            if mem_gb and est > 0.85 * mem_gb:
                rec = {**c, "skipped": f"estimated peak {est:.1f} GB > 85 % of {mem_gb} GB"}
                print(json.dumps(rec), flush=True)
                records.append(rec)
                out.write_text(json.dumps({"environment": env, "kernels": kernels.status(), "records": records}, indent=1))
                continue
        th = str(c.get("threads", os.cpu_count() or 1))
        sub_env = {**os.environ, "NUMBA_NUM_THREADS": th, "OMP_NUM_THREADS": th, "OPENBLAS_NUM_THREADS": th,
                   "MKL_NUM_THREADS": th}
        t0 = time.perf_counter()
        if c.get("concurrent"):  # n processes started together, each the whole case on its own
            spec = {k: v for k, v in c.items() if k != "concurrent"}
            procs = [subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--case", json.dumps(spec)],
                                      cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=sub_env)
                     for _ in range(c["concurrent"])]
            outs = [pr.communicate() for pr in procs]
            wall = time.perf_counter() - t0
            if any(pr.returncode for pr in procs):
                rec = {**c, "failed": " | ".join(o[1][-500:] for o in outs if o[1])}
            else:
                subs = [json.loads(o[0].strip().splitlines()[-1]) for o in outs]
                per = [r["seconds_per_element"] for r in subs]
                n_el = sum(r["elements"] for r in subs)
                rec = {**c, "processes": subs, "seconds_per_element_each": per,
                       "synthesize_seconds_max": max(r["seconds_total"] for r in subs),
                       "elements_total": n_el,
                       "throughput_seconds_per_element": round(max(r["seconds_total"] for r in subs) / n_el, 3),
                       "peak_rss_gb_sum": round(sum(r["peak_rss_gb"] for r in subs), 2)}
            rec["wall_s_incl_model_build"] = round(wall, 1)
            print(json.dumps({k: rec.get(k) for k in ("id", "seconds_per_element_each", "throughput_seconds_per_element",
                                                      "peak_rss_gb_sum", "failed")}), flush=True)
            records.append(rec)
            out.write_text(json.dumps({"environment": env, "kernels": kernels.status(), "records": records}, indent=1))
            continue
        res = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--case", json.dumps(c)], cwd=REPO,
                             capture_output=True, text=True, env=sub_env)
        if res.returncode != 0:
            rec = {**c, "failed": res.stderr[-1500:], "returncode": res.returncode}
        else:
            rec = json.loads(res.stdout.strip().splitlines()[-1])
            rec["id"] = c["id"]
            if not c.get("drogon"):
                rec["estimated_peak_gb"] = round(estimate_gb(c), 2)
        rec["wall_s_incl_model_build"] = round(time.perf_counter() - t0, 1)
        print(json.dumps({k: rec.get(k) for k in ("id", "seconds_per_element", "seconds_total", "seconds_synthesize",
                                                  "peak_rss_gb", "failed")}), flush=True)
        records.append(rec)
        out.write_text(json.dumps({"environment": env, "kernels": kernels.status(), "records": records}, indent=1))
    print("wrote", out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="small sizes only")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--method", choices=("1d", "psf"), default="1d")
    ap.add_argument("--psf-case", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--case", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--suite", choices=("step5",), default=None,
                    help="step5: 1e6-trace runs, thread scaling, Drogon 10 realisations x 4 steps (bench_step5_<date>.json)")
    ap.add_argument("--resume", action="store_true", help="step5: keep the records already in the output file")
    ap.add_argument("--only", default=None, help="step5: comma-separated case ids")
    ap.add_argument("--numpy-max-traces", type=int, default=10_000,
                    help="largest trace count run with the numpy path (it is the reference, ~30x slower)")
    a = ap.parse_args()
    if a.psf_case is not None:
        print(json.dumps(psf_case(json.loads(a.psf_case))))
        return
    if a.case is not None:
        spec = json.loads(a.case)
        print(json.dumps(drogon_case(spec) if spec.get("drogon") else psf_case(spec)))
        return
    if a.suite == "step5":
        step5_main(a)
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
