"""Property-modelling endpoints: populate a grid interval from the wells, interactively.

Thin wrappers over :mod:`logatlas.modeling` (theory: docs/modeling.md; wire
types: frontend/src/lib/api/types.modeling.ts). The interactive loop is

    modeling_describe  -> what can be modelled on the loaded grid
    modeling_defaults  -> a complete parameter object proposed from the data
    modeling_data      -> "data analysis": blocked cells, transforms, data variograms
    modeling_preview   -> one slice of the model for a parameter object (fast)
    modeling_run       -> the whole interval as a grid property, with QC
    modeling_realizations -> N realisations summarised (mean, std, P10/P50/P90 ...)

Results are ordinary grid properties: every ``grid_*`` endpoint shows them and
``grid_property_export`` / ``modeling_export`` write them to ROFF or GRDECL.

Every numpy array in a result travels as a typed array (float32 / int32).
Indices on the wire are 1-based, as in the grid endpoints. xtgeo is optional:
without it every method fails with the same message as the grid endpoints.
"""

from __future__ import annotations

import functools
import inspect
import os
import threading

import numpy as np

from ..encoding import nd
from ..grid.model import XTGEO_MISSING, GridError, xtgeo_available
from ..workflow.chain import forget_properties, recorded, rename_properties
from .core import ApiError, endpoint


