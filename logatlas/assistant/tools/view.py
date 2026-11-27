"""Tools that drive the view the user looks at. They do not ask: each becomes a ``ui_action``
event the panel applies (snapshotting what it replaces, so the user can undo it) and shows as an
activity line. Nothing in the project changes."""

from __future__ import annotations

from .base import BOOL, NUM, STR, VIEW, Output, ToolContext, ToolError, ToolSpec, arr, d, obj

VIEW_IDS = ("overview", "map", "logs", "statistics", "spatial", "view3d", "gridqc", "modeling", "simready")
VIEW_STATE_KEYS = {"statistics": ("curve", "groupBy", "mode", "zone"), "logs": ("well", "mode", "curve"),
                   "map": ("curve", "zone", "mode", "background"), "spatial": ("curve", "zone", "mode", "section")}
DOCK_PANELS = ("dist", "xplot", "depth", "log")


def _act(ctx: ToolContext, action: dict, text: str) -> Output:
    ui = ctx.ui or {}
    previous = {"view": ui.get("view"), "filter": ui.get("filter"), "marking": (ui.get("marking") or {}).get("label")}
    ctx.emit("ui_action", turnId=ctx.turn_id, callId=ctx.call_id, action=action, undoable=True, previous=previous)
    return Output({"requested": action, "note": "The app applies this on the user's screen; the user can undo it. "
                   "The next message's app context shows the result."}, text)


def _check_names(ctx: ToolContext, zones=None, wells=None, curves=None):
    p = ctx.project()
    if zones:
        known = {z.name for z in p.zones}
        bad = [z for z in zones if z not in known]
        if bad:
            raise ToolError(f"Unknown zone(s) {bad}; zones: {sorted(known)}")
    if wells:
        bad = [w for w in wells if w not in p.wells]
        if bad:
            raise ToolError(f"Unknown well(s) {bad}; wells: {sorted(p.wells)[:40]}")
    if curves:
        bad = [c for c in curves if c and c not in p.curves]
        if bad:
            raise ToolError(f"Unknown curve(s) {bad}; curves: {sorted(p.curves)}")


def navigate(ctx: ToolContext, args: dict):
    view = args.get("view")
    if view not in VIEW_IDS:
        raise ToolError(f"Unknown view {view!r}; views: {', '.join(VIEW_IDS)}")
    if view != "overview":
        ctx.project()
    return _act(ctx, {"kind": "navigate", "view": view}, f"open view {view}")


def set_filter(ctx: ToolContext, args: dict):
    patch: dict = {}
    if args.get("reset"):
        patch["reset"] = True
    for k in ("zones", "wells"):
        if k in args:
            patch[k] = list(args[k]) if args[k] else None
    _check_names(ctx, zones=patch.get("zones"), wells=patch.get("wells"),
                 curves=[c.get("curve") for c in args.get("cutoffs") or []])
    if "cutoffs" in args:
        patch["cutoffs"] = [{"curve": c["curve"], "min": c.get("min"), "max": c.get("max")} for c in args["cutoffs"] or []]
    for k in ("maxInclination", "maxTvdUncertainty"):
        if k in args:
            patch[k] = args[k]
    if args.get("weighting"):
        if args["weighting"] not in ("md", "tvd", "equal"):
            raise ToolError("weighting is 'md', 'tvd' or 'equal'.")
        patch["weighting"] = args["weighting"]
    if "applyExclusions" in args:
        patch["applyExclusions"] = bool(args["applyExclusions"])
    if not patch:
        raise ToolError("Nothing to change in the filter.")
    return _act(ctx, {"kind": "set_filter", "patch": patch}, "filter: " + ", ".join(sorted(patch)))


def set_marking(ctx: ToolContext, args: dict):
    if args.get("clear"):
        return _act(ctx, {"kind": "set_marking", "marking": None}, "clear the marking")
    include = []
    if args.get("wells"):
        _check_names(ctx, wells=args["wells"])
        include.append(("wells", {"kind": "wells", "wells": list(args["wells"])}))
    if args.get("zones"):
        _check_names(ctx, zones=args["zones"])
        include.append(("zones", {"kind": "zones", "zones": list(args["zones"])}))
    if args.get("range"):
        r = args["range"]
        _check_names(ctx, curves=[r.get("curve")])
        include.append((f"range:{r['curve']}", {"kind": "range", "curve": r["curve"], "min": r.get("min"), "max": r.get("max")}))
    marking = args.get("marking")
    if marking is None:
        if not include:
            raise ToolError("Give wells, zones or a range to mark (or clear: true).")
        marking = {"groups": [{"key": key, "include": [clause], "exclude": []} for key, clause in include]}
    elif not isinstance(marking, dict) or not isinstance(marking.get("groups"), list):
        raise ToolError("marking must be {groups: [{key, include: [...], exclude: [...]}], invert?}.")
    return _act(ctx, {"kind": "set_marking", "marking": marking}, "mark " + ", ".join(k for k, _ in include) or "marking")


