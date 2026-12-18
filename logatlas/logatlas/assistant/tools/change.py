"""Tools that change the project or its model, or write files. Each call raises an approval the
USER answers in the panel (allow once / allow for this conversation / deny); the sentence says
what will change. They call the endpoints through ``Api.call`` like a click does, so the state
lock and the cache behave as for the UI."""

from __future__ import annotations

from .base import BOOL, CHANGE, INT, NUM, STR, Output, ToolContext, ToolError, ToolSpec, arr, d, obj
from ..policy import REFRESH, change_sentence, endpoint_kind
from ..reduce import round_sig

VARIO_KEYS = ("majorRange", "minorRange", "verticalRange", "azimuth", "nugget", "type")


def _deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in (patch or {}).items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _model_params(ctx: ToolContext, args: dict) -> tuple[dict, dict]:
    """(the parameters run_model will use, the proposal they start from)."""
    curve, zone = args.get("curve"), args.get("zone")
    if not curve or not zone:
        raise ToolError("run_model needs a curve and a zone.")
    q = {"curve": curve, "zone": zone}
    if args.get("perFacies"):
        q["perFacies"] = {"property": args["perFacies"]}
    proposal = ctx.call_raw("modeling_defaults", q)["params"]
    params = _deep_merge(proposal, args.get("overrides") or {})
    vario = {k: args[k] for k in VARIO_KEYS if args.get(k) is not None}
    if vario:
        params["variogram"] = {**(params.get("variogram") or {}), **vario}
    if args.get("seed") is not None:
        params["seed"] = int(args["seed"])
    return params, proposal


def _run_model_sentence(ctx: ToolContext, args: dict) -> str:
    params, proposal = _model_params(ctx, args)
    name = args.get("name") or f"{args['curve']}_model"
    v, pv = params.get("variogram") or {}, proposal.get("variogram") or {}
    bits = []
    for k, label in (("majorRange", "major range"), ("minorRange", "minor range"), ("verticalRange", "vertical range")):
        if v.get(k) is not None:
            now = f"{v[k]:,.0f} m" if v[k] >= 10 else f"{v[k]:g} m"
            bits.append(f"{label} {now}" + (f" (proposal {pv[k]:,.0f} m)" if pv.get(k) not in (None, v[k]) else ""))
    exists = ctx.api.project is not None and ctx.api.project.grid is not None and name in ctx.api.project.grid.props
    algo = str(params.get("algorithm") or "").upper()
    return (f"Run modelling of {args['curve']}{f' ({algo})' if algo else ''} for zone {args['zone']} into grid property "
            f"{name}{' (replacing that zone of it)' if exists else ''}" + (", " + ", ".join(bits) if bits else "")
            + ". Steps downstream in the model chain are then out of date or updated.")


def run_model(ctx: ToolContext, args: dict):
    params, _ = _model_params(ctx, args)
    name = args.get("name") or f"{args['curve']}_model"
    r = ctx.call_raw("modeling_run", {"params": params, "name": name})
    status = ctx.call_raw("workflow_status")
    node = next((n for n in status.get("nodes", []) if name in (n.get("outputs") or [])), None)
    out = {"property": name, "zone": args["zone"], "curve": args["curve"],
           "used": {"algorithm": params.get("algorithm"), "seed": params.get("seed"), "variogram": params.get("variogram"),
                    "distribution": (params.get("transform") or {}).get("distribution")},
           "conditioning": r.get("conditioning"), "summary": r.get("summary") or r.get("stats") or r.get("qc"),
           "notes": r.get("notes") or r.get("warnings"),
           "chain": None if node is None else {"step": node["id"], "state": node["state"], "headline": node.get("headline"),
                                               "previous": node.get("previous"), "downstream": node.get("downstream")}}
    return Output(out, f"{name} modelled in {args['zone']}")


