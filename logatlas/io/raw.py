"""Intermediate, format-neutral representation of what a well file contains.

Readers (LAS, CSV, RMS well) produce :class:`RawWell` objects with the curves
under their *source* mnemonics; :mod:`logatlas.io.project` then harmonises
names, attaches trajectories and zones and builds :class:`logatlas.model.Well`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class RawCurve:
    values: np.ndarray  # float, NaN = missing; discrete curves hold integer codes
    unit: str = ""
    description: str = ""
    codes: dict[int, str] | None = None  # set for discrete curves


@dataclass
class RawWell:
    name: str
    md: np.ndarray  # measured depth, metres, increasing
    curves: dict[str, RawCurve] = field(default_factory=dict)
    x: float | None = None  # wellhead
    y: float | None = None
    kb: float | None = None  # depth reference elevation above MSL
    # sample positions read from the file itself (same length as md), TVDSS positive down
    pos_x: np.ndarray | None = None
    pos_y: np.ndarray | None = None
    pos_tvdss: np.ndarray | None = None
    pos_is_tvd: bool = False  # pos_tvdss actually holds TVD below the depth reference (needs kb)
    source: str = ""
    notes: list[str] = field(default_factory=list)

    def sort_and_dedupe(self) -> None:
        """Sort by MD and drop repeated / NaN depths (keeps the first occurrence)."""
        md = np.asarray(self.md, dtype=float)
        ok = np.isfinite(md)
        order = np.argsort(md[ok], kind="stable")
        idx = np.flatnonzero(ok)[order]
        md_sorted = md[idx]
        keep = np.r_[True, np.diff(md_sorted) > 0]
        idx = idx[keep]
        if idx.size != md.size or np.any(np.diff(idx) < 0):
            if idx.size != md.size:
                self.notes.append(f"{self.name}: dropped {md.size - idx.size} samples with missing or repeated depth")
            self.md = md[idx]
            for c in self.curves.values():
                c.values = np.asarray(c.values, dtype=float)[idx]
            for attr in ("pos_x", "pos_y", "pos_tvdss"):
                v = getattr(self, attr)
                if v is not None:
                    setattr(self, attr, np.asarray(v, dtype=float)[idx])
        else:
            self.md = md


def clean_well_name(name: str) -> str:
    """Tidy a well name without changing its identity: trim and collapse whitespace."""
    return " ".join(str(name).replace("\x00", "").split())
