"""Map interpolation of one-value-per-well data: kriging, IDW, nearest, trend.

Pure numpy/scipy. Grid convention (also documented in types.spatial.ts):
``x0, y0`` is the CENTRE of the south-west (first) cell; arrays are shaped
``(ny, nx)``, row ``j`` at ``y = y0 + j*dy`` (row 0 = south), column ``i`` at
``x = x0 + i*dx``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import linalg
from scipy.spatial import ConvexHull, QhullError, cKDTree

from .variogram import GAUSSIAN_MIN_NUGGET, VariogramModel


# ------------------------------------------------------------------- grid
MAX_GRID_CELLS = 4_000_000


@dataclass
class GridSpec:
    x0: float  # centre of the first (south-west) cell
    y0: float
    dx: float
    dy: float
    nx: int
    ny: int

    def to_dict(self) -> dict:
        return {"x0": self.x0, "y0": self.y0, "dx": self.dx, "dy": self.dy, "nx": self.nx, "ny": self.ny}

    def nodes(self) -> tuple[np.ndarray, np.ndarray]:
        """Flattened node coordinates in row-major (ny, nx) order."""
        gx = self.x0 + self.dx * np.arange(self.nx)
        gy = self.y0 + self.dy * np.arange(self.ny)
        xx, yy = np.meshgrid(gx, gy)
        return xx.ravel(), yy.ravel()


def make_grid(
    x, y, nx: int | None = None, ny: int | None = None, cell_size: float | None = None,
    padding: float | None = None, max_cells: int = 100,
) -> GridSpec:
    """Regular grid covering the data extent plus ``padding`` metres on each side.

    Priority: ``cell_size`` (square cells); else both ``nx`` and ``ny`` (exact
    counts, cells may be rectangular); else one of them (square cells, the
    other count follows from the aspect ratio); else ``max_cells`` along the
    longer side. Default padding is 10 % of the longer extent (>= 100 m).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    xmin, xmax, ymin, ymax = float(np.min(x)), float(np.max(x)), float(np.min(y)), float(np.max(y))
    longest = max(xmax - xmin, ymax - ymin)
    if padding is None:
        padding = max(0.1 * longest, 100.0)
    xmin, xmax, ymin, ymax = xmin - padding, xmax + padding, ymin - padding, ymax + padding
    w, h = xmax - xmin, ymax - ymin
    if nx and ny and cell_size is None:  # exact cell counts: cells may be rectangular
        gnx, gny = int(nx), int(ny)
        cx, cy = w / gnx, h / gny
        if gnx * gny > MAX_GRID_CELLS:
            raise ValueError("requested grid is too large (> 4 million cells)")
        return GridSpec(xmin + cx / 2, ymin + cy / 2, cx, cy, gnx, gny)
    if cell_size is None:
        cell_size = w / int(nx) if nx else h / int(ny) if ny else max(w, h) / max_cells
    cell_size = float(cell_size)
    if not cell_size > 0:
        raise ValueError("grid cell size must be positive")
    gnx = int(nx) if nx else max(1, int(math.ceil(w / cell_size - 1e-9)))
    gny = int(ny) if ny else max(1, int(math.ceil(h / cell_size - 1e-9)))
    if gnx * gny > MAX_GRID_CELLS:
        raise ValueError("requested grid is too large (> 4 million cells)")
    # centre the grid on the padded extent
    x0 = (xmin + xmax) / 2 - (gnx - 1) * cell_size / 2
    y0 = (ymin + ymax) / 2 - (gny - 1) * cell_size / 2
    return GridSpec(x0, y0, cell_size, cell_size, gnx, gny)


def convex_hull(x, y) -> np.ndarray | None:
    """Hull vertices (counter-clockwise, shape (k, 2)) or None when degenerate."""
    pts = np.column_stack([np.asarray(x, float), np.asarray(y, float)])
    pts = np.unique(pts, axis=0)
    if len(pts) < 3:
        return None
    try:
        hull = ConvexHull(pts)
    except QhullError:
        return None
    return pts[hull.vertices]


