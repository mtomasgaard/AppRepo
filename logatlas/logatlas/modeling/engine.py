"""The modelling pipeline: blocked data -> transform -> Gaussian field -> property.

A :class:`Session` belongs to one loaded grid and caches every stage that a
parameter change does not touch: sample location (depends on nothing but the
grid), blocked cells (filter, scale-up), fitted transforms, the covariance
spectrum of a variogram, the Cholesky factor of the data covariance, and the
white noise of a seed. Dragging a variogram range therefore costs one spectrum,
one small factorisation and a handful of FFTs.

Preview and full run are the same computation: the Gaussian field is always
simulated on the whole simbox (that part is cheap) and a preview merely
back-transforms and returns one slice of it. A preview is therefore exactly
the slice the full run with the same parameters and seed will contain.
"""

from __future__ import annotations

import datetime
import json
import time
import weakref
import zlib
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
from scipy.special import ndtri

from .. import kernels
from . import facies as fc
from . import qc as qcm
from . import sgs
from .gaussian import GaussianField, Kriger, LatticeCorrelation, ResidualField, lattice_variogram, moving_average
from .params import Params
from .scaleup import (
    Scaled, decluster_weights, default_decluster_cell, locate_all, located_samples, scale_up, zone_code_of,
)
from .simbox import SimBox, box_from_grid
from .transform import Transform, TransformSpec, physical_bounds
from .variogram import ModelingError, Variogram

FULL = (slice(None), slice(None), slice(None))
MIN_GROUP_DATA = 3  # fewer blocked cells than this in a facies: pooled distribution, no conditioning
EXACT_VARIANCE_BUDGET = 1.5e11  # n_data^2 x cells of the zone beyond which kriging variance goes Monte Carlo
# Monte-Carlo kriging variance: relative standard error of the variance sqrt(2 / n), of the
# standard deviation sqrt(1 / (2 n)) = 5 % per cell with 200 simulated kriging errors.
MONTE_CARLO_SIMS = 200
MAX_REALIZATIONS = 500
# Co-simulation, 'property' meaning: when the residual covariance (C1 - rho^2 C2) / (1 - rho^2)
# is so far from admissible that clipping its negative spectrum adds more than this share of
# its variance, the projection no longer resembles the request and can be very smooth: with a
# secondary that is white noise in a facies (Drogon coal: porosity 0 everywhere, ranked at
# random) conditioning to the wells blew the scores up to a standard deviation of 4. The
# entered variogram is then used for the residual (a valid, stable choice) and the result says so.
MAX_PROJECTION = 0.5
ADMISSIBLE_DEVIATION = 0.1  # co-simulation: largest |gamma obtained - gamma entered| still called "reached"
MAX_REALIZATION_BYTES = 1.5e9  # the stack of realisations kept in memory for the percentiles
FIELD_CACHE_CELLS = 40_000_000

# Cell-wise summaries of a realisation set. Percentiles count from the LOW end: P10 is the value
# 10 % of the realisations are below. Reserves reporting (SPE-PRMS) and many volumetrics tools
# use the opposite, exceedance convention (P90 = low). None of these maps is a realisation.
_NOT_A_REALISATION = ("cell-wise summary of the realisations, not a realisation: smoother than any of them, "
                      "not a low / base / high model for volumes or flow")
SUMMARY_LABELS = {
    "mean": f"Mean - {_NOT_A_REALISATION}",
    "std": f"Standard deviation (population, ddof = 0) - {_NOT_A_REALISATION}",
    "p10": "P10 (low: 10 % of realisations lower) - " + _NOT_A_REALISATION
           + "; reserves reporting calls this P90 (exceedance convention)",
    "p50": f"P50 (median: 50 % of realisations lower) - {_NOT_A_REALISATION}",
    "p90": "P90 (high: 90 % of realisations lower) - " + _NOT_A_REALISATION
           + "; reserves reporting calls this P10 (exceedance convention)",
    "mode": f"Most probable facies - {_NOT_A_REALISATION}",
    "probability": "Probability of the facies over the realisations - a cell-wise summary, not a realisation",
}


class _LRU:
    def __init__(self, size: int):
        self.size = size
        self.items: OrderedDict = OrderedDict()

    def get(self, key, make):
        if key in self.items:
            self.items.move_to_end(key)
            return self.items[key]
        value = make()
        self.items[key] = value
        while len(self.items) > self.size:
            self.items.popitem(last=False)
        return value


@dataclass
class Group:
    """One stationary population: the whole interval, or the cells of one facies."""

    code: int | None
    mask: np.ndarray  # box bool: cells this group fills
    transform: Transform
    idx: np.ndarray  # (n, 3) box indices of the conditioning cells
    y: np.ndarray  # their normal scores
    data: np.ndarray  # their property values (what the well cells are set to)
    vario: Variogram
    rho: float = 0.0
    y2: np.ndarray | None = None  # normal scores of the secondary on the box (collocated co-simulation)
    variogram_of: str = "property"  # co-simulation: the entered variogram is the property's or the residual's
    notes: list[str] = field(default_factory=list)
    secondary_info: dict | None = None


@dataclass
class FaciesPrep:
    codes: list[int]  # truncation order
    names: dict[int, str]
    index: np.ndarray  # per blocked cell: position of its code in `codes`
    idx: np.ndarray  # (n, 3) box indices
    weights: np.ndarray
    p: np.ndarray  # (nk, n_codes) target proportions
    t: np.ndarray  # thresholds
    variograms: list[Variogram]  # one per Gaussian field
    background: dict | None = None  # hierarchical rule: {code, name, rule}


@dataclass
class Prepared:
    box: SimBox
    scaled: Scaled
    weights: np.ndarray  # declustering weights of scaled.cells (mean 1)
    decluster_cell: float
    location: dict
    groups: list[Group]
    facies: FaciesPrep | None
    notes: list[str]


@dataclass
class Sim:
    values: np.ndarray  # property over the requested box region (NaN where not modelled)
    y: np.ndarray | None  # merged normal-score field on the full box (continuous)
    fields: list[np.ndarray]  # Gaussian fields (facies)
    kstd: np.ndarray | None  # kriging standard deviation (normal-score units) over the region
    conditioning: dict
    info: dict


