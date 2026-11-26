"""Hand-over of a simulation property set as files.

``<folder>/eclipse/<KEYWORD>.grdecl``
    One Eclipse / OPM include file per keyword, METRIC units (m, mD, fractions).
    Values in natural order (I fastest, then J, then K), run-length compressed
    (``12*0``), one ``/`` terminated record. Cell indices are those of the
    loaded grid, unchanged. Inactive and undefined cells get 0 (1 for region
    numbers), which a simulator needs to be present but never uses.
``<folder>/eclipse/GRID.grdecl`` (optional)
    Corner-point geometry (SPECGRID, COORD, ZCORN, ACTNUM), written by xtgeo.
``<folder>/roff/<KEYWORD>.roff`` (+ ``GRID.roff``)
    The same properties as binary ROFF parameters for RMS / Petrel, named by
    their keyword; undefined cells stay undefined.
``<folder>/eclipse/EQUIL.inc``
    The EQUIL keyword (SOLUTION section), one record per fluid region, with
    the free-water level as the water contact (Pcow = 0 there) and item 9 = 0.
    Datum depth and pressure come from the caller; where they are not given
    the record holds the placeholders ``<DATUM_DEPTH>`` / ``<DATUM_PRESSURE>``,
    which make the deck fail to load until they are replaced (a template, by
    design: the tool has no pressure data).
``<folder>/eclipse/JFUNC.inc`` and ``JTABLES.txt`` (Leverett-J models only)
    The JFUNC keyword (GRID section, a real include) and the J(Sw) tables per
    rock type. The tables are a data file, not an include: SWOF / SWFN rows
    need relative-permeability columns that a saturation-height model does
    not define, so the two columns (Sw, J) are merged by the user into the
    Sw and Pc columns of their own tables.
``<folder>/INCLUDES.txt``
    The index: which file holds which keyword, the deck section it belongs to,
    INCLUDE statements, the RUNSPEC keywords the files need (ENDSCALE...), how
    SWATINIT was written and what a simulator will initialise from it, the
    EQUIL records and - for a J-function model - the JFUNC keyword and tables.

SWATINIT is written in one of the modes of
:func:`logatlas.simready.simulator.swatinit_for_export` (default
``"conserve"``: the simulator's initial hydrocarbon volume equals the tool's).

Every GRDECL file is read back after writing and compared with what was meant
to be written (count, sum, min, max); the result is reported per file.
"""

from __future__ import annotations

import functools
import math
import os
import re
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..grid.model import XTGEO_LOCK, GridError, GridModel, require_xtgeo
from ..saturation.contacts import ContactModel
from ..saturation.model import SaturationModel
from .checks import REGION_ROLES, normalise_roles
from .simulator import compare_by_region, pore_volumes, simulator_volumes, swatinit_for_export, table_swl

SECTIONS = {
    "PORO": "GRID", "PERMX": "GRID", "PERMY": "GRID", "PERMZ": "GRID", "NTG": "GRID", "ACTNUM": "GRID",
    "SWATINIT": "PROPS", "SWL": "PROPS", "SATNUM": "REGIONS", "EQLNUM": "REGIONS", "FIPNUM": "REGIONS",
}
ORDER = ("PORO", "PERMX", "PERMY", "PERMZ", "NTG", "ACTNUM", "SWATINIT", "SWL", "SATNUM", "EQLNUM", "FIPNUM")
INTEGER = ("ACTNUM", *REGION_ROLES)
DESCRIPTIONS = {
    "PORO": "porosity, fraction", "PERMX": "permeability in I direction, mD", "PERMY": "permeability in J direction, mD",
    "PERMZ": "vertical permeability, mD", "NTG": "net-to-gross ratio, fraction", "ACTNUM": "active-cell flag (1 = active)",
    "SWATINIT": "initial water saturation to honour (capillary pressure is scaled per cell)",
    "SWL": "connate water saturation for end-point scaling",
    "SATNUM": "saturation-function region number", "EQLNUM": "equilibration region number",
    "FIPNUM": "fluid-in-place region number",
}
FORMATS = ("grdecl", "roff")
_PER_LINE = 6


