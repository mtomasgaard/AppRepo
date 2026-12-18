"""Reading loosely formatted delimited text tables (CSV, TSV, whitespace).

Well data arrives as CSV exports from Petrel/RMS/Techlog/Excel with every
variation of delimiter, header case, unit rows and decimal commas. These
helpers read such a file into a DataFrame and find columns by role.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import numpy as np
import pandas as pd

NULL_VALUES = (-999.25, -999.0, -9999.0, -99999.0, -999.2500)

# Column roles: candidate header names, normalised (upper-case, alphanumerics only).
ROLES: dict[str, tuple[str, ...]] = {
    "well": ("WELL", "WELLNAME", "WELLBORE", "WELLBORENAME", "UWI", "BOREHOLE", "WELLID", "NAME", "WELLIDENTIFIER"),
    "md": ("MD", "DEPTH", "DEPT", "MDEPTH", "MEASUREDDEPTH", "DEPTHMD", "MDM", "TDEP", "DEPTHM", "MDRKB", "MDKB"),
    "pick": ("PICK", "PICKS", "TOP", "TOPS", "SURFACE", "HORIZON", "MARKER", "FORMATION", "SURFACENAME", "PICKNAME", "TOPNAME", "ZONE", "HORIZONNAME", "MARKERNAME"),
    "tvdss": ("TVDSS", "ZTVDSS", "TVDMSL", "TVDSSM", "SSTVD", "SUBSEA", "TVD_SS", "Z", "ZTVD"),
    "tvd": ("TVD", "TVDRKB", "TVDKB", "TVDM", "TVDDF"),
    "x": ("X", "XUTME", "EASTING", "UTMX", "XCOORD", "EAST", "XUTM", "XLOC", "XWELLHEAD"),
    "y": ("Y", "YUTMN", "NORTHING", "UTMY", "YCOORD", "NORTH", "YUTM", "YLOC", "YWELLHEAD"),
    "inc": ("INC", "INCL", "INCLINATION", "DEVI", "DEV", "ANGLE", "HOLEANGLE"),
    "azi": ("AZI", "AZIM", "AZIMUTH", "AZ", "HAZI", "AZIMUTHGN", "AZIGN", "DIRECTION"),
    "kb": ("KB", "RKB", "EKB", "ELEV", "ELEVATION", "KBELEV", "DF", "EDF", "DATUM", "ELZ"),
}


def norm(header: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(header).upper())


def find_column(columns, role: str, exclude: set[str] = frozenset()) -> str | None:
    """First column whose normalised name matches one of the role's candidates (in candidate order)."""
    normed = {norm(c): c for c in columns if c not in exclude}
    for cand in ROLES[role]:
        if cand in normed:
            return normed[cand]
    return None


def _sniff(text: str) -> str | None:
    """Delimiter of a text table: ',', ';', '\\t', '|' or None for whitespace."""
    lines = [ln for ln in text.splitlines()[:50] if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return ","
    best, best_score = None, 0.0
    for d in (",", ";", "\t", "|"):
        counts = [ln.count(d) for ln in lines]
        if min(counts) == 0:
            continue
        # consistent count across lines -> real delimiter
        score = min(counts) + (1.0 if len(set(counts)) == 1 else 0.0)
        if score > best_score:
            best, best_score = d, score
    return best


def read_table(path: str | Path) -> pd.DataFrame:
    """Read a delimited text table with a header row.

    Auto-detects the delimiter, skips '#' comment lines and a units row
    directly under the header (a row with no numbers in it), converts
    numeric-looking columns to float (decimal commas handled when ';' is the
    delimiter) and turns common null sentinels (-999.25, -999, -9999) into NaN.
    """
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    delim = _sniff(text)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return pd.DataFrame()
    body = "\n".join(lines)
    if delim is None:
        df = pd.read_csv(io.StringIO(body), sep=r"\s+", dtype=str, engine="python")
    else:
        df = pd.read_csv(io.StringIO(body), sep=delim, dtype=str, quoting=csv.QUOTE_MINIMAL, skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
    # drop a units row ("m, API, g/cc ...") right under the header
    if len(df) > 1:
        first = df.iloc[0].astype(str)
        if not any(_is_number(v, delim) for v in first) and any(_is_number(v, delim) for v in df.iloc[1].astype(str)):
            df = df.iloc[1:].reset_index(drop=True)
    for c in df.columns:
        col = df[c].astype(str).str.strip()
        if delim == ";":
            col = col.str.replace(",", ".", regex=False)
        num = pd.to_numeric(col.replace({"": None, "nan": None, "NaN": None}), errors="coerce")
        n_text = int((col.ne("") & col.str.lower().ne("nan") & df[c].notna()).sum())
        if n_text and num.notna().sum() >= 0.9 * n_text:
            vals = num.to_numpy(dtype=float, copy=True)
            vals[np.isin(vals, NULL_VALUES)] = np.nan
            df[c] = vals
        else:
            df[c] = df[c].where(df[c].notna(), None).map(lambda v: v.strip() if isinstance(v, str) else v)
    return df


def _is_number(v: str, delim: str | None) -> bool:
    s = v.strip()
    if delim == ";":
        s = s.replace(",", ".")
    try:
        float(s)
        return True
    except ValueError:
        return False


def numeric_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if pd.api.types.is_float_dtype(df[c]) or pd.api.types.is_integer_dtype(df[c])]
