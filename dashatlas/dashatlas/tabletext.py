"""Text tables the way people really save them: the separator, the decimal mark, the encoding and the dates.

The C# engine follows the same rules (csharp/DashAtlas.Core/Import), so a file gives the same columns
in both; tests/test_csharp_parity.py compares them.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path
from typing import Sequence

import numpy as np

_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_TIME = r"(?:[T ,]\s*(\d{1,2}):(\d{1,2})(?::(\d{1,2})(?:[.,](\d+))?)?\s*([AaPp][Mm])?\s*(Z|UTC|[+-]\d{2}:?\d{0,2})?)?"
_SEP = r"[-/., ]+"
_STYLES = {
    "year": re.compile(rf"(?P<y>\d{{4}}){_SEP}(?P<m>\d{{1,2}})(?:{_SEP}(?P<d>\d{{1,2}}))?{_TIME}", re.I),
    "day": re.compile(rf"(?P<d>\d{{1,2}}){_SEP}(?P<m>\d{{1,2}}){_SEP}(?P<y>\d{{4}}|\d{{2}}){_TIME}", re.I),
    "month": re.compile(rf"(?P<m>\d{{1,2}}){_SEP}(?P<d>\d{{1,2}}){_SEP}(?P<y>\d{{4}}|\d{{2}}){_TIME}", re.I),
    "name": re.compile(
        rf"(?:(?P<d>\d{{1,2}})[-/., ]*(?P<m>[a-z]{{3,}}){_SEP}(?P<y>\d{{4}}|\d{{2}})|(?P<m2>[a-z]{{3,}})[-/., ]*(?P<d2>\d{{1,2}}){_SEP}(?P<y2>\d{{4}}|\d{{2}})"
        rf"|(?P<m3>[a-z]{{3,}})[-/., ]*(?P<y3>\d{{4}})){_TIME}", re.I),
}
_EPOCH = date(1970, 1, 1).toordinal()


def _one(text: str, style: str) -> float:
    """ms since 1970 (a text with a zone is moved to UTC, one without is taken as written), or NaN"""
    m = _STYLES[style].fullmatch(text.strip())
    if not m:
        return np.nan
    g = m.groupdict()
    y, mon, d = (g.get("y") or g.get("y2") or g.get("y3"), g.get("m") or g.get("m2") or g.get("m3"), g.get("d") or g.get("d2") or "1")
    mon = _MONTHS.get(mon[:3].lower(), 0) if style == "name" else int(mon)
    year = int(y) if len(y) == 4 else (2000 if int(y) < 69 else 1900) + int(y)
    try:
        ms = (date(year, mon, int(d)).toordinal() - _EPOCH) * 86400_000.0
    except ValueError:
        return np.nan
    hh, mm, ss, frac, ap, zone = m.groups()[-6:]
    if hh is None:
        return ms
    h, mi, s = int(hh), int(mm), int(ss or 0)
    if ap:
        if not 1 <= h <= 12:
            return np.nan
        h = h % 12 + (12 if ap[0] in "Pp" else 0)
    if h > 23 or mi > 59 or s > 60:
        return np.nan
    off = 0
    if zone and zone[0] in "+-":
        z = zone[1:].replace(":", "")
        off = (-1 if zone[0] == "-" else 1) * (int(z[:2]) * 60 + int(z[2:] or 0))
    return float(round(ms + ((h * 60 + mi - off) * 60 + s + (float(f"0.{frac}") if frac else 0.0)) * 1000))


def parse_dates(texts: Sequence[str]) -> np.ndarray:
    """The texts of one column as ms since 1970, all read in the one style that reads the most of them."""
    best, most = np.full(len(texts), np.nan), 0
    got = {}
    for style in _STYLES:
        got[style] = np.array([_one(t, style) for t in texts], dtype=np.float64)
        n = int(np.isfinite(got[style]).sum())
        if n > most:
            best, most = got[style], n
    if best is got["day"] and int(np.isfinite(got["month"]).sum()) == most and _month_leads(texts):
        best = got["month"]
    return best


def _month_leads(texts: Sequence[str]) -> bool:
    """01/02/2020 can be read both ways. Dots and dashes mean day first. With slashes the month leads, unless
    the first number never changes while the second does: that is a monthly series on day 1."""
    parts = [t.strip().split("/") for t in texts]
    if any(len(p) < 3 for p in parts):
        return False
    first, second = {p[0].lstrip("0") for p in parts}, {p[1].lstrip("0") for p in parts}
    return not (len(first) == 1 and len(second) > 1)


def _number(cell: str, decimal: str) -> bool:
    try:
        float(cell.replace(decimal, ".", 1) if decimal != "." else cell)
        return True
    except ValueError:
        return False


def read_text(path: Path):
    """A delimited text file -> DataFrame of numbers and texts (dates are recognised later, by column name)."""
    import pandas as pd

    raw = path.read_bytes()
    if raw[:2] == b"\xff\xfe":
        raw = raw.decode("utf-16").encode("utf-8")
    raw = raw.removeprefix(b"\xef\xbb\xbf")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:  # Excel's "CSV" on Windows
        raw = raw.decode("cp1252", errors="replace").encode("utf-8")
    head = [ln for ln in raw[:200_000].decode("utf-8", errors="ignore").splitlines()[:201] if ln.strip()]
    sep = _separator(head)
    decimal = "."
    if sep != ",":
        cells = [c for row in csv.reader(head[1:], delimiter=" " if sep == r"\s+" else sep) for c in row]
        if not any("." in c and _number(c, ".") for c in cells) and any("," in c and _number(c, ",") for c in cells):
            decimal = ","
    return pd.read_csv(io.BytesIO(raw), sep=sep, decimal=decimal, index_col=False, low_memory=False, skipinitialspace=sep == r"\s+")


def _separator(head: list[str]) -> str:
    """the one of , ; tab | that the header has the most of; without any, spaces when row 1 has as many parts"""
    if not head:
        return ","
    bare = re.sub(r'"[^"]*"', "", head[0])
    best = max(",;\t|", key=bare.count)
    if bare.count(best):
        return best
    if len(head) > 1 and len(head[0].split()) > 1 and len(head[0].split()) == len(head[1].split()):
        return r"\s+"
    return ","
