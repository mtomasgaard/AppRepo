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
``<folder>/INCLUDES.txt``
    The index: which file holds which keyword, the deck section it belongs to,
    paste-ready INCLUDE statements, the EQUIL records that match the fluid
    contacts, and - for a J-function model - the JFUNC keyword and J(Sw)
    tables per saturation region.

Every GRDECL file is read back after writing and compared with what was meant
to be written (count, sum, min, max); the result is reported per file.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any

import numpy as np

from ..grid.model import GridError, GridModel, require_xtgeo
from ..saturation.contacts import ContactModel
from ..saturation.model import SaturationModel
from .checks import REGION_ROLES, normalise_roles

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
def keyword_arrays(grid: GridModel, roles: dict[str, Any]) -> dict[str, dict]:
    """The array to write for every keyword of the property set, with notes on how it was filled."""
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


def equil_records(contacts: ContactModel) -> list[dict]:
    """One EQUIL record per fluid region, consistent with heights measured from the FWL.

    Item 3 is entered as the free-water level with item 4 (Pcow there) = 0, so
    the simulator's capillary pressure is zero exactly where the saturation-
    height function has zero height. Without a gas cap the GOC is put above
    the model (item 5 = 0 depth is replaced by the user); datum depth and
    pressure are left defaulted for the reservoir engineer.
    """
    rows = []
    for i, r in enumerate(contacts.resolved(), start=1):
        if r.fwl is None:
            rows.append({"eqlnum": i, "region": r.name, "record": None, "note": "no free-water level"})
            continue
        if r.hydrocarbon == "gas":
            record = f"1* 1* {r.fwl:.2f} 0.0 {r.fwl:.2f} 0.0 /"
            note = "gas-water: GOC set at the gas-water contact (no oil leg)"
        elif r.goc is not None:
            record = f"1* 1* {r.fwl:.2f} 0.0 {r.goc:.2f} 0.0 /"
            note = "datum depth and pressure to be filled in"
        else:
            record = f"1* 1* {r.fwl:.2f} 0.0 1* 0.0 /"
            note = "no gas cap: set the GOC (item 5) above the top of the model"
        rows.append({"eqlnum": i, "region": r.name, "record": record, "note": note})
    return rows


