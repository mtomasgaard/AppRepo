"""Summary vectors: catalogue, series on a common time axis, history-match misfit."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from ..store import Run, StoreError

KIND_OF = {"F": "field", "W": "well", "G": "group", "R": "region", "B": "block", "C": "connection",
           "A": "aquifer", "S": "segment"}
LABELS = {
    "OPR": "Oil rate", "WPR": "Water rate", "GPR": "Gas rate", "LPR": "Liquid rate", "VPR": "Reservoir voidage rate",
    "OPT": "Cum. oil", "WPT": "Cum. water", "GPT": "Cum. gas", "LPT": "Cum. liquid",
    "WIR": "Water injection rate", "GIR": "Gas injection rate", "WIT": "Cum. water injected", "GIT": "Cum. gas injected",
    "WCT": "Water cut", "GOR": "Gas-oil ratio", "BHP": "Bottom-hole pressure", "THP": "Tubing-head pressure",
    "PR": "Pressure", "OIP": "Oil in place", "WIP": "Water in place", "GIP": "Gas in place", "BP": "Block pressure",
    "PI": "Productivity index", "OE": "Oil recovery", "MCTL": "Control mode",
}


def epoch_ms(run: Run) -> np.ndarray:
    t = run.summary
    if t is None:
        return np.zeros(0)
    return t.column("DATE").cast("int64").to_numpy().astype(np.float64)


def report_ms(run: Run) -> np.ndarray:
    return np.array([pd.Timestamp(d).value // 10**6 for d in run.dates], dtype=np.float64)


def split(name: str) -> tuple[str, str | None]:
    kw, _, rest = name.partition(":")
    return kw, (rest or None)


def label(kw: str) -> str:
    base = kw[1:]
    hist = base.endswith("H") and base[:-1] in LABELS
    if hist:
        base = base[:-1]
    lab = LABELS.get(base, kw)
    return lab + (" (history)" if hist else "")


def catalogue(run: Run) -> dict:
    """Vectors grouped by kind and keyword: {kind: {keyword: [entity names]}} plus units."""
    out: dict[str, dict[str, list[str]]] = {}
    for n in run.vector_names():
        kw, ent = split(n)
        kind = KIND_OF.get(kw[:1], "other")
        out.setdefault(kind, {}).setdefault(kw, []).append(ent or "")
    units = run.units
    return {"groups": out, "units": {k: v for k, v in units.items() if k.split(":")[0] in
                                     {kw for g in out.values() for kw in g}} if units else {},
            "labels": {kw: label(kw) for g in out.values() for kw in g}}


def history_name(name: str) -> str | None:
    """WOPR:A -> WOPRH:A (the Eclipse history vector) when the keyword has one."""
    kw, ent = split(name)
    if kw.endswith("H"):
        return None
    return f"{kw}H" + (f":{ent}" if ent else "")


def history_end_index(run: Run) -> int:
    """Index of the last summary row with any history data (the end of the history period)."""
    names = [n for n in run.vector_names() if re.match(r"^[FW](OPR|WPR|GPR|WIR|GIR)H(:|$)", n)]
    if not names:
        return len(run.summary_days) - 1
    last = 0
    for n in names[:400]:
        v = run.vector(n)
        nz = np.flatnonzero(np.abs(v) > 0)
        if nz.size:
            last = max(last, int(nz[-1]))
    return last


def misfit(run: Run, keywords: list[str], wells: list[str] | None = None) -> dict:
    """Normalised history-match misfit per well and keyword over the history period.

    ``nrms`` = RMS(sim - hist) / mean(|hist|) over rows where the history is non-zero or the
    simulated value is non-zero; ``bias`` = mean(sim - hist) / mean(|hist|) (positive = simulated too high).
    """
    end = history_end_index(run) + 1
    names = run.vector_names()
    have = set(names)
    if wells is None:
        wells = sorted({split(n)[1] for n in names if n.startswith("W") and split(n)[1]})
    nrms = np.full((len(wells), len(keywords)), np.nan, dtype=np.float32)
    bias = np.full_like(nrms, np.nan)
    for a, w in enumerate(wells):
        for b, kw in enumerate(keywords):
            s, h = f"{kw}:{w}", f"{kw}H:{w}"
            if s not in have or h not in have:
                continue
            sv = run.vector(s)[:end].astype(np.float64)
            hv = run.vector(h)[:end].astype(np.float64)
            m = (np.abs(hv) > 0) | (np.abs(sv) > 0)
            if m.sum() < 2:
                continue
            scale = np.mean(np.abs(hv[m]))
            if scale <= 0:
                continue
            d = sv[m] - hv[m]
            nrms[a, b] = np.sqrt(np.mean(d * d)) / scale
            bias[a, b] = np.mean(d) / scale
    return {"wells": wells, "keywords": keywords, "nrms": nrms, "bias": bias, "historyEndMs":
            float(epoch_ms(run)[end - 1]) if end > 0 and run.summary is not None else None}


def downsample(t: np.ndarray, v: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """Min/max-preserving reduction to about ``n`` points (sparklines)."""
    if t.size <= n or n <= 4:
        return t, v
    edges = np.linspace(0, t.size, n // 2 + 1).astype(int)
    keep = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        seg = v[a:b]
        if not np.isfinite(seg).any():
            keep.append(a)
            continue
        i0, i1 = a + int(np.nanargmin(seg)), a + int(np.nanargmax(seg))
        keep.extend(sorted({i0, i1}))
    keep = np.unique(np.array(keep + [0, t.size - 1]))
    return t[keep], v[keep]


def value_at(run: Run, name: str, ms: float) -> float | None:
    """Value of a vector at a time (last summary row at or before it)."""
    if not run.has_vector(name):
        return None
    t = epoch_ms(run)
    i = int(np.searchsorted(t, ms, side="right")) - 1
    if i < 0:
        return 0.0
    v = float(run.vector(name)[i])
    return v if np.isfinite(v) else None


def require(run: Run, name: str) -> np.ndarray:
    if not run.has_vector(name):
        raise StoreError(f"run {run.id!r} has no vector {name!r}")
    return run.vector(name)