def _wire(obj):
    """Wrap every numpy array of a result for binary transport."""
    if isinstance(obj, np.ndarray):
        if obj.dtype == bool:
            return nd(obj, "u1")
        return nd(obj, "i4" if np.issubdtype(obj.dtype, np.integer) else "f4")
    if isinstance(obj, dict):
        return {k: _wire(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_wire(v) for v in obj]
    return obj


def _session(api):
    """The modelling session of the loaded grid (caches), rebuilt when the project, the
    grid or the well data changed."""
    from ..modeling.engine import Session

    project = api.require_project()
    model = project.grid
    if model is None:
        raise ApiError("No 3D grid is loaded. Load one first (grid_load).")
    generation = api.generation
    state = api.state.get("modeling")
    if state is None or state["session"].project is not project or state["session"].model is not model:
        state = {"session": Session(project, model), "generation": generation, "lock": threading.RLock()}
        api.state["modeling"] = state
    elif state["generation"] != generation:
        # something else changed the project (exclusions, uncertainty settings, a property):
        # keep what depends on the well paths and the grid only
        old = state["session"]
        new = Session(project, model)
        new._location, new._boxes = old._location, old._boxes
        new.qc = {name: qc for name, qc in old.qc.items() if name in model.props}
        state.update(session=new, generation=generation)
    return state


def _changed(api, state) -> None:
    """Our own change to the grid: refresh cached grid responses, keep the session."""
    api.invalidate()
    state["generation"] = api.generation


def _modeling(fn):
    """Common frame: xtgeo check, session + lock, user-facing errors."""

    @functools.wraps(fn)
    def wrapper(api, **params):
        from ..modeling.variogram import ModelingError

        if not xtgeo_available():
            raise ApiError(XTGEO_MISSING)
        try:
            state = _session(api)
            with state["lock"]:
                return _wire(fn(api, state, **params))
        except (ModelingError, GridError) as exc:
            raise ApiError(str(exc)) from exc

    # the registry reads parameter names from the signature: hide the injected `state`
    sig = inspect.signature(fn)
    wrapper.__signature__ = sig.replace(parameters=[p for n, p in sig.parameters.items() if n != "state"])
    return wrapper


def _params(api, state, params):
    from ..modeling.params import parse

    session = state["session"]
    return parse(params, session.project, session.model)


# --------------------------------------------------------------------- describe
@endpoint
@_modeling
def modeling_describe(api, state):
    """What can be modelled: intervals with their simbox, log curves, grid properties, options."""
    from ..modeling.defaults import describe

    return describe(state["session"])


@endpoint
@_modeling
def modeling_defaults(api, state, curve: str | None = None, netCutoffs: list | None = None, zone: str | None = None,
                      kRange: list | None = None, filter: dict | None = None, kind: str | None = None,
                      scaleUp: dict | None = None, perFacies: dict | None = None):
    """Default parameters for a curve (or net cutoffs) in an interval, proposed from the data."""
    from ..modeling.defaults import defaults

    return defaults(state["session"], {
        "curve": curve, "netCutoffs": netCutoffs, "zone": zone, "kRange": kRange, "filter": filter, "kind": kind,
        "scaleUp": scaleUp, "perFacies": perFacies,
    })


@endpoint
@_modeling
def modeling_data(api, state, params: dict):
    """Data analysis for a parameter object: blocked cells, declustering, fitted transforms
    (or facies proportion curves) and the data variograms against the model. Nothing is simulated."""
    from ..modeling.engine import data_analysis

    return data_analysis(state["session"], _params(api, state, params))


# ------------------------------------------------------------- preview and runs
@endpoint
@_modeling
def modeling_preview(api, state, params: dict, axis: str = "k", index: int | None = None, realization: int = 0):
    """One slice (K layer, or I / J section) of the model the parameters would produce.

    Exactly the slice of the full run with the same parameters, seed and realisation."""
    from ..modeling.engine import preview

    return preview(state["session"], _params(api, state, params), axis, index, int(realization))


@endpoint(mutates=True)
@recorded
@_modeling
def modeling_run(api, state, params: dict, name: str, realization: int = 0):
    """Model the interval into grid property ``name`` (other intervals of an existing
    modelling result of that name are kept) and return its QC. Kriging also writes
    ``<name>_kstd`` (kriging standard deviation in normal-score units)."""
    from ..modeling.engine import run

    result = run(state["session"], _params(api, state, params), name, int(realization))
    _changed(api, state)
    return result


@endpoint(mutates=True)
@recorded
@_modeling
def modeling_realizations(api, state, params: dict, name: str, n: int = 20, keep: int = 0):
    """``n`` realisations summarised cell by cell as properties ``<name>_mean, _std, _p10, _p50,
    _p90`` (facies: ``<name>_prob_<code>`` and ``<name>_mode``); the first ``keep`` are stored
    as ``<name>_r001`` ... . All carry ``meta.set = name``."""
    from ..modeling.engine import realizations

    result = realizations(state["session"], _params(api, state, params), str(name).strip(), int(n), int(keep))
    _changed(api, state)
    return result


@endpoint(mutates=True)
@recorded
@_modeling
def modeling_net_to_gross(api, state, facies: str, netCodes: list, name: str = "NTG"):
    """N/G from a facies property: 1 where the facies code is in ``netCodes``, else 0."""
    from ..modeling.engine import net_to_gross

    result = net_to_gross(state["session"], facies, [int(c) for c in netCodes or []], name)
    _changed(api, state)
    return result


# ------------------------------------------------------------ results management
@endpoint
@_modeling
def modeling_qc(api, state, property: str, interval: str | None = None):
    """QC of the last run that wrote ``property`` (all intervals, or one)."""
    session = state["session"]
    qc = session.qc.get(property)
    if not qc:
        raise ApiError(f"No QC is stored for {property!r} (QC is kept for runs of this session only).")
    if interval is not None and interval not in qc:
        raise ApiError(f"{property!r} has no QC for interval {interval!r} (available: {', '.join(qc)}).")
    return {"property": property, "intervals": {interval: qc[interval]} if interval is not None else qc}


@endpoint
@_modeling
def modeling_properties(api, state):
    """Modelling results on the grid and the realisation sets they form."""
    from ..modeling.properties import listing

    session = state["session"]
    return listing(session.model, session.qc)


@endpoint(mutates=True)
@_modeling
def modeling_rename(api, state, name: str, newName: str):
    """Rename a modelling result, or the common prefix of a realisation set."""
    from ..modeling.properties import rename

    session = state["session"]
    mapping = rename(session.model, name, newName, session.qc)
    rename_properties(api, {**mapping, name: str(newName).strip()})
    _changed(api, state)
    return {"renamed": mapping}


@endpoint(mutates=True)
@_modeling
def modeling_remove(api, state, name: str):
    """Remove a modelling result, or every member of a realisation set."""
    from ..modeling.properties import remove

    session = state["session"]
    removed = remove(session.model, name, session.qc)
    forget_properties(api, [*removed, name])
    _changed(api, state)
    return {"removed": removed}


@endpoint
@_modeling
def modeling_export(api, state, names: list, directory: str, format: str = "roff"):
    """Write properties (a name may also be a realisation set: all its members) to
    ``directory`` as one ROFF or GRDECL file each. A relative directory is inside the project folder."""
    from ..modeling.properties import export

    session = state["session"]
    if not directory:
        raise ApiError("Choose a folder to export to.")
    directory = os.path.expanduser(str(directory))
    if not os.path.isabs(directory) and session.project.path:
        base = session.project.path if os.path.isdir(session.project.path) else os.path.dirname(session.project.path)
        directory = os.path.join(base, directory)
    return {"directory": os.path.abspath(directory), "format": str(format or "roff").lower(),
            "files": export(session.model, list(names or []), directory, format)}
