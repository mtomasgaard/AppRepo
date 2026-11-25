"""Geostatistics endpoints: variograms, anisotropy, trends, maps, declustering, spacing.

Thin wrappers over :mod:`logatlas.analysis.spatial`; wire types are documented
in ``frontend/src/lib/api/types.spatial.ts``.
"""

from __future__ import annotations

from contextlib import contextmanager

import numpy as np

from ..analysis import spatial
from ..encoding import nd
from ..model import Cutoff, Filter
from .core import ApiError, endpoint


@contextmanager
def _user_errors():
    """Analysis functions signal bad input / empty selections with ValueError."""
    try:
        yield
    except ValueError as exc:
        raise ApiError(str(exc)) from exc


def _cutoffs(net) -> list[Cutoff] | None:
    if not net:
        return None
    return [Cutoff(c["curve"], c.get("min"), c.get("max")) for c in net if c.get("curve")]


def _lags_json(lags: dict) -> dict:
    return {"h": lags["h"].tolist(), "gamma": lags["gamma"].tolist(), "nPairs": lags["nPairs"].tolist()}


def _variogram_json(res: dict) -> dict:
    res["lags"] = _lags_json(res["lags"])
    res["edges"] = res["edges"].tolist()
    if res.get("perWell"):
        res["perWell"] = [
            {"well": p["well"], "h": p["h"].tolist(), "gamma": p["gamma"].tolist(), "nPairs": p["nPairs"].tolist()}
            for p in res["perWell"]
        ]
    return res


@endpoint(cache=True)
def variogram(
    api, curve: str, direction: str = "vertical", zone: str | None = None, filter: dict | None = None,
    transform: str = "none", standardize: bool = False, nLags: int | None = None, lag: float | None = None,
    model: dict | None = None, fit: str = "auto", modelType: str = "best", minPairs: int | None = None,
    coordinate: str = "tvdss", step: float | None = None, bandwidth: float | None = None, perWell: bool = False,
    nLayers: int = 10, horizontalStep: float = 50.0, azimuth: float | None = None, azimuthTolerance: float = 22.5,
):
    """Experimental variogram (vertical along wells or horizontal within zone layers) with a fitted model."""
    project = api.require_project()
    if curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    flt = Filter.from_dict(filter)
    with _user_errors():
        if direction == "vertical":
            res = spatial.vertical_variogram(
                project, curve, flt, zone, coordinate, transform, standardize, lag, nLags, step, bandwidth,
                model, fit, modelType, perWell, minPairs if minPairs is not None else 30,
            )
        elif direction == "horizontal":
            res = spatial.horizontal_variogram(
                project, curve, flt, zone, transform, standardize, lag, nLags, nLayers, horizontalStep,
                azimuth, azimuthTolerance, bandwidth, model, fit, modelType, minPairs if minPairs is not None else 10,
            )
        else:
            raise ApiError("direction must be 'vertical' or 'horizontal'.")
    return _variogram_json(res)


@endpoint(cache=True)
def variogram_map(
    api, curve: str, zone: str | None = None, filter: dict | None = None, nLayers: int = 10,
    horizontalStep: float = 50.0, lag: float | None = None, nLags: int | None = None, transform: str = "none",
    standardize: bool = False,
):
    """2D horizontal variogram surface on a (dx, dy) lag grid, for spotting anisotropy."""
    project = api.require_project()
    if curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    with _user_errors():
        res = spatial.variogram_surface(
            project, curve, Filter.from_dict(filter), zone, nLayers, horizontalStep, lag, nLags, transform, standardize
        )
    res["gamma"] = nd(res["gamma"], "f4")
    res["nPairs"] = nd(res["nPairs"], "i4")
    return res


