"""Saturation-height endpoints: contacts and fluids, log-based fitting, FWL scan,
per-well Sw overlay, and application of the model to the 3D grid.

Wire types: frontend/src/lib/api/types.saturation.ts. Methods: docs/saturation.md.

Design for an interactive loop: the analysis endpoints are pure. They take the
saved contacts and saturation model by default, and accept ``contacts`` and
``model`` overrides, so the UI can drag a free-water level or edit a parameter
and re-query without saving anything; the ``sat_set_*`` endpoints persist.
Depths are TVDSS in metres, positive down; capillary pressure in bar; grid
indices 1-based on the wire.
"""

from __future__ import annotations

import functools

import numpy as np

from ..encoding import nd
from ..grid.model import GridError, GridModel, GridProp
from ..model import Filter
from ..saturation import analysis as sa
from ..saturation import gridapply as ga
from ..saturation import physics
from ..saturation.contacts import ContactModel, gas_cap_notes
from ..saturation.errors import SaturationError
from ..saturation.functions import FitOptions, describe_functions, get_function
from ..saturation.model import RockTyping, SaturationModel
from ..saturation.store import Setup, get_setup, save_setup
from ..simready.simulator import mark_stale
from ..workflow.chain import recorded, setup_saved
from .core import ApiError, endpoint


def _user_errors(fn):
    """Expected input problems (contacts, functions, grid selections) become ApiErrors."""

    @functools.wraps(fn)
    def wrapper(api, **params):
        try:
            return fn(api, **params)
        except (SaturationError, GridError) as exc:
            raise ApiError(str(exc)) from exc

    return wrapper


# ------------------------------------------------------------------ helpers
def _contacts(api, contacts: dict | None) -> ContactModel:
    project = api.require_project()
    return ContactModel.from_dict(contacts) if contacts is not None else get_setup(project).contacts


def _model(api, model: dict | None) -> SaturationModel:
    project = api.require_project()
    m = SaturationModel.from_dict(model) if model is not None else get_setup(project).model
    if m is None:
        raise ApiError("No saturation-height model yet: fit one from the logs (sat_fit) or enter its parameters.")
    return m


def _grid(api) -> GridModel:
    project = api.require_project()
    if project.grid is None:
        raise ApiError("No 3D grid is loaded. Load one first (grid_load).")
    return project.grid


def _family(project, family: str) -> list[str]:
    return [c for c, m in project.curves.items() if m.family == family]


# Words that place a curve on a total- or effective-porosity basis (name + description, lower case).
# Sw: shaly-sand models that work in effective porosity, versus Archie without a shale term and the
# total-porosity models. Porosity: the usual names and descriptions.
_SW_EFFECTIVE = ("effective", "phie", "phif", "simandoux", "indonesia")
_SW_TOTAL = ("total", "phit", "archie", "waxman", "dual water", "dual-water")
_PHI_EFFECTIVE = ("effective", "phie", "phif")
_PHI_TOTAL = ("total", "phit")


def porosity_basis(name: str, description: str = "", sw: bool = False) -> str | None:
    """'total', 'effective' or None (unknown) for a porosity or (``sw=True``) a water-saturation curve.

    A water saturation is a fraction of the pore volume it was computed with, so hydrocarbon pore
    volume is ``phi (1 - Sw)`` only when both are on the same basis. Archie without a shale term is
    read as total-porosity based (that is how it is normally run in shaly sand, and the Volve
    quick-look is); Simandoux / Indonesia as effective. Effective words are tested first.
    """
    text = f"{name} {description}".lower()
    eff, tot = (_SW_EFFECTIVE, _SW_TOTAL) if sw else (_PHI_EFFECTIVE, _PHI_TOTAL)
    if any(w in text for w in eff):
        return "effective"
    if any(w in text for w in tot):
        return "total"
    return None


def _curve_basis(project, curve: str | None, sw: bool = False) -> str | None:
    meta = project.curves.get(curve or "")
    return porosity_basis(meta.name, meta.description, sw) if meta is not None else None


