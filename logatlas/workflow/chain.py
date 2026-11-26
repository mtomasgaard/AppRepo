"""The live model chain on an open project: recording runs, telling what is out of
date, and bringing it up to date by re-running stored recipes.

* :func:`recorded` wraps the endpoints that produce chain results
  (``modeling_run``, ``modeling_realizations``, ``modeling_net_to_gross``,
  ``sat_grid_apply``, ``simready_derive``): every successful call stores its
  recipe and the fingerprints of its inputs (:mod:`.graph`).
* :func:`status` evaluates the graph against the project as it is now.
* :func:`update` re-runs out-of-date nodes in dependency order with their stored
  recipes - through ``api.invoke`` of the same endpoints, so the engines are the
  ones the views use, with the same seeds: an upstream change shows up as a
  change of the model, not as a new random draw.
* :func:`run_volumes` is the chain's volumes node: ``simready_volumetrics`` with
  the recipe's properties, plus the spread over a realisation set.

Inputs that the backend cannot know by itself (the UI's data filter) are passed
in by the caller; ``None`` means "not checked" and keeps the recipe's own.
"""

from __future__ import annotations

import copy
import datetime
import functools
import hashlib
import logging
import time
import weakref

import numpy as np

from ..saturation.contacts import ContactModel
from ..saturation.model import SaturationModel
from ..saturation.store import get_setup
from ..simready.simulator import _contacts_signature, _model_signature
from .graph import STAGE_LABELS, Call, Input, Node, ancestors, descendants, evaluate, fingerprint, order
from .recipes import MODELING_METHODS, describe_call, job_filter, rename_in, with_filter
from .store import get_workflow, save_workflow

log = logging.getLogger(__name__)

# headline quantities of the volumes node (VolumeTotals keys)
VOLUME_HEADLINE = ("grv", "nrv", "pv", "hcpv", "hcpvOil", "hcpvGas", "stoiip", "giipFree", "giip", "nCells")
VOLUME_SPREAD = ("pv", "hcpv", "stoiip", "giipFree", "giip")
MAX_VOLUME_CASES = 100


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- fingerprints
def array_fp(values: np.ndarray, scope: tuple[int, int] | None = None, cache: dict | None = None) -> str:
    """Content hash of a property array (or of layers ``scope``). ``cache`` memoises it per array
    object for the lifetime of one evaluation (arrays can be changed in place, so never longer)."""
    key = (id(values), scope)
    if cache is not None:
        hit = cache.get(key)
        if hit is not None and hit[0]() is values:
            return hit[1]
    a = values if scope is None else values[:, :, scope[0]:scope[1]]
    fp = hashlib.blake2b(np.ascontiguousarray(a).tobytes(), digest_size=10).hexdigest()
    if cache is not None:
        cache[key] = (weakref.ref(values), fp)
    return fp


def set_members(model, name: str, role: str | None = None) -> list:
    """Properties of realisation set ``name`` (``role`` 'realization' = the stored members, in order)."""
    props = [p for p in model.props.values() if (p.meta or {}).get("set") == name
             and (role is None or p.meta.get("role") == role)]
    return sorted(props, key=lambda p: (p.meta.get("realization") if p.meta.get("realization") is not None else -1, p.name))


def _filter_text(f: dict | None) -> str:
    """'INCL <= 60, 7 wells' - the parts of a data filter that change what a model sees."""
    f = f or {}
    parts = []
    for c in f.get("cutoffs") or []:
        lo, hi = c.get("min"), c.get("max")
        if lo is not None and hi is not None:
            parts.append(f"{lo} <= {c.get('curve')} <= {hi}")
        elif hi is not None:
            parts.append(f"{c.get('curve')} <= {hi}")
        elif lo is not None:
            parts.append(f"{c.get('curve')} >= {lo}")
    if f.get("wells"):
        parts.append(f"{len(f['wells'])} wells")
    if f.get("wellTypes"):
        parts.append("well types " + "/".join(map(str, f["wellTypes"])))
    if f.get("discrete"):
        parts.append("codes of " + ", ".join(f["discrete"]))
    if f.get("selections"):
        parts.append(f"{len(f['selections'])} marking rule(s)")
    if f.get("applyExclusions") is False:
        parts.append("exclusions off")
    if f.get("weighting") not in (None, "md"):
        parts.append(f"weighting {f['weighting']}")
    for k in ("tvdssRange", "mdRange"):
        if f.get(k):
            parts.append(f"{k} {f[k]}")
    return ", ".join(parts) or "no filter"