# ------------------------------------------------------------------- GRDECL
def write_grdecl(path: str, keyword: str, values: np.ndarray, integer: bool = False, comments: list[str] | None = None) -> None:
    """Write one keyword. ``values`` is ``(ncol, nrow, nlay)`` with a number in every cell."""
    flat = np.asarray(values).ravel(order="F")
    if not np.isfinite(flat).all():
        raise GridError(f"{keyword}: undefined values cannot be written to a GRDECL file.")
    if integer:
        flat = np.round(flat).astype(np.int64)
    else:
        flat = flat.astype(np.float32)
    start = np.flatnonzero(np.r_[True, flat[1:] != flat[:-1]])
    length = np.diff(np.r_[start, flat.size])
    text = np.char.mod("%d" if integer else "%.7g", flat[start])
    tokens = np.where(length > 1, np.char.add(np.char.add(length.astype(str), "*"), text), text)
    lines = [" ".join(tokens[i : i + _PER_LINE]) for i in range(0, tokens.size, _PER_LINE)]
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        for c in comments or []:
            fh.write(f"-- {c}\n")
        fh.write(f"{keyword}\n")
        fh.write("\n".join(lines))
        fh.write("\n/\n")


def read_grdecl(path: str, keyword: str) -> np.ndarray:
    """Read the record of ``keyword`` from a GRDECL file as a flat float array (natural order).

    Understands ``--`` comments and ``N*value`` repeats. Used to verify exported files.
    """
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        text = re.sub(r"--[^\n]*", "", fh.read())
    m = re.search(rf"(?m)^\s*{re.escape(keyword)}\s*$", text)
    if m is None:
        raise GridError(f"Keyword {keyword} not found in {os.path.basename(path)}.")
    end = text.find("/", m.end())
    if end < 0:
        raise GridError(f"Keyword {keyword} in {os.path.basename(path)} is not terminated by '/'.")
    tokens = text[m.end() : end].split()
    if not any("*" in t for t in tokens):
        return np.asarray(tokens, dtype=np.float64)
    counts = np.ones(len(tokens), dtype=np.int64)
    vals = np.empty(len(tokens), dtype=np.float64)
    for i, t in enumerate(tokens):
        if "*" in t:
            n, v = t.split("*", 1)
            counts[i] = int(n)
            vals[i] = float(v)
        else:
            vals[i] = float(t)
    return np.repeat(vals, counts)


# ------------------------------------------------------------ what to write
def keyword_arrays(grid: GridModel, roles: dict[str, Any], overrides: dict[str, tuple[np.ndarray, str]] | None = None) -> dict[str, dict]:
    """The array to write for every keyword of the property set, with notes on how it was filled.

    ``overrides`` maps a keyword to ``(values, note)`` replacing the property's values (the
    SWATINIT written in a mode other than unchanged)."""
    overrides = overrides or {}
    act = grid.active
    out: dict[str, dict] = {}
    for kw in ORDER:
        src = roles.get(kw)
        note = ""
        if kw == "PERMY" and src is None and roles.get("PERMX"):
            src, note = roles["PERMX"], "copy of PERMX"
        if src is None:
            continue
        integer = kw in INTEGER
        fill = 1 if kw in REGION_ROLES else 0
        if kw == "NTG" and not isinstance(src, str):
            values = np.where(act, float(src), 0.0)
            defined = act.copy()
            source = f"constant {float(src):g}"
        else:
            prop = grid.prop(src)
            v = prop.values
            if kw in overrides:
                v, note = overrides[kw]
            defined = act & np.isfinite(v)
            if kw == "ACTNUM":
                values = (defined & (v != 0)).astype(np.float64)
                defined = np.ones(grid.dims, dtype=bool)
            else:
                values = np.where(defined, v, fill).astype(np.float64)
            source = prop.name
        out[kw] = {
            "values": values, "defined": defined, "integer": integer, "source": source, "note": note,
            "nUndefinedActive": int((act & ~defined).sum()),
        }
    return out