def view_state(ctx: ToolContext, args: dict):
    view = args.get("view")
    allowed = VIEW_STATE_KEYS.get(view)
    if not allowed:
        raise ToolError(f"view_state works for {', '.join(VIEW_STATE_KEYS)}.")
    patch = {k: v for k, v in (args.get("patch") or {}).items() if k in allowed}
    if not patch:
        raise ToolError(f"Settings of {view}: {', '.join(allowed)}.")
    _check_names(ctx, wells=[patch["well"]] if patch.get("well") else None,
                 zones=[patch["zone"]] if patch.get("zone") else None,
                 curves=[patch["curve"]] if patch.get("curve") else None)
    return _act(ctx, {"kind": "view_state", "view": view, "patch": patch}, f"{view}: " + ", ".join(patch))


def dock(ctx: ToolContext, args: dict):
    patch = {}
    if "open" in args:
        patch["open"] = bool(args["open"])
    if args.get("panels"):
        bad = [p for p in args["panels"] if p not in DOCK_PANELS]
        if bad:
            raise ToolError(f"Dock panels are {', '.join(DOCK_PANELS)}.")
        patch["panels"] = list(args["panels"])
        patch.setdefault("open", True)
    for k in ("curve", "x", "y", "colorBy", "distKind", "depthCurve"):
        if args.get(k):
            patch[k] = args[k]
    _check_names(ctx, curves=[patch.get(k) for k in ("curve", "x", "y", "depthCurve") if patch.get(k)])
    if not patch:
        raise ToolError("Nothing to change in the plot dock.")
    return _act(ctx, {"kind": "dock", "patch": patch}, "plot dock: " + ", ".join(patch))


def highlight_well(ctx: ToolContext, args: dict):
    w = args.get("well")
    if w:
        _check_names(ctx, wells=[w])
    return _act(ctx, {"kind": "highlight_well", "well": w or None}, f"highlight {w or 'none'}")


TOOLS = [
    ToolSpec("navigate", "Open one of the app's views on the user's screen: " + ", ".join(VIEW_IDS) + ". "
             "Use app_guide('views') to know what each shows. Does not change the project; the user can undo it.",
             obj({"view": d(STR, "View id.")}, ["view"]), navigate, VIEW),
    ToolSpec("set_filter", "Change the global filter the user's analysis views use (same controls as the filter bar): "
             "zones, wells, cutoffs, the data-quality limits (maximum inclination in degrees, maximum vertical position "
             "uncertainty in m), the statistical weighting and whether manual exclusions apply. Keys you omit stay as "
             "they are; reset=true goes back to the project defaults first. Undoable.",
             obj({"zones": arr(STR, "Zones to keep (empty / null = all)."), "wells": arr(STR, "Wells to keep (null = all)."),
                  "cutoffs": arr(obj({"curve": STR, "min": NUM, "max": NUM}, ["curve"]), "Replaces the cutoff rows."),
                  "maxInclination": NUM, "maxTvdUncertainty": NUM, "weighting": d(STR, "'md' | 'tvd' | 'equal'"),
                  "applyExclusions": BOOL, "reset": BOOL}), set_filter, VIEW),
    ToolSpec("set_marking", "Mark (highlight, linked across views) samples on the user's screen: by wells, zones or a "
             "value range of a curve, or a full marking object. clear=true removes the marking. Marking is not "
             "filtering: nothing is dropped. Undoable.",
             obj({"wells": arr(STR), "zones": arr(STR), "range": obj({"curve": STR, "min": NUM, "max": NUM}, ["curve"]),
                  "marking": d({"type": "object"}, "A full marking {groups:[{key, include:[clauses], exclude:[]}], invert?}."),
                  "clear": BOOL}), set_marking, VIEW),
    ToolSpec("view_state", "Change a view's own settings: statistics (curve, groupBy, mode, zone), logs (well, mode, curve), "
             "map (curve, zone, mode, background), spatial (curve, zone, mode, section). Undoable.",
             obj({"view": STR, "patch": d({"type": "object"}, "Setting -> value.")}, ["view", "patch"]), view_state, VIEW),
    ToolSpec("dock", "Open / close the plot dock under the Map, 3D view, Log viewer and Spatial analysis, choose its "
             "plots (dist = distribution, xplot = crossplot, depth, log) and what they show. Undoable.",
             obj({"open": BOOL, "panels": arr(STR), "curve": d(STR, "Distribution curve."), "x": STR, "y": STR,
                  "colorBy": STR, "distKind": d(STR, "'hist' | 'cdf' | 'raincloud'"), "depthCurve": STR}), dock, VIEW),
    ToolSpec("highlight_well", "Highlight one well in the map / 3D / log views (null clears).",
             obj({"well": STR}), highlight_well, VIEW),
]
