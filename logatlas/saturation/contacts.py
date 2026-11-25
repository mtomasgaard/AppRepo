"""Fluid contacts, fluid properties and the regions they apply to.

A :class:`ContactModel` holds one *default* fluid system and any number of
*regions* that override parts of it (their own free-water level, a gas cap,
another oil formation-volume factor...). What a region covers is decided by
``regionBy``:

* ``"all"``      - one fluid system for everything (regions can still be tied to
  wells for a log-only study, see below);
* ``"zone"``     - by zone name: grid cells by grid zone, log samples by the zone log;
* ``"property"`` - by the codes of a discrete grid property (fault blocks,
  segments, equilibration regions); log samples take the code of the cell they
  are in.

A region may also list ``wells``: all samples of those wells belong to it
whatever the rule above says. That is how a per-well contact is set when there
is no grid or no segment property yet.

Depth convention: TVDSS in metres, **positive down**, so "above" means a
smaller number and the height above the free-water level is ``FWL - TVDSS``.

Contacts
--------
* **FWL** (free-water level): the depth where the capillary pressure between
  water and the hydrocarbon phase is zero. Heights and capillary pressures are
  always measured from here.
* **OWC / GWC** (optional): the hydrocarbon-water contact, the deepest point
  with hydrocarbon saturation; it sits above the FWL by the displacement
  (entry) height of the rock. When given, Sw is forced to 1 below it and the
  rock volumes "above contact" are counted from it. When left out, the entry
  height comes from the saturation-height function itself and volumes are
  counted from the FWL.
* **GOC** (optional): free gas above, oil between GOC and FWL.

Capillary pressure in a gas-oil-water column
--------------------------------------------
Between FWL and GOC the water-oil capillary pressure grows with the
water-oil density contrast. Two conventions exist for the water saturation
above the GOC (``gasCapSw``):

``"oilWater"`` (default)
    The oil gradient is continued through the gas cap and the oil-water
    interfacial tension is kept::

        Pc = (rho_w - rho_o) g (FWL - z)      everywhere above the FWL

    This is the three-phase Leverett (1941) picture for a water-wet rock with
    oil spreading between water and gas: the water is in contact with oil
    films, so its saturation is set by Pcow even in the gas cap. It is how
    Eclipse / OPM equilibration computes Sw (Pcow from the oil pressure
    extrapolated upward), so a SWATINIT made this way is what the simulator
    would make itself, and Sw is continuous across the GOC.
``"gasWater"``
    Above the GOC the water-hydrocarbon capillary pressure grows with the
    *water-gas* contrast and the gas-water interfacial tension is used::

        z >= GOC:  Pc = (rho_w - rho_o) g (FWL - z)
        z <  GOC:  Pc = (rho_w - rho_o) g (FWL - GOC) + (rho_w - rho_g) g (GOC - z)

    Pc is continuous at the GOC, but J (and so Sw of a J-function) is not:
    sigma cos(theta) jumps from the oil-water to the gas-water value, so J
    roughly halves and **Sw jumps upward** across the GOC (with 26 and 50
    mN/m, from 0.216 to 0.273 in the example of docs/saturation.md) and
    stays above the oil-leg value for some metres into the gas cap. Use it
    only when gas and water are in direct contact (no oil films), and expect
    the discontinuity. :func:`gas_cap_notes` warns about it.

A region whose ``hydrocarbon`` is ``"gas"`` (a gas-water system, no oil leg)
always uses the water-gas contrast and the gas-water tension, in both modes.

Height-based functions (``sw_height``, ``cuddy``, ``skelt_harrison``) depend
only on ``FWL - z``; the gas-cap convention does not change them. A
function fitted on oil-leg samples is applied unchanged in the gas cap unless
the model is split by fluid leg with a gas-leg function; :func:`gas_cap_notes`
says so when it applies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .errors import SaturationError
from .physics import BAR_PA, G

REGION_MODES = ("all", "zone", "property")
GAS_CAP_MODES = ("gasWater", "oilWater")
HYDROCARBONS = ("oil", "gas")

# Phase codes by depth (which hydrocarbon column a point is in)
WATER, OIL, GAS = 0, 1, 2

# Generic starting values; every one of them is user input.
DEFAULT_FLUIDS: dict[str, Any] = {
    "fwl": None,  # m TVDSS
    "owc": None,  # m TVDSS, optional (<= FWL)
    "goc": None,  # m TVDSS, optional (< FWL)
    "hydrocarbon": "oil",  # the phase directly above the FWL when there is no GOC: 'oil' | 'gas'
    "rhoWater": 1025.0,  # kg/m3 at reservoir conditions
    "rhoOil": 750.0,
    "rhoGas": 200.0,
    "sigmaCosOw": 26.0,  # mN/m: oil-water interfacial tension x cos(contact angle), reservoir
    "sigmaCosGw": 50.0,  # mN/m: gas-water
    "bo": 1.3,  # rm3/Sm3
    "bg": 0.005,  # rm3/Sm3
    "rs": None,  # Sm3/Sm3 solution gas-oil ratio (optional, for associated gas)
    "rv": None,  # Sm3/Sm3 vaporised oil-gas ratio (optional, for condensate)
}
_NUMERIC = ("fwl", "owc", "goc", "rhoWater", "rhoOil", "rhoGas", "sigmaCosOw", "sigmaCosGw", "bo", "bg", "rs", "rv")


class ContactError(SaturationError):
    """An invalid contact / fluid definition; the message is meant for the user."""


@dataclass
class Region:
    """One fully resolved fluid system (defaults already filled in)."""

    name: str
    fwl: float | None
    owc: float | None
    goc: float | None
    hydrocarbon: str
    rhoWater: float
    rhoOil: float
    rhoGas: float
    sigmaCosOw: float
    sigmaCosGw: float
    bo: float
    bg: float
    rs: float | None
    rv: float | None
    zones: list[str] = field(default_factory=list)
    codes: list[int] = field(default_factory=list)
    wells: list[str] = field(default_factory=list)

    @property
    def gas_top(self) -> float:
        """Depth above which the hydrocarbon is gas (-inf when there is no free gas)."""
        if self.hydrocarbon == "gas":
            return self.fwl if self.fwl is not None else -math.inf
        return self.goc if self.goc is not None else -math.inf

    @property
    def water_top(self) -> float | None:
        """Depth at and below which Sw = 1: the OWC/GWC when given, else the FWL."""
        return self.owc if self.owc is not None else self.fwl

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("name", *DEFAULT_FLUIDS)}
        d.update(zones=list(self.zones), codes=list(self.codes), wells=list(self.wells))
        return d


@dataclass
class Column:
    """Fluid-column quantities at a set of points (arrays of one shape)."""

    height: np.ndarray  # m above the FWL (negative below)
    pc: np.ndarray  # water-hydrocarbon capillary pressure, bar (<= 0 at and below the FWL)
    sigma_cos: np.ndarray  # mN/m, of the fluid pair that sets Pc at this depth
    phase: np.ndarray  # int8: WATER (at/below FWL), OIL, GAS
    water: np.ndarray  # bool: at or below the depth where Sw is forced to 1 (OWC if given, else FWL)


def _clean_fluids(d: dict, what: str) -> dict:
    """Keep the known fluid keys of ``d`` with validated types (None = not set)."""
    out: dict[str, Any] = {}
    for key in DEFAULT_FLUIDS:
        if key not in d:
            continue
        v = d[key]
        if key == "hydrocarbon":
            if v is None:
                continue
            if v not in HYDROCARBONS:
                raise ContactError(f"{what}: hydrocarbon must be 'oil' or 'gas'.")
            out[key] = v
            continue
        if v is None or v == "":
            out[key] = None
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ContactError(f"{what}: {key} must be a number.") from None
        if not math.isfinite(f):
            raise ContactError(f"{what}: {key} must be a finite number.")
        out[key] = f
    return out


class ContactModel:
    """Default fluid system plus region overrides. See the module docstring."""

    def __init__(
        self,
        region_by: str = "all",
        property: str | None = None,
        default: dict | None = None,
        regions: list[dict] | None = None,
        gas_cap_sw: str = "oilWater",
    ):
        self.region_by = region_by
        self.property = property
        self.default = dict(default or {})
        self.regions = [dict(r) for r in regions or []]
        self.gas_cap_sw = gas_cap_sw

    # ------------------------------------------------------------------ wire
    @classmethod
    def from_dict(cls, d: dict | None) -> "ContactModel":
        d = d or {}
        if not isinstance(d, dict):
            raise ContactError("contacts must be an object.")
        region_by = d.get("regionBy") or "all"
        if region_by not in REGION_MODES:
            raise ContactError(f"regionBy must be one of {', '.join(REGION_MODES)}.")
        gas_cap = d.get("gasCapSw") or "oilWater"
        if gas_cap not in GAS_CAP_MODES:
            raise ContactError(f"gasCapSw must be one of {', '.join(GAS_CAP_MODES)}.")
        default = _clean_fluids(d.get("default") or {}, "Default fluid system")
        regions = []
        for i, r in enumerate(d.get("regions") or []):
            if not isinstance(r, dict):
                raise ContactError(f"Region {i + 1} must be an object.")
            name = str(r.get("name") or f"Region {i + 1}").strip()
            item = {"name": name, **_clean_fluids(r, f"Region {name!r}")}
            # an override that is None means "inherit"; drop it so the default shows through
            item = {k: v for k, v in item.items() if v is not None or k in ("owc", "goc") and k in r}
            item["zones"] = [str(z) for z in r.get("zones") or []]
            try:
                item["codes"] = [int(c) for c in r.get("codes") or []]
            except (TypeError, ValueError):
                raise ContactError(f"Region {name!r}: codes must be integers.") from None
            item["wells"] = [str(w) for w in r.get("wells") or []]
            regions.append(item)
        names = [r["name"] for r in regions]
        if len(set(names)) != len(names):
            raise ContactError("Region names must be unique.")
        prop = d.get("property")
        model = cls(region_by, str(prop) if prop else None, default, regions, gas_cap)
        model.resolved()  # validates the numbers
        return model

    def to_dict(self) -> dict:
        """The stored form: only what the user set (regions keep their overrides)."""
        return {
            "regionBy": self.region_by,
            "property": self.property,
            "gasCapSw": self.gas_cap_sw,
            "default": {**DEFAULT_FLUIDS, **self.default},
            "regions": [dict(r) for r in self.regions],
        }

    # -------------------------------------------------------------- resolved
    def resolved(self) -> list[Region]:
        """Index 0 = the default system, then the regions in order, defaults filled in."""
        base = {**DEFAULT_FLUIDS, **self.default}
        out = [self._region("Default", base, {})]
        for r in self.regions:
            out.append(self._region(r["name"], {**base, **{k: v for k, v in r.items() if k in DEFAULT_FLUIDS}}, r))
        return out

    @staticmethod
    def _region(name: str, f: dict, membership: dict) -> Region:
        what = f"Region {name!r}" if membership else "Default fluid system"
        for key in ("rhoWater", "rhoOil", "rhoGas", "sigmaCosOw", "sigmaCosGw", "bo", "bg"):
            if f[key] is None or not f[key] > 0:
                raise ContactError(f"{what}: {key} must be a positive number.")
        if not f["rhoWater"] > f["rhoOil"] > f["rhoGas"]:
            raise ContactError(f"{what}: densities must satisfy water > oil > gas (kg/m3 at reservoir conditions).")
        for key in ("rs", "rv"):
            if f[key] is not None and f[key] < 0:
                raise ContactError(f"{what}: {key} cannot be negative.")
        fwl, owc, goc = f["fwl"], f["owc"], f["goc"]
        if fwl is not None:
            if owc is not None and owc > fwl:
                raise ContactError(f"{what}: the OWC ({owc:g} m) cannot be deeper than the FWL ({fwl:g} m).")
            if goc is not None and f["hydrocarbon"] == "oil" and goc >= (owc if owc is not None else fwl):
                raise ContactError(f"{what}: the GOC ({goc:g} m) must be shallower than the oil-water contact.")
        return Region(
            name=name, **{k: f[k] for k in DEFAULT_FLUIDS},
            zones=list(membership.get("zones") or []), codes=list(membership.get("codes") or []),
            wells=list(membership.get("wells") or []),
        )

    def require_fwl(self, used: np.ndarray | None = None) -> None:
        """Raise unless every (used) region has a free-water level."""
        regs = self.resolved()
        idx = range(len(regs)) if used is None else sorted(set(int(i) for i in np.unique(used)))
        missing = [regs[i].name for i in idx if regs[i].fwl is None]
        if missing:
            raise ContactError(
                "No free-water level is set"
                + (f" for {', '.join(missing)}" if len(regs) > 1 else "")
                + ". Enter the FWL depth (m TVDSS) first."
            )

    def check_against(self, project, grid=None) -> list[str]:
        """Warnings about region membership that matches nothing in the project / grid."""
        notes: list[str] = []
        zone_names = {z.name for z in project.zones} | ({z.name for z in grid.zones} if grid is not None else set())
        for r in self.regions:
            for w in r.get("wells") or []:
                if w not in project.wells:
                    notes.append(f"Region {r['name']}: unknown well {w}.")
            if self.region_by == "zone":
                for z in r.get("zones") or []:
                    if z not in zone_names:
                        notes.append(f"Region {r['name']}: unknown zone {z}.")
        if self.region_by == "property":
            if not self.property:
                notes.append("regionBy is 'property' but no grid property is named.")
            elif grid is None:
                notes.append(f"Regions follow grid property {self.property}, but no grid is loaded: "
                             "log samples use the default fluid system unless their well is listed in a region.")
            elif self.property not in grid.props:
                notes.append(f"The grid has no property {self.property}: every cell uses the default fluid system.")
            elif not grid.props[self.property].discrete:
                notes.append(f"Grid property {self.property} is not discrete; regions need integer codes.")
        return notes

    # ------------------------------------------------------------ membership
    def sample_regions(self, project, samples) -> np.ndarray:
        """Region index (0 = default) of every row of a ``Project.samples`` table."""
        n = len(samples)
        idx = np.zeros(n, dtype=np.int16)
        if not self.regions or n == 0:
            return idx
        if self.region_by == "zone":
            code_of = {z.name: z.code for z in project.zones}
            zone = samples["ZONE"].to_numpy()
            for ri, r in enumerate(self.regions, start=1):
                codes = [code_of[z] for z in r.get("zones") or [] if z in code_of]
                if codes:
                    idx[np.isin(zone, codes) & (idx == 0)] = ri
        elif self.region_by == "property":
            grid = getattr(project, "grid", None)
            if grid is not None and self.property in grid.props:
                from ..grid.wells import locate

                ijk = locate(grid, samples["X"].to_numpy(), samples["Y"].to_numpy(), samples["TVDSS"].to_numpy())
                inside = ijk[:, 0] >= 0
                code = np.full(n, np.nan)
                code[inside] = grid.props[self.property].values[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
                for ri, r in enumerate(self.regions, start=1):
                    if r.get("codes"):
                        idx[np.isin(code, np.asarray(r["codes"], dtype=float)) & (idx == 0)] = ri
        well = samples["WELL"].astype(str).to_numpy()
        for ri, r in enumerate(self.regions, start=1):
            if r.get("wells"):
                idx[np.isin(well, r["wells"])] = ri  # an explicit well assignment wins
        return idx

    def cell_regions(self, grid) -> np.ndarray:
        """Region index (0 = default) of every grid cell, shape ``grid.dims``, int16."""
        idx = np.zeros(grid.dims, dtype=np.int16)
        if not self.regions:
            return idx
        if self.region_by == "zone":
            layer = np.zeros(grid.dims[2], dtype=np.int16)
            for ri, r in enumerate(self.regions, start=1):
                for z in grid.zones:
                    if z.name in (r.get("zones") or []):
                        free = layer[z.k0 : z.k1] == 0
                        layer[z.k0 : z.k1][free] = ri
            idx[:] = layer[None, None, :]
        elif self.region_by == "property" and self.property in grid.props:
            code = grid.props[self.property].values
            for ri, r in enumerate(self.regions, start=1):
                if r.get("codes"):
                    idx[np.isin(code, np.asarray(r["codes"], dtype=np.float32)) & (idx == 0)] = ri
        return idx

    # ------------------------------------------------------------ fluid column
    def column(self, tvdss: np.ndarray, region_idx: np.ndarray) -> Column:
        """Height above FWL, capillary pressure, interfacial tension and phase at
        depths ``tvdss`` (m, positive down) for points in regions ``region_idx``."""
        regs = self.resolved()
        z = np.asarray(tvdss, dtype=float)
        ridx = np.asarray(region_idx)

        def per_region(fn) -> np.ndarray:
            return np.array([fn(r) for r in regs], dtype=float)[ridx]

        fwl = per_region(lambda r: math.nan if r.fwl is None else r.fwl)
        gas_top = per_region(lambda r: r.gas_top)
        water_top = per_region(lambda r: math.nan if r.water_top is None else r.water_top)
        d_ow = per_region(lambda r: r.rhoWater - r.rhoOil)
        d_gw = per_region(lambda r: r.rhoWater - r.rhoGas)
        s_ow = per_region(lambda r: r.sigmaCosOw)
        s_gw = per_region(lambda r: r.sigmaCosGw)
        gas_system = per_region(lambda r: 1.0 if r.hydrocarbon == "gas" else 0.0) > 0

        h = fwl - z
        in_gas = z < gas_top
        if self.gas_cap_sw == "gasWater":  # see the module docstring: Sw jumps up across the GOC
            oil_column = np.where(gas_system, 0.0, fwl - np.where(np.isfinite(gas_top), gas_top, fwl))
            pc_gas = d_ow * G * oil_column + d_gw * G * (np.where(np.isfinite(gas_top), gas_top, fwl) - z)
            pc = np.where(in_gas, pc_gas, d_ow * G * h) / BAR_PA
            sigma = np.where(in_gas, s_gw, s_ow)
        else:  # oil gradient continued through the gas cap (default; Eclipse / OPM EQUIL convention for Sw)
            pc = np.where(gas_system, d_gw, d_ow) * G * h / BAR_PA
            sigma = np.where(gas_system, s_gw, s_ow)
        phase = np.where(h > 0, np.where(in_gas, GAS, OIL), WATER).astype(np.int8)
        with np.errstate(invalid="ignore"):
            water = ~(z < water_top)  # also True where no contact is defined (NaN)
        return Column(h, pc, sigma, phase, water)


def gas_cap_notes(contacts: ContactModel, model=None) -> list[str]:
    """Warnings about how a gas cap is treated by these contacts and (optionally) a saturation model.

    * ``gasCapSw = "gasWater"`` with an oil leg under a GOC: Sw of a J- or
      Pc-function jumps upward across the GOC (sigma cos(theta) switches).
    * A height-based function (predictor = height above the FWL) without a
      gas-leg function, used where a gas cap exists: the oil-leg curve is
      applied in the gas cap at the same height, whatever ``gasCapSw`` says.
    """
    notes: list[str] = []
    regs = contacts.resolved()
    oil_gas = [r.name for r in regs if r.hydrocarbon == "oil" and r.goc is not None and r.fwl is not None]
    any_gas = oil_gas or [r.name for r in regs if r.hydrocarbon == "gas" and r.fwl is not None]
    if contacts.gas_cap_sw == "gasWater" and oil_gas:
        notes.append(
            "gasCapSw = 'gasWater': above the GOC the gas-water interfacial tension replaces the oil-water one, so "
            "J halves and a J- or Pc-based Sw jumps UP across the GOC (" + ", ".join(oil_gas) + "). Eclipse / OPM "
            "equilibrate with the oil gradient continued through the gas cap ('oilWater'); use that unless gas and "
            "water are in direct contact in this rock."
        )
    if model is not None and any_gas and getattr(model.fn, "predictor", None) == "H":
        has_gas_leg = any(g.fluid == "gas" for g in model.groups)
        if not has_gas_leg:
            notes.append(
                f"{model.fn.label} depends on height above the FWL only: in the gas cap ("
                + ", ".join(any_gas) + ") it gives the oil-leg Sw at the same height, whichever gasCapSw is chosen. "
                "Fit with splitByFluid to get a separate gas-leg function if gas-cap samples exist."
            )
    return notes
