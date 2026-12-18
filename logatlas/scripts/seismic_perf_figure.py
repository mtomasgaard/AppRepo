"""Figure of the step-5 benchmarks (docs/seismic/performance.md): thread scaling and the Drogon
multi-realisation run, from ``docs/seismic/bench/bench_step5_<date>.json``.

Run: ``.venv/bin/python scripts/seismic_perf_figure.py [bench_step5_<date>.json]`` ->
``docs/seismic/img/perf_step5.png``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
BENCH = REPO / "docs" / "seismic" / "bench"
W_IN, DPI = 5.4, 250
C1D, CPSF, GREY = "#2b6cb0", "#c05621", "#8a8a8a"  # 1d blue, psf orange (identity), reference grey
plt.rcParams.update({"font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "xtick.labelsize": 7.5,
                     "ytick.labelsize": 7.5, "axes.spines.top": False, "axes.spines.right": False})


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(BENCH.glob("bench_step5_2*.json"))[-1]
    rec = {r["id"]: r for r in json.loads(path.read_text())["records"]}
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(W_IN, 2.6), constrained_layout=True,
                                 gridspec_kw={"width_ratios": [1, 1.25]})
    # thread scaling: speed-up over one thread, 1e5 traces x 150 layers, 3 stacks
    th = [1, 2, 4]
    a1.plot(th, th, color=GREY, lw=1, ls="--")
    a1.text(3.0, 3.25, "ideal", color=GREY, fontsize=7.5, ha="right")
    for m, c in (("1d", C1D), ("psf", CPSF)):
        t = [rec.get(f"{m}_1e5x150_threads{n}", {}).get("seconds_per_element") for n in th]
        if None in t:
            continue
        s = [t[0] / v for v in t]
        a1.plot(th, s, color=c, lw=2, marker="o", ms=4)
        a1.text(4.15, s[-1], f"{m} {s[-1]:.1f}x", color=c, fontsize=7.5, va="center")
        # four one-thread processes at once (one realisation each): throughput over one thread
        p = rec.get(f"{m}_1e5x150_4procs_x_1thread", {}).get("throughput_seconds_per_element")
        if p:
            g = t[0] / p
            a1.plot([4], [g], color=c, marker="D", ms=5, mfc="white", mew=1.5, ls="none")
            a1.text(4.15, g, f"{g:.1f}x", color=c, fontsize=7.5, va="center")
    a1.plot([2.3], [1.18], color=GREY, marker="D", ms=5, mfc="white", mew=1.5, ls="none")
    a1.text(2.6, 1.18, "4 processes x 1 thread", color=GREY, fontsize=7, va="center")
    a1.set_xticks(th)
    a1.set_xlim(0.8, 5.3)
    a1.set_ylim(0.8, 4.6)
    a1.set_xlabel("threads (one process)")
    a1.set_ylabel("speed-up over 1 thread")
    a1.set_title("Cores (1e5 traces x 150 layers)")
    # Drogon: seconds per realisation (4 steps), 10 realisations
    rows = [("drogon_1d_10x4_pressure_skip1", "1d, pressure + Sw", C1D),
            ("drogon_1d_10x4_pressure_skip0", "1d, pressure + Sw, no skip", C1D),
            ("drogon_1d_10x4_saturation_only_skip1", "1d, Sw only", C1D),
            ("drogon_1d_10x4_saturation_only_skip0", "1d, Sw only, no skip", C1D),
            ("drogon_psf_10x4_pressure_skip1", "psf, pressure + Sw", CPSF)]
    rows = [r for r in rows if r[0] in rec and "seconds_per_realisation_4_steps" in rec[r[0]]]
    y = list(range(len(rows)))[::-1]
    for yi, (k, lab, c) in zip(y, rows):
        v = rec[k]["seconds_per_realisation_4_steps"]
        a2.barh(yi, v, color=c, height=0.6, alpha=1.0 if "no skip" not in lab else 0.55)
        a2.text(v, yi, f" {v:.0f} s", va="center", fontsize=7.5)
    a2.set_yticks(y)
    a2.set_yticklabels([r[1] for r in rows])
    a2.set_xlabel("seconds per realisation (4 steps)")
    a2.set_title("Drogon grid, 10 realisations")
    a2.set_xlim(0, max(rec[r[0]]["seconds_per_realisation_4_steps"] for r in rows) * 1.25 if rows else 1)
    out = REPO / "docs" / "seismic" / "img" / "perf_step5.png"
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    main()