class Session:
    """Caches of the modelling engine for one project + loaded grid."""

    def __init__(self, project, model):
        self.project = project
        self.model = model
        self._location = None
        self._boxes: dict = {}
        self._samples = _LRU(4)
        self._scaled = _LRU(8)
        self._prepared = _LRU(8)
        self._fields = _LRU(8)
        self._krigers = _LRU(12)
        self._noise = _LRU(8)
        self._truncated = _LRU(16)
        self._versions: dict[str, tuple] = {}
        self.qc: dict[str, dict] = {}  # property name -> {interval label: QC of the last run}

    def version(self, prop) -> tuple[str, int]:
        """Cache key of a grid property's current content: (name, counter). The counter moves
        whenever the property's array is replaced (identity is checked through a weak
        reference, so a recycled memory address cannot pass for the old array)."""
        ref, count = self._versions.get(prop.name, (None, 0))
        if ref is None or ref() is not prop.values:
            count += 1
            self._versions[prop.name] = (weakref.ref(prop.values), count)
        return prop.name, count

    # ----------------------------------------------------------------- stages
    def box(self, k0: int, k1: int, name: str | None) -> SimBox:
        key = (k0, k1)
        if key not in self._boxes:
            self._boxes[key] = box_from_grid(self.model, k0, k1, name)
        return self._boxes[key]

    def samples(self, curves: tuple[str, ...], p: Params):
        def make():
            if self._location is None:
                self._location = locate_all(self.model, self.project)
            return located_samples(self.model, self.project, list(curves), p.flt, self._location)

        return self._samples.get((curves, p.filter_json), make)

    def scaled(self, p: Params) -> tuple[Scaled, dict]:
        def make():
            curves = [p.curve] if p.curve else [c.curve for c in p.net_cutoffs]
            if p.scale_up.bias_curve:
                curves.append(p.scale_up.bias_curve)
            samples, location = self.samples(tuple(dict.fromkeys(curves)), p)
            if p.net_cutoffs:
                ok = np.ones(len(samples), dtype=bool)
                missing = np.zeros(len(samples), dtype=bool)
                for c in p.net_cutoffs:
                    v = samples[c.curve].to_numpy(dtype=float)
                    missing |= np.isnan(v)
                    if c.min is not None:
                        ok &= v >= c.min
                    if c.max is not None:
                        ok &= v <= c.max
                value = np.where(missing, np.nan, ok.astype(float))
            else:
                value = samples[p.curve].to_numpy(dtype=float)
            box = self.box(p.k0, p.k1, p.zone)
            scaled = scale_up(
                samples, value, box, self.model.dz, p.scale_up, list(self.project.wells),
                zone_code_of(self.model, self.project, p.k0, p.k1), discrete=p.kind == "facies",
            )
            return scaled, location

        return self._scaled.get(p.data_key(), make)

    def field(self, box: SimBox, vario: Variogram) -> GaussianField:
        key = (box.offset, box.shape, vario)
        f = self._fields.get(key, lambda: GaussianField(box, vario))
        f.key = key
        items = self._fields.items  # a field holds ~14 bytes per padded cell: bound the total
        while len(items) > 1 and sum(int(np.prod(v.padded)) for v in items.values()) > FIELD_CACHE_CELLS:
            items.popitem(last=False)
        return f

    def group_field(self, box: SimBox, g: "Group") -> GaussianField:
        """The Gaussian field a group is simulated with: the entered variogram, or for a
        co-simulation in the default 'property' meaning the residual whose covariance makes the
        property follow the entered variogram (:class:`~.gaussian.ResidualField`). When that
        residual had to be projected heavily (more than MAX_PROJECTION of its variance added by
        clipping) the entered variogram is used for the residual instead (see cosim_mode)."""
        if g.y2 is None or g.variogram_of == "residual":
            return self.field(box, g.vario)
        rf = self.residual_field(box, g)
        return self.field(box, g.vario) if rf.spectrum_clipped > MAX_PROJECTION else rf

    def residual_field(self, box: SimBox, g: "Group") -> ResidualField:
        key = (box.offset, box.shape, g.vario, round(g.rho, 12), zlib.crc32(g.y2.tobytes()), zlib.crc32(g.mask.tobytes()))
        f = self._fields.get(key, lambda: ResidualField(box, g.vario, g.y2, g.mask, g.rho))
        f.key = key
        items = self._fields.items
        while len(items) > 1 and sum(int(np.prod(v.padded)) for v in items.values()) > FIELD_CACHE_CELLS:
            items.popitem(last=False)
        return f

    def kriger(self, fld: GaussianField, idx: np.ndarray) -> Kriger:
        idx = np.ascontiguousarray(idx, dtype=np.int32)
        return self._krigers.get((fld.key, idx.tobytes()), lambda: Kriger(fld, idx))

    def unconditional(self, fld: GaussianField, seed: tuple) -> np.ndarray:
        wf = self._noise.get((fld.padded, fld.shape, seed), lambda: fld.white_noise_fft(seed))
        return fld.unconditional(wf)


# ------------------------------------------------------------------ preparation
def resolve_property(model, name: str, realization: int):
    """A grid property by name, or member ``realization`` of a realisation set of that name."""
    if name in model.props:
        return model.props[name]
    member = f"{name}_r{realization + 1:03d}"
    if member in model.props:
        return model.props[member]
    stored = sum(1 for q in model.props.values() if q.meta.get("set") == name and q.meta.get("role") == "realization")
    if stored:
        raise ModelingError(
            f"Realisation set {name!r} has {stored} stored member(s); realisation {realization + 1} needs it "
            f"to be made with keep >= {realization + 1}."
        )
    raise ModelingError(f"The grid has no property (or stored realisation set) named {name!r}.")


