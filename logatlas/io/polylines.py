"""Map polylines (field outlines, licence boundaries, fault traces).

Accepted: RMS/Irap ``.pol`` text (``x y z`` rows, ``999 999 999`` ends a
polyline) and simple delimited text with ``x, y`` and an optional id column
(header optional) that splits the rows into several polylines.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .tables import find_column, read_table

_SEPARATOR = 999.0


def read_polylines(path: str | Path, name: str | None = None, closed: bool | None = None) -> list[dict]:
    """Return ``[{name, closed, x, y}]``; ``closed`` defaults to first point == last point."""
    path = Path(path)
    base = name or path.stem
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    first = next((ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")), "")
    parts: list[np.ndarray] = []
    ids: list[str] = []
    if first and re.match(r"^\s*[-+0-9.eE]+([\s,;]+[-+0-9.eE]+)+\s*$", first):
        rows = []
        for ln in text.splitlines():
            tok = re.split(r"[\s,;]+", ln.strip())
            if len(tok) < 2 or ln.lstrip().startswith("#"):
                continue
            try:
                rows.append([float(t) for t in tok[:3]] + [np.nan] * (3 - len(tok[:3])))
            except ValueError:
                continue
        current: list[list[float]] = []
        for r in rows:
            if r[0] == _SEPARATOR and r[1] == _SEPARATOR:
                if current:
                    parts.append(np.array(current))
                current = []
            else:
                current.append(r[:2])
        if current:
            parts.append(np.array(current))
        ids = [str(i + 1) for i in range(len(parts))]
    else:
        df = read_table(path)
        xc, yc = find_column(df.columns, "x"), find_column(df.columns, "y")
        if xc is None or yc is None:
            raise ValueError(f"{path.name}: polyline table needs x and y columns")
        idc = next((c for c in df.columns if c.strip().upper() in ("ID", "POLY", "POLYGON", "POLY_ID", "NAME", "LINE")), None)
        groups = [("1", df)] if idc is None else [(str(k), g) for k, g in df.groupby(idc, sort=False)]
        for k, g in groups:
            parts.append(g[[xc, yc]].to_numpy(dtype=float))
            ids.append(k)
    out = []
    for k, p in zip(ids, parts):
        p = p[np.all(np.isfinite(p), axis=1)]
        if len(p) < 2:
            continue
        is_closed = bool(np.allclose(p[0], p[-1])) if closed is None else closed
        out.append({"name": base if len(parts) == 1 else f"{base} {k}", "closed": is_closed, "x": p[:, 0], "y": p[:, 1]})
    return out
