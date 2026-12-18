"""What each recorded endpoint call means for the chain: its stage, the key of the
call within its node, its outputs and its inputs.

The recipe of a call is the exact keyword arguments of an existing endpoint, so
re-running it is ``api.invoke(method, **params)``: nothing about the modelling or
saturation engines is re-implemented here.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

from .graph import Input

# endpoints whose calls become chain nodes
MODELING_METHODS = ("modeling_run", "modeling_realizations", "modeling_net_to_gross")
RECORDED = (*MODELING_METHODS, "sat_grid_apply", "simready_derive", "volumes")

# keys of a simready_derive parameter object that name grid properties
_DERIVE_PROPERTY_KEYS = ("source", "porosity", "permeability", "ntg", "property", "a", "b")
# keys of a volumes recipe that name grid properties
_VOLUME_PROPERTY_KEYS = ("porosity", "ntg", "sw", "sg", "swl", "mask")


@dataclass
class CallInfo:
    node_id: str
    stage: str
    key: str  # the call's key within its node ('' for single-call nodes, the interval for modelling)
    order: int
    outputs: list[str]
    inputs: list[Input]
    set: str | None = None


def job_filter(f: dict | None) -> dict:
    """The data filter as a modelling job uses it: the zone selection does not apply (the
    interval is chosen by grid layers), everything else does."""
    out = dict(f or {})
    out.pop("zones", None)
    return out


def modeling_stage(project, job: dict) -> str:
    """facies / porosity / permeability / ntg / property, from what a modelling job models."""
    if job.get("netCutoffs"):
        return "ntg"
    meta = project.curves.get(job.get("curve") or "")
    kind = job.get("kind") or ("facies" if meta is not None and meta.kind == "discrete" and meta.family != "netflag" else "continuous")
    if kind == "facies":
        return "facies"
    family = meta.family if meta is not None else None
    return {"porosity": "porosity", "perm": "permeability", "netflag": "ntg"}.get(family, "property")


def interval_of(model, job: dict) -> tuple[str, int, int]:
    """(label, k0, k1) of the interval a modelling job fills, as the engine resolves it."""
    from ..modeling.params import resolve_interval

    _, k0, k1, label = resolve_interval(model, job.get("zone"), job.get("kRange"))
    return label, k0, k1


def _job_property_inputs(job: dict, scope: tuple[int, int]) -> list[Input]:
    names: list[str] = []
    pf = job.get("perFacies") or {}
    if pf.get("property"):
        names.append(str(pf["property"]))
    if (job.get("secondary") or {}).get("property"):
        names.append(str(job["secondary"]["property"]))
    for o in (pf.get("overrides") or {}).values():
        sec = (o or {}).get("secondary") or {}
        if sec.get("property"):
            names.append(str(sec["property"]))
    return [Input("property", n, scope) for n in dict.fromkeys(names)]


def describe_call(project, model, method: str, params: dict, result: dict | None) -> CallInfo:
    """Node id, stage, key, outputs and inputs of a recorded call.

    ``result`` is the endpoint's result (it names what was created); None when only the
    recipe is known (re-planning without running).
    """
    result = result or {}
    if method in ("modeling_run", "modeling_realizations"):
        job = params["params"]
        label, k0, k1 = interval_of(model, job)
        inputs = _job_property_inputs(job, (k0, k1)) + [Input("filter"), Input("dataEdits")]
        stage = modeling_stage(project, job)
        name = str(params["name"]).strip()
        if method == "modeling_run":
            outputs = [result.get("property") or name, *(result.get("extraProperties") or [])]
            return CallInfo(name, stage, label, k0, outputs, inputs)
        outputs = [*(result.get("summaries") or {}).values(), *(result.get("realizations") or [])]
        return CallInfo(name, stage, label, k0, list(outputs), inputs, set=name)
    if method == "modeling_net_to_gross":
        name = str(params.get("name") or "NTG")
        return CallInfo(name, "ntg", "", 0, [result.get("property") or name], [Input("property", str(params["facies"]))])
    if method == "sat_grid_apply":
        name = str(params.get("name") or "SW_SHF")
        outputs = list(result.get("created") or [name, *(params.get("outputs") or {}).values()])
        inputs = [Input("property", str(params[k])) for k in ("porosity", "permeability", "rockTypeProperty") if params.get(k)]
        if params.get("contacts") is None:
            inputs.append(Input("contacts", "sw"))
        if params.get("model") is None:
            inputs.append(Input("satModel"))
        return CallInfo(name, "sw", "", 0, outputs, inputs)
    if method == "simready_derive":
        name = str(params["name"])
        p = params.get("params") or {}
        names = [str(p[k]) for k in _DERIVE_PROPERTY_KEYS if isinstance(p.get(k), str) and p.get(k)]
        names += [str(c.get("property")) for c in p.get("conditions") or [] if isinstance(c, dict) and c.get("property")]
        if model is not None:
            names = [n for n in names if n in model.props or n == name]  # 'source': 'zones' etc. are not properties
        inputs = [Input("property", n) for n in dict.fromkeys(names) if n != name]
        if params.get("operation") == "regions" and p.get("source") in ("contacts", "rockTypes"):
            if params.get("contacts") is None:
                inputs.append(Input("contacts", "sw"))
            if p.get("source") == "rockTypes":
                inputs.append(Input("satModel"))
        return CallInfo(name, "derived", "", 0, [result.get("created") or name], inputs)
    if method == "volumes":
        names = [str(params[k]) for k in _VOLUME_PROPERTY_KEYS if isinstance(params.get(k), str) and params.get(k)]
        if params.get("realisationSet"):
            names.append(str(params["realisationSet"]))
        inputs = [Input("property", n) for n in dict.fromkeys(names)]
        if params.get("contacts") is None:
            inputs.append(Input("contacts", "all"))
        return CallInfo("volumes", "volumes", "", 0, [], inputs)
    raise ValueError(f"{method} is not part of the model chain")


def with_filter(method: str, params: dict, current: dict | None) -> dict:
    """The recipe with the current data filter (modelling jobs only); ``current`` None keeps it."""
    if current is None or method not in ("modeling_run", "modeling_realizations"):
        return params
    out = copy.deepcopy(params)
    out["params"]["filter"] = job_filter(current)
    return out


# keys whose string value names a grid property (or a realisation set) in any recipe
_PROPERTY_KEYS = {"property", "source", "porosity", "permeability", "ntg", "sw", "sg", "swl", "mask", "a", "b",
                  "rockTypeProperty", "facies", "realisationSet"}


def rename_in(params, old: str, new: str):
    """The recipe with every reference to property ``old`` replaced by ``new`` (a renamed
    property). Only values under keys that name properties are touched, so a curve of the
    same name is not."""
    if isinstance(params, dict):
        return {k: (new if (k in _PROPERTY_KEYS and v == old) else rename_in(v, old, new)) for k, v in params.items()}
    if isinstance(params, list):
        return [rename_in(v, old, new) for v in params]
    return params