def hull_area(x, y) -> float:
    """Convex-hull area in m^2 (0 for fewer than 3 non-collinear points)."""
    v = convex_hull(x, y)
    if v is None:
        return 0.0
    xs, ys = v[:, 0], v[:, 1]
    return float(0.5 * abs(np.dot(xs, np.roll(ys, -1)) - np.dot(ys, np.roll(xs, -1))))


def _distance_to_hull(px, py, hull: np.ndarray) -> np.ndarray:
    """Distance from points to a convex polygon (0 inside)."""
    a = hull
    b = np.roll(hull, -1, axis=0)
    ex, ey = b[:, 0] - a[:, 0], b[:, 1] - a[:, 1]
    rx = px[:, None] - a[None, :, 0]
    ry = py[:, None] - a[None, :, 1]
    inside = np.all(ex[None, :] * ry - ey[None, :] * rx >= -1e-9, axis=1)  # CCW: left of every edge
    t = np.clip((rx * ex + ry * ey) / np.maximum(ex * ex + ey * ey, 1e-300), 0, 1)
    d = np.hypot(rx - t * ex, ry - t * ey).min(axis=1)
    return np.where(inside, 0.0, d)


def map_mask(grid: GridSpec, x, y, max_distance: float | None = None, hull_margin: float | None = None) -> np.ndarray:
    """Boolean (ny, nx) mask, True = masked (too far from data / outside hull + margin)."""
    gx, gy = grid.nodes()
    mask = np.zeros(gx.size, dtype=bool)
    if max_distance is not None:
        d, _ = cKDTree(np.column_stack([x, y])).query(np.column_stack([gx, gy]))
        mask |= d > max_distance
    if hull_margin is not None:
        hull = convex_hull(x, y)
        if hull is not None:
            mask |= _distance_to_hull(gx, gy, hull) > hull_margin
        else:  # one point or a line of wells: fall back to distance from the points
            d, _ = cKDTree(np.column_stack([x, y])).query(np.column_stack([gx, gy]))
            mask |= d > hull_margin
    return mask.reshape(grid.ny, grid.nx)