def j_tables(model: SaturationModel | None, contacts: ContactModel, n_rows: int = 20) -> dict | None:
    """J(Sw) tables of a Leverett-J model, one per rock type, for the capillary-pressure column
    of SWOF / SWFN under the JFUNC keyword. None for other function types.

    The tables hold the *oil-leg* (or only) function of each rock type. With
    JFUNC the simulator computes ``Pc = J * ST * sqrt(PORO / PERM) * 0.318316`` (METRIC);
    ``ST`` must therefore be the same ``sigma cos(theta)`` the model was fitted with.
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
            tables.append({"satnum": number, "label": g.label, "rows": None, "note": f"constant Sw = {g.constant:g}; no curve"})
            continue
        a, b, swirr = g.params["a"], g.params["b"], g.params["swirr"]
        swn = np.linspace(0.0, 1.0, n_rows + 1)[1:]
        sw = swirr + (1 - swirr) * swn
        j = np.power(swn / a, 1.0 / b)
        tables.append({"satnum": number, "label": g.label, "rows": [[float(s), float(v)] for s, v in zip(sw, j)],
                       "note": f"Sw* = {a:.6g} J^{b:.6g}, Swirr = {swirr:g}; J at Sw = 1 is the entry value"})
    default = contacts.resolved()[0]
    return {"sigmaCosOw": default.sigmaCosOw, "sigmaCosGw": default.sigmaCosGw,
            "keyword": f"JFUNC\n WATER {default.sigmaCosOw:g} 1* 0.5 0.5 XY /", "tables": tables}


# ------------------------------------------------------------------- export
def export_model(
    grid: GridModel,
    contacts: ContactModel | None,
    properties: dict | None,
    folder: str,
    formats: list[str] | None = None,
    geometry: bool = True,
    saturation_model: SaturationModel | None = None,
    title: str | None = None,
) -> dict:
    """Write the property set to ``folder`` (see the module docstring) and verify the files."""
    xtgeo = require_xtgeo()
    formats = [f.lower() for f in (formats or FORMATS)]
    bad = [f for f in formats if f not in FORMATS]
    if bad or not formats:
        raise GridError(f"formats must be chosen from {', '.join(FORMATS)}.")
    roles = normalise_roles(grid, properties)
    arrays = keyword_arrays(grid, roles)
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

    equil = equil_records(contacts) if contacts is not None else []
    jt = j_tables(saturation_model, contacts) if contacts is not None else None
    index_path = os.path.join(folder, "INCLUDES.txt")
    with open(index_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(_index_text(grid, roles, files, equil, jt, title, stamp))
    return {
        "folder": folder,
        "index": index_path,
        "files": files,
        "properties": roles,
        "equil": equil,
        "jFunction": jt,
        "handedness": getattr(grid.xgrid, "ijk_handedness", None),
        "verified": all(f["verified"] is not False for f in files),
    }


def _index_text(grid: GridModel, roles: dict, files: list[dict], equil: list[dict], jt: dict | None,
                title: str | None, stamp: str) -> str:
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
        status = {True: "verified", False: "VERIFICATION FAILED", None: "written by xtgeo"}[f["verified"]]
        out.append(f"{f['file']:<28} {f['section']:<8} {', '.join(f['keywords']):<28} from {f['source']}"
                   + (f" ({f['note']})" if f["note"] else "") + f"  [{status}]")
    grdecl = [f for f in files if f["format"] == "grdecl"]
    if grdecl:
        out += ["", "Eclipse / OPM Flow deck fragments", "---------------------------------"]
        for section in ("GRID", "PROPS", "REGIONS"):
            here = [f for f in grdecl if f["section"] == section]
            if not here:
                continue
            out.append(f"-- {section} section")
            for f in here:
                out += ["INCLUDE", f" '{f['file']}' /"]
            out.append("")
        if roles.get("NTG") is None:
            out.append("-- No NTG keyword: porosity and permeability are net (effective) values, N/G = 1.")
        if roles.get("SWATINIT"):
            out += [
                "-- SWATINIT: the simulator scales the water capillary-pressure curve of every cell so that",
                "-- equilibration reproduces this saturation. It is ignored below the contact, and cells",
                "-- with SWATINIT = 1 above the contact keep the unscaled curve. Limit extreme scaling with",
                "-- PPCWMAX only after checking where it bites (it changes the initial water volume).",
            ]
    if equil:
        out += ["", "Equilibration (SOLUTION section), one record per EQLNUM region", "-- EQUIL",
                "-- datum depth, datum pressure, WOC (free-water level, Pcow = 0 there), Pcow, GOC, Pcgo"]
        for e in equil:
            out.append(f" {e['record'] or '-- (no free-water level)':<44} -- {e['eqlnum']}: {e['region']}; {e['note']}")
    if jt:
        out += ["", "Leverett J-function (PROPS / GRID sections)", "-------------------------------------------",
                "-- With JFUNC the capillary-pressure column of SWOF / SWFN holds J (dimensionless):",
                "--   Pc[bar] = J * ST[dyne/cm] * sqrt(PORO / PERM[mD]) * 0.318316",
                "-- ST below is sigma*cos(theta) of the fitted model, so the tables and SWATINIT agree.",
                jt["keyword"], ""]
        for t in jt["tables"]:
            out.append(f"-- SATNUM {t['satnum']}: {t['label']} - {t['note']}")
            if t["rows"]:
                out.append("--     Sw            J")
                out += [f"--   {sw:10.6f} {j:14.6g}" for sw, j in t["rows"]]
    return "\n".join(out) + "\n"