def default_curves(project) -> dict:
    """Curves a saturation-height study would normally start from, by curve family.

    The default porosity is the one on the same basis (total / effective) as the default Sw
    curve when both can be told from their names and descriptions; otherwise a porosity that
    is also modelled on the grid comes first.
    """
    grid = project.grid
    linked = [p.curve for p in grid.props.values() if p.curve] if grid is not None else []
    porosity = _family(project, "porosity")
    porosity.sort(key=lambda c: c not in linked)  # a porosity that is also modelled on the grid first
    sw = (_family(project, "sw") or [None])[0]
    sw_basis = _curve_basis(project, sw, sw=True)
    if sw_basis is not None:
        porosity.sort(key=lambda c: _curve_basis(project, c) != sw_basis)  # stable: same basis first
    phi = (porosity or [None])[0]
    phi_basis = _curve_basis(project, phi)
    discrete = [c for c, m in project.curves.items() if m.kind == "discrete" and m.family not in ("zone",)]
    return {
        "sw": sw,
        "porosity": phi,
        "permeability": (_family(project, "perm") or [None])[0],
        "swCurves": _family(project, "sw"),
        "porosityCurves": porosity,
        "permeabilityCurves": _family(project, "perm"),
        "discreteCurves": discrete,
        "porosityBasis": {"sw": sw_basis, "porosity": phi_basis},
    }


def basis_warnings(project, sw_curve: str | None, porosity_curve: str | None, grid_porosity: str | None = None) -> list[str]:
    """Total / effective porosity mismatches between the Sw curve, the porosity curve it is fitted with and
    (optionally) the grid porosity the function is applied with. Unknown bases are not flagged."""
    notes = []
    sw_b = _curve_basis(project, sw_curve, sw=True)
    fit_b = _curve_basis(project, porosity_curve)
    if sw_b and fit_b and sw_b != fit_b:
        notes.append(f"The Sw curve {sw_curve} is on a {sw_b}-porosity basis but is paired with {fit_b} porosity "
                     f"{porosity_curve}: phi (1 - Sw) is then not the hydrocarbon pore volume. Pair Sw with the "
                     "porosity it was computed with.")
    grid = project.grid
    if grid_porosity and grid is not None and grid_porosity in grid.props:
        prop = grid.props[grid_porosity]
        grid_b = _curve_basis(project, prop.curve) if prop.curve else porosity_basis(prop.name)
        want = sw_b or fit_b
        if want and grid_b and grid_b != want:
            notes.append(f"Grid porosity {grid_porosity} is {grid_b} porosity, but the saturation function describes Sw "
                         f"on a {want}-porosity basis: grid hydrocarbon volumes need a porosity on the same basis "
                         "(or an Sw model on the grid porosity's basis).")
    return notes


def default_grid_properties(project, porosity_curve: str | None, perm_curve: str | None) -> dict:
    """Grid properties to use by default: those the model chain made for the role (so an edit
    of a modelling step reaches Sw and the volumes), else those linked to the fitted curves,
    else common names. ``rockType`` / ``ntg``: the chain's facies / N/G property, if any."""
    grid = project.grid
    if grid is None:
        return {"porosity": None, "permeability": None, "rockType": None, "ntg": None, "discrete": []}
    from ..workflow.chain import chain_properties

    modelled = chain_properties(project)

    def pick(curve: str | None, names: tuple[str, ...]) -> str | None:
        p = grid.prop_for_curve(curve) if curve else None
        if p is not None and not p.discrete:
            return p.name
        upper = {n.upper(): n for n, pr in grid.props.items() if not pr.discrete}
        return next((upper[n] for n in names if n in upper), None)

    discrete = [n for n, p in grid.props.items() if p.discrete]
    rock = modelled.get("rockType")
    return {
        "porosity": modelled.get("porosity") or pick(porosity_curve, ("PORO", "PHIT", "PHIE", "PHIF", "POR")),
        "permeability": modelled.get("permeability") or pick(perm_curve, ("PERMX", "KLOGH", "PERM", "PERMH", "KH")),
        "rockType": rock,
        "ntg": modelled.get("ntg"),
        "discrete": ([rock] if rock else []) + [n for n in discrete if n != rock],
    }