@endpoint(cache=True)
def anisotropy(
    api, curve: str, zone: str | None = None, filter: dict | None = None, azimuths: list[float] | None = None,
    azimuthTolerance: float = 22.5, bandwidth: float | None = None, lag: float | None = None,
    nLags: int | None = None, nLayers: int = 10, horizontalStep: float = 50.0, transform: str = "none",
    standardize: bool = False, modelType: str = "spherical", minPairs: int = 10,
):
    """Directional horizontal variograms (common nugget/sill, range per azimuth) and the anisotropy ellipse."""
    project = api.require_project()
    if curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    with _user_errors():
        res = spatial.anisotropy(
            project, curve, Filter.from_dict(filter), zone, azimuths, azimuthTolerance, bandwidth, lag, nLags,
            nLayers, horizontalStep, transform, standardize, modelType, minPairs,
        )
    for d in res["directions"]:
        d["lags"] = _lags_json(d["lags"])
    return res


@endpoint(cache=True)
def lateral_trend(
    api, variable: str, zone: str, curve: str | None = None, filter: dict | None = None, net: list[dict] | None = None,
    order: int = 1, grid: dict | None = None, weights: str = "idw", k: int = 6, nPermutations: int = 999,
    requireComplete: bool = True,
):
    """Polynomial trend surface (order 1/2) of a per-well zone value, with Moran's I of values and residuals."""
    project = api.require_project()
    with _user_errors():
        res = spatial.lateral_trend(
            project, zone, variable, Filter.from_dict(filter), curve, _cutoffs(net), int(order), grid, weights, k,
            int(nPermutations), requireComplete,
        )
    res["surface"] = nd(res["surface"], "f4")
    return res


@endpoint(cache=True)
def interpolate_map(
    api, variable: str, zone: str, curve: str | None = None, filter: dict | None = None, net: list[dict] | None = None,
    algorithm: str = "kriging", model: dict | None = None, grid: dict | None = None, power: float = 2.0,
    neighbours: int | None = None, trendOrder: int = 0, crossValidate: bool = True, maxDistance: float | None = None,
    hullMargin: float | None = None, mergeDistance: float | None = None, requireComplete: bool = True,
    clip: bool = False, calibrateStd: bool = False,
):
    """Map one value per well onto a regular grid (kriging / IDW / nearest / trend) with LOO cross-validation.

    The interpolation method is named ``algorithm`` (not ``method``): ``Api.invoke(method, **params)``
    cannot receive a parameter called ``method``.
    """
    project = api.require_project()
    with _user_errors():
        res = spatial.interpolate(
            project, zone, variable, Filter.from_dict(filter), curve, _cutoffs(net), algorithm, model, grid,
            float(power), neighbours, int(trendOrder), crossValidate, maxDistance, hullMargin, mergeDistance,
            requireComplete, bool(clip), bool(calibrateStd),
        )
    res["estimate"] = nd(res["estimate"], "f4")
    res["std"] = nd(res["std"], "f4") if res["std"] is not None else None
    return res


@endpoint(cache=True)
def declustering(
    api, curve: str, zone: str | None = None, filter: dict | None = None, cellSizes: list[float] | None = None,
    level: str | None = None, nOffsets: int = 5, bins: int = 30, cellChoice: str = "spacing",
):
    """Cell declustering: naive vs declustered mean over cell sizes, chosen size, per-well weights."""
    project = api.require_project()
    if curve not in project.curves:
        raise ApiError(f"Unknown curve {curve!r}.")
    with _user_errors():
        res = spatial.declustering(
            project, curve, Filter.from_dict(filter), zone, cellSizes, level, int(nOffsets), int(bins), cellChoice
        )
    res["cellSizes"] = res["cellSizes"].tolist()
    res["declusteredMeans"] = res["declusteredMeans"].tolist()
    res["histogram"] = {k: np.asarray(v).tolist() for k, v in res["histogram"].items()}
    return res


@endpoint(cache=True)
def well_spacing(api, zone: str | None = None, filter: dict | None = None, bins: int = 20):
    """Data-configuration diagnostics: nearest-neighbour distances, pairwise histogram, hull area, density."""
    project = api.require_project()
    with _user_errors():
        res = spatial.well_spacing(project, Filter.from_dict(filter), zone, int(bins))
    res["pairwise"]["edges"] = np.asarray(res["pairwise"]["edges"]).tolist()
    res["pairwise"]["counts"] = np.asarray(res["pairwise"]["counts"]).tolist()
    return res
