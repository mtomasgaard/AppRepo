"""Decline curves (Arps): fit q(t) = qi / (1 + b Di t)^(1/b) (b = 0: exponential) on a window of a
rate vector, forecast to a horizon or an economic limit, estimate ultimate recovery.

The fit is in log rate: a grid over b and Di with the best qi in closed form, then a finer grid
around the best Di. Robust (no starting guess, no divergence) and fast for a few thousand points.
"""

from __future__ import annotations

import numpy as np

DAY_MS = 86400e3


def arps(t: np.ndarray, qi: float, di: float, b: float) -> np.ndarray:
    """Rate at times ``t`` (days from the start of the decline); ``di`` per day."""
    t = np.asarray(t, dtype=np.float64)
    if b < 1e-6:
        return qi * np.exp(-di * t)
    return qi / np.power(1.0 + b * di * t, 1.0 / b)


def _logterm(t: np.ndarray, di: np.ndarray, b: float) -> np.ndarray:
    """ln(q / qi) for each Di (rows) and time (columns)."""
    if b < 1e-6:
        return -di[:, None] * t[None, :]
    return -np.log1p(b * di[:, None] * t[None, :]) / b


def fit(t_days: np.ndarray, q: np.ndarray, b: float | None = None) -> dict | None:
    """Best (qi, di, b) for rates ``q`` at ``t_days`` (from the window start). ``b`` fixed when given."""
    ok = np.isfinite(q) & (q > 0)
    t = np.asarray(t_days, dtype=np.float64)[ok]
    y = np.log(np.asarray(q, dtype=np.float64)[ok])
    if t.size < 3 or np.ptp(t) <= 0:
        return None
    span = float(np.ptp(t))
    bs = [float(b)] if b is not None else list(np.round(np.arange(0.0, 1.501, 0.05), 3))
    best = None
    for pass_ in range(2):
        if pass_ == 0:
            dis = np.geomspace(1e-3 / span, 50.0 / span, 90)
        else:
            d0 = best[1]
            dis = np.geomspace(d0 / 1.25, d0 * 1.25, 41)
            bs = [best[2]] if b is not None else sorted({max(0.0, min(1.5, best[2] + d)) for d in (-0.04, -0.02, 0, 0.02, 0.04)})
        for bb in bs:
            lt = _logterm(t, dis, bb)  # (nd, n)
            lnqi = (y[None, :] - lt).mean(1)
            res = ((y[None, :] - lt - lnqi[:, None]) ** 2).mean(1)
            k = int(np.argmin(res))
            if best is None or res[k] < best[3]:
                best = (float(np.exp(lnqi[k])), float(dis[k]), float(bb), float(res[k]))
    qi, di, bb, mse = best
    return {"qi": qi, "di": di, "b": bb, "rmsLog": float(np.sqrt(mse)), "n": int(t.size)}


def forecast(params: dict, t_start_ms: float, t_end_ms: float, cum_end: float, horizon_years: float,
             q_limit: float | None) -> dict:
    """Forecast from the end of the data (``t_end_ms``, cumulative ``cum_end``) for ``horizon_years``
    or until the rate drops below ``q_limit``; monthly points."""
    days0 = (t_end_ms - t_start_ms) / DAY_MS
    n = max(2, int(horizon_years * 12) + 1)
    dd = np.linspace(0.0, horizon_years * 365.25, n)
    q = arps(days0 + dd, params["qi"], params["di"], params["b"])
    if q_limit:
        below = np.nonzero(q < q_limit)[0]
        if below.size:
            n = max(2, int(below[0]) + 1)
            dd, q = dd[:n], q[:n]
    cum = cum_end + np.concatenate([[0.0], np.cumsum(0.5 * (q[1:] + q[:-1]) * np.diff(dd))])
    return {"t": t_end_ms + dd * DAY_MS, "q": q, "cum": cum, "eur": float(cum[-1]), "remaining": float(cum[-1] - cum_end)}


def default_window(t_ms: np.ndarray, q: np.ndarray, hist_end_ms: float | None = None) -> tuple[float, float]:
    """From the later of the rate peak and four years before the end, to the end (of history when given)."""
    end = hist_end_ms if hist_end_ms else float(t_ms[-1])
    m = t_ms <= end
    if not m.any():
        return float(t_ms[0]), float(t_ms[-1])
    peak = float(t_ms[m][int(np.nanargmax(np.where(np.isfinite(q[m]), q[m], -np.inf)))])
    start = max(peak, end - 4 * 365.25 * DAY_MS)
    if end - start < 0.5 * 365.25 * DAY_MS:
        start = max(float(t_ms[0]), end - 365.25 * DAY_MS)
    return start, end