def _spec(project, swCurve, porosityCurve, permeabilityCurve, function, rockType, splitByFluid, fit, weightBy,
          hMin, minSamples) -> sa.FitSpec:
    d = default_curves(project)
    sw = swCurve or d["sw"]
    phi = porosityCurve or d["porosity"]
    perm = permeabilityCurve or d["permeability"]
    fn = get_function(function)
    if not sw:
        raise ApiError("The project has no water-saturation curve; choose the Sw curve to fit (swCurve).")
    if not phi:
        raise ApiError("The project has no porosity curve; choose one (porosityCurve).")
    if fn.needs_perm and not perm:
        raise ApiError(f"{fn.label} needs a permeability curve (permeabilityCurve); use a height-based function otherwise.")
    for c in (sw, phi, perm):
        if c and c not in project.curves:
            raise ApiError(f"Unknown curve {c!r}.")
    rt = RockTyping.from_dict(rockType)
    if rt.by == "curve":
        meta = project.curves.get(rt.curve or "")
        if meta is None:
            raise ApiError(f"Unknown rock-type curve {rt.curve!r}.")
        if meta.kind != "discrete":
            raise ApiError(f"Rock-type curve {rt.curve} is not discrete; use permeability classes for a continuous curve.")
    if rt.by == "permClass" and not perm:
        raise ApiError("Permeability classes need a permeability curve.")
    try:
        options = FitOptions.from_dict(fit)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    return sa.FitSpec(
        sw, phi, perm, function, rt, bool(splitByFluid), options, weightBy or "thickness",
        float(hMin or 0.0), int(max(3, minSamples or 10)),
    )


def _spec_from_model(project, model: SaturationModel, swCurve, porosityCurve, permeabilityCurve) -> sa.FitSpec:
    """The fit spec that matches a model (its curves and rock typing), for evaluating it on logs."""
    src = model.source or {}
    return _spec(
        project, swCurve or src.get("swCurve"), porosityCurve or src.get("porosityCurve"),
        permeabilityCurve or src.get("permeabilityCurve"), model.function, model.rock_typing.to_dict(),
        model.split_by_fluid, None, src.get("weightBy"), src.get("hMin"), None,
    )


def _setup_dict(api, setup: Setup) -> dict:
    project = api.require_project()
    grid = project.grid
    curves = default_curves(project)
    return {
        "contacts": setup.contacts.to_dict(),
        "regions": [r.to_dict() for r in setup.contacts.resolved()],
        "model": setup.model.to_dict() if setup.model is not None else None,
        "origin": setup.origin,
        "savedTo": setup.path,
        "notes": list(setup.notes),
        "warnings": setup.contacts.check_against(project, grid) + gas_cap_notes(setup.contacts, setup.model)
        + (basis_warnings(project, (setup.model.source or {}).get("swCurve"), (setup.model.source or {}).get("porosityCurve"))
           if setup.model is not None else []),
        "functions": describe_functions(),
        "defaults": {"curves": curves, "grid": default_grid_properties(project, curves["porosity"], curves["permeability"])},
        "zones": [z.name for z in project.zones],
        "gridZones": [z.name for z in grid.zones] if grid is not None else [],
        "gridSaturation": mark_stale(grid, setup.contacts, setup.model),
        "constants": {
            "jMetric": physics.J_CONSTANT_BAR, "jField": physics.J_CONSTANT_PSI,
            "jfuncMetric": physics.JFUNC_METRIC, "jfuncField": physics.JFUNC_FIELD,
            "gravity": physics.G, "labSystems": physics.LAB_SYSTEMS,
        },
    }


# -------------------------------------------------------------------- setup
@endpoint
@_user_errors
def sat_setup(api):
    """The project's fluid contacts, fluid properties and saturation-height model, with
    where they came from, the available functions and sensible default curves."""
    return _setup_dict(api, get_setup(api.require_project()))


