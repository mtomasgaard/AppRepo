"""Markings: selections of log samples expressed as queries.

A *marking* is what the user selects in one display (a value range brushed on
a histogram, a lasso on a crossplot or on the map, wells picked in 3D, a
depth interval in the log viewer) so that every other display can show the
same samples. It is deliberately a **query, not a list of rows**: a handful of
predicates the engine evaluates for any well, at any resolution and under any
filter, so a marking keeps its meaning when the filter or the zone selection
changes. See ``docs/linked-views.md``.

JSON shape::

    {"groups": [{"key": "range:PHIT",
                 "include": [{"kind": "range", "curve": "PHIT", "min": 0.25}],
                 "exclude": []},
                {"key": "wells", "include": [{"kind": "wells", "wells": ["A-4"]}]}],
     "invert": false}

Clause kinds:

``range``      ``{curve, min?, max?}`` - closed interval on a curve or position column
``polygon``    ``{x, y, logX?, logY?, points: [[x, y], ...]}`` - inside a polygon whose
               vertices are in data units and whose edges are straight in the plot's
               own space (after log10 on an axis flagged log); values <= 0 are outside
               on a log axis
``wells``      ``{wells: [name, ...]}``
``zones``      ``{zones: [name, ...]}``
``codes``      ``{curve, codes: [int, ...]}`` - codes of a discrete curve
``intervals``  ``{intervals: [{well, mdMin, mdMax}, ...]}`` - closed MD intervals

``curve`` / ``x`` / ``y`` name a project curve or one of ``POSITION_COLUMNS``
(so a map lasso is a polygon over ``X``, ``Y`` and a depth window a range on
``TVDSS``). A clause is false where its value is missing.

Combination: a *group* holds every brush made in one place; it selects the
union of its ``include`` clauses (everything when there are none) minus the
union of its ``exclude`` clauses. Groups intersect. ``invert`` flips the
result. A marking without groups marks nothing.

This module is pure and knows nothing about the API or the project classes
(``model.py`` imports it, not the other way round); :class:`Rows` is the small
view of a sample table it works on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping

import numpy as np

POSITION_COLUMNS = ("MD", "TVDSS", "X", "Y")
CLAUSE_KINDS = ("range", "polygon", "wells", "zones", "codes", "intervals")
MAX_POLYGON_VERTICES = 2000


@dataclass
class Rows:
    """The sample rows a marking is evaluated on.

    ``column(name)`` returns a float array of length ``n`` (NaN where missing;
    all-NaN for a curve the rows do not have). ``wells`` is one name for all
    rows, or a ``(codes, names)`` pair: integer code per row into ``names``.
    """

    n: int
    column: Callable[[str], np.ndarray]
    wells: str | tuple[np.ndarray, list[str]]
    zone_codes: Mapping[str, int]

    def in_wells(self, names: set[str]) -> np.ndarray:
        if isinstance(self.wells, str):
            return np.full(self.n, self.wells in names, dtype=bool)
        codes, all_names = self.wells
        wanted = [i for i, name in enumerate(all_names) if name in names]
        return np.isin(codes, wanted)


def table_rows(samples, zone_codes: Mapping[str, int]) -> Rows:
    """:class:`Rows` over a long sample table from ``Project.samples`` (``WELL`` categorical)."""
    well = samples["WELL"]
    return Rows(
        len(samples),
        lambda c: samples[c].to_numpy(dtype=float),
        (well.cat.codes.to_numpy(), [str(n) for n in well.cat.categories]),
        zone_codes,
    )


def points_in_polygon(px: np.ndarray, py: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """Even-odd test of points against a polygon (``poly`` is ``(m, 2)``, closed implicitly).

    Non-finite points are outside. Points exactly on an edge may fall either way.
    """
    px = np.asarray(px, dtype=float)
    py = np.asarray(py, dtype=float)
    inside = np.zeros(px.shape, dtype=bool)
    if poly.shape[0] < 3:
        return inside
    # only points in the bounding box can be inside: skip the rest
    cand = (
        np.isfinite(px) & np.isfinite(py)
        & (px >= poly[:, 0].min()) & (px <= poly[:, 0].max())
        & (py >= poly[:, 1].min()) & (py <= poly[:, 1].max())
    )
    if not cand.any():
        return inside
    x, y = px[cand], py[cand]
    hit = np.zeros(x.shape, dtype=bool)
    x0, y0 = poly[-1]
    for x1, y1 in poly:
        if y0 != y1:
            crosses = (y0 > y) != (y1 > y)
            x_at = (x1 - x0) * (y - y0) / (y1 - y0) + x0
            hit ^= crosses & (x < x_at)
        x0, y0 = x1, y1
    inside[cand] = hit
    return inside


# ---------------------------------------------------------------------- clauses
def _finite(v, what: str) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number.") from None
    if not np.isfinite(f):
        raise ValueError(f"{what} must be finite.")
    return f


def _name(v, what: str) -> str:
    if not isinstance(v, str) or not v:
        raise ValueError(f"A marking clause needs {what}.")
    return v


@dataclass
class Clause:
    """One predicate on samples. Only the fields of its ``kind`` are used."""

    kind: str
    curve: str = ""
    min: float | None = None
    max: float | None = None
    x: str = ""
    y: str = ""
    log_x: bool = False
    log_y: bool = False
    points: np.ndarray | None = None  # (m, 2), data units
    wells: list[str] = field(default_factory=list)
    zones: list[str] = field(default_factory=list)
    codes: list[int] = field(default_factory=list)
    intervals: list[tuple[str, float, float]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "Clause":
        if not isinstance(d, dict) or d.get("kind") not in CLAUSE_KINDS:
            raise ValueError(f"A marking clause needs a kind: one of {', '.join(CLAUSE_KINDS)}.")
        kind = d["kind"]
        if kind == "range":
            lo, hi = _finite(d.get("min"), "A range minimum"), _finite(d.get("max"), "A range maximum")
            if lo is None and hi is None:
                raise ValueError("A range clause needs a min, a max or both.")
            if lo is not None and hi is not None and hi < lo:
                lo, hi = hi, lo
            return cls(kind, curve=_name(d.get("curve"), "a curve"), min=lo, max=hi)
        if kind == "polygon":
            try:
                pts = np.asarray(d.get("points"), dtype=float)
            except (TypeError, ValueError):
                raise ValueError("Polygon points must be [x, y] pairs.") from None
            if pts.ndim != 2 or pts.shape[1] != 2 or pts.shape[0] < 3 or not np.isfinite(pts).all():
                raise ValueError("A polygon clause needs at least three finite [x, y] points.")
            if pts.shape[0] > MAX_POLYGON_VERTICES:
                raise ValueError(f"A polygon may have at most {MAX_POLYGON_VERTICES} points.")
            log_x, log_y = bool(d.get("logX")), bool(d.get("logY"))
            if (log_x and (pts[:, 0] <= 0).any()) or (log_y and (pts[:, 1] <= 0).any()):
                raise ValueError("A polygon on a log axis needs positive coordinates.")
            return cls(kind, x=_name(d.get("x"), "an x curve"), y=_name(d.get("y"), "a y curve"),
                       log_x=log_x, log_y=log_y, points=pts)
        if kind == "wells":
            return cls(kind, wells=[str(w) for w in d.get("wells") or []])
        if kind == "zones":
            return cls(kind, zones=[str(z) for z in d.get("zones") or []])
        if kind == "codes":
            try:
                codes = [int(c) for c in d.get("codes") or []]
            except (TypeError, ValueError):
                raise ValueError("Codes must be integers.") from None
            return cls(kind, curve=_name(d.get("curve"), "a curve"), codes=codes)
        intervals = []
        for item in d.get("intervals") or []:
            try:
                a, b = float(item["mdMin"]), float(item["mdMax"])
                intervals.append((str(item["well"]), min(a, b), max(a, b)))
            except (KeyError, TypeError, ValueError):
                raise ValueError("An interval needs a well, mdMin and mdMax.") from None
        return cls(kind, intervals=intervals)

    def to_dict(self) -> dict:
        if self.kind == "range":
            return {"kind": "range", "curve": self.curve, "min": self.min, "max": self.max}
        if self.kind == "polygon":
            return {"kind": "polygon", "x": self.x, "y": self.y, "logX": self.log_x, "logY": self.log_y,
                    "points": [] if self.points is None else self.points.tolist()}
        if self.kind == "wells":
            return {"kind": "wells", "wells": list(self.wells)}
        if self.kind == "zones":
            return {"kind": "zones", "zones": list(self.zones)}
        if self.kind == "codes":
            return {"kind": "codes", "curve": self.curve, "codes": list(self.codes)}
        return {"kind": "intervals",
                "intervals": [{"well": w, "mdMin": a, "mdMax": b} for w, a, b in self.intervals]}

    @property
    def columns(self) -> list[str]:
        """Curve / position columns this clause reads."""
        if self.kind in ("range", "codes"):
            return [self.curve]
        if self.kind == "polygon":
            return [self.x, self.y]
        return []

    def mask(self, rows: Rows) -> np.ndarray:
        if self.kind == "range":
            v = rows.column(self.curve)
            ok = ~np.isnan(v)
            if self.min is not None:
                ok &= v >= self.min
            if self.max is not None:
                ok &= v <= self.max
            return ok
        if self.kind == "polygon":
            poly = np.array(self.points, dtype=float)
            px, py = rows.column(self.x).astype(float), rows.column(self.y).astype(float)
            with np.errstate(invalid="ignore", divide="ignore"):
                if self.log_x:
                    px = np.where(px > 0, np.log10(np.where(px > 0, px, 1.0)), np.nan)
                    poly[:, 0] = np.log10(poly[:, 0])
                if self.log_y:
                    py = np.where(py > 0, np.log10(np.where(py > 0, py, 1.0)), np.nan)
                    poly[:, 1] = np.log10(poly[:, 1])
            return points_in_polygon(px, py, poly)
        if self.kind == "wells":
            return rows.in_wells(set(self.wells))
        if self.kind == "zones":
            codes = [rows.zone_codes[z] for z in self.zones if z in rows.zone_codes]
            return np.isin(rows.column("ZONE"), codes)
        if self.kind == "codes":
            return np.isin(rows.column(self.curve), self.codes)
        out = np.zeros(rows.n, dtype=bool)
        md = rows.column("MD")
        for well, a, b in self.intervals:
            out |= rows.in_wells({well}) & (md >= a) & (md <= b)
        return out


@dataclass
class MarkGroup:
    """Every brush made in one place: union of ``include`` minus union of ``exclude``."""

    key: str = ""
    include: list[Clause] = field(default_factory=list)
    exclude: list[Clause] = field(default_factory=list)

    def mask(self, rows: Rows) -> np.ndarray:
        if self.include:
            out = np.zeros(rows.n, dtype=bool)
            for c in self.include:
                out |= c.mask(rows)
        else:
            out = np.ones(rows.n, dtype=bool)
        for c in self.exclude:
            out &= ~c.mask(rows)
        return out


@dataclass
class Marking:
    groups: list[MarkGroup] = field(default_factory=list)
    invert: bool = False

    @classmethod
    def from_dict(cls, d: dict | None) -> "Marking":
        """Parse the JSON shape; raises ``ValueError`` with a readable message when malformed."""
        d = d or {}
        if not isinstance(d, dict):
            raise ValueError("A marking must be an object with a list of groups.")
        groups = []
        for g in d.get("groups") or []:
            if not isinstance(g, dict):
                raise ValueError("A marking group must be an object.")
            group = MarkGroup(
                str(g.get("key") or ""),
                [Clause.from_dict(c) for c in g.get("include") or []],
                [Clause.from_dict(c) for c in g.get("exclude") or []],
            )
            if group.include or group.exclude:
                groups.append(group)
        return cls(groups, bool(d.get("invert")))

    def to_dict(self) -> dict:
        return {
            "groups": [{"key": g.key, "include": [c.to_dict() for c in g.include],
                        "exclude": [c.to_dict() for c in g.exclude]} for g in self.groups],
            "invert": self.invert,
        }

    @property
    def is_empty(self) -> bool:
        """No brush at all: nothing is marked (also when ``invert`` is set)."""
        return not self.groups

    @property
    def clauses(self) -> list[Clause]:
        return [c for g in self.groups for c in (*g.include, *g.exclude)]

    @property
    def columns(self) -> list[str]:
        """Curves the marking reads, beyond the position columns every sample table has."""
        seen = dict.fromkeys(c for clause in self.clauses for c in clause.columns)
        return [c for c in seen if c not in POSITION_COLUMNS and c != "ZONE"]

    def mask(self, rows: Rows) -> np.ndarray:
        """Boolean array: which of ``rows`` are marked."""
        if self.is_empty:
            return np.zeros(rows.n, dtype=bool)
        out = np.ones(rows.n, dtype=bool)
        for g in self.groups:
            out &= g.mask(rows)
        return ~out if self.invert else out


@dataclass
class Selection:
    """A marking made part of a :class:`~logatlas.model.Filter`.

    ``mode`` ``"keep"`` keeps only the samples the marking selects, ``"exclude"``
    drops them. ``label`` is free text for the UI (what the rule says).
    """

    marking: Marking
    mode: str = "keep"
    label: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "Selection":
        if not isinstance(d, dict) or d.get("mode") not in ("keep", "exclude"):
            raise ValueError("A selection rule needs a mode: 'keep' or 'exclude'.")
        return cls(Marking.from_dict(d.get("marking")), d["mode"], str(d.get("label") or ""))

    def to_dict(self) -> dict:
        return {"mode": self.mode, "marking": self.marking.to_dict(), "label": self.label}

    def passes(self, rows: Rows) -> np.ndarray:
        """Which of ``rows`` survive this rule. A rule without brushes changes nothing."""
        if self.marking.is_empty:
            return np.ones(rows.n, dtype=bool)
        m = self.marking.mask(rows)
        return m if self.mode == "keep" else ~m


# ------------------------------------------------------------------------- runs
def md_runs(md: np.ndarray, keep: np.ndarray, resolution: float = 0.0) -> np.ndarray:
    """``(k, 2)`` array ``[md_start, md_end]`` of each run of consecutive kept samples.

    A run ends halfway to the neighbouring sample (at the sample itself at the
    ends of the well), so a sample's own MD lies inside its run whatever
    rounding a display applies and neighbouring runs never overlap. With
    ``resolution`` > 0, runs separated by less than that many metres are merged
    - for displays that cannot show finer detail anyway.
    """
    md = np.asarray(md, dtype=float)
    keep = np.asarray(keep, dtype=bool)
    if md.size == 0 or not keep.any():
        return np.zeros((0, 2))
    edges = np.r_[md[0], (md[1:] + md[:-1]) / 2, md[-1]]
    change = np.flatnonzero(np.diff(np.r_[False, keep, False].astype(np.int8)))
    runs = np.column_stack([edges[change[::2]], edges[change[1::2]]])
    if resolution > 0 and len(runs) > 1:
        gap = runs[1:, 0] - runs[:-1, 1]
        first = np.r_[True, gap >= resolution]  # run starts a merged group
        starts = runs[first, 0]
        ends = runs[np.r_[first[1:], True], 1]
        runs = np.column_stack([starts, ends])
    return runs
