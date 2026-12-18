"""The simulation box ("simbox") of one grid interval.

Geostatistical algorithms want a regular lattice with a stationary covariance.
A corner-point grid is neither: cells are rotated, sheared, faulted and their
thickness varies. The industry answer (Petrel's "simbox", RMS's "simulation
box") is to run the algorithm in the **index space of one zone**: cell
``(i, j, k)`` sits at ``(i * dx, j * dy, k * dz)`` where ``dx, dy`` are the
typical lateral cell sizes and ``dz`` the average layer thickness of the zone.
Layers follow the stratigraphy, so "horizontal" correlation follows the beds
(also across faults and along dipping or folded layers), which is what the
depositional continuity looked like before deformation.

What is lost, and stated in docs/modeling.md: lateral distances are measured
with one average cell size (grids with strongly varying cell size are
distorted), vertical distances with one average layer thickness (where the
zone is thinner than average the model's vertical range is compressed in
metres), and cells juxtaposed across a fault are treated as distant or close
purely by their indices.

Azimuths stay geographic: the box stores the mean map direction of its +I and
+J axes, so a variogram azimuth (degrees clockwise from north) is honoured on
rotated and left-handed grids alike.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class SimBox:
    """A regular index-space lattice standing in for the cells of one grid interval.

    The box is cropped laterally to the bounding box of the columns that have
    an active cell in the interval; ``offset`` is the grid index of box cell
    ``(0, 0, 0)``. All indices are 0-based.
    """

    shape: tuple[int, int, int]  # (ni, nj, nk) cells
    dx: float  # metres per I step (median I-edge length of the active cells)
    dy: float  # metres per J step
    dz: float  # metres per K step (mean thickness of the active cells)
    ui: tuple[float, float]  # unit map vector (east, north) of +I
    uj: tuple[float, float]  # unit map vector (east, north) of +J
    offset: tuple[int, int, int] = (0, 0, 0)
    active: np.ndarray | None = None  # bool (ni, nj, nk); None = all active
    name: str | None = None
    thickness: dict | None = None  # column-thickness spread, for the "what is lost" read-out

    def __post_init__(self) -> None:
        if self.active is None:
            self.active = np.ones(self.shape, dtype=bool)

    @property
    def n_cells(self) -> int:
        return int(np.prod(self.shape))

    @property
    def n_active(self) -> int:
        return int(self.active.sum())

    @property
    def i_azimuth(self) -> float:
        """Map direction of the +I axis, degrees clockwise from north."""
        return math.degrees(math.atan2(self.ui[0], self.ui[1])) % 360.0

    @property
    def extent(self) -> tuple[float, float, float]:
        """Box size in metres along I, J, K."""
        return self.shape[0] * self.dx, self.shape[1] * self.dy, self.shape[2] * self.dz

    def lag_matrix(self) -> np.ndarray:
        """3x3 matrix taking an index lag (di, dj, dk) to (east, north, down) metres."""
        return np.array(
            [
                [self.dx * self.ui[0], self.dy * self.uj[0], 0.0],
                [self.dx * self.ui[1], self.dy * self.uj[1], 0.0],
                [0.0, 0.0, self.dz],
            ]
        )

    def to_box(self, i, j, k) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Grid indices -> box indices."""
        return (np.asarray(i) - self.offset[0], np.asarray(j) - self.offset[1], np.asarray(k) - self.offset[2])

    def info(self) -> dict:
        """JSON summary (``SimBoxInfo`` in types.modeling.ts)."""
        o = self.offset
        return {
            "zone": self.name,
            "dimensions": list(self.shape),
            "nCells": self.n_cells,
            "nActive": self.n_active,
            "iRange": [o[0] + 1, o[0] + self.shape[0]],
            "jRange": [o[1] + 1, o[1] + self.shape[1]],
            "kRange": [o[2] + 1, o[2] + self.shape[2]],
            "dx": self.dx, "dy": self.dy, "dz": self.dz,
            "extent": list(self.extent),
            "iAzimuth": self.i_azimuth,
            "jAzimuth": math.degrees(math.atan2(self.uj[0], self.uj[1])) % 360.0,
            "thickness": self.thickness,
        }


def box_from_grid(model, k0: int, k1: int, name: str | None = None) -> SimBox:
    """Build the simbox of layers ``[k0, k1)`` of a :class:`~logatlas.grid.model.GridModel`.

    Lateral cell sizes are the medians of the cells' I- and J-edge lengths; the
    axis directions are the means of the edge vectors (robust to local
    distortion); ``dz`` is the mean thickness of the active cells.
    """
    from ..grid.model import GridError

    act = model.active[:, :, k0:k1]
    cols = act.any(axis=2)
    if not cols.any():
        raise GridError("The selected interval has no active cells.")
    ii = np.flatnonzero(cols.any(axis=1))
    jj = np.flatnonzero(cols.any(axis=0))
    i0, i1, j0, j1 = int(ii[0]), int(ii[-1]) + 1, int(jj[0]), int(jj[-1]) + 1
    sl = (slice(i0, i1), slice(j0, j1), slice(k0, k1))
    active = np.ascontiguousarray(model.active[sl])
    x, y = model.X[sl][active].astype(np.float64), model.Y[sl][active].astype(np.float64)

    def edge(c: np.ndarray, pairs) -> np.ndarray:
        return sum(c[:, b] - c[:, a] for a, b in pairs) / len(pairs)

    i_pairs, j_pairs = ((0, 1), (2, 3), (4, 5), (6, 7)), ((0, 2), (1, 3), (4, 6), (5, 7))
    ex, ey = edge(x, i_pairs), edge(y, i_pairs)
    fx, fy = edge(x, j_pairs), edge(y, j_pairs)

    def unit(vx: np.ndarray, vy: np.ndarray, fallback: tuple[float, float]) -> tuple[float, float]:
        mx, my = float(vx.mean()), float(vy.mean())
        norm = math.hypot(mx, my)
        return (mx / norm, my / norm) if norm > 0 else fallback

    dz = model.dz[sl][active]
    dz = dz[dz > 0]
    col_t = np.where(active, model.dz[sl], 0).sum(axis=2)[active.any(axis=2)]
    full = active.all(axis=2)[active.any(axis=2)]
    t = col_t[full] if full.any() else col_t
    p10, p50, p90 = (float(v) for v in np.percentile(t, [10, 50, 90]))
    return SimBox(
        shape=(i1 - i0, j1 - j0, k1 - k0),
        dx=float(np.median(np.hypot(ex, ey))) or 1.0,
        dy=float(np.median(np.hypot(fx, fy))) or 1.0,
        dz=float(dz.mean()) if dz.size else 1.0,
        ui=unit(ex, ey, (1.0, 0.0)),
        uj=unit(fx, fy, (0.0, 1.0)),
        offset=(i0, j0, k0),
        active=active,
        name=name,
        thickness={"mean": float(t.mean()), "p10": p10, "p50": p50, "p90": p90},
    )