# ---------------------------------------------------------- data handling
def merge_coincident(x, y, z, tolerance: float):
    """Average points closer than ``tolerance`` metres (e.g. sidetracks sharing a slot).

    Clusters are the connected components of the "closer than tolerance"
    graph. Returns merged ``x, y, z`` and a list of index groups (one per
    merged point, into the input arrays).
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    z = np.asarray(z, float)
    n = len(x)
    parent = np.arange(n)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if n > 1 and tolerance > 0:
        for i, j in cKDTree(np.column_stack([x, y])).query_pairs(tolerance):
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[max(ri, rj)] = min(ri, rj)
    roots = np.array([find(i) for i in range(n)], dtype=int)
    groups = [np.flatnonzero(roots == r).tolist() for r in dict.fromkeys(roots.tolist())]
    mx = np.array([x[g].mean() for g in groups])
    my = np.array([y[g].mean() for g in groups])
    mz = np.array([z[g].mean() for g in groups])
    return mx, my, mz, groups


class _Scaler:
    """Centre/scale map coordinates so polynomial terms stay well conditioned."""

    def __init__(self, x, y):
        self.cx = float(np.mean(x))
        self.cy = float(np.mean(y))
        span = max(float(np.ptp(x)), float(np.ptp(y)))
        self.s = span / 2 if span > 0 else 1.0

    def __call__(self, x, y):
        return (np.asarray(x, float) - self.cx) / self.s, (np.asarray(y, float) - self.cy) / self.s


def poly_terms(u, v, order: int) -> np.ndarray:
    """Polynomial design matrix: order 0 -> [1]; 1 -> [1,u,v]; 2 -> [1,u,v,u^2,uv,v^2]."""
    u = np.asarray(u, float)
    v = np.asarray(v, float)
    cols = [np.ones_like(u)]
    if order >= 1:
        cols += [u, v]
    if order >= 2:
        cols += [u * u, u * v, v * v]
    return np.column_stack(cols)


def n_terms(order: int) -> int:
    return {0: 1, 1: 3, 2: 6}[order]


# --------------------------------------------------------------- kriging
#: GAUSSIAN_MIN_NUGGET (see .variogram) is enforced on every gaussian model kriged here.

#: Refuse to solve a kriging system whose condition number (2-norm, covariance
#: block expressed as correlation so the number does not depend on units) exceeds
#: this: the solution would be dominated by round-off.
CONDITION_LIMIT = 1e10

#: Kriging weights larger than this in absolute value (anywhere on the map) are
#: reported: they mean strong screening / extrapolation and estimates that
#: overshoot the data range. Well-behaved OK systems stay near 1.
LARGE_WEIGHT = 3.0


def stabilised_model(model: VariogramModel) -> tuple[VariogramModel, str | None]:
    """The model actually kriged with: a gaussian model gets a nugget of at least
    ``GAUSSIAN_MIN_NUGGET`` x sill (the total sill is kept). Returns the model and
    a note when it was changed."""
    if model.type != "gaussian" or model.nugget >= GAUSSIAN_MIN_NUGGET * model.sill:
        return model, None
    new = VariogramModel(
        model.type, GAUSSIAN_MIN_NUGGET * model.sill, model.sill, model.range, model.azimuth, model.ratio
    )
    return new, (
        f"gaussian variogram: nugget raised from {model.nugget:.3g} to {new.nugget:.3g} "
        f"({GAUSSIAN_MIN_NUGGET:.0%} of the sill) - a gaussian model without a nugget makes the kriging system "
        "near-singular and the map oscillate"
    )


class Kriging:
    """Ordinary (trend_order 0) or universal kriging (trend_order 1/2) in dual form.

    The kriging matrix is factorised once; estimates and kriging variances for
    any number of target nodes come from one multi-right-hand-side solve.
    A tiny diagonal regularisation (1e-10 x sill) guards against round-off
    with near-coincident points; exact duplicates must be merged beforehand.
    The estimate honours the data exactly at data locations (also with a
    nugget: the nugget is treated as micro-scale variance, not measurement error).

    Numerical safeguards: a gaussian model is kriged with a nugget of at least
    ``GAUSSIAN_MIN_NUGGET`` x sill (``self.model`` is the model actually used,
    ``self.notes`` says what was changed), and a system whose condition number
    exceeds ``CONDITION_LIMIT`` is refused with a ``ValueError``.
    """

    def __init__(self, x, y, z, model: VariogramModel, trend_order: int = 0):
        self.x = np.asarray(x, float)
        self.y = np.asarray(y, float)
        self.z = np.asarray(z, float)
        model, note = stabilised_model(model)
        self.notes: list[str] = [note] if note else []
        self.model = model
        self.order = int(trend_order)
        n = self.x.size
        p = n_terms(self.order)
        if n < p:
            raise ValueError(f"kriging with trend order {self.order} needs at least {p} points (have {n})")
        self.scaler = _Scaler(self.x, self.y)
        c = model.covariance(model.reduced_distance(self.x[:, None] - self.x[None, :], self.y[:, None] - self.y[None, :]))
        c[np.diag_indices(n)] += 1e-10 * model.sill
        f = poly_terms(*self.scaler(self.x, self.y), self.order)
        k = np.zeros((n + p, n + p))
        k[:n, :n] = c
        k[:n, n:] = f
        k[n:, :n] = f.T
        self.K = k
        kn = k.copy()
        kn[:n, :n] /= model.sill
        self.condition = float(np.linalg.cond(kn))
        if not self.condition <= CONDITION_LIMIT:
            raise ValueError(
                f"the kriging system is numerically singular (condition number {self.condition:.1e}): the variogram "
                "model is too continuous for this well configuration, or wells nearly coincide. Add a nugget, "
                "shorten the range or merge close wells (mergeDistance)."
            )
        self.lu = linalg.lu_factor(k, check_finite=False)
        self.n, self.p = n, p
        self.max_abs_weight = 0.0  # largest |weight| seen by predict()

    def rhs(self, xo, yo) -> np.ndarray:
        xo = np.asarray(xo, float)
        yo = np.asarray(yo, float)
        c0 = self.model.covariance(self.model.reduced_distance(self.x[:, None] - xo[None, :], self.y[:, None] - yo[None, :]))
        f0 = poly_terms(*self.scaler(xo, yo), self.order).T
        return np.vstack([c0, f0])

    def weights(self, xo, yo) -> np.ndarray:
        """Kriging weights (n, m) for m targets (Lagrange rows dropped)."""
        return linalg.lu_solve(self.lu, self.rhs(xo, yo), check_finite=False)[: self.n]

    def predict(self, xo, yo, chunk: int = 20000) -> tuple[np.ndarray, np.ndarray]:
        """Estimate and kriging standard deviation at the targets."""
        xo = np.asarray(xo, float)
        yo = np.asarray(yo, float)
        est = np.empty(xo.size)
        var = np.empty(xo.size)
        for s in range(0, xo.size, chunk):
            b = self.rhs(xo[s: s + chunk], yo[s: s + chunk])
            sol = linalg.lu_solve(self.lu, b, check_finite=False)
            if sol.size:
                self.max_abs_weight = max(self.max_abs_weight, float(np.abs(sol[: self.n]).max()))
            est[s: s + chunk] = sol[: self.n].T @ self.z
            var[s: s + chunk] = self.model.sill - np.einsum("ij,ij->j", sol, b)
        return est, np.sqrt(np.clip(var, 0, None))

    def leave_one_out(self) -> tuple[np.ndarray, np.ndarray]:
        """Leave-one-out predictions and kriging std by Dubrule's (1983) closed form.

        With A = K^-1: z_i - z*_(-i) = (A [z; 0])_i / A_ii and sigma^2_(-i) = 1 / A_ii,
        identical to re-solving the system n times without point i.
        """
        a = linalg.lu_solve(self.lu, np.eye(self.n + self.p), check_finite=False)
        b = np.concatenate([self.z, np.zeros(self.p)])
        diag = np.diag(a)[: self.n]
        resid = (a @ b)[: self.n] / diag
        return self.z - resid, np.sqrt(np.clip(1.0 / diag - 1e-10 * self.model.sill, 0, None))


# ------------------------------------------------------------ other methods
def idw(x, y, z, xo, yo, power: float = 2.0, neighbours: int | None = None, chunk: int = 20000) -> np.ndarray:
    """Inverse-distance weighting; exact at data points. ``neighbours`` limits to the k nearest."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    z = np.asarray(z, float)
    xo = np.asarray(xo, float)
    yo = np.asarray(yo, float)
    out = np.empty(xo.size)
    if neighbours and neighbours < x.size:
        tree = cKDTree(np.column_stack([x, y]))
        d, idx = tree.query(np.column_stack([xo, yo]), k=int(neighbours))
        with np.errstate(divide="ignore"):
            w = 1.0 / np.maximum(d, 1e-12) ** power
        exact = d[:, 0] < 1e-9
        out = np.sum(w * z[idx], axis=1) / np.sum(w, axis=1)
        out[exact] = z[idx[exact, 0]]
        return out
    for s in range(0, xo.size, chunk):
        d = np.hypot(xo[s: s + chunk, None] - x[None, :], yo[s: s + chunk, None] - y[None, :])
        w = 1.0 / np.maximum(d, 1e-12) ** power
        est = (w @ z) / w.sum(axis=1)
        dmin = d.argmin(axis=1)
        exact = d[np.arange(d.shape[0]), dmin] < 1e-9
        est[exact] = z[dmin[exact]]
        out[s: s + chunk] = est
    return out