class ChainProbe:
    """:class:`~.graph.Probe` on an open project. ``current_filter`` is the UI's data filter
    (None: modelling jobs keep the filter of their recipe)."""

    def __init__(self, project, current_filter: dict | None = None):
        self.project = project
        self.model = project.grid
        self.filter = job_filter(current_filter) if current_filter is not None else None
        self.setup = get_setup(project)
        self._cache: dict = {}

    def prop_fp(self, name: str, scope=None) -> str | None:
        model = self.model
        if model is None:
            return None
        p = model.props.get(name)
        if p is not None:
            return array_fp(p.values, scope, self._cache)
        members = set_members(model, name)
        if members:
            return fingerprint([(m.name, array_fp(m.values, scope, self._cache)) for m in members])
        return None

    def input_fp(self, inp: Input, call: Call) -> str | None:
        if inp.kind == "property":
            return self.prop_fp(inp.name, inp.scope)
        if inp.kind == "contacts":
            c = self.setup.contacts
            return fingerprint(repr(_contacts_signature(c)) if inp.name == "sw" else c.to_dict())
        if inp.kind == "satModel":
            m = self.setup.model
            return fingerprint(_model_signature(m.to_dict()) if m is not None else None)
        if inp.kind == "filter":
            recipe = job_filter(((call.params.get("params") or {}).get("filter")))
            return fingerprint(self.filter if self.filter is not None else recipe)
        if inp.kind == "dataEdits":
            p = self.project
            return fingerprint([[e.to_dict() for e in p.exclusions], p.position_uncertainty_settings()])
        return None

    def output_fp(self, name: str) -> str | None:
        p = self.model.props.get(name) if self.model is not None else None
        return array_fp(p.values, None, self._cache) if p is not None else None

    def recipe_fp(self, call: Call) -> str:
        return fingerprint([call.method, _without_filter(call.method, call.params)])

    def describe(self, inp: Input, call: Call, producer: Node | None) -> str:
        if inp.kind == "property":
            if self.prop_fp(inp.name) is None:
                return f"its input {inp.name} is missing"
            if producer is not None:
                return f"{inp.name} changed ({STAGE_LABELS.get(producer.stage, producer.stage).lower()} was re-run)"
            return f"{inp.name} changed (not made by the chain)"
        if inp.kind == "contacts":
            return ("the saved fluid contacts or fluid properties changed" if inp.name == "sw"
                    else "the saved contacts, fluid properties or volume factors changed")
        if inp.kind == "satModel":
            return "the saved saturation-height model changed"
        if inp.kind == "filter":
            old = (call.params.get("params") or {}).get("filter")
            return f"the data filter changed ({_filter_text(job_filter(old))} -> {_filter_text(self.filter)})"
        if inp.kind == "dataEdits":
            return "manual exclusions or position-uncertainty settings changed"
        return f"{inp.key} changed"


def _without_filter(method: str, params: dict) -> dict:
    """The recipe without the data filter (the filter is an input of its own)."""
    if method not in ("modeling_run", "modeling_realizations"):
        return params
    out = dict(params)
    out["params"] = {k: v for k, v in (params.get("params") or {}).items() if k != "filter"}
    return out


# ---------------------------------------------------------------- headline numbers
def _zone_means(model, values: np.ndarray) -> list[dict]:
    out = []
    zones = model.zones or []
    for z in zones:
        sub = values[:, :, z.k0:z.k1]
        d = np.isfinite(sub)
        if d.any():
            out.append({"zone": z.name, "mean": float(sub[d].mean()), "n": int(d.sum())})
    return out


def property_headline(model, node: Node) -> dict | None:
    """Mean per zone (continuous) or code fractions (discrete) of the node's main property."""
    name = node.outputs[0] if node.outputs else None
    if node.set:  # a realisation set: its cell-wise mean (continuous) or most probable facies
        name = next((n for n in (f"{node.set}_mean", f"{node.set}_mode") if n in model.props), name)
    p = model.props.get(name or "")
    if p is None:
        return None
    v = p.values[np.isfinite(p.values)]
    out = {"kind": "discrete" if p.discrete else "continuous", "property": p.name, "n": int(v.size)}
    if node.set:
        out["nRealisations"] = len(set_members(model, node.set, "realization")) or None
        first = next((m for m in set_members(model, node.set) if m.meta.get("intervals")), None)
        if first is not None:
            n_real = [iv.get("nRealizations") for iv in first.meta["intervals"].values() if iv.get("nRealizations")]
            out["nSimulated"] = max(n_real) if n_real else None
    if not v.size:
        return out
    if p.discrete:
        codes, counts = np.unique(v.astype(np.int64), return_counts=True)
        out["fractions"] = [{"code": int(c), "name": p.codes.get(int(c)) or str(int(c)), "fraction": float(n / v.size)}
                            for c, n in zip(codes, counts)]
    else:
        out["mean"] = float(v.mean())
        out["zones"] = _zone_means(model, p.values)
    return out


