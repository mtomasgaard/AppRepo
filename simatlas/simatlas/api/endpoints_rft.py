"""RFT and PLT: a well's pressure profile (measured vs simulated, by run), flow per connection and per
zone over time, and the RFT misfit of a run."""

from __future__ import annotations

import numpy as np

from ..analysis import rft as rf
from ..analysis.summary import report_ms
from ..encoding import nd
from .core import ApiError, endpoint
from .endpoints_map import _run, matching_step


def _ms(series) -> np.ndarray:
    return np.asarray(series, dtype="datetime64[ms]").astype(np.int64).astype(np.float64)


def _zones_along(p, cells: np.ndarray) -> list[dict]:
    """Zone tops and bases (depth) where the well crosses them, from its connection cells' corners."""
    zk, names = rf.zone_of_layers(p)
    if not names or cells.size == 0:
        return []
    g = p.grid
    _, _, K = g.ijk()
    corners = g.corners(cells)  # (n, 8, 3)
    top = corners[:, :4, 2].mean(1)
    base = corners[:, 4:, 2].mean(1)
    out = []
    zc = zk[K[cells]]
    for z, name in enumerate(names):
        m = zc == z
        if m.any():
            out.append({"name": name, "index": z, "top": float(top[m].min()), "base": float(base[m].max())})
    return out


@endpoint(cache=True)
def well_profile(api, well: str, runs: list[str], step: int = 0):
    """Pressure along a well against depth for each run (at the report step and at the well's surveys),
    measured points, the initial profile, zones crossed, and flow per connection at the step (PLT)."""
    p = api.require_project()
    if not runs:
        raise ApiError("no run")
    ra = _run(p, runs[0])
    s_a = max(0, min(int(step), ra.nsteps - 1))
    cz = p.grid.centres[:, 2]
    zk, znames = rf.zone_of_layers(p)
    _, _, K = p.grid.ijk()

    def conns_at(run, st):
        c = run.connections
        if not len(c):
            return c
        d = c[(c["well"] == well) & (c["step"] == st) & (c["active"] >= 0)]
        if not len(d):  # the well is not there yet / any more: use its connections at the nearest step
            d_all = c[(c["well"] == well) & (c["active"] >= 0)]
            if not len(d_all):
                return d_all
            near = int(d_all["step"].iloc[np.argmin(np.abs(d_all["step"].to_numpy() - st))])
            d = d_all[d_all["step"] == near]
        return d.sort_values("order")

    obs = p.observed_rft
    obs = obs[obs["well"] == well] if len(obs) else obs
    survey_ms = set(_ms(obs["date"]).tolist()) if len(obs) else set()
    out_runs = []
    zones = []
    for n, rid in enumerate(runs):
        r = _run(p, rid)
        st = s_a if n == 0 else matching_step(ra, s_a, r)
        c = conns_at(r, st)
        cells = c["active"].to_numpy().astype(np.int64) if len(c) else np.zeros(0, np.int64)
        if n == 0:
            zones = _zones_along(p, cells)
        entry = {"id": rid, "step": st, "depth": nd(cz[cells], "f4"), "k": nd(K[cells], "i4"),
                 "zone": nd(zk[K[cells]] if cells.size else np.zeros(0), "i2")}
        dyn = r.dynamic_names()
        if "PRESSURE" in dyn and cells.size:
            pa = r.dynamic_array("PRESSURE")
            entry["pressure"] = nd(pa[st][cells], "f4")
            entry["initial"] = nd(pa[0][cells], "f4")
        for name in ("SWAT", "SGAS"):
            if name in dyn and cells.size:
                entry[name.lower()] = nd(r.dynamic_array(name)[st][cells], "f4")
        if cells.size and all(x in c.columns for x in ("orat", "wrat", "grat")):
            entry["plt"] = {x: nd(c[x].to_numpy(dtype=np.float32), "f4") for x in ("orat", "wrat", "grat")}
            entry["open"] = nd(c["open"].to_numpy().astype(np.uint8), "u1")
        sim = r.rft
        sim = sim[sim["well"] == well] if len(sim) else sim
        if len(sim):
            sim = sim.sort_values(["date", "depth"])
            entry["rft"] = {"t": nd(_ms(sim["date"]), "f8"), "depth": nd(sim["depth"].to_numpy(), "f4"),
                            "pressure": nd(sim["pressure"].to_numpy(), "f4")}
            survey_ms |= set(_ms(sim["date"]).tolist())
        if len(obs):
            o = obs.reset_index(drop=True)
            entry["atObs"] = nd(rf.simulated_at(p, r, o), "f4")
        out_runs.append(entry)
    res = {"well": well, "runs": out_runs, "zones": zones, "zoneNames": znames, "surveys": sorted(survey_ms),
           "unit": "psia" if p.units == "FIELD" else "bar", "stepMs": float(report_ms(ra)[s_a])}
    if len(obs):
        o = obs.reset_index(drop=True)
        res["observed"] = {"t": nd(_ms(o["date"]), "f8"), "depth": nd(o["depth"].to_numpy(), "f4"),
                           "pressure": nd(o["pressure"].to_numpy(), "f4"),
                           "error": nd(o["error"].to_numpy() if "error" in o.columns else np.zeros(len(o)), "f4")}
    return res