def nearest(x, y, z, xo, yo) -> np.ndarray:
    _, idx = cKDTree(np.column_stack([x, y])).query(np.column_stack([xo, yo]))
    return np.asarray(z, float)[idx]


@dataclass
class TrendFit:
    order: int
    coef: np.ndarray  # on scaled coordinates (see poly_terms)
    scaler: _Scaler
    fitted: np.ndarray
    residuals: np.ndarray
    r2: float
    r2_adj: float
    f_stat: float
    p_value: float

    def predict(self, xo, yo) -> np.ndarray:
        return poly_terms(*self.scaler(xo, yo), self.order) @ self.coef

    def gradient(self) -> tuple[float, float] | None:
        """(dz/dx, dz/dy) per metre for an order-1 trend."""
        if self.order != 1:
            return None
        return float(self.coef[1] / self.scaler.s), float(self.coef[2] / self.scaler.s)


def fit_trend(x, y, z, order: int = 1) -> TrendFit:
    """Least-squares polynomial trend surface with an overall F-test.

    The F-test (trend vs a constant) assumes independent, normal residuals. For a
    spatially continuous property they are correlated and the test is
    anti-conservative: it finds "significant" trends in stationary fields
    (Haining 2003, ch. 9; Clifford, Richardson & Hemon 1989).
    """
    from scipy import stats

    x = np.asarray(x, float)
    y = np.asarray(y, float)
    z = np.asarray(z, float)
    p = n_terms(order)
    n = z.size
    if n < p:
        raise ValueError(f"a trend of order {order} needs at least {p} points (have {n})")
    scaler = _Scaler(x, y)
    a = poly_terms(*scaler(x, y), order)
    coef, *_ = np.linalg.lstsq(a, z, rcond=None)
    fitted = a @ coef
    resid = z - fitted
    sse = float(resid @ resid)
    sst = float(np.sum((z - z.mean()) ** 2))
    r2 = 1 - sse / sst if sst > 0 else math.nan
    dof = n - p
    r2_adj = 1 - (1 - r2) * (n - 1) / dof if dof > 0 and math.isfinite(r2) else math.nan
    if dof > 0 and p > 1 and sse > 0 and sst > 0:
        f_stat = ((sst - sse) / (p - 1)) / (sse / dof)
        p_value = float(stats.f.sf(f_stat, p - 1, dof))
    else:
        f_stat, p_value = math.nan, math.nan
    return TrendFit(order, coef, scaler, fitted, resid, r2, r2_adj, float(f_stat), p_value)


