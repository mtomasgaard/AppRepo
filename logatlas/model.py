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
* Two *geometry curves* are derived from every well path and behave like any
  other curve (plot them, colour by them, put cutoffs on them): ``INCL``
  (inclination from vertical, degrees: 0 = vertical, 90 = horizontal) and
  ``TVDUNC`` (indicative 1-sigma vertical position uncertainty, metres). They
  are how high-angle and horizontal sections are filtered - e.g. the cutoff
  ``INCL <= 60`` keeps only the low-angle part of every well.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np
import pandas as pd

from .marking import Rows, Selection

RESERVED_COLUMNS = ("MD", "X", "Y", "TVDSS", "ZONE")
NO_ZONE = -1
GEOMETRY_CURVES = ("INCL", "TVDUNC")
WEIGHTINGS = ("md", "tvd", "equal")

# Defaults of the first-order survey error model behind TVDUNC (see `path_geometry`).
DEFAULT_INCLINATION_SIGMA_DEG = 0.15
DEFAULT_DEPTH_SIGMA_FRACTION = 0.0005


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
        """Log curves present in this well with at least one valid sample.

        The derived geometry curves (``GEOMETRY_CURVES``) exist in every well and
        are not logs, so they are not listed here.
        """
        return [
            c
            for c in self.data.columns
            if c not in RESERVED_COLUMNS and c not in GEOMETRY_CURVES and self.data[c].notna().any()
        ]


