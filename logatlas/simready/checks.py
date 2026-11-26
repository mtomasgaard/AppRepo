"""Simulation-readiness checklist for a chosen property set.

The property set is a mapping from simulator roles to grid property names::

    {"PORO": "PHIT", "PERMX": "KLOGH", "PERMY": None, "PERMZ": "PERMZ", "NTG": 1.0,
     "SWATINIT": "SW_SHF", "SWL": None, "ACTNUM": None,
     "SATNUM": None, "EQLNUM": None, "FIPNUM": None}

``PERMY`` left out means "same as PERMX"; ``NTG`` may be a property, a
constant or absent (porosity and permeability are then net values).

Each check returns ``{id, label, status, n, fraction, value, detail}`` with
``status`` one of ``pass``, ``info``, ``warn``, ``fail``:

* **fail** - a simulator would reject the data or silently run something
  other than intended (undefined values, values outside physical range,
  region numbers missing);
* **warn** - legal but usually a mistake or a known source of trouble
  (porosity without permeability, hydrocarbon below the free-water level,
  isolated cells);
* **info** - numbers worth reading before hand-over (pore volume, ranges).

"Cells" always means active cells; when an ``ACTNUM`` mask property is part
of the set, the cells it switches off are excluded as the simulator would.
Thresholds are parameters with the defaults listed in :data:`DEFAULTS`
(docs/simulation-ready.md explains each).
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import ndimage

from ..grid.model import GridError, GridModel
from ..saturation.contacts import ContactModel
from .geometry import bulk_volumes, fraction_above
from .simulator import SWATINIT_MODES, compare_by_region, simulator_volumes, sw_provenance, swatinit_for_export, table_swl

ROLES = ("PORO", "PERMX", "PERMY", "PERMZ", "NTG", "SWATINIT", "SWL", "ACTNUM", "SATNUM", "EQLNUM", "FIPNUM")
REGION_ROLES = ("SATNUM", "EQLNUM", "FIPNUM")

DEFAULTS = {
    "porosityMax": 0.5,  # fraction; above this a porosity is almost certainly a unit or modelling error
    "permeabilityMax": 1.0e5,  # mD
    "kvkhMax": 1.0,  # PERMZ / PERMX above this is flagged
    "minPoreVolume": 1.0,  # m3: cells below this would be removed by a typical MINPV
    "poroPermOutlierDecades": 3.0,  # |log10 K - trend| beyond this is an outlier
    "poroPermOutlierFraction": 0.01,  # share of outliers above which the poro-perm check warns
    "swTolerance": 1.0e-4,  # saturations this close to a bound count as on it
    "hcBelowFwlFailShare": 0.001,  # hydrocarbon pore volume the simulator would drop, as a share of the total, that fails
    "simulatorHcpvWarnShare": 0.001,  # |simulator-equivalent HCPV / tool HCPV - 1| above which the check warns
    "isolatedWarnFraction": 0.001,  # isolated-cell share of active cells above which the check warns
}


def _item(id_: str, label: str, status: str, n: int | None = None, total: int | None = None,
          value: Any = None, detail: str = "") -> dict:
    return {
        "id": id_, "label": label, "status": status, "n": None if n is None else int(n),
        "fraction": float(n) / total if n is not None and total else None, "value": value, "detail": detail,
    }


def normalise_roles(grid: GridModel, properties: dict | None) -> dict[str, Any]:
    """Validate the role mapping; unknown roles and unknown property names are user errors."""
    properties = dict(properties or {})
    unknown = [r for r in properties if r not in ROLES]
    if unknown:
        raise GridError(f"Unknown role(s) {', '.join(unknown)}; use {', '.join(ROLES)}.")
    out: dict[str, Any] = {}
    for role in ROLES:
        v = properties.get(role)
        if v is None or v == "":
            out[role] = None
        elif role == "NTG" and not isinstance(v, str):
            out[role] = float(v)
        else:
            grid.prop(str(v))  # raises a readable error when missing
            out[role] = str(v)
    return out


def _values(grid: GridModel, name: str | None) -> np.ndarray | None:
    return None if name is None else grid.prop(name).values


def isolated_cells(active: np.ndarray) -> tuple[np.ndarray, np.ndarray, int]:
    """Cells without any active face neighbour, and the connected bodies of active cells.

    Neighbours are the six logical neighbours (I+-1, J+-1, K+-1). Connections
    across faults between cells that are not index neighbours (NNCs) are not
    considered, so a cell juxtaposed only across a fault throw counts as
    isolated here although a simulator may connect it.
    Returns ``(isolated mask, body label per cell, number of bodies)``.
    """
    a = active
    nb = np.zeros(a.shape, dtype=np.int8)
    nb[1:, :, :] += a[:-1, :, :]
    nb[:-1, :, :] += a[1:, :, :]
    nb[:, 1:, :] += a[:, :-1, :]
    nb[:, :-1, :] += a[:, 1:, :]
    nb[:, :, 1:] += a[:, :, :-1]
    nb[:, :, :-1] += a[:, :, 1:]
    labels, n = ndimage.label(a)
    return a & (nb == 0), labels, int(n)


def run_checks(grid: GridModel, contacts: ContactModel | None, properties: dict | None,
               thresholds: dict | None = None, saturation_model=None, swatinit_mode: str = "conserve",
               sw_kind: str = "auto") -> dict:
    """Run the checklist. Returns ``{properties, thresholds, items, summary, counts}``.

    ``swatinit_mode`` is how the export will write SWATINIT (see simready/simulator.py); the
    simulator-equivalent checks look at that array, the others at the assigned property.
    ``saturation_model`` (the saved one) is used to find the connate saturation of the exported
    J tables and to tell whether a saturation-height Sw is stale.
    """
    if swatinit_mode not in SWATINIT_MODES:
        raise GridError(f"swatinitMode must be one of {', '.join(SWATINIT_MODES)}.")
    roles = normalise_roles(grid, properties)
    th = {**DEFAULTS, **{k: float(v) for k, v in (thresholds or {}).items() if k in DEFAULTS and v is not None}}
    items: list[dict] = []
    act = grid.active.copy()
    n_grid_active = int(act.sum())
    actnum = _values(grid, roles["ACTNUM"])
    if actnum is not None:
        off = act & ~(np.isfinite(actnum) & (actnum != 0))
        act &= ~off
        items.append(_item("actnum", "Cells switched off by the ACTNUM mask", "info", int(off.sum()), n_grid_active,
                           detail=f"{int(act.sum())} of {n_grid_active} grid-active cells remain."))
    n_act = int(act.sum())
    if n_act == 0:
        items.append(_item("active", "Active cells", "fail", 0, 0, detail="No active cells."))
        return _finish(roles, th, items, n_act)

    phi = _values(grid, roles["PORO"])
    kx = _values(grid, roles["PERMX"])
    ky = _values(grid, roles["PERMY"])
    kz = _values(grid, roles["PERMZ"])
    ntg = roles["NTG"]
    net = _values(grid, ntg) if isinstance(ntg, str) else None
    sw = _values(grid, roles["SWATINIT"])
    swl = _values(grid, roles["SWL"])

    # ---- presence
    for role, need in (("PORO", "fail"), ("PERMX", "fail"), ("PERMZ", "warn"), ("SWATINIT", "info")):
        if roles[role] is None:
            hint = {"PORO": "porosity is required.", "PERMX": "horizontal permeability is required.",
                    "PERMZ": "no vertical permeability: derive it from Kv/Kh (simready_derive 'kvkh').",
                    "SWATINIT": "no initial water saturation: the simulator will equilibrate from its own "
                                "capillary-pressure curves (EQUIL) instead of honouring the modelled Sw."}[role]
            items.append(_item(f"missing-{role}", f"{role} assigned", need, detail=hint))
    if roles["PERMY"] is None and roles["PERMX"] is not None:
        items.append(_item("permy", "PERMY", "info", detail="Not assigned: PERMY is exported as a copy of PERMX."))
    if ntg is None:
        items.append(_item("ntg", "NTG", "info", detail="Not assigned: N/G = 1 (porosity and permeability are net values)."))

    # ---- undefined values
    for role in ROLES:
        v = _values(grid, roles[role]) if isinstance(roles[role], str) else None
        if v is None or role == "ACTNUM":
            continue
        bad = act & ~np.isfinite(v)
        items.append(_item(f"undefined-{role}", f"{role} ({roles[role]}) defined in every active cell",
                           "fail" if bad.any() else "pass", int(bad.sum()), n_act))

    # ---- porosity
    if phi is not None:
        p = phi[act]
        ok = np.isfinite(p)
        neg, high, zero = (p < 0) & ok, (p > th["porosityMax"]) & ok, (p == 0) & ok
        items.append(_item("poro-range", f"Porosity within 0 - {th['porosityMax']:g}", "fail" if (neg | high).any() else "pass",
                           int((neg | high).sum()), n_act,
                           value={"min": float(p[ok].min()) if ok.any() else None, "max": float(p[ok].max()) if ok.any() else None},
                           detail=f"{int(neg.sum())} negative, {int(high.sum())} above {th['porosityMax']:g}."))
        items.append(_item("poro-zero", "Active cells with zero porosity", "warn" if zero.any() else "pass", int(zero.sum()), n_act,
                           detail="Zero-porosity active cells carry no fluid but cost run time; deactivate them "
                                  "(ACTNUM mask or MINPV)." if zero.any() else ""))

    # ---- permeability
    for role, k in (("PERMX", kx), ("PERMY", ky), ("PERMZ", kz)):
        if k is None:
            continue
        v = k[act]
        ok = np.isfinite(v)
        neg, high = (v < 0) & ok, (v > th["permeabilityMax"]) & ok
        items.append(_item(f"{role.lower()}-range", f"{role} within 0 - {th['permeabilityMax']:g} mD",
                           "fail" if neg.any() else ("warn" if high.any() else "pass"), int((neg | high).sum()), n_act,
                           value={"min": float(v[ok].min()) if ok.any() else None, "max": float(v[ok].max()) if ok.any() else None},
                           detail=f"{int(neg.sum())} negative, {int(high.sum())} above {th['permeabilityMax']:g} mD."))
    if phi is not None and kx is not None:
        p, k = phi[act], kx[act]
        ok = np.isfinite(p) & np.isfinite(k)
        k_no_phi = ok & (p <= 0) & (k > 0)
        phi_no_k = ok & (p > 0) & (k <= 0)
        items.append(_item("perm-without-poro", "No permeability where porosity is zero", "warn" if k_no_phi.any() else "pass",
                           int(k_no_phi.sum()), n_act, detail="Cells with PERMX > 0 and PORO = 0."))
        items.append(_item("poro-without-perm", "No porosity without permeability", "warn" if phi_no_k.any() else "pass",
                           int(phi_no_k.sum()), n_act,
                           detail="Cells with PORO > 0 and PERMX = 0 hold fluid that can never move."))
        both = ok & (p > 0) & (k > 0)
        if both.sum() > 10 and p[both].std() > 0:
            lk = np.log10(k[both])
            slope, icept = np.polyfit(p[both], lk, 1)
            resid = lk - (slope * p[both] + icept)
            out = np.abs(resid) > th["poroPermOutlierDecades"]
            r = float(np.corrcoef(p[both], lk)[0, 1])
            many = out.sum() > th["poroPermOutlierFraction"] * both.sum()
            status = "warn" if many or slope <= 0 else ("info" if out.any() else "pass")
            items.append(_item("poro-perm", "Porosity-permeability consistency", status,
                               int(out.sum()), n_act, value={"r": r, "slope": float(slope), "intercept": float(icept)},
                               detail=f"log10 K = {icept:.2f} + {slope:.1f} * porosity (r = {r:.2f}); "
                                      f"{int(out.sum())} cells more than {th['poroPermOutlierDecades']:g} decades off the trend."
                                      + (" Permeability does not increase with porosity." if slope <= 0 else "")))
    if kx is not None and kz is not None:
        x, z = kx[act], kz[act]
        ok = np.isfinite(x) & np.isfinite(z) & (x > 0)
        ratio = z[ok] / x[ok]
        high = ratio > th["kvkhMax"] * (1 + 1e-6)
        items.append(_item("kvkh", f"Kv/Kh not above {th['kvkhMax']:g}", "warn" if high.any() else "pass", int(high.sum()), n_act,
                           value={"median": float(np.median(ratio)) if ratio.size else None,
                                  "min": float(ratio.min()) if ratio.size else None,
                                  "max": float(ratio.max()) if ratio.size else None}))

    # ---- net-to-gross
    if net is not None:
        v = net[act]
        ok = np.isfinite(v)
        bad = ok & ((v < 0) | (v > 1))
        items.append(_item("ntg-range", "N/G within 0 - 1", "fail" if bad.any() else "pass", int(bad.sum()), n_act))
    elif isinstance(ntg, float) and not 0 <= ntg <= 1:
        items.append(_item("ntg-range", "N/G within 0 - 1", "fail", detail=f"Constant N/G = {ntg:g}."))

    # ---- geometry and pore volume
    bulk = bulk_volumes(grid)
    collapsed = act & ~(bulk > 0)
    items.append(_item("zero-bulk", "Active cells with zero bulk volume", "warn" if collapsed.any() else "pass",
                       int(collapsed.sum()), n_act, detail="Collapsed (zero-thickness) cells; a simulator removes them by pore volume."))
    pv = None
    if phi is not None:
        net_arr = net if net is not None else (ntg if isinstance(ntg, float) else 1.0)
        pv = np.where(act, bulk * np.nan_to_num(net_arr) * np.nan_to_num(phi), 0.0)
        small = act & (pv < th["minPoreVolume"])
        items.append(_item("pore-volume", "Pore volume", "info", value={"total": float(pv.sum()), "unit": "rm3"},
                           detail=f"Total pore volume {pv.sum():.4g} rm3 in {n_act} cells."))
        items.append(_item("min-pore-volume", f"Cells with pore volume below {th['minPoreVolume']:g} m3", "info" if small.any() else "pass",
                           int(small.sum()), n_act,
                           value={"poreVolume": float(pv[small].sum())},
                           detail="These cells would be deactivated by MINPV at this limit; "
                                  f"together they hold {pv[small].sum():.3g} rm3."))

    # ---- connectivity
    flow = act if pv is None else act & (pv > 0)
    isolated, labels, n_bodies = isolated_cells(flow)
    n_flow = int(flow.sum())
    n_iso = int(isolated.sum())
    status = "pass" if n_iso == 0 else ("warn" if n_iso > th["isolatedWarnFraction"] * max(n_flow, 1) else "info")
    items.append(_item("isolated", "Isolated cells (no active face neighbour)", status, n_iso, n_flow,
                       value={"poreVolume": float(pv[isolated].sum()) if pv is not None else None},
                       detail="Logical neighbours only; connections across fault throws are not considered."))
    if n_bodies > 1:
        sizes = np.bincount(labels[flow])
        main = int(sizes.argmax())
        outside = flow & (labels != main)
        items.append(_item("bodies", "Disconnected bodies of cells", "info", int(outside.sum()), n_flow,
                           value={"bodies": n_bodies, "poreVolume": float(pv[outside].sum()) if pv is not None else None},
                           detail=f"{n_bodies} bodies; {int(outside.sum())} cells are outside the largest one."))
    else:
        items.append(_item("bodies", "Disconnected bodies of cells", "pass", 0, n_flow, value={"bodies": n_bodies}))

    # ---- saturation
    tol = th["swTolerance"]
    if sw is not None:
        s = sw[act]
        ok = np.isfinite(s)
        bad = ok & ((s < -tol) | (s > 1 + tol))
        items.append(_item("sw-range", "Sw within 0 - 1", "fail" if bad.any() else "pass", int(bad.sum()), n_act,
                           value={"min": float(s[ok].min()) if ok.any() else None, "max": float(s[ok].max()) if ok.any() else None}))
        if swl is not None:
            below = act & np.isfinite(sw) & np.isfinite(swl) & (sw < swl - tol)
            items.append(_item("sw-below-swl", "Sw not below the connate saturation (SWL)", "fail" if below.any() else "pass",
                               int(below.sum()), n_act,
                               detail="Where SWATINIT < SWL the simulator resets Sw to SWL and the hydrocarbon volume changes."))
            badl = act & np.isfinite(swl) & ((swl < -tol) | (swl > 1 + tol))
            items.append(_item("swl-range", "SWL within 0 - 1", "fail" if badl.any() else "pass", int(badl.sum()), n_act))
        floor = swl
        tswl = None
        if swl is None and saturation_model is not None:
            tswl = table_swl(grid, saturation_model, kx)
            if tswl is not None:
                below = act & np.isfinite(sw) & np.isfinite(tswl) & (sw < tswl - tol)
                hc_change = float((pv * np.clip(np.nan_to_num(tswl) - np.nan_to_num(sw), 0, 1))[below].sum()) if pv is not None else None
                items.append(_item(
                    "sw-below-table-swl", "Sw not below the first Sw of the exported J tables", "fail" if below.any() else "pass",
                    int(below.sum()), n_act, value={"hcpvRemoved": hc_change},
                    detail="No SWL property is assigned, so the connate saturation is the first Sw of each J table (the "
                           "rock type's Swirr). Where SWATINIT is below it the simulator raises Sw to it"
                           + (f", removing {hc_change:.4g} rm3 of hydrocarbon." if below.any() and hc_change is not None else ".")))
                floor = tswl
        if contacts is not None:
            items.extend(_contact_checks(grid, contacts, act, sw, pv, th, roles, swatinit_mode, floor, saturation_model,
                                         sw_kind))
    # ---- regions
    for role in REGION_ROLES:
        v = _values(grid, roles[role])
        if v is None:
            if role == "EQLNUM" and contacts is not None and len(contacts.regions) > 0:
                items.append(_item("missing-EQLNUM", "EQLNUM assigned", "warn",
                                   detail="Several fluid regions are defined but no equilibration-region array: "
                                          "derive one (Derived properties > Regions > EQLNUM by fluid region)."))
            continue
        r = v[act]
        ok = np.isfinite(r)
        bad = ok & ((r < 1) | (r != np.round(r)))
        n_reg = int(np.unique(r[ok & ~bad]).size)
        items.append(_item(f"{role.lower()}-values", f"{role} is a positive integer in every active cell",
                           "fail" if bad.any() else "pass", int(bad.sum()), n_act, value={"regions": n_reg}))
    eql = _values(grid, roles["EQLNUM"])
    if eql is not None and contacts is not None:
        region = contacts.cell_regions(grid)
        regs = contacts.resolved()
        mixed = []
        for code in np.unique(eql[act & np.isfinite(eql)]):
            inside = act & (eql == code)
            sets = {(regs[i].fwl, regs[i].owc, regs[i].goc) for i in np.unique(region[inside])}
            if len(sets) > 1:
                mixed.append(int(code))
        items.append(_item("eqlnum-contacts", "One set of contacts per equilibration region", "fail" if mixed else "pass",
                           len(mixed), None, value={"regions": mixed},
                           detail="EQLNUM regions that span fluid regions with different contacts: "
                                  + ", ".join(map(str, mixed)) if mixed else ""))
    return _finish(roles, th, items, n_act)


_WORSE = {"pass": 0, "info": 1, "warn": 2, "fail": 3}


def _worst(*statuses: str) -> str:
    return max(statuses, key=lambda s: _WORSE[s])


def _contact_checks(grid: GridModel, contacts: ContactModel, act: np.ndarray, sw: np.ndarray,
                    pv: np.ndarray | None, th: dict, roles: dict, mode: str, floor: np.ndarray | None,
                    saturation_model, sw_kind: str) -> list[dict]:
    """Sw against the contacts and what the simulator will initialise from it.

    The simulator honours SWATINIT at the cell centre and ignores it where the centre is at or below
    the FWL (simready/simulator.py). ``hc-below-fwl`` looks at the assigned property; the
    ``swatinit-*`` and ``simulator-hcpv`` items at the array the export writes in ``mode``.
    """
    regs = contacts.resolved()
    region = contacts.cell_regions(grid)
    fwl = np.array([np.nan if r.fwl is None else r.fwl for r in regs])[region]
    if not np.isfinite(fwl[act]).any():
        return [_item("sw-contacts", "Sw consistent with the contacts", "info", detail="No free-water level is defined.")]
    tol = th["swTolerance"]
    n_act = int(act.sum())
    top = grid.Z[..., :4].min(axis=-1)
    bottom = grid.Z[..., 4:].max(axis=-1)
    centre = grid.Z.mean(axis=-1)
    with np.errstate(invalid="ignore"):
        wholly_below = act & (top >= fwl)
        wholly_above = act & (bottom <= fwl)
        centre_below = act & (centre >= fwl)
    has_hc = np.isfinite(sw) & (sw < 1 - tol)
    hc_wholly = wholly_below & has_hc
    hc_cut = centre_below & ~wholly_below & has_hc
    items = []
    hc = pv * np.clip(1 - np.nan_to_num(sw, nan=1.0), 0, 1) if pv is not None else None
    total = float(hc[act].sum()) if hc is not None else 0.0

    def share(m):
        return float(hc[m].sum() / total) if hc is not None and total > 0 else None

    s_wholly, s_cut = share(hc_wholly), share(hc_cut)
    status_w = "pass" if not hc_wholly.any() else ("fail" if (s_wholly or 0) > th["hcBelowFwlFailShare"] else "warn")
    if not hc_cut.any():
        status_c = "pass"
    elif mode == "cellAverage":
        status_c = "fail" if (s_cut or 0) > th["hcBelowFwlFailShare"] else "warn"
    else:
        status_c = "info"
    detail = ("Eclipse / OPM honour SWATINIT at the cell centre and ignore it where the centre is at or below the FWL, "
              "so hydrocarbon there is not initialised.")
    if hc_wholly.any():
        detail += (f" {int(hc_wholly.sum())} cells lie wholly below the FWL with Sw < 1"
                   + (f" ({hc[hc_wholly].sum():.4g} rm3, {s_wholly:.2%} of the hydrocarbon pore volume)" if hc is not None else "")
                   + ": the Sw does not follow these contacts.")
    if hc_cut.any():
        detail += (f" {int(hc_cut.sum())} cells are cut by the FWL with their centre below it and hold hydrocarbon "
                   "(a cell-average Sw does this)"
                   + (f": {hc[hc_cut].sum():.4g} rm3, {s_cut:.2%} of the hydrocarbon pore volume" if hc is not None else "")
                   + {"cellAverage": ". Exported unchanged (swatinitMode 'cellAverage') this is lost in the simulator.",
                      "conserve": ". The export (swatinitMode 'conserve') moves it into the cell above.",
                      "centre": ". The export (swatinitMode 'centre') writes the centre value, Sw = 1, in these cells."}[mode])
    value = None
    if hc is not None:
        value = {"hcpv": float(hc[hc_wholly | hc_cut].sum()), "shareOfHcpv": share(hc_wholly | hc_cut),
                 "nWhollyBelow": int(hc_wholly.sum()), "hcpvWhollyBelow": float(hc[hc_wholly].sum()),
                 "nCutCentreBelow": int(hc_cut.sum()), "hcpvCutCentreBelow": float(hc[hc_cut].sum())}
    items.append(_item("hc-below-fwl", "No hydrocarbon where the simulator ignores SWATINIT (cell centre at or below the FWL)",
                       _worst(status_w, status_c), int((hc_wholly | hc_cut).sum()), n_act, value=value, detail=detail))

    # provenance of the assigned Sw: cell average or not, stale or not
    name = roles["SWATINIT"]
    prov = sw_provenance(grid, name, contacts, sw_kind, saturation_model)
    items.append(_item(
        "swatinit-provenance", "SWATINIT matches the current contacts and model", "warn" if prov["stale"] else "info",
        value={"kind": prov["kind"], "basis": prov["basis"], "stale": prov["stale"]},
        detail=(f"{name} is read as {'a cell average' if prov['kind'] == 'cellAverage' else 'the Sw of the part above the contact'}"
                f" ({prov['basis']}). " + " ".join(prov["warnings"])).strip()))

    # what the export writes and what the simulator makes of it
    if roles.get("PORO") is None or pv is None:
        items.append(_item("simulator-hcpv", "Simulator initial hydrocarbon volume equals the tool's", "info",
                           detail="No porosity assigned: the simulator-equivalent volume cannot be computed."))
        return items
    from .volumetrics import cell_volumes

    ntg = roles.get("NTG")
    try:
        export = swatinit_for_export(grid, contacts, name, roles["PORO"], ntg, mode, floor, prov["kind"] if sw_kind == "auto" else sw_kind,
                                     saturation_model)
    except GridError as exc:
        items.append(_item("swatinit-export", f"SWATINIT written as '{mode}'", "fail", detail=str(exc)))
        return items
    lost_share = export["hcpvLost"] / total if total > 0 else 0.0
    items.append(_item("swatinit-export", f"SWATINIT written as '{mode}'",
                       "warn" if lost_share > th["hcBelowFwlFailShare"] else "info", export["nAdjusted"], n_act,
                       value={k: export[k] for k in ("mode", "kind", "nAdjusted", "nDonors", "hcpvMoved", "hcpvLost")},
                       detail=export["note"]))
    tool = cell_volumes(grid, contacts, roles["PORO"], ntg, name, None, "partial", prov["kind"])["hcpv"]
    simv = simulator_volumes(grid, contacts, pv, export["values"], floor)
    cmp_ = compare_by_region(contacts, region, act, tool, simv["hcpv"], simv["ignored"], simv["raised"], pv, export["values"])
    rel = cmp_["total"]["relative"]
    bad = rel is not None and abs(rel) > th["simulatorHcpvWarnShare"]
    items.append(_item(
        "simulator-hcpv", "Simulator initial hydrocarbon volume equals the tool's", "warn" if bad else "pass",
        cmp_["total"]["nCellsIgnored"], n_act, value=cmp_,
        detail=(f"Initialised from the exported SWATINIT (centre rule, EQUIL item 9 = 0) a simulator holds "
                f"{cmp_['total']['hcpvSimulator']:.6g} rm3 of hydrocarbon pore volume against the tool's "
                f"{cmp_['total']['hcpvTool']:.6g} rm3"
                + (f" ({rel:+.3%})." if rel is not None else ".")
                + (" Compare per region in the value; export with swatinitMode 'conserve' to match." if bad and mode != "conserve" else ""))))
    wet_above = wholly_above & np.isfinite(sw) & (sw >= 1 - tol)
    if pv is not None:
        wet_above &= pv > 0
    items.append(_item("water-above-fwl", "Cells above the free-water level with Sw = 1", "info" if wet_above.any() else "pass",
                       int(wet_above.sum()), n_act,
                       detail="Expected for rock below its entry pressure and for non-reservoir rock. Note that Eclipse / OPM "
                              "ignore SWATINIT = 1 above the contact and use the unscaled capillary-pressure curve there, "
                              "which can add hydrocarbon." if wet_above.any() else ""))
    f = fraction_above(grid, fwl, "partial")
    straddle = act & (f > 0) & (f < 1)
    items.append(_item("contact-cells", "Cells cut by the free-water level", "info", int(straddle.sum()), n_act,
                       detail="A simulator gives each of these cells one saturation, honoured at its centre. A cell-average "
                              "Sw gives the right volume in the tool but the simulator drops it where the centre is below "
                              "the FWL; a centre Sw is reproduced exactly but its volume differs from the cell average by "
                              "the centre-rule error (it misses the upper part of these cells). 'conserve' keeps the "
                              "cell average and moves the dropped part into the cell above. Thinner cells at the contact "
                              "make all three agree."))
    return items


def _finish(roles: dict, th: dict, items: list[dict], n_act: int) -> dict:
    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("pass", "info", "warn", "fail")}
    summary = "fail" if counts["fail"] else ("warn" if counts["warn"] else "pass")
    return {"properties": roles, "thresholds": th, "nActive": n_act, "items": items, "counts": counts, "status": summary}
