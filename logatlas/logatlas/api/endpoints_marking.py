"""Marking endpoint: where the marked samples sit along every well.

A *marking* is a transient selection of samples made in one display so that
all the others can show it (``logatlas/marking.py``, ``docs/linked-views.md``).
It is evaluated inside the filter - what the filter removes cannot be marked -
and reported as measured-depth runs per well, the one form every display can
use: the map and the 3D view split their well paths by the runs, the log
viewer bands its rows, and plots flag their points (which carry well and MD).

The *marked subset* of any analysis needs no endpoint of its own: call the
analysis with the filter plus ``{"mode": "keep", "marking": ...}`` in
``filter.selections``.
"""

from __future__ import annotations

import numpy as np

from ..encoding import nd
from ..marking import Marking, md_runs, table_rows
from ..model import Filter
from .core import ApiError, endpoint


def parse_marking(project, marking: dict | None) -> Marking:
    """Marking from its JSON shape, checked against the project's curves."""
    try:
        mk = Marking.from_dict(marking)
    except ValueError as exc:
        raise ApiError(f"Invalid marking: {exc}") from exc
    unknown = [c for c in mk.columns if c not in project.curves]
    if unknown:
        raise ApiError(f"The marking uses unknown curve(s): {', '.join(unknown)}.")
    return mk


@endpoint(cache=True)
def marking_intervals(api, marking: dict | None = None, filter: dict | None = None, wells: list | None = None,
                      resolution: float = 0.0):
    """Per well, the measured-depth runs of the samples that pass ``filter`` and are marked.

    ``resolution`` (metres, default 0 = exact) merges runs separated by less
    than that, for displays that cannot resolve finer detail; counts and
    metres are always exact. ``wells`` restricts the answer (default: every
    well of the project; a well outside the filter simply has no runs). An
    empty marking marks nothing.
    """
    project = api.require_project()
    mk = parse_marking(project, marking)
    try:
        flt = Filter.from_dict(filter)
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(f"Invalid filter: {exc}") from exc
    try:
        resolution = max(float(resolution or 0.0), 0.0)
    except (TypeError, ValueError):
        raise ApiError("resolution must be a number of metres.") from None
    names = [w for w in project.wells if wells is None or w in wells]
    s = project.samples(mk.columns, flt)
    marked = mk.mask(table_rows(s, {z.name: z.code for z in project.zones}))
    md_s = s["MD"].to_numpy(dtype=float)
    dmd_s = s["DMD"].to_numpy(dtype=float)
    well_code = s["WELL"].cat.codes.to_numpy()
    code_of = {str(n): i for i, n in enumerate(s["WELL"].cat.categories)}
    out = []
    tot = {"nMarked": 0, "nPass": 0, "nTotal": 0, "mdMarked": 0.0, "mdPass": 0.0, "nRuns": 0, "nWells": 0}
    for name in names:
        df = project.wells[name].data
        md = df["MD"].to_numpy(dtype=float) if not df.empty else np.zeros(0)
        rows = well_code == code_of.get(name, -1)
        sel = rows & marked
        runs = md_runs(md, np.isin(md, md_s[sel]), resolution)
        item = {
            "name": name,
            "runs": nd(runs, "f8"),
            "nRuns": int(len(runs)),
            "nMarked": int(sel.sum()),
            "nPass": int(rows.sum()),
            "nTotal": int(md.size),
            "mdMarked": float(dmd_s[sel].sum()),
            "mdPass": float(dmd_s[rows].sum()),
        }
        out.append(item)
        for k in ("nMarked", "nPass", "nTotal", "mdMarked", "mdPass", "nRuns"):
            tot[k] += item[k]
        tot["nWells"] += int(item["nMarked"] > 0)
    return {"wells": out, **tot, "resolution": resolution}
