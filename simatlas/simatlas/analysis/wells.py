"""Wells: trajectories from connection cells, types, open status per report step."""

from __future__ import annotations

import numpy as np

from ..store import Project, Run


def well_table(project: Project, run: Run) -> list[dict]:
    """Cached per run (see ``_well_table``)."""
    hit = getattr(run, "_well_table_cache", None)
    if hit is None:
        hit = _well_table(project, run)
        try:
            run._well_table_cache = hit
        except AttributeError:  # a run type without instance attributes
            pass
    return hit


def _well_table(project: Project, run: Run) -> list[dict]:
    """One entry per well: type, first / last report step, open per step, a path through its
    connection cells (cell centres in connection order, from the step with the most connections),
    head position (top of the grid above the first connection) and a path kind."""
    g = project.grid
    w = run.wells
    c = run.connections
    if w.empty:
        return []
    cen = g.centres
    out = []
    zmin = g.bbox["zmin"]
    by_well_c = {n: d for n, d in c.groupby("well", sort=False)} if not c.empty else {}
    for name, d in w.groupby("well", sort=False):
        steps = d["step"].to_numpy()
        open_ = np.zeros(run.nsteps, dtype=np.uint8)
        open_[steps[d["open"].to_numpy()]] = 1
        exists = np.zeros(run.nsteps, dtype=np.uint8)
        exists[steps] = 1
        wtype = str(d["type"].iloc[-1])
        cd = by_well_c.get(name)
        path = np.zeros((0, 3), np.float64)
        layers: list[int] = []
        cells: list[int] = []
        if cd is not None and len(cd):
            counts = cd.groupby("step").size()
            best = int(counts.idxmax())
            cs = cd[cd["step"] == best].sort_values("order")
            act = cs["active"].to_numpy()
            act = act[act >= 0]
            if act.size:
                path = np.asarray(cen[act], dtype=np.float64)
                cells = act.tolist()
                layers = sorted(set(cs["k"].tolist()))
                col = _per_column(path, cs[cs["active"] >= 0][["i", "j"]].to_numpy())
                if col.shape[0] >= 2 and path_kind(col) == "horizontal":
                    path = col
        hi, hj = int(d["head_i"].iloc[-1]), int(d["head_j"].iloc[-1])
        if path.shape[0]:
            head = [float(path[0, 0]), float(path[0, 1]), float(zmin)]
        else:
            px = g.pillar_xy(None)
            hi = min(max(hi, 0), g.nx - 1)
            hj = min(max(hj, 0), g.ny - 1)
            q = px[hj:hj + 2, hi:hi + 2].reshape(-1, 2).mean(0)
            head = [float(q[0]), float(q[1]), float(zmin)]
        out.append({
            "name": name, "type": wtype, "kind": path_kind(path), "first": int(steps.min()), "last": int(steps.max()),
            "open": open_, "exists": exists, "path": path, "head": head, "layers": layers, "cells": cells,
        })
    return out


def _per_column(path: np.ndarray, ij: np.ndarray) -> np.ndarray:
    """One point per grid column (mean of its connection cells), in the order the columns are first met:
    a horizontal well completed in several layers per column becomes a smooth trajectory."""
    key = ij[:, 0].astype(np.int64) * 1_000_003 + ij[:, 1]
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    sums = np.zeros((first.size, 3))
    np.add.at(sums, inv, path)
    pts = sums / np.bincount(inv)[:, None]
    return pts[np.argsort(first)]


def path_kind(path: np.ndarray) -> str:
    if path.shape[0] < 2:
        return "vertical"
    d = np.diff(path, axis=0)
    h = np.hypot(d[:, 0], d[:, 1]).sum()
    v = np.abs(d[:, 2]).sum()
    if h < 0.25 * max(v, 1e-6):
        return "vertical"
    if v < 0.2 * h:
        return "horizontal"
    return "deviated"