@endpoint(mutates=True)
@_user_errors
def sat_set_contacts(api, contacts: dict, notes: list | None = None):
    """Replace the contacts / fluids / regions and save them with the project's edits."""
    project = api.require_project()
    setup = get_setup(project)
    new = ContactModel.from_dict(contacts)
    setup = Setup(new, setup.model, setup.origin, setup.path, list(notes) if notes is not None else setup.notes)
    save_setup(project, setup)
    mark_stale(project.grid, setup.contacts, setup.model)
    setup_saved(api)
    api.invalidate()
    return _setup_dict(api, setup)


@endpoint(mutates=True)
@_user_errors
def sat_set_model(api, model: dict | None = None):
    """Save the saturation-height model (function, rock typing, parameters per rock type) as
    the project's current one; ``null`` clears it. Pass the ``model`` of a ``sat_fit`` result,
    or the same structure with hand-entered parameters."""
    project = api.require_project()
    setup = get_setup(project)
    setup = Setup(setup.contacts, SaturationModel.from_dict(model) if model is not None else None,
                  setup.origin, setup.path, setup.notes)
    save_setup(project, setup)
    mark_stale(project.grid, setup.contacts, setup.model)
    setup_saved(api)
    api.invalidate()
    return _setup_dict(api, setup)


# ---------------------------------------------------------------------- fit
def _wire_fit(result: dict) -> dict:
    p = result["points"]
    result = dict(result)
    result["points"] = {
        **{k: p[k] for k in ("nTotal", "decimated", "wells")},
        "well": nd(p["well"], "i2"),
        **{k: nd(p[k], "f4") for k in ("md", "tvdss", "height", "pc", "x", "sw", "swPredicted", "porosity",
                                        "permeability", "inclination")},
        "rockType": nd(p["rockType"], "i4"),
        "phase": nd(p["phase"], "u1"),
        "used": nd(p["used"], "u1"),
    }
    return result


@endpoint(cache=True)
@_user_errors
def sat_fit(api, swCurve: str | None = None, porosityCurve: str | None = None, permeabilityCurve: str | None = None,
            function: str = "leverett_j", rockType: dict | None = None, splitByFluid: bool = False,
            fit: dict | None = None, weightBy: str = "thickness", hMin: float = 0.0, minSamples: int = 10,
            filter: dict | None = None, contacts: dict | None = None, model: dict | None = None,
            maxPoints: int = 6000):
    """Log-based saturation-height analysis.

    Fits ``function`` per rock type to the Sw log above the contact (or, with
    ``model``, scores the given functions without fitting) and returns the
    parameters, goodness of fit in saturation units, residual breakdowns, the
    fitted curve family and the points behind the classic QC plots. When the
    filter carries geometry cutoffs (INCL / TVDUNC) their effect is reported in
    ``filterEffect``.
    """
    project = api.require_project()
    cm = _contacts(api, contacts)
    given = SaturationModel.from_dict(model) if model is not None else None
    if given is not None:
        spec = _spec_from_model(project, given, swCurve, porosityCurve, permeabilityCurve)
    else:
        spec = _spec(project, swCurve, porosityCurve, permeabilityCurve, function, rockType, splitByFluid, fit,
                     weightBy, hMin, minSamples)
    flt = Filter.from_dict(filter)
    out = sa.analyse(project, cm, spec, flt, given, max_points=int(min(max(maxPoints, 100), 50000)))
    result = _wire_fit(out["result"])
    result["rockType"] = {**spec.rock_typing.to_dict(),
                          "labels": [{"code": c, "name": n} for c, n in sorted(out["table"].labels.items())]}
    result["fit"] = spec.options.to_dict()
    result["filterEffect"] = sa.filter_effect(project, cm, spec, flt, out) if given is None else None
    result["warnings"] = basis_warnings(project, spec.sw_curve, spec.phi_curve)
    return result