def volume_headline(result: dict) -> dict:
    t = result.get("totals") or {}
    out = {"kind": "volumes", **{k: t.get(k) for k in VOLUME_HEADLINE},
           "properties": result.get("properties"), "swKind": result.get("swKind")}
    real = result.get("realisations")
    if real:
        stats = real.get("statistics") or {}
        out["realisations"] = {
            "set": real.get("set"), "n": len(real.get("cases") or []), "varied": real.get("varied"),
            "statistics": {q: {k: stats[q][k] for k in ("n", "mean", "std", "p10", "p50", "p90")}
                           for q in VOLUME_SPREAD if q in stats},
        }
    return out


# ---------------------------------------------------------------- recording
def _saved_equal(project, params: dict, contacts_too: bool = True, model_too: bool = True) -> dict:
    """The recipe without ``contacts`` / ``model`` overrides that equal the saved set-up: the call
    then refers to the project's set-up (an input of its own) instead of a copy of it."""
    setup = get_setup(project)
    out = dict(params)
    if contacts_too and out.get("contacts") is not None:
        try:
            if ContactModel.from_dict(out["contacts"]).to_dict() == setup.contacts.to_dict():
                out.pop("contacts")
        except Exception:  # noqa: BLE001 - an invalid override stays embedded; the endpoint validated it
            pass
    if model_too and out.get("model") is not None and setup.model is not None:
        try:
            if SaturationModel.from_dict(out["model"]).to_dict() == setup.model.to_dict():
                out.pop("model")
        except Exception:  # noqa: BLE001
            pass
    return out


def _normalise(project, method: str, params: dict, result: dict) -> dict:
    """The recipe as it should be stored: explicit about what the endpoint resolved by default."""
    params = copy.deepcopy({k: v for k, v in params.items() if v is not None})
    model = project.grid
    if method == "sat_grid_apply":
        name = str(params.get("name") or "SW_SHF")
        meta = model.props[name].meta if name in model.props else {}
        for k in ("porosity", "permeability", "rockTypeProperty"):
            if meta.get(k):
                params[k] = meta[k]
        params["name"] = name
        return _saved_equal(project, params)
    if method == "simready_derive":
        return _saved_equal(project, params, model_too=False)
    if method == "volumes":
        return _saved_equal(project, params, model_too=False)
    return params


def _embedded_notes(node: Node) -> list[str]:
    out = []
    for c in node.calls.values():
        if c.method in ("sat_grid_apply", "simready_derive", "volumes") and c.params.get("contacts") is not None:
            out.append("made with unsaved contacts (the working set-up of the Simulation model view); a re-run uses "
                       "those, not the saved ones")
        if c.method == "sat_grid_apply" and c.params.get("model") is not None:
            out.append("made with a saturation-height model that is not the saved one; a re-run uses that model")
    return list(dict.fromkeys(out))


