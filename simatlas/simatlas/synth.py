"""Seeded synthetic simulation results at large-field scale (performance work, demos, tests).

Not a simulator: plausible, internally consistent-looking results made fast with numpy.
A faulted, rotated anticline with three zones, a gas cap and an aquifer; vertical, deviated and
horizontal producers; injectors around the flanks (one per sector) plus infill injectors between
producers. Producer rates are scaled so the reference run recovers a plausible share of the oil in
place. Pressure: fault-block tanks (partly communicating), aquifer support strongest on the flanks,
regional depletion around groups of wells and rate-driven drawdown cones (deeper with lower
permeability); bottom-hole pressures follow the connected cells' pressure. Contacts move by volume
(aquifer influx, gas-cap expansion), water sweeps out from injectors per zone (permeability-weighted)
and gas is liberated below the bubble point. History vectors are the "truth" run plus noise (the same
noise in every run), so each run has a history-match misfit.

    python scripts/make_synthetic.py --tier M --out /data/M.simatlas
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import store

TIERS = {
    #       nx   ny   nz  wells steps(report)  months/report  runs
    "XS": (24, 30, 8, 8, 12, 3, 3),
    "S": (60, 80, 20, 24, 40, 3, 3),
    "M": (150, 200, 40, 120, 120, 1, 2),
    "L": (220, 280, 50, 400, 200, 1, 1),
    "XL": (300, 400, 50, 1000, 300, 1, 1),
    "ENS": (48, 60, 12, 20, 40, 3, 1),   # small grid for ensembles (many realisations)
}


@dataclass
class RunParams:
    id: str
    name: str
    perm_mult: float = 1.0       # sweep speed
    aquifer: float = 1.0         # contact rise / pressure support
    decline: float = 1.0         # decline-rate multiplier
    bt_mult: float = 1.0         # breakthrough-time multiplier
    zone_contrast: float = 1.0   # how much more the high-permeability zones deplete (RFT signature)
    seed: int = 0
    ensemble: str | None = None  # realisation of this ensemble
    realization: int | None = None
    well_bias: dict = field(default_factory=dict)


RUNS = [
    RunParams("base", "Base case", seed=1),
    RunParams("hm2", "History match 2", perm_mult=0.92, aquifer=1.15, decline=0.95, bt_mult=1.12, zone_contrast=0.75,
              seed=2),
    RunParams("lowaq", "Weak aquifer", perm_mult=1.0, aquifer=0.55, decline=1.1, bt_mult=1.25, seed=3),
]
TRUTH = RunParams("truth", "truth", perm_mult=0.9, aquifer=1.2, decline=0.93, bt_mult=1.15, zone_contrast=0.6, seed=99)


def _smooth(rng: np.random.Generator, shape: tuple[int, int], corr: float) -> np.ndarray:
    """Gaussian random field (zero mean, unit std) on a lattice via FFT filtering."""
    ny, nx = shape
    w = rng.standard_normal(shape)
    ky = np.fft.fftfreq(ny)[:, None]
    kx = np.fft.rfftfreq(nx)[None, :]
    f = np.exp(-2 * (math.pi * corr) ** 2 * (kx ** 2 + ky ** 2))
    s = np.fft.irfft2(np.fft.rfft2(w) * f, s=shape)
    return (s - s.mean()) / (s.std() + 1e-12)


def _conv2(a: np.ndarray, kernel_hat: np.ndarray, shape) -> np.ndarray:
    return np.fft.irfft2(np.fft.rfft2(a, s=shape) * kernel_hat, s=shape)


def make(path: str | Path, tier: str = "S", *, runs: int | None = None, nsteps: int | None = None,
         seed: int = 0, overwrite: bool = True, progress=None, ensemble: int | None = None,
         ensemble_name: str = "prior") -> Path:
    """Build a synthetic project. ``ensemble``: also add that many realisations (uncertain aquifer,
    permeability, decline, breakthrough and zone contrast sampled from a prior) as ensemble
    ``ensemble_name``."""
    nx, ny, nz, nwells, nrep, months, nruns = TIERS[tier]
    if nsteps is not None:
        nrep = int(nsteps)
    nruns = nruns if runs is None else int(runs)
    rng = np.random.default_rng(seed)
    out = store.create_project(path, f"Synthetic {tier}", crs="synthetic UTM", overwrite=overwrite)

    # ---- geometry: rotated lattice, anticline, faults, zones -----------------------------------
    dx, dy = 100.0, 100.0
    ang = math.radians(20.0)
    x0, y0 = 450000.0, 6700000.0
    ii, jj = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1))  # pillars (ny+1, nx+1)
    u = ii * dx
    v = jj * dy
    px = x0 + u * math.cos(ang) - v * math.sin(ang)
    py = y0 + u * math.sin(ang) + v * math.cos(ang)
    Lx, Ly = nx * dx, ny * dy
    un, vn = (u - Lx / 2) / (Lx / 2), (v - Ly / 2) / (Ly / 2)
    top = 2000.0 + 180.0 * (un ** 2 * 0.8 + vn ** 2) + 15.0 * _smooth(rng, u.shape, 6.0)
    # two faults: throw on the far side of a line through the lattice
    f1 = (un * 0.9 + vn * 0.4) > 0.15
    f2 = (un * -0.3 + vn) > 0.35
    zones = [("Upper", 0.35), ("Middle", 0.4), ("Lower", 0.25)]
    zthick = [60.0, 70.0, 45.0]
    th_var = [_smooth(rng, u.shape, 8.0) for _ in zones]
    layer_zone = np.concatenate([[z] * max(1, round(nz * frac)) for z, (_, frac) in enumerate(zones)])[:nz]
    if layer_zone.size < nz:
        layer_zone = np.concatenate([layer_zone, [len(zones) - 1] * (nz - layer_zone.size)])
    nlz = np.bincount(layer_zone, minlength=len(zones))
    # node depths per layer interface: (nz+1, ny+1, nx+1)
    znode = np.empty((nz + 1,) + u.shape)
    znode[0] = top
    for k in range(nz):
        z = layer_zone[k]
        t = zthick[z] * (1.0 + 0.35 * th_var[z]) / nlz[z]
        if z == 0:  # upper zone thins to the crest and pinches out on one flank
            t = t * np.clip(0.4 + 0.9 * (un + 0.8), 0.0, 1.4)
        znode[k + 1] = znode[k] + np.maximum(t, 0.0)
    coord = np.zeros((ny + 1, nx + 1, 6), dtype=np.float64)
    coord[..., 0], coord[..., 1], coord[..., 2] = px, py, znode[0] - 50
    coord[..., 3], coord[..., 4], coord[..., 5] = px, py, znode[-1] + 400
    # cell corners from node depths; faults: cells on the far side moved down (corners not shared)
    zc = np.empty((nz, ny, nx, 8), dtype=np.float32)
    ci = np.arange(nx)
    cj = np.arange(ny)
    cell_f1 = f1[:-1, :-1] & f1[1:, 1:]
    cell_f2 = f2[:-1, :-1] & f2[1:, 1:]
    throw = 35.0 * cell_f1 + 22.0 * cell_f2
    for c in range(4):
        dj, di = (c >> 1) & 1, c & 1
        zc[..., c] = znode[:-1][:, cj[:, None] + dj, ci[None, :] + di] + throw
        zc[..., 4 + c] = znode[1:][:, cj[:, None] + dj, ci[None, :] + di] + throw
    thick = zc[..., 4:].mean(-1) - zc[..., :4].mean(-1)
    # field outline: an ellipse, ragged
    cu = (np.arange(nx) + 0.5) / nx * 2 - 1
    cv = (np.arange(ny) + 0.5) / ny * 2 - 1
    CU, CV = np.meshgrid(cu, cv)
    rag = 0.08 * _smooth(rng, (ny, nx), 5.0)
    inside = (CU ** 2 / 0.95 ** 2 + CV ** 2 / 0.97 ** 2) < (1.0 + rag)
    actnum = ((thick > 0.15) & inside[None]).astype(np.uint8)
    store.write_grid(out, coord, zc, actnum)
    proj = store.open_project(out)
    g = proj.grid
    I, J, K = g.ijk()
    col = g.column
    zone = layer_zone[K]
    cz = g.centres[:, 2].astype(np.float64)
    if progress:
        progress("grid", 1.0)

    # ---- static properties --------------------------------------------------------------------
    nact = g.nactive
    poro_mean = np.array([0.24, 0.20, 0.16])
    poro = np.empty(nact, dtype=np.float32)
    lat = [_smooth(rng, (ny, nx), 4.0).reshape(-1) for _ in zones]
    for k in range(nz):
        s = g.layer_slice(k)
        z = layer_zone[k]
        noise = 0.6 * lat[z][col[s]] + 0.4 * rng.standard_normal(s.stop - s.start)
        poro[s] = np.clip(poro_mean[z] + 0.035 * noise, 0.03, 0.35)
    permx = np.power(10.0, -1.0 + 14.0 * poro + 0.25 * rng.standard_normal(nact)).astype(np.float32)
    ntg = np.clip(0.55 + 1.6 * poro + 0.05 * rng.standard_normal(nact), 0.1, 1.0).astype(np.float32)
    dz = thick.reshape(-1)[g.global_index].astype(np.float32)
    porv = (poro * ntg * dx * dy * dz).astype(np.float32)
    block = (1 + (cell_f1.reshape(-1)[col]).astype(np.int32) + 2 * (cell_f2.reshape(-1)[col]).astype(np.int32))
    fipnum = block.astype(np.int32)
    store.write_static(out, "PORO", poro)
    store.write_static(out, "PERMX", permx)
    store.write_static(out, "PERMY", permx)
    store.write_static(out, "PERMZ", (permx * 0.1).astype(np.float32))
    store.write_static(out, "NTG", ntg)
    store.write_static(out, "DZ", dz)
    store.write_static(out, "PORV", porv)
    store.write_static(out, "FIPNUM", fipnum)
    store.write_static(out, "ZONE", (zone + 1).astype(np.int32))
    store.write_static(out, "DEPTH", cz.astype(np.float32))
    m = store._read_manifest(out)
    m["zones"] = [{"name": n, "k0": int(np.flatnonzero(layer_zone == z)[0]), "k1": int(np.flatnonzero(layer_zone == z)[-1])}
                  for z, (n, _) in enumerate(zones)]
    m["regions"] = {"FIPNUM": {"1": "Main", "2": "East block", "3": "North block", "4": "North-east"}}
    store._write_manifest(out, m)

    # contacts and initial state
    crest = float(np.percentile(cz, 1))
    goc = crest + 0.18 * (np.percentile(cz, 99) - crest)
    owc = crest + 0.62 * (np.percentile(cz, 99) - crest)
    swc, sorw, sgcr = 0.15, 0.22, 0.05
    sw0 = np.where(cz > owc, 1.0, swc + (1 - swc) * np.clip((cz - (owc - 25.0)) / 25.0, 0, 1) ** 3)
    sg0 = np.where(cz < goc, 1.0 - swc, 0.0)
    p0 = 200.0 + 0.0981 * 0.8 * (cz - 2000.0)
    pb = 195.0 + 0.0981 * 0.8 * (goc - 2000.0) - 0.0005 * (cz - goc)

    # ---- wells --------------------------------------------------------------------------------
    top_col = np.full(nx * ny, np.inf)
    np.minimum.at(top_col, col, cz)
    ok_col = np.isfinite(top_col)
    oil_cols = np.flatnonzero(ok_col & (top_col > goc - 20) & (top_col < owc - 15))
    n_inj = max(2, nwells // 4)
    n_prod = nwells - n_inj
    n_peri = max(2, int(round(n_inj * 0.7)))  # peripheral (flank) injectors, the rest infill

    def spread(cands: np.ndarray, n: int, avoid: np.ndarray | None = None) -> np.ndarray:
        # farthest-point sampling on the column lattice (spread wells out, away from ``avoid``)
        if cands.size == 0 or n <= 0:
            return cands[:0]
        n = min(n, cands.size)
        cy, cx = cands // nx, cands % nx
        if avoid is not None and avoid.size:
            ay, ax = avoid // nx, avoid % nx
            d = np.min((cx[:, None] - ax[None, :]) ** 2 + (cy[:, None] - ay[None, :]) ** 2, axis=1).astype(np.float64)
            chosen = []
        else:
            chosen = [int(rng.integers(cands.size))]
            d = ((cx - cx[chosen[0]]) ** 2 + (cy - cy[chosen[0]]) ** 2).astype(np.float64)
        while len(chosen) < n:
            c = int(np.argmax(d * (0.7 + 0.6 * rng.random(cands.size))))
            chosen.append(c)
            d = np.minimum(d, (cx - cx[c]) ** 2 + (cy - cy[c]) ** 2)
        return cands[np.array(chosen)]

    def ring(n: int) -> np.ndarray:
        # one injector per angular sector around the field, in the oil leg just above the contact
        cand = np.flatnonzero(ok_col & (top_col > owc - 70) & (top_col < owc - 5))
        if cand.size < n:
            cand = oil_cols
        fy, fx = (oil_cols // nx).mean(), (oil_cols % nx).mean()
        ang_c = np.arctan2(cand // nx - fy, cand % nx - fx) + rng.uniform(0, 2 * math.pi)
        sector = (np.mod(ang_c, 2 * math.pi) / (2 * math.pi) * n).astype(np.int64) % n
        pick = []
        for sct in range(n):
            mem = cand[sector == sct]
            if mem.size:
                score = np.abs(top_col[mem] - (owc - 25)) * (0.8 + 0.4 * rng.random(mem.size))
                pick.append(int(mem[np.argmin(score)]))
        return np.array(pick, dtype=np.int64)

    prod_cols = spread(oil_cols, n_prod)
    peri_cols = ring(n_peri)
    inner_cols = spread(oil_cols, n_inj - peri_cols.size, avoid=np.concatenate([prod_cols, peri_cols]))
    inj_cols = np.concatenate([peri_cols, inner_cols])
    wells: list[dict] = []
    ai = g.active_index
    for w, c0 in enumerate(prod_cols):
        kind = "horizontal" if rng.random() < 0.2 else ("deviated" if rng.random() < 0.3 else "vertical")
        wells.append(_place_well(f"P{w + 1:03d}", "prod", int(c0), kind, rng, nx, ny, nz, layer_zone, ai, cz, owc))
    for w, c0 in enumerate(inj_cols):
        wells.append(_place_well(f"I{w + 1:03d}", "winj", int(c0), "vertical", rng, nx, ny, nz, layer_zone, ai, cz, owc + 60))
    wells = [w for w in wells if w["cells"].size]
    months_total = nrep * months
    for w in wells:
        w["start"] = int(rng.integers(0, max(1, int(0.45 * months_total))))
        w["qi"] = float(rng.uniform(300, 1500)) if w["type"] == "prod" else float(rng.uniform(1500, 3500))
        w["d"] = float(rng.uniform(0.01, 0.04))
        w["bt"] = float(rng.uniform(10, 70))  # months after start to water breakthrough
        w["shut"] = int(rng.integers(months_total // 2, months_total * 2))
        w["cols"] = np.unique(col[w["cells"]])
    # scale producer rates so the "truth" run recovers a plausible share of the oil in place
    bo = 1.25
    stoiip = float((porv * np.clip(1 - sw0 - sg0, 0, 1)).sum() / bo)
    target = stoiip * 0.38 * (1 - math.exp(-months_total / 12 / 9.0))
    tr = _rates(wells, months_total, TRUTH)
    cum_oil = sum(float(tr[w["name"]]["oil"].sum()) for w in wells if w["type"] == "prod") * 30.44
    for w in wells:
        if w["type"] == "prod" and cum_oil > 0:
            w["qi"] *= target / cum_oil
    tr = _rates(wells, months_total, TRUTH)
    for w in wells:  # productivity / injectivity: 20-45 bar drawdown at the initial rate
        if w["type"] == "prod":
            w["J"] = w["qi"] / float(rng.uniform(20, 45))
        else:
            q = tr[w["name"]]["winj"]
            w["J"] = max(float(q[q > 0].mean()) if (q > 0).any() else 100.0, 1.0) / float(rng.uniform(15, 35))
    if progress:
        progress("wells", 1.0)

    # ---- time axis -----------------------------------------------------------------------------
    import pandas as pd

    start = pd.Timestamp("2010-01-01")
    month_dates = pd.date_range(start, periods=months_total + 1, freq="MS")
    rep_idx = np.arange(0, months_total + 1, months)[: nrep]
    rep_dates = month_dates[rep_idx]

    params = RUNS[:nruns] if nruns <= len(RUNS) else RUNS + [
        RunParams(f"sens{n}", f"Sensitivity {n}", perm_mult=float(rng.uniform(0.8, 1.2)),
                  aquifer=float(rng.uniform(0.6, 1.3)), decline=float(rng.uniform(0.85, 1.15)),
                  bt_mult=float(rng.uniform(0.8, 1.3)), zone_contrast=float(rng.uniform(0.4, 1.3)),
                  seed=10 + n) for n in range(nruns - len(RUNS))]
    if ensemble:
        prior = np.random.default_rng(seed + 3000)
        params = list(params) + [
            RunParams(f"{ensemble_name}-r{n:03d}", f"{ensemble_name} r{n}", perm_mult=float(np.exp(prior.normal(0, 0.15))),
                      aquifer=float(prior.uniform(0.5, 1.4)), decline=float(prior.uniform(0.85, 1.15)),
                      bt_mult=float(prior.uniform(0.8, 1.3)), zone_contrast=float(prior.uniform(0.3, 1.2)),
                      seed=100 + n, ensemble=ensemble_name, realization=n) for n in range(int(ensemble))]
    pm = _Pressure(g, col, cz, crest, goc, owc, porv, fipnum, nx, ny, month_dates, zone, permx)
    pm.calibrate(wells, tr, TRUTH, target_dp=35.0)
    truth = tr
    truth_p = pm.well_pressures(wells, truth, TRUTH)
    # measured RFTs: every producer before it starts, some wells again later (truth + gauge noise)
    rft_rng = np.random.default_rng(seed + 2000)
    surveys = []
    for w in wells:
        if w["type"] == "prod":
            surveys.append((w, max(w["start"] - 1, 0)))
        if rft_rng.random() < 0.3:
            m = int(w["start"] + rft_rng.integers(18, 48))
            if m < months_total:
                surveys.append((w, m))
    tv, tc = pm.inputs(wells, truth, TRUTH)
    obs = []
    I, J, K = g.ijk()
    for w, m in surveys:
        a = w["cells"]
        pt = p0[a] - pm.dp(tv[m], tc[m], TRUTH, a)
        for x, pv_ in zip(a, pt):
            obs.append({"well": w["name"], "date": month_dates[m], "depth": float(cz[x]),
                        "pressure": float(pv_ + 0.6 * rft_rng.standard_normal()), "error": 1.0,
                        "i": int(I[x]), "j": int(J[x]), "k": int(K[x])})
    if obs:
        store.write_observed_rft(out, pd.DataFrame(obs))
    for r, prm in enumerate(params):
        rates = _rates(wells, months_total, prm)
        hist_rng = np.random.default_rng(seed + 1000)  # same noise in every run: history is observed data
        _write_run(out, prm, g, wells, rates, truth, truth_p, pm, hist_rng, month_dates, rep_idx, rep_dates, surveys,
                   p0, pb, sw0, sg0, swc, sorw, sgcr, cz, col, zone, permx, porv, fipnum, goc, owc, nx, ny)
        if progress:
            progress("run", (r + 1) / len(params))
    return out


class _Pressure:
    """Pressure change per cell from the wells' withdrawal: block tanks (faults communicate partly),
    aquifer support that is strongest on the flanks, regional depletion around groups of wells and
    rate-driven drawdown cones (deeper with lower permeability)."""

    def __init__(self, g, col, cz, crest, goc, owc, porv, fipnum, nx, ny, month_dates, zone, permx):
        self.col, self.nx, self.ny = col, nx, ny
        self.porv = porv.astype(np.float64)
        self.pv = float(self.porv.sum())
        # zones with higher permeability are drained faster: log zone factor, PV-weighted mean 0
        nzn = int(zone.max()) + 1
        zp = np.array([np.mean(permx[zone == z]) if (zone == z).any() else 1.0 for z in range(nzn)])
        lz = 0.25 * np.log(zp / np.exp(np.mean(np.log(zp))))
        self.log_zf = lz[zone] - float((lz[zone] * self.porv).sum() / self.pv)
        self.block = fipnum.astype(np.int64)
        nb = int(self.block.max()) + 1
        self.pv_block = np.maximum(np.bincount(self.block, weights=self.porv, minlength=nb), 1.0)
        cb = np.zeros(nx * ny, dtype=np.int64)
        cb[col] = self.block
        self.col_block, self.nb = cb, nb
        h = max(0.4 * (owc - crest), 1.0)
        self.shape = np.exp(-np.maximum(owc - cz, 0.0) / h)  # 1 at / below the contact, small at the crest
        self.ct = 1.2e-4
        ncol = max(len(np.unique(col)), 1)
        self.pv_col = self.pv / ncol
        d = month_dates.values.astype("datetime64[D]").astype(np.float64)
        self.dt = np.concatenate([[0.0], np.diff(d)])
        ky = np.fft.fftfreq(ny)[:, None] * ny
        kx = np.fft.fftfreq(nx)[None, :] * nx
        dist = np.hypot(np.minimum(np.abs(ky), ny - np.abs(ky)), np.minimum(np.abs(kx), nx - np.abs(kx)))
        cone = np.exp(-dist / 2.5)
        reg = np.exp(-dist / 10.0)
        self.k_cone = np.fft.rfft2(cone)                 # peak 1: a lone well's cell sees its full cone
        self.k_reg = np.fft.rfft2(reg / reg.sum())       # sum 1: spreads withdrawn volume

    def support(self, aq: float) -> np.ndarray:
        return np.clip(0.6 * aq * self.shape, 0.0, 0.95)

    def _cum(self, rate):
        return np.cumsum(np.concatenate([[0.0], rate[:-1]]) * self.dt)

    def inputs(self, wells, rates, prm):
        """Per month: cumulative net reservoir withdrawal per column and drawdown-cone source per column."""
        nmon = self.dt.size
        void = np.zeros((nmon, self.nx * self.ny))
        cone = np.zeros((nmon, self.nx * self.ny))
        for w in wells:
            r = rates[w["name"]]
            cols = w["cols"]
            if w["type"] == "prod":
                q_res = r["oil"] * 1.25 + r["water"] * 1.02 + np.maximum(r["gas"] - r["oil"] * 110.0, 0) * 0.005
                void[:, cols] += (self._cum(q_res) / cols.size)[:, None]
                cone[:, cols] += (0.35 * (r["oil"] + r["water"]) / (w["J"] * prm.perm_mult) / cols.size)[:, None]
            else:
                void[:, cols] -= (self._cum(r["winj"] * 1.02) / cols.size)[:, None]
                cone[:, cols] -= (0.35 * r["winj"] / (w["J"] * prm.perm_mult) / cols.size)[:, None]
        return void, cone

    def calibrate(self, wells, rates, prm, target_dp: float):
        """Effective compressibility so the reference run depletes about ``target_dp`` on average."""
        void, _ = self.inputs(wells, rates, prm)
        v_end = float(void[-1].sum())
        s_mean = float((self.support(prm.aquifer) * self.porv).sum() / self.pv)
        if v_end > 0:
            self.ct = max(v_end * (1 - s_mean) / (self.pv * target_dp), 1e-6)

    def dp(self, void_m, cone_m, prm, cells=None):
        """Pressure drop of ``cells`` (all active cells when None) for one month's inputs."""
        shape = (self.ny, self.nx)
        v_tot = float(void_m.sum())
        v_blk = np.bincount(self.col_block, weights=void_m, minlength=self.nb)
        reg = np.fft.irfft2(np.fft.rfft2(void_m.reshape(shape)) * self.k_reg, s=shape).reshape(-1)
        reg = (reg - v_tot / max(self.nx * self.ny, 1)) / (self.pv_col * self.ct) * 0.12
        cn = np.fft.irfft2(np.fft.rfft2(cone_m.reshape(shape)) * self.k_cone, s=shape).reshape(-1)
        sel = slice(None) if cells is None else cells
        c = self.col[sel]
        tank = 0.8 * v_tot / (self.pv * self.ct) + 0.2 * (v_blk / (self.pv_block * self.ct))[self.block[sel]]
        s = self.support(prm.aquifer)[sel]
        zf = np.exp(prm.zone_contrast * self.log_zf[sel])
        return (tank + reg[c] / prm.perm_mult) * (1 - s) * zf + cn[c]

    def well_pressures(self, wells, rates, prm):
        """Mean pressure drop of each well's connected cells, every month."""
        void, cone = self.inputs(wells, rates, prm)
        cells = np.concatenate([w["cells"] for w in wells])
        out = np.zeros((self.dt.size, cells.size))
        for m in range(self.dt.size):
            out[m] = self.dp(void[m], cone[m], prm, cells)
        res, o = {}, 0
        for w in wells:
            n = w["cells"].size
            res[w["name"]] = (out[:, o:o + n] * self.porv[w["cells"]]).sum(1) / max(self.porv[w["cells"]].sum(), 1e-9)
            o += n
        return res


