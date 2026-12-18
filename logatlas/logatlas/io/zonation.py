"""Zonation: a global stratigraphic zone order and per-sample zone codes.

Two sources:

* **Tops (well picks).** Pick names are normalised (a trailing " Top" is
  stripped; "<name> Base" marks the base of zone <name>). Wells see different
  subsets of the picks and some picks coincide, so the global order is derived
  from every *observed* above/below relation: for each well the first
  (shallowest) occurrence of each pick is ranked by MD, each pair votes
  "a above b", and the majority relations are topologically sorted with the
  mean relative depth rank as tie-breaker (and to break any cycle). In a well
  a zone runs from its top pick to the next pick below; a Base pick ends its
  zone (no zone below it until the next top); where several tops coincide,
  the stratigraphically deepest one starts (the others have zero thickness).
  Repeated picks (horizontal wells re-entering a zone, wells climbing back up
  section) follow the well's direction of travel: crossing the top of the
  zone the well is in means leaving it upward (see :func:`zonation_from_picks`),
  so picks named after the horizon (Petrel / RMS well tops) and picks named
  after the zone entered (Volve) both work.
* **A discrete zone log** (e.g. RMS ``Zone``): codes are mapped by label to
  a project-wide zone list ordered by the log's code values; labels listed in
  ``exclude`` (e.g. "Above", "Below") become -1 (no zone), but their code
  order still says whether such a sample lies above or below the zones.

Both record, for the unzoned samples, where they lie in the zone order
(``Well.unzoned_rank``), so a zone run can tell a top boundary from a base.
"""

from __future__ import annotations

import heapq
import math
import re
from collections import defaultdict
from typing import Iterable

import numpy as np
import pandas as pd

from ..model import NO_ZONE

# Steepest bed dip assumed when deciding whether a well can cross a surface upward
# (see `zonation_from_picks`).
MAX_BED_DIP = 10.0

_TOP_RE = re.compile(r"[\s_\-]+top$", re.IGNORECASE)
_BASE_RE = re.compile(r"[\s_\-]+base$", re.IGNORECASE)
# CamelCase / prefixed forms used by RMS-style exports: "TopVolantis", "Top_Hugin", "BaseVolantis"
_TOP_PREFIX_RE = re.compile(r"^(?:Top|TOP|top)(?:[\s_\-]+|(?=[A-Z]))")
_BASE_PREFIX_RE = re.compile(r"^(?:Base|BASE|base)(?:[\s_\-]+|(?=[A-Z]))")


def strip_top(name: str) -> str:
    """'Hugin Fm. Top' -> 'Hugin Fm.', 'TopVolantis' -> 'Volantis'; other names unchanged."""
    s = " ".join(str(name).split())
    t = _TOP_RE.sub("", s)
    if t == s:
        t = _TOP_PREFIX_RE.sub("", s)
    return t if t else s


def base_of(name: str) -> str | None:
    """'Hugin Fm. Base' / 'BaseVolantis' -> the zone it ends; None if not a base pick."""
    s = " ".join(str(name).split())
    for rx in (_BASE_RE, _BASE_PREFIX_RE):
        if rx.search(s):
            t = rx.sub("", s)
            return t or None
    return None


def stratigraphic_order(picks: pd.DataFrame, exclude: Iterable[str] = ()) -> list[str]:
    """Global top-to-bottom order of zone names from picks (columns ``well, name, md``).

    ``name`` must already be normalised with :func:`strip_top`. Base picks and
    excluded names do not define zones and are ignored here.
    """
    excl = set(exclude)
    p = picks[["well", "name", "md"]].dropna()
    p = p[~p["name"].isin(excl) & p["name"].map(lambda n: base_of(n) is None)]
    names = list(dict.fromkeys(p["name"]))
    if not names:
        return []
    votes: dict[tuple[str, str], int] = defaultdict(int)
    rank_sum: dict[str, float] = defaultdict(float)
    rank_n: dict[str, int] = defaultdict(int)
    for _, g in p.groupby("well", sort=False):
        first = g.groupby("name", sort=False)["md"].min().sort_values(kind="stable")
        mds = first.to_numpy()
        ws = first.index.tolist()
        distinct = np.unique(mds)
        for i, a in enumerate(ws):
            # relative rank of this depth within the well (coincident picks share it)
            r = np.searchsorted(distinct, mds[i]) / max(len(distinct) - 1, 1)
            rank_sum[a] += r
            rank_n[a] += 1
            for j in range(i + 1, len(ws)):
                if mds[j] > mds[i]:
                    votes[(a, ws[j])] += 1
    key = {n: (rank_sum[n] / rank_n[n] if rank_n[n] else 0.5) for n in names}
    succ: dict[str, set[str]] = defaultdict(set)
    indeg = {n: 0 for n in names}
    for (a, b), v in votes.items():
        if v > votes.get((b, a), 0) and b not in succ[a]:
            succ[a].add(b)
            indeg[b] += 1
    heap = [(key[n], n) for n in names if indeg[n] == 0]
    heapq.heapify(heap)
    done: list[str] = []
    remaining = set(names)
    while remaining:
        if not heap:  # cycle: release the shallowest-ranked remaining name
            n = min(remaining, key=lambda m: (key[m], m))
            heap = [(key[n], n)]
        _, n = heapq.heappop(heap)
        if n not in remaining:
            continue
        remaining.discard(n)
        done.append(n)
        for m in succ[n]:
            if m in remaining:
                indeg[m] -= 1
                if indeg[m] == 0:
                    heapq.heappush(heap, (key[m], m))
    return done


