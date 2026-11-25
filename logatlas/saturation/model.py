"""The saturation-height model: one function type, a rock typing and one
parameter set per rock type (optionally separate for the gas and the oil leg).

The same object is evaluated on log samples and on grid cells, so a curve
fitted on logs is applied to the grid without any re-interpretation:

* a *rock type code* per sample / cell selects the parameter set;
* the fluid column (:class:`~logatlas.saturation.contacts.Column`) provides
  height, capillary pressure and phase;
* the function turns its predictor (J, Pc or height) into Sw.

Rules that apply everywhere:

* at or below the FWL, and below the OWC when one is given: ``Sw = 1``;
* non-reservoir rock (porosity <= 0, or permeability <= 0 for a J-function):
  ``Sw = 1``;
* undefined inputs (NaN porosity / permeability): Sw undefined (NaN);
* a rock type without a function uses the model's ``fallback`` parameters
  (the fit over all samples) when present, else it is left undefined.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .contacts import GAS, OIL, Column
from .errors import SaturationError
from .functions import FUNCTIONS, SaturationFunction, get_function
from .physics import leverett_j

ROCK_TYPING = ("all", "zone", "curve", "permClass")
FLUIDS = ("any", "oil", "gas")
NO_ROCK_TYPE = -1


@dataclass
class RockTyping:
    """How samples and cells are grouped into rock types.

    ``by``: ``"all"`` (one function), ``"zone"`` (project zone), ``"curve"``
    (the codes of a discrete log such as facies; on the grid the property
    ``property``, by default the one linked to that curve) or ``"permClass"``
    (classes of permeability bounded by ``edges`` in mD, code = class index).
    """

    by: str = "all"
    curve: str | None = None
    property: str | None = None
    edges: list[float] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict | None) -> "RockTyping":
        d = d or {}
        by = d.get("by") or "all"
        if by not in ROCK_TYPING:
            raise SaturationError(f"rockType.by must be one of {', '.join(ROCK_TYPING)}.")
        edges = sorted(float(e) for e in d.get("edges") or [])
        if by == "curve" and not d.get("curve") and not d.get("property"):
            raise SaturationError("rockType.by = 'curve' needs the discrete curve (rockType.curve).")
        if by == "permClass" and not edges:
            raise SaturationError("rockType.by = 'permClass' needs class boundaries in mD (rockType.edges).")
        if any(e <= 0 for e in edges):
            raise SaturationError("Permeability class boundaries must be positive (mD).")
        return cls(by, d.get("curve") or None, d.get("property") or None, edges)

    def to_dict(self) -> dict:
        return {"by": self.by, "curve": self.curve, "property": self.property, "edges": list(self.edges)}

    def perm_class_labels(self) -> dict[int, str]:
        e = self.edges
        labels = {0: f"k < {e[0]:g} mD"}
        for i in range(1, len(e)):
            labels[i] = f"{e[i - 1]:g} - {e[i]:g} mD"
        labels[len(e)] = f"k >= {e[-1]:g} mD"
        return labels


@dataclass
class GroupFunction:
    """The function of one rock type (and fluid leg)."""

    code: int
    label: str
    fluid: str = "any"  # 'any' | 'oil' | 'gas'
    params: dict | None = None  # function parameters; None = no curve for this rock type
    constant: float | None = None  # Sw used when there is no curve (e.g. 1.0 for tight rock)

    def to_dict(self) -> dict:
        return {"code": self.code, "label": self.label, "fluid": self.fluid, "params": self.params, "constant": self.constant}


class SaturationModel:
    def __init__(
        self,
        function: str = "leverett_j",
        rock_typing: RockTyping | None = None,
        split_by_fluid: bool = False,
        groups: list[GroupFunction] | None = None,
        fallback: dict | None = None,
        source: dict | None = None,
    ):
        self.function = function
        self.rock_typing = rock_typing or RockTyping()
        self.split_by_fluid = split_by_fluid
        self.groups = list(groups or [])
        self.fallback = fallback
        self.source = dict(source or {})  # provenance: curves and options the parameters came from

    @property
    def fn(self) -> SaturationFunction:
        return get_function(self.function)

    @classmethod
    def from_dict(cls, d: dict | None) -> "SaturationModel":
        if not isinstance(d, dict):
            raise SaturationError("The saturation model must be an object.")
        function = d.get("function") or "leverett_j"
        if function not in FUNCTIONS:
            raise SaturationError(f"Unknown saturation-height function {function!r}; use one of {', '.join(FUNCTIONS)}.")
        fn = FUNCTIONS[function]
        groups = []
        for g in d.get("groups") or []:
            fluid = g.get("fluid") or "any"
            if fluid not in FLUIDS:
                raise SaturationError(f"Group fluid must be one of {', '.join(FLUIDS)}.")
            params = fn.check(g["params"]) if g.get("params") else None
            const = g.get("constant")
            if params is None and const is None:
                continue
            if const is not None and not 0 <= float(const) <= 1:
                raise SaturationError("A constant Sw must be between 0 and 1.")
            groups.append(GroupFunction(int(g.get("code", 0)), str(g.get("label") or g.get("code", "")), fluid,
                                        params, None if const is None else float(const)))
        fallback = fn.check(d["fallback"]) if d.get("fallback") else None
        return cls(function, RockTyping.from_dict(d.get("rockType")), bool(d.get("splitByFluid")), groups, fallback,
                   d.get("source"))

    def to_dict(self) -> dict:
        return {
            "function": self.function,
            "rockType": self.rock_typing.to_dict(),
            "splitByFluid": self.split_by_fluid,
            "groups": [g.to_dict() for g in self.groups],
            "fallback": self.fallback,
            "source": self.source,
        }

    # ------------------------------------------------------------ evaluation
    def predictor(self, col: Column, perm, phi) -> np.ndarray:
        """The function's predictor at the column points: J, Pc (bar) or height (m)."""
        kind = self.fn.predictor
        if kind == "J":
            return leverett_j(col.pc, perm, phi, col.sigma_cos)
        if kind == "PC":
            return col.pc
        return col.height

    def sw(self, codes, col: Column, phi, perm=None) -> np.ndarray:
        """Water saturation at points with rock type ``codes`` in fluid column ``col``.

        ``perm`` is only needed by J-functions. Arrays share one shape. See the
        module docstring for the rules at contacts and in non-reservoir rock.
        """
        fn = self.fn
        phi = np.asarray(phi, dtype=float)
        codes = np.asarray(codes)
        defined = np.isfinite(phi)
        reservoir = phi > 0
        if fn.needs_perm:
            if perm is None:
                raise SaturationError(f"{fn.label} needs a permeability.")
            perm = np.asarray(perm, dtype=float)
            defined &= np.isfinite(perm)
            reservoir &= perm > 0
        x = self.predictor(col, perm, phi)
        active = defined & reservoir & ~col.water & (col.height > 0)
        out = np.full(phi.shape, np.nan)
        todo = active.copy()
        for g in self.groups:
            m = todo & (codes == g.code)
            if g.fluid == "oil":
                m &= col.phase == OIL
            elif g.fluid == "gas":
                m &= col.phase == GAS
            if not m.any():
                continue
            out[m] = fn.sw(g.params, x[m], phi[m]) if g.params is not None else g.constant
            todo &= ~m
        if self.fallback is not None and todo.any():
            out[todo] = fn.sw(self.fallback, x[todo], phi[todo])
        out[defined & ~active] = 1.0
        return out
