"""Regions: fluids in place per region over time, recovery; run KPIs from field vectors."""

from __future__ import annotations

import numpy as np

from ..store import Project, Run
from . import props
from .summary import epoch_ms, report_ms

MAX_STEPS = 48  # cell-based in-place is computed at this many report steps at most

PHASES = {
    # phase: (summary keyword, saturation property)
    "oil": ("ROIP", "SOIL"),
    "water": ("RWIP", "SWAT"),
    "gas": ("RGIP", "SGAS"),
}


def region_property(project: Project) -> list[str]:
    """Integer static properties usable as regions (FIPNUM first)."""
    names = [n for n in project.static_names() if props.is_integer(project, n)]
    return sorted(names, key=lambda n: (n != "FIPNUM", n))


def sampled_steps(run: Run, n: int = MAX_STEPS) -> np.ndarray:
    if run.nsteps <= n:
        return np.arange(run.nsteps)
    return np.unique(np.round(np.linspace(0, run.nsteps - 1, n)).astype(int))


def inplace(project: Project, run: Run, region: str, phase: str = "oil") -> dict:
    """In-place volume per region over time.

    FIPNUM with ``R?IP:<n>`` summary vectors: the simulator's own (surface) volumes at every summary
    time. Otherwise: pore volume x saturation summed per region (reservoir volumes) at up to
    ``MAX_STEPS`` report steps.
    """
    kw, sat = PHASES[phase]
    reg = np.asarray(project.static(region)).astype(np.int64)
    ids = np.unique(reg[reg > 0])
    if region == "FIPNUM" and all(run.has_vector(f"{kw}:{i}") for i in ids) and ids.size:
        t = epoch_ms(run)
        v = np.stack([run.vector(f"{kw}:{i}").astype(np.float64) for i in ids])
        return {"ids": ids, "t": t, "v": v, "source": "summary", "unit": run.units.get(f"{kw}:{ids[0]}", "")}
    if "PORV" not in project.static_names():
        raise ValueError("no PORV: cannot compute volumes in place")
    porv = np.asarray(project.static("PORV"), dtype=np.float64)
    steps = sampled_steps(run)
    lab = np.searchsorted(ids, reg)
    lab[(reg <= 0) | (lab >= ids.size)] = ids.size  # ignored bucket
    v = np.zeros((ids.size, steps.size))
    for c, s in enumerate(steps):
        so = np.asarray(props.values(project, run, sat, int(s)), dtype=np.float64)
        w = porv * np.nan_to_num(so)
        v[:, c] = np.bincount(lab, weights=w, minlength=ids.size + 1)[: ids.size]
    unit = "rb" if project.units == "FIELD" else "rm3"
    return {"ids": ids, "t": report_ms(run)[steps], "v": v, "source": "cells", "unit": unit}


KPI_VECTORS = ["FOPT", "FWPT", "FGPT", "FWIT", "FGIT", "FOPR", "FWCT", "FGOR", "FPR", "FOIP"]


def kpis(run: Run) -> dict:
    """End-of-run field figures (None when the vector is missing)."""
    out: dict[str, float | None] = {}

    def vec(n):
        return run.vector(n).astype(np.float64) if run.has_vector(n) else None

    for n in ("FOPT", "FWPT", "FGPT", "FWIT", "FGIT"):
        v = vec(n)
        out[n] = float(v[-1]) if v is not None and v.size else None
    v = vec("FOPR")
    out["FOPRmax"] = float(v.max()) if v is not None and v.size else None
    for n in ("FWCT", "FGOR", "FPR"):
        v = vec(n)
        out[n] = float(v[-1]) if v is not None and v.size else None
    v = vec("FPR")
    out["FPR0"] = float(v[0]) if v is not None and v.size else None
    v = vec("FOIP")
    oip0 = float(v[0]) if v is not None and v.size else None
    out["FOIP0"] = oip0
    out["RF"] = (out["FOPT"] / oip0) if out["FOPT"] is not None and oip0 else None
    # plateau: months the oil rate stays within 90 % of its maximum
    fopr = vec("FOPR")
    if fopr is not None and fopr.size and fopr.max() > 0:
        t = epoch_ms(run)
        on = fopr >= 0.9 * fopr.max()
        first = int(np.argmax(on))
        last = first
        while last + 1 < on.size and on[last + 1]:
            last += 1
        out["plateauYears"] = float((t[last] - t[first]) / (365.25 * 86400e3))
    else:
        out["plateauYears"] = None
    return out
