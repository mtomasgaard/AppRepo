"""Facies simulation: truncated Gaussian fields with vertical proportion curves.

A facies model here is one or more standard Gaussian fields cut at thresholds
that vary by layer so that the expected proportion of every facies follows its
**vertical proportion curve** (VPC) - truncated Gaussian simulation (Matheron
et al. 1987; Galli et al. 1994; Armstrong et al. 2011). Two truncation rules:

* ``ordered`` - one Gaussian field, facies laid along it in the given order.
  Only neighbours in the order touch (A | B | C: A meets C only where the
  field crosses the whole band of B between two adjacent cells, which a
  smooth field rarely does), the right picture for a depositional succession
  such as offshore -> lower shoreface -> upper shoreface.
* ``hierarchical`` - one independent Gaussian field per facies but the last.
  Facies 1 is cut from field 1; facies 2 is cut from field 2 in what is left;
  and so on, the last facies being the background. Any facies may touch any
  other and each may have its own variogram - suited to bodies in a
  background (channels and crevasses in floodplain). It is a pluri-Gaussian
  model with a nested binary lithotype rule.

Why not sequential indicator simulation: SIS visits cells one at a time,
which pure numpy cannot do at interactive speed on 10^5-10^6 cells, and it has
its own well-known defects (noisy bodies, order-relation corrections,
proportion drift). Truncated Gaussian fields come straight out of the FFT
engine and reproduce proportion curves by construction.

Conditioning to wells is exact, in two steps. (1) At the well cells the
Gaussian values are only known to lie in the interval of their facies; they
are drawn from the multivariate normal truncated to those intervals with a
Gibbs sampler (Geweke 1991; Freulon & de Fouquet 1993) run on the whitened
variables ``w`` of ``y = L w`` (``L`` the Cholesky factor of the data
covariance), started from a sequential draw. (2) The field is then simulated
conditionally on those values exactly as for a continuous property.

The variogram belongs to the *Gaussian* field. The indicator variogram of a
facies cut from it is rougher at the origin and has a somewhat shorter range
(for a threshold at 0, ``C_I(h) = arcsin(rho(h)) / (2 pi)``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.special import log_ndtr, ndtri, ndtri_exp

from .variogram import ModelingError

RULES = ("ordered", "hierarchical")
PROPORTION_MODES = ("curve", "constant", "user")
_EPS = 1e-6
MIN_SWEEPS = 10  # fewer Gibbs sweeps leave the sequential start's bias (up to 0.5 in the scores)
MAX_SWEEPS = 500
RHAT_LIMIT = 3.0  # max R-hat over the well cells below which the two chains count as mixed
GAUSSIAN_MIN_NUGGET = 0.05  # a gaussian facies variogram needs at least this nugget (see check_facies_variogram)


@dataclass(frozen=True)
class FaciesSpec:
    rule: str = "hierarchical"
    order: tuple[int, ...] | None = None  # facies codes in truncation order; None = by decreasing proportion (ordered: code order)
    mode: str = "curve"
    smooth: int = 2
    prior: float = 3.0  # weight (in blocked cells) of the global proportions in every layer
    user: tuple | None = None  # (rows top->base) x (codes in `order`) proportions for mode 'user'
    target: tuple | None = None  # ((code, fraction), ...) global fractions to honour
    sweeps: int = 20
    background: int | None = None  # hierarchical rule: the background facies (last in the order)

    @classmethod
    def from_dict(cls, truncation: dict | None, proportions: dict | None) -> "FaciesSpec":
        t, p = truncation or {}, proportions or {}
        try:
            spec = cls(
                rule=str(t.get("rule") or "hierarchical"),
                order=tuple(int(c) for c in t["order"]) if t.get("order") else None,
                mode=str(p.get("mode") or "curve"),
                smooth=int(p.get("smooth") if p.get("smooth") is not None else 2),
                prior=float(p.get("prior") if p.get("prior") is not None else 3.0),
                user=tuple(tuple(float(v) for v in row) for row in p["values"]) if p.get("values") else None,
                target=tuple(sorted((int(k), float(v)) for k, v in p["target"].items())) if p.get("target") else None,
                sweeps=int(t.get("sweeps") if t.get("sweeps") is not None else 20),
                background=int(t["background"]) if t.get("background") is not None else None,
            )
        except (TypeError, ValueError, AttributeError) as exc:
            raise ModelingError(f"Bad facies parameters: {exc}") from exc
        if spec.rule not in RULES:
            raise ModelingError(f"truncation.rule must be one of {', '.join(RULES)}.")
        if spec.mode not in PROPORTION_MODES:
            raise ModelingError(f"proportions.mode must be one of {', '.join(PROPORTION_MODES)}.")
        if spec.mode == "user" and not spec.user:
            raise ModelingError("User proportions need a table: rows from top to base, one column per facies.")
        if spec.smooth < 0 or spec.prior < 0 or not MIN_SWEEPS <= spec.sweeps <= MAX_SWEEPS:
            raise ModelingError(
                f"proportions.smooth and prior must not be negative; truncation.sweeps is {MIN_SWEEPS}-{MAX_SWEEPS} "
                f"(fewer sweeps leave the Gaussian values at the wells biased)."
            )
        return spec


# ---------------------------------------------------------- proportion curves
def proportion_curves(
    bk: np.ndarray, code_index: np.ndarray, weights: np.ndarray, n_codes: int, nk: int, spec: FaciesSpec,
    codes: list[int],
) -> np.ndarray:
    """Vertical proportion curves ``(nk, n_codes)``, every row summing to 1.

    From blocked facies: weighted counts per layer, smoothed across layers with
    a triangular window (half-width ``smooth``), then shrunk towards the global
    proportions with ``prior`` pseudo-cells so that a layer seen by one well
    does not become 100 % of whatever that well found. ``constant`` uses the
    global proportions in every layer; ``user`` takes the supplied table
    (resampled to the layers). ``target`` rescales the curves to given global
    fractions by iterative proportional fitting.
    """
    counts = np.zeros((nk, n_codes))
    np.add.at(counts, (bk, code_index), weights)
    total = counts.sum()
    if total <= 0:
        raise ModelingError("No blocked facies data in this interval.")
    glob = counts.sum(axis=0) / total
    if spec.mode == "user":
        table = np.asarray(spec.user, dtype=float)
        if table.ndim != 2 or table.shape[1] != n_codes or (table < 0).any():
            raise ModelingError(f"User proportions need {n_codes} non-negative columns (facies order {codes}).")
        src = np.linspace(0, 1, table.shape[0]) if table.shape[0] > 1 else np.array([0.0])
        p = np.column_stack([np.interp(np.linspace(0, 1, nk), src, table[:, c]) for c in range(n_codes)])
    elif spec.mode == "constant":
        p = np.tile(glob, (nk, 1))
    else:
        if spec.smooth > 0:
            kernel = np.r_[np.arange(1, spec.smooth + 2), np.arange(spec.smooth, 0, -1)].astype(float)
            counts = np.column_stack([np.convolve(counts[:, c], kernel, "same") for c in range(n_codes)])
            counts *= total / counts.sum()
        p = counts + spec.prior * glob[None, :]
    rows = p.sum(axis=1, keepdims=True)
    p = np.where(rows > 0, p / np.where(rows > 0, rows, 1.0), glob[None, :])
    if spec.target:
        want = np.array([dict(spec.target).get(c, 0.0) for c in codes], dtype=float)
        if want.sum() <= 0:
            raise ModelingError("Target facies fractions must be positive.")
        want /= want.sum()
        for _ in range(50):
            have = p.mean(axis=0)
            p = p * np.where(have > 0, want / np.where(have > 0, have, 1.0), 0.0)[None, :]
            p /= np.maximum(p.sum(axis=1, keepdims=True), 1e-300)
    return p


# ------------------------------------------------------------------ truncation
def thresholds(p: np.ndarray, rule: str) -> np.ndarray:
    """Gaussian thresholds ``(nk, n_codes - 1)`` for proportions ``p`` (nk, n_codes).

    ordered: column c is the upper bound of facies c along the single field.
    hierarchical: column c is the bound below which field c gives facies c among
    the cells not taken by facies 0..c-1.
    """
    if rule == "ordered":
        q = np.cumsum(p, axis=1)[:, :-1]
    else:
        rest = 1.0 - np.concatenate([np.zeros((p.shape[0], 1)), np.cumsum(p, axis=1)[:, :-2]], axis=1)
        q = p[:, :-1] / np.maximum(rest, 1e-12)
    return ndtri(np.clip(q, _EPS, 1 - _EPS))


# Facies names that denote the non-reservoir matrix in which bodies sit (matched as words or
# word starts, case-insensitive): the default background of the hierarchical rule.
BACKGROUND_WORDS = (
    "floodplain", "flood plain", "overbank", "offshore", "shale", "mud", "clay", "background", "nonreservoir",
    "non-reservoir", "non reservoir", "nonnet", "non-net", "non net", "basinal", "marine shale", "prodelta",
)


def background_facies(codes: list[int], names: dict[int, str], weights: dict[int, float],
                      chosen: int | None = None) -> tuple[int, str]:
    """The background facies of the hierarchical rule and the rule that chose it.

    1. ``chosen`` (``truncation.background``), when given;
    2. otherwise the facies whose name denotes a non-reservoir matrix (floodplain, offshore,
       shale, mudstone, claystone, overbank, background, non-net ...; the most abundant of
       them if several);
    3. otherwise the most abundant facies (declustered).

    Rule 2 exists because abundance alone inverts the geology wherever the wells
    over-sample the reservoir facies: on Drogon Valysar the wells see 42 % channel
    (declustered), which would make channel sand the background of floodplain bodies."""
    if chosen is not None:
        if chosen not in codes:
            raise ModelingError(f"truncation.background {chosen} is not among the facies codes in the data {codes}.")
        return int(chosen), "user"
    import re

    def matrix(name: str) -> bool:
        low = (name or "").lower()
        return any(re.search(r"(^|[^a-z])" + re.escape(w), low) for w in BACKGROUND_WORDS)

    named = [c for c in codes if matrix(names.get(c, ""))]
    pool = named or list(codes)
    best = max(pool, key=lambda c: (weights.get(c, 0.0), -codes.index(c)))
    return int(best), ("name" if named else "abundance")


def check_facies_variogram(vario, what: str = "The facies variogram") -> None:
    """Refuse a gaussian variogram with (almost) no nugget for a facies field.

    Its correlation between neighbouring well cells is so close to 1 that the truncated
    Gaussian values at the wells cannot be sampled: checked against exact rejection
    sampling, the Gibbs sampler is still off by more than 1 standard deviation after 200
    sweeps without a nugget and by 0.3 - 0.5 with a nugget of 0.01; with 0.05 it agrees
    within 0.02 once converged."""
    if any(st.type == "gaussian" for st in vario.structures) and vario.nugget < GAUSSIAN_MIN_NUGGET:
        raise ModelingError(
            f"{what} is gaussian with a nugget below {GAUSSIAN_MIN_NUGGET}: the Gaussian values behind the facies "
            f"at the wells cannot be sampled reliably with so smooth a field. Use a nugget of at least "
            f"{GAUSSIAN_MIN_NUGGET}, or a spherical or exponential model."
        )


def n_fields(n_codes: int, rule: str) -> int:
    return 1 if rule == "ordered" else max(n_codes - 1, 1)


def data_bounds(index: np.ndarray, bk: np.ndarray, t: np.ndarray, rule: str, level: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Interval ``[lo, hi]`` the Gaussian field ``level`` must lie in at each well cell,
    and the mask of well cells that constrain this field."""
    n = len(index)
    lo, hi = np.full(n, -np.inf), np.full(n, np.inf)
    if rule == "ordered":
        upper = index < t.shape[1]
        lower = index > 0
        hi[upper] = t[bk[upper], index[upper]]
        lo[lower] = t[bk[lower], index[lower] - 1]
        return lo, hi, np.ones(n, dtype=bool)
    use = index >= level
    is_level = index == level
    hi[is_level] = t[bk[is_level], level]
    above = index > level
    lo[above] = t[bk[above], level]
    return lo, hi, use