DATUM_DEPTH = "<DATUM_DEPTH>"
DATUM_PRESSURE = "<DATUM_PRESSURE>"


def _datum(datum: Any, i: int) -> dict:
    """Datum of EQUIL region ``i`` (1-based) from one dict for all regions or a list in EQLNUM order."""
    if isinstance(datum, (list, tuple)):
        d = datum[i - 1] if i - 1 < len(datum) else None
    else:
        d = datum
    return d if isinstance(d, dict) else {}


def equil_records(contacts: ContactModel, datum: Any = None, model_top: float | None = None) -> list[dict]:
    """One EQUIL record per fluid region (= EQLNUM value, Default first), consistent with heights
    measured from the FWL.

    Items: 1 datum depth, 2 datum pressure (bar), 3 the free-water level as the water contact with
    4 Pcow = 0 there, so the simulator's capillary pressure is zero exactly where the saturation-
    height function has zero height; 5 GOC with 6 Pcgo = 0 (no gas cap: a depth above the model);
    7, 8 defaulted (no RSVD / RVVD tables); 9 = 0: initialise on the block centre. Item 9 matters
    with SWATINIT: OPM's default (-5) re-integrates the SWATINIT-scaled curve over ten sub-layers
    per cell, which changes the honoured saturation again (a cell average would be averaged
    twice); with 0 the cell gets SWATINIT itself.

    ``datum`` (``{depth, pressure}``, or a list of them in EQLNUM order) fills items 1 and 2; what
    is not given is written as a placeholder (``<DATUM_DEPTH>`` / ``<DATUM_PRESSURE>``) and the
    record is marked incomplete: the deck will not load until it is replaced.
    """
    rows = []
    for i, r in enumerate(contacts.resolved(), start=1):
        if r.fwl is None:
            rows.append({"eqlnum": i, "region": r.name, "record": None, "complete": False, "note": "no free-water level"})
            continue
        d = _datum(datum, i)
        depth = f"{float(d['depth']):.2f}" if d.get("depth") is not None else DATUM_DEPTH
        pres = f"{float(d['pressure']):.3f}" if d.get("pressure") is not None else DATUM_PRESSURE
        if r.hydrocarbon == "gas":
            goc, note = f"{r.fwl:.2f}", "gas-water: GOC set at the gas-water contact (no oil leg)"
        elif r.goc is not None:
            goc, note = f"{r.goc:.2f}", "oil with a gas cap"
        else:
            above = math.floor(model_top) - 10.0 if model_top is not None and math.isfinite(model_top) else r.fwl - 1000.0
            goc, note = f"{min(above, r.fwl - 1.0):.2f}", "no gas cap: GOC put above the top of the model"
        missing = [n for n, v in (("datum depth", depth), ("datum pressure", pres)) if v.startswith("<")]
        if missing:
            note += "; supply the " + " and ".join(missing)
        record = f"{depth} {pres} {r.fwl:.2f} 0.0 {goc} 0.0 1* 1* 0 /"
        rows.append({"eqlnum": i, "region": r.name, "record": record, "complete": not missing, "note": note})
    return rows


J_FIRST_SWN = 1.0e-3  # the J power law is infinite at Swirr; the table's first row uses J at Sw* = 0.001


