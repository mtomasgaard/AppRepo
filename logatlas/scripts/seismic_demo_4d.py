"""4D seismic demo on the Drogon sample grid (``data/drogon/grid``): methods 1d and psf, base + 3 monitors.

What it shows: the whole workflow on a real corner-point grid (rotated, faulted, strongly inclined pillars,
pinched-out inactive cells) from property arrays shaped like a converted simulation model,
``(ni, nj, nk, n_steps)``, to angle stacks, 4D differences and time shifts.

Everything between the grid and vp / vs / rho is MADE UP for the demo and is not Drogon's:

* scenario: oil above an oil-water contact at 1700 m, water injected at the positions of wells A-5 and A-6;
  the flooded zone (Sw 0.15 -> 0.75 in the sands above the contact) grows to 600 / 1100 / 1600 m around each,
  and the pore pressure rises by up to 4 / 6 / 7 MPa (Gaussian, 2.5 km);
* rock physics (deliberately simple, illustrative only): sands (channel, crevasse, shoreface facies) by
  Gassmann fluid substitution on a Krief-type dry frame ``K_dry = K_min (1 - phi)^(4.5 / (1 - phi))`` (same
  factor for mu), softened by 1 % per MPa of pore-pressure rise, mineral K 37, mu 44 GPa, 2.65 g/cc, brine
  K 2.8 GPa 1.03 g/cc, oil K 1.0 GPa 0.78 g/cc (Wood's mix); floodplain / offshore shale 2900 / 1350 m/s,
  2.40 g/cc; coal 2400 / 1100, 1.45; calcite 5200 / 2800, 2.65. The user's own rock-physics model replaces
  :func:`rock_physics`; nothing else changes. The exponent 4.5 (Krief's own is 3) makes the high-porosity
  sands soft: oil-bearing upper-shoreface sand (porosity up to 0.38) reaches Vp 1850-2010 m/s, so on the
  calcite stringers its critical angle is 20.9-22.7 deg, inside the 5-25 deg stack - the post-critical and
  near-critical interfaces in the run report (step-6 review: units, Gassmann and Wood checked; plausible for
  a soft sand on a cemented stringer, but at the soft end for 1.7 km).

Seismic: a lattice of 12.5 m covering the grid (rotated with it), exact vertical traces through the
corner-point cells, one stack 5-25 deg (3 sub-angles, stretched), 30 Hz Ricker, 4 ms, exact Zoeppritz, time
shifts; psf with max dip 30 deg + 5 deg taper. ``--check-pillars`` also runs the base in 1d with
``pillars="vertical"`` (each trace's column fixed at the grid's mean depth) and records how far it is from the
exact geometry.

Run: ``.venv/bin/python scripts/seismic_demo_4d.py`` (1.5-2 minutes on 4 cores, 11.4 GB peak). Writes
``docs/seismic/img/demo4d_sections.png``, ``docs/seismic/img/demo4d_maps.png`` and the run record
``docs/seismic/bench/demo4d_<date>.json`` (timings, sizes, environment, the pillar check).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import logatlas.seismic as seis  # noqa: E402
from logatlas.seismic import gridmap  # noqa: E402

GRID = REPO / "data" / "drogon" / "grid"
IMG = REPO / "docs" / "seismic" / "img"
BENCH = REPO / "docs" / "seismic" / "bench"
SEIS = "RdBu_r"  # seismic and signed quantities: diverging, symmetric limits, light neutral at zero
SEQ = "Purples"  # magnitudes
W_IN, DPI = 4.8, 250  # 1200 px wide: 400 px at 3x on a phone
INJECTORS = {"A-5": (461519.21, 5935692.65), "A-6": (461292.70, 5931883.30)}  # well positions (trajectories)
OWC = 1700.0
STEPS = 4
GAIN = 5  # the 4D difference is drawn 5 times stronger than base and monitor
plt.rcParams.update({"font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "xtick.labelsize": 7.5,
                     "ytick.labelsize": 7.5, "axes.spines.top": False, "axes.spines.right": False})


# ------------------------------------------------------------------------------------------ inputs
def read_grid():
    import xtgeo

    grid = xtgeo.grid_from_file(str(GRID / "geogrid.roff"))
    phi = np.ma.filled(xtgeo.gridproperty_from_file(str(GRID / "geogrid--phit.roff"), grid=grid).values.astype(float),
                       np.nan)
    fac = np.ma.filled(xtgeo.gridproperty_from_file(str(GRID / "geogrid--facies.roff"), grid=grid).values.astype(float),
                       np.nan)
    return grid, phi, fac


def cell_centres(coords, zcorn):
    """x, y, z of every cell centre (mean of its 8 corners, each on its pillar), (ni, nj, nk)."""
    nk = zcorn.shape[2] - 1
    X = np.empty((zcorn.shape[0] - 1, zcorn.shape[1] - 1, nk + 1))
    Y, Z = np.empty_like(X), np.empty_like(X)
    for k in range(nk + 1):
        cx, cy, cz = gridmap.corners_at(coords, zcorn[:, :, k, :])
        X[..., k], Y[..., k], Z[..., k] = cx.mean(0), cy.mean(0), cz.mean(0)
    return 0.5 * (X[..., :-1] + X[..., 1:]), 0.5 * (Y[..., :-1] + Y[..., 1:]), 0.5 * (Z[..., :-1] + Z[..., 1:])


def scenario(x, y, z, sand):
    """Made-up waterflood: Sw and pore-pressure change (MPa), (ni, nj, nk, n_steps)."""
    d = np.min([np.hypot(x - wx, y - wy) for wx, wy in INJECTORS.values()], axis=0)
    swi, sw_flood = 0.15, 0.75
    oil = sand & (z < OWC)
    sw = np.ones(x.shape + (STEPS,))
    dp = np.zeros(x.shape + (STEPS,))
    for s, (r, p) in enumerate([(0.0, 0.0), (600.0, 4.0), (1100.0, 6.0), (1600.0, 7.0)]):
        front = 0.0 if r == 0 else 0.5 * (1.0 - np.tanh((d - r) / 100.0))
        sw[..., s] = np.where(oil, swi + (sw_flood - swi) * front, 1.0)
        dp[..., s] = p * np.exp(-(d / 2500.0) ** 2)
    return sw, dp


def rock_physics(phi, facies, sw, dp):
    """ILLUSTRATIVE ONLY (see the module docstring): vp, vs (m/s), rho (g/cc), (ni, nj, nk, n_steps). Replace
    this function with your own rock-physics model."""
    K_min, mu_min, rho_min = 37.0, 44.0, 2.65
    K_w, rho_w, K_o, rho_o = 2.8, 1.03, 1.0, 0.78
    sand = np.isin(facies, [1, 2, 11, 12])[..., None]
    ph = np.clip(np.where(np.isfinite(phi) & (phi >= 0), phi, 0.0), 0.0, 0.36)[..., None]
    frame = (1.0 - ph) ** (4.5 / (1.0 - ph)) * (1.0 - 0.01 * dp)
    K_dry, mu = K_min * frame, mu_min * frame
    K_fl = 1.0 / (sw / K_w + (1.0 - sw) / K_o)
    rho_fl = sw * rho_w + (1.0 - sw) * rho_o
    with np.errstate(invalid="ignore", divide="ignore"):  # phi = 0 (non-sand cells): 0 / 0, overwritten below
        K = K_dry + (1.0 - K_dry / K_min) ** 2 / (ph / K_fl + (1.0 - ph) / K_min - K_dry / K_min ** 2)
    rho = (1.0 - ph) * rho_min + ph * rho_fl
    vp = np.sqrt((K + 4.0 / 3.0 * mu) / rho) * 1e3
    vs = np.sqrt(mu / rho) * 1e3
    other = {0: (2900, 1350, 2.40), 10: (2900, 1350, 2.40), 5: (2400, 1100, 1.45), 6: (5200, 2800, 2.65)}
    shape = sw.shape
    vp, vs, rho = (np.broadcast_to(a, shape).copy() for a in (vp, vs, rho))
    for code, (a, b, r) in other.items():
        m = np.broadcast_to((facies == code)[..., None], shape)
        vp[m], vs[m], rho[m] = a, b, r
    bad = ~np.broadcast_to((sand | np.isin(facies, list(other))[..., None]), shape)
    for arr in (vp, vs, rho):
        arr[bad] = np.nan  # undefined cells (none active in Drogon): Earth's fill rule decides
    return vp, vs, rho


# ------------------------------------------------------------------------------------------ attributes
def rms_in_window(diff, t_axis, t0, t1):
    """RMS of ``diff`` (n, nt) between per-trace times t0 and t1."""
    m = (t_axis[None, :] >= t0[:, None]) & (t_axis[None, :] <= t1[:, None])
    num = np.sqrt((np.where(m, diff, 0.0) ** 2).sum(1) / np.maximum(m.sum(1), 1))
    return np.where(m.any(1), num, np.nan)


# ------------------------------------------------------------------------------------------ figures
def fig_sections(res, lat, i_sec, t_lim, path):
    fig, axs = plt.subplots(2, 3, figsize=(W_IN, 3.9), constrained_layout=True, sharex=True, sharey=True)
    lim = None
    for r, name in enumerate(("1d", "psf")):
        d = res[name]["data"]
        base, mon = d[0, 0, i_sec], d[STEPS - 1, 0, i_sec]
        if lim is None:
            lim = float(np.percentile(np.abs(base), 99.5))
        t = res[name]["t"]
        dist = np.arange(lat.ny) * lat.dy / 1e3
        ext = [dist[0], dist[-1], t[-1] * 1e3, t[0] * 1e3]
        panels = ((base, "base"), (mon, "monitor 3"), (GAIN * (mon - base), f"difference x{GAIN}"))
        for c, (img, title) in enumerate(panels):
            ax = axs[r, c]
            im = ax.imshow(img.T, cmap=SEIS, vmin=-lim, vmax=lim, aspect="auto", extent=ext, interpolation="bilinear")
            ax.set_ylim(t_lim[1], t_lim[0])
            if r == 0:
                ax.set_title(title)
            if c == 0:
                ax.set_ylabel(f"{name}\ntwo-way time (ms)")
            if r == 1:
                ax.set_xlabel("km along inline")
    fig.colorbar(im, ax=axs, shrink=0.6, label="amplitude")
    fig.suptitle(f"Drogon, inline {lat.inline0 + i_sec * lat.inline_step}, stack 5-25 deg\n"
                 "illustrative rock physics and waterflood", fontsize=8.5)
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def fig_maps(maps, lat, x, y, sec_xy, path):
    fig, axs = plt.subplots(2, 2, figsize=(W_IN, 4.9), constrained_layout=True, sharex=True, sharey=True)
    xs, ys = (x - x.min()) / 1e3, (y - y.min()) / 1e3
    panels = [("dsw", "Sw change (column max)", SEQ, (0, 0.6), ""), ("rms_1d", "RMS difference, 1d", SEQ, None, ""),
              ("rms_psf", "RMS difference, psf", SEQ, None, ""), ("shift", "time shift below reservoir", SEIS, None, "ms")]
    vmax_rms = float(np.nanpercentile(np.concatenate([maps["rms_1d"].ravel(), maps["rms_psf"].ravel()]), 99.5))
    for ax, (key, title, cmap, lims, unit) in zip(axs.ravel(), panels):
        v = maps[key]
        if key.startswith("rms"):
            lims = (0, vmax_rms)
        if key == "shift":
            m = float(np.nanpercentile(np.abs(v), 99.5))
            lims = (-m, m)
        pm = ax.pcolormesh(xs, ys, v, cmap=cmap, vmin=lims[0], vmax=lims[1], shading="nearest", rasterized=True)
        for wx, wy in INJECTORS.values():
            ax.plot((wx - x.min()) / 1e3, (wy - y.min()) / 1e3, marker="v", color="k", ms=4, ls="none")
        ax.plot((sec_xy[0] - x.min()) / 1e3, (sec_xy[1] - y.min()) / 1e3, color="k", lw=0.8, ls="--")
        ax.set_title(title)
        ax.set_aspect("equal")
        cb = fig.colorbar(pm, ax=ax, shrink=0.8)
        if unit:
            cb.set_label(unit)
    for ax in axs[1]:
        ax.set_xlabel("east (km)")
    for ax in axs[:, 0]:
        ax.set_ylabel("north (km)")
    fig.suptitle("Drogon, monitor 3 - base (triangles: injectors, dashed: section)\n"
                 "illustrative rock physics and waterflood", fontsize=8.5)
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


# ------------------------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dx", type=float, default=12.5, help="lattice spacing (m)")
    ap.add_argument("--no-psf", action="store_true")
    ap.add_argument("--check-pillars", action="store_true", help="also run the base with pillars='vertical'")
    ap.add_argument("--out", type=Path, default=None, help="run record (JSON)")
    a = ap.parse_args()
    T = {}
    t_all = time.perf_counter()

    t0 = time.perf_counter()
    grid, phi, fac = read_grid()
    coords, zcorn = seis.geometry.xtgeo_arrays(grid)
    x, y, z = cell_centres(coords, zcorn)
    sand = np.isin(fac, [1, 2, 11, 12])
    sw, dp = scenario(x, y, z, sand)
    vp4, vs4, rho4 = rock_physics(phi, fac, sw, dp)  # (ni, nj, nk, n_steps): the user's arrays
    T["inputs_and_rock_physics_s"] = time.perf_counter() - t0

    # the user's arrays -> batch dims in front
    vp, vs, rho = (np.ascontiguousarray(np.moveaxis(v, -1, 0)) for v in (vp4, vs4, rho4))

    t0 = time.perf_counter()
    lat = seis.Lattice.covering(coords, zcorn, a.dx)
    geom = seis.TraceGeometry.from_xtgeo(grid, lattice=lat)
    T["geometry_s"] = time.perf_counter() - t0
    earth = seis.Earth(geom, vp, vs, rho, above=(2700, 1250, 2.35), below=(3300, 1700, 2.45), active=geom.active,
                       fill="copy", v_overburden=2200.0, step_axis=0)
    wav = seis.Wavelet.ricker(30.0)
    kw = dict(stacks=[(5, 25)], dt=0.004, timeshift=True)

    res = {}
    for name in ("1d",) + (() if a.no_psf else ("psf",)):
        t0 = time.perf_counter()
        extra = {"method": "psf", "psf": seis.Illumination(max_dip=30.0, taper=5.0)} if name == "psf" else {}
        with warnings.catch_warnings(record=True) as wl:
            warnings.simplefilter("always", seis.SeismicWarning)
            out = seis.synthesize(earth, wav, **kw, **extra)
        T[f"synthesize_{name}_s"] = time.perf_counter() - t0
        res[name] = {"data": out.data, "t": out.t, "shift_base": out.timeshift_base, "report": out.report,
                     "warnings": [str(w.message) for w in wl]}
        print(name, round(T[f"synthesize_{name}_s"], 1), "s", out.data.shape, flush=True)

    # attributes
    t0 = time.perf_counter()
    lay = earth.layers((0,))
    t_top, t_bot = lay.t[:, 0], lay.t[:, -1]
    ok = lay.valid & ~geom.outside.ravel()
    maps = {}
    nx, ny = geom.shape
    for name in res:
        d = res[name]["data"]
        diff = (d[STEPS - 1, 0] - d[0, 0]).reshape(nx * ny, -1)
        r = rms_in_window(diff, res[name]["t"], t_top - 0.02, t_bot + 0.02)
        maps[f"rms_{name}"] = np.where(ok, r, np.nan).reshape(nx, ny)
    if "rms_psf" not in maps:
        maps["rms_psf"] = maps["rms_1d"]
    maps["shift"] = np.where(ok.reshape(nx, ny), res["1d"]["shift_base"][STEPS - 1] * 1e3, np.nan)
    dsw = (sw[..., STEPS - 1] - sw[..., 0]).max(axis=2)
    maps["dsw"] = np.where(ok.reshape(nx, ny), dsw[geom.ci, geom.cj], np.nan)
    gx, gy = geom.x, geom.y
    i_sec = int(round(lat.ij(*INJECTORS["A-5"])[0]))
    sec_xy = (gx[i_sec], gy[i_sec])
    rows = ok.reshape(nx, ny)[i_sec]
    t_lim = (float(t_top.reshape(nx, ny)[i_sec][rows].min()) - 0.06, float(t_bot.reshape(nx, ny)[i_sec][rows].max()) + 0.06)
    t_lim = (t_lim[0] * 1e3, t_lim[1] * 1e3)
    IMG.mkdir(parents=True, exist_ok=True)
    fig_sections(res if "psf" in res else {**res, "psf": res["1d"]}, lat, i_sec, t_lim, IMG / "demo4d_sections.png")
    fig_maps(maps, lat, gx, gy, sec_xy, IMG / "demo4d_maps.png")
    T["attributes_and_figures_s"] = time.perf_counter() - t0
    T["total_s"] = time.perf_counter() - t_all

    rec = {"what": "Drogon 4D demo (scripts/seismic_demo_4d.py): base + 3 monitors, one stack 5-25 deg, "
                   "illustrative rock physics and waterflood",
           "command": " ".join([".venv/bin/python", "scripts/seismic_demo_4d.py"] + sys.argv[1:]),
           "environment": _env(), "timings_s": {k: round(v, 2) for k, v in T.items()},
           "lattice": lat.to_dict(), "traces": int(geom.ntr), "segments_per_trace": int(geom.nk),
           "traces_outside": int(geom.outside.sum()), "grid": list(earth.cells),
           "geometry_report": {k: v for k, v in geom.report.items() if k != "vertical_lines"},
           "vertical_lines": geom.report.get("vertical_lines"),
           "samples": int(res["1d"]["t"].size),
           "reports": {n: {k: res[n]["report"][k] for k in ("counts", "timings", "window")} for n in res},
           "psf": {k: v for k, v in res["psf"]["report"]["psf"].items()} if "psf" in res else None,
           "warnings": {n: res[n]["warnings"] for n in res},
           "attributes": {"rms_1d_p99": float(np.nanpercentile(maps["rms_1d"], 99)),
                          "rms_psf_p99": float(np.nanpercentile(maps["rms_psf"], 99)),
                          "timeshift_ms_min": float(np.nanmin(maps["shift"])),
                          "timeshift_ms_max": float(np.nanmax(maps["shift"])),
                          "base_peak_p99_5": float(np.percentile(np.abs(res["1d"]["data"][0, 0]), 99.5))}}

    if a.check_pillars:
        t0 = time.perf_counter()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", seis.SeismicWarning)
            gv = seis.TraceGeometry.from_xtgeo(grid, lattice=lat, pillars="vertical")
            ev = seis.Earth(gv, vp[:1], vs[:1], rho[:1], above=(2700, 1250, 2.35), below=(3300, 1700, 2.45),
                            active=gv.active, fill="copy", v_overburden=2200.0, step_axis=0)
            ov = seis.synthesize(ev, wav, stacks=[(5, 25)], dt=0.004, window=(float(res["1d"]["t"][0]),
                                                                              float(res["1d"]["t"][-1])))
        both = ~geom.outside & ~gv.outside
        de = res["1d"]["data"][0, 0][both]
        dv = ov.data[0, 0][both]
        rms_d = np.sqrt((de ** 2).mean(axis=1))
        err = np.sqrt(((dv - de) ** 2).mean(axis=1))
        rel = err / np.maximum(rms_d, 1e-12)
        top_e = geom.zi[..., 0][both]
        top_v = gv.zi[..., 0][both]
        rec["pillar_check"] = {
            "what": "base, method 1d: pillars='vertical' (column at the mean depth) vs 'exact' (vertical lines)",
            "traces_compared": int(both.sum()),
            "rms_difference_over_rms_of_data_all_traces": float(np.sqrt(((dv - de) ** 2).mean() / (de ** 2).mean())),
            "per_trace_rel_rms_p50_p90_p99": [float(v) for v in np.percentile(rel, [50, 90, 99])],
            "traces_with_rel_rms_above_0.1": float((rel > 0.1).mean()),
            "grid_top_depth_difference_m_p50_p90_max": [float(v) for v in np.percentile(np.abs(top_v - top_e), [50, 90, 100])],
            "seconds": round(time.perf_counter() - t0, 2)}
        print("pillar check", rec["pillar_check"], flush=True)

    try:
        import resource  # not on Windows

        rec["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2, 2)  # Linux: kB
    except ImportError:
        pass
    out = a.out or BENCH / f"demo4d_{dt.date.today().isoformat()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))
    print("timings", rec["timings_s"])
    print("wrote", out)


def _env():
    import os
    import platform

    import numba
    import scipy

    cpu = platform.processor()
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    mem = None
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal"):
                mem = round(int(line.split()[1]) / 1024 ** 2, 1)
    except OSError:
        pass
    import subprocess

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "logatlas", "scripts"], cwd=REPO, capture_output=True,
                           text=True).stdout.strip()
    if dirty:
        commit += " + uncommitted changes"
    return {"date": dt.datetime.now().isoformat(timespec="seconds"), "commit": commit, "cpu": cpu,
            "cores": os.cpu_count(), "memory_gb": mem, "python": platform.python_version(), "numpy": np.__version__,
            "scipy": scipy.__version__, "numba": numba.__version__, "numba_threads": numba.get_num_threads()}


if __name__ == "__main__":
    main()
