"""What a simulator initialises from the exported water saturation, and how to write
a SWATINIT whose simulated volumes match the volumes LogAtlas reports.

How Eclipse / OPM Flow use SWATINIT
-----------------------------------
With ``EQUIL`` equilibration and a ``SWATINIT`` array, the simulator honours
SWATINIT **once per cell, at the cell-centre depth**, by scaling the cell's
water-oil capillary-pressure curve so that the curve gives SWATINIT at the
capillary pressure of the centre (OPM ``InitStateEquil_impl.hpp`` and
``EclMaterialLawManager::applySwatinit``; ECLIPSE documents the same rule):

* centre at or below the EQUIL water contact (item 3, written as the FWL,
  where Pcow = 0): Pcow <= 0, SWATINIT is **ignored** and Sw is read from the
  unscaled curve, i.e. Sw = 1. Any hydrocarbon a cell-average SWATINIT puts
  into a cell cut by the FWL whose centre lies below it is lost;
* centre above the FWL: Sw = SWATINIT, raised to the cell's connate
  saturation SWL where SWATINIT <= SWL;
* the whole cell's pore volume gets the centre's saturation: a simulator has
  no partial cells. With EQUIL item 9 = 0 (block-centre initialisation, as
  LogAtlas writes it) that is all; a negative item 9 would re-integrate the
  scaled curve over sub-layers and change the honoured value again.

So the simulator's initial hydrocarbon pore volume of a cell is
``PV x (1 - Sw_sim)`` with ``PV = bulk x N/G x porosity`` and

    Sw_sim = 1                       centre at / below the FWL (or no FWL)
    Sw_sim = max(SWATINIT, SWL)      otherwise

The gas share follows the centre too (gas where the centre is above the GOC).
Two effects are *not* modelled here: PPCWMAX (not exported) and a saturation
table whose Pc at the honoured Sw is zero (then the unscaled curve is used;
LogAtlas' J tables have Pc > 0 at every Sw, so SWATINIT = 1 is honoured).

SWATINIT modes of the export
----------------------------
``"conserve"`` (default)
    The assigned Sw property, except that the hydrocarbon LogAtlas counts in
    a cell whose centre is at or below the FWL (and which the simulator would
    drop) is moved into the nearest active cell above it in the same column
    and fluid region whose centre is above the FWL, by lowering that cell's
    SWATINIT (spilling further up the column when that cell would go below
    its SWL, or 0); the donor cell is written as 1. Honoured cells keep their
    value otherwise. With a cell-average Sw this makes the simulator's initial HCPV
    equal to the tool's HCPV per column (hence per region and in total); the
    price is a receiving cell drier than its capillary equilibrium (more
    extreme Pc scaling there). Hydrocarbon that cannot be placed (no receiving
    cell with room in the same column and region) is reported as lost.
``"cellAverage"``
    The assigned property unchanged. If it is a cell average, the simulator
    loses the hydrocarbon of FWL-cut cells whose centre is below the FWL; the
    loss grows with the cell thickness at the contact.
``"centre"``
    Sw at the cell centre, recomputed from the saturation-height model and
    contacts recorded with the property (it must come from ``sat_grid_apply``).
    The simulator reproduces this array exactly, so its volumes equal the
    tool's *cell-centre* volumes (``contactRule = "centre"``), which differ
    from the cell-average volumes by the centre-rule error.

Which Sw a property holds (``swKind``) and whether it is stale
-------------------------------------------------------------
See :func:`sw_provenance`.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..grid.model import GridError, GridModel
from ..saturation.contacts import ContactModel
from .geometry import bulk_volumes, fraction_above

SWATINIT_MODES = ("conserve", "cellAverage", "centre")
SAT_METHOD = "saturation-height function"
TOL = 1.0e-4
CELL_AVERAGE_SHARE = 0.1  # share of contact-cut, centre-below cells holding hydrocarbon that marks a cell average

# contact and fluid keys that change a saturation-height Sw (Bo, Bg, Rs, Rv do not)
_SW_REGION_KEYS = ("name", "fwl", "owc", "goc", "hydrocarbon", "rhoWater", "rhoOil", "rhoGas", "sigmaCosOw",
                   "sigmaCosGw", "zones", "codes", "wells")
_SW_MODEL_KEYS = ("function", "rockType", "splitByFluid", "groups", "fallback")


# ------------------------------------------------------------------ provenance
def _contacts_signature(contacts: ContactModel) -> tuple:
    regs = tuple(tuple((k, repr(getattr(r, k))) for k in _SW_REGION_KEYS) for r in contacts.resolved())
    return contacts.gas_cap_sw, contacts.region_by, contacts.property, regs


def _model_signature(model: dict | None) -> str | None:
    if not model:
        return None
    return repr({k: model.get(k) for k in _SW_MODEL_KEYS})


def staleness(meta: dict | None, contacts: ContactModel | None, model: Any = None) -> list[str]:
    """Why a saturation-height property no longer matches the current contacts / model ([] = current).

    ``model`` is the current :class:`SaturationModel` (or None when unknown: not compared).
    Only what changes Sw is compared (contacts, densities, tensions, regions, gas-cap rule;
    function, rock typing and parameters), not volume factors.
    """
    meta = meta or {}
    if meta.get("method") != SAT_METHOD:
        return []
    reasons = []
    if contacts is not None and meta.get("contacts") is not None:
        try:
            made = ContactModel.from_dict(meta["contacts"])
            if _contacts_signature(made) != _contacts_signature(contacts):
                reasons.append("the fluid contacts / fluid properties changed after this Sw was made")
        except Exception:  # noqa: BLE001 - an unreadable record is itself a reason
            reasons.append("the contacts this Sw was made with cannot be read")
    if model is not None and meta.get("model") is not None:
        if _model_signature(meta["model"]) != _model_signature(model.to_dict()):
            reasons.append("the saturation-height model changed after this Sw was made")
    return reasons


def sw_provenance(grid: GridModel, name: str, contacts: ContactModel, requested: str = "auto",
                  model: Any = None) -> dict:
    """Which saturation property ``name`` holds in cells cut by the contact, and whether it is stale.

    ``kind``: ``"cellAverage"`` (Sw averaged over the whole cell, water leg included, as
    ``sat_grid_apply`` with integration 'cell' writes it) or ``"aboveContact"`` (Sw of the part of
    the cell above the contact - an imported or cell-centre Sw). ``basis`` says how it was decided:

    * ``"requested"`` - the caller chose it;
    * ``"provenance"`` - the property's record says it was made by the saturation-height application;
    * ``"data"`` - no record, but the values decide it: in cells cut by the contact whose *centre* is
      below it, a centre-evaluated Sw is exactly 1, a cell average is below 1 wherever the upper
      part holds hydrocarbon. If at least 10 % of such cells carry hydrocarbon (rock without
      hydrocarbon - inside the entry height, non-reservoir - is 1 either way), and the property
      is water (Sw = 1) in at least 99 % of the cells wholly below the contact (it follows these
      contacts), it is a cell average; otherwise ``aboveContact``;
    * ``"default"`` - no record and no decisive cells: ``aboveContact``, with a warning.

    Metadata is lost when a property is copied, re-imported (ROFF / GRDECL) or comes from another
    tool, which is why the data test exists. ``stale`` lists why the property no longer matches the
    current contacts / model (see :func:`staleness`).
    """
    prop = grid.prop(name)
    meta = prop.meta or {}
    sw = prop.values
    act = grid.active
    regs = contacts.resolved()
    region = contacts.cell_regions(grid)
    contact = np.array([math.nan if r.water_top is None else r.water_top for r in regs])[region]
    f = fraction_above(grid, contact, "partial")
    with np.errstate(invalid="ignore"):
        centre_below = grid.Z.mean(axis=-1) >= contact
    cut_below = act & (f > 0) & (f < 1) & centre_below & np.isfinite(sw)
    n_cut = int(cut_below.sum())
    n_hc = int((cut_below & (sw < 1 - TOL)).sum())
    below = act & (f <= 0) & np.isfinite(sw) & np.isfinite(contact)
    follows_contact = int((below & (sw < 1 - TOL)).sum()) <= 0.01 * max(int(below.sum()), 1)
    warnings: list[str] = []
    if requested != "auto":
        kind, basis = requested, "requested"
    elif meta.get("method") == SAT_METHOD and meta.get("integration") in ("cell", "centre"):
        kind, basis = ("cellAverage" if meta["integration"] == "cell" else "aboveContact"), "provenance"
    elif n_cut and not follows_contact:
        # hydrocarbon in cells wholly below the contact: the values do not follow these contacts, so the
        # contact-cut cells say nothing about how the property was averaged
        kind, basis = "aboveContact", "data"
        warnings.append(f"{name}: no record of how it was made, and it holds hydrocarbon in cells wholly below the "
                        "contact; treated as the Sw of the part above the contact.")
    elif n_cut and n_hc >= CELL_AVERAGE_SHARE * n_cut:
        kind, basis = "cellAverage", "data"
        warnings.append(f"{name}: no record of how it was made; treated as a cell average because {n_hc} of the "
                        f"{n_cut} contact-cut cells whose centre is below the contact hold hydrocarbon.")
    elif n_cut:
        kind, basis = "aboveContact", "data"
        if n_hc:
            warnings.append(f"{name}: no record of how it was made; treated as the Sw of the part above the contact, "
                            f"but {n_hc} of {n_cut} contact-cut cells whose centre is below the contact hold "
                            "hydrocarbon. Set swKind if this is a cell average.")
    else:
        kind, basis = "aboveContact", "default"
        warnings.append(f"{name}: no record of how it was made and no contact-cut cell decides it; treated as the "
                        "Sw of the part above the contact. Set swKind = 'cellAverage' if it is a cell average.")
    stale = staleness(meta, contacts, model)
    for reason in stale:
        warnings.append(f"{name} is stale: {reason}. Apply the saturation-height model to the grid again.")
    return {"name": name, "kind": kind, "basis": basis, "nCutCentreBelow": n_cut, "nCutCentreBelowWithHc": n_hc,
            "stale": stale, "warnings": warnings,
            "integration": meta.get("integration") if meta.get("method") == SAT_METHOD else None}


def mark_stale(grid: GridModel | None, contacts: ContactModel, model: Any) -> list[dict]:
    """Record in every saturation-height property's ``meta['stale']`` whether it still matches the
    current contacts and model (called whenever these are saved). Returns the per-property state."""
    out = []
    if grid is None:
        return out
    for prop in grid.props.values():
        meta = prop.meta or {}
        if meta.get("method") != SAT_METHOD:
            continue
        reasons = staleness(meta, contacts, model)
        if model is None and meta.get("model") is not None:
            reasons.append("the saturation-height model was cleared after this Sw was made")
        if reasons:
            meta["stale"] = reasons
        else:
            meta.pop("stale", None)
        out.append({"name": prop.name, "quantity": meta.get("quantity", "sw"), "integration": meta.get("integration"),
                    "stale": bool(reasons), "reasons": reasons})
    return out


# ------------------------------------------------------------- simulator view
def _per_region(contacts: ContactModel, region: np.ndarray, fn) -> np.ndarray:
    return np.array([fn(r) for r in contacts.resolved()], dtype=float)[region]


def pore_volumes(grid: GridModel, porosity: np.ndarray, ntg: Any = None) -> np.ndarray:
    """Whole-cell pore volume (rm3) of active cells, 0 elsewhere; ``ntg`` an array, a constant or None (= 1)."""
    net = 1.0 if ntg is None else (np.nan_to_num(ntg) if isinstance(ntg, np.ndarray) else float(ntg))
    return np.where(grid.active, bulk_volumes(grid) * net * np.nan_to_num(porosity), 0.0)


def simulator_sw(grid: GridModel, contacts: ContactModel, swatinit: np.ndarray, swl: np.ndarray | None = None) -> dict:
    """Initial Sw the simulator makes from ``swatinit`` (see the module docstring). Arrays of grid shape.

    Returns ``sw`` (NaN where inactive), ``honoured`` (centre above the FWL), ``ignored`` (centre at /
    below the FWL with SWATINIT < 1: hydrocarbon dropped), ``raised`` (SWATINIT below SWL: raised to it)
    and ``region`` (contact-region index of every cell).
    """
    act = grid.active
    region = contacts.cell_regions(grid)
    fwl = _per_region(contacts, region, lambda r: math.nan if r.fwl is None else r.fwl)
    centre = grid.Z.mean(axis=-1)
    s = np.where(np.isfinite(swatinit), swatinit, 1.0)
    with np.errstate(invalid="ignore"):
        honoured = act & np.isfinite(fwl) & (centre < fwl)
    sw = np.where(honoured, s, 1.0)
    raised = np.zeros(grid.dims, dtype=bool)
    if swl is not None:
        floor = np.where(np.isfinite(swl), swl, -np.inf)
        raised = honoured & (sw < floor)  # OPM applySwatinit: Sw <= SWL -> SWL (equality changes nothing)
        sw = np.where(honoured, np.maximum(sw, floor), sw)
    ignored = act & ~honoured & (s < 1 - TOL)
    return {"sw": np.where(act, sw, np.nan), "honoured": honoured, "ignored": ignored, "raised": raised,
            "region": region, "centre": centre}


def simulator_volumes(grid: GridModel, contacts: ContactModel, pore: np.ndarray, swatinit: np.ndarray,
                      swl: np.ndarray | None = None) -> dict:
    """Per-cell simulator-equivalent HCPV (total, oil, gas) and the state from :func:`simulator_sw`."""
    st = simulator_sw(grid, contacts, swatinit, swl)
    hc = pore * np.clip(1.0 - np.nan_to_num(st["sw"], nan=1.0), 0.0, 1.0)
    gas_top = _per_region(contacts, st["region"], lambda r: r.gas_top)
    with np.errstate(invalid="ignore"):
        in_gas = st["centre"] < gas_top
    gas = np.where(in_gas, hc, 0.0)
    return {**st, "hcpv": hc, "hcpvGas": gas, "hcpvOil": hc - gas}


def compare_by_region(contacts: ContactModel, region: np.ndarray, keep: np.ndarray, tool: np.ndarray,
                      sim: np.ndarray, ignored: np.ndarray, raised: np.ndarray, pore: np.ndarray,
                      swatinit: np.ndarray) -> dict:
    """Tool vs simulator-equivalent HCPV per fluid region and in total."""
    regs = contacts.resolved()
    rows = []
    s = np.where(np.isfinite(swatinit), swatinit, 1.0)
    lost_cells = pore * np.clip(1.0 - s, 0.0, 1.0)
    for i in sorted(set(int(r) for r in np.unique(region[keep]))) if keep.any() else []:
        m = keep & (region == i)
        t, x = float(tool[m].sum()), float(sim[m].sum())
        rows.append({"region": regs[i].name, "hcpvTool": t, "hcpvSimulator": x, "difference": x - t,
                     "relative": (x / t - 1.0) if t > 0 else None,
                     "nCellsIgnored": int((m & ignored).sum()), "hcpvInIgnoredCells": float(lost_cells[m & ignored].sum()),
                     "nCellsRaisedToSwl": int((m & raised).sum())})
    t, x = float(tool[keep].sum()), float(sim[keep].sum())
    return {"byRegion": rows,
            "total": {"hcpvTool": t, "hcpvSimulator": x, "difference": x - t, "relative": (x / t - 1.0) if t > 0 else None,
                      "nCellsIgnored": int((keep & ignored).sum()),
                      "hcpvInIgnoredCells": float(lost_cells[keep & ignored].sum()),
                      "nCellsRaisedToSwl": int((keep & raised).sum())}}


# ------------------------------------------------------------- table SWL
def table_swl(grid: GridModel, model: Any, permeability: np.ndarray | None = None) -> np.ndarray | None:
    """Connate Sw per cell implied by the exported J tables (the first Sw of the cell's table = the
    Swirr of its rock type's oil-leg / only function); None when no J tables are written, NaN for
    cells without a function."""
    if model is None or model.function != "leverett_j":
        return None
    from ..saturation.gridapply import cell_rock_codes, rock_property

    try:
        full = (slice(0, grid.dims[0]), slice(0, grid.dims[1]), slice(0, grid.dims[2]))
        codes = cell_rock_codes(grid, model, permeability, full, rock_property(grid, model))
    except GridError:
        return None
    out = np.full(grid.dims, np.nan)
    seen: set[int] = set()
    for g in sorted(model.groups, key=lambda g: (g.code, g.fluid == "gas")):
        if g.code in seen:
            continue
        seen.add(g.code)
        if g.params is not None:
            out[codes == g.code] = float(g.params.get("swirr", 0.0))
    return out


# ------------------------------------------------------------ export array
def swatinit_for_export(grid: GridModel, contacts: ContactModel, sw_name: str, porosity: str | None,
                        ntg: Any = None, mode: str = "conserve", swl: np.ndarray | None = None,
                        sw_kind: str = "auto", model: Any = None) -> dict:
    """The SWATINIT array to write for property ``sw_name`` in ``mode`` (see the module docstring).

    Returns ``{values, mode, kind, nAdjusted, nDonors, hcpvMoved, hcpvLost, note}``; ``values`` has
    the grid's shape (NaN where the property is undefined, as the property itself).
    """
    if mode not in SWATINIT_MODES:
        raise GridError(f"swatinitMode must be one of {', '.join(SWATINIT_MODES)}.")
    prop = grid.prop(sw_name)
    prov = sw_provenance(grid, sw_name, contacts, sw_kind, model)
    base = {"mode": mode, "kind": prov["kind"], "kindBasis": prov["basis"], "nAdjusted": 0, "nDonors": 0,
            "hcpvMoved": 0.0, "hcpvLost": 0.0}
    if mode == "cellAverage":
        note = ("SWATINIT is the assigned property unchanged. The simulator ignores it in cells whose centre is at or "
                "below the FWL, so hydrocarbon a cell-average Sw holds in such FWL-cut cells is not initialised.")
        return {**base, "values": prop.values.astype(np.float64), "note": note}
    if mode == "centre":
        meta = prop.meta or {}
        if meta.get("method") != SAT_METHOD or not meta.get("model") or not meta.get("contacts"):
            raise GridError(f"swatinitMode 'centre' re-evaluates the saturation-height model at the cell centres; "
                            f"{sw_name} has no record of the model it was made with (apply the model to the grid with "
                            "sat_grid_apply first, or use 'conserve' / 'cellAverage').")
        from ..saturation.gridapply import apply_to_grid
        from ..saturation.model import SaturationModel

        made = ContactModel.from_dict(meta["contacts"])
        res = apply_to_grid(grid, made, SaturationModel.from_dict(meta["model"]), meta["porosity"],
                            meta.get("permeability"), meta.get("rockTypeProperty"), None, "centre")
        values = res["sw"].astype(np.float64)
        changed = grid.active & np.isfinite(values) & (np.abs(values - prop.values) > TOL)
        note = ("SWATINIT is Sw at the cell centre, re-evaluated from the saturation-height model recorded with "
                f"{sw_name}. The simulator reproduces it exactly: its volumes equal the tool's cell-centre volumes "
                "(contactRule 'centre'), not the cell-average ones.")
        return {**base, "values": values, "nAdjusted": int(changed.sum()), "note": note}

    # conserve
    if not porosity:
        raise GridError("swatinitMode 'conserve' needs the porosity (PORO) of the property set.")
    from .volumetrics import cell_volumes

    tool = cell_volumes(grid, contacts, porosity, ntg, sw_name, None, "partial", prov["kind"])["hcpv"]
    phi = grid.prop(porosity).values
    net = grid.prop(ntg).values if isinstance(ntg, str) else ntg
    pore = pore_volumes(grid, phi, net)
    st = simulator_sw(grid, contacts, prop.values.astype(np.float64))
    honoured, region = st["honoured"], st["region"]
    values = prop.values.astype(np.float64).copy()
    act = grid.active
    donors = act & ~honoured & (tool > 0)
    floor = np.zeros(grid.dims) if swl is None else np.where(np.isfinite(swl), np.clip(swl, 0.0, 1.0), 0.0)
    hc = np.where(honoured, pore * np.clip(1.0 - np.nan_to_num(values, nan=1.0), 0.0, 1.0), 0.0)
    moved = lost = 0.0
    receivers: set[tuple[int, int, int]] = set()
    for i, j, k in zip(*np.nonzero(donors)):
        amount = float(tool[i, j, k])
        for kk in range(k - 1, -1, -1):  # nearest honoured cells above, spilling upward when one is full
            if amount <= 0:
                break
            if not act[i, j, kk] or pore[i, j, kk] <= 0:
                continue
            if region[i, j, kk] != region[i, j, k]:
                break
            if not honoured[i, j, kk]:
                continue
            room = pore[i, j, kk] * (1.0 - floor[i, j, kk]) - hc[i, j, kk]
            put = max(0.0, min(amount, room))
            if put > 0:
                hc[i, j, kk] += put
                moved += put
                amount -= put
                receivers.add((i, j, kk))
        lost += amount
    for i, j, kk in receivers:
        values[i, j, kk] = 1.0 - hc[i, j, kk] / pore[i, j, kk]
    off = act & ~honoured & np.isfinite(values)
    values[off] = 1.0  # ignored by the simulator anyway; 1 keeps the file honest for anyone re-reading it
    note = ("SWATINIT conserves the tool's hydrocarbon volume: the hydrocarbon of cells whose centre is at or below "
            "the FWL (which the simulator would drop) is moved into the nearest cell above with its centre above "
            f"the FWL ({len(receivers)} cells made drier, {moved:.4g} rm3 moved"
            + (f", {lost:.4g} rm3 could not be placed" if lost > 0 else "") + "); those cells are written as 1.")
    return {**base, "values": values, "nAdjusted": len(receivers), "nDonors": int(donors.sum()),
            "hcpvMoved": moved, "hcpvLost": lost, "note": note}
