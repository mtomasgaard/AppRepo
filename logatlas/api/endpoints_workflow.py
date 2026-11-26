"""The live model chain (facies -> porosity -> permeability -> N/G -> Sw -> derived
-> volumes): what is out of date, and re-running it from the stored recipes.

Wire types: frontend/src/lib/api/types.workflow.ts. Logic: logatlas/workflow/.

Results are recorded automatically by the endpoints that make them
(``modeling_run``, ``modeling_realizations``, ``modeling_net_to_gross``,
``sat_grid_apply``, ``simready_derive``); the volumes node is defined with
``workflow_set_volumes``. ``filter`` is the UI's global data filter: modelling
jobs whose recipe used another filter are out of date, and an update re-runs
them with this one. Without ``filter`` the recipes' own filters are kept.
"""

from __future__ import annotations

import functools

from ..grid.model import XTGEO_MISSING, GridError, xtgeo_available
from ..saturation.errors import SaturationError
from ..workflow import chain
from .core import ApiError, endpoint


def _user_errors(fn):
    @functools.wraps(fn)
    def wrapper(api, **params):
        if not xtgeo_available():
            raise ApiError(XTGEO_MISSING)
        try:
            return fn(api, **params)
        except (ValueError, GridError, SaturationError) as exc:
            raise ApiError(str(exc)) from exc

    return wrapper


@endpoint
@_user_errors
def workflow_status(api, filter: dict | None = None):
    """The model chain in dependency order: per step its recipe, state (current / stale / failed /
    never) with the reasons, upstream and downstream steps, headline numbers of the last run and
    of the run before, engine notes, and run times."""
    return chain.status(api, filter)


@endpoint(mutates=True)
@_user_errors
def workflow_update(api, filter: dict | None = None, ids: list | None = None, rebuild: bool = False, **params):
    """Re-run the out-of-date steps in dependency order with their stored recipes (same seeds).

    ``from`` / ``to`` (step ids) limit the update to what lies downstream of ``from`` and
    upstream of ``to``; ``ids`` to exactly those steps. ``rebuild`` is the same update over the
    whole chain (after reopening a project every computed property is missing, so everything
    is regenerated). Returns the status plus ``ran`` (per re-run step: before / after headline
    numbers, time, error), ``skipped`` (with the reason) and ``untouched``."""
    unknown = [k for k in params if k not in ("from", "to")]
    if unknown:
        raise ApiError(f"workflow_update: unexpected parameter(s) {unknown}.")
    if rebuild:
        return chain.update(api, None, None, None, filter)
    return chain.update(api, params.get("from"), params.get("to"), [str(i) for i in ids] if ids else None, filter)


@endpoint(mutates=True)
@_user_errors
def workflow_set_volumes(api, params: dict):
    """Define the model's in-place volumes as the last step of the chain and compute them.

    ``params``: the ``simready_volumetrics`` parameters (porosity, ntg, sw, sg, groupBy,
    contactRule, swKind, contacts ...; not ``swModel``), plus optionally ``realisationSet``
    (a modelling realisation set whose stored members replace the property they model; for a
    porosity set the Sw is recomputed per member from the saturation-height model unless
    ``swFromModel`` is false). Returns ``{changed, volumes}``: ``changed`` false (and no volumes)
    when that is already the step's recipe and it is current."""
    if not isinstance(params, dict) or not params.get("porosity"):
        raise ApiError("The volumes need at least a porosity property (params.porosity).")
    if params.get("swModel") is not None:
        raise ApiError("The model's volumes use stored properties; swModel is for a live preview only.")
    return chain.set_volumes(api, dict(params))


@endpoint(mutates=True)
@_user_errors
def workflow_whatif(api, id: str, params: dict, key: str = "", filter: dict | None = None):
    """What the edited ``params`` (the endpoint parameters of call ``key`` of step ``id``: for a
    modelling step ``{params: ModelingParams, name, realization}``) would do downstream, BEFORE they
    are stored: the step and its dependants are run on temporary properties, the volumes computed,
    and the temporary properties removed. Returns per step the stored and the what-if headline
    numbers, and the volumes both ways. Nothing stored changes."""
    return chain.whatif(api, str(id), str(key or ""), dict(params or {}), filter)


@endpoint(mutates=True)
@_user_errors
def workflow_settings(api, autoUpdate: bool):
    """Keep the "Update downstream" setting with the project's recipes."""
    chain.set_auto_update(api, autoUpdate)
    return {"autoUpdate": bool(autoUpdate)}


@endpoint(mutates=True)
@_user_errors
def workflow_forget(api, id: str):
    """Take a step out of the chain (its property stays in the grid, without a recipe)."""
    chain.forget_node(api, str(id))
    return chain.status(api)