def _exhaustive_scores(values: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Normal scores of a grid property over ``mask`` (rank transform, ties broken at
    random with a fixed stream); 0 where the property is undefined. Returns the count of
    undefined cells as well."""
    out = np.zeros(values.shape, dtype=np.float32)
    ok = mask & np.isfinite(values)
    v = values[ok]
    if v.size:
        order = np.lexsort((np.random.default_rng(12345).random(v.size), v))
        scores = np.empty(v.size, dtype=np.float32)
        scores[order] = ndtri((np.arange(v.size) + 0.5) / v.size)
        out[ok] = scores
    return out, int((mask & ~np.isfinite(values)).sum())


def _weights(box: SimBox, scaled: Scaled, cell: float | None) -> tuple[np.ndarray, float]:
    c = scaled.cells
    cell = cell or default_decluster_cell(box, max(int(c["WELL"].nunique()), 1))
    return decluster_weights(c["bi"].to_numpy(), c["bj"].to_numpy(), c["bk"].to_numpy(), cell / box.dx, cell / box.dy, 1.0), cell


def prepare(session: Session, p: Params, realization: int = 0) -> Prepared:
    """Blocked data, weights and fitted transforms (or facies proportions) of ``p``; cached."""
    model = session.model
    facies_prop = resolve_property(model, p.per_facies, realization) if p.per_facies else None
    sec_names = {p.secondary.property} if p.secondary else set()
    sec_names |= {o["secondary"]["property"] for o in p.overrides.values() if (o.get("secondary") or {}).get("property")}
    sec_props = {n: resolve_property(model, n, realization) for n in sorted(sec_names)}
    key = (
        p.data_key(), p.transform, p.secondary, p.per_facies, json.dumps(p.overrides, sort_keys=True), p.variogram,
        p.facies, tuple(sorted(p.facies_variograms.items())),
        session.version(facies_prop) if facies_prop else None, tuple(session.version(v) for v in sec_props.values()),
    )
    return session._prepared.get(key, lambda: _prepare(session, p, facies_prop, sec_props))


def _prepare(session: Session, p: Params, facies_prop, sec_props: dict) -> Prepared:
    box = session.box(p.k0, p.k1, p.zone)
    scaled, location = session.scaled(p)
    cells = scaled.cells
    if cells.empty:
        raise ModelingError(
            f"No blocked {p.label} data in {p.interval}: no log samples passing the filter fall in active "
            "cells of this interval" + (" with a matching zone log (see scaleUp.zoneMatch)." if p.scale_up.zone_match else ".")
        )
    weights, cell = _weights(box, scaled, p.transform.decluster_cell)
    notes: list[str] = []
    if p.kind == "facies":
        return Prepared(box, scaled, weights, cell, location, [], _prepare_facies(session, p, box, scaled, weights), notes)

    sl = tuple(slice(o, o + n) for o, n in zip(box.offset, box.shape))
    bi, bj, bk = (cells[c].to_numpy() for c in ("bi", "bj", "bk"))
    values = cells["VALUE"].to_numpy(dtype=float)
    raw = scaled.samples
    raw_key = (raw["bi"].to_numpy() * box.shape[1] + raw["bj"].to_numpy()) * box.shape[2] + raw["bk"].to_numpy()
    cell_key = (bi * box.shape[1] + bj) * box.shape[2] + bk
    order = np.argsort(cell_key)
    raw_cell = order[np.searchsorted(cell_key[order], raw_key)]  # blocked cell of every raw sample
    well_of_cell = cells["WELL"].to_numpy()
    meta = session.project.curves.get(p.curve) if p.curve else None
    bounds = physical_bounds("netflag" if p.net_cutoffs else (meta.family if meta else None), values)

    def group(code, mask, sel) -> Group:
        o = p.overrides.get(code, {}) if code is not None else {}
        tspec = TransformSpec.from_dict(o["transform"]) if o.get("transform") else p.transform
        vario = Variogram.from_dict(o["variogram"]) if o.get("variogram") else p.variogram
        g_notes: list[str] = []
        use = sel
        if code is not None and sel.sum() < MIN_GROUP_DATA:
            use = np.ones(len(cells), dtype=bool)
            g_notes.append(
                f"facies {code}: only {int(sel.sum())} blocked cells - simulated unconditionally from the "
                "distribution of all blocked cells"
            )
        in_use = use[raw_cell]
        # Raw samples carry their filter weight W and the row of their blocked cell; the 'logs'
        # target normalises W inside each cell so that every cell keeps exactly its
        # declustering weight (a lateral cell holding 170 samples counts as one cell).
        cell_row = np.cumsum(use) - 1
        raw_d = {
            "bi": raw["bi"].to_numpy()[in_use], "bj": raw["bj"].to_numpy()[in_use], "bk": raw["bk"].to_numpy()[in_use],
            "value": raw["VALUE"].to_numpy()[in_use], "W": raw["W"].to_numpy(dtype=float)[in_use],
            "cell": cell_row[raw_cell[in_use]], "well": raw["WELL"].to_numpy()[in_use],
        }
        tr = Transform(tspec, box, bi[use], bj[use], bk[use], values[use], weights[use], raw_d,
                       wells=well_of_cell[use], well_names=scaled.wells, bounds=bounds)
        if use is sel:
            ok = tr.valid
            idx = np.column_stack([bi[use][ok], bj[use][ok], bk[use][ok]])
            y, data = tr.y[ok], tr.unwork(tr.working(values[use][ok]))
        else:
            idx, y, data = np.zeros((0, 3), dtype=np.int64), np.zeros(0), np.zeros(0)
        g = Group(code, mask, tr, idx, y, data, vario, notes=g_notes)
        sec = o.get("secondary") if o.get("secondary") else (
            {"property": p.secondary.property, "correlation": p.secondary.correlation,
             "variogramOf": p.secondary.variogram_of} if p.secondary else None
        )
        if sec and sec.get("property"):
            prop = sec_props.get(sec["property"]) or resolve_property(session.model, sec["property"], 0)
            if prop.discrete:
                raise ModelingError(f"The secondary variable {prop.name} must be a continuous property.")
            g.rho = float(np.clip(float(sec.get("correlation", 0.0)), -0.999, 0.999))
            g.variogram_of = str(sec.get("variogramOf") or "property")
            g.y2, n_undefined = _exhaustive_scores(prop.values[sl], mask)
            if n_undefined:
                g_notes.append(f"{prop.name} is undefined in {n_undefined} cells: treated as its median there")
            y2d = g.y2[idx[:, 0], idx[:, 1], idx[:, 2]] if len(idx) else np.zeros(0)
            r = float(np.corrcoef(y, y2d)[0, 1]) if len(idx) > 2 and y.std() > 0 and y2d.std() > 0 else None
            resid = (y - g.rho * y2d) / np.sqrt(1 - g.rho**2) if len(idx) else np.zeros(0)
            g.secondary_info = {
                "property": prop.name, "correlation": g.rho, "dataCorrelation": r, "n": int(len(idx)),
                "residualStd": float(resid.std()) if len(idx) > 1 else None, "variogramOf": g.variogram_of,
            }
        return g

    if facies_prop is None:
        groups = [group(None, box.active.copy(), np.ones(len(cells), dtype=bool))]
    else:
        if not facies_prop.discrete:
            raise ModelingError(f"{facies_prop.name} is not a discrete (facies) property.")
        fac = facies_prop.values[sl]
        at_cells = fac[bi, bj, bk]
        present = np.unique(fac[box.active & np.isfinite(fac)]).astype(int)
        if present.size == 0:
            raise ModelingError(f"Facies property {facies_prop.name} has no values in {p.interval}.")
        # With a bias (facies) log, a well cell whose blocked facies differs from the facies
        # property holds rock of another population: it is left out of this facies' data
        # rather than allowed to distort its distribution.
        bias = cells["BIAS"].to_numpy()
        foreign = np.isfinite(bias) & np.isfinite(at_cells) & (bias != at_cells)
        groups = [group(int(c), box.active & (fac == c), (at_cells == c) & ~foreign) for c in present]
        n_undefined = int((box.active & ~np.isfinite(fac)).sum())
        if n_undefined:
            notes.append(f"{facies_prop.name} is undefined in {n_undefined} active cells: left undefined")
        if np.isfinite(bias).any():
            n_bias = int(np.isfinite(bias).sum())
            notes.append(
                f"blocked facies log agrees with {facies_prop.name} in {n_bias - int(foreign.sum())} of {n_bias} "
                f"well cells" + (f"; the {int(foreign.sum())} that disagree are not used" if foreign.any() else "")
            )
    for g in groups:
        notes.extend(g.notes)
    return Prepared(box, scaled, weights, cell, location, groups, None, notes)


def _prepare_facies(session: Session, p: Params, box: SimBox, scaled: Scaled, weights: np.ndarray) -> FaciesPrep:
    cells = scaled.cells
    code = cells["VALUE"].to_numpy().astype(int)
    present, counts = np.unique(code, return_counts=True)
    spec = p.facies
    meta = session.project.curves.get(p.curve)
    names = {int(c): (meta.codes.get(int(c)) if meta else None) or str(c) for c in present}
    background = None
    if spec.order is not None:
        order = list(spec.order)
        missing = [int(c) for c in present if c not in order]
        if missing:
            raise ModelingError(f"truncation.order lacks facies code(s) {missing} present in the blocked data.")
        if spec.background is not None and spec.rule == "hierarchical" and order[-1] != spec.background:
            raise ModelingError("truncation.order must end with truncation.background (the background is the last facies).")
        if spec.rule == "hierarchical":
            # an order that ends with the facies the default rule picks (as modeling_defaults
            # proposes) is reported with that rule
            wsum = {int(c): float(weights[code == c].sum()) for c in present}
            bg, rule = fc.background_facies([int(c) for c in present], names, wsum, spec.background)
            background = {"code": int(order[-1]), "rule": rule if bg == order[-1] else "order"}
    elif spec.rule == "ordered":
        order = [int(c) for c in present]
    else:  # the background by the documented rule, the other facies rarest first
        wsum = {int(c): float(weights[code == c].sum()) for c in present}
        bg, rule = fc.background_facies([int(c) for c in present], names, wsum, spec.background)
        rest = sorted((int(c) for c in present if int(c) != bg), key=lambda c: wsum[c])
        order = rest + [bg]
        background = {"code": bg, "rule": rule}
    if len(order) < 2:
        raise ModelingError("Facies simulation needs at least two facies codes in the blocked data.")
    lut = {c: i for i, c in enumerate(order)}
    index = np.array([lut[c] for c in code], dtype=np.int64)
    bk = cells["bk"].to_numpy()
    prop = fc.proportion_curves(bk, index, weights, len(order), box.shape[2], spec, order)
    n_f = fc.n_fields(len(order), spec.rule)
    variograms = [p.variogram] if spec.rule == "ordered" else [p.facies_variograms.get(c, p.variogram) for c in order[:n_f]]
    for c, v in zip(order, variograms):
        fc.check_facies_variogram(v, "The facies variogram" if spec.rule == "ordered" else f"The variogram of facies {c}")
    names = {int(c): (meta.codes.get(int(c)) if meta else None) or str(c) for c in order}
    idx = np.column_stack([cells["bi"].to_numpy(), cells["bj"].to_numpy(), bk])
    if background is not None:
        background["name"] = names[background["code"]]
    return FaciesPrep(order, names, index, idx, weights, prop, fc.thresholds(prop, spec.rule), variograms, background)


# ------------------------------------------------------------------- simulation
def _stream(p: Params, realization: int, member: int) -> tuple:
    """Random stream of one Gaussian field: (user seed, realisation, what is modelled,
    interval, facies / field number).

    The variable's name is part of the stream on purpose. Two properties modelled with the
    same seed and variogram would otherwise receive the very same random field and come out
    spuriously correlated - e.g. the residual of a permeability co-simulation would repeat
    the porosity it is supposed to be independent of.
    """
    return (p.seed, realization, zlib.crc32(f"{p.kind}:{p.label}".encode()), p.k0, member)


def _normal_field(session: Session, p: Params, box: SimBox, g: Group, realization: int, slot: int) -> tuple[np.ndarray, GaussianField, Kriger | None]:
    """Gaussian field of one group in normal-score space, by the chosen algorithm."""
    fld = session.group_field(box, g)
    kr = session.kriger(fld, g.idx) if p.algorithm in ("grfs", "kriging") else None
    seed = _stream(p, realization, g.code if g.code is not None else slot)
    target = g.y
    if g.y2 is not None and len(g.idx):
        y2d = g.y2[g.idx[:, 0], g.idx[:, 1], g.idx[:, 2]]
        target = (g.y - g.rho * y2d) / np.sqrt(1.0 - g.rho**2)
    if p.algorithm == "grfs":
        z = kr.condition(session.unconditional(fld, seed), target)
    elif p.algorithm == "kriging":
        z = kr.estimate(target, ordinary=p.kriging_type == "ordinary").astype(np.float32)
    elif p.algorithm == "sgs":
        cov = LatticeCorrelation(fld) if isinstance(fld, ResidualField) else g.vario
        z = sgs.simulate(box, cov, g.idx, target, seed, max_neighbours=p.sgs_neighbours)
    else:
        z, _ = moving_average(box, g.vario, g.idx, target, p.ma_power, p.ma_radius, fallback=0.0)
        z = z.astype(np.float32)
    if g.y2 is not None:
        z = (g.rho * g.y2 + np.sqrt(1.0 - g.rho**2) * z).astype(np.float32)
    return z, fld, kr


def variance_method(p: Params, kr: Kriger, g: Group) -> str:
    """'exact' or 'monteCarlo' for the kriging variance of group ``g``: the requested mode, or
    for 'auto' exact when n_data^2 x (cells the group fills in the whole zone) is affordable."""
    if p.kriging_variance != "auto":
        return p.kriging_variance
    return "exact" if kr.variance_cost(int(g.mask.sum())) <= EXACT_VARIANCE_BUDGET else "monteCarlo"


def variance_info(mode: str | None) -> dict | None:
    """How the kriging standard deviation was obtained (``VarianceInfo`` in types.modeling.ts)."""
    if mode is None:
        return None
    if mode == "exact":
        return {"method": "exact", "nSimulations": None, "relativeStdError": 0.0,
                "label": "exact kriging standard deviation"}
    rse = float(np.sqrt(1.0 / (2.0 * MONTE_CARLO_SIMS)))
    return {"method": "monteCarlo", "nSimulations": MONTE_CARLO_SIMS, "relativeStdError": rse,
            "label": f"Monte-Carlo estimate from {MONTE_CARLO_SIMS} simulated kriging errors, "
                     f"+-{100 * rse:.0f} % (one standard error) per cell"}


def _region_shape(box: SimBox, sl: tuple) -> tuple:
    return tuple(len(range(*s.indices(n))) for s, n in zip(sl, box.shape))


def _in_region(idx: np.ndarray, sl: tuple, box: SimBox) -> tuple[np.ndarray, np.ndarray]:
    """Rows of ``idx`` inside the region and their indices relative to it."""
    starts = np.array([s.indices(n)[0] for s, n in zip(sl, box.shape)])
    stops = np.array([s.indices(n)[1] for s, n in zip(sl, box.shape)])
    inside = ((idx >= starts) & (idx < stops)).all(axis=1) if len(idx) else np.zeros(0, dtype=bool)
    return inside, idx[inside] - starts


def simulate(session: Session, prep: Prepared, p: Params, realization: int = 0, sl: tuple = FULL, variance: bool = True) -> Sim:
    """One realisation (or estimate) of ``p``; the property is returned for the box region ``sl``."""
    if p.kind == "facies":
        return _simulate_facies(session, prep, p, realization, sl)
    box = prep.box
    t0 = time.perf_counter()
    shape = _region_shape(box, sl)
    values = np.full(shape, np.nan, dtype=np.float32)
    y_all = np.full(box.shape, np.nan, dtype=np.float32)
    kstd = None
    want_var = variance and p.algorithm == "kriging" and p.kriging_variance != "none"
    if want_var:
        kstd = np.full(shape, np.nan, dtype=np.float32)
    info: dict = {"fields": [], "varianceMethod": None, "variance": None}
    sim_at, data_at = [], []
    fields_kept: list[np.ndarray] = []
    for slot, g in enumerate(prep.groups):
        z, fld, kr = _normal_field(session, p, box, g, realization, slot)
        y_all[g.mask] = z[g.mask]
        if len(prep.groups) > 1 and sl == FULL:
            fields_kept.append(z)
        m = g.mask[sl]
        values[m] = g.transform.backward(z[sl], sl)[m]
        info["fields"].append({"facies": g.code, **fld.info(), "nData": int(len(g.idx)), "jitter": kr.jitter if kr else None})
        if len(g.idx):
            sim_at.append(g.transform.backward_at(z[g.idx[:, 0], g.idx[:, 1], g.idx[:, 2]], g.idx[:, 0], g.idx[:, 1], g.idx[:, 2]))
            data_at.append(g.data)
        if want_var:
            targets = np.argwhere(m)
            starts = np.array([s.indices(n)[0] for s, n in zip(sl, box.shape)])
            # The method depends on the zone and its data only - never on the size of the
            # region requested - so that a preview slice is exactly the slice of the run.
            mode = variance_method(p, kr, g)
            if mode == "exact":
                var = kr.variance(targets + starts, ordinary=p.kriging_type == "ordinary")
            else:
                var = kr.variance_monte_carlo(MONTE_CARLO_SIMS, _stream(p, 0, slot), ordinary=p.kriging_type == "ordinary")[sl][m]
            if g.y2 is not None:
                var = (1.0 - g.rho**2) * var
            kstd[m] = np.sqrt(var)
            info["varianceMethod"] = mode
            info["variance"] = variance_info(mode)
    for g in prep.groups:  # the well cells carry the blocked values exactly
        inside, rel = _in_region(g.idx, sl, box)
        if inside.any():
            values[rel[:, 0], rel[:, 1], rel[:, 2]] = g.data[inside]
            if kstd is not None:
                kstd[rel[:, 0], rel[:, 1], rel[:, 2]] = 0.0
    cond = qcm.conditioning(np.concatenate(sim_at) if sim_at else np.zeros(0), np.concatenate(data_at) if data_at else np.zeros(0))
    info["simulateMs"] = round((time.perf_counter() - t0) * 1000, 1)
    return Sim(values, y_all, fields_kept, kstd, cond, info)


def _facies_fields(session: Session, prep: Prepared, p: Params, realization: int) -> tuple[list[np.ndarray], list[dict]]:
    f, box = prep.facies, prep.box
    fields, infos = [], []
    bk = f.idx[:, 2]
    levels = []
    for level, vario in enumerate(f.variograms):
        lo, hi, use = fc.data_bounds(f.index, bk, f.t, p.facies.rule, level)
        fld = session.field(box, vario)
        kr = session.kriger(fld, f.idx[use])
        seed = _stream(p, realization, 1000 + level)
        key = (fld.key, level, seed, f.idx[use].tobytes(), lo[use].tobytes(), hi[use].tobytes(), p.facies.sweeps)

        def draw(kr=kr, lo=lo[use], hi=hi[use], seed=seed) -> tuple[np.ndarray, dict | None]:
            """Gaussian values of the well cells: N(0, C_dd) truncated to their facies intervals."""
            if not kr.n:
                return np.zeros(0), None
            rng = np.random.default_rng([s % 2**32 for s in seed] + [3])
            diag: dict = {}
            return fc.sample_truncated(kr.L, lo, hi, rng, p.facies.sweeps, diag), diag

        levels.append((vario, fld, kr, seed, key, draw))
    # Every level has its own random stream: with the compiled sweeps (which release the GIL) the
    # levels not remembered yet are drawn at the same time; the numbers are those drawn one by one.
    todo = [(key, draw) for (_, _, _, _, key, draw) in levels if key not in session._truncated.items]
    ready = {}
    if len(todo) > 1 and kernels.get("gibbs_sweeps") is not None:
        ready = dict(zip([k for k, _ in todo], kernels.run_parallel([d for _, d in todo])))
    for level, (vario, fld, kr, seed, key, draw) in enumerate(levels):
        yd, gibbs = session._truncated.get(key, (lambda key=key, draw=draw: ready.pop(key) if key in ready else draw()))
        fields.append(kr.condition(session.unconditional(fld, seed), yd))
        infos.append({"facies": f.codes[level] if p.facies.rule == "hierarchical" else None, **fld.info(), "nData": int(kr.n),
                      "jitter": kr.jitter, "gibbs": gibbs})
    return fields, infos


def _simulate_facies(session: Session, prep: Prepared, p: Params, realization: int, sl: tuple) -> Sim:
    f, box = prep.facies, prep.box
    t0 = time.perf_counter()
    fields, infos = _facies_fields(session, prep, p, realization)
    index = fc.truncate([z[sl] for z in fields], f.t[sl[2]], p.facies.rule)
    inside, rel = _in_region(f.idx, sl, box)
    simulated = index[rel[:, 0], rel[:, 1], rel[:, 2]]
    n_miss = int((simulated != f.index[inside]).sum())
    index[rel[:, 0], rel[:, 1], rel[:, 2]] = f.index[inside]
    values = np.where(box.active[sl], np.asarray(f.codes, dtype=np.float32)[index], np.nan).astype(np.float32)
    cond = {"n": int(inside.sum()), "nMismatchBeforeOverwrite": n_miss, "maxAbsError": None, "rmsError": None}
    stuck = [i for i in infos if i.get("gibbs") and not i["gibbs"]["converged"]]
    if stuck:
        info_note = (f"Gibbs sampler of the well-cell Gaussian values not converged after {stuck[0]['gibbs']['sweepsRun']} sweeps "
                     f"(R-hat {max(i['gibbs']['rhatMax'] for i in stuck):.1f} > {fc.RHAT_LIMIT}): the facies at the wells are "
                     "honoured, but the bodies near them may be shaped wrongly. Raise truncation.sweeps or add a nugget.")
    info = {"fields": infos, "varianceMethod": None, "simulateMs": round((time.perf_counter() - t0) * 1000, 1),
            "notes": [info_note] if stuck else []}
    return Sim(values, None, fields, None, cond, info)


# --------------------------------------------------------------------------- QC
def _code_index(values: np.ndarray, codes: list[int]) -> np.ndarray:
    """Position in ``codes`` of every facies value (-1 where undefined or not listed)."""
    order = np.argsort(codes)
    sorted_codes = np.asarray(codes, dtype=float)[order]
    v = np.where(np.isfinite(values), values, sorted_codes[0] - 1)
    pos = np.clip(np.searchsorted(sorted_codes, v), 0, len(codes) - 1)
    return np.where(sorted_codes[pos] == v, order[pos], -1)


def _blocked_summary(prep: Prepared, p: Params) -> dict:
    s, c = prep.scaled, prep.scaled.cells
    per_well = c.groupby("WELL").agg(n=("VALUE", "size"), layers=("bk", "nunique"))
    wells = [
        {"well": s.wells[int(w)], "nCells": int(r.n), "nLayers": int(r.layers),
         "cellsPerLayer": float(r.n / max(r.layers, 1)),
         "declusteredShare": float(prep.weights[c["WELL"].to_numpy() == w].sum() / max(len(c), 1))}
        for w, r in per_well.iterrows()
    ]
    return {
        "interval": p.interval,
        "scaleUp": p.scale_up.to_dict(),
        "location": prep.location,
        "counts": s.counts,
        "declusterCell": prep.decluster_cell,
        "wells": wells,
    }


def data_analysis(session: Session, p: Params) -> dict:
    """Everything about the input of a model before anything is simulated."""
    prep = prepare(session, p)
    box, c = prep.box, prep.scaled.cells
    out = {
        "kind": p.kind, "curve": p.curve, "interval": p.interval, "simbox": box.info(),
        "blocked": _blocked_summary(prep, p), "notes": list(prep.notes),
        "cells": {
            "i": c["I"].to_numpy() + 1, "j": c["J"].to_numpy() + 1, "k": c["K"].to_numpy() + 1,
            "value": c["VALUE"].to_numpy(), "well": c["WELL"].to_numpy(), "weight": prep.weights,
            "nSamples": c["N"].to_numpy(), "coverage": c["COVERAGE"].to_numpy(),
        },
        "wells": prep.scaled.wells,
    }
    if p.kind == "facies":
        f = prep.facies
        glob = np.bincount(f.index, minlength=len(f.codes)) / len(f.index)
        decl = np.bincount(f.index, f.weights, len(f.codes)) / f.weights.sum()
        out["facies"] = {
            "codes": [{"code": cd, "name": f.names[cd]} for cd in f.codes],
            "rule": p.facies.rule,
            "background": f.background,
            "blockedFraction": glob, "declusteredFraction": decl,
            "k": np.arange(box.shape[2]) + box.offset[2] + 1,
            "proportions": f.p,
            "nBlockedPerLayer": np.bincount(f.idx[:, 2], minlength=box.shape[2]),
        }
        out["groups"] = []
        return out
    groups = []
    for g in prep.groups:
        well = c["WELL"].to_numpy()
        key = (c["bi"].to_numpy() * box.shape[1] + c["bj"].to_numpy()) * box.shape[2] + c["bk"].to_numpy()
        gkey = (g.idx[:, 0] * box.shape[1] + g.idx[:, 1]) * box.shape[2] + g.idx[:, 2]
        gwell = well[np.searchsorted(key, gkey)] if len(gkey) else np.zeros(0, dtype=int)  # cells are sorted by key
        groups.append({
            "facies": g.code,
            "nCells": int(g.mask.sum()),
            "nData": int(len(g.idx)),
            "transform": g.transform.describe(),
            "variogram": g.vario.to_dict(),
            "secondary": {**g.secondary_info, "variogram": secondary_variogram(session, box, g)} if g.secondary_info else None,
            "variograms": {
                "model": qcm.model_curves(g.vario, box),
                "data": qcm.data_variograms(g.idx, g.y, gwell, box, g.vario),
            },
        })
    out["groups"] = groups
    return out


def _expected_model(session: Session, box: SimBox, g: Group):
    """``expected(axis, lags)`` - the variogram of the normal scores the group's field is
    expected to follow along a box axis - for a co-simulated group; None otherwise (the
    entered model is then the expectation)."""
    if g.y2 is None:
        return None
    fld = session.group_field(box, g)
    if isinstance(fld, ResidualField):
        return fld.expected_gamma
    # 'residual' meaning: rho^2 gamma_2 (experimental) + (1 - rho^2) gamma_entered
    lm = box.lag_matrix()
    r2 = g.rho**2

    def expected(ax: int, lags: np.ndarray) -> np.ndarray:
        g2, _ = lattice_variogram(g.y2, g.mask, ax, int(lags.max()) if len(lags) else 0)
        g2 = g2[: len(lags)] / max(float(np.mean(g.y2[g.mask] ** 2)), 1e-12)
        return r2 * g2 + (1 - r2) * g.vario.gamma(lags[:, None] * lm[:, ax][None, :])

    return expected


def secondary_variogram(session: Session, box: SimBox, g: Group) -> dict | None:
    """What a co-simulation does to the variogram (``SecondaryVariogram`` in types.modeling.ts):
    along the simbox I, J, K axes the entered model, the secondary's experimental variogram
    and the variogram the property is expected to have, plus whether the requested
    combination was admissible."""
    if g.y2 is None:
        return None
    fld = session.group_field(box, g)
    expected = _expected_model(session, box, g)
    lm = box.lag_matrix()
    steps = (box.dx, box.dy, box.dz)
    axes = {}
    for ax, name in enumerate("ijk"):
        n = box.shape[ax]
        cells = g.vario.axis_ranges(box)[name] / steps[ax]
        max_lag = max(min(n - 1, int(max(2.0 * cells, 8))), 0)
        lags = np.arange(1, max_lag + 1)
        g2, _ = lattice_variogram(g.y2, g.mask, ax, max_lag)
        g2 = g2 / max(float(np.mean(g.y2[g.mask] ** 2)), 1e-12)
        axes[name] = {
            "h": lags * steps[ax], "entered": g.vario.gamma(lags[:, None] * lm[:, ax][None, :]),
            "secondary": g2, "expected": expected(ax, lags) if len(lags) else np.zeros(0),
        }
    clipped = float(session.residual_field(box, g).spectrum_clipped) if g.variogram_of == "property" else 0.0
    used = ("residual" if g.variogram_of == "residual" else
            "projected" if isinstance(fld, ResidualField) else "enteredForResidual")
    dev = max((float(np.nanmax(np.abs(a["expected"] - a["entered"]))) for a in axes.values() if len(a["h"])), default=0.0)
    return {
        "variogramOf": g.variogram_of,
        # the entered variogram counts as reached when the variogram obtained stays within
        # ADMISSIBLE_DEVIATION of it along the box axes (the experimental C_2 of one finite field
        # always leaves a few per cent of negative spectrum, even when C_1 = C_2)
        "admissible": bool(dev <= ADMISSIBLE_DEVIATION) if g.variogram_of == "property" else None,
        "spectrumClipped": clipped,
        "residualCovariance": used,
        "maxDeviation": dev,
        "axes": axes,
    }


def _cosim_note(g: Group, info: dict) -> str | None:
    if info is None:
        return None
    if g.variogram_of == "residual":
        return (f"secondary {g.secondary_info['property']}: the entered variogram is the RESIDUAL's; the property's "
                f"variogram is rho^2 x the secondary's + (1 - rho^2) x the entered one (up to {info['maxDeviation']:.2f} "
                "from the entered model along the box axes; see the expected curve)")
    if not info["admissible"]:
        return (f"secondary {g.secondary_info['property']}: the entered variogram cannot be reached with correlation "
                f"{g.rho:.2f}: the property's variogram must stay above rho^2 x the secondary's, and the residual "
                f"(gamma_entered - rho^2 gamma_secondary) / (1 - rho^2) must be a valid variogram. "
                + ("The closest admissible residual was used" if info["residualCovariance"] == "projected" else
                   "It is far from admissible, so the entered variogram was used for the residual instead")
                + f"; the variogram obtained departs from the "
                f"entered one by up to {info['maxDeviation']:.2f} (expected curve in the QC). Lengthen the range or lower "
                "the correlation.")
    return None


def _qc(session: Session, prep: Prepared, p: Params, sim: Sim, elapsed: float) -> dict:
    box, c = prep.box, prep.scaled.cells
    raw = prep.scaled.samples
    out = {
        "kind": p.kind, "interval": p.interval, "algorithm": p.algorithm, "seed": p.seed,
        "simbox": box.info(), "blocked": _blocked_summary(prep, p), "conditioning": sim.conditioning,
        "fields": sim.info["fields"], "notes": list(prep.notes) + list(sim.info.get("notes", [])), "ms": round(elapsed * 1000, 1),
    }
    if p.kind == "facies":
        f = prep.facies
        index = _code_index(sim.values, f.codes)
        glob, per_layer = qcm.proportions(index, box.active, len(f.codes))
        n_layer = box.active.reshape(-1, box.shape[2]).sum(axis=0)
        out["facies"] = {
            "codes": [{"code": cd, "name": f.names[cd]} for cd in f.codes],
            "rule": p.facies.rule,
            "background": f.background,
            "resultFraction": glob,
            "targetFraction": (f.p * n_layer[:, None]).sum(axis=0) / max(n_layer.sum(), 1),
            "blockedFraction": np.bincount(f.index, minlength=len(f.codes)) / len(f.index),
            "declusteredFraction": np.bincount(f.index, f.weights, len(f.codes)) / f.weights.sum(),
            "k": np.arange(box.shape[2]) + box.offset[2] + 1,
            "resultProportions": per_layer, "targetProportions": f.p,
        }
        return out
    log = prep.groups[0].transform.spec.use_log
    mask = np.isfinite(sim.values)
    out["distribution"] = qcm.distribution(
        sim.values[mask].astype(float), c["VALUE"].to_numpy(dtype=float), raw["VALUE"].to_numpy(dtype=float),
        raw["W"].to_numpy(dtype=float), log,
    )
    out["verticalTrend"] = qcm.vertical_profile(
        sim.values, mask, c["bk"].to_numpy(), c["VALUE"].to_numpy(dtype=float), prep.weights, box
    )
    if p.algorithm in ("grfs", "sgs"):
        ymask = np.isfinite(sim.y)
        yv = sim.y[ymask]
        out["normalScores"] = {"mean": float(yv.mean()), "std": float(yv.std()), "n": int(yv.size)}
        single = prep.groups[0] if len(prep.groups) == 1 else None
        out["variograms"] = {
            "result": qcm.result_variograms(sim.y, ymask, box, single.vario if single else None,
                                            _expected_model(session, box, single) if single else None),
            "model": qcm.model_curves(prep.groups[0].vario, box),
            # per facies: each group's own field (simulated over the whole box) against its own model
            "groups": [
                {"facies": g.code, "result": qcm.result_variograms(z, box.active if g.y2 is None else g.mask, box, g.vario, _expected_model(session, box, g))}
                for g, z in zip(prep.groups, sim.fields)
            ] if len(prep.groups) > 1 else [],
        }
    else:
        out["normalScores"], out["variograms"] = None, None
    out["transforms"] = [{"facies": g.code, **g.transform.describe()} for g in prep.groups]
    out["secondary"] = [{**g.secondary_info, "variogram": secondary_variogram(session, box, g)}
                        for g in prep.groups if g.secondary_info]
    for g, s in zip([g for g in prep.groups if g.secondary_info], out["secondary"]):
        note = _cosim_note(g, s["variogram"])
        if note:
            out["notes"].append(note)
    if out["secondary"] and sim.y is not None:
        sec = np.concatenate([g.y2[g.mask] for g in prep.groups if g.y2 is not None])
        prim = np.concatenate([sim.y[g.mask] for g in prep.groups if g.y2 is not None])
        ok = np.isfinite(prim)
        out["secondaryResult"] = {
            "normalScoreCorrelation": float(np.corrcoef(prim[ok], sec[ok])[0, 1]) if ok.sum() > 2 else None,
            "normalScoreStd": float(prim[ok].std()) if ok.any() else None,
        }
    out["varianceMethod"] = sim.info.get("varianceMethod")
    out["variance"] = sim.info.get("variance")
    return out


# ------------------------------------------------------------------- properties
def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _base_array(model, name: str, discrete: bool) -> np.ndarray:
    existing = model.props.get(name)
    if existing is None:
        return np.full(model.dims, np.nan, dtype=np.float32)
    if existing.origin != "computed" or existing.meta.get("source") != "modeling":
        raise ModelingError(f"{name!r} is not a modelling result and will not be overwritten; choose another name.")
    if existing.discrete != discrete:
        raise ModelingError(f"{name!r} exists as a {'discrete' if existing.discrete else 'continuous'} property; choose another name.")
    return existing.values.copy()


def write_property(session: Session, p: Params, name: str, box_values: np.ndarray, prep: Prepared, *, role: str = "property",
                   set_name: str | None = None, realization: int | None = None, extra: dict | None = None,
                   discrete: bool | None = None, link_curve: bool = True, label: str | None = None):
    """Write the interval's values into grid property ``name`` (other intervals are kept)."""
    model, box = session.model, prep.box
    name = str(name).strip()
    if not name:
        raise ModelingError("The property needs a name.")
    discrete = (p.kind == "facies") if discrete is None else discrete
    arr = _base_array(model, name, discrete)
    sl = tuple(slice(o, o + n) for o, n in zip(box.offset, box.shape))
    region = arr[sl]
    region[box.active] = box_values[box.active]
    old = model.props[name].meta if name in model.props else {}
    intervals = dict(old.get("intervals") or {})
    intervals[p.interval] = {
        "kRange": [p.k0 + 1, p.k1], "algorithm": p.algorithm, "seed": p.seed, "created": _now(),
        "params": p.raw, **(extra or {}),
    }
    meta = {
        "source": "modeling", "kind": "facies" if discrete else "continuous", "role": role, "set": set_name, "realization": realization, "curve": p.curve, "intervals": intervals,
        "label": label, "summary": role in SUMMARY_LABELS or role == "probability",
    }
    codes = prep.facies.names if (discrete and prep.facies is not None) else None
    if discrete and name in model.props:
        codes = {**model.props[name].codes, **(codes or {})}
    curve = p.curve if (link_curve and role in ("property", "realization")) else None
    return model.add_property(name, arr, discrete=discrete, codes=codes, curve=curve, meta=meta, replace=True)


def run(session: Session, p: Params, name: str, realization: int = 0) -> dict:
    """Model the interval of ``p`` into grid property ``name``; returns QC."""
    t0 = time.perf_counter()
    prep = prepare(session, p, realization)
    sim = simulate(session, prep, p, realization)
    prop = write_property(session, p, name, sim.values, prep)
    extras = []
    if sim.kstd is not None:
        write_property(session, p, f"{name}_kstd", sim.kstd, prep, role="krigingStd", discrete=False, link_curve=False,
                       extra={"variance": sim.info.get("variance")})
        extras.append(f"{name}_kstd")
    result = _qc(session, prep, p, sim, time.perf_counter() - t0)
    result.update({"property": prop.name, "extraProperties": extras, "realization": realization})
    session.qc.setdefault(prop.name, {})[p.interval] = result
    return result


def realizations(session: Session, p: Params, name: str, n: int, keep: int = 0) -> dict:
    """``n`` realisations of ``p`` (seeds: same ``seed``, realisation index 0..n-1) summarised
    cell by cell. Continuous: mean, standard deviation, P10 / P50 / P90 (P10 is the LOW case:
    the value 10 % of the realisations fall below). Facies: probability of each facies and
    the most probable facies. The first ``keep`` realisations are stored as properties too.
    All members carry ``meta.set = name``."""
    if p.kind == "continuous" and p.algorithm not in ("grfs", "sgs"):
        raise ModelingError("Realisations need a simulation algorithm (grfs or sgs); kriging and moving average are deterministic.")
    if not 2 <= n <= MAX_REALIZATIONS:
        raise ModelingError(f"The number of realisations must be between 2 and {MAX_REALIZATIONS}.")
    keep = int(min(max(keep, 0), n))
    t0 = time.perf_counter()
    box = session.box(p.k0, p.k1, p.zone)
    act = box.active
    if 4.0 * n * box.n_active > MAX_REALIZATION_BYTES:
        most = int(MAX_REALIZATION_BYTES / (4.0 * box.n_active))
        raise ModelingError(f"{n} realisations of {box.n_active:,} cells do not fit in memory at once; use at most {most}.")
    stack = np.empty((n, int(act.sum())), dtype=np.float32)
    prep = None
    kept, per_real = [], []
    for r in range(n):
        prep = prepare(session, p, r)
        sim = simulate(session, prep, p, r, variance=False)
        stack[r] = sim.values[act]
        if p.kind == "continuous":
            v = stack[r][np.isfinite(stack[r])]
            per_real.append({"realization": r, "mean": float(v.mean()) if v.size else None, "std": float(v.std()) if v.size else None})
        if r < keep:
            member = f"{name}_r{r + 1:03d}"
            write_property(session, p, member, sim.values, prep, role="realization", set_name=name, realization=r)
            kept.append(member)
    # Members stored by an earlier, larger run of this set must not survive for this interval:
    # afterwards the set holds exactly what this call produced here.
    sl = tuple(slice(o, o + m) for o, m in zip(box.offset, box.shape))
    for old in [q for q in session.model.props.values() if q.meta.get("set") == name and q.meta.get("role") == "realization"]:
        if old.name in kept:
            continue
        intervals = {k: v for k, v in (old.meta.get("intervals") or {}).items() if k != p.interval}
        if not intervals:
            session.model.remove_property(old.name)
        else:
            old.values[sl][act] = np.nan
            old.meta["intervals"] = intervals

    labels: dict[str, str] = {}

    def put(suffix: str, flat: np.ndarray, role: str, discrete: bool = False) -> str:
        label = SUMMARY_LABELS[role]
        if role == "probability":
            code = int(suffix.split("_", 1)[1])
            label = f"Probability of {prep.facies.names.get(code, code)} - " + label.split(" - ", 1)[1]
        labels[suffix] = label
        full = np.full(box.shape, np.nan, dtype=np.float32)
        full[act] = flat
        pname = f"{name}_{suffix}"
        write_property(session, p, pname, full, prep, role=role, set_name=name, discrete=discrete, link_curve=False,
                       extra={"nRealizations": n}, label=label)
        return pname

    summaries = {}
    if p.kind == "facies":
        f = prep.facies
        probs = np.stack([(stack == c).mean(axis=0) for c in f.codes])
        for c, pr in zip(f.codes, probs):
            summaries[f"prob_{c}"] = put(f"prob_{c}", pr, "probability")
        summaries["mode"] = put("mode", np.asarray(f.codes, dtype=np.float32)[probs.argmax(axis=0)], "mode", discrete=True)
        stats = {"meanFraction": {str(c): float(pr.mean()) for c, pr in zip(f.codes, probs)}}
    else:
        defined = np.isfinite(stack).all(axis=0)  # a cell is summarised when every realisation has a value
        full = stack[:, defined]
        p10, p50, p90, mean, std = (np.full(stack.shape[1], np.nan, dtype=np.float32) for _ in range(5))
        p10[defined], p50[defined], p90[defined] = np.percentile(full, [10, 50, 90], axis=0)
        mean[defined], std[defined] = full.mean(axis=0), full.std(axis=0)
        for key, arr in (("mean", mean), ("std", std), ("p10", p10), ("p50", p50), ("p90", p90)):
            summaries[key] = put(key, arr, key)
        means = np.array([s["mean"] for s in per_real if s["mean"] is not None])
        stats = {
            "realizations": per_real,
            "meanOfMeans": float(means.mean()) if means.size else None,
            "stdOfMeans": float(means.std()) if means.size else None,
        }
    result = {
        "set": name, "kind": p.kind, "interval": p.interval, "n": n, "seed": p.seed,
        "summaries": summaries, "labels": labels, "realizations": kept, "stats": stats,
        "notes": list(prep.notes) + [
            "The summaries are cell-wise statistics of the realisations, not realisations: a P10 / P50 / P90 map is "
            "smoother than any realisation and must not be used as a low / base / high model for volumes or flow "
            "(use the realisations themselves, ranked by their volume). P10 = 10 % of the realisations lower "
            "(the low case), the opposite of the exceedance convention of reserves reporting."],
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    return result


def net_to_gross(session: Session, facies: str, net_codes: list[int], name: str) -> dict:
    """N/G from a facies property: 1 in cells of a net facies, 0 in the others."""
    model = session.model
    prop = resolve_property(model, facies, 0)
    if not prop.discrete:
        raise ModelingError(f"{facies} is not a discrete (facies) property.")
    net = np.isin(prop.values, np.asarray(net_codes, dtype=np.float32))
    values = np.where(np.isfinite(prop.values), net.astype(np.float32), np.nan)
    _base_array(model, name, False)
    meta = {"source": "modeling", "kind": "continuous", "role": "property", "set": None, "realization": None,
            "curve": None, "derivedFrom": {"facies": prop.name, "netCodes": [int(c) for c in net_codes]}, "intervals": {}}
    out = model.add_property(name, values, meta=meta, replace=True)
    defined = np.isfinite(values)
    return {"property": out.name, "netFraction": float(values[defined].mean()) if defined.any() else None,
            "nDefined": int(defined.sum()), "qc": _ntg_qc(session, prop, values, net_codes)}


def _ntg_qc(session: Session, facies_prop, ntg: np.ndarray, net_codes: list[int]) -> dict:
    """QC of an N/G property made from facies: per grid zone the net fraction of the model
    against the net fraction of the facies LOG of the wells in that zone (length-weighted,
    samples located in the grid) and against the model at the cells those samples sit in;
    the same per well. A large log-vs-model gap at the well cells means the facies property
    does not honour the facies log (or the net codes are not those of the log)."""
    model, project = session.model, session.project
    curve = facies_prop.curve or facies_prop.meta.get("curve")
    samples = None
    if curve and curve in project.curves:
        if session._location is None:
            session._location = locate_all(model, project)
        from ..model import Filter

        samples, _ = located_samples(model, project, [curve], Filter(), session._location)
        i, j, k = (samples[c].to_numpy() for c in ("I", "J", "K"))
        fac = samples[curve].to_numpy(dtype=float)
        ok = (i >= 0) & np.isfinite(fac)
        ok[ok] &= np.isfinite(ntg[i[ok], j[ok], k[ok]])
        samples = {
            "well": samples["WELL"].astype(str).to_numpy()[ok], "k": k[ok], "w": samples["DMD"].to_numpy(dtype=float)[ok],
            "log": np.isin(fac[ok], np.asarray(net_codes, dtype=float)).astype(float), "model": ntg[i[ok], j[ok], k[ok]].astype(float),
        }

    def wmean(v, w):
        return float(np.sum(v * w) / np.sum(w)) if len(w) and np.sum(w) > 0 else None

    zones = []
    for z in model.zones or []:
        sub = ntg[:, :, z.k0:z.k1]
        d = np.isfinite(sub)
        entry = {"zone": z.name, "kRange": [z.k0 + 1, z.k1], "nCells": int(d.sum()),
                 "model": float(sub[d].mean()) if d.any() else None, "log": None, "modelAtWells": None, "nSamples": 0}
        if samples is not None:
            m = (samples["k"] >= z.k0) & (samples["k"] < z.k1)
            entry.update(log=wmean(samples["log"][m], samples["w"][m]), modelAtWells=wmean(samples["model"][m], samples["w"][m]),
                         nSamples=int(m.sum()))
        zones.append(entry)
    wells = []
    if samples is not None:
        for wname in sorted(set(samples["well"])):
            m = samples["well"] == wname
            wells.append({"well": wname, "log": wmean(samples["log"][m], samples["w"][m]),
                          "modelAtWells": wmean(samples["model"][m], samples["w"][m]), "nSamples": int(m.sum())})
    return {"curve": curve if samples is not None else None, "netCodes": [int(c) for c in net_codes], "zones": zones, "wells": wells}


# ---------------------------------------------------------------------- preview
def preview(session: Session, p: Params, axis: str = "k", index: int | None = None, realization: int = 0) -> dict:
    """One slice of the model that :func:`run` would produce with the same parameters.

    ``axis`` is 'k' (map of one layer), 'i' or 'j' (cross-section); ``index`` is the 1-based
    grid index of the slice (default: the middle of the interval / box). The values are
    exactly the corresponding slice of the full run - the Gaussian field is simulated on the
    whole simbox either way and only the back-transform is restricted to the slice.
    """
    if axis not in ("i", "j", "k"):
        raise ModelingError("Preview axis must be 'i', 'j' or 'k'.")
    t0 = time.perf_counter()
    prep = prepare(session, p, realization)
    box = prep.box
    ax = "ijk".index(axis)
    n = box.shape[ax]
    pos = n // 2 if index is None else int(index) - 1 - box.offset[ax]
    if not 0 <= pos < n:
        lo, hi = box.offset[ax] + 1, box.offset[ax] + n
        raise ModelingError(f"{axis.upper()} = {index} is outside the modelled box ({lo}-{hi}).")
    sl = tuple(slice(pos, pos + 1) if a == ax else slice(None) for a in range(3))
    t1 = time.perf_counter()
    sim = simulate(session, prep, p, realization, sl=sl)
    t2 = time.perf_counter()
    values = np.squeeze(sim.values, axis=ax)
    finite = values[np.isfinite(values)]
    other = [a for a in range(3) if a != ax]
    if p.kind == "facies":
        idx, cell_values = prep.facies.idx, np.asarray(prep.facies.codes, dtype=float)[prep.facies.index]
    else:
        idx = np.concatenate([g.idx for g in prep.groups])
        cell_values = np.concatenate([g.data for g in prep.groups])
    here = idx[:, ax] == pos
    out = {
        "kind": p.kind, "interval": p.interval, "algorithm": p.algorithm, "seed": p.seed, "realization": realization,
        "axis": axis, "index": pos + box.offset[ax] + 1,
        "axes": ["ijk"[a] for a in other],
        "shape": [box.shape[a] for a in other],
        "start": [box.offset[a] + 1 for a in other],
        "values": values,
        "valueRange": [float(finite.min()), float(finite.max())] if finite.size else [None, None],
        "stats": {
            "n": int(finite.size),
            "mean": float(finite.mean()) if finite.size and p.kind == "continuous" else None,
            "std": float(finite.std()) if finite.size and p.kind == "continuous" else None,
        },
        "wellCells": {"a": idx[here][:, other[0]], "b": idx[here][:, other[1]], "value": cell_values[here]},
        "krigingStd": np.squeeze(sim.kstd, axis=ax) if sim.kstd is not None else None,
        "conditioning": sim.conditioning,
        "fields": sim.info["fields"],
        "varianceMethod": sim.info.get("varianceMethod"),
        "variance": sim.info.get("variance"),
        "notes": list(prep.notes) + list(sim.info.get("notes", [])),
        "codes": [{"code": c, "name": prep.facies.names[c]} for c in prep.facies.codes] if p.kind == "facies" else [],
        "fractions": None,
        "distribution": None,
    }
    if p.kind == "facies":
        f = prep.facies
        frac = np.array([(finite == c).mean() if finite.size else np.nan for c in f.codes])
        out["fractions"] = {"result": frac, "target": f.p[pos] if axis == "k" else None}
    else:
        c, raw = prep.scaled.cells, prep.scaled.samples
        out["distribution"] = qcm.distribution(
            finite.astype(float), c["VALUE"].to_numpy(dtype=float), raw["VALUE"].to_numpy(dtype=float),
            raw["W"].to_numpy(dtype=float), prep.groups[0].transform.spec.use_log,
        )
    out["ms"] = {
        "prepare": round((t1 - t0) * 1000, 1), "simulate": round((t2 - t1) * 1000, 1),
        "total": round((time.perf_counter() - t0) * 1000, 1),
    }
    return out