def j_tables(model: SaturationModel | None, contacts: ContactModel, n_rows: int = 20) -> dict | None:
    """J(Sw) tables of a Leverett-J model, one per rock type (numbered like the 'rockTypes' SATNUM of
    the property calculator), for the capillary-pressure column of SWOF / SWFN under JFUNC. None
    for other function types.

    Each table starts at the rock type's Swirr - the table's connate saturation, which the
    simulator also uses as SWL when no SWL array is given - with the J value at Sw* = 0.001 (a
    large, finite stand-in for the infinite J at Swirr), then Sw* = 0.05 ... 1 in ``n_rows`` steps;
    J at Sw = 1 is the entry value. A SWATINIT from the same model is never below Swirr, so the
    simulator does not raise it.

    The tables hold the *oil-leg* (or only) function of each rock type; gas-leg functions of a
    model split by fluid are listed in ``gasLegNotWritten`` (JFUNC WATER scales the water-oil
    curve only). With JFUNC the simulator computes
    ``Pc = J * ST * sqrt(PORO / PERM) * 0.318316`` (METRIC); ``ST`` must therefore be the same
    ``sigma cos(theta)`` the model was fitted with.
    """
    if model is None or model.function != "leverett_j":
        return None
    tables = []
    seen: set[int] = set()
    number = 0
    for g in sorted(model.groups, key=lambda g: (g.code, g.fluid == "gas")):
        if g.code in seen:
            continue
        seen.add(g.code)
        number += 1
        if g.params is None:
            tables.append({"satnum": number, "label": g.label, "rows": None, "swl": None,
                           "note": f"constant Sw = {g.constant:g}; no curve"})
            continue
        a, b, swirr = g.params["a"], g.params["b"], g.params["swirr"]
        swn = np.r_[J_FIRST_SWN, np.linspace(0.0, 1.0, n_rows + 1)[1:]]
        sw = swirr + (1 - swirr) * swn
        sw[0] = swirr
        j = np.power(swn / a, 1.0 / b)
        tables.append({"satnum": number, "label": g.label, "rows": [[float(s_), float(v)] for s_, v in zip(sw, j)],
                       "swl": float(swirr),
                       "note": f"Sw* = {a:.6g} J^{b:.6g}, Swirr = {swirr:g}; first row Sw = Swirr (J at Sw* = "
                               f"{J_FIRST_SWN:g}), J at Sw = 1 is the entry value"})
    gas = [g.label for g in model.groups if g.fluid == "gas"]
    default = contacts.resolved()[0]
    return {"sigmaCosOw": default.sigmaCosOw, "sigmaCosGw": default.sigmaCosGw,
            "keyword": f"JFUNC\n WATER {default.sigmaCosOw:g} 1* 0.5 0.5 XY /", "tables": tables,
            "gasLegNotWritten": gas}


# ------------------------------------------------------------------- export
def _xtgeo_locked(fn):
    """Run ``fn`` holding the xtgeo lock (xtgeo's core is not thread-safe; see grid.model)."""

    @functools.wraps(fn)
    def wrapper(*a, **k):
        with XTGEO_LOCK:
            return fn(*a, **k)

    return wrapper