@endpoint(cache=True)
def well_zone_flow(api, well: str, run: str | None = None):
    """Flow of a well per zone (or per layer when there are no zones) at every report step, from the
    connection rates: oil, water and gas matrices (nsteps x groups); injection is negative."""
    p = api.require_project()
    r = _run(p, run) or p.run()
    c = r.connections
    zk, names = rf.zone_of_layers(p)
    if not names:
        names = [f"K{k + 1}" for k in range(p.grid.nz)]
        zk = np.arange(p.grid.nz, dtype=np.int32)
    ng = len(names)
    res = {"names": names, "t": nd(report_ms(r), "f8"), "available": False}
    if not len(c) or not all(x in c.columns for x in ("orat", "wrat", "grat")):
        return res
    d = c[c["well"] == well]
    if not len(d):
        return res
    st = d["step"].to_numpy()
    grp = zk[d["k"].to_numpy()]
    ok = grp >= 0
    for x in ("orat", "wrat", "grat"):
        m = np.zeros((r.nsteps, ng), dtype=np.float64)
        np.add.at(m, (st[ok], grp[ok]), d[x].to_numpy(dtype=np.float64)[ok])
        res[x] = nd(m, "f4")
    res["available"] = True
    return res


@endpoint(cache=True)
def rft_misfit(api, run: str | None = None):
    """RFT misfit of a run: per well RMS / bias (pressure units) and every measured point with its
    simulated value (for a cross-plot)."""
    p = api.require_project()
    r = _run(p, run) or p.run()
    m = rf.misfit(p, r)
    if m is None:
        return {"available": False}
    o = m["obs"]
    zk, _ = rf.zone_of_layers(p)
    k = o["k"].to_numpy() if "k" in o.columns else np.full(len(o), -1)
    zone = np.where(k >= 0, zk[np.clip(k, 0, p.grid.nz - 1)], -1)
    return {"available": True, "wells": m["wells"], "rms": nd(m["rms"], "f4"), "bias": nd(m["bias"], "f4"),
            "n": nd(m["n"], "i4"), "totalRms": m["total_rms"], "points": m["points"],
            "obs": nd(o["pressure"].to_numpy(), "f4"), "sim": nd(m["sim"], "f4"), "well": nd(m["well_index"], "i4"),
            "t": nd(_ms(o["date"]), "f8"), "zone": nd(zone, "i2"), "unit": "psia" if p.units == "FIELD" else "bar",
            "scale": rf.pressure_scale(p)}