def truncate(fields: list[np.ndarray], t: np.ndarray, rule: str) -> np.ndarray:
    """Facies index (0..n_codes-1, int16) from Gaussian fields shaped (..., nk)."""
    n_codes = t.shape[1] + 1
    if rule == "ordered":
        z = fields[0]
        return (z[..., None] > t).sum(axis=-1).astype(np.int16)
    out = np.full(fields[0].shape, n_codes - 1, dtype=np.int16)
    for level in range(n_codes - 2, -1, -1):  # earlier levels take precedence: write them last
        out[fields[level] < t[:, level]] = level
    return out


# ------------------------------------------------- truncated multivariate normal
def _truncated_normal(a: float, b: float, u: float) -> float:
    """One draw from N(0, 1) restricted to [a, b] by inverse CDF in log space
    (stable far out in the tails)."""
    if a >= b:
        return a
    if a > 0:
        return -_truncated_normal(-b, -a, 1.0 - u)
    la, lb = (log_ndtr(a) if a > -math.inf else -math.inf), (log_ndtr(b) if b < math.inf else 0.0)
    e = math.exp(la - lb) if la > -math.inf else 0.0
    x = float(ndtri_exp(lb + math.log(e + min(max(u, 1e-12), 1 - 1e-12) * (1.0 - e))))
    return min(max(x, a), b)


