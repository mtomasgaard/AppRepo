"""Data-quality endpoints: what is used, what is not, and why.

Horizontal and high-angle sections are indispensable in producing fields and
at the same time the least trustworthy log data (tool response, invasion and
anisotropy effects, and above all uncertain vertical placement). LogAtlas
therefore lets the user decide what goes into every analysis:

* geometry cutoffs on the derived ``INCL`` / ``TVDUNC`` curves (part of the
  ordinary filter - nothing special is needed here);
* manual exclude-intervals per well, optionally for specific curves only;
* the sample weighting (``filter.weighting``).

These endpoints manage the exclusions and the position-uncertainty settings,
and report, per well, which stretches pass a filter so views can dim the rest.
"""

from __future__ import annotations

import numpy as np

from ..edits import save_edits
from ..model import Exclusion, Filter
from .core import ApiError, endpoint


def _edits_dict(api, saved_to=None) -> dict:
    project = api.require_project()
    return {
        "exclusions": [ex.to_dict() for ex in project.exclusions],
        "positionUncertainty": project.position_uncertainty_settings(),
        "savedTo": str(saved_to) if saved_to else api.state.get("editsPath"),
    }


@endpoint
def data_edits(api):
    """The project's data-quality edits: manual exclusions and position-uncertainty settings."""
    return _edits_dict(api)


@endpoint(mutates=True)
def set_exclusions(api, exclusions: list):
    """Replace the project's manual exclude-intervals and save them.

    Each item: ``{well, mdMin, mdMax, reason?, curves?}``; ``curves`` empty or
    missing excludes every sample in the interval, otherwise only those curves
    are blanked there.
    """
    project = api.require_project()
    parsed: list[Exclusion] = []
    for i, item in enumerate(exclusions or []):
        try:
            ex = Exclusion.from_dict(item)
        except (KeyError, TypeError, ValueError):
            raise ApiError(f"Exclusion {i + 1} needs a well, mdMin and mdMax.") from None
        if ex.well not in project.wells:
            raise ApiError(f"Exclusion {i + 1}: unknown well {ex.well!r}.")
        if not (np.isfinite(ex.md_min) and np.isfinite(ex.md_max)) or ex.md_max <= ex.md_min:
            raise ApiError(f"Exclusion {i + 1} ({ex.well}): the interval is empty.")
        unknown = [c for c in ex.curves if c not in project.curves]
        if unknown:
            raise ApiError(f"Exclusion {i + 1} ({ex.well}): unknown curve(s) {', '.join(unknown)}.")
        parsed.append(ex)
    project.exclusions = parsed
    path = save_edits(project)
    api.state["editsPath"] = str(path) if path else None
    # A data-quality edit is where in-place changes to well data are expected to be picked up
    # too (exclusions themselves are read per request): rebuild the sample store and the
    # results derived from it. Unchanged positions and depths keep their sample thickness and
    # grid-cell location (see SampleStore).
    project.touch()
    api.invalidate()
    return _edits_dict(api, path)


@endpoint(mutates=True)
def set_position_uncertainty(api, inclinationDeg: float | None = None, depthFraction: float | None = None,
                             approxFraction: float | None = None):
    """Change the survey-error assumptions behind the ``TVDUNC`` curve and recompute it.

    ``inclinationDeg``: 1-sigma inclination error in degrees (default 0.22, an indicative basic-MWD
    figure including BHA sag; see ``model.DEFAULT_INCLINATION_SIGMA_DEG``).
    ``depthFraction``: 1-sigma along-hole depth error as a fraction of depth (default 0.00056).
    ``approxFraction``: extra 1-sigma error of a path that is only approximated from picks (or assumed
    vertical), as a fraction of the along-hole distance to the nearest known point (default 0.1).
    """
    project = api.require_project()
    settings = project.position_uncertainty_settings()
    if inclinationDeg is not None:
        if not 0 <= float(inclinationDeg) <= 5:
            raise ApiError("Inclination error must be between 0 and 5 degrees.")
        settings["inclinationDeg"] = float(inclinationDeg)
    if depthFraction is not None:
        if not 0 <= float(depthFraction) <= 0.05:
            raise ApiError("Depth error must be a fraction between 0 and 0.05 (5%).")
        settings["depthFraction"] = float(depthFraction)
    if approxFraction is not None:
        if not 0 <= float(approxFraction) <= 1:
            raise ApiError("The approximate-path error must be a fraction between 0 and 1.")
        settings["approxFraction"] = float(approxFraction)
    project.meta["positionUncertainty"] = settings
    project.update_geometry_curves()
    path = save_edits(project)
    api.state["editsPath"] = str(path) if path else None
    api.invalidate()
    return _edits_dict(api, path)


