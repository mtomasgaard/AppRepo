"""RFT (pressure surveys along a well) and PLT (flow per connection): simulated values at measured
points, misfit per well, zone of a connection.

Simulated pressure at a measured point comes from the run's own RFT table when it has the well at
that date (exact date, as the simulator wrote it); otherwise from the grid pressure at the report
step on or before the survey date (the cell of the point when i, j, k are known, else interpolated
in depth along the well's connections).
"""

from __future__ import annotations

import numpy as np

from ..store import Project, Run


def pressure_scale(project: Project) -> float:
    """Pressure difference shown as a 'poor' match (heatmap normalisation): 10 bar / 150 psi."""
    return 150.0 if project.units == "FIELD" else 10.0


def zone_of_layers(project: Project) -> tuple[np.ndarray, list[str]]:
    """Zone index per layer (-1 none) and zone names, from the manifest's zones (k ranges)."""
    nz = project.grid.nz
    zk = np.full(nz, -1, dtype=np.int32)
    names = []
    for z, d in enumerate(project.manifest.get("zones") or []):
        zk[int(d["k0"]):int(d["k1"]) + 1] = z
        names.append(str(d.get("name", f"Zone {z + 1}")))
    return zk, names


def _ms(dates) -> np.ndarray:
    return np.asarray(dates, dtype="datetime64[ms]").astype(np.int64).astype(np.float64)


def step_at(run: Run, ms: float) -> int:
    """Report step on or before ``ms`` (0 when the date is before the first step)."""
    rep = _ms(run.dates)
    return int(max(0, np.searchsorted(rep, ms, side="right") - 1))


def _active(project: Project, i, j, k) -> np.ndarray:
    g = project.grid
    i, j, k = (np.asarray(x, dtype=np.int64) for x in (i, j, k))
    ok = (i >= 0) & (j >= 0) & (k >= 0) & (i < g.nx) & (j < g.ny) & (k < g.nz)
    out = np.full(i.shape, -1, dtype=np.int64)
    out[ok] = g.active_index[(k[ok] * g.ny + j[ok]) * g.nx + i[ok]]
    return out


def simulated_at(project: Project, run: Run, obs) -> np.ndarray:
    """Simulated pressure at every row of ``obs`` (well, date, depth [, i, j, k]); NaN where unknown."""
    out = np.full(len(obs), np.nan)
    if not len(obs):
        return out
    rft = run.rft
    rft_by = {key: d for key, d in rft.groupby(["well", "date"], sort=False)} if len(rft) else {}
    have_ijk = all(c in obs.columns for c in ("i", "j", "k"))
    conns = run.connections
    pres = run.dynamic_array("PRESSURE") if "PRESSURE" in run.dynamic_names() else None
    cz = project.grid.centres[:, 2]
    for (well, date), d in obs.groupby(["well", "date"], sort=False):
        idx = d.index.to_numpy()
        pos = obs.index.get_indexer(idx)
        sim = rft_by.get((well, date))
        if sim is not None and len(sim):
            if have_ijk and (d["i"] >= 0).all():
                key = lambda f: f["i"].astype(np.int64) * 1_000_000 + f["j"].astype(np.int64) * 1000 + f["k"]  # noqa: E731
                m = dict(zip(key(sim).tolist(), sim["pressure"].tolist()))
                out[pos] = [m.get(x, np.nan) for x in key(d).tolist()]
            missing = pos[~np.isfinite(out[pos])]
            if missing.size:
                s = sim.sort_values("depth")
                out[missing] = np.interp(obs["depth"].to_numpy()[missing], s["depth"].to_numpy(), s["pressure"].to_numpy(),
                                         left=np.nan, right=np.nan)
            continue
        if pres is None:
            continue
        st = step_at(run, float(_ms([date])[0]))
        p_step = pres[st]
        if have_ijk:
            a = _active(project, d["i"], d["j"], d["k"])
            ok = a >= 0
            out[pos[ok]] = p_step[a[ok]]
        missing = pos[~np.isfinite(out[pos])]
        if missing.size and len(conns):
            c = conns[(conns["well"] == well) & (conns["step"] == st) & (conns["active"] >= 0)]
            if len(c):
                a = c["active"].to_numpy()
                order = np.argsort(cz[a])
                out[missing] = np.interp(obs["depth"].to_numpy()[missing], cz[a][order], np.asarray(p_step[a])[order],
                                         left=np.nan, right=np.nan)
    return out


def misfit(project: Project, run: Run) -> dict | None:
    """Per well: RMS and mean of (simulated - measured), number of points; None without measurements."""
    obs = project.observed_rft
    if not len(obs):
        return None
    obs = obs.reset_index(drop=True)
    sim = simulated_at(project, run, obs)
    d = sim - obs["pressure"].to_numpy()
    wells = list(dict.fromkeys(obs["well"].tolist()))
    w_idx = obs["well"].map({w: n for n, w in enumerate(wells)}).to_numpy()
    rms = np.full(len(wells), np.nan)
    bias = np.full(len(wells), np.nan)
    n = np.zeros(len(wells), dtype=np.int32)
    for k in range(len(wells)):
        m = (w_idx == k) & np.isfinite(d)
        n[k] = int(m.sum())
        if n[k]:
            rms[k] = float(np.sqrt(np.mean(d[m] ** 2)))
            bias[k] = float(np.mean(d[m]))
    ok = np.isfinite(d)
    return {"wells": wells, "rms": rms, "bias": bias, "n": n, "obs": obs, "sim": sim, "well_index": w_idx,
            "total_rms": float(np.sqrt(np.mean(d[ok] ** 2))) if ok.any() else None, "points": int(ok.sum())}