@dataclass
class Exclusion:
    """A stretch of a well the user has marked as not to be used.

    With ``curves`` empty every sample in ``[md_min, md_max]`` is dropped from
    analysis; with ``curves`` given only those curves are blanked there (e.g.
    resistivity-derived Sw in a lateral, while GR stays usable).
    """

    well: str
    md_min: float
    md_max: float
    reason: str = ""
    curves: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "Exclusion":
        lo, hi = float(d["mdMin"]), float(d["mdMax"])
        return cls(str(d["well"]), min(lo, hi), max(lo, hi), str(d.get("reason") or ""), list(d.get("curves") or []))

    def to_dict(self) -> dict:
        return {"well": self.well, "mdMin": self.md_min, "mdMax": self.md_max, "reason": self.reason, "curves": list(self.curves)}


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
         "tvdssRange": [2700, 3100], "mdRange": [..],
         "weighting": "md",                # how samples are weighted in statistics, see below
         "applyExclusions": true,          # honour the project's manual exclude-intervals
         "selections": [{"mode": "keep", "marking": {...}}]}   # see below

    Geometry filters are ordinary cutoffs on the derived curves, e.g.
    ``{"curve": "INCL", "max": 60}`` or ``{"curve": "TVDUNC", "max": 3}``.

    ``weighting`` sets the ``W`` column of :meth:`Project.samples`, the weight
    every statistic uses: ``"md"`` (default) = along-hole length a sample
    represents; ``"tvd"`` = its vertical thickness (along-hole length x
    |cos(inclination)|), which stops long laterals from dominating averages;
    ``"equal"`` = one count per sample.

    ``selections`` are markings made durable (``logatlas/marking.py``): each rule
    keeps only (``"keep"``) or drops (``"exclude"``) the samples its marking
    selects - a value range, a lasso in a two-curve space or on the map, wells,
    depth intervals. Adding ``{"mode": "keep", "marking": m}`` to any filter is
    also how the *marked subset* of an analysis is computed.
    """

    wells: list[str] | None = None
    zones: list[str] | None = None
    cutoffs: list[Cutoff] = field(default_factory=list)
    discrete: dict[str, list[int]] = field(default_factory=dict)
    tvdss_range: tuple[float, float] | None = None
    md_range: tuple[float, float] | None = None
    weighting: str = "md"
    apply_exclusions: bool = True
    selections: list[Selection] = field(default_factory=list)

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
            weighting=d.get("weighting") if d.get("weighting") in WEIGHTINGS else "md",
            apply_exclusions=d.get("applyExclusions", True) is not False,
            selections=[Selection.from_dict(x) for x in d.get("selections") or []],
        )

    @property
    def extra_columns(self) -> list[str]:
        """Curves the filter itself needs, beyond those being analysed."""
        return (
            [c.curve for c in self.cutoffs] + list(self.discrete)
            + [c for sel in self.selections for c in sel.marking.columns]
        )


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


def path_geometry(
    md: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    tvdss: np.ndarray,
    kb: float = 0.0,
    wellhead: tuple[float, float] | None = None,
    inclination_sigma_deg: float = DEFAULT_INCLINATION_SIGMA_DEG,
    depth_sigma_fraction: float = DEFAULT_DEPTH_SIGMA_FRACTION,
    window: float = 10.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Inclination (degrees from vertical) and indicative TVD uncertainty along a well path.

    Inclination is the direction of the chord over ``window`` metres of hole
    centred on each sample, which is insensitive to coordinate rounding in
    densely sampled files. 0 = straight down, 90 = horizontal, > 90 = climbing.

    ``TVDUNC`` is a first-order, 1-sigma estimate of how well the vertical
    position is known, combining the two terms that dominate survey error
    models (ISCWSA-style) for the vertical component, both treated as
    systematic along the well:

    * inclination error: ``radians(inclination_sigma_deg) x horizontal displacement``
      - about 2.6 m per km of lateral for 0.15 degrees;
    * along-hole depth error: ``depth_sigma_fraction x vertical depth below the datum``.

    The horizontal displacement is the along-path horizontal distance, started
    at the closure distance from the wellhead when the path does not start
    there (trimmed logs). It is a screening number for "how far can I trust
    the stratigraphic position of this sample", not a substitute for the
    survey contractor's error ellipsoids.
    """
    md = np.asarray(md, dtype=float)
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    z = np.asarray(tvdss, dtype=float)
    n = md.size
    if n == 0:
        return np.zeros(0), np.zeros(0)
    ok = np.isfinite(md) & np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    incl = np.zeros(n)
    hd = np.zeros(n)
    if ok.sum() >= 2:
        m, xs, ys, zs = md[ok], x[ok], y[ok], z[ok]
        lo = np.clip(md - window / 2, m[0], m[-1])
        hi = np.clip(md + window / 2, m[0], m[-1])
        dx = np.interp(hi, m, xs) - np.interp(lo, m, xs)
        dy = np.interp(hi, m, ys) - np.interp(lo, m, ys)
        dz = np.interp(hi, m, zs) - np.interp(lo, m, zs)
        dh = np.hypot(dx, dy)
        moved = (dh > 0) | (dz != 0)
        incl = np.where(moved, np.degrees(np.arctan2(dh, dz)), 0.0)
        step = np.hypot(np.diff(xs), np.diff(ys))
        start = 0.0
        if wellhead is not None and all(math.isfinite(v) for v in wellhead):
            start = float(math.hypot(xs[0] - wellhead[0], ys[0] - wellhead[1]))
        hd = np.interp(md, m, start + np.r_[0.0, np.cumsum(step)])
    depth = np.clip(np.nan_to_num(z, nan=0.0) + kb, 0.0, None)
    unc = np.hypot(math.radians(inclination_sigma_deg) * hd, depth_sigma_fraction * depth)
    return incl, unc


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
        self.exclusions: list[Exclusion] = []  # manual exclude-intervals (user data-quality edits)

    # --------------------------------------------------------------- geometry
    def position_uncertainty_settings(self) -> dict[str, float]:
        """Parameters of the TVDUNC model: ``meta["positionUncertainty"]`` over the defaults."""
        user = self.meta.get("positionUncertainty") or {}
        return {
            "inclinationDeg": float(user.get("inclinationDeg", DEFAULT_INCLINATION_SIGMA_DEG)),
            "depthFraction": float(user.get("depthFraction", DEFAULT_DEPTH_SIGMA_FRACTION)),
        }

    def update_geometry_curves(self) -> None:
        """(Re)compute the derived ``INCL`` / ``TVDUNC`` columns of every well.

        Call after loading or changing trajectories, or after editing the
        position-uncertainty settings. Registers the two curves in ``self.curves``.
        """
        settings = self.position_uncertainty_settings()
        for well in self.wells.values():
            df = well.data
            if df.empty:
                continue
            incl, unc = path_geometry(
                df["MD"].to_numpy(), df["X"].to_numpy(), df["Y"].to_numpy(), df["TVDSS"].to_numpy(),
                kb=well.kb if math.isfinite(well.kb) else 0.0,
                wellhead=(well.x, well.y),
                inclination_sigma_deg=settings["inclinationDeg"],
                depth_sigma_fraction=settings["depthFraction"],
            )
            df["INCL"] = incl
            df["TVDUNC"] = unc
        self.curves["INCL"] = CurveMeta(
            "INCL", family="geometry", unit="deg", display_min=0.0, display_max=90.0,
            description="Hole inclination from vertical (derived from the well path): 0 = vertical, 90 = horizontal",
        )
        self.curves["TVDUNC"] = CurveMeta(
            "TVDUNC", family="geometry", unit="m", display_min=0.0,
            description=(
                "Indicative 1-sigma vertical position uncertainty (derived): "
                f"{settings['inclinationDeg']:g} deg inclination error x horizontal displacement, "
                f"plus {settings['depthFraction'] * 100:g}% of vertical depth"
            ),
        )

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
        ZONE``, ``DMD`` (along-hole length each sample represents - a geometric
        quantity), ``W`` (the statistical weight chosen by ``flt.weighting``;
        equals ``DMD`` by default) and the requested ``curves`` (NaN where a well
        lacks the curve).

        Manual exclude-intervals (``self.exclusions``) are honoured unless
        ``flt.apply_exclusions`` is False: whole-sample exclusions drop rows,
        curve-specific ones blank those curves.

        ``dropna`` is ``'any'`` / ``'all'`` over the requested curves, or None.
        """
        flt = flt or Filter()
        curves = list(dict.fromkeys(curves if curves is not None else self.curves))
        needed = list(dict.fromkeys(curves + flt.extra_columns))
        well_names = [w for w in self.wells if flt.wells is None or w in flt.wells]
        zone_codes = self.zone_codes(flt.zones)
        zone_lookup = {z.name: z.code for z in self.zones}
        frames = []
        for wn in well_names:
            df = self.wells[wn].data
            if df.empty:
                continue
            out = pd.DataFrame({c: df[c].to_numpy() for c in RESERVED_COLUMNS})
            dmd = sample_thickness(out["MD"].to_numpy())
            out["DMD"] = dmd
            if flt.weighting == "tvd":
                if "INCL" in df.columns:
                    incl = df["INCL"].to_numpy(dtype=float)
                else:
                    incl = path_geometry(out["MD"], out["X"], out["Y"], out["TVDSS"])[0]
                out["W"] = dmd * np.abs(np.cos(np.radians(incl)))
            elif flt.weighting == "equal":
                out["W"] = 1.0
            else:
                out["W"] = dmd
            for c in needed:
                out[c] = df[c].to_numpy(dtype=float, copy=True) if c in df.columns else np.nan
            mask = np.ones(len(out), dtype=bool)
            if flt.apply_exclusions and self.exclusions:
                m = out["MD"].to_numpy()
                for ex in self.exclusions:
                    if ex.well != wn:
                        continue
                    inside = (m >= ex.md_min) & (m <= ex.md_max)
                    if not ex.curves:
                        mask &= ~inside
                    else:
                        for c in ex.curves:
                            if c in out.columns and c not in RESERVED_COLUMNS:
                                out.loc[inside, c] = np.nan
            if zone_codes is not None:
                mask &= np.isin(out["ZONE"].to_numpy(), zone_codes)
            if flt.selections:
                rows = Rows(len(out), lambda c, _o=out: _o[c].to_numpy(dtype=float), wn, zone_lookup)
                for sel in flt.selections:
                    mask &= sel.passes(rows)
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
        columns = ["WELL", *RESERVED_COLUMNS, "DMD", "W", *needed]
        if not frames:
            res = pd.DataFrame({c: pd.Series(dtype=float) for c in columns})
            res["WELL"] = pd.Categorical([], categories=list(self.wells))
            return res[["WELL", *RESERVED_COLUMNS, "DMD", "W", *curves]]
        res = pd.concat(frames, ignore_index=True)
        res["WELL"] = pd.Categorical(res["WELL"], categories=list(self.wells))
        res = res[["WELL", *RESERVED_COLUMNS, "DMD", "W", *curves]]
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