@endpoint(cache=True)
@_user_errors
def sat_well_profile(api, well: str, model: dict | None = None, contacts: dict | None = None,
                     filter: dict | None = None, swCurve: str | None = None, porosityCurve: str | None = None,
                     permeabilityCurve: str | None = None, maxSamples: int = 8000):
    """Log Sw and saturation-height Sw along one well (the Sw overlay track), with the
    height above the FWL, capillary pressure and which samples calibrate the function."""
    project = api.require_project()
    m = _model(api, model)
    spec = _spec_from_model(project, m, swCurve, porosityCurve, permeabilityCurve)
    r = sa.well_profile(project, _contacts(api, contacts), spec, Filter.from_dict(filter), m, well,
                        max_samples=int(min(max(maxSamples, 100), 100000)))
    for k in ("md", "tvdss", "sw", "swPredicted", "height", "pc", "x", "inclination", "tvdUncertainty"):
        r[k] = nd(r[k], "f4")
    r["rockType"] = nd(r["rockType"], "i4")
    r["phase"] = nd(r["phase"], "u1")
    r["used"] = nd(r["used"], "u1")
    r["curves"] = {"sw": spec.sw_curve, "porosity": spec.phi_curve, "permeability": spec.perm_curve}
    return r


@endpoint(cache=True)
@_user_errors
def sat_fwl_scan(api, by: str = "region", fwlMin: float | None = None, fwlMax: float | None = None, steps: int = 41,
                 fixedModel: bool = False, model: dict | None = None, swCurve: str | None = None,
                 porosityCurve: str | None = None, permeabilityCurve: str | None = None,
                 function: str = "leverett_j", rockType: dict | None = None, splitByFluid: bool = False,
                 fit: dict | None = None, weightBy: str = "thickness", hMin: float = 0.0, minSamples: int = 10,
                 filter: dict | None = None, contacts: dict | None = None):
    """Sw misfit against the free-water level, per contact region or per well.

    ``fixedModel`` (or an explicit ``model``) holds the functions fixed while
    the FWL moves; otherwise they are refitted at each step. The minimum is the
    FWL the logs prefer; a flat curve means they do not constrain it.
    """
    project = api.require_project()
    given = _model(api, model) if (fixedModel or model is not None) else None
    if given is not None:
        spec = _spec_from_model(project, given, swCurve, porosityCurve, permeabilityCurve)
    else:
        spec = _spec(project, swCurve, porosityCurve, permeabilityCurve, function, rockType, splitByFluid, fit,
                     weightBy, hMin, minSamples)
    cm = _contacts(api, contacts)
    cm.require_fwl()
    return sa.fwl_scan(project, cm, spec, Filter.from_dict(filter), by, fwlMin, fwlMax, steps, given)


# --------------------------------------------------------------------- grid
_OUTPUTS = ("sw", "sg", "so", "shc", "height", "pc")


def _grid_inputs(api, model: SaturationModel, porosity, permeability) -> tuple[str, str | None]:
    project = api.require_project()
    src = model.source or {}
    d = default_grid_properties(project, src.get("porosityCurve"), src.get("permeabilityCurve"))
    phi = porosity or d["porosity"]
    perm = permeability or d["permeability"]
    if not phi:
        raise ApiError("Choose the grid porosity property (porosity).")
    if model.fn.needs_perm and not perm:
        raise ApiError(
            f"{model.fn.label} needs a grid permeability property (permeability). Model or derive one first "
            "(for example simready_derive 'poroperm'), or use a height-based function."
        )
    return phi, perm


LOW_SW = 0.05  # a grid Sw below this with Swirr = 0 means the function runs toward Sw = 0 high in the column


def _grid_warnings(api, model: SaturationModel, contacts: ContactModel, porosity: str, res: dict) -> list[str]:
    """What to know about an applied saturation: porosity basis, gas cap treatment, very low Sw."""
    project = api.require_project()
    src = model.source or {}
    notes = basis_warnings(project, src.get("swCurve"), src.get("porosityCurve"), porosity)
    notes += gas_cap_notes(contacts, model)
    sw = res["sw"][res["active"]]
    sw = sw[np.isfinite(sw)]
    no_swirr = [g.label for g in model.groups if g.params is not None and g.params.get("swirr", 1.0) == 0.0]
    if sw.size and float(sw.min()) < LOW_SW and no_swirr:
        notes.append(f"Sw reaches {float(sw.min()):.3f} on the grid with Swirr = 0 ({', '.join(no_swirr)}): the power law "
                     "runs toward Sw = 0 high in the column. Check the fit with Swirr fitted or set; an exported J table "
                     "starts at Swirr (= the simulator's connate Sw, SWL).")
    return notes