def _runs(md: np.ndarray, keep: np.ndarray) -> list[list[float]]:
    """[md_start, md_end] of each run of consecutive kept samples (half-sample padded)."""
    if md.size == 0 or not keep.any():
        return []
    edges = np.r_[md[0], (md[1:] + md[:-1]) / 2, md[-1]]
    change = np.flatnonzero(np.diff(np.r_[False, keep, False].astype(np.int8)))
    return [[float(edges[a]), float(edges[b])] for a, b in zip(change[::2], change[1::2])]


@endpoint(cache=True)
def filter_intervals(api, filter: dict | None = None, wells: list | None = None, curve: str | None = None):
    """Per well, the measured-depth intervals whose samples pass ``filter``.

    Lets a view draw what is used solid and the rest dimmed, at any zoom level.
    The well and zone parts of the filter are applied like everything else, so
    a well outside the selection simply has no passing interval. With ``curve``
    a sample must also have a valid value of that curve (after curve-specific
    exclusions) to pass. ``excluded`` lists the manual exclusions touching the
    well, with their reasons, so they can be labelled.
    """
    project = api.require_project()
    if curve is not None and curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    flt = Filter.from_dict(filter)
    names = [w for w in project.wells if wells is None or w in wells]
    # rows of the columnar sample store that pass (and have the curve): the same rows a
    # samples() table would hold, without building it
    store = project.sample_store()
    idx, values = store.select(list(dict.fromkeys(([curve] if curve else []) + flt.extra_columns)), flt)
    if curve:
        idx = idx[~np.isnan(values(curve, idx))]
    passed = np.zeros(store.n, dtype=bool)
    passed[idx] = True
    out = []
    n_pass_total = n_total = 0
    for name in names:
        k = store.slot.get(name)
        md = store.column("MD")[store.offsets[k]:store.offsets[k + 1]] if k is not None else np.zeros(0)
        kept = passed[store.offsets[k]:store.offsets[k + 1]] if k is not None else np.zeros(0, dtype=bool)
        n_pass_total += int(kept.sum())
        n_total += int(md.size)
        out.append(
            {
                "name": name,
                "pass": _runs(md, kept),
                "nPass": int(kept.sum()),
                "nTotal": int(md.size),
                "excluded": [ex.to_dict() for ex in project.exclusions if ex.well == name] if flt.apply_exclusions else [],
            }
        )
    return {"wells": out, "nPass": n_pass_total, "nTotal": n_total}


@endpoint(cache=True)
def well_geometry_summary(api):
    """Per well: how much of the logged path is low-angle, high-angle and horizontal, and how
    uncertain its deepest point is - the numbers behind well-type chips and filter presets.

    Classes by inclination from vertical: ``vertical`` < 15 deg, ``deviated`` 15-60,
    ``highAngle`` 60-80, ``horizontal`` >= 80. A well's ``type`` is the steepest class that
    makes up at least 50 m (or 10 %) of its path.
    """
    project = api.require_project()
    bounds = [("vertical", 0.0, 15.0), ("deviated", 15.0, 60.0), ("highAngle", 60.0, 80.0), ("horizontal", 80.0, 181.0)]
    wells = []
    for name, well in project.wells.items():
        df = well.data
        if df.empty or "INCL" not in df.columns:
            wells.append({"name": name, "type": "unknown", "metres": {}, "maxInclination": None, "maxTvdUncertainty": None})
            continue
        s = project.samples([], Filter(wells=[name], apply_exclusions=False))
        incl = df["INCL"].to_numpy(dtype=float)
        dmd = s["DMD"].to_numpy(dtype=float)
        metres = {label: float(dmd[(incl >= lo) & (incl < hi)].sum()) for label, lo, hi in bounds}
        total = sum(metres.values())
        kind = "vertical"
        for label, _, _ in bounds:
            if metres[label] >= min(50.0, 0.1 * total) and metres[label] > 0:
                kind = label
        wells.append(
            {
                "name": name,
                "type": kind,
                "metres": metres,
                "maxInclination": float(np.nanmax(incl)),
                "maxTvdUncertainty": float(np.nanmax(df["TVDUNC"].to_numpy(dtype=float))),
            }
        )
    counts = {label: sum(1 for w in wells if w["type"] == label) for label, _, _ in bounds}
    return {"wells": wells, "counts": counts, "classes": [{"type": lb, "minIncl": lo, "maxIncl": min(hi, 180.0)} for lb, lo, hi in bounds]}

