"""Well trajectories: stations (MD, X, Y, TVDSS) and interpolation onto log samples.

Sources, in the order the project loader prefers them:

1. positions carried by the log file itself (RMS wells, CSV with X/Y/TVDSS);
2. a position table (md, x, y, tvdss | tvd);
3. a deviation survey (md, inclination, azimuth) -> minimum curvature from the
   wellhead x, y and KB;
4. the coordinates of the well picks used as sparse control points
   (approximate: the path is straight between picks);
5. a vertical well below the wellhead.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Trajectory:
    md: np.ndarray
    x: np.ndarray
    y: np.ndarray
    tvdss: np.ndarray
    method: str  # 'log file' | 'position table' | 'survey (minimum curvature)' | 'approximated from picks' | 'vertical'

    def __post_init__(self):
        md = np.asarray(self.md, dtype=float)
        order = np.argsort(md, kind="stable")
        md = md[order]
        keep = np.r_[True, np.diff(md) > 1e-9]
        sel = order[keep]
        self.md = md[keep]
        self.x = np.asarray(self.x, dtype=float)[sel]
        self.y = np.asarray(self.y, dtype=float)[sel]
        self.tvdss = np.asarray(self.tvdss, dtype=float)[sel]

    @property
    def approximate(self) -> bool:
        return self.method in ("approximated from picks", "vertical")

    def interpolate(self, md: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """X, Y, TVDSS at ``md``: linear between stations, straight-line extrapolation
        beyond the ends along the first / last segment (vertical for a single station)."""
        md = np.asarray(md, dtype=float)
        if self.md.size == 0:
            return tuple(np.full(md.shape, np.nan) for _ in range(3))  # type: ignore[return-value]
        out = [np.interp(md, self.md, v) for v in (self.x, self.y, self.tvdss)]
        for end in ("top", "base"):
            if end == "top":
                sel = md < self.md[0]
                i0, i1 = 0, 1
            else:
                sel = md > self.md[-1]
                i0, i1 = -2, -1
            if not sel.any():
                continue
            d = _direction(self, i0, i1)
            ref = 0 if end == "top" else -1
            dm = md[sel] - self.md[ref]
            out[0][sel] = self.x[ref] + d[0] * dm
            out[1][sel] = self.y[ref] + d[1] * dm
            out[2][sel] = self.tvdss[ref] + d[2] * dm
        return out[0], out[1], out[2]

    def max_inclination(self, step: float = 10.0) -> float | None:
        """Largest inclination from vertical (degrees), on stations resampled every ``step`` m."""
        if self.md.size < 2:
            return 0.0 if self.md.size else None
        md = np.arange(self.md[0], self.md[-1] + step, step)
        md = md[md <= self.md[-1]]
        if md.size < 2:
            md = self.md
        x, y, z = self.interpolate(md)
        dh = np.hypot(np.diff(x), np.diff(y))
        dz = np.diff(z)
        ok = (dh > 0) | (dz != 0)
        if not ok.any():
            return 0.0
        return float(np.degrees(np.max(np.arctan2(dh[ok], np.abs(dz[ok])))))


def _direction(t: Trajectory, i0: int, i1: int) -> np.ndarray:
    """Unit-per-metre-MD direction of a segment; vertical if undefined."""
    if t.md.size < 2:
        return np.array([0.0, 0.0, 1.0])
    dmd = t.md[i1] - t.md[i0]
    d = np.array([t.x[i1] - t.x[i0], t.y[i1] - t.y[i0], t.tvdss[i1] - t.tvdss[i0]]) / dmd
    n = np.linalg.norm(d)
    if not np.isfinite(n) or n == 0:
        return np.array([0.0, 0.0, 1.0])
    return d / n if n > 1 else d


def minimum_curvature(
    md: np.ndarray, inc_deg: np.ndarray, azi_deg: np.ndarray, x0: float, y0: float, kb: float
) -> Trajectory:
    """Positions from a deviation survey by the minimum-curvature method.

    ``md`` is measured from the depth reference at elevation ``kb`` above MSL,
    so a station at MD 0 is at TVDSS = -kb. If the survey starts below MD 0
    the hole is assumed vertical down to the first station. Azimuth is
    clockwise from grid north (convergence/declination are not applied).
    """
    md = np.asarray(md, dtype=float)
    inc = np.radians(np.asarray(inc_deg, dtype=float))
    azi = np.radians(np.asarray(azi_deg, dtype=float))
    ok = np.isfinite(md) & np.isfinite(inc) & np.isfinite(azi)
    md, inc, azi = md[ok], inc[ok], azi[ok]
    order = np.argsort(md)
    md, inc, azi = md[order], inc[order], azi[order]
    if md.size == 0 or md[0] > 0:
        md = np.r_[0.0, md]
        inc = np.r_[0.0, inc]
        azi = np.r_[0.0, azi]
    dmd = np.diff(md)
    i1, i2, a1, a2 = inc[:-1], inc[1:], azi[:-1], azi[1:]
    cos_dl = np.cos(i2 - i1) - np.sin(i1) * np.sin(i2) * (1 - np.cos(a2 - a1))
    dl = np.arccos(np.clip(cos_dl, -1.0, 1.0))
    # A dogleg of ~180 deg over one interval (antiparallel stations) is not a drillable path;
    # tan(dl/2) would blow up and turn rounding noise into tens of metres. Cap it at 179 deg.
    dl = np.minimum(dl, np.radians(179.0))
    with np.errstate(invalid="ignore", divide="ignore"):
        rf = np.where(dl > 1e-9, 2 / dl * np.tan(dl / 2), 1.0)
    dn = dmd / 2 * (np.sin(i1) * np.cos(a1) + np.sin(i2) * np.cos(a2)) * rf
    de = dmd / 2 * (np.sin(i1) * np.sin(a1) + np.sin(i2) * np.sin(a2)) * rf
    dv = dmd / 2 * (np.cos(i1) + np.cos(i2)) * rf
    x = x0 + np.r_[0.0, np.cumsum(de)]
    y = y0 + np.r_[0.0, np.cumsum(dn)]
    tvdss = -kb + md[0] + np.r_[0.0, np.cumsum(dv)]
    return Trajectory(md, x, y, tvdss, "survey (minimum curvature)")


def from_control_points(
    md: np.ndarray, x: np.ndarray, y: np.ndarray, tvdss: np.ndarray, x0: float, y0: float, kb: float
) -> Trajectory:
    """Approximate path through pick coordinates (straight between picks), from the wellhead.

    Points that would need the hole to move further than the MD difference
    (inconsistent picks) are dropped; repeated MDs are averaged.
    """
    pts = np.column_stack([md, x, y, tvdss]).astype(float)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    pts = pts[np.argsort(pts[:, 0], kind="stable")]
    if pts.size:
        uniq, inv = np.unique(pts[:, 0], return_inverse=True)
        pts = np.column_stack([uniq] + [np.bincount(inv, pts[:, j]) / np.bincount(inv) for j in (1, 2, 3)])
    kept = [np.array([0.0, x0, y0, -kb])]
    for p in pts:
        last = kept[-1]
        dmd = p[0] - last[0]
        if dmd <= 0:
            continue
        dist = np.linalg.norm(p[1:] - last[1:])
        if dist > dmd * 1.02 + 1.0:  # needs more hole than drilled: inconsistent pick
            continue
        kept.append(p)
    a = np.array(kept)
    return Trajectory(a[:, 0], a[:, 1], a[:, 2], a[:, 3], "approximated from picks")


def vertical(x0: float, y0: float, kb: float) -> Trajectory:
    return Trajectory(np.array([0.0, 1.0]), np.array([x0, x0]), np.array([y0, y0]), np.array([-kb, 1.0 - kb]), "vertical")


def simplify_path(x: np.ndarray, y: np.ndarray, z: np.ndarray, tolerance: float, keep: np.ndarray | None = None) -> np.ndarray:
    """Indices of a 3D polyline simplified with Ramer-Douglas-Peucker.

    Always keeps the first and last point and every index flagged in ``keep``.
    """
    if len(x) <= 2:
        return np.arange(len(x))
    return np.flatnonzero(simplification_levels(x, y, z, keep, floor=max(float(tolerance), 0.0)) > tolerance)


def simplification_levels(
    x: np.ndarray, y: np.ndarray, z: np.ndarray, keep: np.ndarray | None = None, floor: float = 0.0
) -> np.ndarray:
    """For every point, the largest tolerance at which Ramer-Douglas-Peucker still keeps it.

    ``simplify_path(..., tolerance)`` is exactly ``flatnonzero(levels > tolerance)``: RDP always
    splits a segment at its farthest point, so the recursion is the same for every tolerance
    and only stops earlier for a larger one; a point survives when its own split distance and
    those of all the segments above it exceed the tolerance. Computing the levels once lets a
    caller search for the tolerance that meets a point budget without re-running RDP. The
    first and last point and those flagged in ``keep`` get +inf; points never split -inf.

    Segments are not split below ``floor`` (the smallest tolerance the caller will ask for):
    the levels are exact for every tolerance >= ``floor``, and a densely sampled straight
    hole is not split down to every sample.
    """
    n = len(x)
    level = np.full(n, -np.inf)
    level[0] = level[-1] = np.inf
    if keep is not None:
        level[np.asarray(keep, dtype=bool)] = np.inf
    if n <= 2:
        return level
    pts = np.column_stack([x, y, z]).astype(float)
    anchors = np.flatnonzero(np.isinf(level) & (level > 0))
    stack = [(int(a), int(b), np.inf) for a, b in zip(anchors[:-1], anchors[1:])]
    while stack:
        i0, i1, cap = stack.pop()
        if i1 - i0 < 2:
            continue
        seg = pts[i1] - pts[i0]
        seg_len = np.linalg.norm(seg)
        rel = pts[i0 + 1 : i1] - pts[i0]
        if seg_len == 0:
            d = np.linalg.norm(rel, axis=1)
        else:
            u = seg / seg_len
            # |rel x u|, written out as numpy's cross product computes it (same rounding)
            c0 = rel[:, 1] * u[2] - rel[:, 2] * u[1]
            c1 = rel[:, 2] * u[0] - rel[:, 0] * u[2]
            c2 = rel[:, 0] * u[1] - rel[:, 1] * u[0]
            d = np.sqrt(c0 * c0 + c1 * c1 + c2 * c2)
        d = np.nan_to_num(d, nan=0.0)
        j = int(np.argmax(d))
        if d[j] > floor:
            k = i0 + 1 + j
            level[k] = min(float(d[j]), cap)
            stack.append((i0, k, level[k]))
            stack.append((k, i1, level[k]))
    return level
