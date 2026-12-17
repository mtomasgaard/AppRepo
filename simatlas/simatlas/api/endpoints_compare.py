"""Compare runs (KPIs, misfit) and regions (in place over time, recovery)."""

from __future__ import annotations

import numpy as np

from ..analysis import regions as rg
from ..analysis import summary as sm
from ..encoding import nd
from ..store import StoreError
from .core import ApiError, endpoint


@endpoint(cache=True)
def run_kpis(api, runs: list[str] | None = None):
    """Per run: end-of-run field figures, recovery factor, plateau length and mean well misfit."""
    p = api.require_project()
    ids = runs or list(p.runs)
    out = []
    for rid in ids:
        try:
            r = p.run(rid)
        except StoreError as exc:
            raise ApiError(str(exc)) from None
        k = rg.kpis(r)
        try:
            m = sm.misfit(r, ["WOPR", "WWPR", "WGPR", "WBHP", "WWIR"])
            nr = np.asarray(m["nrms"], dtype=np.float64)
            k["misfit"] = float(np.nanmean(nr[nr >= 0])) if nr.size and np.any(nr >= 0) else None
        except Exception:  # noqa: BLE001 - a run without history has no misfit
            k["misfit"] = None
        out.append({"id": rid, "name": r.name, "kpis": k})
    units = p.run(ids[0]).units if ids else {}
    return {"runs": out, "units": {n: units.get(n, "") for n in rg.KPI_VECTORS}}


@endpoint(cache=True)
def region_inplace(api, region: str = "FIPNUM", runs: list[str] | None = None, phase: str = "oil"):
    """In place per region over time for each run: ``ids``, ``labels``, per run ``t`` and ``v`` (nreg x nt)."""
    p = api.require_project()
    if region not in p.static_names():
        raise ApiError(f"no region property {region}")
    if phase not in rg.PHASES:
        raise ApiError(f"phase is one of {', '.join(rg.PHASES)}")
    ids = runs or [next(iter(p.runs))]
    labels = dict((p.manifest.get("regions") or {}).get(region, {}))
    if region == "ZONE" and not labels:
        labels = {str(i + 1): z["name"] for i, z in enumerate(p.manifest.get("zones") or [])}
    out = {}
    first = None
    for rid in ids:
        try:
            res = rg.inplace(p, p.run(rid), region, phase)
        except (StoreError, ValueError) as exc:
            raise ApiError(str(exc)) from None
        first = first or res
        out[rid] = {"t": nd(res["t"], "f8"), "v": nd(res["v"], "f8"), "source": res["source"]}
    reg_ids = [int(i) for i in first["ids"]] if first else []
    # pore volume per region (for a sense of size)
    return {"region": region, "ids": reg_ids, "labels": [labels.get(str(i), f"{region} {i}") for i in reg_ids],
            "unit": first["unit"] if first else "", "runs": out, "phase": phase,
            "regionProps": rg.region_property(p)}
