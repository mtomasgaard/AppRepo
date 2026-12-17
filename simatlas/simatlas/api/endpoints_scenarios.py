"""Quick scenarios: decline-curve forecasts (and, in endpoints below, injection what-ifs)."""

from __future__ import annotations

import numpy as np

from ..analysis import dca as dc
from ..analysis import summary as sm
from ..encoding import nd
from ..store import StoreError
from .core import ApiError, endpoint


def _cum_name(rate: str) -> str | None:
    kw, ent = sm.split(rate)
    if kw.endswith("R") and len(kw) >= 4:
        c = kw[:-1] + "T"
        return f"{c}:{ent}" if ent else c
    return None


@endpoint(cache=True)
def dca(api, run: str, vector: str = "FOPR", start: float | None = None, end: float | None = None,
        b: float | None = None, horizonYears: float = 10.0, qLimit: float | None = None, useHistory: bool = False):
    """Arps fit of a rate vector over [start, end] (epoch ms; default: from the peak or four years
    before the end), and a forecast from ``end``. ``useHistory`` fits the history vector instead."""
    p = api.require_project()
    try:
        r = p.run(run)
    except StoreError as exc:
        raise ApiError(str(exc)) from None
    name = vector
    if useHistory:
        h = sm.history_name(vector)
        if h and r.has_vector(h):
            name = h
    if not r.has_vector(name):
        raise ApiError(f"{run} has no {name}")
    t = sm.epoch_ms(r)
    q = r.vector(name).astype(np.float64)
    hist_end = None
    if useHistory:
        e = sm.history_end_index(r)
        hist_end = float(t[e - 1]) if e else None
    w0, w1 = dc.default_window(t, q, hist_end)
    t0 = float(start) if start is not None else w0
    t1 = float(end) if end is not None else w1
    if t1 <= t0:
        raise ApiError("the fit window is empty")
    m = (t >= t0) & (t <= t1)
    par = dc.fit((t[m] - t0) / dc.DAY_MS, q[m], b)
    if par is None:
        raise ApiError("not enough positive rates in the fit window")
    cum_name = _cum_name(vector)
    if cum_name and r.has_vector(cum_name):
        cum = r.vector(cum_name).astype(np.float64)
        cum_end = float(np.interp(t1, t, cum))
    else:
        cum_end = float(np.trapezoid(q[t <= t1], t[t <= t1]) / dc.DAY_MS) if hasattr(np, "trapezoid") else \
            float(np.trapz(q[t <= t1], t[t <= t1]) / dc.DAY_MS)
    fc = dc.forecast(par, t0, t1, cum_end, horizonYears, qLimit)
    tf = t[m]
    return {
        "run": run, "vector": name, "unit": r.units.get(vector, ""), "cumUnit": r.units.get(cum_name or "", ""),
        "window": [t0, t1], "params": {**par, "diYear": par["di"] * 365.25},
        "fit": {"t": nd(tf, "f8"), "q": nd(dc.arps((tf - t0) / dc.DAY_MS, par["qi"], par["di"], par["b"]), "f4")},
        "forecast": {"t": nd(fc["t"], "f8"), "q": nd(fc["q"], "f4"), "cum": nd(fc["cum"], "f8")},
        "cumAtEnd": cum_end, "eur": fc["eur"], "remaining": fc["remaining"],
    }


# ---- injection what-if (CRM) ------------------------------------------------------------------

def _crm(api, run, end):
    from ..analysis import crm

    p = api.require_project()
    try:
        r = p.run(run)
    except StoreError as exc:
        raise ApiError(str(exc)) from None
    key = ("crm", str(api.require_project().path), api.generation, run, end)
    hit = _CRM.get(key)
    if hit is None:
        d = crm.data(p, r)
        hit = (d, crm.fit(d, end))
        _CRM.clear() if len(_CRM) > 8 else None
        _CRM[key] = hit
    return p, hit


_CRM: dict = {}


@endpoint(cache=True)
def crm_fit(api, run: str, end: float | None = None):
    """CRM connectivities f (injectors x producers), time constants tau (days) and R2 per producer,
    fitted on the run's rates up to ``end`` (epoch ms; default: the whole run)."""
    from .endpoints_map import origin_of

    p, (d, m) = _crm(api, run, end)
    o = np.array(origin_of(p))
    return {"injectors": d["inj"], "producers": d["prod"], "injXY": nd(d["injXY"] - o, "f4"),
            "prodXY": nd(d["prodXY"] - o, "f4"), "f": nd(m["f"], "f4"),
            "tau": [None if not np.isfinite(x) else float(x) for x in m["tau"]],
            "r2": [None if not np.isfinite(x) else float(x) for x in m["r2"]],
            "endMs": float(d["t"][m["n"] - 1]) if m["n"] else None}


@endpoint(cache=True)
def crm_forecast(api, run: str, multipliers: dict | None = None, horizonYears: float = 5.0, end: float | None = None):
    """Field liquid and oil forecast with injection held at its recent average (base) and scaled per
    injector (scenario); the change in cumulative oil per producer."""
    from ..analysis import crm

    _, (d, m) = _crm(api, run, end)
    fc = crm.forecast(d, m, multipliers or {}, horizonYears)
    return {"t": nd(fc["t"], "f8"),
            "base": {"liquid": nd(fc["base"]["liquid"], "f4"), "oil": nd(fc["base"]["oil"], "f4"), "cumOil": fc["base"]["cumOil"]},
            "scenario": {"liquid": nd(fc["scenario"]["liquid"], "f4"), "oil": nd(fc["scenario"]["oil"], "f4"),
                         "cumOil": fc["scenario"]["cumOil"]},
            "dOil": [float(x) for x in fc["dOilPerProducer"]], "producers": d["prod"], "injectors": d["inj"],
            "baseInjection": [float(x) for x in fc["baseInjection"]]}