@_xtgeo_locked
def export_model(
    grid: GridModel,
    contacts: ContactModel | None,
    properties: dict | None,
    folder: str,
    formats: list[str] | None = None,
    geometry: bool = True,
    saturation_model: SaturationModel | None = None,
    title: str | None = None,
    swatinit_mode: str = "conserve",
    equil_datum: Any = None,
    sw_kind: str = "auto",
) -> dict:
    """Write the property set to ``folder`` (see the module docstring) and verify the files.

    ``swatinit_mode``: how SWATINIT is written (see simready/simulator.py). ``equil_datum``:
    ``{depth, pressure}`` (or a list per EQLNUM) for the EQUIL records.
    """
    xtgeo = require_xtgeo()
    formats = [f.lower() for f in (formats or FORMATS)]
    bad = [f for f in formats if f not in FORMATS]
    if bad or not formats:
        raise GridError(f"formats must be chosen from {', '.join(FORMATS)}.")
    roles = normalise_roles(grid, properties)
    swatinit = None
    overrides = {}
    if roles.get("SWATINIT") and contacts is not None:
        floor = grid.prop(roles["SWL"]).values if roles.get("SWL") else table_swl(
            grid, saturation_model, grid.prop(roles["PERMX"]).values if roles.get("PERMX") else None)
        swatinit = swatinit_for_export(grid, contacts, roles["SWATINIT"], roles.get("PORO"), roles.get("NTG"),
                                       swatinit_mode, floor, sw_kind, saturation_model)
        overrides["SWATINIT"] = (swatinit["values"], f"written as '{swatinit_mode}'")
        if roles.get("PORO"):
            from .volumetrics import cell_volumes

            pv = pore_volumes(grid, grid.prop(roles["PORO"]).values,
                              grid.prop(roles["NTG"]).values if isinstance(roles.get("NTG"), str) else roles.get("NTG"))
            tool = cell_volumes(grid, contacts, roles["PORO"], roles.get("NTG"), roles["SWATINIT"], None, "partial",
                                swatinit["kind"])["hcpv"]
            simv = simulator_volumes(grid, contacts, pv, swatinit["values"], floor)
            swatinit["simulator"] = compare_by_region(contacts, simv["region"], grid.active, tool, simv["hcpv"],
                                                      simv["ignored"], simv["raised"], pv, swatinit["values"])
        else:
            swatinit["simulator"] = None
    arrays = keyword_arrays(grid, roles, overrides)
    if not arrays:
        raise GridError("Nothing to export: assign at least a porosity and a permeability.")
    undefined = {kw: a["nUndefinedActive"] for kw, a in arrays.items() if a["nUndefinedActive"]}
    if undefined:
        raise GridError(
            "Cannot export: undefined values in active cells ("
            + ", ".join(f"{kw}: {n}" for kw, n in undefined.items())
            + "). Fill them or switch the cells off with an ACTNUM mask first."
        )
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    files: list[dict] = []
    nc, nr, nl = grid.dims
    header = [f"LogAtlas export {stamp} - grid {grid.name} ({nc} x {nr} x {nl}), METRIC units"]

    if "grdecl" in formats:
        edir = os.path.join(folder, "eclipse")
        os.makedirs(edir, exist_ok=True)
        if geometry:
            path = os.path.join(edir, "GRID.grdecl")
            grid.xgrid.to_file(path, fformat="grdecl")
            files.append({"file": "eclipse/GRID.grdecl", "format": "grdecl", "keywords": ["SPECGRID", "COORD", "ZCORN", "ACTNUM"],
                          "section": "GRID", "source": "grid geometry", "note": "", "verified": None})
        for kw, a in arrays.items():
            path = os.path.join(edir, f"{kw}.grdecl")
            write_grdecl(path, kw, a["values"], a["integer"],
                         [*header, f"{kw}: {DESCRIPTIONS[kw]}; from {a['source']}" + (f" ({a['note']})" if a["note"] else "")])
            back = read_grdecl(path, kw)
            want = a["values"].ravel(order="F")
            want = np.round(want) if a["integer"] else want.astype(np.float32).astype(np.float64)
            ok = back.size == want.size and bool(np.allclose(back, want, rtol=2e-6, atol=1e-12))
            files.append({
                "file": f"eclipse/{kw}.grdecl", "format": "grdecl", "keywords": [kw], "section": SECTIONS[kw],
                "source": a["source"], "note": a["note"], "verified": ok, "nValues": int(back.size),
                "min": float(back.min()), "max": float(back.max()),
                "activeMean": float(want[grid.active.ravel(order="F")].mean()),
            })
    if "roff" in formats:
        rdir = os.path.join(folder, "roff")
        os.makedirs(rdir, exist_ok=True)
        if geometry:
            grid.xgrid.to_file(os.path.join(rdir, "GRID.roff"), fformat="roff")
            files.append({"file": "roff/GRID.roff", "format": "roff", "keywords": ["GRID"], "section": "GRID",
                          "source": "grid geometry", "note": "", "verified": None})
        for kw, a in arrays.items():
            path = os.path.join(rdir, f"{kw}.roff")
            mask = ~(grid.active & a["defined"])
            if a["integer"]:
                data = np.ma.masked_array(np.round(a["values"]).astype(np.int32), mask=mask)
                src = grid.props.get(a["source"])
                codes = {int(k): str(v) for k, v in (src.codes.items() if src is not None else [])} or None
                gp = xtgeo.GridProperty(grid.xgrid, name=kw, values=data, discrete=True, codes=codes)
            else:
                gp = xtgeo.GridProperty(grid.xgrid, name=kw, values=np.ma.masked_array(a["values"], mask=mask), discrete=False)
            gp.to_file(path, fformat="roff", name=kw)
            back = xtgeo.gridproperty_from_file(path, fformat="roff", name=kw, grid=grid.xgrid)
            got = np.ma.filled(back.values.astype(np.float64), np.nan)
            keep = ~mask
            ok = bool(np.allclose(got[keep], a["values"][keep], rtol=2e-6, atol=1e-12))
            files.append({"file": f"roff/{kw}.roff", "format": "roff", "keywords": [kw], "section": SECTIONS[kw],
                          "source": a["source"], "note": a["note"], "verified": ok, "nValues": int(keep.sum())})

    top = float(np.nanmin(grid.Z[grid.active][:, :4])) if grid.active.any() else None
    equil = equil_records(contacts, equil_datum, top) if contacts is not None else []
    jt = j_tables(saturation_model, contacts) if contacts is not None else None
    if "grdecl" in formats:
        edir = os.path.join(folder, "eclipse")
        if equil:
            with open(os.path.join(edir, "EQUIL.inc"), "w", encoding="ascii", newline="\n") as fh:
                fh.write(_equil_text(equil, header))
            complete = all(e["complete"] for e in equil)
            files.append({"file": "eclipse/EQUIL.inc", "format": "grdecl", "keywords": ["EQUIL"], "section": "SOLUTION",
                          "source": "fluid contacts", "verified": None,
                          "note": "" if complete else f"template: replace {DATUM_DEPTH} / {DATUM_PRESSURE}"})
        if jt:
            with open(os.path.join(edir, "JFUNC.inc"), "w", encoding="ascii", newline="\n") as fh:
                fh.write("\n".join(f"-- {c}" for c in [*header, "GRID section. Needs ENDSCALE in RUNSPEC.",
                                                       "ST = sigma*cos(theta) the model was fitted with (dyne/cm = mN/m)."]))
                fh.write("\n" + jt["keyword"] + "\n")
            with open(os.path.join(edir, "JTABLES.txt"), "w", encoding="ascii", newline="\n") as fh:
                fh.write(_jtables_text(jt, header))
            files.append({"file": "eclipse/JFUNC.inc", "format": "grdecl", "keywords": ["JFUNC"], "section": "GRID",
                          "source": "saturation-height model", "verified": None, "note": ""})
            files.append({"file": "eclipse/JTABLES.txt", "format": "grdecl", "keywords": [], "section": "PROPS",
                          "source": "saturation-height model", "verified": None,
                          "note": "data to merge into SWOF / SWFN, not an include"})
    index_path = os.path.join(folder, "INCLUDES.txt")
    with open(index_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_index_text(grid, roles, files, equil, jt, title, stamp, swatinit))
    return {
        "folder": folder,
        "index": index_path,
        "files": files,
        "properties": roles,
        "equil": equil,
        "jFunction": jt,
        "swatinit": None if swatinit is None else {k: v for k, v in swatinit.items() if k != "values"},
        "handedness": getattr(grid.xgrid, "ijk_handedness", None),
        "verified": all(f["verified"] is not False for f in files),
    }