def record(api, method: str, params: dict, result: dict, ms: float | None = None) -> Node | None:
    """Store a successful call of ``method`` as (part of) a chain node."""
    project = api.project
    if project is None or project.grid is None:
        return None
    model = project.grid
    wf = get_workflow(project)
    params = _normalise(project, method, params, result or {})
    info = describe_call(project, model, method, params, result)
    node = wf.nodes.get(info.node_id)
    if node is None or node.method != method:
        node = Node(info.node_id, info.stage, method, [])
    elif method == "volumes" and node.calls and next(iter(node.calls.values())).params != params:
        node.headline = None  # volumes of other properties: no "change since the previous run" to show
    if method not in ("modeling_run", "modeling_realizations"):
        node.calls = {}
    probe = ChainProbe(project)
    call = Call(info.key, method, params, info.inputs, info.order)
    call.ran = {"recipe": probe.recipe_fp(call), "inputs": {i.key: probe.input_fp(i, call) for i in call.inputs},
                "at": _now(), "ms": ms}
    node.calls[info.key] = call
    node.stage, node.set = info.stage, info.set
    node.outputs = list(dict.fromkeys([*info.outputs, *(o for o in node.outputs if o in model.props)]))
    # another node that made one of these outputs no longer does
    for other in list(wf.nodes.values()):
        if other.id == node.id:
            continue
        if other.id in node.outputs:
            del wf.nodes[other.id]
            continue
        other.outputs = [o for o in other.outputs if o not in node.outputs]
        if not other.outputs and other.method != "volumes":
            del wf.nodes[other.id]
    node.output_fp = {o: probe.output_fp(o) for o in node.outputs}
    node.previous = node.headline
    node.headline = volume_headline(result) if method == "volumes" else property_headline(model, node)
    notes = list((result or {}).get("notes") or []) + list((result or {}).get("warnings") or [])
    node.notes = list(dict.fromkeys([*notes, *_embedded_notes(node)]))
    node.updated, node.ms = _now(), ms
    wf.nodes[node.id] = node
    save_workflow(project, wf)
    return node


def recorded(fn):
    """Endpoint decorator: record every successful call as a chain recipe. Recording never
    makes the endpoint fail (a problem is logged)."""

    @functools.wraps(fn)
    def wrapper(api, **params):
        t0 = time.perf_counter()
        result = fn(api, **params)
        if api.state.get(WHATIF_FLAG):
            return result  # a what-if run on temporary properties is not part of the model
        try:
            record(api, fn.__name__, params, result, round((time.perf_counter() - t0) * 1000, 1))
        except Exception:  # noqa: BLE001 - the chain must never break a run
            log.exception("could not record %s in the model chain", fn.__name__)
        return result

    return wrapper


# ---------------------------------------------------------------- maintenance hooks
def forget_properties(api, names: list[str]) -> None:
    """Properties were removed: nodes that made only those are dropped, others lose them."""
    project = api.project
    if project is None:
        return
    wf = get_workflow(project)
    gone = set(names)
    changed = False
    for node in list(wf.nodes.values()):
        if node.method == "volumes":
            continue
        if set(node.outputs) & gone or (node.set and node.set in gone):
            node.outputs = [o for o in node.outputs if o not in gone]
            changed = True
            if not node.outputs or node.id in gone:
                del wf.nodes[node.id]
    if changed:
        save_workflow(project, wf)


def rename_properties(api, mapping: dict[str, str]) -> None:
    """Properties were renamed: outputs, ids and every recipe that refers to them follow."""
    project = api.project
    if project is None or not mapping:
        return
    wf = get_workflow(project)
    model = project.grid
    nodes = {}
    for node in wf.nodes.values():
        for old, new in mapping.items():
            node.outputs = [new if o == old else o for o in node.outputs]
            node.output_fp = {(new if k == old else k): v for k, v in node.output_fp.items()}
            if node.set == old:
                node.set = new
            if node.id == old:
                node.id = new
            for call in node.calls.values():
                params = rename_in(call.params, old, new)
                if call.method in MODELING_METHODS and params.get("name") == old:
                    params["name"] = new
                call.params = params
                if call.ran:
                    recorded_inputs = call.ran.get("inputs") or {}
                    call.ran["inputs"] = {k.replace(f":{old}", f":{new}", 1) if f":{old}" in k else k: v
                                          for k, v in recorded_inputs.items()}
                    call.ran["recipe"] = ChainProbe(project).recipe_fp(call)
                call.inputs = [Input(i.kind, new if i.name == old else i.name, i.scope) for i in call.inputs]
        nodes[node.id] = node
    wf.nodes = nodes
    if model is not None:
        save_workflow(project, wf)


def setup_saved(api) -> None:
    """Contacts / model were saved: recipes holding a copy equal to the saved set-up now refer to it
    (a call made with the working set-up the user has just saved is current, not stale)."""
    project = api.project
    if project is None:
        return
    wf = get_workflow(project)
    probe = ChainProbe(project)
    changed = False
    for node in wf.nodes.values():
        for call in node.calls.values():
            if call.method not in ("sat_grid_apply", "simready_derive", "volumes"):
                continue
            new = _saved_equal(project, call.params, model_too=call.method == "sat_grid_apply")
            if new == call.params:
                continue
            call.params = new
            info = describe_call(project, project.grid, call.method, new, None)
            call.inputs = info.inputs
            if call.ran:
                for i in call.inputs:
                    call.ran["inputs"].setdefault(i.key, probe.input_fp(i, call))
                call.ran["recipe"] = probe.recipe_fp(call)
            changed = True
        if changed:
            node.notes = [n for n in node.notes if not n.startswith("made with")] + _embedded_notes(node)
    if changed:
        save_workflow(project, wf)


