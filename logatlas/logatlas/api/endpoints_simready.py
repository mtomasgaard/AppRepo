"""From populated grid to simulation hand-over: derived properties, in-place
volumes, the readiness checklist and the export of include files.

Wire types: frontend/src/lib/api/types.simready.ts. Methods: docs/simulation-ready.md.

Fluid contacts and regions are those of the saturation set-up (``sat_setup`` /
``sat_set_contacts``); every endpoint also accepts a ``contacts`` override so
the UI can show the effect of a contact change on volumes before saving it.
"""

from __future__ import annotations

import functools
import os

from ..grid.model import XTGEO_LOCK, XTGEO_MISSING, GridError, GridModel, prop_info, xtgeo_available
from ..model import Filter
from ..saturation.contacts import ContactModel
from ..saturation.errors import SaturationError
from ..saturation.store import get_setup
from ..simready import checks as ck
from ..simready import derive as dv
from ..simready import export as ex
from ..simready import volumetrics as vol
from ..simready.simulator import SWATINIT_MODES
from ..workflow.chain import recorded
from .core import ApiError, endpoint


def _user_errors(fn):
    @functools.wraps(fn)
    def wrapper(api, **params):
        if not xtgeo_available():
            raise ApiError(XTGEO_MISSING)
        try:
            return fn(api, **params)
        except (SaturationError, GridError) as exc:
            raise ApiError(str(exc)) from exc

    return wrapper


def _grid(api) -> GridModel:
    project = api.require_project()
    if project.grid is None:
        raise ApiError("No 3D grid is loaded. Load one first (grid_load).")
    return project.grid


def _contacts(api, contacts: dict | None) -> ContactModel:
    project = api.require_project()
    return ContactModel.from_dict(contacts) if contacts is not None else get_setup(project).contacts


_ROLE_NAMES = {
    "PORO": ("PORO", "PHIT", "PHIE", "PHIF", "POR"),
    "PERMX": ("PERMX", "KLOGH", "PERM", "PERMH", "KH"),
    "PERMY": ("PERMY",),
    "PERMZ": ("PERMZ", "KLOGV", "PERMV", "KV"),
    "NTG": ("NTG", "NETGROSS"),
    "SWATINIT": ("SWATINIT", "SW_SHF", "SW", "SWAT"),
    "SWL": ("SWL", "SWL_SHF", "SWIRR", "SWCON"),
    "ACTNUM": ("ACTNUM",),
    "SATNUM": ("SATNUM",),
    "EQLNUM": ("EQLNUM",),
    "FIPNUM": ("FIPNUM",),
}


def default_roles(grid: GridModel, project=None) -> dict:
    """A first guess of which grid property plays which simulator role: the model chain's
    porosity / permeability / N/G when it has them, else by property name."""
    from ..workflow.chain import chain_properties

    modelled = chain_properties(project) if project is not None else {}
    upper = {n.upper(): n for n in grid.props}
    roles = {}
    for role, names in _ROLE_NAMES.items():
        hit = next((upper[n] for n in names if n in upper), None)
        if hit is not None and (role in ("ACTNUM", "SATNUM", "EQLNUM", "FIPNUM")) != grid.props[hit].discrete:
            hit = None  # region roles need a discrete property, the others a continuous one
        roles[role] = hit
    for role, key in (("PORO", "porosity"), ("PERMX", "permeability"), ("NTG", "ntg")):
        if modelled.get(key):
            roles[role] = modelled[key]
    return roles


def _handedness(grid: GridModel):
    with XTGEO_LOCK:  # xtgeo's core is not thread-safe (see grid.model.XTGEO_LOCK)
        return getattr(grid.xgrid, "ijk_handedness", None)