def _equil_text(equil: list[dict], header: list[str]) -> str:
    out = [f"-- {c}" for c in header] + [
        "-- SOLUTION section. One record per EQLNUM region (EQLDIMS item 1 >= number of records).",
        "-- Items: 1 datum depth (m)  2 datum pressure (bar)  3 water contact = the free-water level (m)",
        "--        4 Pcow there (0: Pc = 0 at the FWL, as in the saturation-height model)  5 GOC (m)  6 Pcgo",
        "--        7 RSVD / PBVD table (1* = none)  8 RVVD / PDVD table (1* = none)",
        "--        9 = 0: initialise on the block centre. With SWATINIT this makes each cell take SWATINIT itself;",
        "--          a negative value (OPM default -5) re-integrates the SWATINIT-scaled curve over sub-layers.",
    ]
    if not all(e["complete"] for e in equil):
        out.append(f"-- TEMPLATE: replace {DATUM_DEPTH} and {DATUM_PRESSURE} (the deck will not load until you do).")
    out.append("EQUIL")
    for e in equil:
        rec = e["record"] or "<NO_FREE_WATER_LEVEL> /"
        out.append(f" {rec}  -- {e['eqlnum']}: {e['region']}; {e['note']}")
    return "\n".join(out) + "\n"


def _jtables_text(jt: dict, header: list[str]) -> str:
    out = [f"-- {c}" for c in header] + [
        "-- Leverett J(Sw) per rock type (SATNUM numbering of the 'rockTypes' region recipe).",
        "-- NOT an include: SWOF / SWFN rows need relative-permeability columns, which a saturation-height model",
        "-- does not define. Merge the two columns into your tables: Sw -> column 1, J -> the Pc column",
        "-- (SWOF column 4, SWFN column 3), with JFUNC in the GRID section so that the column is read as J.",
        "-- The first row is Sw = Swirr, the table's connate saturation (SWL when no SWL array is given).",
    ]
    if jt.get("gasLegNotWritten"):
        out.append("-- Gas-leg functions not represented (JFUNC WATER scales the water-oil curve only): "
                   + ", ".join(jt["gasLegNotWritten"]))
    for t in jt["tables"]:
        out.append(f"-- SATNUM {t['satnum']}: {t['label']} - {t['note']}")
        if t["rows"]:
            out.append("--        Sw              J")
            out += [f"   {sw:10.6f} {j:14.6g}" for sw, j in t["rows"]]
            out.append("/")
    return "\n".join(out) + "\n"