def _output(result: dict, output: str) -> np.ndarray:
    if output == "so":
        return (1.0 - result["sw"] - result["sg"]).astype(np.float32)
    if output == "shc":
        return (1.0 - result["sw"]).astype(np.float32)
    return result[output]


@endpoint(cache=True)
@_user_errors
def sat_grid_preview(api, k: int | None = None, section: dict | None = None, output: str = "sw",
                     porosity: str | None = None, permeability: str | None = None,
                     rockTypeProperty: str | None = None, integration: str = "cell",
                     model: dict | None = None, contacts: dict | None = None):
    """Saturation of one K layer (map quads, like ``grid_layer``) or one I / J slice
    (``section = {axis: 'I'|'J', index}``, quads in distance-depth) without touching the grid.

    ``output``: sw, sg (gas), so (oil), shc (1 - Sw), height (m above FWL) or pc (bar).
    """
    from ..grid.geometry import layer_map

    grid = _grid(api)
    m = _model(api, model)
    cm = _contacts(api, contacts)
    if output not in _OUTPUTS:
        raise ApiError(f"output must be one of {', '.join(_OUTPUTS)}.")
    phi, perm = _grid_inputs(api, m, porosity, permeability)
    nc, nr, nl = grid.dims
    if (k is None) == (section is None):
        raise ApiError("Give either a layer (k) or a section ({axis, index}).")
    if k is not None:
        k0, k1 = grid.k_range(k=int(k))
        sel = (slice(0, nc), slice(0, nr), slice(k0, k1))
    else:
        axis = str(section.get("axis") or "").upper()
        index = int(section.get("index") or 0) - 1
        if axis not in ("I", "J"):
            raise ApiError("Section axis must be 'I' or 'J'.")
        if not 0 <= index < (nc if axis == "I" else nr):
            raise ApiError(f"Section index {index + 1} is outside the grid.")
        sel = (slice(index, index + 1), slice(0, nr), slice(0, nl)) if axis == "I" else (
            slice(0, nc), slice(index, index + 1), slice(0, nl))
    res = ga.apply_to_grid(grid, cm, m, phi, perm, rockTypeProperty, sel, integration)
    full = np.full(grid.dims, np.nan, dtype=np.float32)
    full[sel] = _output(res, output)
    base = {
        "output": output, "integration": integration, "origin": list(grid.origin),
        "porosity": phi, "permeability": perm, "summary": ga.summarise(res, grid),
        "warnings": _grid_warnings(api, m, cm, phi, res),
    }
    if k is not None:
        lm = layer_map(grid, GridProp("preview", full), sel[2].start, sel[2].stop, "mean")
        return {
            **base, "kind": "layer", "k": int(k), "n": int(lm["values"].size),
            "quads": nd(lm["quads"], "f4"), "values": nd(lm["values"], "f4"), "ij": nd(lm["ij"], "i4"),
            "valueRange": lm["valueRange"],
        }
    sec = ga.section(grid, full, axis, index)
    v = sec["values"]
    return {
        **base, "kind": "section", "axis": axis, "index": index + 1, "n": int(v.size),
        "quads": nd(sec["quads"], "f4"), "values": nd(v, "f4"), "along": nd(sec["along"], "i4"), "k": nd(sec["k"], "i4"),
        "length": sec["length"], "valueRange": [float(v.min()), float(v.max())] if v.size else [None, None],
    }


