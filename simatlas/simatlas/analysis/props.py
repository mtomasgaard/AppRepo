"""Property access: static, dynamic and derived cell properties, with units and kinds."""

from __future__ import annotations

import numpy as np

from ..store import Project, Run, StoreError

# derived properties: name -> (label, needs, function(get) -> array, unit, aggregate)
DERIVED = {
    "@HCPV": ("Oil pore volume", ("PORV", "SOIL"), lambda g: g("PORV") * g("SOIL"), "rm3", "sum"),
    "@GASPV": ("Gas pore volume", ("PORV", "SGAS"), lambda g: g("PORV") * g("SGAS"), "rm3", "sum"),
    "@WATPV": ("Water pore volume", ("PORV", "SWAT"), lambda g: g("PORV") * g("SWAT"), "rm3", "sum"),
    "@OILH": ("Oil column", ("PORV", "SOIL", "DX", "DY"), None, "m", "sum"),
}
INT_HINTS = ("NUM", "ZONE", "REGION", "FACIES", "ACTNUM")

_UNITS_METRIC = {
    "PRESSURE": "bar", "SWAT": "frac", "SGAS": "frac", "SOIL": "frac", "RS": "sm3/sm3", "RV": "sm3/sm3",
    "PORO": "frac", "NTG": "frac", "PERMX": "mD", "PERMY": "mD", "PERMZ": "mD", "PORV": "rm3",
    "DEPTH": "m", "TOPS": "m", "DX": "m", "DY": "m", "DZ": "m", "PBUB": "bar", "PDEW": "bar",
    "FIPOIL": "sm3", "FIPWAT": "sm3", "FIPGAS": "sm3", "SWATINIT": "frac", "SWL": "frac", "SWCR": "frac",
    "SGCR": "frac", "SWU": "frac", "SGU": "frac", "TEMP": "C",
}
_UNITS_FIELD = {**_UNITS_METRIC, "PRESSURE": "psia", "PERMX": "mD", "PORV": "rb", "DEPTH": "ft", "TOPS": "ft",
                "DX": "ft", "DY": "ft", "DZ": "ft", "RS": "mscf/stb", "RV": "stb/mscf", "PBUB": "psia",
                "PDEW": "psia", "FIPOIL": "stb", "FIPWAT": "stb", "FIPGAS": "mscf", "TEMP": "F"}
LABELS = {"PRESSURE": "Pressure", "SWAT": "Water saturation", "SGAS": "Gas saturation", "SOIL": "Oil saturation",
          "RS": "Solution GOR", "RV": "Vaporised OGR", "PORO": "Porosity", "NTG": "Net-to-gross",
          "PERMX": "Permeability X", "PERMY": "Permeability Y", "PERMZ": "Permeability Z", "PORV": "Pore volume",
          "DEPTH": "Cell depth", "FIPNUM": "FIP region", "SATNUM": "Saturation region", "ZONE": "Zone",
          "EQLNUM": "Equilibration region", "PVTNUM": "PVT region"}


def unit_of(project: Project, name: str) -> str:
    if name in DERIVED:
        return DERIVED[name][3]
    table = _UNITS_FIELD if project.units == "FIELD" else _UNITS_METRIC
    return table.get(name, "")


def is_integer(project: Project, name: str) -> bool:
    if name in DERIVED or name in ("PRESSURE", "SWAT", "SGAS", "SOIL"):
        return False
    try:
        a = project.static(name)
    except StoreError:
        return False
    return np.issubdtype(a.dtype, np.integer)


def default_agg(name: str) -> str:
    return DERIVED[name][4] if name in DERIVED else "mean"


def is_dynamic(project: Project, run: Run | None, name: str) -> bool:
    if name in DERIVED:
        return True
    return run is not None and name in run.dynamic_names()