@endpoint
@_user_errors
def simready_defaults(api):
    """What the hand-over workflow starts from: a suggested role-to-property mapping, the
    calculator operations, check thresholds and the export keywords with their deck sections."""
    grid = _grid(api)
    return {
        "properties": default_roles(grid, api.require_project()),
        "roles": [{"role": r, "section": ex.SECTIONS[r], "description": ex.DESCRIPTIONS[r],
                   "kind": "discrete" if r in ex.INTEGER else "continuous"} for r in ex.ORDER],
        "operations": list(dv.OPERATIONS),
        "thresholds": dict(ck.DEFAULTS),
        "formats": list(ex.FORMATS),
        "contactRules": ["partial", "centre"],
        "swatinitModes": list(SWATINIT_MODES),
        "groupBy": (["zone"] if grid.zones else []) + ["region"] + [n for n, p in grid.props.items() if p.discrete],
        "handedness": _handedness(grid),
    }


# ------------------------------------------------------------- calculator
@endpoint(mutates=True)
@recorded
@_user_errors
def simready_derive(api, name: str, operation: str, params: dict | None = None, curve: str | None = None,
                    contacts: dict | None = None):
    """Compute a derived grid property with one calculator operation and register it as ``name``.

    ``operation``: linear, poroperm, kvkh, lookup, cutoff or regions (parameters per
    operation in types.simready.ts). ``curve`` optionally links the result to a log curve
    so the logs-vs-grid views can compare them. Returns the property's statistics and the
    GridSummary.
    """
    project = api.require_project()
    grid = _grid(api)
    setup = get_setup(project)
    res = dv.derive(grid, operation, params, _contacts(api, contacts), setup.model)
    if curve is not None and curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    prop = grid.add_property(name, res["values"], discrete=res["discrete"], codes=res["codes"], curve=curve, meta=res["meta"])
    api.invalidate()
    return {"created": prop.name, "property": prop_info(prop, grid.active), "meta": res["meta"], "grid": grid.summary()}


@endpoint(cache=True)
@_user_errors
def simready_poroperm_fit(api, porosityCurve: str, permeabilityCurve: str, by: str = "all", curve: str | None = None,
                          method: str = "linear", filter: dict | None = None, minSamples: int = 10,
                          minR2: float = dv.POROPERM_MIN_R2):
    """Porosity-permeability transforms ``log10 K = a + b * porosity`` fitted on the logs, one
    per group (``by``: all, zone or curve = a discrete log such as facies). The ``table`` of
    the result is the ``table`` parameter of the 'poroperm' calculator operation.

    ``method``: 'linear' (default, least squares of log K on porosity: the predictor) or 'rma'.
    Groups whose fit has r2 below ``minR2`` (default 0.3) or a non-positive slope get the
    pooled transform instead (see simready/derive.py)."""
    project = api.require_project()
    for c in (porosityCurve, permeabilityCurve, *([curve] if curve else [])):
        if c not in project.curves:
            raise ApiError(f"Unknown curve {c!r}.")
    if by not in ("all", "zone", "curve"):
        raise ApiError("by must be 'all', 'zone' or 'curve'.")
    if by == "curve" and (not curve or project.curves[curve].kind != "discrete"):
        raise ApiError("by = 'curve' needs a discrete log curve (curve).")
    if method not in ("rma", "linear"):
        raise ApiError("method must be 'rma' or 'linear'.")
    if not 0 <= float(minR2) < 1:
        raise ApiError("minR2 must be between 0 and 1.")
    return dv.poroperm_from_logs(project, porosityCurve, permeabilityCurve, Filter.from_dict(filter), by, curve, method,
                                 int(max(3, minSamples)), float(minR2))


