"""Saturation-height functions and how they are fitted.

Every function maps a *predictor* ``x`` to water saturation. The predictor is
one of

* ``J``  - the dimensionless Leverett J value (needs k and phi per sample / cell),
* ``PC`` - capillary pressure, bar,
* ``H``  - height above the free-water level, m,

all of them positive above the FWL. At and below the FWL every function
returns Sw = 1. Functions are registered in :data:`FUNCTIONS`; adding one
means writing a small :class:`SaturationFunction` subclass.

The implemented family
----------------------
``leverett_j``      ``Sw* = a J^b``                     (b < 0), predictor J
``brooks_corey``    ``Sw* = (Pe / Pc)^lambda``          predictor Pc
``sw_height``       ``Sw* = a h^b``                     predictor h
``cuddy``           ``BVW = phi Sw = a h^b``            predictor h (the FOIL function)
``skelt_harrison``  ``Sw = 1 - A exp(-(B/(h+D))^C)``    predictor h
``thomeer``         ``Sw = 1 - (1-Swirr) exp(-G / log10(Pc/Pd))``  predictor Pc

with the normalised saturation ``Sw* = (Sw - Swirr) / (1 - Swirr)`` clipped at
1: where the power law gives Sw* > 1 the rock is below its entry pressure and
fully water saturated. The three power laws share one implementation. The
"lambda" function ``Sw = a Pc^-lambda + b`` is the Brooks-Corey form written
with other symbols (``b = Swirr``, ``a = (1-Swirr) Pe^lambda``).

The J power law has two spellings in the industry, which describe the same
curve: ``Sw* = a J^b`` (log-analysis packages) and ``J = a' Sw*^b'`` (core
analysis, RMS). They convert as ``b' = 1/b``, ``a' = a^(-1/b)`` (``a'`` is
the J value at which the rock starts to drain, the entry J). They differ in
practice only when *fitted* by log-log regression, because the regression puts
the error in a different variable; see :func:`fit`.

Fitting
-------
``regression``:

* ``"nonlinear"`` (default) - weighted least squares on Sw itself, including
  the clip at Sw = 1, with a soft-L1 loss so a few bad samples do not steer
  the curve. This minimises what matters for volumes (saturation error, by
  default weighted by thickness), not error in log space.
* ``"sw_on_x"`` - straight line through (ln x, ln Sw*): error assumed in Sw.
* ``"x_on_sw"`` - straight line through (ln Sw*, ln x): error assumed in the
  predictor (height / J); the usual way core J data are fitted.
* ``"rma"`` - reduced major axis, the symmetric compromise.

Log-log regressions use only samples with ``Swirr < Sw < swMax`` (a sample
with Sw = 1 carries no information about the slope and ln(Sw*) weights low
saturations heavily); the non-linear fit uses every sample above the FWL.

Biases under Sw noise (docs/saturation.md has the numbers): without noise
all four regressions return the true curve. With noise in Sw the non-linear
fit stays unbiased in hydrocarbon volume (within 0.1 % at 0.03 - 0.06 s.u.),
while the log-log lines are biased in a direction set by where they put the
error: ``sw_on_x`` gives too much hydrocarbon (its swMax cut also truncates
the response variable), ``x_on_sw`` too little (slope too steep), ``rma``
lies between them.

A fitted Swirr (``swirr = None``) always comes from the non-linear fit. A
log-log line cannot estimate it under noise: ``ln(Sw - Swirr)`` explodes for
samples near Swirr, so the straightness of the log-log cloud is always best
at Swirr = 0. The log-log regressions therefore hold the non-linear Swirr
fixed and say so in the result's message; a fitted Swirr at a bound of its
range is reported too.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares, minimize_scalar

from .errors import SaturationError

REGRESSIONS = ("nonlinear", "sw_on_x", "x_on_sw", "rma")
_TINY = 1e-12


@dataclass
class FitOptions:
    regression: str = "nonlinear"
    swirr: float | None = 0.0  # fixed irreducible saturation; None = fit it
    sw_max: float = 0.999  # log-log regressions ignore samples at or above this Sw
    robust: bool = True  # soft-L1 loss in the non-linear fit
    robust_scale: float = 0.05  # residual size (saturation units) where the loss turns linear
    bins: int = 0  # > 0: fit to that many bin medians along ln(x) instead of to samples

    @classmethod
    def from_dict(cls, d: dict | None) -> "FitOptions":
        d = d or {}
        reg = d.get("regression") or "nonlinear"
        if reg in ("sw_on_j", "sw_on_h"):
            reg = "sw_on_x"
        if reg in ("j_on_sw", "h_on_sw"):
            reg = "x_on_sw"
        if reg not in REGRESSIONS:
            raise SaturationError(f"regression must be one of {', '.join(REGRESSIONS)}.")
        swirr = d.get("swirr", 0.0)
        if swirr == "fit":
            swirr = None
        if swirr is not None:
            swirr = float(swirr)
            if not 0 <= swirr < 1:
                raise SaturationError("swirr must be between 0 and 1 (or 'fit').")
        sw_max = float(d.get("swMax", 0.999))
        if not 0 < sw_max <= 1:
            raise SaturationError("swMax must be between 0 and 1.")
        return cls(
            regression=reg, swirr=swirr, sw_max=sw_max, robust=d.get("robust", True) is not False,
            robust_scale=float(d.get("robustScale", 0.05)), bins=max(0, int(d.get("bins") or 0)),
        )

    def to_dict(self) -> dict:
        return {
            "regression": self.regression, "swirr": "fit" if self.swirr is None else self.swirr,
            "swMax": self.sw_max, "robust": self.robust, "robustScale": self.robust_scale, "bins": self.bins,
        }


@dataclass
class Param:
    name: str
    label: str
    unit: str = ""


@dataclass
class FitResult:
    params: dict[str, float]
    ok: bool
    message: str = ""
    n_fit: int = 0  # samples (or bins) the parameters were estimated from
    r2_log: float | None = None  # r2 of the log-log line (linearised start), where one exists
    derived: dict[str, float] = field(default_factory=dict)


class SaturationFunction:
    """Base class. Subclasses define the curve; fitting machinery is shared."""

    id = ""
    label = ""
    predictor = "H"  # 'J' | 'PC' | 'H'
    formula = ""
    needs_perm = False
    params: tuple[Param, ...] = ()
    regressions: tuple[str, ...] = ("nonlinear",)

    # ---- curve
    def sw(self, p: dict, x: np.ndarray, phi: np.ndarray | None = None) -> np.ndarray:
        """Sw in [0, 1] for predictor values ``x``; 1 where ``x <= 0`` (at / below the FWL)."""
        x = np.asarray(x, dtype=float)
        out = np.ones(x.shape)
        ok = x > 0
        if ok.any():
            out[ok] = np.clip(self._sw(p, x[ok], None if phi is None else np.asarray(phi, dtype=float)[ok]), 0.0, 1.0)
        return out

    def _sw(self, p: dict, x: np.ndarray, phi: np.ndarray | None) -> np.ndarray:
        raise NotImplementedError

    def derived(self, p: dict) -> dict[str, float]:
        """Other common spellings of the parameters (entry value, J = a Sw^b form...)."""
        return {}

    def check(self, p: dict) -> dict[str, float]:
        """Validate user-entered parameters; returns them as floats."""
        out = {}
        for prm in self.params:
            if prm.name not in p or p[prm.name] is None:
                raise SaturationError(f"{self.label}: parameter {prm.name} is missing.")
            v = float(p[prm.name])
            if not math.isfinite(v):
                raise SaturationError(f"{self.label}: parameter {prm.name} must be finite.")
            out[prm.name] = v
        return out

    # ---- fitting hooks
    def _theta(self, p: dict, opts: FitOptions) -> np.ndarray:
        raise NotImplementedError

    def _from_theta(self, t: np.ndarray, opts: FitOptions) -> dict:
        raise NotImplementedError

    def _bounds(self, opts: FitOptions, x: np.ndarray, sw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def _starts(self, x, sw, phi, w, opts: FitOptions) -> tuple[list[dict], float | None, int]:
        """Candidate starting parameter sets, the r2 of the linearised fit and its n."""
        raise NotImplementedError


def _line(x: np.ndarray, y: np.ndarray, w: np.ndarray, method: str) -> tuple[float, float, float]:
    """Weighted straight line y = slope * x + intercept; returns slope, intercept, r2.

    ``method``: 'y_on_x' (ordinary least squares), 'x_on_y' (regress x on y and
    invert) or 'rma' (reduced major axis). NaN when the line is undefined.
    """
    if x.size < 3:
        return math.nan, math.nan, math.nan
    W = w.sum()
    mx, my = np.dot(w, x) / W, np.dot(w, y) / W
    sxx = np.dot(w, (x - mx) ** 2) / W
    syy = np.dot(w, (y - my) ** 2) / W
    sxy = np.dot(w, (x - mx) * (y - my)) / W
    if sxx <= 0 or syy <= 0:
        return math.nan, math.nan, math.nan
    r2 = sxy * sxy / (sxx * syy)
    if method == "y_on_x":
        slope = sxy / sxx
    elif method == "x_on_y":
        slope = syy / sxy if sxy != 0 else math.nan
    else:
        slope = math.copysign(math.sqrt(syy / sxx), sxy)
    return float(slope), float(my - slope * mx), float(r2)


SWIRR_QUANTILE = 0.01  # the fitted Swirr is searched below this (thickness-weighted) quantile of the sample Sw


def swirr_search_top(sw: np.ndarray, w: np.ndarray) -> float:
    """Upper end of the Swirr search of the log-log regressions.

    The irreducible saturation cannot exceed the low end of the observed Sw,
    but the *minimum* is the wrong bound: one noisy sample read as Sw = 0 (a
    log clipped at 0) would force Swirr = 0. The weighted 1 % quantile is used
    instead; samples below a candidate Swirr are left out of that candidate's
    log-log line, as they carry no slope information.
    """
    from ..analysis.stats import weighted_quantiles

    q = float(weighted_quantiles(sw, w, [SWIRR_QUANTILE])[0])
    return max(0.0, q - 1e-3)


class PowerLaw(SaturationFunction):
    """``Sw* = a x^b`` with ``Sw* = (Sw - Swirr)/(1 - Swirr)`` clipped at 1."""

    regressions = REGRESSIONS
    params = (Param("a", "a"), Param("b", "b"), Param("swirr", "Swirr", "v/v"))

    def _sw(self, p, x, phi):
        swn = np.minimum(1.0, p["a"] * np.power(x, p["b"]))
        return p["swirr"] + (1.0 - p["swirr"]) * swn

    def check(self, p):
        out = super().check({"swirr": 0.0, **p})
        if not out["a"] > 0:
            raise SaturationError(f"{self.label}: a must be positive.")
        if not out["b"] < 0:
            raise SaturationError(f"{self.label}: b must be negative (Sw falls with height).")
        if not 0 <= out["swirr"] < 1:
            raise SaturationError(f"{self.label}: Swirr must be between 0 and 1.")
        return out

    def derived(self, p):
        a, b = p["a"], p["b"]
        if not (a > 0 and b < 0):
            return {}
        entry = a ** (-1.0 / b)
        return {"entry": entry, "aInverse": entry, "bInverse": 1.0 / b}

    def _theta(self, p, opts):
        t = [math.log(p["a"]), p["b"]]
        return np.array(t + ([p["swirr"]] if opts.swirr is None else []))

    def _from_theta(self, t, opts):
        return {"a": float(math.exp(t[0])), "b": float(t[1]), "swirr": float(t[2]) if opts.swirr is None else opts.swirr}

    def _bounds(self, opts, x, sw):
        lo, hi = [-60.0, -25.0], [60.0, -0.02]
        if opts.swirr is None:
            lo.append(0.0)
            hi.append(0.98)
        return np.array(lo), np.array(hi)

    def _loglog(self, x, sw, w, swirr: float, opts: FitOptions):
        use = (sw > swirr + 1e-4) & (sw < opts.sw_max)
        if use.sum() < 3:
            return None
        lx = np.log(x[use])
        ly = np.log((sw[use] - swirr) / (1.0 - swirr))
        method = {"x_on_sw": "x_on_y", "rma": "rma"}.get(opts.regression, "y_on_x")
        slope, icept, r2 = _line(lx, ly, w[use], method)
        if not math.isfinite(slope):
            return None
        return {"a": float(math.exp(icept)), "b": float(slope), "swirr": float(swirr)}, r2, int(use.sum())

    def _starts(self, x, sw, phi, w, opts):
        if opts.swirr is not None:
            candidates = [opts.swirr]
        else:  # profile the irreducible saturation: the value that best straightens the log-log cloud
            top = swirr_search_top(sw, w)
            candidates = list(np.linspace(0.0, top, 21)) if top > 0 else [0.0]
        best = None
        for swirr in candidates:
            res = self._loglog(x, sw, w, float(swirr), opts)
            if res is not None and (best is None or res[1] > best[1]):
                best = res
        if best is None:
            return [], None, 0
        if len(candidates) > 1:  # refine between the neighbouring grid values
            step = candidates[1] - candidates[0]
            centre = best[0]["swirr"]

            def miss(s: float) -> float:
                res = self._loglog(x, sw, w, float(s), opts)
                return 1.0 if res is None else 1.0 - res[1]

            opt = minimize_scalar(miss, bounds=(max(0.0, centre - step), min(candidates[-1], centre + step)),
                                  method="bounded", options={"xatol": 1e-5})
            fine = self._loglog(x, sw, w, float(opt.x), opts)
            if fine is not None and fine[1] > best[1]:
                best = fine
        p, r2, n = best
        starts = [p]
        if opts.swirr is None and p["swirr"] > 0:
            zero = self._loglog(x, sw, w, 0.0, opts)
            if zero is not None:
                starts.append(zero[0])
        return starts, r2, n


class LeverettJ(PowerLaw):
    id = "leverett_j"
    label = "Leverett J-function (power law)"
    predictor = "J"
    needs_perm = True
    formula = "Sw* = a J^b,  J = 3.1415 Pc[bar] sqrt(k[mD]/phi) / (sigma cos(theta) [mN/m]),  Sw = Swirr + (1 - Swirr) min(1, Sw*)"


class BrooksCorey(PowerLaw):
    id = "brooks_corey"
    label = "Brooks-Corey / lambda (Pc power law)"
    predictor = "PC"
    formula = "Sw* = (Pe / Pc)^lambda = a Pc^b,  Pe = a^(-1/b) bar,  lambda = -b"

    def derived(self, p):
        d = super().derived(p)
        return {"entryPressure": d["entry"], "lambda": -p["b"], **d} if d else {}


class SwHeight(PowerLaw):
    id = "sw_height"
    label = "Sw-height power law"
    predictor = "H"
    formula = "Sw* = a h^b  (h = height above FWL, m)"


class Cuddy(SaturationFunction):
    """Cuddy et al. (1993) FOIL function: bulk volume of water is a function of height only."""

    id = "cuddy"
    label = "Cuddy FOIL (bulk volume water)"
    predictor = "H"
    formula = "BVW = phi Sw = a h^b,  Sw = min(1, a h^b / phi)"
    params = (Param("a", "a"), Param("b", "b"))
    regressions = REGRESSIONS

    def _sw(self, p, x, phi):
        if phi is None:
            raise SaturationError("The Cuddy function needs porosity.")
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(phi > 0, np.minimum(1.0, p["a"] * np.power(x, p["b"]) / phi), 1.0)

    def check(self, p):
        out = super().check(p)
        if not out["a"] > 0 or not out["b"] < 0:
            raise SaturationError(f"{self.label}: a must be positive and b negative.")
        return out

    def _theta(self, p, opts):
        return np.array([math.log(p["a"]), p["b"]])

    def _from_theta(self, t, opts):
        return {"a": float(math.exp(t[0])), "b": float(t[1])}

    def _bounds(self, opts, x, sw):
        return np.array([-60.0, -25.0]), np.array([60.0, -0.005])

    def _starts(self, x, sw, phi, w, opts):
        use = (sw < opts.sw_max) & (sw > 0) & (phi > 0)
        if use.sum() < 3:
            return [], None, 0
        method = {"x_on_sw": "x_on_y", "rma": "rma"}.get(opts.regression, "y_on_x")
        slope, icept, r2 = _line(np.log(x[use]), np.log(sw[use] * phi[use]), w[use], method)
        if not math.isfinite(slope):
            return [], None, 0
        return [{"a": float(math.exp(icept)), "b": float(slope)}], r2, int(use.sum())


class SkeltHarrison(SaturationFunction):
    """Skelt & Harrison (1995): a four-parameter S-shaped curve in height."""

    id = "skelt_harrison"
    label = "Skelt-Harrison"
    predictor = "H"
    formula = "Sw = 1 - A exp(-(B / (h + D))^C)   (1 - A = irreducible Sw; B, D in m)"
    params = (Param("A", "A"), Param("B", "B", "m"), Param("C", "C"), Param("D", "D", "m"))

    def _sw(self, p, x, phi):
        with np.errstate(over="ignore"):
            return 1.0 - p["A"] * np.exp(-np.power(p["B"] / (x + p["D"]), p["C"]))

    def check(self, p):
        out = super().check({"D": 0.0, **p})
        if not 0 < out["A"] <= 1 or not out["B"] > 0 or not out["C"] > 0 or out["D"] < 0:
            raise SaturationError(f"{self.label}: need 0 < A <= 1, B > 0, C > 0, D >= 0.")
        return out

    def derived(self, p):
        return {"swirr": 1.0 - p["A"]}

    def _theta(self, p, opts):
        return np.array([p["A"], math.log(p["B"]), math.log(p["C"]), p["D"]])

    def _from_theta(self, t, opts):
        return {"A": float(t[0]), "B": float(math.exp(t[1])), "C": float(math.exp(t[2])), "D": float(t[3])}

    def _bounds(self, opts, x, sw):
        return (np.array([0.01, math.log(1e-3), math.log(0.05), 0.0]),
                np.array([1.0, math.log(1e5), math.log(20.0), max(10.0, float(np.max(x)))]))

    def _starts(self, x, sw, phi, w, opts):
        a0 = float(np.clip(1.0 - np.quantile(sw, 0.02), 0.05, 1.0))
        hmed = float(np.median(x))
        return [{"A": a0, "B": b, "C": c, "D": 0.0} for b in (0.3 * hmed, hmed, 3 * hmed) for c in (0.5, 1.5)], None, int(x.size)


class Thomeer(SaturationFunction):
    """Thomeer (1960) hyperbola in log-log (bulk volume, capillary pressure) space."""

    id = "thomeer"
    label = "Thomeer"
    predictor = "PC"
    formula = "Sw = 1 - (1 - Swirr) exp(-G / log10(Pc / Pd))  for Pc > Pd, else 1   (Pd in bar)"
    params = (Param("pd", "Pd", "bar"), Param("g", "G"), Param("swirr", "Swirr", "v/v"))

    def _sw(self, p, x, phi):
        out = np.ones(x.shape)
        above = x > p["pd"]
        if above.any():
            out[above] = 1.0 - (1.0 - p["swirr"]) * np.exp(-p["g"] / np.log10(x[above] / p["pd"]))
        return out

    def check(self, p):
        out = super().check({"swirr": 0.0, **p})
        if not out["pd"] > 0 or not out["g"] > 0 or not 0 <= out["swirr"] < 1:
            raise SaturationError(f"{self.label}: need Pd > 0, G > 0 and 0 <= Swirr < 1.")
        return out

    def _theta(self, p, opts):
        t = [math.log(p["pd"]), math.log(p["g"])]
        return np.array(t + ([p["swirr"]] if opts.swirr is None else []))

    def _from_theta(self, t, opts):
        return {"pd": float(math.exp(t[0])), "g": float(math.exp(t[1])),
                "swirr": float(t[2]) if opts.swirr is None else opts.swirr}

    def _bounds(self, opts, x, sw):
        lo, hi = [math.log(1e-6), math.log(1e-3)], [math.log(max(float(np.max(x)), 1e-5)), math.log(50.0)]
        if opts.swirr is None:
            lo.append(0.0)
            hi.append(0.98)
        return np.array(lo), np.array(hi)

    def _starts(self, x, sw, phi, w, opts):
        swirr = opts.swirr if opts.swirr is not None else max(0.0, float(np.quantile(sw, 0.02)) - 0.02)
        drained = x[sw < 0.95]
        pd0 = 0.5 * float(drained.min()) if drained.size else 0.5 * float(x.min())
        return [{"pd": pd0 * f, "g": g, "swirr": swirr} for f in (1.0, 0.2) for g in (0.1, 0.5, 2.0)], None, int(x.size)


FUNCTIONS: dict[str, SaturationFunction] = {
    f.id: f for f in (LeverettJ(), BrooksCorey(), SwHeight(), Cuddy(), SkeltHarrison(), Thomeer())
}


def get_function(function_id: str) -> SaturationFunction:
    fn = FUNCTIONS.get(function_id)
    if fn is None:
        raise SaturationError(f"Unknown saturation-height function {function_id!r}; use one of {', '.join(FUNCTIONS)}.")
    return fn


def describe_functions() -> list[dict]:
    return [
        {
            "id": f.id, "label": f.label, "predictor": f.predictor, "formula": f.formula,
            "needsPermeability": f.needs_perm, "regressions": list(f.regressions),
            "params": [{"name": p.name, "label": p.label, "unit": p.unit} for p in f.params],
        }
        for f in FUNCTIONS.values()
    ]


# ----------------------------------------------------------------- fitting
def bin_medians(x, sw, phi, w, n_bins: int):
    """Reduce samples to weighted medians in equal-width bins along ln(x).

    Each bin with at least three samples becomes one point of equal weight, so
    a thick, densely sampled interval does not outvote the rest of the column.
    """
    from ..analysis.stats import weighted_quantiles

    lx = np.log(x)
    lo, hi = np.quantile(lx, [0.005, 0.995])
    if not hi > lo:
        return x, sw, phi, w
    edges = np.linspace(lo, hi, n_bins + 1)
    which = np.clip(np.digitize(lx, edges) - 1, 0, n_bins - 1)
    bx, bs, bp = [], [], []
    for b in range(n_bins):
        m = which == b
        if m.sum() < 3:
            continue
        bx.append(math.exp(float(weighted_quantiles(lx[m], w[m], [0.5])[0])))
        bs.append(float(weighted_quantiles(sw[m], w[m], [0.5])[0]))
        bp.append(float(weighted_quantiles(phi[m], w[m], [0.5])[0]))
    if len(bx) < 3:
        return x, sw, phi, w
    return np.array(bx), np.array(bs), np.array(bp), np.ones(len(bx))


def fit(fn: SaturationFunction, x, sw, phi, w, opts: FitOptions | None = None) -> FitResult:
    """Estimate the parameters of ``fn`` from samples above the FWL.

    ``x`` predictor (> 0), ``sw`` observed saturation (0..1), ``phi`` porosity,
    ``w`` weights (thickness, or pore thickness). Returns parameters with a
    flag and a message when no physically sensible fit exists (too few
    samples, Sw not falling with height).
    """
    opts = opts or FitOptions()
    if opts.regression not in fn.regressions:
        opts = FitOptions(**{**opts.__dict__, "regression": "nonlinear"})
    x, sw, phi, w = (np.asarray(a, dtype=float) for a in (x, sw, phi, w))
    ok = np.isfinite(x) & (x > 0) & np.isfinite(sw) & np.isfinite(w) & (w > 0) & np.isfinite(phi)
    x, sw, phi, w = x[ok], np.clip(sw[ok], 0.0, 1.0), phi[ok], w[ok]
    if x.size < 5:
        return FitResult({}, False, "Too few samples above the free-water level to fit a function.", int(x.size))
    if opts.bins > 0:
        x, sw, phi, w = bin_medians(x, sw, phi, w, opts.bins)
    note = ""
    if opts.regression != "nonlinear" and opts.swirr is None and isinstance(fn, PowerLaw):
        # A log-log line cannot estimate Swirr under Sw noise: ln(Sw - Swirr) explodes for samples near Swirr,
        # so the straightness (r2) of the cloud is always best at Swirr = 0 (or at the lowest reading). Swirr is
        # taken from the non-linear least-squares fit on Sw instead, then held fixed for the log-log line.
        nl = fit(fn, x, sw, phi, w, FitOptions(**{**opts.__dict__, "regression": "nonlinear", "bins": 0}))
        if not nl.ok:
            return FitResult({}, False, "Swirr could not be estimated: " + nl.message, int(x.size))
        opts = FitOptions(**{**opts.__dict__, "swirr": nl.params["swirr"]})
        note = (f"Swirr = {nl.params['swirr']:.3f} estimated by non-linear least squares on Sw, then held fixed for "
                "the log-log line (a log-log line cannot estimate Swirr when Sw carries noise).")
        if nl.message:
            note += " " + nl.message
    starts, r2_log, n_log = fn._starts(x, sw, phi, w, opts)
    if not starts:
        return FitResult({}, False, "No samples with hydrocarbon saturation to fit (all Sw at or above swMax).", int(x.size))

    if opts.regression != "nonlinear":
        res = _finish(fn, starts[0], n_log, r2_log)
        if note and res.ok:
            res.message = note
        return res

    lo, hi = fn._bounds(opts, x, sw)
    sq = np.sqrt(w / w.mean())

    def residual(t):
        return sq * (fn.sw(fn._from_theta(t, opts), x, phi) - sw)

    best = None
    for start in starts:
        try:
            t0 = np.clip(fn._theta(start, opts), lo + 1e-9, hi - 1e-9)
        except (ValueError, OverflowError):
            continue
        res = least_squares(
            residual, t0, bounds=(lo, hi), loss="soft_l1" if opts.robust else "linear",
            f_scale=opts.robust_scale, x_scale="jac", max_nfev=400,
        )
        if best is None or res.cost < best.cost:
            best = res
    if best is None:
        return FitResult({}, False, "The fit did not converge.", int(x.size))
    res = _finish(fn, fn._from_theta(best.x, opts), int(x.size), r2_log)
    if res.ok and opts.swirr is None and "swirr" in res.params:
        top = float(hi[-1])
        if res.params["swirr"] <= 1e-6:
            res.message = ("Fitted Swirr is at its lower bound 0: the samples show no irreducible saturation "
                           "(Sw keeps falling with height), or the Sw log reads 0 in places.")
        elif res.params["swirr"] >= top - 1e-6:
            res.message = f"Fitted Swirr is at its upper bound {top:g}; the fit is not meaningful."
            res.ok = False
    return res


def _finish(fn: SaturationFunction, p: dict, n: int, r2_log: float | None) -> FitResult:
    message = ""
    ok = True
    slope = p.get("b")
    if slope is not None and not slope < 0:
        ok = False
        message = "Sw does not fall with height in these samples; no saturation-height trend to fit."
    elif not all(math.isfinite(v) for v in p.values()):
        ok = False
        message = "The fit produced non-finite parameters."
    return FitResult(p, ok, message, n, r2_log, fn.derived(p) if ok else {})
