"""Synthetic project + box grid with a known "truth" for the modelling tests.

The truth is itself geostatistical (facies from a truncated Gaussian field, porosity and
permeability per facies with a vertical trend), sampled by vertical wells and one
horizontal well placed in the best sand - the preferential sampling real laterals have.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from logatlas.api.core import Api
from logatlas.grid import GridModel, GridProp, GridZone
from logatlas.grid import wells as gw
from logatlas.model import CurveMeta, Project, Well, Zone
from logatlas.modeling.gaussian import GaussianField
from logatlas.modeling.simbox import SimBox
from logatlas.modeling.variogram import Variogram

X0, Y0, Z0 = 450_000.0, 6_500_000.0, 1700.0
VARIO = {"type": "spherical", "nugget": 0.0, "majorRange": 600.0, "minorRange": 600.0, "verticalRange": 4.0, "azimuth": 0.0}


def _field(shape, inc, seed, major, minor, vertical, type_="spherical") -> np.ndarray:
    box = SimBox(shape, inc[0], inc[1], inc[2], (1.0, 0.0), (0.0, 1.0))
    v = Variogram.from_dict({"type": type_, "majorRange": major, "minorRange": minor, "verticalRange": vertical})
    return GaussianField(box, v).simulate(seed)


def truth_fields(shape, inc, seed: int = 3) -> dict[str, np.ndarray]:
    nz = shape[2]
    sand = _field(shape, inc, seed, 900, 500, 5) > -0.2
    phi_ns = _field(shape, inc, seed + 1, 600, 600, 4)
    eps = _field(shape, inc, seed + 2, 600, 600, 4)
    k = np.arange(nz)[None, None, :]
    phi = np.where(sand, 0.24 + 0.03 * phi_ns, 0.08 + 0.02 * phi_ns) - 0.004 * (k - nz / 2)
    phi = np.clip(phi, 0.01, 0.4).astype(np.float32)
    log_k = np.where(sand, 2.0, -0.5) + 0.6 * (0.8 * phi_ns + 0.6 * eps)
    return {"FAC": sand.astype(np.float32), "PHI": phi, "PERM": (10.0**log_k).astype(np.float32), "NET": sand.astype(np.float32)}


def make_case(shape=(40, 30, 12), inc=(50.0, 50.0, 1.0), rotation: float = 0.0, n_wells: int = 8, lateral: bool = True,
              seed: int = 3, sample_step: float = 0.25, two_zones: bool = True):
    """Returns ``(api, project, model, truth)`` with the project open and the grid loaded."""
    import xtgeo

    nx, ny, nz = shape
    xgrid = xtgeo.create_box_grid(shape, origin=(X0, Y0, Z0), increment=inc, rotation=rotation)
    half = nz // 2
    zones = [GridZone("Upper", 0, half, 0), GridZone("Lower", half, nz, 1)] if two_zones else [GridZone("Upper", 0, nz, 0)]
    truth = truth_fields(shape, inc, seed)
    model = GridModel(
        xgrid, [GridProp("TRUE_PHI", truth["PHI"].copy()), GridProp("TRUE_FAC", truth["FAC"].copy(), discrete=True, codes={0: "shale", 1: "sand"})],
        zones, "manifest", name="box",
    )
    centres = model.centres.astype(np.float64)
    rng = np.random.default_rng(seed)
    cols = rng.choice((nx - 6) * (ny - 6), n_wells, replace=False)
    wells = []

    def well(name: str, x, y, z, md) -> Well:
        ijk = gw.locate(model, x, y, z)
        inside = ijk[:, 0] >= 0
        data = {"MD": md, "X": x, "Y": y, "TVDSS": z}
        k = np.where(inside, ijk[:, 2], 0)
        zone = np.where(inside, np.where(k < half, 0, 1) if two_zones else 0, -1)
        data["ZONE"] = zone
        for c, arr in truth.items():
            v = np.full(len(md), np.nan)
            v[inside] = arr[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
            data[c] = v
        return Well(name, float(x[0]), float(y[0]), 0.0, pd.DataFrame(data))

    depth = np.arange(Z0 - 2.0 + sample_step / 2, Z0 + nz * inc[2] + 2.0, sample_step)
    for n, c in enumerate(cols):
        i, j = 3 + c // (ny - 6), 3 + c % (ny - 6)
        x = np.full(depth.size, centres[i, j, 0, 0] + model.origin[0] + 3.0)
        y = np.full(depth.size, centres[i, j, 0, 1] + model.origin[1] - 2.0)
        wells.append(well(f"V{n + 1}", x, y, depth, depth.copy()))
    if lateral:
        # along I through the layer and row with the highest mean porosity: preferential placement
        score = truth["PHI"][5 : nx - 5, :, 1 : half - 1].mean(axis=0)
        j, k = np.unravel_index(int(np.argmax(score)), score.shape)
        k += 1
        s = np.arange(0.0, (nx - 10) * inc[0], 2.0)
        a, b = centres[5, j, k], centres[nx - 6, j, k]
        t = s / s[-1]
        x = a[0] + (b[0] - a[0]) * t + model.origin[0]
        y = a[1] + (b[1] - a[1]) * t + model.origin[1]
        z = np.full(s.size, float(a[2]))
        wells.append(well("H1", x, y, z, 2500.0 + s))
    project = Project(
        "synthetic", wells=wells,
        curves=[
            CurveMeta("PHI", "porosity", "v/v"), CurveMeta("PERM", "perm", "mD", scale="log"),
            CurveMeta("FAC", "facies", kind="discrete", codes={0: "shale", 1: "sand"}),
            CurveMeta("NET", "netflag", kind="discrete", codes={0: "non-net", 1: "net"}),
        ],
        zones=[Zone(0, "Upper"), Zone(1, "Lower")] if two_zones else [Zone(0, "Upper")],
    )
    api = Api()
    api.set_project(project)
    project.grid = model
    return api, project, model, truth


def arr(x) -> np.ndarray:
    """The numpy array inside an ``nd()`` wrapper (or the array itself)."""
    return np.asarray(getattr(x, "array", x))


def params(curve="PHI", zone="Upper", **kw) -> dict:
    return {"curve": curve, "zone": zone, "variogram": dict(VARIO), **kw}
