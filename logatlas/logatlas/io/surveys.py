"""Trajectory files: position tables (md, x, y, tvdss|tvd) and deviation surveys (md, inc, azi)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .csvlogs import orient_tvdss
from .raw import clean_well_name
from .tables import find_column, read_table


@dataclass
class TrajectoryRecord:
    """One well's trajectory as read from a file (not yet tied to a wellhead)."""

    well: str
    kind: str  # 'positions' | 'survey'
    md: np.ndarray
    a: np.ndarray  # x  | inclination (deg)
    b: np.ndarray  # y  | azimuth (deg)
    c: np.ndarray | None  # tvdss (positive down) | None
    tvd: np.ndarray | None = None  # positions given as TVD below the depth reference
    source: str = ""


def classify_trajectory_columns(columns) -> str | None:
    """'survey', 'positions' or None for a table's columns."""
    md = find_column(columns, "md")
    if md is None:
        return None
    if find_column(columns, "inc") and find_column(columns, "azi"):
        return "survey"
    if find_column(columns, "x") and find_column(columns, "y") and (find_column(columns, "tvdss") or find_column(columns, "tvd")):
        return "positions"
    return None


def read_trajectory_table(path: str | Path, df: pd.DataFrame | None = None) -> list[TrajectoryRecord]:
    """Read a survey or position table; a WELL column allows several wells per file,
    otherwise the file name (stem) is the well name."""
    path = Path(path)
    if df is None:
        df = read_table(path)
    kind = classify_trajectory_columns(df.columns)
    if kind is None:
        raise ValueError(f"{path.name}: not a trajectory table (need md+inc+azi or md+x+y+tvdss/tvd)")
    md_col = find_column(df.columns, "md")
    well_col = find_column(df.columns, "well", {md_col})
    if well_col is not None and pd.api.types.is_float_dtype(df[well_col]):
        well_col = None
    groups = [(path.stem, df)] if well_col is None else list(df.groupby(well_col, sort=False))
    out = []
    for name, g in groups:
        md = g[md_col].to_numpy(dtype=float)
        if kind == "survey":
            rec = TrajectoryRecord(
                clean_well_name(str(name)), kind, md,
                g[find_column(g.columns, "inc")].to_numpy(dtype=float),
                g[find_column(g.columns, "azi")].to_numpy(dtype=float), None, source=str(path),
            )
        else:
            used = {md_col, well_col}
            x = g[find_column(g.columns, "x", used)].to_numpy(dtype=float)
            y = g[find_column(g.columns, "y", used)].to_numpy(dtype=float)
            tvdss_col = find_column(g.columns, "tvdss", used)
            if tvdss_col:
                rec = TrajectoryRecord(clean_well_name(str(name)), kind, md, x, y,
                                       orient_tvdss(md, g[tvdss_col].to_numpy(dtype=float)), source=str(path))
            else:
                tvd = g[find_column(g.columns, "tvd", used)].to_numpy(dtype=float)
                rec = TrajectoryRecord(clean_well_name(str(name)), kind, md, x, y, None, tvd=tvd, source=str(path))
        out.append(rec)
    return out
