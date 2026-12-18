"""LAS 1.2 / 2.0 reader (via lasio)."""

from __future__ import annotations

import io
import logging
import math
import re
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


def _read_fast(path: Path):
    """Header with lasio, the ~A data section with numpy's C parser: (las, 2-D array) or (None, None).

    lasio's pure-Python data reader takes ~85 % of a project's load time on large
    fields (about 3 us per value). The fast path is taken only for what it reads exactly
    like lasio: an unwrapped file whose data rows are plain numbers, one row per depth
    with one value per ~C curve; anything else (wrapped files, text columns, run-on
    numbers, decimal commas) returns (None, None) and goes through lasio unchanged.
    """
    import lasio

    try:
        raw = path.read_bytes()
    except OSError:
        return None, None
    text = raw.decode("utf-8", errors="replace") if b"\x00" not in raw else None
    if text is None:
        return None, None
    m = _DATA_RE.search(text)
    if m is None:
        return None, None
    try:
        las = lasio.read(text[: m.start()], ignore_header_errors=True, ignore_data=True, mnemonic_case="preserve")
    except Exception:  # noqa: BLE001 - let the full reader report it
        return None, None
    try:
        wrap = str(las.well["WRAP"].value).strip().upper() if "WRAP" in las.well else "NO"
    except Exception:  # noqa: BLE001
        wrap = "NO"
    if wrap.startswith("Y") or not las.curves:
        return None, None
    body = text[m.end():]
    n = len(las.curves)
    try:
        data = np.loadtxt(io.StringIO(body), dtype=float, comments="#", ndmin=2)
    except ValueError:
        return None, None
    if data.size == 0:
        data = np.zeros((0, n))
    if data.shape[1] != n:
        return None, None
    return las, data


_DATA_RE = re.compile(r"^[ \t]*~A[^\r\n]*\r?\n", re.IGNORECASE | re.MULTILINE)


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
    las, data = _read_fast(path)
    if las is None:  # wrapped, irregular or non-numeric data section: lasio's own parser
        las = lasio.read(str(path), ignore_header_errors=True, engine="normal", mnemonic_case="preserve")
        data = None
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
    md = np.asarray(las.index if data is None else data[:, 0], dtype=float)
    to_m = 0.3048 if depth_unit.rstrip(".") in _FEET else 1.0
    md = md * to_m
    null = None
    try:
        null = float(las.well["NULL"].value)
    except (KeyError, ValueError, TypeError):
        pass
    curves: dict[str, RawCurve] = {}
    for i, c in enumerate(las.curves[1:], start=1):
        if data is not None:
            v = data[:, i].copy()
        else:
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