class _Chain:
    """One Gibbs chain for ``y ~ N(0, L L')`` restricted to ``lo <= y <= hi``, run on the
    whitened variables ``w`` (``y = L w``)."""

    def __init__(self, chol: np.ndarray, lo: np.ndarray, hi: np.ndarray, rng: np.random.Generator):
        self.L, self.lo, self.hi, self.rng = chol, lo, hi, rng
        n = len(lo)
        self.w = np.zeros(n)
        u = rng.random(n)
        for i in range(n):  # sequential start: y_i | y_1..y_{i-1}, truncated (always feasible)
            m = float(chol[i, :i] @ self.w[:i])
            d = chol[i, i]
            self.w[i] = _truncated_normal((lo[i] - m) / d, (hi[i] - m) / d, u[i])
        self.y = chol @ self.w
        self.trace: list[np.ndarray] = []
        self._lt: np.ndarray | None = None

    def sweeps(self, m: int, kernel=None) -> None:
        """``m`` sweeps: the compiled kernel when given (same draws, same arithmetic), else :meth:`sweep`."""
        if kernel is None:
            for _ in range(m):
                self.sweep()
            return
        if self._lt is None:  # column j of L as a contiguous row: the kernel walks down columns
            self._lt = np.ascontiguousarray(self.L.T, dtype=np.float64)
        u = self.rng.random((m, len(self.lo)))  # the same stream as m calls of rng.random(n)
        trace = np.empty((m, len(self.lo)))
        kernel(self._lt, self.lo, self.hi, self.w, self.y, u, trace)
        self.trace.extend(trace)

    def sweep(self) -> None:
        chol, lo, hi, w, y = self.L, self.lo, self.hi, self.w, self.y
        u = self.rng.random(len(lo))
        for j in range(len(lo)):
            col = chol[j:, j]
            base = y[j:] - col * w[j]
            with np.errstate(divide="ignore", invalid="ignore"):
                a = (lo[j:] - base) / col
                b = (hi[j:] - base) / col
            pos, neg = col > 0, col < 0
            lower = max(float(a[pos].max(initial=-np.inf)), float(b[neg].max(initial=-np.inf)))
            upper = min(float(b[pos].min(initial=np.inf)), float(a[neg].min(initial=np.inf)))
            w[j] = _truncated_normal(min(lower, w[j]), max(upper, w[j]), u[j])
            y[j:] = base + col * w[j]
        self.trace.append(y.copy())


