"""Capacitance-resistance model (CRM-P): producers' liquid rates from injection.

    q_j(t) = q_j(t-1) * a + (1 - a) * sum_i f_ij * I_i(t),   a = exp(-dt / tau_j)

(bottom-hole pressure changes ignored). For each producer, a grid over the time constant tau_j and,
for each tau, non-negative least squares for the connectivities f_ij of its nearest injectors.
Forecasts hold injection at its recent average (times a multiplier per injector) and split liquid
into oil with a water-oil ratio extrapolated against cumulative liquid.
"""

from __future__ import annotations

import numpy as np

from ..store import Project, Run
from .summary import epoch_ms
from .wells import well_table

DAY_MS = 86400e3
NEAREST = 8


def nnls(A: np.ndarray, b: np.ndarray, iters: int = 200) -> np.ndarray:
    """Lawson-Hanson non-negative least squares (small problems)."""
    m, n = A.shape
    x = np.zeros(n)
    P = np.zeros(n, bool)
    w = A.T @ (b - A @ x)
    it = 0
    while (~P).any() and w[~P].max() > 1e-10 and it < iters:
        it += 1
        j = int(np.argmax(np.where(P, -np.inf, w)))
        P[j] = True
        while True:
            z = np.zeros(n)
            z[P] = np.linalg.lstsq(A[:, P], b, rcond=None)[0]
            if (z[P] > 0).all():
                break
            neg = P & (z <= 0)
            alpha = np.min(x[neg] / np.maximum(x[neg] - z[neg], 1e-30))
            x = x + alpha * (z - x)
            P &= x > 1e-12
            if not P.any():
                break
        x = z
        w = A.T @ (b - A @ x)
    return np.maximum(x, 0)


def simulate(q0: float, I: np.ndarray, f: np.ndarray, tau: float, dt: np.ndarray) -> np.ndarray:
    """Recursive liquid rate from q0 with injection I (ni, n) and steps dt (n,) days."""
    n = I.shape[1]
    out = np.empty(n)
    q = q0
    drive = f @ I
    a = np.exp(-dt / max(tau, 1e-6))
    for t in range(n):
        q = q * a[t] + (1 - a[t]) * drive[t]
        out[t] = q
    return out


def _series(run: Run, names: list[str], kws: list[str]) -> np.ndarray:
    out = np.zeros((len(names), run.summary.num_rows if run.summary is not None else 0))
    for i, n in enumerate(names):
        for kw in kws:
            v = f"{kw}:{n}"
            if run.has_vector(v):
                out[i] += np.nan_to_num(run.vector(v).astype(np.float64))
    return out


def data(project: Project, run: Run) -> dict:
    """Injectors (water), producers, their heads (world xy), injection and liquid rates, times."""
    wt = well_table(project, run)
    inj = [w for w in wt if w["type"] == "winj"]
    prod = [w for w in wt if w["type"] == "prod"]
    t = epoch_ms(run)
    return {
        "t": t,
        "inj": [w["name"] for w in inj],
        "prod": [w["name"] for w in prod],
        "injXY": np.array([w["head"][:2] for w in inj]).reshape(-1, 2),
        "prodXY": np.array([w["head"][:2] for w in prod]).reshape(-1, 2),
        "I": _series(run, [w["name"] for w in inj], ["WWIR"]),
        "Q": _series(run, [w["name"] for w in prod], ["WOPR", "WWPR"]),
        "O": _series(run, [w["name"] for w in prod], ["WOPR"]),
        "W": _series(run, [w["name"] for w in prod], ["WWPR"]),
    }


