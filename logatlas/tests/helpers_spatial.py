"""Synthetic projects with KNOWN spatial structure for the spatial-analysis tests."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from logatlas.analysis.variogram import VariogramModel
from logatlas.model import CurveMeta, Project, Well, Zone

CURVE = "PHIT"


def fft_field(nx: int, ny: int, cell: float, model: VariogramModel, rng: np.random.Generator) -> np.ndarray:
    """Unconditional stationary Gaussian field (mean 0) by circulant embedding.

    The covariance is laid out on a periodic grid twice the size of the
    target, its FFT gives the spectrum, and coloured noise = IFFT(sqrt(spectrum)
    x FFT(white noise)). Returns shape (ny, nx); cell (0, 0) is at the origin.
    """
    n2x, n2y = 2 * nx, 2 * ny
    ox = np.arange(n2x)
    oy = np.arange(n2y)
    ox = np.where(ox > n2x // 2, ox - n2x, ox) * cell
    oy = np.where(oy > n2y // 2, oy - n2y, oy) * cell
    dx, dy = np.meshgrid(ox, oy)
    cov = model.covariance(model.reduced_distance(dx, dy))
    lam = np.clip(np.fft.fft2(cov).real, 0, None)
    noise = rng.standard_normal((n2y, n2x))
    f = np.fft.ifft2(np.sqrt(lam) * np.fft.fft2(noise)).real
    return f[:ny, :nx]


def sample_grid(field: np.ndarray, cell: float, x, y) -> np.ndarray:
    """Nearest-cell lookup of a field whose cell (0,0) is centred at (0,0)."""
    i = np.clip(np.rint(np.asarray(x) / cell).astype(int), 0, field.shape[1] - 1)
    j = np.clip(np.rint(np.asarray(y) / cell).astype(int), 0, field.shape[0] - 1)
    return field[j, i]


def well_frame(md, x, y, tvdss, zone, values) -> pd.DataFrame:
    return pd.DataFrame(
        {"MD": md, "X": x, "Y": y, "TVDSS": tvdss, "ZONE": np.asarray(zone, dtype=int), CURVE: values}
    )


def vertical_well(name, x, y, top, base, step, values_fn, pad: float = 5.0, zone_code: int = 0) -> Well:
    """Vertical well with zone ``zone_code`` from ``top`` to ``base`` (TVDSS) and unzoned
    pads above and below. ``values_fn(tvdss) -> values``."""
    tvd = np.arange(top - pad, base + pad, step)
    zone = np.where((tvd >= top) & (tvd < base), zone_code, -1)
    return Well(name, x, y, data=well_frame(tvd.copy(), np.full(tvd.size, x), np.full(tvd.size, y), tvd, zone, values_fn(tvd)))


def project_of(wells, zones=("Z",)) -> Project:
    return Project(
        "synthetic",
        wells=wells,
        curves=[CurveMeta(CURVE, family="porosity", unit="v/v")],
        zones=[Zone(i, z) for i, z in enumerate(zones)],
    )


def random_locations(n, rng, lo=1000.0, hi=9000.0):
    return rng.uniform(lo, hi, n), rng.uniform(lo, hi, n)


def layered_field_project(
    n_wells=50, n_layers=10, model: VariogramModel | None = None, seed=1, thickness=50.0, step=0.5,
    domain=10000.0, cell=50.0, mean=0.2,
) -> tuple[Project, VariogramModel]:
    """Vertical wells through one zone made of ``n_layers`` equal layers; each layer
    carries an independent realisation of the same 2D field (``model``), constant
    within the layer. A horizontal variogram with the same ``nLayers`` sees exactly
    the 2D field values, with n_layers x the pairs of a single realisation."""
    rng = np.random.default_rng(seed)
    model = model or VariogramModel("spherical", 0.0, 1.0, 2000.0)
    n = int(domain / cell)
    fields = [fft_field(n, n, cell, model, rng) for _ in range(n_layers)]
    xs, ys = random_locations(n_wells, rng, 0.1 * domain, 0.9 * domain)
    top = 2000.0
    wells = []
    for k in range(n_wells):
        layer_vals = np.array([sample_grid(f, cell, xs[k], ys[k]) for f in fields])

        def values(tvd, lv=layer_vals):
            idx = np.clip(((tvd - top) / (thickness / n_layers)).astype(int), 0, n_layers - 1)
            return mean + lv[idx]

        wells.append(vertical_well(f"W{k:02d}", xs[k], ys[k], top, top + thickness, step, values))
    return project_of(wells), model


def ar1_project(n_wells=30, practical_range=10.0, thickness=200.0, step=0.2, seed=2, sill=1.0) -> Project:
    """Vertical wells whose log is a stationary 1D Gaussian process with an exponential
    covariance of the given practical range (exact AR(1) recursion on the samples)."""
    rng = np.random.default_rng(seed)
    rho = math.exp(-3.0 * step / practical_range)
    xs, ys = random_locations(n_wells, rng)
    wells = []
    for k in range(n_wells):
        def values(tvd):
            e = rng.standard_normal(tvd.size)
            v = np.empty(tvd.size)
            v[0] = e[0]
            s = math.sqrt(1 - rho * rho)
            for i in range(1, tvd.size):
                v[i] = rho * v[i - 1] + s * e[i]
            return math.sqrt(sill) * v

        wells.append(vertical_well(f"V{k:02d}", xs[k], ys[k], 2000.0, 2000.0 + thickness, step, values))
    return project_of(wells)


def trend_project(n_wells=30, gradient_per_km=0.05, azimuth=90.0, noise=0.002, seed=3) -> Project:
    """Zone-average porosity with a planted linear lateral trend."""
    rng = np.random.default_rng(seed)
    xs, ys = random_locations(n_wells, rng)
    a = math.radians(azimuth)
    wells = []
    for k in range(n_wells):
        val = 0.2 + gradient_per_km / 1000 * ((xs[k] - 5000) * math.sin(a) + (ys[k] - 5000) * math.cos(a))
        val += noise * rng.standard_normal()
        wells.append(vertical_well(f"T{k:02d}", xs[k], ys[k], 2000.0, 2030.0, 0.5, lambda t, v=val: np.full(t.size, v)))
    return project_of(wells)


def clustered_project(seed=4, n_uniform=15, n_cluster=35) -> tuple[Project, float]:
    """Property rising linearly west->east from 0 to 1 over a 10 km square (true mean 0.5);
    most wells are drilled in a cluster in the east (high values)."""
    rng = np.random.default_rng(seed)
    xu, yu = rng.uniform(0, 10000, n_uniform), rng.uniform(0, 10000, n_uniform)
    xc, yc = rng.uniform(8000, 9500, n_cluster), rng.uniform(4000, 6000, n_cluster)
    xs, ys = np.r_[xu, xc], np.r_[yu, yc]
    wells = [
        vertical_well(f"C{k:02d}", xs[k], ys[k], 2000.0, 2020.0, 0.5, lambda t, v=xs[k] / 10000: np.full(t.size, v))
        for k in range(len(xs))
    ]
    return project_of(wells), 0.5


def horizontal_well(name, x0, y0, azimuth, length, top, thickness, step, values_fn, zone_code=0) -> Well:
    """Well that drops vertically to mid-zone then runs horizontally for ``length`` metres."""
    vert = np.arange(top - 5, top + thickness / 2, step)
    lat = np.arange(step, length, step)
    a = math.radians(azimuth)
    md = np.r_[vert - (top - 5), vert[-1] - (top - 5) + lat]
    x = np.r_[np.full(vert.size, x0), x0 + lat * math.sin(a)]
    y = np.r_[np.full(vert.size, y0), y0 + lat * math.cos(a)]
    tvd = np.r_[vert, np.full(lat.size, vert[-1])]
    zone = np.where(tvd >= top, zone_code, -1)
    return Well(name, x0, y0, data=well_frame(md, x, y, tvd, zone, values_fn(x, y, tvd)))
