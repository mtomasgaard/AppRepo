"""Read-only tools: the project, its data and the model, in compact model-friendly tables.
Every number comes from the app's own endpoints with the app's own filter object, so it matches
what the views show for the same filter."""

from __future__ import annotations

from .base import (BOOL, FILTER_ARGS, INT, READ, STR, Output, ToolContext, ToolError, ToolSpec, arr, d,
                   describe_filter, obj)
from ..reduce import round_sig

STAT_KEYS = ("n", "mean", "std", "min", "p10", "p50", "p90", "max")


def _r(x):
    return round_sig(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x


def _log_curves(summary: dict) -> list[dict]:
    return [c for c in summary.get("curves", []) if c.get("family") != "geometry"]


def _continuous(summary: dict) -> list[str]:
    return [c["name"] for c in _log_curves(summary) if c.get("kind") == "continuous"]


def _ui_brief(ctx: ToolContext) -> dict:
    ui = ctx.ui or {}
    out = {"view": ui.get("view"), "filter": describe_filter(ctx.user_filter())}
    m = ui.get("marking") or {}
    if m.get("active"):
        out["marking"] = {k: m.get(k) for k in ("label", "totals")}
    sel = ui.get("selection") or {}
    if any(sel.values()):
        out["selection"] = sel
    return out


# ------------------------------------------------------------------ app_state
def app_state(ctx: ToolContext, args: dict):
    info = ctx.call_raw("app_info")
    if ctx.api.project is None:
        return Output({"project": None, "samples": [s["id"] for s in info.get("samples", []) if s.get("available")],
                       "ui": _ui_brief(ctx)}, "no project open")
    s = ctx.call_raw("project_summary")
    geo = ctx.call_raw("well_geometry_summary").get("wells", [])
    types: dict[str, int] = {}
    for w in geo:
        types[w["type"]] = types.get(w["type"], 0) + 1
    fsum = ctx.call_raw("filter_summary", {"filter": ctx.filter({})})
    edits = ctx.call_raw("data_edits")
    grid = s.get("grid")
    out = {
        "project": {"name": s["name"], "crs": s.get("crs"), "description": (s.get("description") or "")[:300]},
        "wells": {"n": len(s["wells"]), "types": types, "names": [w["name"] for w in s["wells"]]},
        "curves": [{"name": c["name"], "unit": c.get("unit"), "family": c.get("family"), "kind": c.get("kind"),
                    "nWells": c.get("nWells"), "nSamples": c.get("nSamples")} for c in _log_curves(s)],
        "zones": [{"name": z["name"], "nWells": z.get("nWells")} for z in s.get("zones", [])],
        "focusZones": s.get("focusZones"),
        "primaryZone": s.get("primaryZone"),
        "exclusions": len(edits.get("exclusions") or []),
        "grid": None if not grid else {
            "name": grid.get("name"), "dimensions": grid.get("dimensions"), "nActive": grid.get("nActive"),
            "properties": [p["name"] for p in grid.get("properties", [])]},
        "gridDeclared": s.get("gridDeclared"),
        "ui": _ui_brief(ctx),
        "dataUnderFilter": {k: fsum.get(k) for k in ("nSamples", "nWells", "nZones", "loggedMetres", "weighting",
                                                     "highAngleShare", "topWell")},
        "loadWarnings": len(s.get("warnings") or []),
    }
    if grid:
        st = ctx.call_raw("workflow_status")
        out["modelChain"] = [{"id": n["id"], "stage": n["stage"], "state": n["state"]} for n in st.get("nodes", [])]
    return Output(out, f"{s['name']}: {len(s['wells'])} wells, {len(s.get('zones', []))} zones"
                  + (f", grid {grid.get('name')}" if grid else ""))


# -------------------------------------------------------------- data_summary
def data_summary(ctx: ToolContext, args: dict):
    ctx.project()
    flt = ctx.filter(args)
    s = ctx.call_raw("project_summary")
    curves = _continuous(s)
    if args.get("curves"):
        curves = [c for c in args["curves"] if c in curves] or curves
    fs = ctx.call_raw("filter_summary", {"filter": flt})
    st = ctx.call_raw("statistics", {"curves": curves, "filter": flt}) if curves else {"overall": {"stats": {}}}
    units = {c["name"]: c.get("unit") for c in s["curves"]}
    rows = []
    for c in curves:
        x = (st.get("overall") or {}).get("stats", {}).get(c) or {}
        rows.append({"curve": c, "unit": units.get(c), "nMissing": x.get("nMissing"),
                     **{k: _r(x.get(k)) for k in STAT_KEYS}})
    return Output({"filter": describe_filter(flt), "samples": fs.get("nSamples"), "wells": fs.get("nWells"),
                   "zones": fs.get("nZones"), "loggedMetres": _r(fs.get("loggedMetres")), "weighting": fs.get("weighting"),
                   "highAngleShare": _r(fs.get("highAngleShare")), "heaviestWell": fs.get("topWell"),
                   "curves": rows}, f"{fs.get('nSamples')} samples in {fs.get('nWells')} wells")


# ---------------------------------------------------------- curve_statistics
def curve_statistics(ctx: ToolContext, args: dict):
    ctx.project()
    curves = list(args.get("curves") or ([args["curve"]] if args.get("curve") else []))
    if not curves:
        raise ToolError("Give at least one curve (see app_state for the curve names).")
    known = {c["name"] for c in ctx.call_raw("project_summary")["curves"]}
    unknown = [c for c in curves if c not in known]
    if unknown:
        raise ToolError(f"Unknown curve(s) {unknown}. Curves in this project: {sorted(known)}")
    group = args.get("groupBy") or "zone"
    flt = ctx.filter(args)
    p = {"curves": curves, "filter": flt, "weighted": args.get("weighted", True)}
    if group != "none":
        p["groupBy"] = group
    st = ctx.call_raw("statistics", p)
    groups = list(st.get("groups") or [])
    total, order = len(groups), "as in the project"
    sort_by = args.get("sortBy")
    if sort_by:  # hundreds of wells: the model asks for the top or bottom N instead of reading a cut table
        if sort_by not in STAT_KEYS:
            raise ToolError(f"sortBy is one of {', '.join(STAT_KEYS)}.")

        def value(g):
            v = ((g.get("stats") or {}).get(curves[0]) or {}).get(sort_by)
            return v if isinstance(v, (int, float)) and v == v else None

        ascending = bool(args.get("ascending"))
        groups = sorted((g for g in groups if value(g) is not None), key=value, reverse=not ascending)
        order = f"{sort_by} of {curves[0]}, {'lowest' if ascending else 'highest'} first"
    if args.get("top"):
        groups = groups[: max(1, int(args["top"]))]
    rows = []
    for g in groups + [st.get("overall") or {}]:
        for c in curves:
            x = (g.get("stats") or {}).get(c)
            if x:
                rows.append({"group": g.get("label"), "curve": c, **{k: _r(x.get(k)) for k in STAT_KEYS}})
    units = {c["name"]: c.get("unit") for c in st.get("curves", [])}
    return Output({"filter": describe_filter(flt), "groupBy": group, "weighted": st.get("weighted"),
                   "units": units, "nSamples": st.get("nSamples"), "nUngrouped": st.get("nUngrouped"),
                   "groups": {"total": total, "shown": len(groups), "order": order}, "rows": rows},
                  f"{', '.join(curves)} by {group}: {len(groups)} of {total} groups, {st.get('nSamples')} samples")


# ----------------------------------------------------------------- well_info
def well_info(ctx: ToolContext, args: dict):
    ctx.project()
    name = args.get("well")
    s = ctx.call_raw("project_summary")
    wells = {w["name"]: w for w in s["wells"]}
    if name not in wells:
        close = [w for w in wells if name and name.lower() in w.lower()]
        raise ToolError(f"Well {name!r} is not in the project." + (f" Did you mean {close}?" if close else
                                                                   f" Wells: {sorted(wells)[:40]}"))
    w = wells[name]
    geo = next((g for g in ctx.call_raw("well_geometry_summary")["wells"] if g["name"] == name), {})
    curves = [c for c in _continuous(s) if c in (w.get("curves") or [])][:8]
    zt = ctx.call_raw("zone_table", {"curves": curves, "filter": {"wells": [name]}}) if curves else {"rows": []}
    zones = [{"zone": r["zone"], "topMd": _r(r.get("topMd")), "baseMd": _r(r.get("baseMd")),
              "tvdThickness": _r(r.get("tvdThickness")), "complete": r.get("complete"),
              "means": {c: _r(v.get("mean")) for c, v in (r.get("curves") or {}).items()}} for r in zt.get("rows", [])]
    out = {"well": name, "x": w.get("x"), "y": w.get("y"), "kb": w.get("kb"), "md": [w.get("mdMin"), w.get("mdMax")],
           "tvdss": [_r(w.get("tvdssMin")), _r(w.get("tvdssMax"))], "nSamples": w.get("nSamples"),
           "curves": w.get("curves"), "pathType": geo.get("type"), "maxInclination": _r(geo.get("maxInclination")),
           "maxTvdUncertainty": _r(geo.get("maxTvdUncertainty")),
           "tops": [{"name": t["name"], "md": _r(t.get("md")), "tvdss": _r(t.get("tvdss"))} for t in w.get("tops", [])],
           "zones": zones, "note": "zone means are thickness-weighted over the whole zone, without the user's filter"}
    return Output(out, f"{name}: {geo.get('type', '?')}, {len(zones)} zone intervals")


# ---------------------------------------------------------------- zone_table
def zone_table(ctx: ToolContext, args: dict):
    ctx.project()
    s = ctx.call_raw("project_summary")
    curves = list(args.get("curves") or _continuous(s)[:3])
    flt = ctx.filter(args)
    p = {"curves": curves, "filter": flt}
    if args.get("net"):
        p["net"] = args["net"]
    zt = ctx.call_raw("zone_table", p)
    rows = []
    for r in zt.get("rows", []):
        row = {"well": r["well"], "zone": r["zone"], "tvdThickness": _r(r.get("tvdThickness")),
               "mdThickness": _r(r.get("mdThickness")), "complete": r.get("complete")}
        for c, v in (r.get("curves") or {}).items():
            row[f"{c}.mean"] = _r(v.get("mean"))
            row[f"{c}.n"] = v.get("n")
        if r.get("net"):
            row["net"] = {k: _r(v) for k, v in r["net"].items()} if isinstance(r["net"], dict) else r["net"]
        rows.append(row)
    return Output({"filter": describe_filter(flt), "curves": curves, "nRows": len(rows), "rows": rows},
                  f"{len(rows)} well-zone rows")


# ------------------------------------------------------------------- compare
def compare(ctx: ToolContext, args: dict):
    ctx.project()
    curve = args.get("curve")
    by = args.get("by") or "zone"
    items = list(args.get("items") or [])
    if by not in ("zone", "well"):
        raise ToolError("by must be 'zone' or 'well'.")
    flt = ctx.filter({**args, ("zones" if by == "zone" else "wells"): items or None})
    if not items:
        flt.pop("zones" if by == "zone" else "wells", None)
    st = ctx.call_raw("statistics", {"curves": [curve], "filter": flt, "groupBy": by})
    groups = [g for g in st.get("groups", []) if not items or g.get("label") in items]
    if len(groups) < 2:
        raise ToolError(f"Fewer than two {by}s with {curve} data under the filter ({describe_filter(flt)}).")
    base = (groups[0]["stats"].get(curve) or {}).get("mean")
    rows = []
    for g in groups:
        x = g["stats"].get(curve) or {}
        m = x.get("mean")
        rows.append({by: g["label"], **{k: _r(x.get(k)) for k in STAT_KEYS},
                     "meanMinusFirst": _r(m - base) if m is not None and base is not None else None,
                     "meanRatioToFirst": _r(m / base) if m is not None and base else None})
    return Output({"curve": curve, "by": by, "filter": describe_filter(flt), "rows": rows},
                  f"{curve}: {len(rows)} {by}s compared")


# --------------------------------------------------------- variogram_summary
def variogram_summary(ctx: ToolContext, args: dict):
    ctx.project()
    p = {"curve": args["curve"], "direction": args.get("direction") or "vertical", "filter": ctx.filter(args)}
    if args.get("zone"):
        p["zone"] = args["zone"]
    for k in ("transform", "modelType", "azimuth"):
        if args.get(k) is not None:
            p[k] = args[k]
    v = ctx.call("variogram", p)
    lags = v.get("lags") or {}
    h, g, npairs = (list(lags.get(k) or []) for k in ("h", "gamma", "nPairs"))
    table = [{"h": _r(a), "gamma": _r(b), "nPairs": int(c) if c is not None else None} for a, b, c in zip(h, g, npairs)]
    out = {"curve": p["curve"], "direction": p["direction"], "zone": v.get("zone") or p.get("zone"),
           "filter": describe_filter(p["filter"]), "transform": v.get("transform"),
           "model": v.get("model"), "modelSource": v.get("modelSource"), "sillReached": v.get("sillReached"),
           "variance": _r(v.get("variance")), "fitQuality": v.get("fitQuality"),
           "candidates": v.get("candidates"), "nSamples": v.get("nSamples"), "nWells": v.get("nWells"),
           "lagUnit": "m", "experimental": table, "warnings": v.get("warnings")}
    m = v.get("model") or {}
    return Output(out, f"{p['direction']} variogram of {p['curve']}: {m.get('type')} range {_r(m.get('range'))} m")


# ---------------------------------------------------------------- model_status
def _headline(h):
    if not isinstance(h, dict):
        return h
    out = {}
    for k, v in h.items():
        if isinstance(v, (int, float, str)) or v is None:
            out[k] = _r(v)
        elif k in ("byZone", "zones", "fractions", "totals") and isinstance(v, (list, dict)):
            out[k] = v
    return out


def model_status(ctx: ToolContext, args: dict):
    ctx.project()
    if ctx.api.project.grid is None:
        return Output({"grid": None, "note": "No 3D grid is loaded: there is no model chain yet."}, "no grid")
    st = ctx.call_raw("workflow_status", {"filter": ctx.user_filter() or None})
    nodes = [{"id": n["id"], "stage": n["stage"], "state": n["state"], "reasons": (n.get("reasons") or [])[:3],
              "intervals": n.get("intervals"), "headline": _headline(n.get("headline")),
              "previous": _headline(n.get("previous")), "upstream": n.get("upstream"), "downstream": n.get("downstream")}
             for n in st.get("nodes", [])]
    return Output({"counts": st.get("counts"), "autoUpdate": st.get("autoUpdate"), "steps": nodes},
                  f"{len(nodes)} steps: " + ", ".join(f"{k} {v}" for k, v in (st.get("counts") or {}).items()))


# ------------------------------------------------------------- volumes_summary
VOL_KEYS = ("nCells", "grv", "nrv", "pv", "hcpv", "stoiip", "giip")


def volumes_summary(ctx: ToolContext, args: dict):
    ctx.project()
    if ctx.api.project.grid is None:
        raise ToolError("No 3D grid is loaded, so there are no volumes. Loading the grid is a change (api_change grid_load).")
    params = {"groupBy": args.get("groupBy") or ["zone"]}
    source = "computed now from the given properties"
    if args.get("porosity"):
        for k in ("porosity", "ntg", "sw"):
            if args.get(k):
                params[k] = args[k]
    else:
        st = ctx.call_raw("workflow_status")
        vol = next((n for n in st.get("nodes", []) if n["stage"] == "volumes"), None)
        if vol is not None:
            call = (vol.get("calls") or [{}])[0]
            params = {**(call.get("params") or {}), "groupBy": params["groupBy"]}
            params.pop("realisationSet", None)
            params.pop("swFromModel", None)
            source = f"the model chain's volumes step {vol['id']} ({vol['state']})"
        else:
            props = ctx.call_raw("simready_defaults").get("properties") or {}
            params.update({k: v for k, v in (("porosity", props.get("PORO")), ("ntg", props.get("NTG")),
                                             ("sw", props.get("SWATINIT"))) if v})
            source = "the default inputs (no volumes step in the model chain)"
            if "porosity" not in params:
                raise ToolError("No porosity property in the grid; give one (porosity=...).")
    v = ctx.call_raw("simready_volumetrics", params)
    units = v.get("units") or {}
    rows = [{**r.get("keys", {}), **{k: _r(r.get(k)) for k in VOL_KEYS}} for r in v.get("rows", [])]
    out = {"source": source, "properties": v.get("properties"), "units": {k: units.get(k) for k in VOL_KEYS if k in units},
           "rows": rows, "totals": {k: _r((v.get("totals") or {}).get(k)) for k in VOL_KEYS}, "notes": v.get("notes")}
    t = out["totals"]
    return Output(out, f"PV {t.get('pv')} rm3, STOIIP {t.get('stoiip')} Sm3")


# ------------------------------------------------------------ generic readers
def _search(ctx: ToolContext, args: dict):
    from ..policy import endpoint_kind
    from ...api.core import list_endpoints

    q = [w for w in str(args.get("query") or "").lower().split() if w]
    hits = []
    for name, e in list_endpoints().items():
        kind = endpoint_kind(name)
        if kind is None:
            continue
        text = f"{name} {e['doc']} {' '.join(e['params'])}".lower()
        score = sum(text.count(w) + 3 * name.count(w) for w in q) if q else 1
        if score:
            hits.append((score, {"method": name, "kind": kind, "params": e["params"], "doc": e["doc"][:200]}))
    hits.sort(key=lambda x: -x[0])
    return Output({"matches": [h for _, h in hits[: int(args.get("limit") or 12)]], "total": len(hits),
                   "note": "kind 'read': call with api_call; kind 'change': with api_change (the user approves)"},
                  f"{len(hits)} endpoints match")


def _describe(ctx: ToolContext, args: dict):
    import inspect

    from ..policy import endpoint_kind, is_excluded
    from ...api.core import _REGISTRY, _discover

    _discover()
    name = args.get("method")
    ep = _REGISTRY.get(name)
    if ep is None:
        raise ToolError(f"No endpoint {name!r}; use api_search.")
    if is_excluded(name):
        raise ToolError(f"{name} is not available to the assistant: {is_excluded(name)}.")
    sig = inspect.signature(ep.fn)
    params = []
    for pname, prm in list(sig.parameters.items())[1:]:
        default = None if prm.default is inspect.Parameter.empty else prm.default
        params.append({"name": pname, "required": prm.default is inspect.Parameter.empty,
                       "default": default if isinstance(default, (int, float, str, bool, type(None))) else repr(default),
                       "annotation": str(prm.annotation) if prm.annotation is not inspect.Parameter.empty else None})
    return Output({"method": name, "kind": endpoint_kind(name), "params": params, "doc": ep.doc[:4000]}, name)


def _api_call(ctx: ToolContext, args: dict):
    from ..policy import endpoint_kind

    method = args.get("method") or ""
    kind = endpoint_kind(method)
    if kind is None:
        raise ToolError(f"{method!r} is not available to the assistant.")
    if kind != READ:
        raise ToolError(f"{method} changes the project: use api_change (the user approves it).")
    params = dict(args.get("params") or {})
    if args.get("useUserFilter", True) and "filter" not in params:
        from ...api.core import _REGISTRY

        if "filter" in _REGISTRY[method].params:
            params["filter"] = ctx.filter({})
    return Output(ctx.call_raw(method, params), f"{method}")


TOOLS = [
    ToolSpec("app_state", "The open project at a glance - wells (with path types), log curves (name, unit, family), zones, "
             "the 3D grid and its properties, the model chain's steps and states, manual exclusions - and what the user "
             "is looking at (view, filter in force, marking, selection) with how much data passes their filter. "
             "Call this first when you do not know the project.", obj(), app_state, READ,
             ("app_info", "project_summary", "well_geometry_summary", "filter_summary", "data_edits", "workflow_status")),
    ToolSpec("data_summary", "Summary of the log data under a filter: samples, wells, zones, logged metres, the statistical "
             "weighting and which well carries most weight, and per continuous curve n / mean / std / p10 / p50 / p90 / "
             "min / max. Use for 'what data do we have' and QC questions.",
             obj({"curves": arr(STR, "Curves to include (default: every continuous log curve)."), **FILTER_ARGS}),
             data_summary, READ, ("project_summary", "filter_summary", "statistics")),
    ToolSpec("curve_statistics", "Statistics of log curves (n, mean, std, min, p10, p50, p90, max; weighted as in the "
             "Statistics view) per zone, well, facies code or not grouped, under the user's filter unless overridden. "
             "A project can have hundreds of wells and a table is cut after a few dozen rows: for 'which wells are "
             "highest / lowest' use sortBy with top, which ranks ALL groups before cutting ('groups' in the result says "
             "how many there are and how many you got). The last rows are the overall figures.",
             obj({"curves": arr(STR, "Curve names, e.g. ['PHIT']."),
                  "groupBy": d(STR, "'zone' (default), 'well', 'none', or a discrete curve name such as 'FACIES'."),
                  "sortBy": d(STR, "Rank the groups by this statistic of the first curve: n, mean, std, min, p10, p50, p90 or max."),
                  "ascending": d(BOOL, "With sortBy: lowest first (default: highest first)."),
                  "top": d(INT, "Keep only the first N groups (after sortBy, the N highest or lowest)."),
                  "weighted": d(BOOL, "Weight samples as the filter says (default true)."), **FILTER_ARGS}, ["curves"]),
             curve_statistics, READ, ("project_summary", "statistics")),
    ToolSpec("well_info", "One well: location, KB, measured / vertical depth range, path type, maximum inclination and "
             "vertical position uncertainty, curves logged, tops, and per zone its depths, thickness and curve means.",
             obj({"well": d(STR, "Exact well name (see app_state).")}, ["well"]), well_info, READ,
             ("project_summary", "well_geometry_summary", "zone_table")),
    ToolSpec("zone_table", "One row per well and zone: thickness (TVD and MD), completeness, and thickness-weighted means "
             "and sample counts of the given curves under the filter. Optional net cutoffs give net thickness and N/G.",
             obj({"curves": arr(STR, "Curves to average (default: the first three continuous curves)."),
                  "net": d({"type": "object"}, "Net cutoffs, e.g. {'cutoffs':[{'curve':'VSH','max':0.5}]} (the "
                           "zone_table endpoint's net parameter)."), **FILTER_ARGS}),
             zone_table, READ, ("project_summary", "zone_table")),
    ToolSpec("compare", "Compare one curve between zones or between wells: statistics side by side with the difference "
             "and ratio of means to the first item.",
             obj({"curve": STR, "by": d(STR, "'zone' or 'well'."), "items": arr(STR, "The zones or wells to compare (2 or more; "
                  "default all)."), **FILTER_ARGS}, ["curve", "by"]), compare, READ, ("statistics",)),
    ToolSpec("variogram_summary", "Fit an experimental variogram (vertical along wells, or horizontal within a zone) and "
             "return the fitted model (type, nugget, sill, ranges) and pair counts - the numbers behind the Spatial "
             "analysis view.",
             obj({"curve": STR, "zone": d(STR, "Zone (needed for horizontal)."),
                  "direction": d(STR, "'vertical' (default) or 'horizontal'."),
                  "transform": d(STR, "Optional: 'none' | 'normalScore' | 'log' (endpoint default otherwise)."),
                  "modelType": d(STR, "Optional: 'spherical' | 'exponential' | 'gaussian'."),
                  "azimuth": d(INT, "Optional azimuth (degrees) for a directional horizontal variogram."), **FILTER_ARGS},
                 ["curve"]), variogram_summary, READ, ("variogram",)),
    ToolSpec("model_status", "The live model chain (facies -> porosity -> permeability -> N/G -> Sw -> derived -> volumes): "
             "every step with its state (current / stale / failed / never), why it is out of date, its headline numbers "
             "now and at the previous run, and what it depends on.", obj(), model_status, READ, ("workflow_status",)),
    ToolSpec("volumes_summary", "In-place volumes (cells, GRV, NRV, PV, HCPV, STOIIP, GIIP with units) per group and in "
             "total: the model chain's volumes step if there is one, else the default inputs, else the properties given.",
             obj({"groupBy": arr(STR, "Groups: 'zone', 'region' and / or discrete property names (default ['zone'])."),
                  "porosity": d(STR, "Porosity property to use instead of the chain's."),
                  "ntg": d(STR, "N/G property."), "sw": d(STR, "Water-saturation property.")}),
             volumes_summary, READ, ("workflow_status", "simready_defaults", "simready_volumetrics")),
    ToolSpec("api_search", "Search the app's API (its endpoints, which the views call) by words; returns names, kinds "
             "(read / change), parameters and a line of documentation. Use when no specific tool fits.",
             obj({"query": STR, "limit": INT}, ["query"]), _search, READ),
    ToolSpec("api_describe", "Full documentation and parameters of one endpoint (from api_search).",
             obj({"method": STR}, ["method"]), _describe, READ),
    ToolSpec("api_call", "Call a READ-ONLY endpoint of the app with its parameters (names as api_describe lists them). "
             "Arrays come back summarised (shape, min, max, mean, head), long lists cut. The user's filter is added "
             "when the endpoint takes a filter and you give none.",
             obj({"method": STR, "params": d({"type": "object"}, "The endpoint's parameters."),
                  "useUserFilter": d(BOOL, "Add the user's filter when none is given (default true).")}, ["method"]),
             _api_call, READ, ("*read",)),
]
