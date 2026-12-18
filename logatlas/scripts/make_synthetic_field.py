#!/usr/bin/env python
"""Write a large synthetic *mature* field as a LogAtlas project folder, for benchmarks.

The folder holds what a real user folder would: LAS / RMS well / CSV log files of
different vintages, deviation surveys, ``wellheads.csv``, ``tops.csv``, a field
outline, ``project.json`` and (optionally) a corner-point grid in ROFF with zones and
three properties - so loading is measured on the app's own parsers, not on a shortcut.

    python scripts/make_synthetic_field.py --tier M  --out $S/perf/fields/M
    python scripts/make_synthetic_field.py --tier L  --out $S/perf/fields/L
    python scripts/make_synthetic_field.py --tier XL --out $S/perf/fields/XL --no-grid
    python scripts/make_synthetic_field.py --wells 300 --samples 5e6 --zones 25 --out ...
    python scripts/make_synthetic_field.py --tier L --format columnar --out $S/perf/fields/L.logatlas

``--format columnar`` skips the files: the same wells go as DataFrames through
``logatlas.from_frames`` into a columnar project folder (the grid, if any, is written as
ROFF files beside it). :func:`make_frames` returns those DataFrames.

Every size is a parameter; ``--tier`` only sets the defaults (``S`` is a tiny tier for
tests). Output is deterministic for a given ``--seed`` and set of sizes, whatever
``--jobs`` is (each well draws from its own seeded stream).

What makes it look like an old field rather than a tidy test set:

* **Vintages.** 1978-1989 wells: LAS, a share with depths in feet and neutron in
  porosity units, only GR / resistivity / RHOB / NPHI / sonic / caliper / SP, 0.1524 m
  (half-foot) sampling, verticals and early deviated platform wells, some without any
  survey (the loader assumes them vertical). 1990-2007: LAS in metres with a CPI
  (PHIT / PHIE / SW / VSH / KLOGH / NET) either in the LAS or delivered later as a
  multi-well CSV at 0.5 m; deviated wells, sidetracks, the first horizontals.
  2008-2024: RMS well files at 0.1 m with positions, the full interpretation, elastic
  curves, a facies log and a zone log; mostly horizontals with 1-3 km laterals that
  undulate through their target zone, and sidetracks.
* **Imperfect data.** Logging-run gaps (rows missing), null runs per curve, tools run
  over part of the hole only, interpretation only over the reservoir.
* **Geology.** ``--zones`` zones under a domed, faulted top reservoir, with thin zones,
  zones that pinch out over part of the field (missing in some wells), horizon-named
  picks for every crossing (horizontals re-enter zones), three overburden markers
  excluded from the zonation by the manifest, and a base pick.
* **Spatially correlated properties with trends.** Porosity, facies proportions and
  thickness follow lateral Gaussian random fields (anisotropic, ranges of km) plus a
  regional trend and compaction with depth; a short-range along-hole component makes
  the vertical variogram; Sw follows height above a free-water level that differs
  across the fault, so variograms, kriging and saturation fits have something to find.

The well files are written by worker processes (``--jobs``); the grid with xtgeo.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import lfilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from logatlas.io.trajectory import minimum_curvature  # noqa: E402  (same maths as the loader)

# ----------------------------------------------------------------------------- sizes
TIERS = {
    # wells, total log samples, distinct curves, zones, grid (ncol, nrow, nlay) or None
    "S": dict(wells=14, samples=120_000, curves=20, zones=8, grid=(30, 24, 20)),
    "M": dict(wells=150, samples=2_000_000, curves=20, zones=20, grid=(100, 100, 100)),
    "L": dict(wells=600, samples=12_000_000, curves=25, zones=30, grid=(250, 200, 200)),
    "XL": dict(wells=2500, samples=40_000_000, curves=25, zones=40, grid=None),
}

# Canonical curves in the order they are dropped from a smaller curve budget (last first).
CURVE_PRIORITY = [
    "GR", "RHOB", "NPHI", "RDEP", "DT", "CALI", "PHIT", "SW", "VSH", "KLOGH", "FACIES", "ZONELOG",
    "PHIE", "NET", "RMED", "SP", "PEF", "DTS", "AI", "RSHA", "VPVS", "BVW", "KLOGV", "DRHO", "BS",
]

# Mnemonic (as written to the file) -> canonical curve, per vintage. Vendors differ.
MNEMONICS = {
    "old": {"GR": "GR", "ILD": "RDEP", "ILM": "RMED", "MSFL": "RSHA", "RHOB": "RHOB", "NPHI": "NPHI",
            "DT": "DT", "CALI": "CALI", "SP": "SP", "BS": "BS"},
    "mid": {"GR": "GR", "RD": "RDEP", "RM": "RMED", "RHOZ": "RHOB", "DRHO": "DRHO", "TNPH": "NPHI",
            "DTC": "DT", "PEF": "PEF", "CALI": "CALI", "BS": "BS", "DTSM": "DTS",
            "PHIT": "PHIT", "PHIE": "PHIE", "SWE": "SW", "VCL": "VSH", "PERM": "KLOGH", "NETFLAG": "NET"},
    "modern": {"GR": "GR", "RDEP": "RDEP", "RMED": "RMED", "RHOB": "RHOB", "NPHI": "NPHI", "PEF": "PEF",
               "DTC": "DT", "DTS": "DTS", "CALI": "CALI", "PHIT": "PHIT", "PHIE": "PHIE", "SW": "SW",
               "VSH": "VSH", "KLOGH": "KLOGH", "KLOGV": "KLOGV", "BVW": "BVW", "AI": "AI", "VPVS": "VPVS",
               "Facies": "FACIES", "Zone": "ZONELOG"},
}
CPI = ["PHIT", "PHIE", "SW", "VSH", "KLOGH", "NET"]  # interpretation curves (reservoir interval only)

ZONE_WORDS = [
    "Alder", "Birch", "Cedar", "Dogwood", "Elm", "Fir", "Ginkgo", "Hazel", "Ironwood", "Juniper",
    "Kauri", "Larch", "Maple", "Nutmeg", "Oak", "Pine", "Quince", "Rowan", "Spruce", "Tamarack",
    "Upas", "Viburnum", "Walnut", "Xylosma", "Yew", "Zelkova", "Acacia", "Baobab", "Cypress", "Damson",
    "Ebony", "Fig", "Gum", "Hemlock", "Ilex", "Jacaranda", "Kapok", "Linden", "Mahogany", "Olive",
]
OVERBURDEN_MARKERS = [("Seabed", None), ("Ash Marker Top", 1150.0), ("Chalk Top", 1900.0)]  # (pick, TVDSS)
FLUVIAL = {0: "Floodplain", 1: "Channel", 2: "Crevasse", 5: "Coal"}
SHOREFACE = {10: "Offshore", 11: "Lowershoreface", 12: "Uppershoreface"}
FACIES_CODES = {**FLUVIAL, 6: "Calcite", **SHOREFACE}
STATION_STEP = 10.0  # m MD between design stations
NULL_LAS = -999.25


# ----------------------------------------------------------------------- random fields
@dataclass
class GRF:
    """Stationary Gaussian random field in map view by random Fourier features (unit variance).

    Gaussian covariance with practical ranges ``major`` / ``minor`` (m), the major axis at
    ``azimuth`` degrees clockwise from north. Cheap to evaluate anywhere, the same in every
    worker process.
    """

    w: np.ndarray  # (n, 2) wave vectors (rad/m) in (east, north)
    phase: np.ndarray

    @classmethod
    def make(cls, rng: np.random.Generator, major: float, minor: float, azimuth: float, n: int = 48) -> "GRF":
        # cov exp(-3 (h/a)^2) <-> spectral density N(0, 6 / a^2) per axis
        k = rng.normal(size=(n, 2)) * np.sqrt(6.0) / np.array([minor, major])
        a = math.radians(azimuth)
        rot = np.array([[math.cos(a), math.sin(a)], [-math.sin(a), math.cos(a)]])  # (across, along) -> (east, north)
        return cls(k @ rot, rng.uniform(0, 2 * math.pi, n))

    def __call__(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        arg = np.outer(x, self.w[:, 0]) + np.outer(y, self.w[:, 1]) + self.phase
        return np.sqrt(2.0 / self.phase.size) * np.cos(arg).sum(axis=1)


@dataclass
class Geology:
    """Everything that defines the subsurface: surfaces, zones, property fields, contacts."""

    x0: float
    y0: float
    width: float
    height: float
    zone_names: list[str]
    zone_mean: np.ndarray  # mean thickness per zone (m)
    zone_pinch: np.ndarray  # thickness trend across the field (fraction of the mean per half-width)
    zone_env: list[str]  # 'fluvial' | 'shoreface'
    zone_ntg: np.ndarray  # mean sand fraction per zone
    zone_phi: np.ndarray  # mean sand porosity per zone
    top_depth: float
    fault_offset: float  # signed distance of the fault line from the centre (m)
    fault_azimuth: float
    fault_throw: float
    fwl: tuple[float, float]  # free-water level west / east of the fault
    f_top: GRF
    f_thick: list[GRF]
    f_phi: GRF
    f_fac: GRF
    f_sw: GRF

    @property
    def centre(self) -> tuple[float, float]:
        return self.x0 + self.width / 2, self.y0 + self.height / 2

    def east_of_fault(self, x, y) -> np.ndarray:
        cx, cy = self.centre
        a = math.radians(self.fault_azimuth)
        return ((x - cx) * math.cos(a) - (y - cy) * math.sin(a)) > self.fault_offset

    def surfaces(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Depth (TVDSS) of the K+1 zone boundaries, shape (K+1, n); the last is the reservoir base."""
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        cx, cy = self.centre
        u, v = (x - cx) / (self.width / 2), (y - cy) / (self.height / 2)
        relief = min(110.0, 0.012 * self.width / 2)  # dips of a degree or two, as in most fields
        top = self.top_depth + relief * (u * u + v * v + 0.2 * u) + 18.0 * self.f_top(x, y)
        top = top + np.where(self.east_of_fault(x, y), self.fault_throw, 0.0)
        th = np.empty((len(self.zone_names), x.size))
        for k, f in enumerate(self.f_thick):
            th[k] = np.clip(self.zone_mean[k] * (1.0 + 0.35 * f(x, y) + self.zone_pinch[k] * u), 0.0, None)
        return np.vstack([top, top + np.cumsum(th, axis=0)])

    def fwl_at(self, x, y) -> np.ndarray:
        return np.where(self.east_of_fault(x, y), self.fwl[1], self.fwl[0])


