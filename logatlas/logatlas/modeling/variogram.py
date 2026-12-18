"""3D variogram model of a standardised (unit-sill) variable in the simbox.

Conventions - the same as :mod:`logatlas.analysis.variogram`, which the rest of
the app uses, and as GSLIB / Petrel / RMS:

* The variable is in normal-score space, so the **total sill is 1**:
  ``nugget + sum(structure sills) = 1``. ``nugget`` is a fraction of the sill.
* Ranges are **practical ranges** in metres: the distance at which a structure
  reaches its sill (spherical) or 95 % of it (exponential ``1 - exp(-3h/a)``,
  gaussian ``1 - exp(-3h^2/a^2)``).
* ``majorRange`` is the range along ``azimuth`` (degrees clockwise from north,
  the direction of greatest continuity), ``minorRange`` the range
  perpendicular to it within the layers, ``verticalRange`` the range across
  the layers (simbox metres: layers x average layer thickness).
* ``dip`` (degrees, default 0) plunges the major axis below the layer plane in
  the azimuth direction. The simbox already follows the layering, so a
  non-zero dip is rarely wanted; it is here because it is free.

The geometric anisotropy of each structure is one linear map: a lag vector
``h = (east, north, down)`` in metres has reduced distance ``r = |R h|`` and
the structure contributes ``sill * (1 - structure(r))``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..analysis.variogram import MODEL_TYPES, structure
from .simbox import SimBox


class ModelingError(ValueError):
    """A user-facing problem with modelling input (bad parameter, no data...)."""


@dataclass(frozen=True)
class Structure:
    type: str
    sill: float  # fraction of the total sill
    major: float
    minor: float
    vertical: float
    azimuth: float = 0.0
    dip: float = 0.0

    def reduction(self) -> np.ndarray:
        """3x3 matrix R with reduced distance ``r = |R @ (east, north, down)|``."""
        a, d = math.radians(self.azimuth), math.radians(self.dip)
        sa, ca, sd, cd = math.sin(a), math.cos(a), math.sin(d), math.cos(d)
        return np.array(
            [
                [sa * cd / self.major, ca * cd / self.major, sd / self.major],
                [ca / self.minor, -sa / self.minor, 0.0],
                [-sa * sd / self.vertical, -ca * sd / self.vertical, cd / self.vertical],
            ]
        )

    def to_dict(self) -> dict:
        return {
            "type": self.type, "sill": self.sill, "majorRange": self.major, "minorRange": self.minor,
            "verticalRange": self.vertical, "azimuth": self.azimuth, "dip": self.dip,
        }


def _structure(d: dict, sill: float | None, what: str) -> Structure:
    try:
        s = Structure(
            type=str(d.get("type", "spherical")),
            sill=float(d["sill"] if sill is None else sill),
            major=float(d["majorRange"]),
            minor=float(d["minorRange"] if d.get("minorRange") is not None else d["majorRange"]),
            vertical=float(d["verticalRange"]),
            azimuth=float(d.get("azimuth") or 0.0),
            dip=float(d.get("dip") or 0.0),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelingError(f"{what} needs type, majorRange, verticalRange (and minorRange, azimuth).") from exc
    if s.type not in MODEL_TYPES:
        raise ModelingError(f"Unknown variogram type {s.type!r}; use one of {', '.join(MODEL_TYPES)}.")
    if not (s.major > 0 and s.minor > 0 and s.vertical > 0):
        raise ModelingError("Variogram ranges must be positive.")
    if s.minor > s.major * (1 + 1e-9):
        raise ModelingError("minorRange must not exceed majorRange (turn the azimuth by 90 degrees instead).")
    if not abs(s.dip) < 90:
        raise ModelingError("Variogram dip must be between -90 and 90 degrees.")
    return s


@dataclass(frozen=True)
class Variogram:
    """Nugget + one or more nested structures, total sill 1. Hashable (cache key)."""

    nugget: float
    structures: tuple[Structure, ...]

    @classmethod
    def from_dict(cls, d: dict | None) -> "Variogram":
        """Parse ``VariogramParams`` (types.modeling.ts): the flat fields describe the
        first structure; ``nested`` lists further structures with their sill fractions."""
        if not isinstance(d, dict):
            raise ModelingError("A variogram model is required (type, nugget, majorRange, minorRange, verticalRange, azimuth).")
        try:
            nugget = float(d.get("nugget") or 0.0)
        except (TypeError, ValueError) as exc:
            raise ModelingError("The variogram nugget must be a number between 0 and 1.") from exc
        nested = [_structure(n, None, "A nested variogram structure") for n in d.get("nested") or []]
        if any(n.sill <= 0 for n in nested):
            raise ModelingError("Nested variogram structures need a positive sill fraction.")
        first_sill = 1.0 - nugget - sum(n.sill for n in nested)
        if not 0 <= nugget < 1 or first_sill <= 1e-9:
            raise ModelingError(
                "Nugget and nested sills are fractions of a total sill of 1 and must leave a positive "
                "sill for the first structure."
            )
        return cls(nugget, (_structure(d, first_sill, "The variogram"), *nested))

    def to_dict(self) -> dict:
        first, *rest = self.structures
        out = {k: v for k, v in first.to_dict().items() if k != "sill"}
        return {**out, "nugget": self.nugget, "nested": [s.to_dict() for s in rest]}

    # ------------------------------------------------------------ evaluation
    def correlation(self, lag: np.ndarray) -> np.ndarray:
        """Correlogram rho(h) for lag vectors ``(..., 3)`` = (east, north, down) metres.

        ``rho(0) = 1``; just off the origin it drops by the nugget.
        """
        lag = np.asarray(lag, dtype=float)
        rho = np.zeros(lag.shape[:-1])
        for s in self.structures:
            r = np.linalg.norm(lag @ s.reduction().T, axis=-1)
            rho += s.sill * (1.0 - structure(s.type, r, 1.0))
        return np.where((lag == 0).all(axis=-1), 1.0, rho)

    def gamma(self, lag: np.ndarray) -> np.ndarray:
        """Variogram ``1 - rho(h)`` (0 at h = 0)."""
        return 1.0 - self.correlation(lag)

    def lattice_correlation(self, box: SimBox, di: np.ndarray, dj: np.ndarray, dk: np.ndarray) -> np.ndarray:
        """rho on the outer product of index lags ``di x dj x dk`` (1D arrays) -> 3D array."""
        lm = box.lag_matrix()
        rho = np.zeros((di.size, dj.size, dk.size))
        for s in self.structures:
            m = s.reduction() @ lm  # index lag -> reduced coordinates
            r2 = np.zeros_like(rho)
            for row in m:
                r2 += (row[0] * di[:, None, None] + row[1] * dj[None, :, None] + row[2] * dk[None, None, :]) ** 2
            rho += s.sill * (1.0 - structure(s.type, np.sqrt(r2), 1.0))
        zero = (di[:, None, None] == 0) & (dj[None, :, None] == 0) & (dk[None, None, :] == 0)
        rho[zero] = 1.0
        return rho

    def reach(self, box: SimBox, tolerance: float = 1e-3) -> tuple[int, int, int]:
        """Cells along I, J, K beyond which the correlation is below ``tolerance``
        whatever the other lag components are (the half-widths of the bounding
        box of the correlation ellipsoid). This is the padding the periodic
        FFT lattice needs so that wrap-around images are uncorrelated."""
        lm = box.lag_matrix()
        out = np.zeros(3)
        for s in self.structures:
            if s.type == "spherical":
                f = 1.0
            elif s.type == "exponential":
                f = -math.log(tolerance) / 3.0
            else:  # gaussian
                f = math.sqrt(-math.log(tolerance) / 3.0)
            m = s.reduction() @ lm
            out = np.maximum(out, f * np.sqrt(np.diag(np.linalg.inv(m.T @ m))))
        return tuple(int(math.ceil(v)) for v in out)

    def axis_ranges(self, box: SimBox) -> dict:
        """Effective practical range (m) of the first structure along the box I, J, K axes."""
        s = self.structures[0]
        m = s.reduction() @ box.lag_matrix()
        steps = (box.dx, box.dy, box.dz)
        return {ax: float(steps[a] / np.linalg.norm(m[:, a])) for a, ax in enumerate("ijk")}
