"""LAS 1.2 / 2.0 reader (via lasio)."""

from __future__ import annotations

import logging
import math
from pathlib import Path

import numpy as np

from .raw import RawCurve, RawWell, clean_well_name

log = logging.getLogger(__name__)

# Elevation of the depth reference above MSL, in order of preference.
_ELEVATION_KEYS = ("EKB", "KB", "ERKB", "RKB", "EDF", "DF", "EDFE", "EREF", "ELZ", "APD", "EPD", "EGL")
_X_KEYS = ("XCOORD", "X", "XWELL", "EAST", "EASTING", "XPOS", "UTMX", "XLOC")
_Y_KEYS = ("YCOORD", "Y", "YWELL", "NORTH", "NORTHING", "YPOS", "UTMY", "YLOC")
_FEET = {"F", "FT", "FEET", "FOOT", "'"}


def _header_value(las, keys: tuple[str, ...]) -> tuple[float | None, str, str]:
    """First numeric header value among ``keys`` in ~Well then ~Parameter sections."""
    for section in (las.well, las.params):
        items = {i.mnemonic.upper(): i for i in section}
        for k in keys:
            item = items.get(k)
            if item is None:
                continue
            try:
                v = float(str(item.value).strip().split()[0])
            except (ValueError, IndexError):
                continue
            if math.isfinite(v) and v not in (-999.25, -999.0, -9999.0):
                return v, k, (item.unit or "")
    return None, "", ""


def _header_text(las, keys: tuple[str, ...]) -> str:
    for k in keys:
        try:
            v = str(las.well[k].value).strip()
        except (KeyError, AttributeError):
            continue
        if v:
            return v
    return ""


def read_las(path: str | Path) -> RawWell:
    """Read one LAS file.

    * Well name from WELL (falls back to WBN/UWI and finally the file name).
    * Depth index is taken as MD; feet are converted to metres.
    * Reference elevation from EKB/KB/EDF/... (first non-zero one); a zero
      elevation such as ``ELZ = 0`` with ``PD = MSL`` is usually a placeholder
      and is ignored (the project loader then falls back to wellheads.csv or
      the picks' TVD/TVDSS pairs).
    * Wellhead X/Y only when the header carries plausible projected coordinates
      (|value| > 1000, i.e. not lat/long or a placeholder 0).
    * LAS NULL values and other -999 style sentinels become NaN.
    """
    import lasio

    path = Path(path)
    las = lasio.read(str(path), ignore_header_errors=True, engine="normal", mnemonic_case="preserve")
    if not las.curves:
        raise ValueError(f"{path.name}: no curves in ~C section")
    name = _header_text(las, ("WELL", "WBN", "UWI", "API")) or path.stem
    depth_unit = (las.curves[0].unit or "").strip()
    if not depth_unit:
        try:
            depth_unit = (las.well["STRT"].unit or "").strip()
        except KeyError:
            pass
    depth_unit = depth_unit.upper()
    md = np.asarray(las.index, dtype=float)
    to_m = 0.3048 if depth_unit.rstrip(".") in _FEET else 1.0
    md = md * to_m
    null = None
    try:
        null = float(las.well["NULL"].value)
    except (KeyError, ValueError, TypeError):
        pass
    curves: dict[str, RawCurve] = {}
    for c in las.curves[1:]:
        v = np.asarray(c.data, dtype=float)
        if v.dtype.kind != "f":
            continue
        v = v.copy()
        if null is not None:
            v[v == null] = np.nan
        v[np.isin(v, (-999.25, -999.0, -9999.0, -99999.0))] = np.nan
        mnem = c.mnemonic.split(":")[0].strip()  # lasio de-duplicates as "GR:1", "GR:2"
        if mnem in curves:
            mnem = c.mnemonic.replace(":", "_")
        curves[mnem] = RawCurve(v, unit=(c.unit or "").strip(), description=(c.descr or "").strip())

    kb = None
    elevations = []
    for k in _ELEVATION_KEYS:
        v, key, unit = _header_value(las, (k,))
        if v is not None:
            elevations.append((key, v * (0.3048 if unit.upper() in _FEET else 1.0)))
    nonzero = [e for e in elevations if e[0] != "EGL" and abs(e[1]) > 1e-6]
    if nonzero:  # a zero elevation (e.g. "ELZ 0, PD MSL") is too often a placeholder to trust
        kb = nonzero[0][1]

    x, _, xu = _header_value(las, _X_KEYS)
    y, _, yu = _header_value(las, _Y_KEYS)
    if x is None or y is None or abs(x) < 1000 or abs(y) < 1000:
        x = y = None
    else:
        f = 0.3048 if xu.upper() in _FEET else 1.0
        x, y = x * f, y * f

    rw = RawWell(name=clean_well_name(name), md=md, curves=curves, x=x, y=y, kb=kb, source=str(path))
    if to_m != 1.0:
        rw.notes.append(f"{path.name}: depth unit {depth_unit} converted to metres")
    rw.sort_and_dedupe()
    return rw