@endpoint(mutates=True)
@recorded
@_user_errors
def sat_grid_apply(api, name: str = "SW_SHF", porosity: str | None = None, permeability: str | None = None,
                   rockTypeProperty: str | None = None, integration: str = "cell", outputs: dict | None = None,
                   swlHeight: float | None = None, model: dict | None = None, contacts: dict | None = None):
    """Compute the saturation-height Sw on the whole grid and register it as property ``name``.

    ``outputs`` names optional companion properties: ``{sg, so, shc, height, pc, swl}``
    (gas, oil and hydrocarbon saturation; height above FWL, m; capillary pressure, bar; and
    ``swl`` = the function ``swlHeight`` metres above the FWL, a connate saturation for
    SWL). Every property records method and parameters in its ``meta``. Returns the
    GridSummary and statistics of the new Sw.
    """
    project = api.require_project()
    grid = _grid(api)
    m = _model(api, model)
    cm = _contacts(api, contacts)
    phi, perm = _grid_inputs(api, m, porosity, permeability)
    outputs = {k: str(v) for k, v in (outputs or {}).items() if v}
    unknown = [k for k in outputs if k not in (*_OUTPUTS[1:], "swl")]
    if unknown:
        raise ApiError(f"Unknown output(s) {', '.join(unknown)}; use sg, so, shc, height, pc, swl.")
    if "swl" in outputs and not (swlHeight and swlHeight > 0):
        raise ApiError("The swl output needs swlHeight (metres above the FWL, e.g. 300).")
    res = ga.apply_to_grid(grid, cm, m, phi, perm, rockTypeProperty, None, integration,
                           swl_height=swlHeight if "swl" in outputs else None)
    meta = {
        "method": "saturation-height function", "function": m.function, "integration": integration,
        "porosity": phi, "permeability": perm, "rockTypeProperty": rockTypeProperty,
        "model": m.to_dict(), "contacts": cm.to_dict(),
    }
    sw_curve = (m.source or {}).get("swCurve")
    grid.add_property(name, res["sw"], curve=sw_curve if sw_curve in project.curves else None, meta=meta)
    created = [name]
    for key, pname in outputs.items():
        values = res["swl"] if key == "swl" else _output(res, key)
        grid.add_property(pname, values, meta={**meta, "quantity": key, **({"swlHeight": swlHeight} if key == "swl" else {})})
        created.append(pname)
    api.invalidate()
    return {"created": created, "summary": ga.summarise(res, grid), "grid": grid.summary(),
            "warnings": _grid_warnings(api, m, cm, phi, res)}


@endpoint(cache=True)
@_user_errors
def sat_grid_wells(api, porosity: str | None = None, permeability: str | None = None,
                   rockTypeProperty: str | None = None, integration: str = "cell", filter: dict | None = None,
                   swCurve: str | None = None, porosityCurve: str | None = None, permeabilityCurve: str | None = None,
                   model: dict | None = None, contacts: dict | None = None):
    """Consistency at the wells, per blocked cell: the log Sw (pore-volume weighted), the
    saturation function evaluated on the log samples and upscaled the same way, and the model
    Sw from the grid properties - with statistics for function-vs-log, grid-vs-log and
    grid-vs-function, overall and per well."""
    from ..saturation.gridwells import blocked_comparison

    project = api.require_project()
    grid = _grid(api)
    m = _model(api, model)
    cm = _contacts(api, contacts)
    phi_name, perm_name = _grid_inputs(api, m, porosity, permeability)
    spec = _spec_from_model(project, m, swCurve, porosityCurve, permeabilityCurve)
    r = blocked_comparison(grid, project, cm, m, spec, Filter.from_dict(filter), phi_name, perm_name,
                           rockTypeProperty, integration)
    c = r["cells"]
    r["cells"] = {
        "well": nd(c["well"], "i2"), "i": nd(c["i"], "i4"), "j": nd(c["j"], "i4"), "k": nd(c["k"], "i4"),
        "rockTypeLog": nd(c["rockTypeLog"], "i4"), "rockTypeGrid": nd(c["rockTypeGrid"], "i4"),
        **{key: nd(c[key], "f4") for key in ("tvdss", "length", "swLog", "swFunction", "swGrid", "porosityLog", "porosityGrid")},
    }
    r["curves"] = {"sw": spec.sw_curve, "porosity": spec.phi_curve, "permeability": spec.perm_curve}
    r["properties"] = {"porosity": phi_name, "permeability": perm_name}
    return r
