"""In-place volumes from grid properties.

Definitions (per cell, summed per group):

==========  ===================================================  =========
GRV         bulk volume above the contact                        m3
NRV         GRV x N/G                                            m3
PV          NRV x porosity                                       m3 (rm3)
HCPV        hydrocarbon pore volume, see below                   rm3
HCPV oil    HCPV below the GOC      HCPV gas   HCPV above it     rm3
STOIIP      HCPV oil / Bo                                        Sm3
GIIP free   HCPV gas / Bg                                        Sm3
GIIP sol.   STOIIP x Rs   (solution gas, when Rs is given)       Sm3
Condensate  GIIP free x Rv (when Rv is given)                    Sm3
==========  ===================================================  =========

"The contact" is, per fluid region, the hydrocarbon-water contact when one is
given (OWC / GWC) and the free-water level otherwise. Cells are counted as
follows (``contactRule``):

``"partial"`` (default)
    GRV, NRV and PV use the geometric fraction of each cell above the contact.
``"centre"``
    A cell counts in full when its centre is above the contact and not at all
    otherwise, for every quantity; gas when the centre is above the GOC. The
    rule of simple cell-centre volumetrics.

What the water-saturation property means in a cell cut by the contact decides
how HCPV is formed (``swKind``):

``"aboveContact"``
    Sw is the saturation of the hydrocarbon-bearing part of the cell (the
    usual meaning of an imported or cell-centre Sw):
    ``HCPV = PV above contact x (1 - Sw)``.
``"cellAverage"``
    Sw is the average over the whole cell, water leg included, as written by
    the saturation-height application with ``integration = "cell"``:
    ``HCPV = bulk x N/G x porosity x (1 - Sw)`` for every cell reaching above
    the contact. Applying the above-contact fraction again would count the
    water leg twice.
``"auto"`` (default)
    Decided by :func:`logatlas.simready.simulator.sw_provenance`: from the
    property's record when it was made by the saturation-height application,
    else from its values (a cell average holds hydrocarbon in contact-cut
    cells whose centre is below the contact, a centre value does not), else
    ``aboveContact`` with a warning. The result reports the kind used, how it
    was decided (``swKindBasis``) and whether the property is stale (made
    with other contacts than the current ones).

Simulator-equivalent volumes
----------------------------
Next to the tool's numbers, ``hcpvSimulator`` / ``stoiipSimulator`` /
``giipSimulator`` are what Eclipse / OPM will initialise when the Sw property
is exported unchanged as SWATINIT (see :mod:`logatlas.simready.simulator`):
whole-cell pore volume x (1 - Sw) where the cell *centre* is above the FWL
(Sw raised to SWL where an SWL property is given and Sw is below it), nothing
where the centre is at or below the FWL; gas where the centre is above the
GOC. The ``simulator`` block compares them per fluid region and in total.

The gas share of a cell's hydrocarbon is the gas-saturation property when one
is given (a cell average), else the share of the above-contact part of the
cell that lies above the GOC.

Without a free-water level in a region nothing there is "above contact":
GRV to HCPV are zero and the row is flagged.

N/G may be a property, a constant, or absent (= 1, for effective / net
porosity). Bo, Bg, Rs, Rv come from the fluid region of each cell. Volumes
are in metric units; ``STB_PER_SM3`` and ``SCF_PER_SM3`` convert for
reporting in barrels and cubic feet.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..grid.model import GridError, GridModel
from ..saturation.contacts import ContactModel
from ..saturation.physics import SCF_PER_SM3, STB_PER_SM3
from .geometry import bulk_volumes, column_centres, fraction_above, points_in_polygon
from .simulator import compare_by_region, simulator_volumes, sw_provenance

SW_KINDS = ("auto", "cellAverage", "aboveContact")
QUANTITIES = ("bulk", "grv", "nrv", "pv", "hcpv", "hcpvOil", "hcpvGas", "stoiip", "giipFree", "giipSolution",
              "giip", "condensate", "hcpvSimulator", "stoiipSimulator", "giipSimulator")


def _cells_per_region(contacts: ContactModel, region: np.ndarray, fn) -> np.ndarray:
    return np.array([fn(r) for r in contacts.resolved()], dtype=float)[region]


def cell_volumes(
    grid: GridModel,
    contacts: ContactModel,
    porosity: str,
    ntg: str | float | None = None,
    sw: str | None = None,
    sg: str | None = None,
    contact_rule: str = "partial",
    sw_kind: str = "auto",
    swl: str | None = None,
) -> dict[str, np.ndarray]:
    """Per-cell contributions to every quantity (arrays of the grid's shape, 0 where inactive).

    Also returns ``region``, ``swKind`` and ``provenance`` (see :func:`sw_provenance`), and
    the simulator state arrays ``simIgnored`` / ``simRaised`` when an Sw is given.
    """
    if sw_kind not in SW_KINDS:
        raise GridError(f"swKind must be one of {', '.join(SW_KINDS)}.")
    act = grid.active
    bulk = np.where(act, bulk_volumes(grid), 0.0)
    region = contacts.cell_regions(grid)
    phi = grid.prop(porosity).values.astype(np.float64)
    if grid.prop(porosity).discrete:
        raise GridError(f"{porosity} is a discrete property, not a porosity.")
    if isinstance(ntg, str):
        net = grid.prop(ntg).values.astype(np.float64)
    else:
        net = np.full(grid.dims, 1.0 if ntg is None else float(ntg))
        if not 0 <= net.flat[0] <= 1:
            raise GridError("A constant N/G must be between 0 and 1.")
    contact = _cells_per_region(contacts, region, lambda r: math.nan if r.water_top is None else r.water_top)
    gas_top = _cells_per_region(contacts, region, lambda r: r.gas_top)
    f_above = fraction_above(grid, contact, contact_rule)
    with np.errstate(invalid="ignore"):
        f_gas = np.minimum(fraction_above(grid, np.where(np.isfinite(gas_top), gas_top, -1.0e30), contact_rule), f_above)
    phi0 = np.where(np.isfinite(phi), phi, 0.0)
    net0 = np.where(np.isfinite(net), net, 0.0)
    out = {"bulk": bulk, "grv": bulk * f_above}
    out["nrv"] = out["grv"] * net0
    out["pv"] = out["nrv"] * phi0
    zero = np.zeros(grid.dims)
    if sw is None:
        out.update({k: zero for k in QUANTITIES[4:]})
        out["region"] = region
        out["swKind"] = None
        out["provenance"] = None
        return out
    swv = grid.prop(sw).values.astype(np.float64)
    shc = np.where(np.isfinite(swv), np.clip(1.0 - swv, 0.0, 1.0), 0.0)
    pore = bulk * net0 * phi0
    prov = sw_provenance(grid, sw, contacts, sw_kind)
    cell_average = prov["kind"] == "cellAverage"
    if cell_average and contact_rule == "partial":
        hcpv = pore * (f_above > 0) * shc
    else:
        hcpv = pore * f_above * shc
    if sg is not None:
        sgv = grid.prop(sg).values.astype(np.float64)
        gas = pore * (f_above > 0) * np.clip(np.where(np.isfinite(sgv), sgv, 0.0), 0.0, shc)
    else:
        with np.errstate(invalid="ignore", divide="ignore"):
            gas = hcpv * np.where(f_above > 0, f_gas / f_above, 0.0)
    oil = hcpv - gas
    bo = _cells_per_region(contacts, region, lambda r: r.bo)
    bg = _cells_per_region(contacts, region, lambda r: r.bg)
    rs = _cells_per_region(contacts, region, lambda r: 0.0 if r.rs is None else r.rs)
    rv = _cells_per_region(contacts, region, lambda r: 0.0 if r.rv is None else r.rv)
    out.update(hcpv=hcpv, hcpvOil=oil, hcpvGas=gas, stoiip=oil / bo, giipFree=gas / bg)
    out["giipSolution"] = out["stoiip"] * rs
    out["giip"] = out["giipFree"] + out["giipSolution"]
    out["condensate"] = out["giipFree"] * rv
    swl_values = grid.prop(swl).values.astype(np.float64) if swl else None
    sim = simulator_volumes(grid, contacts, pore, swv, swl_values)
    out["hcpvSimulator"] = sim["hcpv"]
    out["stoiipSimulator"] = sim["hcpvOil"] / bo
    out["giipSimulator"] = sim["hcpvGas"] / bg + out["stoiipSimulator"] * rs
    out["simIgnored"] = sim["ignored"]
    out["simRaised"] = sim["raised"]
    out["region"] = region
    out["swKind"] = prov["kind"]
    out["provenance"] = prov
    return out


def is_cell_average(grid: GridModel, name: str) -> bool:
    """True when property ``name`` was written by the saturation-height application as a cell average
    (its record only; :func:`sw_provenance` also looks at the values)."""
    meta = grid.prop(name).meta or {}
    return meta.get("method") == "saturation-height function" and meta.get("integration") == "cell"


def _group_arrays(grid: GridModel, contacts: ContactModel, group_by: list[str], region: np.ndarray):
    """One integer index per cell for every grouping dimension, with labels."""
    dims = []
    for g in group_by:
        if g == "zone":
            if not grid.zones:
                raise GridError("The grid has no zone mapping to group by.")
            names = [z.name for z in grid.zones] + ["Unzoned"]
            idx = np.broadcast_to(np.where(grid.layer_zone >= 0, grid.layer_zone, len(grid.zones))[None, None, :], grid.dims)
            dims.append(("zone", idx, names))
        elif g == "region":
            dims.append(("region", region, [r.name for r in contacts.resolved()]))
        else:
            p = grid.prop(g)
            if not p.discrete:
                raise GridError(f"Cannot group by {g}: it is not a discrete property.")
            v = p.values
            present = np.unique(v[np.isfinite(v) & grid.active]).astype(np.int64)
            idx = np.full(grid.dims, len(present), dtype=np.int64)
            for i, code in enumerate(present):
                idx[v == code] = i
            dims.append((g, idx, [p.codes.get(int(c)) or str(int(c)) for c in present] + ["Undefined"]))
    return dims


def volumetrics(
    grid: GridModel,
    contacts: ContactModel,
    porosity: str,
    ntg: str | float | None = None,
    sw: str | None = None,
    sg: str | None = None,
    group_by: list[str] | None = None,
    contact_rule: str = "partial",
    polygon: Any = None,
    mask: str | None = None,
    sw_kind: str = "auto",
    swl: str | None = None,
) -> dict:
    """Volumes per group and in total. ``group_by`` lists ``"zone"``, ``"region"`` (fluid
    regions) and / or discrete property names; rows are their combinations that hold cells.

    ``polygon`` (``[[x, y], ...]``) restricts to columns whose centre is inside;
    ``mask`` names a discrete property whose non-zero cells are counted (an
    ACTNUM-style mask from the property calculator).
    """
    group_by = list(dict.fromkeys(group_by if group_by is not None else (["zone"] if grid.zones else [])))
    cells = cell_volumes(grid, contacts, porosity, ntg, sw, sg, contact_rule, sw_kind, swl)
    region = cells.pop("region")
    used_kind = cells.pop("swKind")
    prov = cells.pop("provenance")
    keep = grid.active.copy()
    if polygon is not None:
        cx, cy = column_centres(grid)
        try:
            keep &= points_in_polygon(cx, cy, np.asarray(polygon, dtype=float))[:, :, None]
        except ValueError as exc:
            raise GridError(str(exc)) from exc
    if mask:
        mv = grid.prop(mask).values
        keep &= np.isfinite(mv) & (mv != 0)
    dims = _group_arrays(grid, contacts, group_by, region)
    sizes = [len(names) for _, _, names in dims]
    flat = np.zeros(grid.dims, dtype=np.int64)
    for (_, idx, _), size in zip(dims, sizes):
        flat = flat * size + idx
    n_groups = int(np.prod(sizes)) if sizes else 1
    k = keep.ravel()
    gi = flat.ravel()[k]
    sums = {q: np.bincount(gi, cells[q].ravel()[k], minlength=n_groups) for q in QUANTITIES}
    n_cells = np.bincount(gi, minlength=n_groups)
    rows = []
    for g in np.flatnonzero(n_cells > 0):
        keys, rem = {}, int(g)
        for (name, _, names), size in zip(reversed(dims), reversed(sizes)):
            keys[name] = names[rem % size]
            rem //= size
        rows.append({"keys": {d[0]: keys[d[0]] for d in dims}, "nCells": int(n_cells[g]),
                     **{q: float(sums[q][g]) for q in QUANTITIES}})
    totals = {"nCells": int(k.sum()), **{q: float(sums[q].sum()) for q in QUANTITIES}}
    regs = contacts.resolved()
    used = sorted(set(int(r) for r in np.unique(region[keep]))) if keep.any() else []
    notes = [f"{regs[i].name}: no free-water level, so nothing is counted above contact." for i in used if regs[i].fwl is None]
    simulator = None
    if sw is None:
        notes.append("No water-saturation property given: hydrocarbon volumes are not computed.")
    else:
        notes += prov["warnings"]
        swv = grid.prop(sw).values
        pore = cells["bulk"] * np.nan_to_num(grid.prop(porosity).values) * (
            np.nan_to_num(grid.prop(ntg).values) if isinstance(ntg, str) else (1.0 if ntg is None else float(ntg)))
        simulator = compare_by_region(contacts, region, keep, cells["hcpv"], cells["hcpvSimulator"],
                                      cells["simIgnored"], cells["simRaised"], pore, swv)
        simulator["swl"] = swl
        simulator["rule"] = ("Sw exported unchanged as SWATINIT: honoured at the cell centre where the centre is above "
                             "the FWL (raised to SWL where below it), Sw = 1 where the centre is at or below the FWL; "
                             "whole-cell pore volume; EQUIL item 9 = 0.")
        rel = simulator["total"]["relative"]
        if rel is not None and abs(rel) > 1e-3:
            notes.append(f"A simulator initialised from {sw} as SWATINIT would hold {rel:+.2%} hydrocarbon pore volume "
                         "relative to these volumes (see simulator); export with swatinitMode 'conserve' to match them.")
    return {
        "groupBy": group_by,
        "contactRule": contact_rule,
        "swKind": used_kind,
        "swKindBasis": prov["basis"] if prov else None,
        "swStale": prov["stale"] if prov else [],
        "simulator": simulator,
        "properties": {"porosity": porosity, "ntg": ntg, "sw": sw, "sg": sg, "swl": swl},
        "rows": rows,
        "totals": totals,
        "regions": [{"name": regs[i].name, "fwl": regs[i].fwl, "owc": regs[i].owc, "goc": regs[i].goc,
                     "bo": regs[i].bo, "bg": regs[i].bg, "rs": regs[i].rs, "rv": regs[i].rv} for i in used],
        "units": {"bulk": "m3", "grv": "m3", "nrv": "m3", "pv": "rm3", "hcpv": "rm3", "hcpvOil": "rm3",
                  "hcpvGas": "rm3", "stoiip": "Sm3", "giipFree": "Sm3", "giipSolution": "Sm3", "giip": "Sm3",
                  "condensate": "Sm3", "hcpvSimulator": "rm3", "stoiipSimulator": "Sm3", "giipSimulator": "Sm3",
                  "stbPerSm3": STB_PER_SM3, "scfPerSm3": SCF_PER_SM3},
        "notes": notes,
    }


def realisations(grid: GridModel, contacts: ContactModel, base: dict, cases: list[dict], **kwargs) -> dict:
    """Totals over a set of realisations.

    ``base`` holds the default property names (``porosity``, ``ntg``, ``sw``,
    ``sg``); each case overrides some of them (``{"label"?, "porosity"?,
    ...}``). Returns the totals per case and, per quantity, mean, standard
    deviation, min, max and the percentiles. ``p10 < p50 < p90`` are plain
    statistical percentiles; the oil-industry exceedance names are the mirror
    image (P90 = the low case = statistical p10) and are returned as
    ``lowP90`` / ``midP50`` / ``highP10`` to avoid any doubt.
    """
    out_cases = []
    for i, case in enumerate(cases):
        names = {k: case.get(k, base.get(k)) for k in ("porosity", "ntg", "sw", "sg")}
        if not names["porosity"]:
            raise GridError(f"Realisation {i + 1} has no porosity property.")
        v = volumetrics(grid, contacts, names["porosity"], names["ntg"], names["sw"], names["sg"], **kwargs)
        out_cases.append({"label": str(case.get("label") or f"Realisation {i + 1}"), "properties": names,
                          "totals": v["totals"]})
    return {"cases": out_cases, "statistics": case_statistics(out_cases)}


def case_statistics(cases: list[dict]) -> dict:
    """Per quantity over cases ``[{totals}]``: n, mean, sample std, min, max, statistical P10 / P50 / P90
    and their exceedance names (lowP90 = p10, midP50 = p50, highP10 = p90)."""
    stats = {}
    for q in QUANTITIES:
        x = np.array([c["totals"][q] for c in cases if q in c["totals"]], dtype=float)
        if x.size == 0:
            continue
        p10, p50, p90 = np.percentile(x, [10, 50, 90])
        stats[q] = {"n": int(x.size), "mean": float(x.mean()), "std": float(x.std(ddof=1)) if x.size > 1 else 0.0,
                    "min": float(x.min()), "max": float(x.max()), "p10": float(p10), "p50": float(p50), "p90": float(p90),
                    "lowP90": float(p10), "midP50": float(p50), "highP10": float(p90)}
    return stats
