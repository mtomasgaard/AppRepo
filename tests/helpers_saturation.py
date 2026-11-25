"""Synthetic wells and grids with a known saturation-height truth, for the saturation and
simulation-readiness tests. The truth is written out here by hand (not through
logatlas.saturation) so that the tests are not circular."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from logatlas.api import Api
from logatlas.model import CurveMeta, Project, Well, Zone

G = 9.80665
J_BAR = 1.0e5 * np.sqrt(9.869233e-16) / 1.0e-3  # J = J_BAR * Pc[bar] * sqrt(k[mD]/phi) / sigma_cos[mN/m]

FWL = 2100.0
RHO_W, RHO_O, RHO_G = 1030.0, 780.0, 230.0
SIGMA_OW, SIGMA_GW = 26.0, 50.0
# facies code -> (a, b, swirr) of Sw* = a J^b; facies 3 is tight (Sw = 1)
TRUTH = {1: (0.30, -0.45, 0.05), 2: (0.55, -0.30, 0.15)}
FACIES_NAMES = {1: "Good sand", 2: "Poor sand", 3: "Shale"}

CONTACTS = {
    "default": {"fwl": FWL, "rhoWater": RHO_W, "rhoOil": RHO_O, "rhoGas": RHO_G,
                "sigmaCosOw": SIGMA_OW, "sigmaCosGw": SIGMA_GW, "bo": 1.25, "bg": 0.005},
}


def true_j(tvdss, perm, phi, fwl=FWL):
    pc = (RHO_W - RHO_O) * G * (fwl - np.asarray(tvdss, dtype=float)) / 1.0e5
    return J_BAR * pc * np.sqrt(perm / phi) / SIGMA_OW


def true_sw(tvdss, perm, phi, facies, fwl=FWL):
    """Sw of the synthetic truth: per-facies J power law above the FWL, 1 below and in shale."""
    tvdss, perm, phi, facies = (np.asarray(a, dtype=float) for a in (tvdss, perm, phi, facies))
    sw = np.ones(tvdss.shape)
    for code, (a, b, swirr) in TRUTH.items():
        m = (facies == code) & (tvdss < fwl)
        j = true_j(tvdss[m], perm[m], phi[m], fwl)
        sw[m] = swirr + (1 - swirr) * np.minimum(1.0, a * j**b)
    return sw


def vertical_well(name: str, x: float, y: float, rng, noise: float, z_top=1990.0, z_base=2125.0, fwl=FWL) -> Well:
    z = np.arange(z_top, z_base, 0.25)
    n = z.size
    blocks = np.repeat(rng.choice([1, 1, 2, 2, 3], size=n // 16 + 1), 16)[:n]  # 4 m beds
    phi = np.where(blocks == 1, 0.25, np.where(blocks == 2, 0.15, 0.04)) + rng.normal(0, 0.02, n)
    phi = np.clip(phi, 0.01, 0.38)
    logk = np.where(blocks == 1, 0.5 + 9.0 * phi, np.where(blocks == 2, -1.0 + 10.0 * phi, -3.0)) + rng.normal(0, 0.25, n)
    perm = 10.0**logk
    sw = true_sw(z, perm, phi, blocks, fwl)
    if noise:
        sw = np.clip(sw + rng.normal(0, noise, n) * (blocks != 3) * (z < fwl), 0.0, 1.0)
    zone = np.where(z < 2050.0, 0, 1)
    df = pd.DataFrame({"MD": z + 25.0, "X": x, "Y": y, "TVDSS": z, "ZONE": zone, "PHIT": phi, "KLOGH": perm,
                       "SW": sw, "FACIES": blocks.astype(float)})
    return Well(name, x, y, 25.0, df)


def lateral_well(name: str, rng, sw_bias: float, depth=2060.0, fwl=FWL) -> Well:
    """A horizontal well in good sand whose resistivity-derived Sw reads ``sw_bias`` too high."""
    n = 1200
    md = 3000.0 + np.arange(n) * 0.5
    x = 2000.0 + np.arange(n) * 0.5
    z = np.full(n, depth) + 0.002 * np.arange(n)  # 89.9 degrees
    phi = np.clip(0.25 + rng.normal(0, 0.02, n), 0.05, 0.38)
    perm = 10.0 ** (0.5 + 9.0 * phi + rng.normal(0, 0.25, n))
    fac = np.ones(n)
    sw = np.clip(true_sw(z, perm, phi, fac, fwl) + sw_bias, 0, 1)
    df = pd.DataFrame({"MD": md, "X": x, "Y": 500.0, "TVDSS": z, "ZONE": 1, "PHIT": phi, "KLOGH": perm,
                       "SW": sw, "FACIES": fac})
    return Well(name, 0.0, 500.0, 25.0, df)


def make_project(noise: float = 0.0, seed: int = 1, n_wells: int = 5, lateral_bias: float | None = None,
                 fwl_by_well: dict | None = None) -> Project:
    rng = np.random.default_rng(seed)
    wells = []
    for i in range(n_wells):
        name = f"V{i + 1}"
        wells.append(vertical_well(name, 400.0 * i, 300.0 * (i % 2), rng, noise, fwl=(fwl_by_well or {}).get(name, FWL)))
    if lateral_bias is not None:
        wells.append(lateral_well("H1", rng, lateral_bias))
    p = Project(
        "synthetic saturation",
        wells=wells,
        curves=[CurveMeta("PHIT", "porosity", "v/v"), CurveMeta("KLOGH", "perm", "mD", scale="log"),
                CurveMeta("SW", "sw", "v/v"), CurveMeta("FACIES", "facies", kind="discrete", codes=FACIES_NAMES)],
        zones=[Zone(0, "Upper"), Zone(1, "Lower")],
    )
    p.update_geometry_curves()
    return p


def make_api(project: Project, tmp_path=None) -> Api:
    if tmp_path is not None:
        project.path = str(tmp_path)
    api = Api()
    api.set_project(project)
    return api


def call(api: Api, method: str, /, **params):
    env = json.loads(api.call(method, json.dumps(params)))
    assert env["ok"], env.get("error")
    return env["result"]


def fail(api: Api, method: str, /, **params) -> str:
    env = json.loads(api.call(method, json.dumps(params)))
    assert not env["ok"] and env["error"]["kind"] == "user", env
    return env["error"]["message"]


def decode(nd: dict) -> np.ndarray:
    """Decode a ``$nd`` wire array."""
    import base64

    spec = nd["$nd"]
    dtype = {"f4": "<f4", "f8": "<f8", "i4": "<i4", "i2": "<i2", "u1": "u1", "u4": "<u4"}[spec["dtype"]]
    return np.frombuffer(base64.b64decode(spec["b64"]), dtype=dtype).reshape(spec["shape"])
