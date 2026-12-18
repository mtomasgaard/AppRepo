"""Curve families: canonical curve names, vendor mnemonic aliases and display defaults.

Every loader renames the curves it reads to a *canonical* name with
:func:`canonical_name`, so the same property has the same column name in every
well (``Well.data``) whatever the contractor called it. Matching is
case-insensitive. A project manifest can add aliases (``"aliases": {"PHIT":
["POR_TOT"]}``), which take precedence over the built-in table.

Choices worth knowing about:

* **Total vs effective porosity are kept apart** (``PHIT`` / ``PHIE``).
  Equinor's CPI curve ``PHIF`` ("final porosity", the porosity handed to the
  geomodel and used as PORO in the Volve simulation deck) is an effective-type
  porosity in clean sandstone and is mapped to ``PHIE``. Generic names such as
  ``PHI`` / ``POR`` are mapped to ``PHIT`` at the lowest priority.
* **Shale vs clay volume** (``VSH`` vs ``VCL``) are merged into ``VSH`` (VCL at
  lower priority): for reservoir-modelling statistics they play the same role.
  ``VPHYL`` (volume of phyllosilicates, Equinor) is kept as its own curve.
* **Resistivity** is grouped by depth of investigation: ``RDEP`` (deep),
  ``RMED`` (medium), ``RSHA`` (shallow / flushed zone), log display scale.
* The reserved ``ZONE`` column is derived by LogAtlas, so a zone log read
  from a file (``Zone``, ``ZONELOG``) is stored as the discrete curve ``ZONELOG``.

Duplicate rule: when two source curves of one well map to the same canonical
name, the one whose alias comes *first* in the alias list below wins (e.g. a
curve literally called ``RDEP`` beats ``RD``, which beats ``RT``); the loser is
kept under its own upper-cased mnemonic with the same family and display hints.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Mapping

import numpy as np

from .model import CurveMeta


@dataclass(frozen=True)
class CurveDef:
    name: str
    family: str
    unit: str
    description: str
    aliases: tuple[str, ...] = ()  # in priority order; the canonical name is implicitly first
    kind: str = "continuous"
    scale: str = "linear"
    display_min: float | None = None
    display_max: float | None = None
    codes: tuple[tuple[int, str], ...] = ()


CURVES: tuple[CurveDef, ...] = (
    CurveDef("GR", "gr", "API", "Gamma ray", ("GRC", "ECGR", "GR_EDTC", "EDTC", "GRGC", "SGR", "GAMMA", "GAM", "GRD"), display_min=0, display_max=150),
    CurveDef("VSH", "vsh", "v/v", "Shale volume", ("VSHALE", "V_SH", "VSH_GR", "VSHL", "VCL", "VCLAY", "V_CL", "VCLGR"), display_min=0, display_max=1),
    CurveDef("VPHYL", "vsh", "v/v", "Volume of phyllosilicates (clay minerals + mica)", ("V_PHYL",), display_min=0, display_max=1),
    CurveDef("PHIT", "porosity", "v/v", "Total porosity", ("PHI_T", "PHITOT", "TPOR", "PHIT_D", "PHI", "POR", "PORO", "POROSITY"), display_min=0, display_max=0.4),
    CurveDef("PHIE", "porosity", "v/v", "Effective porosity", ("PHI_E", "PHIEFF", "EPOR", "PHIF"), display_min=0, display_max=0.4),
    CurveDef("SW", "sw", "v/v", "Water saturation", ("SWT", "SWE", "SW_AR", "SWA", "SWARCH", "SWE_AR", "SUWI"), display_min=0, display_max=1),
    CurveDef("KLOGH", "perm", "mD", "Horizontal permeability", ("PERM", "PERMH", "KH", "PERM_H", "KHOR", "KLOG", "K", "PERMEABILITY"), scale="log", display_min=0.01, display_max=10000),
    CurveDef("KLOGV", "perm", "mD", "Vertical permeability", ("PERMV", "KV", "PERM_V", "KVER"), scale="log", display_min=0.01, display_max=10000),
    CurveDef("RHOB", "density", "g/cm3", "Bulk density", ("DEN", "DENS", "RHOZ", "ZDEN", "RHO8", "DENC", "RHOB_LOG"), display_min=1.95, display_max=2.95),
    CurveDef("DRHO", "density", "g/cm3", "Density correction", ("ZCOR", "HDRA", "DCOR"), display_min=-0.25, display_max=0.25),
    CurveDef("NPHI", "neutron", "v/v", "Neutron porosity", ("NEU", "TNPH", "NPOR", "CNC", "NPHI_LS", "APLC", "NPL", "CN"), display_min=-0.15, display_max=0.45),
    CurveDef("DT", "sonic", "us/ft", "Compressional slowness", ("AC", "DTC", "DTCO", "DTP", "DT_LOG"), display_min=40, display_max=140),
    CurveDef("DTS", "sonic", "us/ft", "Shear slowness", ("ACS", "DTSM", "DTSH", "DT_S", "DTS_LOG"), display_min=60, display_max=300),
    CurveDef("RDEP", "resistivity", "ohm.m", "Deep resistivity", ("RD", "RT", "ILD", "LLD", "AT90", "AHT90", "RLA5", "HDRS", "RILD"), scale="log", display_min=0.2, display_max=2000),
    CurveDef("RMED", "resistivity", "ohm.m", "Medium resistivity", ("RM", "ILM", "LLS", "AT30", "AHT30", "RLA3", "HMRS", "RILM"), scale="log", display_min=0.2, display_max=2000),
    CurveDef("RSHA", "resistivity", "ohm.m", "Shallow / flushed-zone resistivity", ("RS", "RXO", "MSFL", "SFL", "RXOZ", "AT10", "RLA1"), scale="log", display_min=0.2, display_max=2000),
    CurveDef("CALI", "caliper", "in", "Caliper", ("CAL", "CALX", "HCAL", "C1", "CALS", "CAL1", "CALIPER"), display_min=6, display_max=16),
    CurveDef("BS", "caliper", "in", "Bit size", ("BIT", "BITSIZE", "BIT_SIZE"), display_min=6, display_max=16),
    CurveDef("PEF", "pef", "b/e", "Photoelectric factor", ("PE", "PEFZ", "PDPE", "PEF8"), display_min=0, display_max=10),
    CurveDef("SP", "sp", "mV", "Spontaneous potential", ("SSP",)),
    CurveDef("NTG", "netflag", "v/v", "Net-to-gross (continuous)", ("NG", "NET_GROSS"), display_min=0, display_max=1),
    CurveDef("NET", "netflag", "", "Net reservoir flag (1 = net)", ("NETFLAG", "NET_FLAG", "SAND_FLAG", "SANDFLAG", "RESFLAG", "RES_FLAG"), kind="discrete", codes=((0, "Non-net"), (1, "Net"))),
    CurveDef("FACIES", "facies", "", "Facies", ("FACIES_LOG", "LITHOFACIES", "FACIES_CODE", "LITH", "LITHOLOGY"), kind="discrete"),
    CurveDef("ZONELOG", "zone", "", "Zone log read from file", ("ZONE", "ZONE_LOG", "ZONES"), kind="discrete"),
    CurveDef("VP", "elastic", "m/s", "P-wave velocity", ("VEL_P", "VPVEL"), display_min=1500, display_max=6000),
    CurveDef("VS", "elastic", "m/s", "S-wave velocity", ("VEL_S", "VSVEL"), display_min=500, display_max=3500),
    CurveDef("AI", "elastic", "", "Acoustic impedance", ("IP", "PIMP", "ZP"),),
    CurveDef("SI", "elastic", "", "Shear impedance", ("IS", "SIMP", "ZS"),),
    CurveDef("VPVS", "elastic", "", "Vp/Vs ratio", ("VP_VS", "VPVSR"), display_min=1.4, display_max=2.6),
    CurveDef("BVW", "sw", "v/v", "Bulk volume water", ("BVWT",), display_min=0, display_max=0.4),
    CurveDef("TEMP", "other", "degC", "Temperature", ("TEMPERATURE",)),
    CurveDef("ROP", "other", "m/h", "Rate of penetration", ("ROPA",)),
)

BY_NAME: dict[str, CurveDef] = {c.name: c for c in CURVES}

# Fraction curves that some vendors deliver in percent.
_FRACTION_FAMILIES = {"porosity", "sw", "vsh", "neutron"}


def _builtin_alias_table() -> dict[str, tuple[str, int]]:
    table: dict[str, tuple[str, int]] = {}
    for c in CURVES:
        for rank, alias in enumerate((c.name, *c.aliases)):
            table.setdefault(alias.upper(), (c.name, rank))
    return table


_ALIASES = _builtin_alias_table()


class AliasTable:
    """Mnemonic -> (canonical, priority) lookup, built-ins plus manifest overrides."""

    def __init__(self, extra: Mapping[str, Iterable[str]] | None = None):
        self._table = dict(_ALIASES)
        for canonical, aliases in (extra or {}).items():
            canonical = canonical.upper()
            # manifest aliases rank before the built-ins of the same canonical curve
            for rank, alias in enumerate(aliases):
                self._table[str(alias).upper()] = (canonical, -100 + rank)
            self._table.setdefault(canonical, (canonical, -101))

    def lookup(self, mnemonic: str) -> tuple[str, int]:
        """(canonical name, priority rank); unknown mnemonics map to themselves upper-cased."""
        key = mnemonic.strip().upper()
        return self._table.get(key, (key, 0))

    def canonical_name(self, mnemonic: str) -> str:
        return self.lookup(mnemonic)[0]


def canonical_name(mnemonic: str, aliases: AliasTable | None = None) -> str:
    return (aliases or AliasTable()).canonical_name(mnemonic)


def assign_canonical(mnemonics: Iterable[str], aliases: AliasTable | None = None) -> dict[str, str]:
    """Map the source mnemonics of ONE well to unique canonical column names.

    When several source curves claim the same canonical name the best-ranked
    alias wins (ties: first in file order); the others keep their own
    upper-cased mnemonic (made unique with a numeric suffix if needed).
    """
    aliases = aliases or AliasTable()
    mnemonics = list(mnemonics)
    claims: dict[str, list[tuple[int, int, str]]] = {}
    for order, m in enumerate(mnemonics):
        canonical, rank = aliases.lookup(m)
        claims.setdefault(canonical, []).append((rank, order, m))
    out: dict[str, str] = {}
    used: set[str] = set()
    for canonical, cl in claims.items():
        cl.sort()
        out[cl[0][2]] = canonical
        used.add(canonical)
    for m in mnemonics:
        if m in out:
            continue
        name = m.strip().upper()
        base, i = name, 2
        while name in used or name in claims:
            name = f"{base}_{i}"
            i += 1
        out[m] = name
        used.add(name)
    return out


def curve_meta(name: str, aliases: AliasTable | None = None) -> CurveMeta:
    """Project-level metadata for a canonical (or kept-as-is) curve name.

    A non-canonical name that is an alias of a known curve (e.g. the losing
    ``RT`` next to ``RDEP``) inherits that curve's family and display hints.
    """
    d = BY_NAME.get(name)
    if d is None:
        # strip a de-duplication suffix ("RDEP_2") before looking the alias up
        target = (aliases or AliasTable()).canonical_name(re.sub(r"_\d+$", "", name))
        base = BY_NAME.get(target)
        if base is None:
            return CurveMeta(name=name, family="other")
        return CurveMeta(
            name=name, family=base.family, unit=base.unit, kind=base.kind,
            codes=dict(base.codes), description=f"{base.description} (alternative curve {name})",
            scale=base.scale, display_min=base.display_min, display_max=base.display_max,
        )
    return CurveMeta(
        name=d.name, family=d.family, unit=d.unit, kind=d.kind, codes=dict(d.codes),
        description=d.description, scale=d.scale, display_min=d.display_min, display_max=d.display_max,
    )


def is_discrete_name(name: str) -> bool:
    d = BY_NAME.get(name)
    return d is not None and d.kind == "discrete"


_MISSING_UNITS = {"", "unk", "unknown", "none", "-", "na", "n/a", "null"}
_PERCENT_UNITS = {"pu", "percent", "perc", "pct", "pc", "porosityunits"}
_KGM3_UNITS = {"kg/m3", "k/m3", "kgm3", "kgm-3", "kg/m-3", "kgperm3"}


def _unit_key(unit: str | None) -> str:
    """Comparable form of a unit string: lower case, no spaces or dots, '3' for ³ / ^3 / **3."""
    u = (unit or "").strip().lower()
    for a, b in (("³", "3"), ("**3", "3"), ("^3", "3"), ("**-3", "-3"), ("^-3", "-3")):
        u = u.replace(a, b)
    return u.replace(" ", "").replace(".", "")


def normalise_units(name: str, unit: str, values: np.ndarray) -> tuple[np.ndarray, str | None]:
    """Convert ``values`` to the canonical unit of ``name`` where unambiguous.

    Returns (values, note) - ``note`` describes a conversion that was applied.
    See :func:`normalise_units_checked`, which also returns a warning when the
    values contradict the stated unit.
    """
    v, note, _ = normalise_units_checked(name, unit, values)
    return v, note


def normalise_units_checked(name: str, unit: str, values: np.ndarray) -> tuple[np.ndarray, str | None, str | None]:
    """Convert ``values`` to the canonical unit of ``name``; returns (values, note, warning).

    * Fraction curves (porosity, saturation, shale volume, neutron): percent
      -> fraction for the units ``%``, ``pu``, ``p.u.``, ``percent``, ``perc``,
      ``pct`` (any case), and by value range (99th percentile between 1.5 and
      100) when the unit is missing. When another unit (``v/v``, ``frac``,
      ``dec``, anything else) is given but the values are clearly percent,
      they are converted *and* a warning is returned; a percent unit on values
      that are all <= 1 is left alone, with a warning.
    * Bulk density: kg/m3 -> g/cm3 for ``kg/m3``, ``K/M3`` (Schlumberger LAS),
      ``kg/m³``, ``kg/m^3`` ..., and by value (median > 100) when the unit is
      missing; values clearly in kg/m3 under another unit are converted with a
      warning, a kg/m3 unit on values that are clearly g/cm3 (median < 10) is
      ignored with a warning.
    * Sonic us/m -> us/ft; caliper mm -> in.
    """
    d = BY_NAME.get(name)
    v = np.asarray(values, dtype=float)
    if d is None:
        return v, None, None
    raw = (unit or "").strip()
    u = _unit_key(unit)
    missing = u in _MISSING_UNITS
    finite = v[np.isfinite(v)]
    if d.family in _FRACTION_FAMILIES:
        p99 = float(np.percentile(finite, 99)) if finite.size else 0.0
        vmax = float(finite.max()) if finite.size else 0.0
        percent_unit = "%" in u or u in _PERCENT_UNITS
        looks_percent = 1.5 < p99 <= 100
        if percent_unit and finite.size and vmax <= 1.0:
            return v, None, (f"{name}: unit {raw!r} says percent but every value is <= 1 - "
                             "kept as a fraction; check the unit")
        if percent_unit or (missing and looks_percent):
            return v / 100.0, f"{name}: converted percent to fraction" + (
                "" if percent_unit else " (unit missing; values in the percent range)"), None
        if looks_percent:
            return v / 100.0, f"{name}: converted percent to fraction (values in the percent range)", (
                f"{name}: unit {raw!r} but values up to {p99:.3g} - read as percent and converted to a "
                "fraction; check the unit")
    if d.family == "sonic" and u in ("us/m", "usec/m", "µs/m", "μs/m"):
        return v * 0.3048, f"{name}: converted us/m to us/ft", None
    if name == "RHOB":
        med = float(np.median(finite)) if finite.size else 0.0
        explicit = u in _KGM3_UNITS
        if explicit and finite.size and med < 10:
            return v, None, (f"{name}: unit {raw!r} says kg/m3 but the median is {med:.3g} - kept as g/cm3; "
                             "check the unit")
        if explicit or (missing and med > 100):
            return v / 1000.0, "converted kg/m3 to g/cm3" + ("" if explicit else " (unit missing; values in the kg/m3 range)"), None
        if med > 100:
            return v / 1000.0, "converted kg/m3 to g/cm3 (values in the kg/m3 range)", (
                f"{name}: unit {raw!r} but median {med:.4g} - read as kg/m3 and converted to g/cm3; check the unit")
    if d.family == "caliper" and u == "mm":
        return v / 25.4, f"{name}: converted mm to in", None
    return v, None, None