# ---------------------------------------------------------------- volumes node
def _realisation_cases(api, params: dict, base: dict) -> dict | None:
    """The volumes over a realisation set: one case per stored member. When the volumes' Sw is the
    chain's saturation-height property and the set is a porosity set, Sw is recomputed for every case
    from the saturation-height model with that case's porosity (and the matching member of a
    permeability set co-simulated with it), so the Sw follows each realisation."""
    from ..simready.volumetrics import case_statistics

    project = api.project
    model = project.grid
    wf = get_workflow(project)
    set_name = str(params["realisationSet"])
    members = set_members(model, set_name, "realization")
    if not members:
        raise ValueError(f"Realisation set {set_name} has no stored members (run it with keep > 0).")
    members = members[:MAX_VOLUME_CASES]
    set_node = next((n for n in wf.nodes.values() if n.set == set_name), None)
    if set_node is not None and set_node.stage == "facies":
        raise ValueError(f"{set_name} is a facies realisation set: volumes over realisations need a porosity, N/G or Sw "
                         "set (model porosity per facies of the facies set to carry it through).")
    role = {"ntg": "ntg", "sw": "sw"}.get(set_node.stage if set_node else "", "porosity")
    sw_node = next((n for n in wf.nodes.values() if n.method == "sat_grid_apply" and base.get("sw") in n.outputs), None)
    sw_live = bool(params.get("swFromModel", True)) and role == "porosity" and sw_node is not None
    perm_set = None
    if sw_live:
        # a permeability set co-simulated with this porosity set: its member r goes with porosity member r
        for n in wf.nodes.values():
            if n.set and n.set != set_name and any(
                    ((c.params.get("params") or {}).get("secondary") or {}).get("property") == set_name for c in n.calls.values()):
                perm_set = n.set
    sw_call = next(iter(sw_node.calls.values())) if sw_node else None
    plain = {k: v for k, v in params.items() if k not in ("realisationSet", "swFromModel", "realisations")}
    cases = []
    for r, m in enumerate(members):
        if sw_live:
            sp = sw_call.params
            perm = sp.get("permeability")
            if perm_set:
                pm = next((q.name for q in set_members(model, perm_set, "realization") if q.meta.get("realization") == m.meta.get("realization")), None)
                perm = pm or perm
            sw_model = {"porosity": m.name, "permeability": perm, "rockTypeProperty": sp.get("rockTypeProperty"),
                        "integration": sp.get("integration") or "cell"}
            if sp.get("model") is not None:
                sw_model["model"] = sp["model"]
            q = {**plain, "porosity": m.name, "swModel": sw_model}
            if sp.get("contacts") is not None and "contacts" not in q:
                q["contacts"] = sp["contacts"]
            v = api.invoke("simready_volumetrics", **q)
            props = {"porosity": m.name, "ntg": base.get("ntg"), "sw": "(saturation-height model)", "sg": None,
                     "permeability": perm}
        else:
            q = {**plain, role: m.name}
            v = api.invoke("simready_volumetrics", **q)
            props = {k: q.get(k) for k in ("porosity", "ntg", "sw", "sg")}
        cases.append({"label": f"#{r + 1}", "member": m.name, "properties": props, "totals": v["totals"]})
    varied = [role]
    if sw_live:
        varied += (["permeability"] if perm_set else []) + ["sw"]
    return {"set": set_name, "cases": cases, "statistics": case_statistics(cases), "varied": varied,
            "permeabilitySet": perm_set, "swFromModel": sw_live}


def run_volumes(api, params: dict) -> dict:
    """The chain's volumes: ``simready_volumetrics`` with the recipe (and the spread over
    ``realisationSet`` when given). Recorded as the 'volumes' node."""
    t0 = time.perf_counter()
    plain = {k: v for k, v in params.items() if k not in ("realisationSet", "swFromModel")}
    result = api.invoke("simready_volumetrics", **plain)
    result = dict(result)
    if params.get("realisationSet"):
        result["realisations"] = _realisation_cases(api, params, plain)
    record(api, "volumes", params, result, round((time.perf_counter() - t0) * 1000, 1))
    return result