def update_model(ctx: ToolContext, args: dict):
    p = {"filter": ctx.user_filter() or None}
    if args.get("ids"):
        p["ids"] = list(args["ids"])
    if args.get("rebuild"):
        p["rebuild"] = True
    r = ctx.call_raw("workflow_update", p)
    return Output(r, "model chain updated")


def _update_sentence(ctx: ToolContext, args: dict) -> str:
    st = ctx.call_raw("workflow_status")
    nodes = st.get("nodes", [])
    if args.get("rebuild"):
        return f"Rebuild every step of the model chain ({len(nodes)} steps) from its stored recipe (same seeds)."
    stale = [n["id"] for n in nodes if n["state"] != "current" and (not args.get("ids") or n["id"] in args["ids"])]
    return (f"Re-run {len(stale)} out-of-date step(s) of the model chain ({', '.join(stale[:8]) or 'none'}) with their "
            "stored recipes and the current data filter.")


def api_change(ctx: ToolContext, args: dict):
    method = args.get("method") or ""
    if endpoint_kind(method) != CHANGE:
        raise ToolError(f"{method!r} is not a change endpoint (read endpoints go through api_call).")
    return Output(ctx.call_raw(method, dict(args.get("params") or {})), method)


def _api_change_sentence(ctx: ToolContext, args: dict) -> str:
    return change_sentence(args.get("method") or "", args.get("params") or {})


TOOLS = [
    ToolSpec("run_model", "Model one log curve into the 3D grid for one zone (facies, porosity, permeability... as the "
             "Modelling view does): starts from the app's proposal for that curve and zone (modelling_defaults) and "
             "applies what you give (variogram ranges in metres, azimuth, nugget, seed, or any parameter through "
             "overrides). Writes grid property `name` (default <curve>_model) and records it in the model chain. "
             "THE USER APPROVES IT. Read the proposal first with api_call('modeling_defaults') when unsure.",
             obj({"curve": STR, "zone": STR, "name": d(STR, "Grid property to write (default <curve>_model)."),
                  "majorRange": NUM, "minorRange": NUM, "verticalRange": NUM, "azimuth": NUM, "nugget": NUM,
                  "type": d(STR, "Variogram type: spherical | exponential | gaussian."), "seed": INT,
                  "perFacies": d(STR, "Model per facies of this discrete grid property."),
                  "overrides": d({"type": "object"}, "Deep-merged into the proposed ModelingParams.")},
                 ["curve", "zone"]), run_model, CHANGE, ("modeling_defaults", "modeling_run", "workflow_status"),
             sentence=_run_model_sentence, refresh=lambda a: REFRESH["modeling_run"]),
    ToolSpec("update_model", "Bring the model chain up to date: re-run the out-of-date steps (or the given ids, or "
             "everything with rebuild=true) in dependency order with their stored recipes; returns per step the "
             "headline numbers before and after (porosity means, PV, HCPV, STOIIP, GIIP). THE USER APPROVES IT.",
             obj({"ids": arr(STR, "Only these steps."), "rebuild": BOOL}), update_model, CHANGE,
             ("workflow_update", "workflow_status"), sentence=_update_sentence,
             refresh=lambda a: REFRESH["workflow_update"]),
    ToolSpec("api_change", "Call an endpoint that CHANGES the project or its model, or writes a file (kind 'change' in "
             "api_search): exclusions, zonation, grid load / unload, modelling, saturation, derived properties, the "
             "chain's volumes or what-if, exports. THE USER APPROVES each call; say beforehand what it will change.",
             obj({"method": STR, "params": d({"type": "object"}, "The endpoint's parameters.")}, ["method"]),
             api_change, CHANGE, ("*change",), sentence=_api_change_sentence,
             grant_key=lambda a: f"api_change:{a.get('method')}",
             refresh=lambda a: REFRESH.get(a.get("method") or "", [])),
]


def headline_numbers(h: dict | None) -> dict:
    return {k: round_sig(v) for k, v in (h or {}).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
