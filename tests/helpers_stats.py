"""Synthetic projects with planted, exactly known statistics for the stats tests.

``make_project()`` - four vertical wells through three zones (Upper, Middle,
Lower) with different zone thicknesses and sample rates:

* PHIT: Upper 0.20 constant; Middle a planted vertical trend
  0.10 at the zone top -> 0.20 at the base (linear in proportional position);
  Lower 0.15 constant.
* KLOGH (mD, log-scale permeability): exactly log10(K) = 10 * PHIT - 1.
* VSH = 0.5 - PHIT.
* FACIES (discrete): Middle zone Shale (0) in the upper half, Sand (1) in the
  lower half; Upper is Sand, Lower is Carbonate (2).
* W4 reaches TD inside Lower (open base). Samples outside the zones have ZONE -1.

``make_irregular_project()`` - one zone, two wells: W-dense (value 1.0, 0.1 m
sampling over 10 m) and W-sparse (value 0.0, 1 m sampling over 10 m), so the
thickness-weighted mean is 0.5 while the per-sample mean is ~0.9.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from logatlas.model import CurveMeta, Project, Top, Well, Zone

ZONES = ["Upper", "Middle", "Lower"]
FACIES_CODES = {0: "Shale", 1: "Sand", 2: "Carbonate"}

# name, x, y, (top Upper, top Middle, top Lower, base Lower), (md start, md end, step)
WELLS = [
    ("W1", 1000.0, 2000.0, (1000.0, 1020.0, 1060.0, 1100.0), (990.0, 1110.0, 0.5)),
    ("W2", 3000.0, 2500.0, (1010.0, 1025.0, 1045.0, 1080.0), (1000.0, 1090.0, 0.5)),
    ("W3", 2000.0, 4000.0, (1005.0, 1030.0, 1090.0, 1120.0), (995.0, 1130.0, 0.25)),
    ("W4", 4000.0, 1000.0, (1000.0, 1015.0, 1050.0, 1100.0), (995.0, 1070.0, 1.0)),
]


def _curves() -> list[CurveMeta]:
    return [
        CurveMeta("PHIT", family="porosity", unit="v/v"),
        CurveMeta("KLOGH", family="perm", unit="mD", scale="log"),
        CurveMeta("VSH", family="vsh", unit="v/v"),
        CurveMeta("FACIES", family="facies", kind="discrete", codes=dict(FACIES_CODES)),
    ]


def middle_phit(pos: np.ndarray) -> np.ndarray:
    """Planted Middle-zone porosity at proportional position ``pos`` (0 top, 1 base)."""
    return 0.10 + 0.10 * pos


def _well(name, x, y, tops, sampling) -> Well:
    md = np.arange(sampling[0], sampling[1] + 1e-9, sampling[2])
    tvd = md.copy()  # vertical well, KB at sea level
    zone = np.full(md.size, -1)
    for code in range(3):
        zone[(tvd >= tops[code]) & (tvd < tops[code + 1])] = code
    phit = np.full(md.size, np.nan)
    phit[zone == 0] = 0.20
    m = zone == 1
    phit[m] = middle_phit((tvd[m] - tops[1]) / (tops[2] - tops[1]))
    phit[zone == 2] = 0.15
    facies = np.full(md.size, np.nan)
    facies[zone == 0] = 1
    facies[m] = np.where((tvd[m] - tops[1]) / (tops[2] - tops[1]) < 0.5, 0, 1)
    facies[zone == 2] = 2
    data = pd.DataFrame(
        {
            "MD": md, "X": x, "Y": y, "TVDSS": tvd, "ZONE": zone,
            "PHIT": phit, "KLOGH": 10 ** (10 * phit - 1), "VSH": 0.5 - phit, "FACIES": facies,
        }
    )
    picks = [Top(z, t) for z, t in zip(ZONES + ["Base"], tops) if t <= md[-1]]
    return Well(name, x, y, data=data, tops=picks)


def make_project() -> Project:
    return Project(
        "synthetic",
        wells=[_well(*w) for w in WELLS],
        curves=_curves(),
        zones=[Zone(i, n) for i, n in enumerate(ZONES)],
    )


def make_irregular_project() -> Project:
    def well(name, x, step, value):
        md = np.arange(2000.0, 2010.0 + 1e-9, step)
        data = pd.DataFrame({"MD": md, "X": x, "Y": 0.0, "TVDSS": md, "ZONE": 0, "PHIT": value})
        return Well(name, x, 0.0, data=data)

    return Project(
        "irregular",
        wells=[well("W-dense", 0.0, 0.1, 1.0), well("W-sparse", 100.0, 1.0, 0.0)],
        curves=[CurveMeta("PHIT", family="porosity", unit="v/v")],
        zones=[Zone(0, "Z")],
    )
