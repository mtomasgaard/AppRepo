"""Core in-memory data model shared by loaders, analysis and API endpoints.

Conventions (everything downstream relies on these):

* Lengths are metres. ``X`` / ``Y`` are projected map coordinates (e.g. UTM).
* ``MD`` is measured depth along hole. ``TVDSS`` is true vertical depth
  below mean sea level, **positive downward**.
* Every well carries one ``pandas.DataFrame`` (``Well.data``), one row per log
  sample, sorted by ``MD``, with the reserved columns ``MD, X, Y, TVDSS, ZONE``
  followed by the log curves. Curve columns use *canonical* names that are the
  same in every well (loaders rename vendor mnemonics, see ``families.py``).
* ``ZONE`` is an integer code (``-1`` = no zone) indexing ``Project.zones``,
  which is ordered stratigraphically from shallowest to deepest.
* Missing values are ``NaN``. Discrete curves are stored as float columns
  holding integer codes (NaN where missing); their code->name table lives in
  ``CurveMeta.codes``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np
import pandas as pd

RESERVED_COLUMNS = ("MD", "X", "Y", "TVDSS", "ZONE")
NO_ZONE = -1


@dataclass
class CurveMeta:
    """Project-level description of a log curve (one per canonical name)."""

    name: str
    family: str = "other"  # gr, porosity, sw, vsh, perm, density, neutron, sonic, resistivity, ...
    unit: str = ""
    kind: str = "continuous"  # 'continuous' | 'discrete'
    codes: dict[int, str] = field(default_factory=dict)  # discrete curves: code -> label
    description: str = ""
    scale: str = "linear"  # display hint: 'linear' | 'log'
    display_min: float | None = None  # display range hints (None = auto)
    display_max: float | None = None


@dataclass
class Zone:
    code: int
    name: str
    color: str | None = None  # optional hex override; the UI assigns palette colours otherwise


@dataclass
class Top:
    """A well pick: the top of ``name`` at measured depth ``md``."""

    name: str
    md: float
    tvdss: float = math.nan
    x: float = math.nan
    y: float = math.nan


@dataclass
class Well:
    name: str
    x: float  # wellhead / surface location
    y: float
    kb: float = 0.0  # reference elevation above MSL (m): TVDSS = TVD(from KB) - kb
    data: pd.DataFrame = field(default_factory=pd.DataFrame)
    tops: list[Top] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def curve_names(self) -> list[str]:
        """Log curves present in this well with at least one valid sample."""
        return [
            c
            for c in self.data.columns
            if c not in RESERVED_COLUMNS and self.data[c].notna().any()
        ]


@dataclass
class Cutoff:
    curve: str
    min: float | None = None
    max: float | None = None


@dataclass
class Filter:
    """Sample selection applied by every analysis endpoint.

    JSON shape (all keys optional)::

        {"wells": ["A-1", ...],            # default: all wells
         "zones": ["Hugin Fm.", ...],      # zone names; default: all samples (incl. unzoned)
         "cutoffs": [{"curve": "VSH", "max": 0.4}, {"curve": "PHIT", "min": 0.1}],
         "discrete": {"FACIES": [1, 2]},   # keep samples whose code is in the list
         "tvdssRange": [2700, 3100], "mdRange": [..]}
    """

    wells: list[str] | None = None
    zones: list[str] | None = None
    cutoffs: list[Cutoff] = field(default_factory=list)
    discrete: dict[str, list[int]] = field(default_factory=dict)
    tvdss_range: tuple[float, float] | None = None
    md_range: tuple[float, float] | None = None

    @classmethod
    def from_dict(cls, d: dict | None) -> "Filter":
        d = d or {}
        cutoffs = [
            Cutoff(c["curve"], c.get("min"), c.get("max"))
            for c in d.get("cutoffs") or []
            if c.get("curve") and (c.get("min") is not None or c.get("max") is not None)
        ]

        def _range(key: str):
            v = d.get(key)
            return (float(v[0]), float(v[1])) if v and len(v) == 2 else None

        return cls(
            wells=list(d["wells"]) if d.get("wells") is not None else None,
            zones=list(d["zones"]) if d.get("zones") is not None else None,
            cutoffs=cutoffs,
            discrete={k: [int(x) for x in v] for k, v in (d.get("discrete") or {}).items() if v},
            tvdss_range=_range("tvdssRange"),
            md_range=_range("mdRange"),
        )

    @property
    def extra_columns(self) -> list[str]:
        """Curves the filter itself needs, beyond those being analysed."""
        return [c.curve for c in self.cutoffs] + list(self.discrete)


def sample_thickness(md: np.ndarray) -> np.ndarray:
    """Along-hole length represented by each sample (half the gap to each neighbour).

    Use as weights for thickness-weighted averages; robust to irregular sampling.
    """
    md = np.asarray(md, dtype=float)
    n = md.size
    if n == 0:
        return np.zeros(0)
    if n == 1:
        return np.ones(1)
    d = np.diff(md)
    w = np.empty(n)
    w[0] = d[0] / 2
    w[-1] = d[-1] / 2
    w[1:-1] = (d[:-1] + d[1:]) / 2
    return w


class Project:
    """A set of wells with harmonised curves, a zonation and (optionally) a 3D grid."""

    def __init__(
        self,
        name: str,
        path: str | None = None,
        wells: Iterable[Well] = (),
        curves: Iterable[CurveMeta] = (),
        zones: Iterable[Zone] = (),
        meta: dict[str, Any] | None = None,
    ):
        self.name = name
        self.path = path
        self.wells: dict[str, Well] = {w.name: w for w in wells}
        self.curves: dict[str, CurveMeta] = {c.name: c for c in curves}
        self.zones: list[Zone] = list(zones)
        self.meta: dict[str, Any] = dict(meta or {})
        self.grid: Any = None  # logatlas.grid.GridModel when a grid is loaded

    # ------------------------------------------------------------------ zones
    def zone_by_name(self, name: str) -> Zone | None:
        return next((z for z in self.zones if z.name == name), None)

    def zone_codes(self, names: Iterable[str] | None) -> list[int] | None:
        if names is None:
            return None
        lookup = {z.name: z.code for z in self.zones}
        return [lookup[n] for n in names if n in lookup]

    def zone_names(self) -> dict[int, str]:
        return {z.code: z.name for z in self.zones}

    # ---------------------------------------------------------------- samples
    def samples(
        self,
        curves: Iterable[str] | None = None,
        flt: Filter | None = None,
        dropna: str | None = None,
    ) -> pd.DataFrame:
        """Long table of log samples across wells.

        Columns: ``WELL`` (categorical, project well order), ``MD, X, Y, TVDSS,
        ZONE``, ``DMD`` (along-hole sample thickness, for weighting) and the
        requested ``curves`` (NaN where a well lacks the curve).

        ``dropna`` is ``'any'`` / ``'all'`` over the requested curves, or None.
        """
        flt = flt or Filter()
        curves = list(dict.fromkeys(curves if curves is not None else self.curves))
        needed = list(dict.fromkeys(curves + flt.extra_columns))
        well_names = [w for w in self.wells if flt.wells is None or w in flt.wells]
        zone_codes = self.zone_codes(flt.zones)
        frames = []
        for wn in well_names:
            df = self.wells[wn].data
            if df.empty:
                continue
            out = pd.DataFrame({c: df[c].to_numpy() for c in RESERVED_COLUMNS})
            out["DMD"] = sample_thickness(out["MD"].to_numpy())
            for c in needed:
                out[c] = df[c].to_numpy(dtype=float) if c in df.columns else np.nan
            mask = np.ones(len(out), dtype=bool)
            if zone_codes is not None:
                mask &= np.isin(out["ZONE"].to_numpy(), zone_codes)
            for cut in flt.cutoffs:
                v = out[cut.curve].to_numpy()
                ok = ~np.isnan(v)
                if cut.min is not None:
                    ok &= v >= cut.min
                if cut.max is not None:
                    ok &= v <= cut.max
                mask &= ok
            for cname, codes in flt.discrete.items():
                mask &= np.isin(out[cname].to_numpy(), codes)
            if flt.tvdss_range is not None:
                z = out["TVDSS"].to_numpy()
                mask &= (z >= flt.tvdss_range[0]) & (z <= flt.tvdss_range[1])
            if flt.md_range is not None:
                m = out["MD"].to_numpy()
                mask &= (m >= flt.md_range[0]) & (m <= flt.md_range[1])
            out = out.loc[mask]
            if out.empty:
                continue
            out.insert(0, "WELL", wn)
            frames.append(out)
        columns = ["WELL", *RESERVED_COLUMNS, "DMD", *needed]
        if not frames:
            res = pd.DataFrame({c: pd.Series(dtype=float) for c in columns})
            res["WELL"] = pd.Categorical([], categories=list(self.wells))
            return res[["WELL", *RESERVED_COLUMNS, "DMD", *curves]]
        res = pd.concat(frames, ignore_index=True)
        res["WELL"] = pd.Categorical(res["WELL"], categories=list(self.wells))
        res = res[["WELL", *RESERVED_COLUMNS, "DMD", *curves]]
        if dropna and curves:
            res = res.dropna(subset=curves, how=dropna).reset_index(drop=True)
        return res

    # ---------------------------------------------------------- zone intervals
    def zone_intervals(self, wells: Iterable[str] | None = None) -> pd.DataFrame:
        """One row per contiguous run of a zone along each well.

        A deviated or horizontal well can enter the same zone more than once;
        each entry is a separate row (``run`` counts them per well and zone).

        Columns: ``well, zone, zone_code, run, top_md, base_md, top_tvdss,
        base_tvdss, md_thickness, tvd_thickness, x, y, open_top, open_base, i0,
        i1`` where ``x, y`` is the along-hole midpoint of the interval and
        ``i0, i1`` are the row slice ``[i0, i1)`` into ``Well.data``.

        A zone boundary falls between two samples; it is placed at a well pick
        (``Well.tops``) lying between them when there is one, else halfway.
        ``open_top`` / ``open_base`` flag runs cut by the start / end of the
        well's data (not fully penetrated - thickness is a minimum).
        ``tvd_thickness`` is the vertical thickness along the well path, which
        equals stratigraphic thickness only for flat beds.
        """
        names = self.zone_names()
        rows: list[dict] = []
        for wn, well in self.wells.items():
            if wells is not None and wn not in wells:
                continue
            df = well.data
            if df.empty:
                continue
            zone = df["ZONE"].to_numpy()
            md = df["MD"].to_numpy(dtype=float)
            tvd = df["TVDSS"].to_numpy(dtype=float)
            x = df["X"].to_numpy(dtype=float)
            y = df["Y"].to_numpy(dtype=float)
            pick_md = np.sort(np.array([t.md for t in well.tops if math.isfinite(t.md)], dtype=float))

            def boundary(i: int) -> float:
                """MD of the boundary between samples i-1 and i."""
                lo, hi = md[i - 1], md[i]
                j = np.searchsorted(pick_md, lo, side="left")
                if j < pick_md.size and pick_md[j] <= hi:
                    return float(pick_md[j])
                return float((lo + hi) / 2)

            starts = np.flatnonzero(np.r_[True, zone[1:] != zone[:-1]])
            ends = np.r_[starts[1:], zone.size]
            seen: dict[int, int] = {}
            for i0, i1 in zip(starts, ends):
                code = int(zone[i0])
                if code == NO_ZONE or code not in names:
                    continue
                seen[code] = seen.get(code, 0) + 1
                top_md = boundary(i0) if i0 > 0 else float(md[0])
                base_md = boundary(i1) if i1 < zone.size else float(md[-1])
                mid_md = (top_md + base_md) / 2
                top_tvd = float(np.interp(top_md, md, tvd))
                base_tvd = float(np.interp(base_md, md, tvd))
                rows.append(
                    {
                        "well": wn,
                        "zone": names[code],
                        "zone_code": code,
                        "run": seen[code],
                        "top_md": float(top_md),
                        "base_md": float(base_md),
                        "top_tvdss": top_tvd,
                        "base_tvdss": base_tvd,
                        "md_thickness": float(base_md - top_md),
                        "tvd_thickness": float(abs(base_tvd - top_tvd)),
                        "x": float(np.interp(mid_md, md, x)),
                        "y": float(np.interp(mid_md, md, y)),
                        "open_top": bool(i0 == 0),
                        "open_base": bool(i1 == zone.size),
                        "i0": int(i0),
                        "i1": int(i1),
                    }
                )
        return pd.DataFrame(
            rows,
            columns=[
                "well", "zone", "zone_code", "run", "top_md", "base_md", "top_tvdss",
                "base_tvdss", "md_thickness", "tvd_thickness", "x", "y", "open_top",
                "open_base", "i0", "i1",
            ],
        )

    # ------------------------------------------------------------------ misc
    def bounds(self) -> dict[str, float]:
        """Bounding box of all well paths (map + depth)."""
        xs, ys, zs = [], [], []
        for w in self.wells.values():
            if w.data.empty:
                xs.append(w.x)
                ys.append(w.y)
                continue
            xs += [np.nanmin(w.data["X"]), np.nanmax(w.data["X"])]
            ys += [np.nanmin(w.data["Y"]), np.nanmax(w.data["Y"])]
            zs += [np.nanmin(w.data["TVDSS"]), np.nanmax(w.data["TVDSS"])]
        if not xs:
            return {k: math.nan for k in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")}
        return {
            "xmin": float(np.nanmin(xs)), "xmax": float(np.nanmax(xs)),
            "ymin": float(np.nanmin(ys)), "ymax": float(np.nanmax(ys)),
            "zmin": float(np.nanmin(zs)) if zs else math.nan,
            "zmax": float(np.nanmax(zs)) if zs else math.nan,
        }
