"""Well logs in delimited text tables (one or many wells per file)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .raw import RawCurve, RawWell, clean_well_name
from .tables import find_column, numeric_columns, read_table


def read_log_table(path: str | Path, df: pd.DataFrame | None = None) -> list[RawWell]:
    """Read logs from a CSV/TSV/whitespace table.

    * MD column: MD, DEPTH, DEPT, MDepth, ... (required).
    * Optional WELL column for multi-well files; otherwise the file name is the well.
    * Optional X/Y and TVDSS (or TVD) columns are used as sample positions;
      a TVD column without TVDSS is kept for the project loader, which converts it
      with the well's KB.
    * Every other numeric column is a curve; text columns are ignored.
    """
    path = Path(path)
    if df is None:
        df = read_table(path)
    md_col = find_column(df.columns, "md")
    if md_col is None:
        raise ValueError(f"{path.name}: no measured-depth column (MD, DEPTH, DEPT, ...)")
    well_col = find_column(df.columns, "well")
    if well_col is not None and pd.api.types.is_float_dtype(df[well_col]):
        well_col = None
    reserved = {md_col, well_col}
    x_col = find_column(df.columns, "x", reserved)
    y_col = find_column(df.columns, "y", reserved)
    tvdss_col = find_column(df.columns, "tvdss", reserved)
    tvd_col = find_column(df.columns, "tvd", reserved)
    pos_cols = {x_col, y_col, tvdss_col, tvd_col} - {None}
    curve_cols = [c for c in numeric_columns(df) if c not in reserved | pos_cols and c.lower() not in ("index", "unnamed: 0")]
    groups = [(path.stem, df)] if well_col is None else list(df.groupby(well_col, sort=False, dropna=True))
    wells: list[RawWell] = []
    for name, g in groups:
        md = g[md_col].to_numpy(dtype=float)
        curves = {c: RawCurve(g[c].to_numpy(dtype=float)) for c in curve_cols}
        rw = RawWell(name=clean_well_name(str(name)), md=md, curves=curves, source=str(path))
        if x_col and y_col and (tvdss_col or tvd_col):
            px, py = g[x_col].to_numpy(dtype=float), g[y_col].to_numpy(dtype=float)
            if np.isfinite(px).any() and np.isfinite(py).any():
                rw.pos_x, rw.pos_y = px, py
                if tvdss_col:
                    z = g[tvdss_col].to_numpy(dtype=float)
                    rw.pos_tvdss = orient_tvdss(md, z)
                else:
                    # TVD below the depth reference: becomes TVDSS once the KB is known
                    rw.pos_tvdss = g[tvd_col].to_numpy(dtype=float)
                    rw.pos_is_tvd = True
        rw.sort_and_dedupe()
        wells.append(rw)
    return wells


def orient_tvdss(md: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Return TVDSS positive down: flip a column that decreases with MD (elevation convention)."""
    ok = np.isfinite(md) & np.isfinite(z)
    if ok.sum() >= 2:
        c = np.corrcoef(md[ok], z[ok])[0, 1] if np.ptp(z[ok]) > 0 and np.ptp(md[ok]) > 0 else 1.0
        if c < 0:
            return -z
    elif ok.sum() == 1 and z[ok][0] < 0 and md[ok][0] > 0:
        return -z
    return z