def set_volumes(api, params: dict) -> dict:
    """Define the volumes step with ``params`` and compute them - unless that is the recipe the step
    already has and it is current (the views call this whenever their volume inputs settle)."""
    project = api.require_project()
    wf = get_workflow(project)
    node = wf.nodes.get("volumes")
    wanted = _normalise(project, "volumes", params, {})
    if node is not None and node.calls and next(iter(node.calls.values())).params == wanted:
        st = evaluate(order(wf.node_list()), ChainProbe(project)).get("volumes")
        if st is not None and st.state == "current":
            return {"changed": False, "volumes": None}
    return {"changed": True, "volumes": run_volumes(api, params)}


# ---------------------------------------------------------------- what the model reads
# a role of a downstream input -> the stage of the chain that models it
ROLE_STAGES = {"porosity": "porosity", "permeability": "permeability", "rockType": "facies", "ntg": "ntg"}
# a modelled property is the model's for its role once it fills (almost) the whole grid: a porosity
# run in one zone of three is not yet a porosity the volumes can read
MIN_COVERAGE = 0.95


def chain_properties(project) -> dict[str, str]:
    """For each role (porosity, permeability, rockType, ntg) the grid property the model chain
    made for it: the latest single-property step of that stage whose output is in the grid and
    defined in at least 95 % of the active cells. Downstream inputs default to these, so editing
    a modelling step moves what is computed from it (not an imported property beside it)."""
    grid = project.grid
    if grid is None:
        return {}
    n_active = int(grid.active.sum()) or 1
    best: dict[str, tuple[str, str]] = {}
    for node in get_workflow(project).node_list():
        if node.set or node.method not in ("modeling_run", "modeling_net_to_gross") or not node.outputs:
            continue
        role = next((r for r, s in ROLE_STAGES.items() if s == node.stage), None)
        p = grid.props.get(node.outputs[0])
        if role is None or p is None:
            continue
        if (np.isfinite(p.values) & grid.active).sum() < MIN_COVERAGE * n_active:
            continue
        if role not in best or (node.updated or "") > best[role][0]:
            best[role] = (node.updated or "", p.name)
    return {r: name for r, (_, name) in best.items()}


# recipe keys that name a property a downstream step reads, by method
_READ_KEYS = {
    "sat_grid_apply": (("porosity", "porosity"), ("permeability", "permeability"), ("rockTypeProperty", "rockType")),
    "volumes": (("porosity", "porosity"), ("ntg", "ntg"), ("sw", "sw")),
}


def _reads(node: Node, producers: dict[str, str], modelled: dict[str, str]) -> list[dict]:
    """What a Sw / volumes step reads: per role the property (or N/G constant), the step that
    made it (None = imported or not from the chain), and the chain's own property for that role
    when the step reads another one."""
    keys = _READ_KEYS.get(node.method)
    call = next(iter(node.calls.values()), None)
    if not keys or call is None:
        return []
    out = []
    for key, role in keys:
        v = call.params.get(key)
        if v is None and role not in ("ntg",):
            continue
        prop = v if isinstance(v, str) else None
        alt = modelled.get(role)
        out.append({
            "role": role, "property": prop, "constant": float(v) if isinstance(v, (int, float)) else None,
            "producer": producers.get(prop) if prop else None,
            "alternative": alt if alt and alt != prop else None,
        })
    return out


# ---------------------------------------------------------------- status and update
def _node_dict(node: Node, st, model, reads: list[dict] | None = None) -> dict:
    calls = []
    for c in node.ordered_calls():
        calls.append({"key": c.key, "method": c.method, "params": c.params, "ranAt": (c.ran or {}).get("at"),
                      "ms": (c.ran or {}).get("ms"), "error": c.error})
    label = STAGE_LABELS.get(node.stage, node.stage)
    intervals = [c.key for c in node.ordered_calls() if c.key]
    return {
        "id": node.id, "stage": node.stage, "stageLabel": label, "method": node.method,
        "label": node.id if node.method != "volumes" else "Volumes",
        "intervals": intervals, "outputs": node.outputs, "set": node.set,
        "missing": [o for o in node.outputs if model is None or o not in model.props],
        "state": st.state, "reasons": st.reasons, "upstream": st.upstream, "downstream": st.downstream,
        "calls": calls, "headline": node.headline, "previous": node.previous, "notes": node.notes,
        "updated": node.updated, "ms": node.ms, "reads": reads or [],
    }


