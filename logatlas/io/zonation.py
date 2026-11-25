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
  section) simply switch the zone again at each pick.
* **A discrete zone log** (e.g. RMS ``Zone``): codes are mapped by label to
  a project-wide zone list ordered by the log's code values; labels listed in
  ``exclude`` (e.g. "Above", "Below") become -1 (no zone).
"""

from __future__ import annotations

import heapq
import re
from collections import defaultdict
from typing import Iterable

import numpy as np
import pandas as pd

from ..model import NO_ZONE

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

    The zone switches at the first sample at or below each pick.
    """
    md = np.asarray(md, dtype=float)
    codes = np.full(md.shape, NO_ZONE, dtype=np.int16)
    if picks.empty or not order:
        return codes
    index = {n: i for i, n in enumerate(order)}
    p = picks[["name", "md"]].dropna().sort_values("md", kind="stable")
    depths: list[float] = []
    states: list[int] = []
    current = NO_ZONE
    for depth, g in p.groupby("md", sort=True):
        tops = [index[n] for n in g["name"] if n in index]
        bases = [base_of(n) for n in g["name"]]
        if tops:
            current = max(tops)
        elif current != NO_ZONE and order[current] in bases:
            current = NO_ZONE
        else:
            continue
        depths.append(float(depth))
        states.append(current)
    if not depths:
        return codes
    i = np.searchsorted(np.asarray(depths), md, side="right") - 1
    ok = i >= 0
    codes[ok] = np.asarray(states, dtype=np.int16)[i[ok]]
    return codes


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