# ------------------------------------------------------------- volumetrics
@endpoint(cache=True)
@_user_errors
def simready_volumetrics(api, porosity: str, ntg: str | float | None = None, sw: str | None = None, sg: str | None = None,
                         groupBy: list | None = None, contactRule: str = "partial", swKind: str = "auto",
                         polygon: list | None = None, mask: str | None = None, realisations: list | None = None,
                         contacts: dict | None = None, swl: str | None = None, swModel: dict | None = None):
    """In-place volumes per group and in total: GRV, NRV, PV, HCPV, STOIIP, GIIP, and next to
    them what a simulator initialises from the Sw property as SWATINIT (``*Simulator``
    quantities and the ``simulator`` comparison per fluid region; ``swl`` = an SWL property
    the simulator would raise Sw to).

    ``groupBy`` lists 'zone', 'region' (fluid regions) and / or discrete property names.
    ``contactRule``: 'partial' (geometric fraction of cells above the contact) or 'centre'.
    ``swKind``: whether Sw is a whole-cell average ('cellAverage', as written by sat_grid_apply)
    or the saturation of the part above the contact ('aboveContact'); 'auto' decides from the
    property's provenance, else from its values (``swKindBasis`` says which).
    With ``realisations`` (``[{label?, porosity?, ntg?, sw?, sg?}]``, each overriding the base
    names) the totals of every case and their statistics are added under ``realisations``.

    ``swModel`` (``{model?, porosity?, permeability?, rockTypeProperty?, integration?}``) computes
    Sw (and Sg) on the fly from the saturation-height model (``model`` override or the saved one)
    and the ``contacts`` given here, without registering a property - for a live loop while a
    contact is dragged. ``sw`` / ``sg`` are then ignored; the result's ``properties.sw`` is
    '(saturation-height model)'.
    """
    grid = _grid(api)
    cm = _contacts(api, contacts)
    kwargs = {"group_by": groupBy, "contact_rule": contactRule, "polygon": polygon, "mask": mask, "sw_kind": swKind,
              "swl": swl}
    if swModel is not None:
        return _live_volumetrics(api, grid, cm, porosity, ntg, swModel, kwargs)
    try:
        result = vol.volumetrics(grid, cm, porosity, ntg, sw, sg, **kwargs)
        if realisations:
            if len(realisations) > 500:
                raise ApiError("At most 500 realisations per call.")
            base = {"porosity": porosity, "ntg": ntg, "sw": sw, "sg": sg}
            result["realisations"] = vol.realisations(grid, cm, base, list(realisations), **kwargs)
        else:
            result["realisations"] = None
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    return result


_LIVE_SW, _LIVE_SG = "__live_sw__", "__live_sg__"


def _live_volumetrics(api, grid: GridModel, cm: ContactModel, porosity: str, ntg, spec: dict, kwargs: dict) -> dict:
    """Volumes from a saturation computed on the fly (see simready_volumetrics ``swModel``)."""
    from ..saturation import gridapply as ga
    from ..saturation.model import SaturationModel

    project = api.require_project()
    spec = dict(spec or {})
    model = SaturationModel.from_dict(spec["model"]) if spec.get("model") else get_setup(project).model
    if model is None:
        raise ApiError("No saturation-height model: pass swModel.model or save one first.")
    integration = spec.get("integration") or "cell"
    phi = spec.get("porosity") or porosity
    res = ga.apply_to_grid(grid, cm, model, phi, spec.get("permeability"), spec.get("rockTypeProperty"), None, integration)
    meta = {"method": "saturation-height function", "integration": integration, "model": model.to_dict(),
            "contacts": cm.to_dict(), "porosity": phi, "permeability": spec.get("permeability"),
            "rockTypeProperty": spec.get("rockTypeProperty")}
    grid.add_property(_LIVE_SW, res["sw"], meta=meta)
    grid.add_property(_LIVE_SG, res["sg"], meta={**meta, "quantity": "sg"})
    try:
        result = vol.volumetrics(grid, cm, porosity, ntg, _LIVE_SW, _LIVE_SG, **kwargs)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    finally:
        grid.remove_property(_LIVE_SW)
        grid.remove_property(_LIVE_SG)
    label = "(saturation-height model)"
    result["properties"].update(sw=label, sg=label)
    result["notes"] = [n.replace(_LIVE_SW, label) for n in result["notes"]]
    result["realisations"] = None
    return result