def _index_text(grid: GridModel, roles: dict, files: list[dict], equil: list[dict], jt: dict | None,
                title: str | None, stamp: str, swatinit: dict | None = None) -> str:
    nc, nr, nl = grid.dims
    out = [
        f"{title or 'Simulation property set'} - exported by LogAtlas, {stamp}",
        f"Grid: {grid.name}, {nc} x {nr} x {nl} cells, {int(grid.active.sum())} active. Units: METRIC (m, mD, fractions).",
        "Cell indices (I, J, K) are those of the loaded grid; values are in natural order (I fastest).",
        "",
        "Files",
        "-----",
    ]
    for f in files:
        if f["verified"] is None:
            status = "written by xtgeo" if f["source"] == "grid geometry" else "text"
        else:
            status = {True: "verified", False: "VERIFICATION FAILED"}[f["verified"]]
        out.append(f"{f['file']:<28} {f['section']:<8} {', '.join(f['keywords']):<28} from {f['source']}"
                   + (f" ({f['note']})" if f["note"] else "") + f"  [{status}]")
    needs_endscale = bool(jt) or bool(roles.get("SWL")) or bool(roles.get("SWATINIT"))
    out += ["", "RUNSPEC context", "---------------"]
    if needs_endscale:
        out += ["ENDSCALE",
                "-- end-point scaling: required by JFUNC and by a per-cell SWL array (OPM keyword definitions); SWATINIT",
                "-- works by scaling each cell's capillary-pressure curve, so keep ENDSCALE whenever these files are used."]
    if equil:
        out.append(f"-- EQLDIMS item 1 >= {len(equil)} (EQUIL records written).")
    if jt:
        out.append(f"-- TABDIMS item 1 (NTSFUN) >= {len(jt['tables'])} (J tables, one per rock type).")
    grdecl = [f for f in files if f["format"] == "grdecl" and f["keywords"]]
    if grdecl:
        out += ["", "Eclipse / OPM Flow deck fragments", "---------------------------------"]
        for section in ("GRID", "PROPS", "REGIONS", "SOLUTION"):
            here = [f for f in grdecl if f["section"] == section]
            if not here:
                continue
            out.append(f"-- {section} section")
            for f in here:
                out += ["INCLUDE", f" '{f['file']}' /"]
            out.append("")
        if roles.get("NTG") is None:
            out.append("-- No NTG keyword: porosity and permeability are net (effective) values, N/G = 1.")
    if roles.get("SWATINIT") and swatinit is not None:
        out += ["", "Initial water saturation (SWATINIT) and what the simulator will initialise", "-" * 74]
        out += [f"-- {line}" for line in _wrap(swatinit["note"])]
        out += [
            "-- The simulator honours SWATINIT once per cell, at the cell centre, by scaling that cell's water-oil",
            "-- capillary-pressure curve; where the centre is at or below the EQUIL water contact (here the FWL) it",
            "-- ignores SWATINIT (Sw = 1), and where SWATINIT is below SWL it uses SWL. EQUIL item 9 = 0 keeps the",
            "-- honoured value. Limit extreme scaling with PPCWMAX only after checking where it bites (it changes",
            "-- the initial water volume; not included in the numbers below).",
        ]
        cmp_ = swatinit.get("simulator")
        if cmp_:
            t = cmp_["total"]
            rel = "" if t["relative"] is None else f" ({t['relative']:+.3%})"
            out.append(f"-- Hydrocarbon pore volume: LogAtlas {t['hcpvTool']:.6g} rm3; simulator-equivalent from this SWATINIT "
                       f"{t['hcpvSimulator']:.6g} rm3{rel}.")
            for r in cmp_["byRegion"]:
                rr = "" if r["relative"] is None else f" ({r['relative']:+.3%})"
                out.append(f"--   {r['region']}: LogAtlas {r['hcpvTool']:.6g}, simulator {r['hcpvSimulator']:.6g}{rr}")
            if swatinit["mode"] == "conserve":
                out.append("-- 'conserve' is the default because it is the mode whose simulated volumes match the volumes "
                           "LogAtlas reports.")
            out.append("-- Compare with the initial fluid in place the simulator reports (PRT file) before relying on either.")
    if equil:
        out += ["", "Equilibration (SOLUTION section): eclipse/EQUIL.inc", "-" * 51]
        if not all(e["complete"] for e in equil):
            out.append(f"-- TEMPLATE: the datum depth and pressure are not known to LogAtlas; replace {DATUM_DEPTH} and "
                       f"{DATUM_PRESSURE} in eclipse/EQUIL.inc (the deck will not load until you do).")
        out += ["-- datum depth, datum pressure, water contact = FWL (Pcow = 0 there), Pcow, GOC, Pcgo, RSVD, RVVD, item 9",
                "-- item 9 = 0: block-centre initialisation, so every cell takes SWATINIT itself (OPM's default -5",
                "-- re-integrates the SWATINIT-scaled curve over sub-layers and would change it).",
                "EQUIL"]
        for e in equil:
            out.append(f" {e['record'] or '<NO_FREE_WATER_LEVEL> /':<60} -- {e['eqlnum']}: {e['region']}; {e['note']}")
    if jt:
        out += ["", "Leverett J-function: eclipse/JFUNC.inc (GRID) and eclipse/JTABLES.txt", "-" * 70,
                "-- With JFUNC the capillary-pressure column of SWOF / SWFN holds J (dimensionless):",
                "--   Pc[bar] = J * ST[dyne/cm] * sqrt(PORO / PERM[mD]) * 0.318316",
                "-- ST below is sigma*cos(theta) of the fitted model, so the tables and SWATINIT agree.",
                jt["keyword"],
                "-- JTABLES.txt is data, not an include: SWOF / SWFN need relative-permeability columns the",
                "-- saturation-height model does not have. Merge Sw and J into your own tables; each table starts",
                "-- at the rock type's Swirr (its connate Sw).", ""]
        if jt.get("gasLegNotWritten"):
            out.append("-- Gas-leg functions not represented: " + ", ".join(jt["gasLegNotWritten"]))
        for t in jt["tables"]:
            out.append(f"-- SATNUM {t['satnum']}: {t['label']} - {t['note']}")
    return "\n".join(out) + "\n"


def _wrap(text: str, width: int = 100) -> list[str]:
    import textwrap

    return textwrap.wrap(text, width)