def values(project: Project, run: Run | None, name: str, step: int, sl: slice | None = None) -> np.ndarray:
    """Cell values (active order) of a static, dynamic or derived property at ``step``; ``sl`` limits
    the read to a range of the active index (a set of layers)."""
    sl = slice(None) if sl is None else sl

    def get(n: str) -> np.ndarray:
        if run is not None and n in run.dynamic_names():
            return np.asarray(run.dynamic(n, step)[sl], dtype=np.float32)
        if n == "SOIL" and run is not None and "SWAT" in run.dynamic_names():
            sw = np.asarray(run.dynamic("SWAT", step)[sl], dtype=np.float32)
            sg = np.asarray(run.dynamic("SGAS", step)[sl], dtype=np.float32) if "SGAS" in run.dynamic_names() else 0.0
            return np.clip(1.0 - sw - sg, 0.0, 1.0)
        return np.asarray(project.static(n)[sl])

    if name in DERIVED:
        label, needs, fn, unit, agg = DERIVED[name]
        if name == "@OILH":
            # oil column height: oil pore volume per cell divided by the cell's map area (DX * DY)
            return (get("PORV") * get("SOIL") / np.maximum(get("DX") * get("DY"), 1e-6)).astype(np.float32)
        return fn(get).astype(np.float32)
    return get(name)


def history(project: Project, run: Run | None, name: str, cells) -> np.ndarray:
    """Values of ``cells`` (active indices) at every report step, shape (nsteps, ncells); a static
    property gives one row. One gather per array instead of one read per cell and step."""
    cells = np.asarray(cells, dtype=np.int64)
    dyn = run.dynamic_names() if run is not None else []

    def get(n: str) -> np.ndarray:
        if n in dyn:
            return np.asarray(run.dynamic_array(n)[:, cells], dtype=np.float32)
        if n == "SOIL" and "SWAT" in dyn:
            sg = get("SGAS") if "SGAS" in dyn else 0.0
            return np.clip(1.0 - get("SWAT") - sg, 0.0, 1.0)
        return np.asarray(project.static(n)[cells])[None, :]

    if name in DERIVED:
        if name == "@OILH":
            out = get("PORV") * get("SOIL") / np.maximum(get("DX") * get("DY"), 1e-6)
        else:
            out = DERIVED[name][2](get)
        out = np.asarray(out, dtype=np.float32)
        return np.broadcast_to(out, (max(out.shape[0], run.nsteps if run is not None else 1), len(cells)))
    return get(name)


def aggregate_rows(v: np.ndarray, how: str, w: np.ndarray | None = None) -> np.ndarray:
    """Aggregate each row of ``v`` (steps x cells, NaN = no value) the way the map does a column."""
    v = np.asarray(v, dtype=np.float64)
    ok = np.isfinite(v)
    any_ok = ok.any(axis=1)
    out = np.full(v.shape[0], np.nan)
    if v.shape[1] == 0:
        return out.astype(np.float32)
    z = np.where(ok, v, 0.0)
    if how == "mean":
        ww = np.where(ok, 1.0 if w is None else w[None, :], 0.0)
        out = (z * ww).sum(axis=1) / np.maximum(ww.sum(axis=1), 1e-12)
    elif how == "sum":
        out = z.sum(axis=1)
    elif how == "max":
        out = np.where(ok, v, -np.inf).max(axis=1)
    elif how == "min":
        out = np.where(ok, v, np.inf).min(axis=1)
    elif how == "bottom":
        idx = v.shape[1] - 1 - np.argmax(ok[:, ::-1], axis=1)
        out = v[np.arange(v.shape[0]), idx]
    else:  # top
        out = v[np.arange(v.shape[0]), np.argmax(ok, axis=1)]
    return np.where(any_ok, out, np.nan).astype(np.float32)


def available(project: Project, run: Run | None) -> list[dict]:
    """Every property the views can show, with label, unit and kind."""
    out = []
    dyn = run.dynamic_names() if run is not None else []
    stat = project.static_names()
    for n in dyn:
        out.append({"name": n, "label": LABELS.get(n, n), "unit": unit_of(project, n), "kind": "dynamic"})
    if run is not None and "SOIL" not in dyn and "SWAT" in dyn:
        out.append({"name": "SOIL", "label": LABELS["SOIL"], "unit": "frac", "kind": "dynamic"})
    have = set(dyn) | set(stat) | ({"SOIL"} if "SWAT" in dyn else set())
    for n, (label, needs, *_r) in DERIVED.items():
        if all(x in have for x in needs):
            out.append({"name": n, "label": label, "unit": DERIVED[n][3], "kind": "derived"})
    for n in stat:
        out.append({"name": n, "label": LABELS.get(n, n), "unit": unit_of(project, n),
                    "kind": "region" if is_integer(project, n) else "static"})
    return out
