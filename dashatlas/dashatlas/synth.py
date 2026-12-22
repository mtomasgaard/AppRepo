"""Synthetic subsurface sample datasets: one small, self-consistent oil field ("Atlas").

The structure (a faulted dome with a gas cap and an oil leg) drives everything else:
* well logs follow the zone tops and the fluid contacts;
* RFT pressures follow the fluid gradients;
* water breakthrough comes sooner in wells perforated close to the OWC;
* the Monte-Carlo volumetrics are centred on the mapped gross rock volume.

So crossplots, maps and production plots tell one story. ``python -m dashatlas samples``
rewrites ``dashatlas/samples/datasets`` (deterministic: fixed seeds).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .store import Dataset, cat, date, num

X0, Y0 = 452_000.0, 6_782_000.0  # grid origin (UTM-like metres)
NX, NY, DX = 120, 100, 100.0
GOC, OWC = 2_525.0, 2_620.0  # TVDSS, m
ZONES = ["Cap shale", "Sand A", "Sand B", "Shaly C", "Sand D", "Base shale"]
SURFACES = ["Top Sand A", "Top Sand B", "Top Shaly C", "Top Sand D", "Base reservoir"]
WELL_TYPES = ["Producer", "Water injector", "Gas injector", "Exploration"]
FACIES = ["Channel sand", "Shoreface", "Heterolithic", "Shale", "Cemented"]
MONTHS = np.arange("2015-01", "2025-01", dtype="datetime64[M]")


def _ms(d) -> np.ndarray:
    return np.asarray(d, dtype="datetime64[D]").astype("datetime64[ms]").astype(np.int64).astype(np.float64)


def _smooth(rng, n: int, corr: float, scale: float = 1.0) -> np.ndarray:
    """AR(1) noise: correlated along a log."""
    e = rng.normal(0, scale * np.sqrt(1 - corr**2), n)
    out = np.empty(n)
    acc = rng.normal(0, scale)
    for i in range(n):
        acc = corr * acc + e[i]
        out[i] = acc
    return out


# ------------------------------------------------------------------ structure
def top_reservoir(x, y):
    """Top Sand A depth (TVDSS, m): an elongated dome with a normal fault on its east flank."""
    u = (np.asarray(x) - (X0 + 5_600)) / 3_200
    v = (np.asarray(y) - (Y0 + 5_000)) / 2_300
    rot_u = 0.92 * u + 0.38 * v
    rot_v = -0.38 * u + 0.92 * v
    z = 2_660 - 200 * np.exp(-(rot_u**2 + rot_v**2) / 2) + 18 * np.sin(np.asarray(x) / 900) * np.cos(np.asarray(y) / 1_300)
    fault = (np.asarray(x) - (X0 + 8_300)) + 0.35 * (np.asarray(y) - (Y0 + 5_000))
    z = z + 45 / (1 + np.exp(-fault / 80))  # downthrown to the east
    return z + 0.004 * (np.asarray(x) - X0)  # gentle regional dip


def isochores(x, y):
    """Zone thicknesses (m) of Sand A, Sand B, Shaly C, Sand D."""
    x, y = np.asarray(x), np.asarray(y)
    a = 22 + 6 * np.sin((x - X0) / 2_500) + 3 * np.cos((y - Y0) / 1_900)
    b = 28 + 8 * np.cos((x - X0) / 3_100 + 0.5) - 4 * np.sin((y - Y0) / 2_700)
    c = 9 + 3 * np.sin((x - X0) / 1_700 + (y - Y0) / 2_100)
    d = 24 + 7 * np.sin((y - Y0) / 2_300 + 1) + 3 * np.cos((x - X0) / 1_500)
    return a, b, c, d


def porosity_trend(x, y):
    x, y = np.asarray(x), np.asarray(y)
    return 0.225 + 0.025 * np.sin((x - X0) / 3_000 + 0.7) + 0.015 * np.cos((y - Y0) / 2_200)


def surfaces() -> Dataset:
    i, j = np.meshgrid(np.arange(NX), np.arange(NY))
    x = X0 + i.ravel() * DX
    y = Y0 + j.ravel() * DX
    top = top_reservoir(x, y)
    a, b, c, d = isochores(x, y)
    thick = a + b + c + d
    base = top + thick
    phi = porosity_trend(x, y)
    ntg = np.clip((a + b + d) / thick * 0.92, 0, 1)
    oil_col = np.clip(np.minimum(base, OWC) - np.maximum(top, GOC), 0, None)
    gas_col = np.clip(np.minimum(base, GOC) - top, 0, None)
    return Dataset(
        "surfaces", "Atlas surfaces", [
            num("x", x, "m", precise=True), num("y", y, "m", precise=True),
            num("top_res", top, "m TVDSS"), num("base_res", base, "m TVDSS"), num("thickness", thick, "m"),
            num("porosity", phi, "v/v"), num("ntg", ntg, "v/v"),
            num("oil_column", oil_col, "m"), num("gas_column", gas_col, "m"),
            num("net_pay", (oil_col + gas_col) * ntg, "m"),
        ],
        "Gridded maps of the Atlas reservoir (synthetic): top and base, thickness, porosity, net pay.",
        kind="grid", grid={"nx": NX, "ny": NY, "x0": X0, "y0": Y0, "dx": DX, "dy": DX},
    )


# ---------------------------------------------------------------------- wells
def _well_plan(rng):
    """Name, platform, type, surface xy, target xy for every well."""
    plats = {"A": (X0 + 4_300, Y0 + 5_400), "B": (X0 + 7_600, Y0 + 4_400)}
    wells = []
    crest = np.array([X0 + 5_600, Y0 + 5_000])
    for p, n_prod, n_inj in (("A", 12, 4), ("B", 10, 4)):
        sx, sy = plats[p]
        for k in range(n_prod):
            ang = rng.uniform(0, 2 * np.pi)
            r = rng.uniform(300, 2_600)
            tx, ty = crest + (np.array([sx, sy]) - crest) * 0.35 + r * np.array([np.cos(ang) * 1.35, np.sin(ang)])
            wells.append((f"{p}-{k + 1:02d}", p, "Producer", sx, sy, tx, ty))
        for k in range(n_inj):
            ang = (k + rng.uniform(-0.25, 0.25)) * (2 * np.pi / n_inj) + (0.3 if p == "B" else 1.9)
            tx, ty = crest + np.array([np.cos(ang) * 4_200, np.sin(ang) * 3_000])
            wells.append((f"{p}-{n_prod + k + 1:02d}", p, "Water injector", sx, sy, tx, ty))
    wells.append(("A-17", "A", "Gas injector", *plats["A"], crest[0] - 300, crest[1] + 250))
    wells.append(("EXP-1", "Exploration", "Exploration", crest[0] + 150, crest[1] - 120, crest[0] + 150, crest[1] - 120))
    wells.append(("EXP-2", "Exploration", "Exploration", X0 + 9_300, Y0 + 3_600, X0 + 9_300, Y0 + 3_600))
    wells.append(("APP-3", "Exploration", "Exploration", X0 + 3_000, Y0 + 6_900, X0 + 3_000, Y0 + 6_900))
    return wells


def _trajectory(sx, sy, tx, ty, t_tvd, td_tvd, kop=500.0, step=25.0):
    """Build-and-hold path from (sx, sy) at sea level to the target at t_tvd, then on to td_tvd."""
    tvd = np.arange(-25.0, td_tvd + step, step)
    f = np.clip((tvd - kop) / max(t_tvd - kop, 1.0), 0, None)
    s = np.where(f < 1, 3 * f**2 - 2 * f**3, 1 + (f - 1) * 0.45)  # smoothstep, then keep drifting a little
    x = sx + (tx - sx) * s
    y = sy + (ty - sy) * s
    md = np.concatenate([[0.0], np.cumsum(np.sqrt(np.diff(x) ** 2 + np.diff(y) ** 2 + np.diff(tvd) ** 2))])
    return md, x, y, tvd


def build(seed: int = 7) -> list[Dataset]:
    rng = np.random.default_rng(seed)
    plan = _well_plan(rng)
    out: list[Dataset] = [surfaces()]

    # trajectories, tops ------------------------------------------------------
    traj: dict[str, tuple] = {}
    tcols = {k: [] for k in ("well", "type", "md", "x", "y", "tvdss")}
    tops = {k: [] for k in ("well", "surface", "md", "tvdss")}
    zone_tops: dict[str, np.ndarray] = {}
    for name, plat, wtype, sx, sy, tx, ty in plan:
        top = float(top_reservoir(tx, ty))
        a, b, c, d = (float(v) for v in isochores(tx, ty))
        zt = np.array([top, top + a, top + a + b, top + a + b + c, top + a + b + c + d])
        zone_tops[name] = zt
        td = zt[-1] + 60
        md, x, y, tvd = _trajectory(sx, sy, tx, ty, top, td, kop=rng.uniform(400, 800) if sx != tx else 1e9)
        traj[name] = (md, x, y, tvd)
        tcols["well"] += [name] * len(md)
        tcols["type"] += [wtype] * len(md)
        for k, v in (("md", md), ("x", x), ("y", y), ("tvdss", tvd)):
            tcols[k].append(v)
        for sname, z in zip(SURFACES, zt):
            tops["well"].append(name)
            tops["surface"].append(sname)
            tops["md"].append(float(np.interp(z, tvd, md)))
            tops["tvdss"].append(float(z))
    names = [p[0] for p in plan]
    out.append(Dataset("trajectories", "Well paths", [
        cat("well", tcols["well"], names), cat("type", tcols["type"], WELL_TYPES), num("md", np.concatenate(tcols["md"]), "m"),
        num("x", np.concatenate(tcols["x"]), "m", precise=True), num("y", np.concatenate(tcols["y"]), "m", precise=True),
        num("tvdss", np.concatenate(tcols["tvdss"]), "m"),
    ], "Deviation surveys, 25 m stations (synthetic)."))
    out.append(Dataset("tops", "Formation tops", [
        cat("well", tops["well"], names), cat("surface", tops["surface"], SURFACES),
        num("md", tops["md"], "m"), num("tvdss", tops["tvdss"], "m"),
    ], "Picked tops per well (synthetic)."))

    # logs ---------------------------------------------------------------------
    logged = ["EXP-1", "EXP-2", "APP-3", "A-01", "A-02", "A-03", "A-05", "A-08", "B-01", "B-02", "B-04", "B-07",
              "A-13", "B-11"]
    L = {k: [] for k in ("well", "md", "tvdss", "zone", "facies", "GR", "RHOB", "NPHI", "RT", "DT", "PHIE", "SW",
                         "VSH", "PERM", "BVW")}
    facies_p = {  # zone -> probabilities over FACIES
        "Cap shale": [0, 0, 0.05, 0.95, 0], "Sand A": [0.55, 0.3, 0.08, 0.04, 0.03],
        "Sand B": [0.25, 0.55, 0.12, 0.05, 0.03], "Shaly C": [0, 0.05, 0.45, 0.5, 0],
        "Sand D": [0.4, 0.35, 0.15, 0.06, 0.04], "Base shale": [0, 0, 0.05, 0.95, 0],
    }
    vsh_f = np.array([0.06, 0.12, 0.38, 0.82, 0.05])
    phi_f = np.array([1.08, 1.0, 0.68, 0.18, 0.25])
    perm_off = np.array([0.35, 0.0, -0.7, -2.5, -1.8])
    for w in logged:
        md, x, y, tvd = traj[w]
        zt = zone_tops[w]
        z = np.arange(zt[0] - 60, zt[-1] + 40, 0.25)
        zone_i = np.searchsorted(zt, z, side="right")  # 0 = cap shale ... 5 = base shale
        # beds: piecewise facies with random thickness
        fac = np.empty(z.size, dtype=int)
        i = 0
        while i < z.size:
            zi = zone_i[i]
            n = int(rng.uniform(4, 36))
            f = rng.choice(5, p=facies_p[ZONES[zi]])
            fac[i:i + n] = f
            i += n
        fac = np.where(np.isin(zone_i, (0, 5)) & (rng.random(z.size) > 0.02), 3, fac)
        tx, ty = float(np.interp(zt[0], tvd, x)), float(np.interp(zt[0], tvd, y))
        trend = float(porosity_trend(tx, ty))
        vsh = np.clip(vsh_f[fac] + _smooth(rng, z.size, 0.97, 0.06), 0, 1)
        phi = np.clip(trend * phi_f[fac] * (1 - 0.6 * vsh) + _smooth(rng, z.size, 0.95, 0.012) - 0.00004 * (z - 2_500), 0.01, 0.34)
        phi = np.where(fac == 3, np.clip(0.04 + _smooth(rng, z.size, 0.9, 0.01), 0.01, 0.1), phi)
        h = OWC - z
        swirr = np.clip(0.08 + 0.35 * vsh + 0.4 * (0.25 - phi), 0.05, 0.9)
        sw = np.where(h > 0, np.clip(swirr + (1 - swirr) * np.exp(-h / 9), 0, 1), 1.0)
        sw = np.where(fac == 3, 1.0, sw)
        gas = (z < GOC) & (fac != 3)
        rho_fl = np.where(gas, 0.25 + 0.75 * sw, 0.78 + 0.25 * sw)
        rhob = phi * rho_fl + (1 - phi - vsh * 0.6) * np.where(fac == 4, 2.71, 2.65) + vsh * 0.6 * 2.58
        rhob = rhob + _smooth(rng, z.size, 0.6, 0.012)
        hi = np.where(gas, 0.35 + 0.65 * sw, 1.0)
        nphi = np.clip(phi * hi + vsh * 0.3 + _smooth(rng, z.size, 0.6, 0.01) - 0.02 * (fac == 0), -0.02, 0.55)
        rw = 0.045
        rt_res = rw / (np.maximum(phi, 0.02) ** 2.0 * np.maximum(sw, 0.05) ** 2.1)
        rt = np.where(fac == 3, 1.6 + vsh * 1.2, rt_res) * np.exp(_smooth(rng, z.size, 0.8, 0.08))
        rt = np.where(fac == 4, rt * 6, rt)
        gr = 22 + 115 * vsh + _smooth(rng, z.size, 0.5, 4.0)
        dt = 55.5 * (1 - phi - vsh) + 189 * phi + 95 * vsh + _smooth(rng, z.size, 0.6, 1.5)
        dt = np.where(gas, dt + 6, dt)
        perm = 10 ** (13.5 * phi - 1.4 + perm_off[fac] + _smooth(rng, z.size, 0.8, 0.25))
        md_s = np.interp(z, tvd, md)
        n = z.size
        L["well"] += [w] * n
        L["zone"] += [ZONES[k] for k in zone_i]
        L["facies"] += [FACIES[k] for k in fac]
        for k, v in (("md", md_s), ("tvdss", z), ("GR", gr), ("RHOB", rhob), ("NPHI", nphi), ("RT", rt), ("DT", dt),
                     ("PHIE", phi), ("SW", sw), ("VSH", vsh), ("PERM", perm), ("BVW", phi * sw)):
            L[k].append(v)
    units = {"md": "m", "tvdss": "m", "GR": "gAPI", "RHOB": "g/cm3", "NPHI": "v/v", "RT": "ohm.m", "DT": "us/ft",
             "PHIE": "v/v", "SW": "v/v", "VSH": "v/v", "PERM": "mD", "BVW": "v/v"}
    out.append(Dataset("logs", "Well logs", [
        cat("well", L["well"], names), *[num(k, np.concatenate(L[k]), units[k]) for k in ("md", "tvdss")],
        cat("zone", L["zone"], ZONES), cat("facies", L["facies"], FACIES),
        *[num(k, np.concatenate(L[k]), units[k]) for k in ("GR", "RHOB", "NPHI", "RT", "DT", "PHIE", "SW", "VSH", "PERM", "BVW")],
    ], "Wireline logs and quick-look petrophysics, 0.25 m (synthetic)."))

    # production ------------------------------------------------------------
    P = {k: [] for k in ("date", "well", "platform", "oil_rate", "gas_rate", "water_rate", "inj_rate", "oil_cum",
                         "gas_cum", "water_cum", "inj_cum", "wct", "gor", "wor", "bhp", "whp", "days_on")}
    header = {}
    nm = MONTHS.size
    days_in = (MONTHS + np.timedelta64(1, "M")).astype("datetime64[D]") - MONTHS.astype("datetime64[D]")
    days_in = days_in.astype(float)
    t_years = np.arange(nm) / 12.0
    for name, plat, wtype, sx, sy, tx, ty in plan:
        zt = zone_tops[name]
        hdr = {"platform": plat, "type": wtype, "sx": sx, "sy": sy, "tx": tx, "ty": ty, "top": zt[0], "zt": zt}
        header[name] = hdr
        if wtype == "Exploration":
            continue
        start = int(rng.integers(0, 30)) if plat == "A" else int(rng.integers(24, 66))
        hdr["start"] = start
        on = np.arange(nm) >= start
        up = np.clip(rng.normal(0.95, 0.05, nm), 0.55, 1.0)
        up[rng.random(nm) < 0.03] = 0.0  # workovers / shut-ins
        days_on = np.where(on, up * days_in, 0.0)
        tt = np.clip(t_years - start / 12.0, 0, None)
        if wtype == "Producer":
            height = OWC - min(zt[0] + 15, OWC - 5)
            qi = float(rng.lognormal(np.log(1_300), 0.35))
            di, b = rng.uniform(0.18, 0.42), rng.uniform(0.3, 0.85)
            plateau = rng.uniform(0.5, 2.0)
            te = np.clip(tt - plateau, 0, None)
            q_pot = qi / (1 + b * di * te) ** (1 / b)
            t_bt = max(0.4, height / 32 * rng.uniform(0.7, 1.3))
            k = rng.uniform(1.2, 3.5) if rng.random() < 0.7 else rng.uniform(5, 10)  # gradual vs step (channel)
            wct = np.where(tt > t_bt, 0.95 / (1 + np.exp(-k * (tt - t_bt - 1.2 / k * 2))), 0.0)
            wct = np.clip(wct + np.where(tt > t_bt, _smooth(rng, nm, 0.7, 0.015), 0), 0, 0.97)
            oil = np.where(on, q_pot * (1 - wct), 0.0)
            water = np.where(on, oil * wct / np.maximum(1 - wct, 0.03), 0.0)
            gas_near = max(0.0, 1 - (zt[0] - GOC + 60) / 120)
            gor = 115 * (1 + gas_near * 2.5 * (1 - np.exp(-tt / 3))) * np.exp(_smooth(rng, nm, 0.8, 0.04))
            gas = oil * gor / 1_000  # kSm3/d
            bhp = np.where(on, 255 - 9 * tt + 4 * np.sin(tt * 1.7) + _smooth(rng, nm, 0.7, 2.0), np.nan)
            whp = np.where(on, np.clip(bhp - 165 - 40 * wct, 12, None), np.nan)
            inj = np.zeros(nm)
        else:
            q_inj = rng.uniform(2_500, 5_500) * (0.6 if wtype == "Gas injector" else 1)
            ramp = np.clip(tt / 0.8, 0, 1)
            inj_eff = rng.choice([1.0, 1.0, 1.6, 0.55])  # some fracture (rate up), some plug (rate down)
            mod = 1 + (inj_eff - 1) * np.clip((tt - 3) / 2, 0, 1)
            inj = np.where(on, q_inj * ramp * mod * np.exp(_smooth(rng, nm, 0.8, 0.05)), 0.0)
            oil = water = gas = np.zeros(nm)
            wct = np.zeros(nm)
            gor = np.full(nm, np.nan)
            whp = np.where(on, 150 + 25 * ramp + _smooth(rng, nm, 0.7, 3.0), np.nan)
            bhp = np.where(on, whp + 240, np.nan)
        dd = days_on
        oil_m = oil * dd / np.maximum(days_in, 1)  # monthly average calendar rate
        water_m = water * dd / np.maximum(days_in, 1)
        gas_m = gas * dd / np.maximum(days_in, 1)
        inj_m = inj * dd / np.maximum(days_in, 1)
        oc = np.cumsum(oil_m * days_in) / 1_000
        gc = np.cumsum(gas_m * days_in) / 1_000
        wc = np.cumsum(water_m * days_in) / 1_000
        ic = np.cumsum(inj_m * days_in) / 1_000
        sl = slice(hdr["start"], nm)
        n = nm - hdr["start"]
        P["date"].append(_ms(MONTHS[sl].astype("datetime64[D]")))
        P["well"] += [name] * n
        P["platform"] += [plat] * n
        for k, v in (("oil_rate", oil_m), ("gas_rate", gas_m), ("water_rate", water_m), ("inj_rate", inj_m),
                     ("oil_cum", oc), ("gas_cum", gc), ("water_cum", wc), ("inj_cum", ic),
                     ("wct", np.where(oil_m + water_m > 0, water_m / np.maximum(oil_m + water_m, 1e-9), np.nan)),
                     ("gor", np.where(oil_m > 0, gas_m * 1_000 / np.maximum(oil_m, 1e-9), np.nan)),
                     ("wor", np.where(oil_m > 0, water_m / np.maximum(oil_m, 1e-9), np.nan)),
                     ("bhp", bhp), ("whp", whp), ("days_on", dd)):
            P[k].append(np.asarray(v, dtype=float)[sl])
        hdr.update(cum_oil=oc[-1], cum_gas=gc[-1], cum_water=wc[-1], cum_inj=ic[-1], ip_oil=float(oil_m.max()),
                   wct_last=float(wct[-1]) if wtype == "Producer" else np.nan, first=MONTHS[hdr["start"]])
    punits = {"oil_rate": "Sm3/d", "gas_rate": "kSm3/d", "water_rate": "m3/d", "inj_rate": "m3/d", "oil_cum": "kSm3",
              "gas_cum": "MSm3", "water_cum": "1000 m3", "inj_cum": "1000 m3", "wct": "v/v", "gor": "Sm3/Sm3", "wor": "m3/Sm3",
              "bhp": "bar", "whp": "bar", "days_on": "d"}
    out.append(Dataset("production", "Monthly production", [
        date("date", np.concatenate(P["date"]).astype("datetime64[ms]")), cat("well", P["well"], names),
        cat("platform", P["platform"], ["A", "B"]),
        *[num(k, np.concatenate(P[k]), punits[k]) for k in punits],
    ], "Monthly allocated rates, cumulatives and pressures, 2015-2024 (synthetic)."))

    # well header -------------------------------------------------------------
    H = {k: [] for k in ("well", "platform", "segment", "type", "status", "x", "y", "surface_x", "surface_y", "kb",
                         "td_md", "spud", "first_prod", "azimuth", "max_incl", "top_res", "net_pay", "phi_avg",
                         "sw_avg", "perm_avg", "cum_oil", "cum_gas", "cum_water", "cum_inj", "ip_oil", "wct_last")}
    logs_ds = out[-2]
    lw = logs_ds.column("well")
    for name, plat, wtype, sx, sy, tx, ty in plan:
        hdr = header[name]
        md, x, y, tvd = traj[name]
        seg = "East" if tx > X0 + 8_100 else ("North" if ty > Y0 + 5_000 else "South")
        start = hdr.get("start")
        spud = MONTHS[start] - np.timedelta64(int(rng.integers(3, 9)), "M") if start is not None else \
            np.datetime64("2011-06") + np.timedelta64(int(rng.integers(0, 36)), "M")
        status = {"Producer": "Producing", "Water injector": "Injecting", "Gas injector": "Injecting",
                  "Exploration": "P&A"}[wtype]
        if wtype == "Producer" and hdr.get("wct_last", 0) > 0.93:
            status = "Shut in"
        dxy = np.sqrt(np.diff(x) ** 2 + np.diff(y) ** 2)
        incl = np.degrees(np.arctan2(dxy, np.diff(tvd)))
        az = (np.degrees(np.arctan2(tx - sx, ty - sy)) + 360) % 360 if tx != sx else np.nan
        H["well"].append(name)
        H["platform"].append(plat)
        H["segment"].append(seg)
        H["type"].append(wtype)
        H["status"].append(status)
        for k, v in (("x", tx), ("y", ty), ("surface_x", sx), ("surface_y", sy), ("kb", 25.0 + rng.uniform(0, 8)),
                     ("td_md", md[-1]), ("azimuth", az), ("max_incl", float(incl.max())), ("top_res", hdr["top"]),
                     ("cum_oil", hdr.get("cum_oil", np.nan)), ("cum_gas", hdr.get("cum_gas", np.nan)),
                     ("cum_water", hdr.get("cum_water", np.nan)), ("cum_inj", hdr.get("cum_inj", np.nan)),
                     ("ip_oil", hdr.get("ip_oil", np.nan) if wtype == "Producer" else np.nan),
                     ("wct_last", hdr.get("wct_last", np.nan))):
            H[k].append(float(v))
        H["spud"].append(spud.astype("datetime64[D]"))
        H["first_prod"].append(hdr["first"].astype("datetime64[D]") if "first" in hdr else np.datetime64("NaT", "D"))
        zt = hdr["zt"]
        oil_col = max(0.0, min(zt[-1], OWC) - max(zt[0], GOC))
        trend = float(porosity_trend(tx, ty))
        H["net_pay"].append(oil_col * 0.78)
        if name in set(lw.labels) and (lw.data == lw.labels.index(name)).any():
            m = (lw.data == lw.labels.index(name))
            ph, s, pk = (logs_ds.column(c).data[m] for c in ("PHIE", "SW", "PERM"))
            res = (logs_ds.column("tvdss").data[m] < OWC) & (ph > 0.12)
            H["phi_avg"].append(float(ph[res].mean()) if res.any() else trend)
            H["sw_avg"].append(float(s[res].mean()) if res.any() else 1.0)
            H["perm_avg"].append(float(np.exp(np.log(pk[res]).mean())) if res.any() else np.nan)
        else:
            H["phi_avg"].append(trend + rng.normal(0, 0.008))
            H["sw_avg"].append(float(np.clip(rng.normal(0.24, 0.04), 0.1, 0.5)))
            H["perm_avg"].append(float(10 ** (13.5 * trend - 1.4 + rng.normal(0, 0.2))))
    hunits = {"x": "m", "y": "m", "surface_x": "m", "surface_y": "m", "kb": "m", "td_md": "m", "azimuth": "deg",
              "max_incl": "deg", "top_res": "m TVDSS", "net_pay": "m", "phi_avg": "v/v", "sw_avg": "v/v",
              "perm_avg": "mD", "cum_oil": "kSm3", "cum_gas": "MSm3", "cum_water": "1000 m3", "cum_inj": "1000 m3",
              "ip_oil": "Sm3/d", "wct_last": "v/v"}
    out.insert(1, Dataset("wells", "Well header", [
        cat("well", H["well"], names), cat("platform", H["platform"], ["A", "B", "Exploration"]),
        cat("segment", H["segment"], ["North", "South", "East"]),
        cat("type", H["type"], WELL_TYPES),
        cat("status", H["status"], ["Producing", "Injecting", "Shut in", "P&A"]),
        *[num(k, H[k], hunits[k], precise=k in ("x", "y", "surface_x", "surface_y")) for k in
          ("x", "y", "surface_x", "surface_y", "kb", "td_md")],
        date("spud", np.array(H["spud"], dtype="datetime64[D]")), date("first_prod", np.array(H["first_prod"], dtype="datetime64[D]")),
        *[num(k, H[k], hunits[k]) for k in ("azimuth", "max_incl", "top_res", "net_pay", "phi_avg", "sw_avg", "perm_avg",
                                            "cum_oil", "cum_gas", "cum_water", "cum_inj", "ip_oil", "wct_last")],
    ], "One row per well: location at top reservoir, type, status, averages and cumulatives (synthetic)."))

    out += _pressure(rng, plan, traj, zone_tops, names)
    out += _uncertainty(rng)
    out += _others(rng, traj, names)
    return out


def _pressure(rng, plan, traj, zone_tops, names) -> list[Dataset]:
    R = {k: [] for k in ("well", "survey", "date", "md", "tvdss", "pressure", "fluid", "quality")}
    p_owc = 268.0
    grads = {"Gas": 0.022, "Oil": 0.072, "Water": 0.101}

    def p_init(z):
        p_goc = p_owc - grads["Oil"] * (OWC - GOC)
        return np.where(z >= OWC, p_owc + grads["Water"] * (z - OWC),
                        np.where(z >= GOC, p_owc - grads["Oil"] * (OWC - z), p_goc - grads["Gas"] * (GOC - z)))

    for name, plat, wtype, *_ in plan:
        if wtype not in ("Exploration",) and name not in ("A-01", "A-05", "B-02", "B-07", "A-13"):
            continue
        md, x, y, tvd = traj[name]
        zt = zone_tops[name]
        later = wtype != "Exploration"
        z = np.sort(rng.uniform(zt[0] + 1, zt[-1] + 40, int(rng.integers(14, 24))))
        p = p_init(z) + rng.normal(0, 0.25, z.size)
        if later:  # depleted, more in the better sands
            zone_i = np.searchsorted(zt, z, side="right")
            dep = np.array([0, 38, 52, 12, 44, 0, 0])[zone_i] * rng.uniform(0.8, 1.2)
            p = p - dep
        q = np.where(rng.random(z.size) < 0.1, "Tight", np.where(rng.random(z.size) < 0.06, "Supercharged", "Good"))
        p = np.where(q == "Supercharged", p + rng.uniform(3, 9, z.size), p)
        n = z.size
        R["well"] += [name] * n
        R["survey"] += ["2019 infill" if later else "Initial"] * n
        R["date"].append(np.full(n, _ms(np.datetime64("2019-05-12" if later else "2012-03-04"))))
        R["md"].append(np.interp(z, tvd, md))
        R["tvdss"].append(z)
        R["pressure"].append(np.where(q == "Tight", np.nan, p))
        R["fluid"] += ["Gas" if v < GOC else "Oil" if v < OWC else "Water" for v in z]
        R["quality"] += list(q)
    pressure = Dataset("pressure", "RFT pressures", [
        cat("well", R["well"], names), cat("survey", R["survey"], ["Initial", "2019 infill"]),
        date("date", np.concatenate(R["date"]).astype("datetime64[ms]")), num("md", np.concatenate(R["md"]), "m"),
        num("tvdss", np.concatenate(R["tvdss"]), "m"), num("pressure", np.concatenate(R["pressure"]), "bar"),
        cat("fluid", R["fluid"], ["Gas", "Oil", "Water"]), cat("quality", R["quality"], ["Good", "Tight", "Supercharged"]),
    ], "Formation pressure points: initial (exploration) and after 4 years of production (synthetic).")

    S = {k: [] for k in ("rocktype", "sw", "krw", "kro", "pc")}
    for rt, swc, sor, krwm, krom, nw, no, pce in (("RT1 channel", 0.12, 0.2, 0.38, 1.0, 2.4, 2.0, 0.08),
                                                  ("RT2 shoreface", 0.18, 0.24, 0.3, 0.92, 3.0, 2.4, 0.15),
                                                  ("RT3 heterolithic", 0.3, 0.3, 0.2, 0.8, 3.6, 3.0, 0.4)):
        sw = np.linspace(swc, 1 - sor, 36)
        swn = (sw - swc) / (1 - swc - sor)
        S["rocktype"] += [rt] * sw.size
        S["sw"].append(sw)
        S["krw"].append(krwm * swn**nw)
        S["kro"].append(krom * (1 - swn) ** no)
        S["pc"].append(np.minimum(pce * np.maximum((sw - swc) / (1 - swc), 0.02) ** (-1 / 1.6), 12))
    scal = Dataset("scal", "SCAL curves", [
        cat("rocktype", S["rocktype"]), num("sw", np.concatenate(S["sw"]), "v/v"), num("krw", np.concatenate(S["krw"])),
        num("kro", np.concatenate(S["kro"])), num("pc", np.concatenate(S["pc"]), "bar"),
    ], "Corey relative permeability and drainage capillary pressure by rock type (synthetic).")
    return [pressure, scal]


def _uncertainty(rng) -> list[Dataset]:
    n = 2_000
    grv = rng.triangular(170, 250, 350, n)
    ntg = np.clip(rng.normal(0.72, 0.05, n), 0.5, 0.92)
    z1, z2 = rng.normal(size=(2, n))
    phi = np.clip(0.235 + 0.014 * z1, 0.18, 0.29)
    sw = np.clip(0.25 + 0.035 * (-0.55 * z1 + np.sqrt(1 - 0.55**2) * z2), 0.12, 0.42)
    bo = rng.uniform(1.18, 1.32, n)
    rf = rng.triangular(0.33, 0.44, 0.58, n)
    stoiip = grv * ntg * phi * (1 - sw) / bo
    vol = Dataset("volumetrics", "STOIIP Monte Carlo", [
        num("realization", np.arange(1, n + 1)), num("grv", grv, "1e6 m3"), num("ntg", ntg, "v/v"), num("phi", phi, "v/v"),
        num("sw", sw, "v/v"), num("bo", bo, "rm3/Sm3"), num("rf", rf, "v/v"), num("stoiip", stoiip, "MSm3"),
        num("reserves", stoiip * rf, "MSm3"),
    ], "2 000 realisations of the in-place volume (synthetic inputs; phi and Sw correlated).")

    p = {"GRV": (grv, 1, "1e6 m3"), "Net/gross": (ntg, 1, ""), "Porosity": (phi, 1, ""), "Water saturation": (sw, -1, ""),
         "Bo": (bo, -1, "")}
    q = {k: (np.percentile(v[0], 10), np.percentile(v[0], 50), np.percentile(v[0], 90)) for k, v in p.items()}

    def stoi(over: dict) -> float:
        vals = {k: over.get(k, q[k][1]) for k in p}
        return vals["GRV"] * vals["Net/gross"] * vals["Porosity"] * (1 - vals["Water saturation"]) / vals["Bo"]

    base = stoi({})
    T = {k: [] for k in ("parameter", "low", "high", "base", "low_input", "high_input")}
    SP = {k: [] for k in ("parameter", "input_pct", "stoiip", "change_pct")}
    for k, (vals, sign, _) in p.items():
        lo, hi = stoi({k: q[k][0]}), stoi({k: q[k][2]})
        T["parameter"].append(k)
        T["low"].append(min(lo, hi))
        T["high"].append(max(lo, hi))
        T["base"].append(base)
        T["low_input"].append(q[k][0] if lo < hi else q[k][2])
        T["high_input"].append(q[k][2] if lo < hi else q[k][0])
        for pct in range(10, 91, 10):
            r = stoi({k: np.percentile(vals, pct)})
            SP["parameter"].append(k)
            SP["input_pct"].append(pct)
            SP["stoiip"].append(r)
            SP["change_pct"].append(100 * (r / base - 1))
    T["parameter"].append("Recovery factor (reserves)")
    T["low"].append(base * np.percentile(rf, 10) / np.percentile(rf, 50))
    T["high"].append(base * np.percentile(rf, 90) / np.percentile(rf, 50))
    T["base"].append(base)
    T["low_input"].append(np.percentile(rf, 10))
    T["high_input"].append(np.percentile(rf, 90))
    sens = Dataset("sensitivity", "STOIIP sensitivities", [
        cat("parameter", T["parameter"], T["parameter"]), num("low", T["low"], "MSm3"), num("high", T["high"], "MSm3"),
        num("base", T["base"], "MSm3"), num("low_input", T["low_input"]), num("high_input", T["high_input"]),
    ], "One-at-a-time P10 / P90 swings around the P50 case (synthetic).")
    spider = Dataset("spider", "STOIIP spider", [
        cat("parameter", SP["parameter"], list(p)), num("input_pct", SP["input_pct"], "%"), num("stoiip", SP["stoiip"], "MSm3"),
        num("change_pct", SP["change_pct"], "%"),
    ], "Response as each input sweeps its P10..P90 (synthetic).")

    months = np.arange("2025-01", "2041-01", dtype="datetime64[M]")
    E = {k: [] for k in ("realization", "date", "oil_rate", "oil_cum")}
    t = np.arange(months.size) / 12.0
    for r in range(1, 61):
        plateau = rng.lognormal(np.log(9_500), 0.18)
        length = rng.uniform(1.0, 4.0)
        d = rng.uniform(0.12, 0.3)
        q = np.where(t < length, plateau, plateau * np.exp(-d * (t - length)))
        q = q * np.exp(_smooth(rng, t.size, 0.85, 0.03))
        E["realization"].append(np.full(t.size, r, dtype=float))
        E["date"].append(_ms(months.astype("datetime64[D]")))
        E["oil_rate"].append(q)
        E["oil_cum"].append(np.cumsum(q * 30.4) / 1e6)
    ens = Dataset("ensemble", "Forecast ensemble", [
        num("realization", np.concatenate(E["realization"])), date("date", np.concatenate(E["date"]).astype("datetime64[ms]")),
        num("oil_rate", np.concatenate(E["oil_rate"]), "Sm3/d"), num("oil_cum", np.concatenate(E["oil_cum"]), "MSm3"),
    ], "Field oil-rate forecasts of 60 history-matched realisations, 2025-2040 (synthetic).")
    return [vol, sens, spider, ens]


def _others(rng, traj, names) -> list[Dataset]:
    out = []
    # fractures from image logs: two conjugate sets plus bedding
    F = {k: [] for k in ("well", "md", "dip_azimuth", "dip", "type")}
    for w in ("EXP-1", "A-03", "B-02", "B-07"):
        md = traj[w][0]
        n = int(rng.integers(60, 110))
        kind = rng.choice(["Open", "Healed", "Bedding"], n, p=[0.35, 0.35, 0.3])
        az = np.where(kind == "Bedding", rng.normal(120, 12, n),
                      np.where(rng.random(n) < 0.6, rng.normal(135, 9, n), rng.normal(45, 11, n)) + rng.choice([0, 180], n))
        dip = np.where(kind == "Bedding", np.abs(rng.normal(7, 2.5, n)), np.clip(rng.normal(72, 8, n), 40, 89))
        F["well"] += [w] * n
        F["md"].append(np.sort(rng.uniform(md[-1] - 260, md[-1] - 40, n)))
        F["dip_azimuth"].append(az % 360)
        F["dip"].append(dip)
        F["type"] += list(kind)
    out.append(Dataset("fractures", "Image-log picks", [
        cat("well", F["well"], names), num("md", np.concatenate(F["md"]), "m"),
        num("dip_azimuth", np.concatenate(F["dip_azimuth"]), "deg"), num("dip", np.concatenate(F["dip"]), "deg"),
        cat("type", F["type"], ["Open", "Healed", "Bedding"]),
    ], "Fracture and bedding picks from borehole images (synthetic)."))

    # gas field material balance
    m = np.arange("2010-01", "2025-01", dtype="datetime64[M]")
    t = np.arange(m.size) / 12.0
    giip, pi = 12.0, 320.0
    rate = np.where(t < 2, 0.12 * t / 2, 0.12) * np.exp(-0.08 * np.clip(t - 5, 0, None))
    gp = np.cumsum(rate)
    gp = gp * (0.85 * giip) / gp[-1] * 0.9

    def z_of(p):
        return 1 - 0.0021 * p + 4.6e-6 * p**2

    p = np.empty(m.size)
    for i, g in enumerate(gp):  # solve p/z = (pi/zi) * (1 - gp/giip) by bisection
        target = pi / z_of(pi) * (1 - g / giip)
        lo, hi = 1.0, pi
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if mid / z_of(mid) < target else (lo, mid)
        p[i] = mid
    p = p + rng.normal(0, 1.2, m.size)
    keep = np.arange(m.size) % 6 == 0  # semi-annual surveys
    zf = z_of(p)
    out.append(Dataset("gasfield", "Gas field pressures", [
        date("date", m[keep].astype("datetime64[D]")), num("gp", gp[keep], "GSm3"), num("pressure", p[keep], "bar"),
        num("z", zf[keep]), num("p_over_z", (p / zf)[keep], "bar"),
    ], "Static reservoir pressure surveys of a separate gas field, GIIP about 12 GSm3 (synthetic)."))

    # geomechanics / drilling window
    z = np.arange(0, 3_300, 10.0)
    hyd = np.full(z.size, 1.03)
    pp = np.where(z < 1_800, 1.03, np.where(z < 2_350, 1.03 + (z - 1_800) / 550 * 0.42, np.where(z < 2_460, 1.45 - (z - 2_350) / 110 * 0.3, 1.13)))
    pp = pp + _smooth(rng, z.size, 0.9, 0.01)
    ob = 1.9 + 0.35 * (1 - np.exp(-z / 1_500))
    fg = pp + 0.62 * (ob - pp)
    mw = np.select([z < 600, z < 1_750, z < 2_430], [1.08, 1.22, 1.58], 1.24)
    out.append(Dataset("geomech", "Drilling window", [
        num("tvdss", z, "m"), num("hydrostatic", hyd, "sg"), num("pore_pressure", pp, "sg"), num("frac_gradient", fg, "sg"),
        num("overburden", ob, "sg"), num("mud_weight", mw, "sg"),
    ], "Pressure gradients for a planned well, as equivalent mud weights (synthetic)."))

    # drilling days vs depth
    D = {k: [] for k in ("well", "day", "md", "phase")}
    for w in ("B-11", "B-12", "B-13", "B-14"):
        md_td = traj[w][0][-1]
        day, depth = 0.0, 0.0
        for phase, end, rop in (("26in", 600, 180), ("17.5in", 1_800, 220), ("12.25in", 2_500, 140), ("8.5in", md_td, 90)):
            end = min(end, md_td)
            while depth < end:
                D["well"].append(w)
                D["day"].append(day)
                D["md"].append(depth)
                D["phase"].append(phase)
                day += 1
                depth = min(end, depth + rop * rng.uniform(0.6, 1.3))
            for _ in range(int(rng.integers(2, 5))):  # casing + cementing flat spot
                D["well"].append(w)
                D["day"].append(day)
                D["md"].append(depth)
                D["phase"].append(phase)
                day += 1
    out.append(Dataset("drilling", "Drilling progress", [
        cat("well", D["well"], names), num("day", D["day"], "d"), num("md", D["md"], "m"),
        cat("phase", D["phase"], ["26in", "17.5in", "12.25in", "8.5in"]),
    ], "Daily measured depth of four infill wells (synthetic)."))

    out.append(Dataset("npv", "NPV bridge", [
        cat("step", ["Oil revenue", "Gas revenue", "Wells capex", "Facilities capex", "Opex", "Tariffs", "Abandonment", "Tax"],
            ["Oil revenue", "Gas revenue", "Wells capex", "Facilities capex", "Opex", "Tariffs", "Abandonment", "Tax"]),
        num("value", [2_410, 385, -640, -520, -715, -95, -125, -310], "MUSD"),
        cat("kind", ["Inflow", "Inflow", "Outflow", "Outflow", "Outflow", "Outflow", "Outflow", "Outflow"], ["Inflow", "Outflow"]),
    ], "Project NPV10 build-up by item (synthetic)."))

    G = {k: [] for k in ("rig", "well", "activity", "start", "end")}
    for rig, wells in (("Rig 1 (jack-up)", ["B-11", "B-12", "A-05", "B-13", "A-02"]), ("Rig 2 (platform)", ["A-18", "A-19", "A-12", "A-20", "A-21"])):
        t0 = np.datetime64("2025-01-06")
        for w in wells:
            for act, dur in (("Drill", rng.uniform(28, 55)), ("Complete", rng.uniform(8, 16)), ("Move", rng.uniform(3, 7))):
                if w in ("A-05", "A-02", "A-12") and act == "Drill":
                    act, dur = "Workover", rng.uniform(10, 20)
                t1 = t0 + np.timedelta64(int(dur), "D")
                G["rig"].append(rig)
                G["well"].append(w)
                G["activity"].append(act)
                G["start"].append(t0)
                G["end"].append(t1)
                t0 = t1
    out.append(Dataset("schedule", "Rig schedule", [
        cat("rig", G["rig"]), cat("well", G["well"]), cat("activity", G["activity"], ["Drill", "Complete", "Workover", "Move"]),
        date("start", np.array(G["start"])), date("end", np.array(G["end"])),
    ], "Two-rig drilling and workover plan, 2025-2026 (synthetic)."))

    n = 160
    fac = rng.choice(["Channel sand", "Shoreface", "Heterolithic"], n, p=[0.4, 0.4, 0.2])
    base = {"Channel sand": (72, 14, 14), "Shoreface": (82, 9, 9), "Heterolithic": (58, 17, 25)}
    q_, f_, l_ = (np.array([base[f][i] for f in fac]) + rng.normal(0, 5, n) for i in range(3))
    q_, f_, l_ = (np.clip(v, 1, None) for v in (q_, f_, l_))
    s = q_ + f_ + l_
    out.append(Dataset("petrography", "Thin-section counts", [
        num("sample", np.arange(1, n + 1)), cat("well", rng.choice(["EXP-1", "A-01", "A-03", "B-02"], n), names),
        cat("facies", fac, FACIES[:3]), num("quartz", 100 * q_ / s, "%"), num("feldspar", 100 * f_ / s, "%"),
        num("lithics", 100 * l_ / s, "%"),
        num("porosity", np.clip(0.06 + 0.0025 * (100 * q_ / s) + rng.normal(0, 0.02, n), 0.02, 0.32), "v/v"),
    ], "Point-count composition of core plugs (synthetic)."))

    # plan vs actual per producer (bullet, dumbbell)
    prod = [w for w in names if w[:2] in ("A-", "B-")][:16]
    ip_plan = rng.uniform(900, 2_600, len(prod)).round(-1)
    ip_act = ip_plan * rng.normal(0.95, 0.22, len(prod))
    eur_plan = ip_plan * rng.uniform(1.6, 2.2, len(prod))
    eur_act = eur_plan * np.clip(ip_act / ip_plan, 0.5, 1.5) ** 0.7 * rng.normal(1.0, 0.06, len(prod))
    out.append(Dataset("plan", "Plan vs actual", [
        cat("well", prod, names), cat("platform", ["Alpha" if w.startswith("A") else "Bravo" for w in prod], ["Alpha", "Bravo"]),
        num("ip_plan", ip_plan, "Sm3/d"), num("ip_actual", ip_act.round(0), "Sm3/d"),
        num("ip_low", (ip_plan * 0.75).round(0), "Sm3/d"), num("ip_high", (ip_plan * 1.2).round(0), "Sm3/d"),
        num("eur_plan", eur_plan.round(0), "kSm3"), num("eur_actual", eur_act.round(0), "kSm3"),
    ], "Initial rate and EUR, sanction plan against the latest estimate, per producer (synthetic)."))

    # project cash flow by year
    yr = np.arange(2025, 2046)
    t = yr - 2025
    capex = np.array([520, 880, 640, 240] + [35.0] * (len(yr) - 5) + [310.0])  # last year: abandonment
    oil = np.where(t < 3, 0.0, 1.0) * 2_900 * np.exp(-0.14 * np.clip(t - 4, 0, None)) * np.clip((t - 2) / 2, 0, 1)
    revenue = oil * 0.42
    opex = np.where(t < 3, 0.0, 95 + 0.12 * revenue)
    tax = np.clip(revenue - opex - 0.35 * capex, 0, None) * 0.35
    cf = revenue - opex - capex - tax
    out.append(Dataset("cashflow", "Project cash flow", [
        num("year", yr), num("revenue", revenue.round(1), "MUSD"), num("capex", capex, "MUSD"), num("opex", opex.round(1), "MUSD"),
        num("tax", tax.round(1), "MUSD"), num("cashflow", cf.round(1), "MUSD"),
    ], "Undiscounted yearly cash flow of the development, sanction to abandonment (synthetic)."))
    return out


def write_all(folder: str | Path) -> list[str]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ids = []
    for ds in build():
        ds.write(folder / ds.id)
        ids.append(ds.id)
    return ids
