"""What can be modelled on the loaded grid, and default parameters proposed from the data.

Defaults are a starting point for interactive tuning, not an interpretation:
every proposed number carries its source ('data' = fitted to the blocked data,
'default' = a rule of thumb because the data cannot tell) in ``sources``.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.special import ndtri

from ..analysis.variogram import MODEL_TYPES, fit_variogram
from . import qc as qcm
from .engine import Session, prepare, resolve_property
from .facies import PROPORTION_MODES, RULES
from .params import ALGORITHMS, KRIGING_TYPES, parse
from .properties import is_modeling
from .scaleup import CONTINUOUS_METHODS
from .sgs import MAX_CELLS as SGS_MAX_CELLS
from .transform import DISTRIBUTIONS, VERTICAL_TRENDS
from .variogram import ModelingError

_SKIP_FAMILIES = ("geometry", "zone")


def _nice(v: float, step: float) -> float:
    return float(max(step, round(v / step) * step))


def describe(session: Session) -> dict:
    """Inventory for the modelling UI (``ModelingDescription`` in types.modeling.ts)."""
    project, model = session.project, session.model
    zones = model.zones or []
    intervals = [(z.name, z.k0, z.k1) for z in zones] or [(None, 0, model.dims[2])]
    curves = []
    for c in project.curves.values():
        if c.family in _SKIP_FAMILIES or not any(c.name in w.data.columns and w.data[c.name].notna().any() for w in project.wells.values()):
            continue
        discrete = c.kind == "discrete"
        curves.append({
            "name": c.name, "family": c.family, "unit": c.unit, "kind": c.kind,
            "defaultModel": "facies" if discrete and c.family != "netflag" else "continuous",
            "log": bool(c.family == "perm" or c.scale == "log"),
            "codes": [{"code": int(k), "name": v} for k, v in sorted(c.codes.items())] if discrete else [],
        })
    props = [
        {"name": p.name, "kind": "discrete" if p.discrete else "continuous", "origin": p.origin, "curve": p.curve,
         "modeling": is_modeling(p), "role": p.meta.get("role") if is_modeling(p) else None,
         "set": p.meta.get("set") if is_modeling(p) else None,
         "codes": [{"code": int(k), "name": v} for k, v in sorted(p.codes.items())] if p.discrete else []}
        for p in model.props.values()
    ]
    return {
        "grid": model.name,
        "intervals": [
            {"zone": name, "kRange": [k0 + 1, k1], "simbox": session.box(k0, k1, name).info()} for name, k0, k1 in intervals
        ],
        "curves": curves,
        "properties": props,
        "options": {
            "algorithms": list(ALGORITHMS), "variogramTypes": list(MODEL_TYPES),
            "scaleUpMethods": list(CONTINUOUS_METHODS), "distributions": list(DISTRIBUTIONS),
            "verticalTrends": list(VERTICAL_TRENDS), "krigingTypes": list(KRIGING_TYPES),
            "truncationRules": list(RULES), "proportionModes": list(PROPORTION_MODES),
        },
        "limits": {"sgsMaxCells": SGS_MAX_CELLS},
    }


def _fit_range(entry: dict | None, min_pairs: int) -> tuple[float, float] | None:
    """(range, nugget fraction) of a spherical fit to an experimental variogram, or None."""
    if entry is None:
        return None
    fit = fit_variogram(entry["h"], entry["gamma"], entry["nPairs"], "spherical", min_pairs=min_pairs, sill_hint=1.0)
    if fit is None or fit.at_range_bound or not fit.model.sill > 0:
        return None
    return float(fit.model.range), float(min(max(fit.model.nugget / fit.model.sill, 0.0), 0.5))


def defaults(session: Session, d: dict) -> dict:
    """Propose a complete ``ModelingParams`` for the curve / interval in ``d``.

    ``d`` needs ``curve`` (or ``netCutoffs``) and ``zone`` / ``kRange`` (optional when the
    grid has one zone); ``filter``, ``kind``, ``scaleUp`` and ``perFacies`` are taken over.
    The data are analysed as one population even with ``perFacies`` (a facies alone rarely
    has the data for a variogram); per-facies settings are then refined as overrides.
    """
    project, model = session.project, session.model
    seed_params = {k: d[k] for k in ("curve", "netCutoffs", "zone", "kRange", "filter", "kind", "scaleUp") if d.get(k) is not None}
    per_facies = d.get("perFacies") or None
    if per_facies:
        resolve_property(model, str(per_facies.get("property")), 0)
    # a provisional variogram lets the parameters parse; it is replaced below
    seed_params["variogram"] = {"type": "spherical", "nugget": 0.0, "majorRange": 1000.0, "minorRange": 1000.0, "verticalRange": 5.0}
    p = parse(seed_params, project, model)
    box = session.box(p.k0, p.k1, p.zone)
    box_extent = box.extent
    lateral_default = _nice(0.25 * min(box_extent[0], box_extent[1]), 50.0)
    vertical_default = _nice(max(box_extent[2] / 3.0, 3 * box.dz), 0.5)
    notes: list[str] = []
    sources = {"majorRange": "default", "minorRange": "default", "verticalRange": "default", "nugget": "default"}
    meta = project.curves.get(p.curve) if p.curve else None
    log = bool(meta is not None and (meta.family == "perm" or meta.scale == "log")) and p.kind == "continuous"
    transform: dict = {"log": log, "verticalTrend": {"mode": "none", "smooth": 2}, "lateralTrend": {"order": 0},
                       "distribution": {"source": "blocked"}}
    seed_params["transform"] = transform
    p = parse(seed_params, project, model)
    prep = prepare(session, p)
    cells = prep.scaled.cells
    per_well = cells.groupby("WELL").agg(n=("VALUE", "size"), layers=("bk", "nunique"))
    lateral_wells = [prep.scaled.wells[int(w)] for w, r in per_well.iterrows() if r.n / max(r.layers, 1) >= 2.0]
    n_wells = int(len(per_well))
    diagnostics = {
        "nWells": n_wells, "nCells": int(len(cells)), "lateralWells": lateral_wells,
        "weightRatio": float(prep.weights.max() / max(prep.weights.min(), 1e-12)),
        "declusterCell": prep.decluster_cell,
    }
    if lateral_wells:
        notes.append(
            f"{', '.join(lateral_wells)} place{'s' if len(lateral_wells) == 1 else ''} two or more cells per layer "
            "(high-angle): the declustered target distribution is proposed"
        )
    declustered = bool(lateral_wells) or diagnostics["weightRatio"] > 3.0
    variogram = {"type": "spherical", "nugget": 0.0, "majorRange": lateral_default, "minorRange": lateral_default,
                 "verticalRange": vertical_default, "azimuth": 0.0, "dip": 0.0}
    out_params = {k: v for k, v in seed_params.items() if k != "variogram"}
    out_params.setdefault("scaleUp", p.scale_up.to_dict())
    out_params.update({"algorithm": "grfs", "seed": 1})
    suggestions: dict = {"secondary": [], "faciesProperties": [pp.name for pp in model.props.values() if pp.discrete]}

    if p.kind == "facies":
        f = prep.facies
        out_params.pop("transform", None)
        out_params["truncation"] = {"rule": "hierarchical", "order": f.codes, "sweeps": 20}
        out_params["proportions"] = {"mode": "curve", "smooth": 2, "prior": 3.0}
        notes.append(
            "facies variogram ranges are rules of thumb (a quarter of the interval's lateral extent, a third of "
            "its thickness): the Gaussian field behind the facies cannot be fitted from blocked codes directly"
        )
    else:
        g = prep.groups[0]
        if declustered:
            transform["distribution"] = {"source": "declustered"}
        # vertical trend: proposed when layer means explain a clear share of the variance
        tr = g.transform
        ok = tr.valid
        bk = cells["bk"].to_numpy()[ok]
        if ok.sum() > box.shape[2] + 5:
            work = tr.working(cells["VALUE"].to_numpy(dtype=float))[ok]
            w = prep.weights[ok]
            layer_w = np.bincount(bk, w, box.shape[2])
            layer_mean = np.bincount(bk, w * work, box.shape[2]) / np.where(layer_w > 0, layer_w, 1.0)
            total = float(np.average((work - np.average(work, weights=w)) ** 2, weights=w))
            within = float(np.average((work - layer_mean[bk]) ** 2, weights=w))
            n, k = int(ok.sum()), int((layer_w > 0).sum())
            r2_adj = 1.0 - (within / total) * (n - 1) / max(n - k, 1) if total > 0 else 0.0
            diagnostics["verticalTrendR2"] = r2_adj
            if r2_adj > 0.15 and n_wells >= 3 and not per_facies:
                transform["verticalTrend"] = {"mode": "data", "smooth": 2}
                notes.append(f"layer means explain {r2_adj:.0%} of the variance (adjusted): a vertical trend is proposed")
            elif r2_adj > 0.15 and per_facies:
                notes.append(
                    f"layer means explain {r2_adj:.0%} of the variance of all blocked cells; with a facies model "
                    "much of that is the facies succession, so no vertical trend is proposed within facies"
                )
        seed_params["transform"] = transform
        p = parse(seed_params, project, model)
        prep = prepare(session, p)
        g = prep.groups[0]
        well = cells["WELL"].to_numpy()[g.transform.valid]
        dv = qcm.data_variograms(g.idx, g.y, well, box, None)
        vfit = _fit_range(dv["vertical"], 10)
        if vfit is not None:
            variogram["verticalRange"] = _nice(min(max(vfit[0], 2 * box.dz), box_extent[2]), 0.5)
            variogram["nugget"] = round(vfit[1], 2)
            sources["verticalRange"] = sources["nugget"] = "data"
        else:
            notes.append("no stable vertical variogram fit: the vertical range is a third of the interval thickness")
        lat = dv["lateral"]
        lfit = _fit_range(lat, 10) if n_wells >= 5 else None
        # the shortest separation the wells sample: a range below it cannot be told from a nugget
        resolved = float(np.nanmin(lat["h"][lat["nPairs"] >= 10], initial=np.inf)) if lat is not None else math.inf
        diagnostics["lateralResolution"] = resolved if math.isfinite(resolved) else None
        if lfit is not None and lfit[0] >= 1.5 * resolved:
            r = _nice(min(lfit[0], max(box_extent[0], box_extent[1])), 50.0)
            variogram["majorRange"] = variogram["minorRange"] = r
            sources["majorRange"] = sources["minorRange"] = "data"
            notes.append("lateral range fitted to pairs of different wells in the same layer (isotropic: set azimuth and minor range from geology)")
        elif lfit is not None:
            notes.append(
                f"wells in the same layer are already uncorrelated at the shortest separation they sample "
                f"(about {resolved:.0f} m): the lateral range is not resolved by the data and is set to a quarter "
                "of the interval's lateral extent - set it from geological knowledge"
            )
        else:
            notes.append(
                f"{n_wells} wells do not define a lateral variogram: the lateral range is a quarter of the "
                "interval's lateral extent - set it from geological knowledge"
            )
        out_params["transform"] = transform
        # secondary candidates: continuous properties ranked by normal-score correlation at the well cells
        sl = tuple(slice(o, o + s) for o, s in zip(box.offset, box.shape))
        for prop in model.props.values():
            if prop.discrete or prop.meta.get("role") not in (None, "property", "realization", "mean"):
                continue
            v = prop.values[sl][g.idx[:, 0], g.idx[:, 1], g.idx[:, 2]].astype(float)
            okv = np.isfinite(v)
            if okv.sum() < 5 or np.std(v[okv]) == 0:
                continue
            rank = np.argsort(np.argsort(v[okv]))
            r = float(np.corrcoef(g.y[okv], ndtri((rank + 0.5) / okv.sum()))[0, 1])
            if math.isfinite(r):
                suggestions["secondary"].append({"property": prop.name, "dataCorrelation": r, "n": int(okv.sum())})
        suggestions["secondary"].sort(key=lambda s: -abs(s["dataCorrelation"]))
    out_params["variogram"] = variogram
    if per_facies:
        out_params["perFacies"] = per_facies
    if not prep.scaled.counts.get("nCells"):
        raise ModelingError(f"No blocked data for {p.label} in {p.interval}.")
    return {
        "params": out_params, "sources": sources, "notes": notes + list(prep.notes), "diagnostics": diagnostics,
        "suggestions": suggestions, "simbox": box.info(), "interval": p.interval, "kind": p.kind,
    }