def make_geology(seed: int, n_wells: int, n_zones: int) -> Geology:
    rng = np.random.default_rng([seed, 1])
    area = max(n_wells, 40) * 0.25e6  # ~0.25 km2 per well: a densely drilled mature field
    width = math.sqrt(area * 1.5)
    height = area / width
    kinds = rng.choice(["thin", "normal", "thick"], size=n_zones, p=[0.2, 0.6, 0.2])
    mean = np.where(kinds == "thin", rng.uniform(0.6, 2.5, n_zones),
                    np.where(kinds == "thick", rng.uniform(15, 28, n_zones), rng.uniform(5, 14, n_zones)))
    pinch = np.where(rng.random(n_zones) < 0.15, rng.choice([-1.4, 1.4], n_zones), rng.normal(0, 0.15, n_zones))
    env = ["shoreface" if (k // 4) % 2 else "fluvial" for k in range(n_zones)]
    return Geology(
        x0=452_000.0, y0=6_781_000.0, width=width, height=height,
        zone_names=ZONE_WORDS[:n_zones] if n_zones <= len(ZONE_WORDS) else [f"Zone {i + 1:02d}" for i in range(n_zones)],
        zone_mean=mean, zone_pinch=pinch, zone_env=env,
        zone_ntg=rng.uniform(0.35, 0.8, n_zones), zone_phi=rng.uniform(0.2, 0.29, n_zones),
        top_depth=2450.0, fault_offset=0.15 * width, fault_azimuth=35.0, fault_throw=32.0,
        fwl=(2760.0, 2738.0),
        f_top=GRF.make(rng, 4000, 2500, 30), f_thick=[GRF.make(rng, 3000, 1500, 30 + 10 * rng.normal(), 24) for _ in range(n_zones)],
        f_phi=GRF.make(rng, 2500, 1200, 35), f_fac=GRF.make(rng, 1800, 700, 35), f_sw=GRF.make(rng, 3000, 3000, 0, 24),
    )


# ------------------------------------------------------------------------ well plans
@dataclass
class WellPlan:
    index: int
    name: str
    year: int
    vintage: str  # old | mid | modern
    kind: str  # vertical | deviated | horizontal | sidetrack
    x: float
    y: float
    kb: float
    stations: np.ndarray  # (n, 3) md, inc, azi of the true path, every STATION_STEP m
    log_top: float = 0.0  # MD of the first log sample
    step: float = 0.1524
    survey: str = "survey"  # 'survey' (md, inc, azi file) | 'none' (loader assumes vertical) | 'positions' (RMS rows)
    fmt: str = "las"  # las | las_ft | rms
    cpi: str = "las"  # las | csv | none
    curves: list[str] = field(default_factory=list)
    parent: str | None = None

    @property
    def td(self) -> float:
        return float(self.stations[-1, 0])


def _march(x, y, z, inc, azi, steer, n_max: int) -> list[tuple[float, float]]:
    """Advance STATION_STEP at a time; ``steer(x, y, z, inc, azi)`` returns the next (inc, azi) or None to stop."""
    out = []
    for _ in range(n_max):
        nxt = steer(x, y, z, inc, azi)
        if nxt is None:
            break
        inc, azi = nxt
        r = STATION_STEP
        x += r * math.sin(math.radians(inc)) * math.sin(math.radians(azi))
        y += r * math.sin(math.radians(inc)) * math.cos(math.radians(azi))
        z += r * math.cos(math.radians(inc))
        out.append((inc, azi))
    return out


def _turn(cur: float, want: float, limit: float) -> float:
    d = (want - cur + 180.0) % 360.0 - 180.0
    return cur + max(-limit, min(limit, d))


def design_path(geo: Geology, x0: float, y0: float, kb: float, kind: str, rng: np.random.Generator,
                start: np.ndarray | None = None) -> np.ndarray:
    """True path as (md, inc, azi) stations: vertical, build-and-hold to a target, or a landed lateral.

    ``start`` continues an existing path (a sidetrack from its kick-off station).
    """
    if start is None:
        kop = float(rng.uniform(300, 1200)) if kind != "vertical" else 1e9
        st = [(0.0, 0.0, 0.0)]
        x, y, z, md = x0, y0, -kb, 0.0
        drift = (float(rng.uniform(0.2, 2.0)), float(rng.uniform(0, 360)))
    else:
        st = [tuple(r) for r in start]
        traj = minimum_curvature(start[:, 0], start[:, 1], start[:, 2], x0, y0, kb)
        x, y, z, md = float(traj.x[-1]), float(traj.y[-1]), float(traj.tvdss[-1]), float(start[-1, 0])
        kop = md
        drift = (0.0, 0.0)
    inc, azi = float(st[-1][1]), float(st[-1][2])
    base_here = float(geo.surfaces(np.array([x0]), np.array([y0]))[-1, 0])

    if kind == "vertical":
        td_z = base_here + float(rng.uniform(40, 160))

        def steer(x, y, z, inc, azi):
            if z >= td_z:
                return None
            return min(drift[0], inc + 0.05), drift[1]
    elif kind == "deviated":
        reach = float(rng.uniform(600, 4000))
        a = float(rng.uniform(0, 360))
        tx, ty = x0 + reach * math.sin(math.radians(a)), y0 + reach * math.cos(math.radians(a))
        tx = min(max(tx, geo.x0), geo.x0 + geo.width)
        ty = min(max(ty, geo.y0), geo.y0 + geo.height)
        tz = float(geo.surfaces(np.array([tx]), np.array([ty]))[-1, 0]) + float(rng.uniform(20, 120))
        state = {"md": md}

        def steer(x, y, z, inc, azi):
            state["md"] += STATION_STEP
            if z >= tz:
                return None
            if state["md"] < kop:
                return inc, azi
            h, dz = math.hypot(tx - x, ty - y), tz - z
            want_inc = math.degrees(math.atan2(h, dz)) if h > 30 else inc
            want_azi = math.degrees(math.atan2(tx - x, ty - y)) % 360 if h > 30 else azi
            return min(75.0, max(0.0, inc + max(-1.0, min(1.0, want_inc - inc)))), _turn(azi, want_azi, 1.5) % 360
    else:  # horizontal: build - hold - build to land at the heel, then a lateral that follows a target zone
        k = int(rng.choice(np.flatnonzero(geo.zone_mean >= 4.0))) if (geo.zone_mean >= 4.0).any() else 0
        radius = 30.0 / math.radians(float(rng.uniform(2.5, 4.0)))  # build rate 2.5 - 4 deg / 30 m
        reach = float(rng.uniform(radius + 150, radius + 2800))
        a = float(rng.uniform(0, 360))
        px = min(max(x0 + reach * math.sin(math.radians(a)), geo.x0 + 300), geo.x0 + geo.width - 300)
        py = min(max(y0 + reach * math.cos(math.radians(a)), geo.y0 + 300), geo.y0 + geo.height - 300)
        reach = max(math.hypot(px - x0, py - y0), radius + 50)
        a = math.degrees(math.atan2(px - x0, py - y0)) % 360
        lat_len = float(rng.uniform(1000, 3000))
        amp = float(rng.uniform(0.3, 0.9))  # undulation, as a fraction of the half-thickness
        period = float(rng.uniform(350, 900))
        ux, uy = math.sin(math.radians(a)), math.cos(math.radians(a))
        # keep the lateral inside the field
        room = min((geo.x0 + geo.width - px) / ux if ux > 1e-9 else (geo.x0 - px) / ux if ux < -1e-9 else 1e9,
                   (geo.y0 + geo.height - py) / uy if uy > 1e-9 else (geo.y0 - py) / uy if uy < -1e-9 else 1e9)
        lat_len = max(300.0, min(lat_len, room - 150.0))

        def target_z(xx, yy, s):
            sf = geo.surfaces(np.array([xx]), np.array([yy]))
            mid, half = (sf[k, 0] + sf[k + 1, 0]) / 2, (sf[k + 1, 0] - sf[k, 0]) / 2
            return float(mid + amp * max(half, 1.0) * 1.6 * math.sin(2 * math.pi * s / period))

        z_heel = target_z(px, py, 0.0)
        # two arcs of the same radius and a tangent: V = R + L cos(alpha), H = R + L sin(alpha)
        v = float(rng.uniform(radius + 150, max(radius + 200, z_heel - 400)))
        alpha = math.degrees(math.atan2(reach - radius, v - radius))
        hold = math.hypot(reach - radius, v - radius)
        kop_md = z_heel - v + kb  # vertical to the kick-off
        b = 30.0 / radius / math.radians(1.0) / 30.0  # deg per m
        seg = [(kop_md, 0.0), (kop_md + alpha / b, alpha), (kop_md + alpha / b + hold, alpha),
               (kop_md + alpha / b + hold + (90.0 - alpha) / b, 90.0)]
        heel_md = seg[-1][0]
        mds = np.arange(STATION_STEP, heel_md, STATION_STEP)
        incs = np.interp(mds, [0.0] + [m for m, _ in seg], [0.0] + [i for _, i in seg])
        st += [(float(m), float(i), a) for m, i in zip(mds, incs)]
        traj = minimum_curvature(np.array([r[0] for r in st]), np.array([r[1] for r in st]), np.array([r[2] for r in st]), x0, y0, kb)
        x, y, z, md, inc, azi = float(traj.x[-1]), float(traj.y[-1]), float(traj.tvdss[-1]), float(st[-1][0]), float(st[-1][1]), a
        state = {"s": 0.0}

        def steer(x, y, z, inc, azi):
            state["s"] += STATION_STEP
            if state["s"] > lat_len:
                return None
            nx_, ny_ = x + STATION_STEP * ux, y + STATION_STEP * uy
            dz = target_z(nx_, ny_, state["s"]) - z
            want = math.degrees(math.acos(max(-0.25, min(0.25, dz / STATION_STEP))))
            return max(80.0, min(100.0, inc + max(-1.0, min(1.0, want - inc)))), azi

    steps = _march(x, y, z, inc, azi, steer, n_max=1500)
    mds = md + STATION_STEP * np.arange(1, len(steps) + 1)
    new = [(float(m), i, a) for m, (i, a) in zip(mds, steps)]
    return np.array(st + new, dtype=float)


def plan_wells(geo: Geology, n_wells: int, curves: list[str], seed: int) -> list[WellPlan]:
    rng = np.random.default_rng([seed, 2])
    n_platforms = max(2, n_wells // 70)
    plat = [(geo.x0 + geo.width * rng.uniform(0.15, 0.85), geo.y0 + geo.height * rng.uniform(0.15, 0.85))
            for _ in range(n_platforms)]
    plans: list[WellPlan] = []
    counters: dict[str, int] = {}
    years = np.sort(rng.choice(np.arange(1978, 2025), size=n_wells, p=_year_weights()))
    i = 0
    while len(plans) < n_wells:
        year = int(years[len(plans)])
        vintage = "old" if year < 1990 else ("mid" if year < 2008 else "modern")
        p_kind = {"old": [0.45, 0.55, 0.0, 0.0], "mid": [0.1, 0.55, 0.17, 0.18], "modern": [0.0, 0.25, 0.55, 0.2]}[vintage]
        kind = str(rng.choice(["vertical", "deviated", "horizontal", "sidetrack"], p=p_kind))
        parents = [p for p in plans if p.kind in ("deviated", "horizontal") or (p.kind == "vertical" and p.td > 1500)]
        rs = np.random.default_rng([seed, 3, len(plans)])
        if kind == "sidetrack" and parents:
            par = parents[int(rs.integers(len(parents)))]
            st = par.stations
            # kick off between 40 % and 85 % of the parent's measured depth above the reservoir
            cut = int(rs.uniform(0.4, 0.85) * len(st))
            sub = "horizontal" if vintage == "modern" and rs.random() < 0.6 else "deviated"
            stations = design_path(geo, par.x, par.y, par.kb, sub, rs, start=st[: max(cut, 2)])
            n = counters.get(par.name, 1) + 1
            counters[par.name] = n
            plans.append(WellPlan(len(plans), f"{par.name} T{n}", year, vintage, "sidetrack", par.x, par.y, par.kb,
                                  stations, parent=par.name))
            plans[-1].log_top = float(st[max(cut, 2) - 1, 0]) - 30.0
            continue
        if kind == "sidetrack":
            kind = "deviated"
        if kind == "vertical" and rs.random() < 0.5 or not plat:  # exploration / appraisal well
            x, y = geo.x0 + geo.width * rs.uniform(0.05, 0.95), geo.y0 + geo.height * rs.uniform(0.05, 0.95)
            name = f"NX7-{counters.setdefault('expl', 0) + 1}"
            counters["expl"] += 1
        else:
            j = int(rs.integers(n_platforms))
            slot = counters.get(f"slot{j}", 0) + 1
            counters[f"slot{j}"] = slot
            # platform letters A..Z, then AA, AB ... (never digits: "A1-12" and "A-112" are one well to the loader)
            letter = "ABCDEFGHJKLMNPQRSTUVWXYZ"[j % 24] if j < 24 else "ABCDEFGHJKLMNPQRSTUVWXYZ"[j // 24 - 1] + "ABCDEFGHJKLMNPQRSTUVWXYZ"[j % 24]
            x, y = plat[j][0] + 2.0 * (slot % 6), plat[j][1] + 2.0 * (slot // 6)
            if vintage == "modern" and rs.random() < 0.5:  # subsea template near the platform
                x += rs.uniform(-2500, 2500)
                y += rs.uniform(-2500, 2500)
                x = min(max(x, geo.x0), geo.x0 + geo.width)
                y = min(max(y, geo.y0), geo.y0 + geo.height)
            name = f"NX7-{letter}-{slot}"
        kb = float(rs.choice([25.0, 30.0, 33.5, 40.0, 54.0]))
        stations = design_path(geo, x, y, kb, kind, rs)
        plans.append(WellPlan(len(plans), name, year, vintage, kind, x, y, kb, stations))
        i += 1
    # formats, sampling, curve sets
    for p in plans:
        rs = np.random.default_rng([seed, 4, p.index])
        if p.vintage == "old":
            p.fmt = "las_ft" if rs.random() < 0.5 else "las"
            p.step = 0.1524
            p.survey = "none" if p.kind == "vertical" and rs.random() < 0.4 else "survey"
            p.cpi = "csv" if rs.random() < 0.25 else "none"
            pool = list(MNEMONICS["old"])
            keep = ["GR", "ILD", "RHOB", "NPHI"] + [m for m in pool[4:] if rs.random() < 0.6]
        elif p.vintage == "mid":
            p.fmt = "las"
            p.step = 0.1524
            p.survey = "survey"
            p.cpi = "csv" if rs.random() < 0.5 else "las"
            pool = list(MNEMONICS["mid"])
            keep = ["GR", "RD", "RHOZ", "TNPH"] + [m for m in pool[4:11] if rs.random() < 0.65]
            if p.cpi == "las":
                keep += ["PHIT", "SWE", "VCL", "PERM"] + (["PHIE", "NETFLAG"] if rs.random() < 0.5 else [])
        else:
            p.fmt = "rms"
            p.step = 0.1
            p.survey = "positions"
            p.cpi = "las"
            pool = list(MNEMONICS["modern"])
            keep = [m for m in pool if m in ("GR", "RDEP", "RHOB", "NPHI", "PHIT", "SW", "VSH", "KLOGH", "Facies", "Zone")
                    or rs.random() < 0.7]
        table = MNEMONICS[p.vintage]
        p.curves = [m for m in keep if table[m] in curves]
    return plans


def _year_weights() -> np.ndarray:
    yrs = np.arange(1978, 2025)
    w = 1.0 + 1.6 * np.exp(-0.5 * ((yrs - 1994) / 6.0) ** 2) + 0.9 * np.exp(-0.5 * ((yrs - 2014) / 5.0) ** 2)
    return w / w.sum()


def set_log_intervals(plans: list[WellPlan], target_samples: float, seed: int) -> None:
    """Choose each well's logged interval so that the field totals about ``target_samples``."""
    rng = np.random.default_rng([seed, 5])
    pref = np.array([rng.uniform(0.35, 1.0) for _ in plans])  # share of the hole above TD that is logged
    for _ in range(30):
        n = sum(min(p.td - (p.log_top if p.kind == "sidetrack" else 50.0), f * p.td) / p.step for p, f in zip(plans, pref))
        scale = target_samples / max(n, 1.0)
        if abs(scale - 1.0) < 0.01:
            break
        pref = np.clip(pref * scale, 0.02, 1.0)
    for p, f in zip(plans, pref):
        top = p.td - f * p.td
        p.log_top = max(p.log_top if p.kind == "sidetrack" else 50.0, top)


# ---------------------------------------------------------------------------- samples
def _ar1(rng: np.random.Generator, s: np.ndarray, n_grid_per_unit: float = 8.0) -> np.ndarray:
    """Unit-variance AR(1) noise at the *correlation-normalised* along-hole coordinate ``s``
    (exponential correlation exp(-ds) in s), generated on a regular s-grid and interpolated."""
    if s.size == 0:
        return np.zeros(0)
    n = int(math.ceil((s[-1] - s[0]) * n_grid_per_unit)) + 2
    rho = math.exp(-1.0 / n_grid_per_unit)
    e = rng.normal(size=n) * math.sqrt(1 - rho * rho)
    e[0] = rng.normal()
    g = lfilter([1.0], [1.0, -rho], e)
    return np.interp(s - s[0], np.arange(n) / n_grid_per_unit, g)


def well_samples(geo: Geology, p: WellPlan, seed: int):
    """True sample positions, zones and curve values (canonical names) of one well."""
    rng = np.random.default_rng([seed, 6, p.index])
    traj_true = minimum_curvature(p.stations[:, 0], p.stations[:, 1], p.stations[:, 2], p.x, p.y, p.kb)
    md = np.arange(math.ceil(p.log_top / p.step) * p.step, p.td, p.step)
    # logging-run gaps: rows physically missing (casing points, a run not spliced)
    keep = np.ones(md.size, dtype=bool)
    n_gaps = int(rng.poisson(1.2 if p.vintage == "old" else 0.6))
    for _ in range(n_gaps):
        a = rng.uniform(md[0], md[-1]) if md.size else 0
        keep &= ~((md >= a) & (md < a + rng.uniform(10, 80)))
    md = md[keep]
    x, y, z = traj_true.interpolate(md)
    # geology along the path, evaluated every 5 m and interpolated
    mds = np.arange(md[0], md[-1] + 5.0, 5.0) if md.size else np.zeros(0)
    sx, sy, sz = traj_true.interpolate(mds)
    surf_s = geo.surfaces(sx, sy)
    surf = np.vstack([np.interp(md, mds, s) for s in surf_s])
    zone = (z[None, :] >= surf).sum(axis=0) - 1  # -1 above the top, K at/below the base
    k_n = len(geo.zone_names)
    zone = np.where(zone >= k_n, -2, zone)  # -2 = below the base (underburden)
    phi_lat = np.interp(md, mds, geo.f_phi(sx, sy))
    fac_lat = np.interp(md, mds, geo.f_fac(sx, sy))
    sw_lat = np.interp(md, mds, geo.f_sw(sx, sy))
    fwl = np.interp(md, mds, geo.fwl_at(sx, sy))
    # along-hole short-range component: vertical range ~2 m, lateral ~300 m
    dzs = np.abs(np.diff(z, prepend=z[:1] if z.size else z))
    dhs = np.hypot(np.diff(x, prepend=x[:1] if x.size else x), np.diff(y, prepend=y[:1] if y.size else y))
    s = np.cumsum(np.sqrt((dzs / 0.7) ** 2 + (dhs / 100.0) ** 2))
    n1, n2, n3 = _ar1(rng, s), _ar1(rng, s), _ar1(rng, s * 0.5)
    white = rng.normal(size=(6, md.size))

    inres = zone >= 0
    kz = np.clip(zone, 0, k_n - 1)
    cx = (x - geo.centre[0]) / (geo.width / 2)
    # facies: truncated Gaussian with a sand-fraction trend (less sand to the east)
    g = 0.55 * fac_lat + 0.85 * n1
    ntg = np.clip(geo.zone_ntg[kz] - 0.12 * cx, 0.05, 0.95)
    thr = _norm_ppf(1 - ntg)
    fluvial = np.array([e == "fluvial" for e in geo.zone_env])[kz]
    facies = np.where(fluvial,
                      np.where(g > thr, 1, np.where(g > thr - 0.35, 2, np.where(g < -2.1, 5, 0))),
                      np.where(g > thr, 12, np.where(g > thr - 0.6, 11, 10)))
    facies = np.where(white[5] > 2.75, 6, facies)  # calcite-cemented streaks
    sand = np.isin(facies, (1, 12))
    shaly = np.isin(facies, (0, 10, 5))
    # porosity: zone level, lateral field, regional trend, compaction with depth
    phi_sand = geo.zone_phi[kz] + 0.025 * phi_lat - 0.02 * cx - 4e-5 * (z - 2600.0) + 0.018 * n2
    phi = np.where(sand, phi_sand, np.where(np.isin(facies, (2, 11)), phi_sand - 0.06 + 0.01 * white[0],
                                             0.06 + 0.02 * np.abs(white[0])))
    phi = np.where(facies == 6, 0.03 + 0.01 * np.abs(white[0]), np.where(facies == 5, 0.12 + 0.03 * white[0], phi))
    vsh = np.where(sand, 0.08 + 0.05 * np.abs(white[1]), np.where(shaly, 0.65 + 0.12 * white[1], 0.3 + 0.08 * white[1]))
    # over- and underburden: compacting shales
    ob_phi = 0.38 * np.exp(-np.clip(z, 0, None) / 2200.0) + 0.015 * n2
    phi = np.where(inres, phi, ob_phi)
    vsh = np.where(inres, vsh, 0.72 + 0.12 * n3)
    facies = np.where(inres, facies, np.where(zone == -1, 0, 10)).astype(float)
    phi = np.clip(phi, 0.005, 0.38)
    vsh = np.clip(vsh, 0.0, 1.0)
    phie = np.clip(phi - 0.12 * vsh, 0.0, None)
    logk = -2.0 + 17.0 * phie - 2.5 * vsh + 0.35 * white[2]
    klogh = np.clip(10 ** logk, 0.001, 20000)
    # saturation from height above the free-water level (Brooks-Corey-like with Swirr from porosity)
    h = np.clip(fwl - z, 0.0, None)
    swirr = np.clip(0.06 + 0.25 * (0.3 - phie) + 0.04 * sw_lat, 0.03, 0.6)
    sw = np.where(h > 0, swirr + (1 - swirr) * (1 + h / 3.0) ** -1.4, 1.0)
    sw = np.where(inres & (phie > 0.02), np.clip(sw + 0.02 * white[3], 0.02, 1.0), 1.0)
    rw = 0.045
    rt = np.clip(rw / (np.clip(phie, 0.01, None) ** 2.0 * sw ** 2.0) * (1 + 3 * vsh), 0.2, 2000)
    rhob = (2.65 * (1 - phi) + 1.03 * phi) * (1 - 0.15 * vsh) + 0.15 * vsh * 2.55 + 0.02 * white[4]
    rhob = np.where(facies == 6, 2.6 + 0.03 * white[4], np.where(facies == 5, 1.55 + 0.1 * np.abs(white[4]), rhob))
    nphi = phi + 0.28 * vsh + 0.015 * white[0] - 0.04 * (sw < 0.5)
    dt = 55.0 + 140.0 * phi + 25.0 * vsh + 2.0 * white[1]
    dts = dt * (1.75 + 0.25 * vsh)
    vp = 304800.0 / dt / 1000.0  # km/s
    gr = 18.0 + 115.0 * vsh + 6.0 * white[2]
    hole = np.where(z > 1800, 8.5, 12.25)
    out = {
        "GR": gr, "RHOB": rhob, "NPHI": nphi, "RDEP": rt, "RMED": rt * (0.75 + 0.1 * white[3]),
        "RSHA": np.clip(rt * 0.35 + 0.5, 0.2, 2000), "DT": dt, "DTS": dts,
        "CALI": hole + np.clip(0.6 * vsh * np.abs(white[4]) + 0.2 * n3, -0.2, 4.0), "BS": hole,
        "SP": -15.0 - 60.0 * (1 - vsh) + 3.0 * n3, "PEF": 1.9 + 1.4 * vsh + 0.15 * white[5],
        "DRHO": 0.01 * white[1] + 0.04 * np.clip(white[4] - 2, 0, None),
        "PHIT": phi, "PHIE": phie, "SW": sw, "VSH": vsh, "KLOGH": klogh, "KLOGV": klogh * np.where(sand, 0.3, 0.02),
        "BVW": phi * sw, "AI": vp * rhob * 1000.0, "VPVS": dts / dt, "NET": ((vsh < 0.4) & (phie >= 0.1)).astype(float),
        "FACIES": facies, "ZONELOG": np.where(zone == -1, 0, np.where(zone == -2, k_n + 1, zone + 1)).astype(float),
    }
    # interpretation only over the reservoir (+- a few tens of metres)
    if zone.size and inres.any():
        zi = np.flatnonzero(inres)
        lo, hi = md[zi[0]] - rng.uniform(5, 40), md[zi[-1]] + rng.uniform(5, 40)
    else:
        lo = hi = np.inf
    cpi_mask = (md >= lo) & (md <= hi)
    for c in CPI + ["KLOGV", "BVW", "FACIES"]:
        out[c] = np.where(cpi_mask, out[c], np.nan)
    # tools run over the lower hole only (density / neutron / sonic), null runs per curve
    for c in ("RHOB", "NPHI", "DT", "DTS", "PEF", "DRHO", "AI", "VPVS"):
        if rng.random() < 0.6 and md.size:
            start = rng.uniform(md[0], max(md[0], (lo if np.isfinite(lo) else md[-1]) - 20))
            out[c] = np.where(md >= start, out[c], np.nan)
    for c in out:
        if c in ("ZONELOG",):
            continue
        for _ in range(int(rng.poisson(1.0))):
            a = rng.uniform(md[0], md[-1]) if md.size else 0
            out[c] = np.where((md >= a) & (md < a + rng.uniform(2, 40)), np.nan, out[c])
    return md, x, y, z, zone, surf, out


def _norm_ppf(p):
    from scipy.special import ndtri

    return ndtri(np.clip(p, 1e-6, 1 - 1e-6))


def picks_of(geo: Geology, p: WellPlan) -> list[tuple[str, str, float]]:
    """Horizon-named picks at every crossing of a zone top / the base along the true path."""
    traj = minimum_curvature(p.stations[:, 0], p.stations[:, 1], p.stations[:, 2], p.x, p.y, p.kb)
    md = np.arange(0.0, p.td, 0.5)
    if md.size < 2:
        return []
    x, y, z = traj.interpolate(md)
    coarse = md[::10]
    surf_c = geo.surfaces(x[::10], y[::10])
    surf = np.vstack([np.interp(md, coarse, sc) for sc in surf_c])
    names = [f"{n} Top" for n in geo.zone_names] + [f"{geo.zone_names[-1]} Base"]
    rows = []
    for name, zmarker in OVERBURDEN_MARKERS:
        level = -0.0 + 110.0 if zmarker is None else zmarker  # seabed ~110 m below MSL
        hit = np.flatnonzero((z[:-1] < level) & (z[1:] >= level))
        if hit.size:
            i = hit[0]
            f = (level - z[i]) / (z[i + 1] - z[i])
            rows.append((p.name, name, round(float(md[i] + f * 0.5), 2)))
    for k, name in enumerate(names):
        d = z - surf[k]
        cross = np.flatnonzero(np.sign(d[:-1]) != np.sign(d[1:]))
        for i in cross:
            f = d[i] / (d[i] - d[i + 1])
            rows.append((p.name, name, round(float(md[i] + f * 0.5), 2)))
    return rows


# ---------------------------------------------------------------------------- writers
def _fmt_table(cols: list[np.ndarray], fmts: list[str], null: str) -> str:
    """Rows of space-separated values (``%.4f`` style or ``d`` for integer codes); NaN -> ``null``."""
    df = pd.DataFrame({i: (pd.array(np.where(np.isfinite(c), np.round(np.nan_to_num(c)), 0).astype(np.int64), dtype="Int64")
                           if f == "d" else np.asarray(c, dtype=float)) for i, (c, f) in enumerate(zip(cols, fmts))})
    for i, (c, f) in enumerate(zip(cols, fmts)):
        if f == "d":
            df.loc[~np.isfinite(c), i] = pd.NA
    return df.to_csv(sep=" ", header=False, index=False, float_format="%.4f", na_rep=null, lineterminator="\n")


def write_las(path: Path, p: WellPlan, md, curves: dict[str, tuple[np.ndarray, str]], header_xy: bool) -> None:
    ft = p.fmt == "las_ft"
    depth = md / 0.3048 if ft else md
    du = "F" if ft else "M"
    step = 0.5 if ft else p.step
    lines = ["~Version Information", " VERS.   2.0 : CWLS LOG ASCII STANDARD - VERSION 2.0", " WRAP.   NO  : ONE LINE PER DEPTH STEP",
             "~Well Information", f" STRT.{du} {depth[0]:.4f} : START DEPTH", f" STOP.{du} {depth[-1]:.4f} : STOP DEPTH",
             f" STEP.{du} {step:.4f} : STEP", f" NULL.  {NULL_LAS} : NULL VALUE", " COMP.  SYNTHETIC OPERATOR : COMPANY",
             f" WELL.  {p.name} : WELL", " FLD .  NORTH SYNTH : FIELD", f" DATE.  {p.year}-06-01 : LOG DATE",
             f" SRVC.  {'WESTERN ATLAS' if p.vintage == 'old' else 'CONTRACTOR'} : SERVICE COMPANY"]
    if header_xy:
        lines += [f" XCOORD.M {p.x:.2f} : X LOCATION", f" YCOORD.M {p.y:.2f} : Y LOCATION"]
    lines += [f" EKB .{du} {p.kb / 0.3048 if ft else p.kb:.2f} : KELLY BUSHING", "~Curve Information", f" DEPT.{du} : MEASURED DEPTH"]
    for m, (_, unit) in curves.items():
        lines.append(f" {m:<8}.{unit:<6} : {m}")
    lines.append("~A")
    body = _fmt_table([depth] + [v for v, _ in curves.values()], ["%.4f"] + ["%.4f"] * len(curves), str(NULL_LAS))
    path.write_text("\n".join(lines) + "\n" + body)


def write_rms(path: Path, p: WellPlan, md, x, y, z, curves: dict[str, tuple[np.ndarray, dict | None]]) -> None:
    head = ["1.0", f"{p.kind.upper()} - DRILLED {p.year}", f"{p.name} {p.x:.3f} {p.y:.3f} {p.kb:.4f}", str(len(curves) + 1), "MDepth UNK lin"]
    for m, (_, codes) in curves.items():
        head.append(f"{m} DISC " + " ".join(f"{k} {v}" for k, v in sorted(codes.items())) if codes else f"{m} UNK lin")
    cols = [x, y, z, md] + [v for v, _ in curves.values()]
    fmts = ["%.3f", "%.3f", "%.4f", "%.4f"] + ["d" if c else "%.4f" for _, c in curves.values()]
    path.write_text("\n".join(head) + "\n" + _fmt_table(cols, fmts, "-999"))


UNITS = {"GR": "API", "RDEP": "OHMM", "RMED": "OHMM", "RSHA": "OHMM", "RHOB": "G/C3", "NPHI": "V/V", "DT": "US/F",
         "DTS": "US/F", "CALI": "IN", "BS": "IN", "SP": "MV", "PEF": "B/E", "DRHO": "G/C3", "PHIT": "V/V", "PHIE": "V/V",
         "SW": "V/V", "VSH": "V/V", "KLOGH": "MD", "KLOGV": "MD", "BVW": "V/V", "AI": "", "VPVS": "", "NET": ""}


def build_well(args) -> dict:
    """Worker: generate and write one well; returns its picks, CPI rows (if delivered as CSV) and stats."""
    geo, p, seed, out = args
    md, x, y, z, zone, surf, vals = well_samples(geo, p, seed)
    table = MNEMONICS[p.vintage]
    rng = np.random.default_rng([seed, 7, p.index])
    res = {"name": p.name, "samples": int(md.size), "picks": picks_of(geo, p), "cpi": None, "files": []}
    if md.size == 0:
        return res
    wells_dir = out / "wells"
    fname = p.name.replace("/", "_").replace(" ", "_")
    k_n = len(geo.zone_names)
    if p.fmt.startswith("las"):
        curves = {}
        for m in p.curves:
            c = table[m]
            v = vals[c].astype(float)
            unit = UNITS.get(c, "")
            if c == "NPHI" and p.vintage == "old" and rng.random() < 0.5:
                v, unit = v * 100.0, "PU"
            if c == "RHOB" and p.vintage == "mid" and rng.random() < 0.1:
                v, unit = v * 1000.0, "K/M3"
            curves[m] = (v, unit)
        path = wells_dir / f"{fname}.las"
        write_las(path, p, md, curves, header_xy=rng.random() < 0.6)
        res["files"].append(path.name)
        if p.cpi == "csv":
            sel = np.isfinite(vals["PHIT"])
            m05 = np.arange(math.ceil(md[0] / 0.5) * 0.5, md[-1], 0.5)
            ok = np.interp(m05, md, sel.astype(float)) > 0.99
            if ok.any():
                m05 = m05[ok]
                cols = {"WELL": p.name, "MD": np.round(m05, 2)}
                for c in CPI:
                    v = np.interp(m05, md, np.nan_to_num(vals[c], nan=-1e9))
                    cols[c] = np.where(v < -1e8, np.nan, v)
                cols["NET"] = np.round(cols["NET"])
                res["cpi"] = pd.DataFrame(cols)
    else:
        curves = {}
        for m in p.curves:
            c = table[m]
            if c == "FACIES":
                curves[m] = (vals[c], dict(sorted(FACIES_CODES.items())))
            elif c == "ZONELOG":
                codes = {0: "Above", **{i + 1: n for i, n in enumerate(geo.zone_names)}, k_n + 1: "Below"}
                curves[m] = (vals[c], codes)
            else:
                curves[m] = (vals[c], None)
        path = wells_dir / f"{fname}.rmswell"
        write_rms(path, p, md, x, y, z, curves)
        res["files"].append(path.name)
    if p.survey == "survey":
        st = p.stations
        every = 3 if p.vintage == "old" else 2  # 30 m / 20 m survey stations
        sel = np.r_[np.arange(0, len(st), every), len(st) - 1]
        sv = pd.DataFrame({"MD": np.round(st[sel, 0], 2), "INC": np.round(st[sel, 1], 3), "AZI": np.round(st[sel, 2], 3)})
        sv.to_csv(out / "trajectories" / f"{fname}.csv", index=False)
    return res


# ---------------------------------------------------------------------------- frames
def frames_well(args) -> dict:
    """Worker: one well's samples as a DataFrame (canonical curve names, metres, positions per
    sample - as a database would hand them over) and its picks."""
    geo, p, seed = args
    md, x, y, z, zone, surf, vals = well_samples(geo, p, seed)
    table = MNEMONICS[p.vintage]
    cols = {"WELL": p.name, "MD": md, "X": x, "Y": y, "TVDSS": z}
    for m in p.curves:
        cols[table[m]] = vals[table[m]].astype(float)
    return {"frame": pd.DataFrame(cols) if md.size else None, "picks": picks_of(geo, p)}


def plan(tier: str = "M", seed: int = 20261126, **sizes):
    """(sizes, curves, geology, well plans) of a field: ``sizes`` override the tier's wells,
    samples, curves, zones and grid."""
    t = dict(TIERS[tier])
    t.update({k: v for k, v in sizes.items() if v is not None})
    curves = CURVE_PRIORITY[: max(4, min(int(t["curves"]), len(CURVE_PRIORITY)))]
    geo = make_geology(seed, int(t["wells"]), int(t["zones"]))
    plans = plan_wells(geo, int(t["wells"]), curves, seed)
    set_log_intervals(plans, float(t["samples"]), seed)
    return t, curves, geo, plans


def make_frames(tier: str = "M", seed: int = 20261126, jobs: int = 1, planned=None, **sizes) -> dict:
    """The field as the keyword arguments of ``logatlas.from_frames``: a long log table (one
    row per sample, sorted by well and MD), wellheads, picks, discrete codes, zonation and
    focus zones. Same wells and values as the files ``main`` writes, before the files' unit
    quirks (feet, percent, kg/m3) and text rounding."""
    t, curves, geo, plans = planned or plan(tier, seed, **sizes)
    work = [(geo, p, seed) for p in plans]
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as pool:
            results = list(pool.map(frames_well, work, chunksize=4))
    else:
        results = [frames_well(w) for w in work]
    logs = pd.concat([r["frame"] for r in results if r["frame"] is not None], ignore_index=True)
    k_n = len(geo.zone_names)
    return {
        "logs": logs,
        "wells": pd.DataFrame({"WELL": [p.name for p in plans], "X": [p.x for p in plans], "Y": [p.y for p in plans],
                               "KB": [p.kb for p in plans]}),
        "tops": pd.DataFrame([r for res in results for r in res["picks"]], columns=["WELL", "PICK", "MD"]),
        "codes": {"FACIES": dict(sorted(FACIES_CODES.items())),
                  "ZONELOG": {0: "Above", **{i + 1: n for i, n in enumerate(geo.zone_names)}, k_n + 1: "Below"}},
        "zonation": {"source": "tops", "exclude": ["Seabed", "Ash Marker", "Chalk"]},
        "focus_zones": geo.zone_names[:3],
        "name": f"Synthetic mature field ({tier}, from frames)",
    }


def write_columnar(a, t, curves, geo, plans, out: Path, t0: float) -> int:
    """``--format columnar``: the wells as DataFrames through from_frames into a columnar folder."""
    import warnings

    import logatlas

    frames = make_frames(a.tier, a.seed, jobs=a.jobs, planned=(t, curves, geo, plans))
    print(f"frames of {len(plans)} wells, {len(frames['logs']):,} samples in {time.perf_counter() - t0:.1f} s",
          file=sys.stderr)
    grid = None
    if t["grid"]:
        gdir = out.with_name(out.name.removesuffix(".logatlas") + "_grid")
        if gdir.exists():
            shutil.rmtree(gdir)
        gdir.mkdir(parents=True)
        spec = write_grid(geo, t["grid"], gdir, a.seed)
        grid = {**spec, "geometry": str(gdir / spec["geometry"]),
                "properties": [{**q, "file": str(gdir / q["file"])} for q in spec["properties"]]}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the load warnings stay in the project
        project = logatlas.from_frames(**frames, grid=grid)
    del frames
    path = logatlas.save(project, out)
    print(json.dumps({"tier": a.tier, "seed": a.seed, "wells": len(project.wells), "folder": str(path),
                      "samples": int(sum(len(w.data) for w in project.wells.values())),
                      "bytes": sum(f.stat().st_size for f in path.iterdir() if f.is_file()),
                      "seconds": round(time.perf_counter() - t0, 1)}), file=sys.stderr)
    return 0


# ------------------------------------------------------------------------------ grid
def write_grid(geo: Geology, dims: tuple[int, int, int], out: Path, seed: int) -> dict:
    """Corner-point grid over the field with one subgrid per zone, PHIT / KLOGH / FACIES properties."""
    import xtgeo

    ncol, nrow, nlay = dims
    k_n = len(geo.zone_names)
    share = np.maximum(geo.zone_mean / geo.zone_mean.sum() * nlay, 1.0)
    lay = np.maximum(np.floor(share).astype(int), 1)
    while lay.sum() > nlay:
        lay[np.argmax(lay)] -= 1
    while lay.sum() < nlay:
        lay[np.argmax(share - lay)] += 1
    dx, dy = geo.width / ncol, geo.height / nrow
    px = geo.x0 + dx * np.arange(ncol + 1)
    py = geo.y0 + dy * np.arange(nrow + 1)
    gx, gy = np.meshgrid(px, py, indexing="ij")
    surf = geo.surfaces(gx.ravel(), gy.ravel()).reshape(k_n + 1, ncol + 1, nrow + 1)
    # layer boundaries: proportional layering inside each zone
    zl = np.empty((nlay + 1, ncol + 1, nrow + 1), dtype=np.float32)
    kk = 0
    for k in range(k_n):
        for j in range(lay[k]):
            zl[kk] = surf[k] + (surf[k + 1] - surf[k]) * (j / lay[k])
            kk += 1
    zl[nlay] = surf[k_n]
    coords = np.empty((ncol + 1, nrow + 1, 6))
    coords[..., 0], coords[..., 1], coords[..., 2] = gx, gy, float(zl.min()) - 10
    coords[..., 3], coords[..., 4], coords[..., 5] = gx, gy, float(zl.max()) + 10
    zcorn = np.repeat(np.moveaxis(zl, 0, 2)[..., None], 4, axis=3).astype(np.float32)  # (ncol+1, nrow+1, nlay+1, 4)
    actnum = np.ones((ncol, nrow, nlay), dtype=np.int32)
    starts = np.r_[0, np.cumsum(lay)]
    subgrids = {geo.zone_names[k]: range(int(starts[k]) + 1, int(starts[k + 1]) + 1) for k in range(k_n)}
    grid = xtgeo.Grid(coords, zcorn, actnum, subgrids=subgrids, name="synthgrid")
    (out / "grid").mkdir(exist_ok=True)
    grid.to_file(str(out / "grid" / "synthgrid.roff"), fformat="roff")
    # properties at cell centres
    rng = np.random.default_rng([seed, 8])
    cxs, cys = (px[:-1] + px[1:]) / 2, (py[:-1] + py[1:]) / 2
    mx, my = np.meshgrid(cxs, cys, indexing="ij")
    phi_lat, fac_lat = geo.f_phi(mx.ravel(), my.ravel()).reshape(ncol, nrow), geo.f_fac(mx.ravel(), my.ravel()).reshape(ncol, nrow)
    zone_of_layer = np.repeat(np.arange(k_n), lay)
    cz = (zl[:-1] + zl[1:]) / 2  # (nlay, ncol+1, nrow+1) -> centre depth per column approx
    czc = (cz[:, :-1, :-1] + cz[:, 1:, 1:]) / 2
    cx = (mx - geo.centre[0]) / (geo.width / 2)
    phi = np.empty((ncol, nrow, nlay), dtype=np.float32)
    fac = np.empty((ncol, nrow, nlay), dtype=np.float32)
    for k in range(nlay):
        zk = zone_of_layer[k]
        g = 0.55 * fac_lat + 0.85 * rng.normal(size=(ncol, nrow)) * 0.6 + 0.4 * rng.normal()
        thr = _norm_ppf(1 - np.clip(geo.zone_ntg[zk] - 0.12 * cx, 0.05, 0.95))
        sand = g > thr
        if geo.zone_env[zk] == "fluvial":
            f = np.where(sand, 1, np.where(g > thr - 0.35, 2, 0))
        else:
            f = np.where(sand, 12, np.where(g > thr - 0.6, 11, 10))
        ps = geo.zone_phi[zk] + 0.025 * phi_lat - 0.02 * cx - 4e-5 * (czc[k] - 2600.0) + 0.012 * rng.normal(size=(ncol, nrow))
        phi[:, :, k] = np.clip(np.where(sand, ps, np.where(np.isin(f, (2, 11)), ps - 0.06, 0.07)), 0.01, 0.38)
        fac[:, :, k] = f
    klogh = np.clip(10 ** (-2.0 + 17.0 * (phi - 0.03) + 0.3 * rng.normal(size=phi.shape).astype(np.float32)), 0.001, 20000)
    codes = {k: v for k, v in sorted(FACIES_CODES.items()) if k != 5 and k != 6}
    for name, values, discrete in (("PHIT", phi, False), ("KLOGH", klogh, False), ("FACIES", fac, True)):
        if discrete:
            prop = xtgeo.GridProperty(grid, name=name, values=values.astype(np.int32), discrete=True, codes=codes)
        else:
            prop = xtgeo.GridProperty(grid, name=name, values=values.astype(np.float32))
        prop.to_file(str(out / "grid" / f"synthgrid--{name.lower()}.roff"), fformat="roff", name=name)
    zones = []
    k0 = 1
    for k in range(k_n):
        zones.append({"zone": geo.zone_names[k], "k0": k0, "k1": k0 + int(lay[k]) - 1})
        k0 += int(lay[k])
    return {
        "geometry": "grid/synthgrid.roff",
        "properties": [
            {"name": "PHIT", "file": "grid/synthgrid--phit.roff", "curve": "PHIT"},
            {"name": "KLOGH", "file": "grid/synthgrid--klogh.roff", "curve": "KLOGH"},
            {"name": "FACIES", "file": "grid/synthgrid--facies.roff", "curve": "FACIES", "discrete": True},
        ],
        "zones": zones,
    }


# ------------------------------------------------------------------------------ main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tier", choices=sorted(TIERS), default="M", help="size defaults (S M L XL)")
    ap.add_argument("--out", required=True, help="output project folder (replaced if it exists)")
    ap.add_argument("--wells", type=int)
    ap.add_argument("--samples", type=float, help="approximate total number of log samples")
    ap.add_argument("--curves", type=int, help="number of distinct canonical curves (max 25)")
    ap.add_argument("--zones", type=int)
    ap.add_argument("--grid", help="grid dimensions NCOLxNROWxNLAY")
    ap.add_argument("--no-grid", action="store_true")
    ap.add_argument("--seed", type=int, default=20261126)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--format", choices=("files", "columnar"), default="files",
                    help="files: a project folder of LAS / RMS / CSV files (default); columnar: the same wells as "
                         "DataFrames through logatlas.from_frames into a columnar .logatlas folder")
    a = ap.parse_args(argv)
    sizes = {k: int(getattr(a, k)) for k in ("wells", "samples", "curves", "zones") if getattr(a, k) is not None}
    if a.grid:
        sizes["grid"] = tuple(int(v) for v in a.grid.lower().split("x"))
    t0 = time.perf_counter()
    t, curves, geo, plans = plan(a.tier, a.seed, **sizes)
    if a.no_grid:
        t["grid"] = None
    print(f"planned {len(plans)} wells in {time.perf_counter() - t0:.1f} s", file=sys.stderr)
    out = Path(a.out).resolve()
    if a.format == "columnar":
        return write_columnar(a, t, curves, geo, plans, out, t0)
    if out.exists():
        shutil.rmtree(out)
    for d in ("wells", "trajectories", "polylines"):
        (out / d).mkdir(parents=True)

    work = [(geo, p, a.seed, out) for p in plans]
    results = []
    if a.jobs > 1:
        with ProcessPoolExecutor(a.jobs) as pool:
            for i, r in enumerate(pool.map(build_well, work, chunksize=4)):
                results.append(r)
                if (i + 1) % 100 == 0:
                    print(f"  {i + 1} wells written ({time.perf_counter() - t0:.0f} s)", file=sys.stderr)
    else:
        results = [build_well(w) for w in work]
    n_samples = sum(r["samples"] for r in results)

    pd.DataFrame([r for res in results for r in res["picks"]], columns=["well", "pick", "md"]).to_csv(out / "tops.csv", index=False)
    pd.DataFrame({"well": [p.name for p in plans], "x": np.round([p.x for p in plans], 2),
                  "y": np.round([p.y for p in plans], 2), "kb": [p.kb for p in plans]}).to_csv(out / "wellheads.csv", index=False)
    cpi = [r["cpi"] for r in results if r["cpi"] is not None]
    if cpi:
        pd.concat(cpi, ignore_index=True).to_csv(out / "wells" / "cpi_delivery_2009.csv", index=False, float_format="%.4f", na_rep="-999.25")
    # field outline: an ellipse around the dome
    cx, cy = geo.centre
    ang = np.linspace(0, 2 * np.pi, 120)
    pol = np.c_[cx + 0.47 * geo.width * np.cos(ang), cy + 0.47 * geo.height * np.sin(ang), np.zeros(ang.size)]
    np.savetxt(out / "polylines" / "field_outline.pol", pol, fmt="%.2f")

    manifest = {
        "name": f"Synthetic mature field ({a.tier if not any(getattr(a, k) for k in ('wells', 'samples', 'curves', 'zones')) else 'custom'})",
        "description": f"Benchmark field from scripts/make_synthetic_field.py: {len(plans)} wells, {n_samples:,} log samples, "
                       f"{len(geo.zone_names)} zones, seed {a.seed}. Synthetic; not real data.",
        "attribution": "Synthetic (LogAtlas benchmark generator)",
        "crs": None,
        "zonation": {"source": "tops", "exclude": ["Seabed", "Ash Marker", "Chalk"]},
        "focusZones": geo.zone_names[:3],
        "polylines": [{"file": "polylines/field_outline.pol", "name": "Field outline", "closed": True}],
    }
    if t["grid"]:
        tg = time.perf_counter()
        manifest["grid"] = write_grid(geo, t["grid"], out, a.seed)
        print(f"grid {t['grid']} written in {time.perf_counter() - tg:.1f} s", file=sys.stderr)
    (out / "project.json").write_text(json.dumps(manifest, indent=2))
    kinds = pd.Series([p.kind for p in plans]).value_counts().to_dict()
    vint = pd.Series([p.vintage for p in plans]).value_counts().to_dict()
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    summary = {"tier": a.tier, "seed": a.seed, "wells": len(plans), "samples": n_samples, "curves": curves,
               "zones": len(geo.zone_names), "grid": t["grid"], "kinds": kinds, "vintages": vint,
               "bytes": size, "seconds": round(time.perf_counter() - t0, 1)}
    (out / "GENERATED.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