def status(api, current_filter: dict | None = None) -> dict:
    """The chain in dependency order with every node's state and why."""
    project = api.require_project()
    wf = get_workflow(project)
    nodes = order(wf.node_list())
    states = evaluate(nodes, ChainProbe(project, current_filter))
    counts = {s: 0 for s in ("current", "stale", "failed", "never")}
    for s in states.values():
        counts[s.state] += 1
    producers = {o: n.id for n in nodes for o in n.outputs}
    modelled = chain_properties(project)
    return {
        "nodes": [_node_dict(n, states[n.id], project.grid, _reads(n, producers, modelled)) for n in nodes],
        "counts": counts,
        "autoUpdate": wf.auto_update,
        "savedTo": wf.path,
        "origin": wf.origin,
        "gridLoaded": project.grid is not None,
        "filterChecked": current_filter is not None,
    }


def _run_node(api, node: Node, current_filter: dict | None) -> dict:
    """Re-run every call of ``node`` with its recipe. Returns {id, ok, ms, error, before, after}."""
    project = api.project
    wf = get_workflow(project)
    before = node.headline
    t0 = time.perf_counter()
    error = None
    for call in node.ordered_calls():
        params = with_filter(call.method, call.params, current_filter)
        try:
            if call.method == "volumes":
                run_volumes(api, params)
            else:
                api.invoke(call.method, **params)
        except Exception as exc:  # noqa: BLE001 - reported per node, the update goes on with the others
            error = str(exc) or type(exc).__name__
            current = wf.nodes.get(node.id)
            if current is not None and call.key in current.calls:
                current.calls[call.key].error = error
            break
    ms = round((time.perf_counter() - t0) * 1000, 1)
    current = wf.nodes.get(node.id, node)
    if error is None:
        current.previous = before
        current.ms = ms
    save_workflow(project, wf)
    return {"id": node.id, "stage": node.stage, "ok": error is None, "ms": ms, "error": error,
            "before": before, "after": current.headline if error is None else before}


def update(api, from_: str | None = None, to: str | None = None, ids: list[str] | None = None,
           current_filter: dict | None = None) -> dict:
    """Re-run the out-of-date nodes (between ``from_`` and ``to``, or only ``ids``) in dependency order
    with their stored recipes, and report what changed."""
    project = api.require_project()
    if project.grid is None:
        raise ValueError("No 3D grid is loaded: load the grid first, then rebuild the model.")
    wf = get_workflow(project)
    t0 = time.perf_counter()
    all_nodes = order(wf.node_list())
    known = {n.id for n in all_nodes}
    for x in (from_, to, *(ids or [])):
        if x is not None and x not in known:
            raise ValueError(f"The model chain has no step {x!r}.")
    targets = set(known)
    if from_:
        targets &= descendants(all_nodes, from_)
    if to:
        targets &= ancestors(all_nodes, to)
    if ids:
        targets &= set(ids)
    ran, skipped = [], []
    for n in all_nodes:
        if n.id not in targets:
            continue
        node = wf.nodes.get(n.id)
        if node is None:
            continue
        states = evaluate(order(wf.node_list()), ChainProbe(project, current_filter))
        st = states[node.id]
        if st.state == "current":
            continue
        blocked = [u for u in st.upstream if states[u].state != "current"]
        if blocked:
            skipped.append({"id": node.id, "reason": f"waits for {', '.join(blocked)}, which is not up to date"})
            continue
        ran.append(_run_node(api, node, current_filter))
    out = status(api, current_filter)
    rerun = {r["id"] for r in ran if r["ok"]}
    out.update({
        "ran": ran, "skipped": skipped,
        "untouched": [n["id"] for n in out["nodes"] if n["id"] not in rerun and n["id"] not in {s["id"] for s in skipped}],
        "totalMs": round((time.perf_counter() - t0) * 1000, 1),
    })
    return out


# ---------------------------------------------------------------- what-if
WHATIF_FLAG = "workflowWhatIf"
WHATIF_PREFIX = "__whatif__"