def zones_from_picks(md: np.ndarray, picks: pd.DataFrame, order: list[str]) -> np.ndarray:
    """Zone code (index into ``order``) for each sample at ``md`` from one well's picks.

    The zone switches at the first sample at or below each pick; see
    :func:`zonation_from_picks` for how the direction of travel is followed.
    """
    return zonation_from_picks(md, picks, order)[0]


def zonation_from_picks(
    md: np.ndarray, picks: pd.DataFrame, order: list[str], tvdss: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Zone codes, stratigraphic ranks of unzoned samples, and notes, from one well's picks.

    Walks the picks in MD order, following the well's direction of travel
    through the stratigraphy (picks at the same MD are one crossing):

    * a top pick "X" crossed while the well is **inside X** means the well
      leaves X upward (a climbing lateral crossing a horizon-named pick). It
      returns to the zone it was in before it entered X from above, or - if
      that is not known - to the zone above X in ``order`` (unzoned when X is
      the shallowest zone). With the samples' ``tvdss`` given, this reading
      needs a hole inclination at the pick of at least ``90 - MAX_BED_DIP``
      degrees: a hole going down more steeply cannot cross a surface dipping
      less than ``MAX_BED_DIP`` from below, so such a pick is a restatement
      (e.g. a fault-repeat pair) and the well stays in X;
    * a top pick "X" crossed from anywhere else enters X (a downward
      crossing; also a well climbing into X when picks are named after the
      zone entered, as in the Volve picks). Coinciding tops enter the deepest
      of them (the others have zero thickness here);
    * "X Base" crossed while inside X means leaving X downward: the samples
      below are unzoned (rank ``X + 0.5``: below X) until the next pick;
    * "X Base" crossed again after the well left X through its base means
      re-entering X from below.

    Both pick-naming conventions therefore give the same zones: horizon-named
    picks (Petrel / RMS well tops: the same name each time the surface is
    crossed) and zone-entered picks. Repeated sections (Top A, Top B, Top A
    going down across a fault) still enter A again, since the well is in B
    when it crosses the second Top A.

    Returns ``(codes, rank, notes)``: ``rank`` is the stratigraphic position of
    each unzoned sample (``k - 0.5`` above zone k, ``k + 0.5`` below it; NaN
    for zoned samples - see ``Well.unzoned_rank``); ``notes`` lists the picks
    read as upward crossings, for the load report.
    """
    md = np.asarray(md, dtype=float)
    codes = np.full(md.shape, NO_ZONE, dtype=np.int16)
    rank = np.full(md.shape, np.nan)
    notes: list[str] = []
    if picks.empty or not order:
        return codes, rank, notes
    index = {n: i for i, n in enumerate(order)}
    p = picks[["name", "md"]].dropna().sort_values("md", kind="stable")
    depths: list[float] = []
    states: list[tuple[int, float]] = []  # (zone code or NO_ZONE, rank of an unzoned state)
    current: tuple[int, float] = (NO_ZONE, math.nan)
    from_above: dict[int, tuple[int, float]] = {}  # zone -> state the well was in when it entered it from above
    left_by_base: int | None = None  # zone most recently left downward through its base

    def pos(state: tuple[int, float]) -> float:
        return float(state[0]) if state[0] != NO_ZONE else state[1]

    def inclination(at: float) -> float:
        """Hole inclination (deg) over +-5 m around ``at`` from the samples; NaN if unknown."""
        if tvdss is None or md.size < 2:
            return math.nan
        ok = np.isfinite(md) & np.isfinite(tvdss)
        m, z = md[ok], np.asarray(tvdss, dtype=float)[ok]
        if m.size < 2:
            return math.nan
        lo, hi = max(at - 5.0, m[0]), min(at + 5.0, m[-1])
        if hi - lo <= 0:
            return math.nan
        dz = float(np.interp(hi, m, z) - np.interp(lo, m, z))
        return math.degrees(math.acos(max(-1.0, min(1.0, dz / (hi - lo)))))

    for depth, g in p.groupby("md", sort=True):
        tops = sorted({index[n] for n in g["name"] if n in index})
        bases = {index[b] for b in (base_of(n) for n in g["name"]) if b in index}
        zone = current[0]
        new: tuple[int, float] | None = None
        if zone != NO_ZONE and zone in tops and inclination(float(depth)) < 90.0 - MAX_BED_DIP:
            notes.append(f"{order[zone]} at {float(depth):g} m MD crossed again from inside it by a hole "
                         f"going down at {inclination(float(depth)):.0f} deg: read as a repeated pick, zone kept")
            continue
        if zone != NO_ZONE and zone in tops:
            # leaving the current zone upward through its top (and through any coinciding tops above it)
            prev = from_above.get(zone)
            if prev is not None and pos(prev) < tops[0]:  # a known state above (NaN compares False)
                new = prev
            elif tops[0] > 0:
                new = (tops[0] - 1, math.nan)
            else:
                new = (NO_ZONE, -0.5)
            notes.append(f"{order[zone]} at {float(depth):g} m MD crossed from inside: read as leaving it upward")
        elif tops:
            target = tops[-1]
            if math.isnan(pos(current)) or pos(current) < target:
                from_above[target] = current
            new = (target, math.nan)
        elif zone != NO_ZONE and zone in bases:
            left_by_base = zone
            new = (NO_ZONE, zone + 0.5)
        elif zone == NO_ZONE and left_by_base is not None and left_by_base in bases:
            new = (left_by_base, math.nan)
        if new is None:
            continue
        if zone != NO_ZONE and zone in bases and new[0] != zone:
            left_by_base = zone
        current = new
        depths.append(float(depth))
        states.append(current)
    if not depths:
        return codes, rank, notes
    i = np.searchsorted(np.asarray(depths), md, side="right") - 1
    ok = i >= 0
    st_code = np.asarray([s[0] for s in states], dtype=np.int16)
    st_rank = np.asarray([s[1] for s in states], dtype=float)
    codes[ok] = st_code[i[ok]]
    rank[ok] = st_rank[i[ok]]
    # above the first pick: just above the first zone entered
    first = next((s for s in states if s[0] != NO_ZONE), None)
    if first is not None:
        rank[~ok] = first[0] - 0.5
    rank[codes != NO_ZONE] = np.nan
    return codes, rank, notes


def zone_names_from_logs(code_tables: list[dict[int, str]], exclude: Iterable[str] = ()) -> list[str]:
    """Project zone list from the code tables of every well's zone log, ordered by code."""
    excl = set(exclude)
    best: dict[str, int] = {}
    for table in code_tables:
        for code, label in table.items():
            if label in excl:
                continue
            best[label] = min(best.get(label, code), code)
    return sorted(best, key=lambda n: (best[n], n))


def zones_from_log(values: np.ndarray, codes: dict[int, str], order: list[str]) -> np.ndarray:
    """Map a zone-log curve (integer codes) to project zone codes; unknown/excluded -> -1."""
    index = {n: i for i, n in enumerate(order)}
    v = np.asarray(values, dtype=float)
    out = np.full(v.shape, NO_ZONE, dtype=np.int16)
    for code, label in codes.items():
        if label in index:
            out[v == code] = index[label]
    return out


def unzoned_rank_from_log(values: np.ndarray, codes: dict[int, str], order: list[str]) -> np.ndarray:
    """Stratigraphic position of the samples a zone log leaves unzoned (see ``Well.unzoned_rank``).

    An excluded or unknown label (e.g. "Above" = 0, "Below" = 4 around zones
    1-3) lies, by its code value, below the zone with the nearest smaller code
    (rank ``k + 0.5``) or else above the zone with the nearest larger code
    (``k - 0.5``). Missing values and codes absent from the table stay NaN.
    """
    index = {n: i for i, n in enumerate(order)}
    v = np.asarray(values, dtype=float)
    out = np.full(v.shape, np.nan)
    kept = sorted((c, index[lb]) for c, lb in codes.items() if lb in index)
    for code, label in codes.items():
        if label in index:
            continue
        below = [i for c, i in kept if c < code]
        above = [i for c, i in kept if c > code]
        if below:
            out[v == code] = max(below) + 0.5
        elif above:
            out[v == code] = min(above) - 0.5
    return out