def loo_generic(x, y, z, predictor) -> np.ndarray:
    """Leave-one-out predictions with any ``predictor(x, y, z, xo, yo)``."""
    n = len(z)
    out = np.full(n, np.nan)
    if n < 2:
        return out
    idx = np.arange(n)
    for i in range(n):
        keep = idx != i
        out[i] = predictor(x[keep], y[keep], z[keep], x[i: i + 1], y[i: i + 1])[0]
    return out


def cv_summary(observed, predicted, std=None) -> dict:
    """Cross-validation scores. error = predicted - observed."""
    o = np.asarray(observed, float)
    p = np.asarray(predicted, float)
    ok = np.isfinite(o) & np.isfinite(p)
    e = p[ok] - o[ok]
    out = {"n": int(ok.sum()), "me": None, "rmse": None, "mae": None, "r": None, "msse": None}
    if not ok.any():
        return out
    out["me"] = float(e.mean())
    out["rmse"] = float(np.sqrt(np.mean(e * e)))
    out["mae"] = float(np.mean(np.abs(e)))
    if ok.sum() > 2 and np.std(o[ok]) > 0 and np.std(p[ok]) > 0:
        out["r"] = float(np.corrcoef(o[ok], p[ok])[0, 1])
    if std is not None:
        s = np.asarray(std, float)[ok]
        good = s > 0
        if good.any():
            out["msse"] = float(np.mean((e[good] / s[good]) ** 2))
    return out
