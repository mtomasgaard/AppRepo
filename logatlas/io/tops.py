"""Well picks (tops) tables and wellhead tables."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .csvlogs import orient_tvdss
from .raw import clean_well_name
from .tables import find_column, read_table
from .zonation import strip_top

TOPS_COLUMNS = ["well", "name", "md", "tvdss", "x", "y", "tvd"]


def read_tops(path: str | Path, df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Read a picks table into columns ``well, name, md, tvdss, x, y, tvd``.

    Column detection is flexible (WELL/Well name/UWI; PICK/TOP/SURFACE/HORIZON/
    MARKER/FORMATION; MD/DEPTH; TVDSS or Z; X/EASTING; Y/NORTHING). A TVDSS
    column given as negative elevations (decreasing with MD) is flipped to
    positive-down. An optional TVD (below the depth reference) column is kept:
    with TVDSS it gives the well's KB. Pick names get a trailing " Top" stripped. Rows without a
    well, name or MD are dropped.
    """
    path = Path(path)
    if df is None:
        df = read_table(path)
    well_col = find_column(df.columns, "well")
    md_col = find_column(df.columns, "md")
    used = {well_col, md_col}
    name_col = find_column(df.columns, "pick", used)
    if name_col is not None and pd.api.types.is_float_dtype(df[name_col]):
        name_col = None
    if name_col is None:  # first remaining text column
        name_col = next((c for c in df.columns if c not in used and not pd.api.types.is_numeric_dtype(df[c])), None)
    if well_col is None or md_col is None or name_col is None:
        raise ValueError(
            f"{path.name}: a tops table needs well, pick-name and MD columns (found {list(df.columns)})"
        )
    used |= {name_col}
    tvdss_col = find_column(df.columns, "tvdss", used)
    x_col = find_column(df.columns, "x", used)
    y_col = find_column(df.columns, "y", used)
    tvd_col = find_column(df.columns, "tvd", used | {tvdss_col})
    out = pd.DataFrame(
        {
            "well": df[well_col].map(lambda v: clean_well_name(v) if v is not None else None),
            "name": df[name_col].map(lambda v: strip_top(v) if isinstance(v, str) and v.strip() else None),
            "md": pd.to_numeric(df[md_col], errors="coerce"),
            "tvdss": pd.to_numeric(df[tvdss_col], errors="coerce") if tvdss_col else np.nan,
            "x": pd.to_numeric(df[x_col], errors="coerce") if x_col else np.nan,
            "y": pd.to_numeric(df[y_col], errors="coerce") if y_col else np.nan,
            "tvd": pd.to_numeric(df[tvd_col], errors="coerce") if tvd_col else np.nan,
        }
    )
    out = out.dropna(subset=["well", "name", "md"]).reset_index(drop=True)
    if tvdss_col:
        out["tvdss"] = orient_tvdss(out["md"].to_numpy(dtype=float), out["tvdss"].to_numpy(dtype=float))
    return out[TOPS_COLUMNS]


def read_wellheads(path: str | Path, df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Read a wellhead table into columns ``well, x, y, kb`` (kb may be NaN)."""
    path = Path(path)
    if df is None:
        df = read_table(path)
    well_col = find_column(df.columns, "well")
    x_col = find_column(df.columns, "x")
    y_col = find_column(df.columns, "y")
    kb_col = find_column(df.columns, "kb")
    if well_col is None or x_col is None or y_col is None:
        raise ValueError(f"{path.name}: a wellhead table needs well, x and y columns")
    return pd.DataFrame(
        {
            "well": df[well_col].map(clean_well_name),
            "x": pd.to_numeric(df[x_col], errors="coerce"),
            "y": pd.to_numeric(df[y_col], errors="coerce"),
            "kb": pd.to_numeric(df[kb_col], errors="coerce") if kb_col else np.nan,
        }
    ).dropna(subset=["well"])
