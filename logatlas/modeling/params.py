"""Parsing and validation of the modelling parameter object (``ModelingParams``
in frontend/src/lib/api/types.modeling.ts). All user-facing problems raise
:class:`~logatlas.modeling.variogram.ModelingError`."""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..model import Cutoff, Filter
from .facies import FaciesSpec
from .scaleup import ScaleUpSpec
from .transform import TransformSpec
from .variogram import ModelingError, Variogram

ALGORITHMS = ("grfs", "kriging", "movingAverage", "sgs")
KRIGING_TYPES = ("simple", "ordinary")
VARIANCE_MODES = ("auto", "exact", "monteCarlo", "none")
VARIOGRAM_OF = ("property", "residual")
MAX_CORRELATION = 0.999


@dataclass(frozen=True)
class Secondary:
    property: str
    correlation: float
    # 'property' (default): the entered variogram is that of the modelled property (Petrel /
    # RMS meaning); 'residual': it is the variogram of the residual R of Y1 = rho Y2 + ... R
    variogram_of: str = "property"


def variogram_of(s: dict | None) -> str:
    v = str((s or {}).get("variogramOf") or "property")
    if v not in VARIOGRAM_OF:
        raise ModelingError("secondary.variogramOf is 'property' (default) or 'residual'.")
    return v


@dataclass
class Params:
    kind: str  # 'continuous' | 'facies'
    curve: str | None
    net_cutoffs: tuple[Cutoff, ...] | None
    zone: str | None
    k0: int
    k1: int
    interval: str  # label: the zone name or 'K<k0>-<k1>'
    filter_json: str
    flt: Filter
    scale_up: ScaleUpSpec
    transform: TransformSpec
    variogram: Variogram | None
    algorithm: str
    kriging_type: str
    kriging_variance: str
    ma_power: float
    ma_radius: float
    sgs_neighbours: int
    secondary: Secondary | None
    per_facies: str | None  # facies property the continuous model is conditioned to
    overrides: dict[int, dict]  # per facies code: raw override dicts (variogram / transform / secondary)
    seed: int
    facies: FaciesSpec | None
    facies_variograms: dict[int, Variogram]  # hierarchical rule: variogram per facies code
    raw: dict  # the normalised input, stored as provenance

    @property
    def label(self) -> str:
        return self.curve or "NTG"

    def data_key(self) -> tuple:
        """Everything the blocked data depend on."""
        cut = tuple((c.curve, c.min, c.max) for c in self.net_cutoffs) if self.net_cutoffs else None
        return (self.kind, self.curve, cut, self.k0, self.k1, self.filter_json, self.scale_up)


def _cutoffs(items) -> tuple[Cutoff, ...]:
    out = []
    for c in items or []:
        if not isinstance(c, dict) or not c.get("curve") or (c.get("min") is None and c.get("max") is None):
            raise ModelingError("Each net cutoff needs a curve and a min and/or max.")
        out.append(Cutoff(str(c["curve"]), c.get("min"), c.get("max")))
    return tuple(out)


def resolve_interval(model, zone: str | None, k_range) -> tuple[str | None, int, int, str]:
    """(zone name, k0, k1, label) of the interval to model as one simbox."""
    if zone is None and k_range is None:
        if len(model.zones) == 1:
            zone = model.zones[0].name
        elif not model.zones:
            return None, 0, model.dims[2], f"K1-{model.dims[2]}"
        else:
            raise ModelingError("Choose the grid zone (or K range) to model.")
    k0, k1 = model.k_range(zone, k_range)
    return zone, k0, k1, (zone if zone is not None else f"K{k0 + 1}-{k1}")