def fit(d: dict, end_ms: float | None = None) -> dict:
    t = d["t"]
    n = t.size if end_ms is None else int(np.searchsorted(t, end_ms, side="right"))
    ni, npr = len(d["inj"]), len(d["prod"])
    f = np.zeros((ni, npr))
    tau = np.full(npr, np.nan)
    r2 = np.full(npr, np.nan)
    if n < 6 or ni == 0 or npr == 0:
        return {"f": f, "tau": tau, "r2": r2, "n": n}
    dt = np.diff(t[:n]) / DAY_MS
    taus = np.geomspace(3.0, 3000.0, 36)
    for j in range(npr):
        q = d["Q"][j, :n]
        on = np.nonzero(q > 0)[0]
        if on.size < 6:
            continue
        s0 = int(on[0])
        dist = np.hypot(*(d["injXY"] - d["prodXY"][j]).T)
        cand = np.argsort(dist)[: min(NEAREST, ni)]
        I = d["I"][cand, :n]
        best = None
        for tv in taus:
            a = np.exp(-dt[s0:] / tv)
            y = q[s0 + 1:] - a * q[s0:-1]
            X = ((1 - a)[:, None] * I[:, s0 + 1:].T)
            if not np.any(X):
                continue
            fj = nnls(X, y)
            res = float(((X @ fj - y) ** 2).sum())
            if best is None or res < best[0]:
                best = (res, tv, fj)
        if best is None:
            continue
        _, tv, fj = best
        f[cand, j] = fj
        tau[j] = tv
        sim = simulate(q[s0], I[:, s0 + 1:], fj, tv, dt[s0:])
        ss = float(((q[s0 + 1:] - q[s0 + 1:].mean()) ** 2).sum())
        r2[j] = 1 - float(((sim - q[s0 + 1:]) ** 2).sum()) / ss if ss > 0 else np.nan
    return {"f": f, "tau": tau, "r2": r2, "n": n}


def _oil_fraction(d: dict, j: int, n: int):
    """A function cum-liquid -> oil fraction from ln(WOR) linear in cumulative liquid (recent third)."""
    o, w = d["O"][j, :n], d["W"][j, :n]
    t = d["t"][:n]
    dtd = np.diff(t, prepend=t[0]) / DAY_MS
    cum = np.cumsum((o + w) * dtd)
    k0 = int(n * 2 / 3)
    ok = (o[k0:] > 0) & (w[k0:] > 0)
    last_fo = o[n - 1] / (o[n - 1] + w[n - 1]) if (o[n - 1] + w[n - 1]) > 0 else 0.0
    if ok.sum() >= 4:
        x = cum[k0:][ok]
        y = np.log(w[k0:][ok] / o[k0:][ok])
        A = np.column_stack([np.ones_like(x), x])
        c, *_ = np.linalg.lstsq(A, y, rcond=None)
        slope = max(float(c[1]), 0.0)
        y_end = float(np.log(max(w[n - 1], 1e-9) / max(o[n - 1], 1e-9))) if o[n - 1] > 0 and w[n - 1] > 0 else float(c[0] + c[1] * cum[-1])

        def fo(cl):
            return 1.0 / (1.0 + np.exp(y_end + slope * (cl - cum[-1])))
    else:
        def fo(cl):
            return np.full_like(np.asarray(cl, dtype=np.float64), last_fo)
    return fo, float(cum[-1])


def forecast(d: dict, model: dict, multipliers: dict[str, float] | None, horizon_years: float) -> dict:
    """Field liquid and oil for the base (injection held) and the scenario (multipliers)."""
    n = model["n"]
    t_end = d["t"][n - 1]
    nf = max(2, int(horizon_years * 12))
    dt = np.full(nf, 365.25 / 12)
    tf = t_end + np.cumsum(dt) * DAY_MS
    recent = d["t"][:n] >= t_end - 182.6 * DAY_MS
    base_inj = d["I"][:, :n][:, recent].mean(1) if recent.any() else d["I"][:, n - 1]
    mult = np.array([float((multipliers or {}).get(name, 1.0)) for name in d["inj"]])
    out = {}
    per = {}
    nprod = len(d["prod"])
    for case, m in (("base", np.ones_like(mult)), ("scenario", mult)):
        I = np.repeat((base_inj * m)[:, None], nf, axis=1)
        liq = np.zeros(nf)
        oil = np.zeros(nf)
        cum_j = np.zeros(nprod)
        for j in range(nprod):
            if not np.isfinite(model["tau"][j]):
                continue
            qj = simulate(d["Q"][j, n - 1], I, model["f"][:, j], model["tau"][j], dt)
            fo, cl0 = _oil_fraction(d, j, n)
            oj = qj * fo(cl0 + np.cumsum(qj * dt))
            liq += qj
            oil += oj
            cum_j[j] = float((oj * dt).sum())
        per[case] = cum_j
        out[case] = {"liquid": liq, "oil": oil, "cumOil": float((oil * dt).sum())}
    return {"t": tf, "base": out["base"], "scenario": out["scenario"], "dOilPerProducer": per["scenario"] - per["base"],
            "baseInjection": base_inj}