# ----------------------------------------------------------- checks / export
@endpoint(cache=True)
@_user_errors
def simready_check(api, properties: dict | None = None, thresholds: dict | None = None, contacts: dict | None = None,
                   swatinitMode: str = "conserve", swKind: str = "auto"):
    """Simulation-readiness checklist of a property set: pass / info / warn / fail items with
    cell counts and numbers. ``properties`` maps simulator roles (PORO, PERMX, PERMY, PERMZ,
    NTG, SWATINIT, SWL, ACTNUM, SATNUM, EQLNUM, FIPNUM) to grid property names (NTG may be a
    number); defaults to ``simready_defaults().properties``. ``swatinitMode`` is how the export
    will write SWATINIT ('conserve' default, 'cellAverage', 'centre'); the simulator-equivalent
    items look at that array."""
    grid = _grid(api)
    roles = properties if properties is not None else default_roles(grid, api.require_project())
    return ck.run_checks(grid, _contacts(api, contacts), roles, thresholds, get_setup(api.require_project()).model,
                         swatinitMode, swKind)


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


@endpoint
@_user_errors
def simready_export(api, folder: str, properties: dict | None = None, formats: list | None = None,
                    geometry: bool = True, force: bool = False, title: str | None = None,
                    contacts: dict | None = None, swatinitMode: str = "conserve", swKind: str = "auto",
                    equilDatum: dict | list | None = None):
    """Write the property set as Eclipse include files and / or ROFF parameters plus an index.

    ``folder`` is created if needed (a relative path is taken inside the project folder).
    The readiness checklist is run first; with failing items the export is refused unless
    ``force`` is true. Every file is read back and verified. See simready/export.py.
    ``swatinitMode``: 'conserve' (default; the simulator's initial hydrocarbon volume equals the
    tool's), 'cellAverage' (the property unchanged) or 'centre' (Sw at the cell centre).
    ``equilDatum``: ``{depth, pressure}`` (m, bar) or a list per EQLNUM for EQUIL items 1-2;
    without it the EQUIL records are a template with placeholders.
    The result carries the text of the index (``indexText``) and of the EQUIL / J-table files
    (``texts``), as written.
    """
    project = api.require_project()
    grid = _grid(api)
    if not folder:
        raise ApiError("Choose a folder to export to.")
    folder = os.path.expanduser(str(folder))
    if not os.path.isabs(folder):
        if not project.path:
            raise ApiError("This project has no folder; give an absolute export folder.")
        folder = os.path.join(project.path, folder)
    cm = _contacts(api, contacts)
    roles = properties if properties is not None else default_roles(grid, api.require_project())
    model = get_setup(project).model
    checks = ck.run_checks(grid, cm, roles, None, model, swatinitMode, swKind)
    failing = [i for i in checks["items"] if i["status"] == "fail"]
    if failing and not force:
        raise ApiError(
            "The property set fails the readiness check ("
            + "; ".join(i["label"] + (f": {i['n']} cells" if i["n"] else "") for i in failing[:4])
            + "). Fix it, or export anyway with force."
        )
    try:
        result = ex.export_model(grid, cm, roles, folder, formats, bool(geometry), model, title or project.name,
                                 swatinitMode, equilDatum, swKind)
    except OSError as exc:
        raise ApiError(f"Could not write to {folder}: {exc}") from exc
    result["checks"] = {"status": checks["status"], "counts": checks["counts"],
                        "failing": [{"id": i["id"], "label": i["label"], "n": i["n"]} for i in failing]}
    result["indexText"] = _read(result["index"])
    result["texts"] = {f["file"]: _read(os.path.join(folder, f["file"])) for f in result["files"]
                       if f["file"].endswith((".inc", ".txt"))}
    return result