def whatif(api, node_id: str, key: str, params: dict, current_filter: dict | None = None) -> dict:
    """The effect of edited parameters of one call of step ``node_id`` on everything downstream,
    BEFORE they are stored: the edited call and every dependent recipe are run on temporary copies
    of the properties (``__whatif__<name>``), the volumes computed from those, and every temporary
    property removed again. Nothing of the stored model or its chain changes. Realisation sets
    downstream are left out (and named in ``notes``)."""
    project = api.require_project()
    model = project.grid
    if model is None:
        raise ValueError("No 3D grid is loaded.")
    wf = get_workflow(project)
    node = wf.nodes.get(node_id)
    if node is None:
        raise ValueError(f"The model chain has no step {node_id!r}.")
    if key not in node.calls:
        raise ValueError(f"{node_id} has no recipe for {key or 'its interval'}; run it there first.")
    t0 = time.perf_counter()
    nodes = order(wf.node_list())
    affected = descendants(nodes, node_id)
    sets = {n.id for n in nodes if n.set and n.id in affected and n.id != node_id}
    skipped = set()
    for s in sets:
        skipped |= descendants(nodes, s)
    run_nodes = [n for n in nodes if n.id in affected and n.id not in skipped]
    mapping: dict[str, str] = {}
    for n in run_nodes:
        for o in n.outputs:
            mapping[o] = WHATIF_PREFIX + o
        if n.set:
            mapping[n.set] = WHATIF_PREFIX + n.set
    stored = wf.nodes.get("volumes")
    states = evaluate(nodes, ChainProbe(project, current_filter))
    out_nodes, volumes, notes = [], None, []
    if skipped:
        notes.append("Not included (realisation sets and what depends on them): " + ", ".join(sorted(skipped)) + ".")
    api.state[WHATIF_FLAG] = True
    try:
        for n in run_nodes:
            for o in n.outputs:  # start from the stored property, so intervals not re-run are kept
                p = model.props.get(o)
                if p is not None:
                    model.add_property(mapping[o], p.values, discrete=p.discrete, codes=p.codes, curve=None,
                                       meta=copy.deepcopy(p.meta))
            for call in n.ordered_calls():
                prm = params if (n.id == node_id and call.key == key) else call.params
                prm = with_filter(call.method, prm, current_filter)
                for old, new in mapping.items():
                    prm = rename_in(prm, old, new)
                prm = copy.deepcopy(prm)
                if prm.get("name") in mapping:
                    prm["name"] = mapping[prm["name"]]
                if isinstance(prm.get("outputs"), dict):
                    prm["outputs"] = {k: mapping.get(v, v) for k, v in prm["outputs"].items()}
                if call.method == "volumes":
                    plain = {k: v for k, v in prm.items() if k not in ("realisationSet", "swFromModel")}
                    volumes = volume_headline(api.invoke("simready_volumetrics", **plain))
                    if prm.get("realisationSet"):
                        notes.append("The what-if volumes are those of the base properties; the spread over the "
                                     "realisation set is not recomputed.")
                else:
                    api.invoke(call.method, **prm)
            if n.method != "volumes":
                tmp = Node(n.id, n.stage, n.method, [mapping[o] for o in n.outputs], set=mapping.get(n.set) if n.set else None)
                h = property_headline(model, tmp)
                if h is not None:
                    h["property"] = n.outputs[0] if n.outputs else n.id
                out_nodes.append({"id": n.id, "stage": n.stage, "stored": n.headline, "storedState": states[n.id].state, "whatIf": h})
    finally:
        api.state.pop(WHATIF_FLAG, None)
        for name in [nm for nm in model.props if nm.startswith(WHATIF_PREFIX)]:
            model.remove_property(name)
        session = (api.state.get("modeling") or {}).get("session")
        if session is not None:
            for name in [nm for nm in session.qc if nm.startswith(WHATIF_PREFIX)]:
                session.qc.pop(name, None)
        api.invalidate()
    return {
        "id": node_id, "key": key, "nodes": out_nodes,
        "volumes": {"stored": stored.headline, "storedState": states["volumes"].state, "whatIf": volumes} if stored else None,
        "ran": [n.id for n in run_nodes], "notes": notes,
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def set_auto_update(api, on: bool) -> None:
    project = api.require_project()
    wf = get_workflow(project)
    wf.auto_update = bool(on)
    save_workflow(project, wf)


def forget_node(api, node_id: str) -> None:
    project = api.require_project()
    wf = get_workflow(project)
    if node_id not in wf.nodes:
        raise ValueError(f"The model chain has no step {node_id!r}.")
    del wf.nodes[node_id]
    save_workflow(project, wf)
