"""Log-based saturation-height analysis (no grid needed).

Log data are taken only through ``Project.samples(curves, filter)``, so every
data-selection rule of the app (wells, zones, cutoffs - including the geometry
cutoffs on ``INCL`` and ``TVDUNC`` - manual exclusions and the sample
weighting) applies here without further code.

Which samples calibrate a function ("used"):

* valid Sw, porosity (> 0) and, for a J-function, permeability (> 0);
* above the depth where Sw is forced to 1 (OWC when given, else FWL) by more
  than ``hMin`` metres - samples at the contact carry the largest relative
  height error and say little about the curve;
* a known rock type.

Every sample with valid inputs gets a predicted Sw, used or not, so residuals
can also be judged where the function was not calibrated.

Goodness of fit is reported in saturation units (bias, RMSE, MAE of predicted
minus log Sw, weighted like the fit), broken down by height, by permeability
and by well, together with the ratio of predicted to log-derived hydrocarbon
pore thickness - the number that carries through to in-place volumes. The r2
of the log-log line is given too, but a high r2 in log space says little about
saturation error in good rock, where Sw is small and volumes are large.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from ..analysis.stats import weighted_quantiles
from ..model import Cutoff, Filter, Project
from .contacts import GAS, OIL, Column, ContactModel
from .errors import SaturationError
from .functions import FitOptions, fit, get_function
from .model import NO_ROCK_TYPE, GroupFunction, RockTyping, SaturationModel
from .physics import G, J_CONSTANT_BAR

GEOMETRY_CURVES = ("INCL", "TVDUNC")
WEIGHTS = ("thickness", "poreVolume")


@dataclass
class FitSpec:
    """What to fit: the three curves, the function, the rock typing and the options."""

    sw_curve: str
    phi_curve: str
    perm_curve: str | None
    function: str = "leverett_j"
    rock_typing: RockTyping | None = None
    split_by_fluid: bool = False
    options: FitOptions | None = None
    weight_by: str = "thickness"
    h_min: float = 0.0
    min_samples: int = 10

    def __post_init__(self):
        self.rock_typing = self.rock_typing or RockTyping()
        self.options = self.options or FitOptions()
        if self.weight_by not in WEIGHTS:
            raise SaturationError(f"weightBy must be one of {', '.join(WEIGHTS)}.")

    def curves(self) -> list[str]:
        c = [self.sw_curve, self.phi_curve]
        if self.perm_curve:
            c.append(self.perm_curve)
        if self.rock_typing.by == "curve" and self.rock_typing.curve:
            c.append(self.rock_typing.curve)
        return list(dict.fromkeys([*c, *GEOMETRY_CURVES]))


@dataclass
class Table:
    """Samples with everything derived from the contacts: one row per log sample."""

    s: pd.DataFrame
    region: np.ndarray
    col: Column
    sw: np.ndarray
    phi: np.ndarray
    perm: np.ndarray
    x: np.ndarray  # the function's predictor (J, Pc or h)
    code: np.ndarray  # rock type code (NO_ROCK_TYPE where unknown)
    valid: np.ndarray  # inputs present and reservoir rock
    used: np.ndarray  # calibrates the function
    w: np.ndarray  # fit weight
    labels: dict[int, str]


def rock_type_labels(project: Project, rt: RockTyping) -> dict[int, str]:
    if rt.by == "zone":
        return project.zone_names()
    if rt.by == "curve":
        meta = project.curves.get(rt.curve) if rt.curve else None
        return {int(k): str(v) for k, v in (meta.codes.items() if meta else [])}
    if rt.by == "permClass":
        return rt.perm_class_labels()
    return {0: "All"}


def rock_codes(project: Project, rt: RockTyping, s: pd.DataFrame, perm: np.ndarray) -> np.ndarray:
    n = len(s)
    if rt.by == "all":
        return np.zeros(n, dtype=np.int64)
    if rt.by == "zone":
        return s["ZONE"].to_numpy().astype(np.int64)
    if rt.by == "curve":
        v = s[rt.curve].to_numpy(dtype=float)
        return np.where(np.isfinite(v), np.round(v), NO_ROCK_TYPE).astype(np.int64)
    out = np.digitize(perm, np.asarray(rt.edges, dtype=float)).astype(np.int64)
    out[~np.isfinite(perm)] = NO_ROCK_TYPE
    return out


def build_table(project: Project, contacts: ContactModel, spec: FitSpec, flt: Filter) -> Table:
    """Samples passing ``flt`` with height, Pc, J, rock type and the 'used' flag."""
    fn = get_function(spec.function)
    if fn.needs_perm and not spec.perm_curve:
        raise SaturationError(f"{fn.label} needs a permeability curve.")
    s = project.samples(spec.curves(), flt)
    region = contacts.sample_regions(project, s)
    col = contacts.column(s["TVDSS"].to_numpy(dtype=float), region)
    sw = s[spec.sw_curve].to_numpy(dtype=float)
    phi = s[spec.phi_curve].to_numpy(dtype=float)
    perm = s[spec.perm_curve].to_numpy(dtype=float) if spec.perm_curve else np.full(len(s), np.nan)
    model = SaturationModel(spec.function, spec.rock_typing)
    with np.errstate(invalid="ignore"):
        x = model.predictor(col, perm, phi)
        valid = np.isfinite(sw) & np.isfinite(phi) & (phi > 0) & np.isfinite(col.height)
        if fn.needs_perm:
            valid &= np.isfinite(perm) & (perm > 0)
        code = rock_codes(project, spec.rock_typing, s, perm)
        used = valid & ~col.water & (col.height > max(spec.h_min, 0.0)) & (code != NO_ROCK_TYPE) & np.isfinite(x) & (x > 0)
    w = s["W"].to_numpy(dtype=float)
    if spec.weight_by == "poreVolume":
        w = w * np.where(np.isfinite(phi), phi, 0.0)
    return Table(s, region, col, sw, phi, perm, x, code, valid, used, w, rock_type_labels(project, spec.rock_typing))


# ------------------------------------------------------------------- stats
def sw_stats(obs: np.ndarray, pred: np.ndarray, w: np.ndarray, phi: np.ndarray, thickness: np.ndarray) -> dict:
    """Agreement of predicted and observed Sw. ``bias`` = mean(predicted - observed)."""
    ok = np.isfinite(obs) & np.isfinite(pred) & np.isfinite(w) & (w > 0)
    n = int(ok.sum())
    keys = ("rmse", "mae", "bias", "r2", "hcpvRatio", "hcLog", "hcPredicted")
    if n == 0:
        return {"n": 0, **{k: None for k in keys}}
    o, p, ww = obs[ok], pred[ok], w[ok]
    W = ww.sum()
    d = p - o
    mean_o = np.dot(ww, o) / W
    sst = float(np.dot(ww, (o - mean_o) ** 2))
    sse = float(np.dot(ww, d * d))
    pore = thickness[ok] * phi[ok]
    hc_log = float(np.dot(pore, 1.0 - o))
    hc_pred = float(np.dot(pore, 1.0 - p))
    return {
        "n": n,
        "rmse": math.sqrt(sse / W),
        "mae": float(np.dot(ww, np.abs(d)) / W),
        "bias": float(np.dot(ww, d) / W),
        "r2": 1.0 - sse / sst if sst > 0 else None,
        "hcpvRatio": hc_pred / hc_log if hc_log > 0 else None,
        "hcLog": hc_log,  # hydrocarbon pore thickness from the log Sw, m (sum of DMD * phi * (1 - Sw))
        "hcPredicted": hc_pred,
    }


def _binned(values: np.ndarray, edges: np.ndarray, t: "Evaluated", lo_key: str, hi_key: str) -> list[dict]:
    rows = []
    which = np.digitize(values, edges) - 1
    for b in range(len(edges) - 1):
        m = t.scored & (which == b)
        if not m.any():
            continue
        st = sw_stats(t.sw[m], t.pred[m], t.w[m], t.phi[m], t.dmd[m])
        rows.append({lo_key: float(edges[b]), hi_key: float(edges[b + 1]), "n": st["n"], "bias": st["bias"], "rmse": st["rmse"]})
    return rows


@dataclass
class Evaluated:
    """A table with predictions; ``scored`` marks samples that enter the residual statistics."""

    sw: np.ndarray
    pred: np.ndarray
    w: np.ndarray
    phi: np.ndarray
    dmd: np.ndarray
    scored: np.ndarray


# ---------------------------------------------------------------- fitting
def _fluid_of(phase: np.ndarray, split: bool) -> np.ndarray:
    """0 = any, 1 = oil leg, 2 = gas leg."""
    return np.where(phase == GAS, GAS, OIL) if split else np.zeros(phase.shape, dtype=np.int8)


_FLUID_NAME = {0: "any", OIL: "oil", GAS: "gas"}


def fit_groups(t: Table, spec: FitSpec) -> tuple[SaturationModel, list[dict]]:
    """Fit one function per rock type (and fluid leg). Returns the model and per-group facts."""
    fn = get_function(spec.function)
    fluid = _fluid_of(t.col.phase, spec.split_by_fluid)
    groups: list[GroupFunction] = []
    facts: list[dict] = []
    keys = sorted({(int(c), int(f)) for c, f in zip(t.code[t.used], fluid[t.used])})
    for code, fl in keys:
        m = t.used & (t.code == code) & (fluid == fl)
        label = t.labels.get(code, str(code))
        if spec.split_by_fluid:
            label = f"{label} ({_FLUID_NAME[fl]} leg)"
        n = int(m.sum())
        fact = {"code": code, "label": label, "fluid": _FLUID_NAME[fl], "n": n, "weight": float(t.w[m].sum())}
        if n < spec.min_samples:
            res = None
            message = f"Only {n} samples above the contact (fewer than {spec.min_samples}); no function fitted."
        else:
            res = fit(fn, t.x[m], t.sw[m], t.phi[m], t.w[m], spec.options)
            message = res.message
        if res is not None and res.ok:
            groups.append(GroupFunction(code, label, _FLUID_NAME[fl], res.params))
            fact.update(ok=True, message=res.message, params=res.params, derived=res.derived, constant=None,
                        nFit=res.n_fit, r2Log=res.r2_log)
        else:
            # no usable curve: carry the mean log Sw as a constant so the rock type is not left empty
            const = float(np.average(np.clip(t.sw[m], 0, 1), weights=t.w[m])) if n and t.w[m].sum() > 0 else 1.0
            groups.append(GroupFunction(code, label, _FLUID_NAME[fl], None, const))
            fact.update(ok=False, message=message, params=None, derived={}, constant=const,
                        nFit=0 if res is None else res.n_fit, r2Log=None)
        facts.append(fact)
    fallback = None
    if len(keys) > 1 and t.used.sum() >= spec.min_samples:
        res = fit(fn, t.x[t.used], t.sw[t.used], t.phi[t.used], t.w[t.used], spec.options)
        fallback = res.params if res.ok else None
    model = SaturationModel(
        spec.function, spec.rock_typing, spec.split_by_fluid, groups, fallback,
        source={"swCurve": spec.sw_curve, "porosityCurve": spec.phi_curve, "permeabilityCurve": spec.perm_curve,
                "fit": spec.options.to_dict(), "weightBy": spec.weight_by, "hMin": spec.h_min},
    )
    return model, facts


def predict(t: Table, model: SaturationModel) -> np.ndarray:
    """Predicted Sw for every row of the table (NaN where porosity / permeability is missing)."""
    return model.sw(t.code, t.col, t.phi, t.perm if model.fn.needs_perm else None)


def simplified_j(model: SaturationModel, params: dict, region, fluid: str) -> dict:
    """The J power law rewritten for the 'simplified J' ``h * sqrt(k/phi)`` (m sqrt(mD)) used
    by RMS-style jobs, valid for a single-fluid column of ``region``.

    With ``J = kappa * h * sqrt(k/phi)`` and ``kappa = 3.1415 * (rho_w - rho_hc) * g / 1e5 /
    (sigma cos theta)``: ``Sw* = (a kappa^b) (h sqrt(k/phi))^b`` and, in the inverse spelling,
    ``h sqrt(k/phi) = (a' / kappa) Sw*^b'``.
    """
    if model.function != "leverett_j" or not params:
        return {}
    gas = fluid == "gas" or region.hydrocarbon == "gas"
    d_rho = region.rhoWater - (region.rhoGas if gas else region.rhoOil)
    sigma = region.sigmaCosGw if gas else region.sigmaCosOw
    kappa = J_CONSTANT_BAR * d_rho * G / 1.0e5 / sigma
    a, b = params["a"], params["b"]
    return {"kappa": kappa, "a": a * kappa**b, "b": b, "aInverse": a ** (-1.0 / b) / kappa, "bInverse": 1.0 / b}


# ---------------------------------------------------------------- analysis
def _display_curves(t: Table, model: SaturationModel, contacts: ContactModel, facts: list[dict], h_max: float) -> None:
    """Add the fitted Sw-versus-height family and the Sw-versus-predictor line to each group."""
    fn = model.fn
    regs = contacts.resolved()
    fluid = _fluid_of(t.col.phase, model.split_by_fluid)
    heights = np.linspace(0.0, h_max, 81)
    for fact, g in zip(facts, model.groups):
        m = t.used & (t.code == g.code) & (fluid == {"any": 0, "oil": OIL, "gas": GAS}[g.fluid])
        fact["curves"] = None
        fact["line"] = None
        if g.params is None or not m.any():
            continue
        ridx = int(np.bincount(t.region[m]).argmax())
        reg = regs[ridx]
        col = contacts.column(reg.fwl - heights, np.full(heights.size, ridx))
        show = np.ones(heights.size, dtype=bool)
        if g.fluid == "gas":
            show = col.phase == GAS
        elif g.fluid == "oil":
            show = col.phase != GAS
        ww = t.w[m]
        phi_q = weighted_quantiles(t.phi[m], ww, [0.1, 0.5, 0.9])
        levels = []
        if fn.needs_perm:
            rq = np.sqrt(t.perm[m] / t.phi[m])
            for q, name in zip(weighted_quantiles(rq, ww, [0.1, 0.5, 0.9]), ("P10", "P50", "P90")):
                phi_l = float(phi_q[1])
                k_l = float(q * q * phi_l)
                levels.append((f"{name} sqrt(k/phi): k = {k_l:.3g} mD at phi = {phi_l:.2f}", k_l, phi_l))
        elif fn.id == "cuddy":
            for q, name in zip(phi_q, ("P10", "P50", "P90")):
                levels.append((f"{name} porosity = {q:.3f}", math.nan, float(q)))
        else:
            levels.append(("fitted curve", math.nan, float(phi_q[1])))
        sws = []
        for _, k_l, phi_l in levels:
            x = model.predictor(col, np.full(heights.size, k_l), np.full(heights.size, phi_l))
            v = fn.sw(g.params, x, np.full(heights.size, phi_l))
            sws.append(np.where(show, v, np.nan))
        fact["curves"] = {"region": reg.name, "height": heights, "labels": [lv[0] for lv in levels], "sw": sws}
        xs = t.x[m]
        xl = np.geomspace(max(float(np.quantile(xs, 0.002)), 1e-9), float(xs.max()), 60)
        fact["line"] = {"x": xl, "sw": fn.sw(g.params, xl, np.full(xl.size, float(phi_q[1])))}
        fact["simplifiedJ"] = simplified_j(model, g.params, reg, g.fluid)


def _position_effect(t: Table, model: SaturationModel, contacts: ContactModel, scored: np.ndarray) -> dict:
    """How much the indicative vertical position uncertainty (TVDUNC) moves the predicted Sw."""
    unc = t.s["TVDUNC"].to_numpy(dtype=float) if "TVDUNC" in t.s else np.full(len(t.s), np.nan)
    ok = scored & np.isfinite(unc)
    if not ok.any():
        return {"n": 0, "tvdUncP50": None, "tvdUncP90": None, "swSigmaMean": None, "swSigmaP90": None, "fractionHeightUncertain": None}
    z = t.s["TVDSS"].to_numpy(dtype=float)
    pm = []
    for sign in (-1.0, 1.0):
        col = contacts.column(z + sign * unc, t.region)
        pm.append(model.sw(t.code, col, t.phi, t.perm if model.fn.needs_perm else None))
    half = 0.5 * np.abs(pm[1] - pm[0])
    has = ok & np.isfinite(half)
    sigma, w = half[has], t.w[has]
    with np.errstate(invalid="ignore", divide="ignore"):
        rel = unc[ok] / t.col.height[ok]
    return {
        "n": int(ok.sum()),
        "tvdUncP50": float(np.median(unc[ok])),
        "tvdUncP90": float(np.quantile(unc[ok], 0.9)),
        # half the Sw change when a sample is moved up and down by its TVDUNC
        "swSigmaMean": float(np.average(sigma, weights=w)) if sigma.size and w.sum() > 0 else None,
        "swSigmaP90": float(np.quantile(sigma, 0.9)) if sigma.size else None,
        # share of samples whose height above the FWL is uncertain by more than a quarter
        "fractionHeightUncertain": float(np.mean(rel > 0.25)),
    }


def _summary(t: Table, pred: np.ndarray, scored: np.ndarray) -> dict:
    return sw_stats(t.sw[scored], pred[scored], t.w[scored], t.phi[scored], t.s["DMD"].to_numpy(dtype=float)[scored])


def analyse(
    project: Project,
    contacts: ContactModel,
    spec: FitSpec,
    flt: Filter,
    model: SaturationModel | None = None,
    max_points: int = 6000,
) -> dict:
    """The full log-based analysis: fit (unless ``model`` is given), predict and score.

    With ``model`` the functions are taken as they are (user-entered or saved
    parameters) and only predictions and statistics are computed.
    """
    contacts.require_fwl()
    t = build_table(project, contacts, spec, flt)
    if not t.valid.any():
        raise SaturationError(
            f"No samples with {spec.sw_curve}, {spec.phi_curve}"
            + (f" and {spec.perm_curve}" if spec.perm_curve and get_function(spec.function).needs_perm else "")
            + " in this selection."
        )
    fitted = model is None
    if fitted:
        if not t.used.any():
            raise SaturationError("No samples above the contact in this selection - check the free-water level and the filter.")
        model, facts = fit_groups(t, spec)
    else:
        facts = [
            {"code": g.code, "label": g.label, "fluid": g.fluid, "ok": g.params is not None, "message": "",
             "params": g.params, "derived": model.fn.derived(g.params) if g.params else {}, "constant": g.constant,
             "nFit": 0, "r2Log": None}
            for g in model.groups
        ]
    pred = predict(t, model)
    scored = t.used & np.isfinite(pred)
    dmd = t.s["DMD"].to_numpy(dtype=float)
    ev = Evaluated(t.sw, pred, t.w, t.phi, dmd, scored)
    fluid = _fluid_of(t.col.phase, model.split_by_fluid)
    for fact, g in zip(facts, model.groups):
        m = scored & (t.code == g.code) & (fluid == {"any": 0, "oil": OIL, "gas": GAS}[g.fluid])
        fact["stats"] = sw_stats(t.sw[m], pred[m], t.w[m], t.phi[m], dmd[m])
        if not fitted:
            fact["n"] = int((t.used & (t.code == g.code) & (fluid == {"any": 0, "oil": OIL, "gas": GAS}[g.fluid])).sum())
            fact["weight"] = float(t.w[m].sum())
    h_used = t.col.height[t.used]
    h_max = float(np.quantile(h_used, 0.995)) if h_used.size else 100.0
    _display_curves(t, model, contacts, facts, max(h_max, 1.0))

    # residual breakdowns
    h_edges = np.unique(np.round(np.quantile(t.col.height[scored], np.linspace(0, 1, 9)), 2)) if scored.any() else np.zeros(0)
    by_height = _binned(t.col.height, h_edges, ev, "h0", "h1") if h_edges.size > 1 else []
    by_perm = []
    if np.isfinite(t.perm[scored]).any():
        with np.errstate(invalid="ignore", divide="ignore"):
            lk = np.log10(np.where(t.perm > 0, t.perm, np.nan))
        lo, hi = math.floor(np.nanmin(lk[scored])), math.ceil(np.nanmax(lk[scored]))
        edges = np.arange(lo, max(hi, lo + 1) + 1, dtype=float)
        by_perm = [{"k0": 10 ** r["k0"], "k1": 10 ** r["k1"], **{k: r[k] for k in ("n", "bias", "rmse")}}
                   for r in _binned(lk, edges, ev, "k0", "k1")]
    wells = list(project.wells)
    well_code = t.s["WELL"].cat.codes.to_numpy()
    by_well = []
    for wi, name in enumerate(wells):
        m = scored & (well_code == wi)
        if m.any():
            st = sw_stats(t.sw[m], pred[m], t.w[m], t.phi[m], dmd[m])
            by_well.append({"well": name, **{k: st[k] for k in ("n", "bias", "rmse", "hcLog", "hcPredicted", "hcpvRatio")}})

    # points for the plots
    show = np.flatnonzero(t.valid & np.isfinite(t.col.height))
    n_total = int(show.size)
    if n_total > max_points:
        show = np.sort(np.random.default_rng(0).choice(show, max_points, replace=False))
    regs = contacts.resolved()
    counts = {
        "samples": int(len(t.s)),
        "valid": int(t.valid.sum()),
        "used": int(t.used.sum()),
        "belowContact": int((t.valid & t.col.water).sum()),
        "noRockType": int((t.valid & ~t.col.water & (t.code == NO_ROCK_TYPE)).sum()),
        "wells": int(len(np.unique(well_code[t.used]))),
    }
    return {
        "table": t,
        "model": model,
        "prediction": pred,
        "scored": scored,
        "result": {
            "function": model.function,
            "predictor": model.fn.predictor,
            "fitted": fitted,
            "curves": {"sw": spec.sw_curve, "porosity": spec.phi_curve, "permeability": spec.perm_curve},
            "weighting": {"samples": flt.weighting, "weightBy": spec.weight_by},
            "counts": counts,
            "regions": [{"index": i, "name": r.name, "n": int((t.used & (t.region == i)).sum()), "fwl": r.fwl,
                         "owc": r.owc, "goc": r.goc} for i, r in enumerate(regs)],
            "groups": facts,
            "overall": _summary(t, pred, scored),
            "residuals": {"byHeight": by_height, "byPermeability": by_perm, "byWell": by_well},
            "position": _position_effect(t, model, contacts, scored),
            "points": {
                "nTotal": n_total,
                "decimated": bool(n_total > show.size),
                "wells": wells,
                "well": well_code[show],
                "md": t.s["MD"].to_numpy(dtype=float)[show],
                "tvdss": t.s["TVDSS"].to_numpy(dtype=float)[show],
                "height": t.col.height[show],
                "pc": t.col.pc[show],
                "x": t.x[show],
                "sw": t.sw[show],
                "swPredicted": pred[show],
                "porosity": t.phi[show],
                "permeability": t.perm[show],
                "rockType": t.code[show],
                "phase": t.col.phase[show],
                "used": t.used[show],
                "inclination": t.s["INCL"].to_numpy(dtype=float)[show] if "INCL" in t.s else np.full(show.size, np.nan),
            },
            "model": model.to_dict(),
        },
    }


def geometry_cutoffs(flt: Filter) -> list[Cutoff]:
    return [c for c in flt.cutoffs if c.curve in GEOMETRY_CURVES]


def filter_effect(project: Project, contacts: ContactModel, spec: FitSpec, flt: Filter, base: dict) -> dict | None:
    """What the geometry cutoffs (INCL / TVDUNC) of ``flt`` change.

    Returns the fit obtained *without* them, and how the samples they remove
    compare with the function calibrated on the samples that pass - i.e. how
    far the high-angle / poorly positioned data sit from the low-angle trend.
    """
    cuts = geometry_cutoffs(flt)
    if not cuts:
        return None
    loose = replace(flt, cutoffs=[c for c in flt.cutoffs if c.curve not in GEOMETRY_CURVES])
    t_all = build_table(project, contacts, spec, loose)
    out: dict = {
        "cutoffs": [{"curve": c.curve, "min": c.min, "max": c.max} for c in cuts],
        "nUsedWith": int(base["table"].used.sum()),
        "nUsedWithout": int(t_all.used.sum()),
        "withCutoffs": base["result"]["overall"],
    }
    # samples removed by the geometry cutoffs, scored against the function fitted with them
    passing = {(w, md) for w, md in zip(base["table"].s["WELL"].astype(str), base["table"].s["MD"])}
    removed = np.array([(w, md) not in passing for w, md in zip(t_all.s["WELL"].astype(str), t_all.s["MD"])], dtype=bool)
    pred = predict(t_all, base["model"])
    m = removed & t_all.used & np.isfinite(pred)
    dmd = t_all.s["DMD"].to_numpy(dtype=float)
    out["removedSamples"] = sw_stats(t_all.sw[m], pred[m], t_all.w[m], t_all.phi[m], dmd[m])
    if t_all.used.any():
        model_all, facts_all = fit_groups(t_all, spec)
        pred_all = predict(t_all, model_all)
        sc = t_all.used & np.isfinite(pred_all)
        out["withoutCutoffs"] = sw_stats(t_all.sw[sc], pred_all[sc], t_all.w[sc], t_all.phi[sc], dmd[sc])
        out["groupsWithout"] = [{k: f[k] for k in ("code", "label", "fluid", "n", "params", "ok")} for f in facts_all]
    else:
        out["withoutCutoffs"] = None
        out["groupsWithout"] = []
    return out


# ------------------------------------------------------------ well profile
def well_profile(project: Project, contacts: ContactModel, spec: FitSpec, flt: Filter, model: SaturationModel,
                 well: str, max_samples: int = 8000) -> dict:
    """Log Sw and function Sw along one well, for the log-overlay track.

    Every sample of the well is returned (manual exclusions included, so the
    whole log can be drawn); ``used`` marks the samples that pass ``flt`` and
    calibrate the function.
    """
    if well not in project.wells:
        raise SaturationError(f"Unknown well {well!r}.")
    contacts.require_fwl()
    everything = Filter(wells=[well], weighting=flt.weighting, apply_exclusions=False)
    t = build_table(project, contacts, spec, everything)
    pred = predict(t, model)
    passing = build_table(project, contacts, spec, replace(flt, wells=[well]))
    used = np.isin(t.s["MD"].to_numpy(), passing.s["MD"].to_numpy()[passing.used])
    n = len(t.s)
    take = np.arange(n)
    if n > max_samples:
        take = np.unique(np.linspace(0, n - 1, max_samples).round().astype(int))
    dmd = t.s["DMD"].to_numpy(dtype=float)
    scored = used & np.isfinite(pred)
    regs = contacts.resolved()
    present = sorted(set(int(i) for i in np.unique(t.region))) if n else []
    return {
        "well": well,
        "n": n,
        "decimated": bool(n > take.size),
        "md": t.s["MD"].to_numpy(dtype=float)[take],
        "tvdss": t.s["TVDSS"].to_numpy(dtype=float)[take],
        "sw": t.sw[take],
        "swPredicted": pred[take],
        "height": t.col.height[take],
        "pc": t.col.pc[take],
        "x": t.x[take],
        "rockType": t.code[take],
        "phase": t.col.phase[take],
        "used": used[take],
        "inclination": t.s["INCL"].to_numpy(dtype=float)[take] if "INCL" in t.s else np.full(take.size, np.nan),
        "tvdUncertainty": t.s["TVDUNC"].to_numpy(dtype=float)[take] if "TVDUNC" in t.s else np.full(take.size, np.nan),
        "stats": sw_stats(t.sw[scored], pred[scored], t.w[scored], t.phi[scored], dmd[scored]),
        "contacts": [{"region": regs[i].name, "fwl": regs[i].fwl, "owc": regs[i].owc, "goc": regs[i].goc} for i in present],
    }


# ---------------------------------------------------------------- FWL scan
def fwl_scan(
    project: Project,
    contacts: ContactModel,
    spec: FitSpec,
    flt: Filter,
    by: str = "region",
    fwl_min: float | None = None,
    fwl_max: float | None = None,
    steps: int = 41,
    model: SaturationModel | None = None,
) -> dict:
    """Misfit of the saturation-height model as a function of the free-water level.

    For each unit (a contact region, or a well when ``by = "well"``) the FWL
    is moved through ``[fwl_min, fwl_max]`` while everything else stays as it
    is, and the Sw misfit (RMSE, weighted like the fit) of that unit's samples
    is recorded. The depth of the minimum is the FWL the logs prefer.

    With ``model`` the functions are held fixed (a curve calibrated elsewhere
    locates the contact here). Without it they are refitted at every step by
    log-log regression, which asks a weaker question - which FWL lets *some*
    curve of this family fit best - and needs a column tall enough to show
    curvature; a flat misfit curve means the logs do not constrain the FWL.
    An OWC of the scanned unit is ignored during the scan.
    """
    if by not in ("region", "well"):
        raise SaturationError("by must be 'region' or 'well'.")
    steps = int(min(max(steps, 5), 201))
    base = build_table(project, contacts, spec, flt)
    well_code = base.s["WELL"].cat.codes.to_numpy()
    wells = list(project.wells)
    regs = contacts.resolved()
    if by == "region":
        units = [(regs[i].name, base.region == i, i) for i in sorted(set(int(r) for r in np.unique(base.region[base.valid])))]
    else:
        units = []
        for wi in sorted(set(int(c) for c in np.unique(well_code[base.valid]))):
            m = well_code == wi
            units.append((wells[wi], m, int(np.bincount(base.region[m & base.valid]).argmax())))
    z_valid = base.s["TVDSS"].to_numpy(dtype=float)[base.valid & np.isfinite(base.sw)]
    if z_valid.size == 0:
        raise SaturationError("No samples with the chosen curves in this selection.")
    hc = base.valid & (base.sw < 0.95)
    z_hc = base.s["TVDSS"].to_numpy(dtype=float)[hc]
    lo = float(fwl_min) if fwl_min is not None else float(z_hc.max() if z_hc.size else z_valid.min())
    hi = float(fwl_max) if fwl_max is not None else lo + 100.0
    if not hi > lo:
        raise SaturationError("The FWL range is empty (fwlMax must be deeper than fwlMin).")
    candidates = np.linspace(lo, hi, steps)
    quick = replace(spec, options=replace(spec.options, regression="sw_on_x"))
    dmd_all = base.s["DMD"].to_numpy(dtype=float)
    out_units = []
    for name, member, ridx in units:
        rmse = np.full(steps, np.nan)
        n_used = np.zeros(steps, dtype=int)
        for si, fwl in enumerate(candidates):
            trial = ContactModel(contacts.region_by, contacts.property, contacts.default,
                                 [dict(r) for r in contacts.regions], contacts.gas_cap_sw)
            source = regs[ridx]
            override = {k: getattr(source, k) for k in ("goc", "hydrocarbon", "rhoWater", "rhoOil", "rhoGas",
                                                         "sigmaCosOw", "sigmaCosGw", "bo", "bg", "rs", "rv")}
            if override["goc"] is not None and override["goc"] >= fwl:
                continue
            trial.regions.append({"name": "__scan__", **override, "fwl": float(fwl), "owc": None,
                                  "zones": [], "codes": [], "wells": []})
            scan_idx = len(trial.regions)
            region = np.where(member, scan_idx, base.region).astype(np.int16)
            col = trial.column(base.s["TVDSS"].to_numpy(dtype=float), region)
            sm = SaturationModel(spec.function, spec.rock_typing)
            with np.errstate(invalid="ignore"):
                x = sm.predictor(col, base.perm, base.phi)
                used = (base.valid & ~col.water & (col.height > max(spec.h_min, 0.0)) & (base.code != NO_ROCK_TYPE)
                        & np.isfinite(x) & (x > 0))
            t = Table(base.s, region, col, base.sw, base.phi, base.perm, x, base.code, base.valid, used, base.w, base.labels)
            if model is None:
                if used.sum() < spec.min_samples:
                    continue
                m_fit, _ = fit_groups(t, quick)
            else:
                m_fit = model
            pred = predict(t, m_fit)
            # score every valid sample of the unit: a hydrocarbon-bearing sample that the trial
            # FWL puts in the water leg (predicted Sw = 1) must count against that FWL
            sc = member & base.valid & np.isfinite(pred) & (base.code != NO_ROCK_TYPE)
            if sc.sum() < 3:
                continue
            st = sw_stats(base.sw[sc], pred[sc], base.w[sc], base.phi[sc], dmd_all[sc])
            rmse[si] = st["rmse"]
            n_used[si] = int((used & member).sum())
        best = int(np.nanargmin(rmse)) if np.isfinite(rmse).any() else None
        out_units.append({
            "name": name,
            "currentFwl": regs[ridx].fwl,
            "rmse": rmse,
            "nUsed": n_used,
            "bestFwl": float(candidates[best]) if best is not None else None,
            "bestRmse": float(rmse[best]) if best is not None else None,
            "atEdge": bool(best in (0, steps - 1)) if best is not None else False,
            "n": int((member & base.valid).sum()),
        })
    return {"by": by, "mode": "fixed" if model is not None else "refit", "fwl": candidates, "units": out_units}