def parse(d: dict | None, project, model) -> Params:
    from ..grid.model import GridError

    if not isinstance(d, dict):
        raise ModelingError("Modelling parameters are required.")
    curve = d.get("curve") or None
    net = _cutoffs(d.get("netCutoffs")) or None
    if net is None and curve is None:
        raise ModelingError("Choose the log curve to model (or net cutoffs for N/G).")
    if net is not None:
        curve = None
    needed = [curve] if curve else [c.curve for c in net]
    missing = [c for c in needed if c not in project.curves]
    if missing:
        raise ModelingError(f"Unknown curve(s): {', '.join(missing)}.")
    meta = project.curves.get(curve) if curve else None
    kind = d.get("kind")
    if kind is None:
        discrete = meta is not None and meta.kind == "discrete" and meta.family != "netflag"
        kind = "facies" if discrete else "continuous"
    if kind not in ("continuous", "facies"):
        raise ModelingError("kind must be 'continuous' or 'facies'.")
    if kind == "facies" and (meta is None or meta.kind != "discrete"):
        raise ModelingError("Facies modelling needs a discrete log curve.")
    try:
        zone, k0, k1, label = resolve_interval(model, d.get("zone"), d.get("kRange"))
    except GridError as exc:
        raise ModelingError(str(exc)) from exc

    scale_up = ScaleUpSpec.from_dict(d.get("scaleUp"))
    if scale_up.bias_curve and scale_up.bias_curve not in project.curves:
        raise ModelingError(f"Unknown bias curve {scale_up.bias_curve!r}.")
    if kind == "facies":
        scale_up = ScaleUpSpec(
            weighting=scale_up.weighting, min_samples=scale_up.min_samples, min_coverage=scale_up.min_coverage,
            zone_match=scale_up.zone_match,
        )
    algorithm = str(d.get("algorithm") or "grfs")
    if algorithm not in ALGORITHMS:
        raise ModelingError(f"Unknown algorithm {algorithm!r}; use one of {', '.join(ALGORITHMS)}.")
    variogram = Variogram.from_dict(d.get("variogram"))
    kr = d.get("kriging") or {}
    ma = d.get("movingAverage") or {}
    kriging_type = str(kr.get("type") or "simple")
    kriging_variance = str(kr.get("variance") or "auto")
    if kriging_type not in KRIGING_TYPES or kriging_variance not in VARIANCE_MODES:
        raise ModelingError("kriging.type is 'simple' or 'ordinary'; kriging.variance is auto, exact, monteCarlo or none.")
    ma_power, ma_radius = float(ma.get("power") or 2.0), float(ma.get("radius") or 2.0)
    if ma_power <= 0 or ma_radius <= 0:
        raise ModelingError("movingAverage.power and radius must be positive.")

    def secondary(s) -> Secondary | None:
        if not s or not s.get("property"):
            return None
        try:
            rho = float(s.get("correlation"))
        except (TypeError, ValueError) as exc:
            raise ModelingError("The secondary variable needs a correlation coefficient between -1 and 1.") from exc
        if not -1 <= rho <= 1:
            raise ModelingError("The correlation coefficient must be between -1 and 1.")
        return Secondary(str(s["property"]), max(min(rho, MAX_CORRELATION), -MAX_CORRELATION), variogram_of(s))

    pf = d.get("perFacies") or {}
    overrides = {}
    for code, o in (pf.get("overrides") or {}).items():
        try:
            overrides[int(code)] = dict(o or {})
        except (TypeError, ValueError) as exc:
            raise ModelingError("perFacies.overrides is keyed by facies code.") from exc
        variogram_of(overrides[int(code)].get("secondary"))
    facies = None
    facies_variograms: dict[int, Variogram] = {}
    if kind == "facies":
        facies = FaciesSpec.from_dict(d.get("truncation"), d.get("proportions"))
        for code, v in ((d.get("truncation") or {}).get("variograms") or {}).items():
            facies_variograms[int(code)] = Variogram.from_dict(v)
        if algorithm != "grfs":
            raise ModelingError("Facies are simulated with truncated Gaussian fields (algorithm 'grfs').")
    flt_dict = d.get("filter") or {}
    try:
        seed = int(d.get("seed") if d.get("seed") is not None else 1)
    except (TypeError, ValueError) as exc:
        raise ModelingError("seed must be an integer.") from exc
    return Params(
        kind=kind, curve=curve, net_cutoffs=net, zone=zone, k0=k0, k1=k1, interval=label,
        filter_json=json.dumps(flt_dict, sort_keys=True), flt=Filter.from_dict(flt_dict),
        scale_up=scale_up, transform=TransformSpec.from_dict(d.get("transform")), variogram=variogram,
        algorithm=algorithm, kriging_type=kriging_type, kriging_variance=kriging_variance,
        ma_power=ma_power, ma_radius=ma_radius, sgs_neighbours=int((d.get("sgs") or {}).get("maxNeighbours") or 24),
        secondary=secondary(d.get("secondary")) if kind == "continuous" else None,
        per_facies=(str(pf["property"]) if pf.get("property") else None) if kind == "continuous" else None,
        overrides=overrides, seed=seed, facies=facies, facies_variograms=facies_variograms,
        raw=json.loads(json.dumps(d)),
    )