def potential_scale_reduction(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Gelman-Rubin R-hat per variable from two chains ``(m, n)`` (second halves): ~1 when the
    chains have forgotten their different starts, >> 1 when they are stuck apart."""
    m = a.shape[0]
    if m < 2:
        return np.full(a.shape[1], np.inf)
    within = 0.5 * (a.var(axis=0, ddof=1) + b.var(axis=0, ddof=1))
    between = m * np.var(np.stack([a.mean(axis=0), b.mean(axis=0)]), axis=0, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.sqrt(((m - 1) / m * within + between / m) / within)
    return np.where(within > 0, r, np.where(between > 0, np.inf, 1.0))


def sample_truncated(chol: np.ndarray, lo: np.ndarray, hi: np.ndarray, rng: np.random.Generator, sweeps: int = 20,
                     diagnostics: dict | None = None) -> np.ndarray:
    """A draw of ``y ~ N(0, L L')`` subject to ``lo <= y <= hi``.

    Two Gibbs chains over the whitened variables ``w`` (``y = L w``), each started from its
    own sequential draw ``y_i | y_1..y_{i-1}`` truncated to its interval (always feasible):
    each ``w_j`` is redrawn from N(0, 1) restricted to the interval that keeps every
    constraint satisfied. Updating in ``w`` mixes far better than updating ``y`` one at a time
    when the data are strongly correlated, as cells along a well are.

    Convergence: after ``sweeps`` sweeps (at least :data:`MIN_SWEEPS`) the Gelman-Rubin
    R-hat of every variable is computed from the second halves of the two chains; while its
    maximum exceeds :data:`RHAT_LIMIT` the number of sweeps is doubled, up to
    :data:`MAX_SWEEPS`. The state of the first chain is returned; ``diagnostics`` (a dict)
    receives ``sweeps`` (requested), ``sweepsRun``, ``rhatMax``, ``rhatMedian`` and
    ``converged``.
    """
    from .. import kernels

    sweeps = max(int(sweeps), MIN_SWEEPS)
    kernel = kernels.get("gibbs_sweeps")  # None: numpy sweeps (off, not installed, or still compiling)
    lo, hi = np.ascontiguousarray(lo, dtype=np.float64), np.ascontiguousarray(hi, dtype=np.float64)
    chains = [_Chain(chol, lo, hi, rng), _Chain(chol, lo, hi, np.random.default_rng(rng.integers(2**63)))]
    run, target = 0, sweeps
    while True:
        if run < target:  # each chain has its own generator: running them one after the other, or at once, draws the same numbers
            m = target - run
            if kernel is not None:
                kernels.run_parallel([lambda c=c: c.sweeps(m, kernel) for c in chains])
            else:
                for c in chains:
                    c.sweeps(m)
            run = target
        half = run // 2
        r = potential_scale_reduction(np.array(chains[0].trace[half:]), np.array(chains[1].trace[half:]))
        rmax = float(np.max(r)) if r.size else 1.0
        if rmax <= RHAT_LIMIT or target >= MAX_SWEEPS:
            break
        target = min(2 * target, MAX_SWEEPS)
    if diagnostics is not None:
        diagnostics.update({
            "sweeps": sweeps, "sweepsRun": run, "rhatMax": rmax,
            "rhatMedian": float(np.median(r)) if r.size else 1.0, "converged": bool(rmax <= RHAT_LIMIT),
        })
    return np.clip(chains[0].y, lo, hi)