def _place_well(name, wtype, c0, kind, rng, nx, ny, nz, layer_zone, ai, cz, owc):
    j0, i0 = divmod(c0, nx)
    cells: list[int] = []
    if kind == "vertical":
        for k in range(nz):
            a = ai[(k * ny + j0) * nx + i0]
            if a >= 0 and cz[a] < owc:
                cells.append(int(a))
    else:
        steps = int(rng.integers(6, 18))
        az = rng.uniform(0, 2 * math.pi)
        di, dj = math.cos(az), math.sin(az)
        zone_k = np.flatnonzero(layer_zone == (0 if kind == "horizontal" else rng.integers(0, 3)))
        kmid = int(zone_k[len(zone_k) // 2])
        for s in range(steps):
            i = int(round(i0 + di * s))
            j = int(round(j0 + dj * s))
            if not (0 <= i < nx and 0 <= j < ny):
                break
            ks = [kmid] if kind == "horizontal" else range(max(0, kmid - 2 + s // 3), min(nz, kmid + s // 3 + 1))
            for k in ks:
                a = ai[(k * ny + j) * nx + i]
                if a >= 0 and (not cells or cells[-1] != a):
                    cells.append(int(a))
    return {"name": name, "type": wtype, "kind": kind, "head": (i0, j0), "cells": np.array(cells, dtype=np.int64)}


def _rates(wells, months_total, prm: RunParams):
    """Monthly rates per well: oil, water, gas (prod) or water injected (inj), and BHP."""
    rng = np.random.default_rng(prm.seed)
    t = np.arange(months_total + 1, dtype=np.float64)
    out = {}
    for w in wells:
        on = (t >= w["start"]) & (t < w["shut"])
        age = np.maximum(t - w["start"], 0)
        bias = 1.0 + 0.12 * rng.standard_normal()
        if w["type"] == "prod":
            liq = w["qi"] * bias / (1 + 0.8 * w["d"] * prm.decline * age) ** 1.25
            bt = w["bt"] * prm.bt_mult * (1 + 0.15 * rng.standard_normal())
            wct = 0.92 / (1 + np.exp(-(age - bt) / max(4.0, 0.25 * bt)))
            wct = np.where(age < bt * 0.6, 0.0, wct)
            oil = liq * (1 - wct) * on
            water = liq * wct * on
            gor = 110.0 * (1 + 0.6 / (1 + np.exp(-(age - 40) / 10)) * (2 - prm.aquifer))
            gas = oil * gor
            bhp = (160 - 0.25 * age * prm.decline / max(prm.aquifer, 0.3) - 0.01 * liq) * on
            out[w["name"]] = {"oil": oil, "water": water, "gas": gas, "bhp": bhp, "on": on}
        else:
            out[w["name"]] = {"shape": w["qi"] * bias * (0.85 + 0.15 * np.sin(age / 7.0)) * on, "on": on}
    # injection follows the producers' reservoir voidage (voidage replacement ratio below 1)
    vrr = 0.8 * min(1.0, 0.7 + 0.3 * prm.aquifer)
    liq_res = np.zeros_like(t)
    for w in wells:
        if w["type"] == "prod":
            r = out[w["name"]]
            liq_res += r["oil"] * 1.25 + r["water"] * 1.02
    inj = [w for w in wells if w["type"] != "prod"]
    shape_sum = np.sum([out[w["name"]]["shape"] for w in inj], axis=0) if inj else np.zeros_like(t)
    for w in inj:
        r = out[w["name"]]
        with np.errstate(divide="ignore", invalid="ignore"):
            q = np.where(shape_sum > 0, r["shape"] / shape_sum, 0.0) * vrr * liq_res / 1.02
        out[w["name"]] = {"winj": q, "bhp": (240 + 0.01 * q) * r["on"], "on": r["on"]}
    return out


def _bhp(w, r, dp_w, p0w, prm):
    """Bottom-hole pressure from the connected cells' pressure and the well's rate (monthly)."""
    if w["type"] == "prod":
        q = r["oil"] + r["water"]
        return np.maximum(p0w - dp_w - 0.65 * q / (w["J"] * prm.perm_mult), 15.0) * r["on"]
    return (p0w - dp_w + 0.65 * r["winj"] / (w["J"] * prm.perm_mult)) * r["on"]


def _write_run(out, prm, g, wells, rates, truth, truth_p, pm, hist_rng, month_dates, rep_idx, rep_dates, surveys,
               p0, pb, sw0, sg0, swc, sorw, sgcr, cz, col, zone, permx, porv, fipnum, goc, owc, nx, ny):
    import pandas as pd

    nrep = rep_idx.size
    nmon = len(month_dates)
    bo, bw = 1.25, 1.02
    run_p = pm.well_pressures(wells, rates, prm)
    p0w = {w["name"]: float((p0[w["cells"]] * porv[w["cells"]]).sum() / max(porv[w["cells"]].sum(), 1e-9)) for w in wells}
    # ----- summary ----------------------------------------------------------------------------
    S: dict[str, np.ndarray] = {}
    units: dict[str, str] = {}
    tot = {k: np.zeros(nmon) for k in ("OPR", "WPR", "GPR", "WIR")}
    for w in wells:
        n = w["name"]
        r, h = rates[n], truth[n]
        noise = lambda a: np.maximum(a * (1 + 0.05 * hist_rng.standard_normal(a.size)), 0)  # noqa: E731
        bhp, bhp_h = _bhp(w, r, run_p[n], p0w[n], prm), _bhp(w, h, truth_p[n], p0w[n], TRUTH)
        if w["type"] == "prod":
            S[f"WOPR:{n}"], S[f"WWPR:{n}"], S[f"WGPR:{n}"] = r["oil"], r["water"], r["gas"]
            S[f"WLPR:{n}"] = r["oil"] + r["water"]
            with np.errstate(divide="ignore", invalid="ignore"):
                S[f"WWCT:{n}"] = np.where(S[f"WLPR:{n}"] > 0, r["water"] / S[f"WLPR:{n}"], 0.0)
                S[f"WGOR:{n}"] = np.where(r["oil"] > 0, r["gas"] / r["oil"], 0.0)
            S[f"WBHP:{n}"] = bhp
            S[f"WOPRH:{n}"], S[f"WWPRH:{n}"], S[f"WGPRH:{n}"] = noise(h["oil"]), noise(h["water"]), noise(h["gas"])
            with np.errstate(divide="ignore", invalid="ignore"):
                lh = S[f"WOPRH:{n}"] + S[f"WWPRH:{n}"]
                S[f"WWCTH:{n}"] = np.where(lh > 0, S[f"WWPRH:{n}"] / lh, 0.0)
                S[f"WGORH:{n}"] = np.where(S[f"WOPRH:{n}"] > 0, S[f"WGPRH:{n}"] / S[f"WOPRH:{n}"], 0.0)
            S[f"WBHPH:{n}"] = np.maximum(bhp_h + 1.5 * hist_rng.standard_normal(nmon), 0) * h["on"]
            for q, key in (("OPR", "oil"), ("WPR", "water"), ("GPR", "gas")):
                tot[q] += r[key]
        else:
            S[f"WWIR:{n}"] = r["winj"]
            S[f"WWIRH:{n}"] = noise(h["winj"])
            S[f"WBHP:{n}"] = bhp
            S[f"WBHPH:{n}"] = np.maximum(bhp_h + 1.5 * hist_rng.standard_normal(nmon), 0) * h["on"]
            tot["WIR"] += r["winj"]
    dt = pm.dt
    cum = pm._cum

    for key in list(S):
        kw, n = key.split(":", 1)
        if kw in ("WOPR", "WWPR", "WGPR", "WWIR", "WOPRH", "WWPRH", "WGPRH", "WWIRH"):
            S[f"{kw[:3]}T{'H' if kw.endswith('H') else ''}:{n}"] = cum(S[key])
    for q in ("OPR", "WPR", "GPR", "WIR"):
        S[f"F{q}"] = tot[q]
        S[f"F{q[:2]}T"] = cum(tot[q])
        hk = [k for k in S if k.startswith(f"W{q}H:")]
        S[f"F{q}H"] = np.sum([S[k] for k in hk], axis=0) if hk else np.zeros(nmon)
        S[f"F{q[:2]}TH"] = cum(S[f"F{q}H"])
    with np.errstate(divide="ignore", invalid="ignore"):
        S["FWCT"] = np.where(tot["OPR"] + tot["WPR"] > 0, tot["WPR"] / (tot["OPR"] + tot["WPR"]), 0.0)
        S["FGOR"] = np.where(tot["OPR"] > 0, tot["GPR"] / tot["OPR"], 0.0)
    for k in S:
        kw = k.split(":")[0]
        units[k] = {"PR": "SM3/DAY", "IR": "SM3/DAY", "PT": "SM3", "IT": "SM3", "CT": "", "OR": "SM3/SM3", "HP": "BARSA"}.get(kw[2:4], "")

    # ----- dynamic arrays at report steps -------------------------------------------------------
    void, cone = pm.inputs(wells, rates, prm)
    support = pm.support(prm.aquifer)
    s_mean = float((support * porv).sum() / max(float(porv.sum()), 1e-9))
    # contact movement from volumes: movable oil-leg pore volume by depth, from the OWC up / GOC down
    leg = np.flatnonzero((cz > goc) & (cz < owc))
    up = leg[np.argsort(-cz[leg])]
    cum_up = np.cumsum(porv[up] * (1 - sorw - swc))
    dn = leg[np.argsort(cz[leg])]
    cum_dn = np.cumsum(porv[dn] * (1 - swc - 0.25))

    def depth_at(order, cumv, vol, default):
        if vol <= 0 or order.size == 0:
            return default
        return float(cz[order[min(int(np.searchsorted(cumv, vol)), order.size - 1)]])

    nzone = int(zone.max()) + 1
    zone_perm = np.array([np.mean(permx[zone == z]) for z in range(nzone)])
    zone_perm = zone_perm / zone_perm.mean()
    cx = g.centres[:, 0].astype(np.float64)
    cy = g.centres[:, 1].astype(np.float64)
    cell_len = 100.0
    inj_wells = [w for w in wells if w["type"] != "prod"]
    inj_cum = {w["name"]: cum(rates[w["name"]]["winj"] * bw) for w in inj_wells}

    def r_swept(w, vinj):
        a = w["cells"]
        hp = float(porv[a].sum()) if a.size else 1.0
        return math.sqrt(max(vinj, 0) / (math.pi * max(hp, 1.0) / (cell_len ** 2) * (1 - sorw - swc))) * prm.perm_mult

    near = {}  # cells each injector can reach by the last report step (computed once)
    for w in inj_wells:
        a = w["cells"]
        wx, wy = float(cx[a].mean()), float(cy[a].mean())
        rmax = r_swept(w, inj_cum[w["name"]][rep_idx[-1]]) * float(zone_perm.max()) ** 0.5 * 1.3 + 2 * cell_len
        sel = np.flatnonzero((np.abs(cx - wx) < rmax) & (np.abs(cy - wy) < rmax))
        near[w["name"]] = (sel, np.hypot(cx[sel] - wx, cy[sel] - wy))
    names = ("PRESSURE", "SWAT", "SGAS", "SOIL")
    writers = {n: store.DynamicWriter(out, prm.id, n, nrep) for n in names}
    rep_rows = []
    nreg = int(fipnum.max()) + 1
    allc = np.concatenate([w["cells"] for w in wells])
    conn_sat = []  # per report step: (so, sw, sg) at every well's connected cells
    rft_rows = []
    I, J, K = g.ijk()
    nxt = list(rep_idx[1:]) + [nmon]
    for t, m in enumerate(rep_idx):
        p = p0 - pm.dp(void[m], cone[m], prm)
        v_net = max(float(void[m].sum()), 0.0)
        owc_t = depth_at(up, cum_up, v_net * s_mean, owc)
        goc_t = depth_at(dn, cum_dn, v_net * 0.12 / max(prm.aquifer, 0.3), goc)
        sw = np.where(cz > owc_t, np.maximum(sw0, 1 - sorw), sw0)
        for w in inj_wells:  # injector sweep, per zone with permeability weighting
            vinj = inj_cum[w["name"]][m]
            sel, d = near[w["name"]]
            if vinj <= 0 or sel.size == 0:
                continue
            r0 = r_swept(w, vinj)
            rz = r0 * np.sqrt(zone_perm[zone[sel]]) * (1 + 0.15 * np.sin(permx[sel]))
            f = 1.0 / (1.0 + np.exp((d - rz) / (0.12 * rz + 20.0)))
            swept = swc + (1 - sorw - swc) * (0.55 + 0.45 * np.clip(1 - d / np.maximum(rz, 1), 0, 1)) * f
            sw[sel] = np.maximum(sw[sel], swept)
        sg = np.where(cz < goc_t, np.maximum(sg0, 1 - swc - 0.25), sg0)
        lib = np.clip((pb - p) / 40.0, 0, 1) * 0.18 * (cz < owc_t)
        sg = np.maximum(sg, lib * (1 - sw))
        sg = np.minimum(sg, 1 - sw)
        so = np.clip(1 - sw - sg, 0, 1)
        conn_sat.append((so[allc], sw[allc], sg[allc]))
        for w, ms in surveys:  # simulated RFT at the survey dates (saturations of this report step)
            if m <= ms < nxt[t]:
                a = w["cells"]
                pr = p0[a] - pm.dp(void[ms], cone[ms], prm, a)
                for x, pv_ in zip(a, pr):
                    rft_rows.append({"well": w["name"], "date": month_dates[ms], "i": int(I[x]), "j": int(J[x]),
                                     "k": int(K[x]), "depth": float(cz[x]), "pressure": float(pv_),
                                     "swat": float(sw[x]), "sgas": float(sg[x])})
        writers["PRESSURE"][t] = p.astype(np.float32)
        writers["SWAT"][t] = sw.astype(np.float32)
        writers["SGAS"][t] = sg.astype(np.float32)
        writers["SOIL"][t] = so.astype(np.float32)
        hc = porv * so / bo
        pvr = np.maximum(np.bincount(fipnum, weights=porv, minlength=nreg)[1:], 1)
        rep_rows.append({
            "pr": np.bincount(fipnum, weights=porv * p, minlength=nreg)[1:] / pvr,
            "oip": np.bincount(fipnum, weights=hc, minlength=nreg)[1:],
            "wip": np.bincount(fipnum, weights=porv * sw / bw, minlength=nreg)[1:],
            "fpr": float((porv * p).sum() / porv.sum()),
            "foip": float(hc.sum()),
        })
    for w in writers.values():
        w.close()
    # region / field in-place vectors: report-step values interpolated to the summary times
    mi = rep_idx.astype(np.float64)
    tm = np.arange(nmon, dtype=np.float64)
    S["FPR"] = np.interp(tm, mi, [r["fpr"] for r in rep_rows])
    S["FOIP"] = np.interp(tm, mi, [r["foip"] for r in rep_rows])
    units["FPR"], units["FOIP"] = "BARSA", "SM3"
    for reg in range(nreg - 1):
        S[f"RPR:{reg + 1}"] = np.interp(tm, mi, [r["pr"][reg] for r in rep_rows])
        S[f"ROIP:{reg + 1}"] = np.interp(tm, mi, [r["oip"][reg] for r in rep_rows])
        S[f"RWIP:{reg + 1}"] = np.interp(tm, mi, [r["wip"][reg] for r in rep_rows])
        units[f"RPR:{reg + 1}"], units[f"ROIP:{reg + 1}"], units[f"RWIP:{reg + 1}"] = "BARSA", "SM3", "SM3"
    summary = pd.DataFrame({"DATE": month_dates, **{k: np.asarray(v, dtype=np.float32) for k, v in S.items()}})

    # ----- wells and connections per report step (with PLT: rates split by kh and mobility) -------
    wrows, crows = [], []
    kh = (permx.astype(np.float64) * porv)
    offs = np.cumsum([0] + [w["cells"].size for w in wells])
    for t, m in enumerate(rep_idx):
        so_t, sw_t, sg_t = conn_sat[t]
        for wi, w in enumerate(wells):
            if m < w["start"]:
                continue
            r = rates[w["name"]]
            on = bool(r["on"][m])
            wrows.append({"step": t, "well": w["name"], "type": w["type"], "open": on,
                          "head_i": w["head"][0], "head_j": w["head"][1]})
            a = w["cells"]
            sl = slice(offs[wi], offs[wi + 1])
            k_ = kh[a]

            def split(weight, total):
                tw = float(weight.sum())
                wgt = weight / tw if tw > 0 else k_ / max(float(k_.sum()), 1e-12)
                return wgt * float(total)

            if w["type"] == "prod":
                orat = split(k_ * so_t[sl] ** 2, r["oil"][m])
                wrat = split(k_ * np.maximum(sw_t[sl] - swc, 0) ** 2 * 2.0, r["water"][m])
                grat = split(k_ * sg_t[sl] ** 2 * 5.0 + 1e-9 * k_, r["gas"][m])
            else:
                orat, grat = np.zeros(a.size), np.zeros(a.size)
                wrat = -split(k_, r["winj"][m])
            for o, x in enumerate(a):
                crows.append((t, w["name"], int(I[x]), int(J[x]), int(K[x]), int(x), on, o,
                              float(orat[o]), float(wrat[o]), float(grat[o])))
    wells_df = pd.DataFrame(wrows, columns=["step", "well", "type", "open", "head_i", "head_j"])
    conns_df = pd.DataFrame(crows, columns=["step", "well", "i", "j", "k", "active", "open", "order",
                                            "orat", "wrat", "grat"])
    store.write_run(out, prm.id, dates=rep_dates, name=prm.name, summary=summary, wells=wells_df,
                    connections=conns_df, start=month_dates[0], units=units,
                    extra={"source": "synthetic", "params": {k: v for k, v in prm.__dict__.items() if k != "well_bias"},
                           **({"ensemble": prm.ensemble, "realization": prm.realization} if prm.ensemble else {})})
    if rft_rows:
        store.write_rft(out, prm.id, pd.DataFrame(rft_rows))
