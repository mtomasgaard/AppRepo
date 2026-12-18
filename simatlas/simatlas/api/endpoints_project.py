"""Project: samples, open a store, the summary every view starts from."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .. import __version__, samples, store
from ..analysis import props
from ..grid import affine_fit
from .core import ApiError, endpoint
from .endpoints_map import origin_of


@endpoint
def app_info(api):
    return {"version": __version__, "samples": [{"id": k, "label": v["label"]} for k, v in samples.SAMPLES.items()],
            "startup": api.state.get("startup") or {}, "hasWindow": api.window is not None}


def _open(api, path: Path):
    try:
        api.set_project(store.open_project(path))
    except store.StoreError as exc:
        raise ApiError(str(exc)) from None
    return project_summary(api)


@endpoint(mutates=True)
def open_sample(api, id: str):
    try:
        path = samples.sample_path(id)
    except KeyError as exc:
        raise ApiError(str(exc)) from None
    except OSError as exc:
        raise ApiError(f"Could not prepare sample {id!r}: {exc}") from None
    return _open(api, path)


@endpoint(mutates=True)
def open_project(api, path: str):
    p = Path(path).expanduser()
    if not (p / "manifest.json").exists():
        raise ApiError(f"{p} is not a SimAtlas store (no manifest.json). Convert results first: "
                       "python -m simatlas convert CASE.DATA out.simatlas")
    return _open(api, p)


@endpoint
def pick_folder(api):
    if api.window is None:
        raise ApiError("Folder dialogs need the desktop window.")
    import webview

    res = api.window.create_file_dialog(webview.FOLDER_DIALOG)
    return {"path": res[0] if res else None}


@endpoint
def project_summary(api):
    p = api.require_project()
    g = p.grid
    runs = []
    for r in p.runs.values():
        runs.append({
            "id": r.id, "name": r.name, "nsteps": r.nsteps, "dates": r.dates, "days": r.days,
            "props": props.available(p, r), "nvectors": len(r.vector_names()),
            "wells": len(r.well_names()), "source": r.meta.get("source"),
            "ensemble": r.ensemble, "realization": r.realization,
        })
    affine = affine_fit(g.pillar_xy(None)) if g.pillars_vertical else None
    return {
        "name": p.name, "path": str(p.path), "crs": p.crs, "units": p.units,
        "grid": {"nx": g.nx, "ny": g.ny, "nz": g.nz, "nactive": g.nactive, "bbox": g.bbox,
                 "layerCounts": np.diff(g.layer_offsets).tolist(), "affine": affine,
                 "verticalPillars": g.pillars_vertical, "origin": origin_of(p)},
        "zones": p.manifest.get("zones") or [],
        "regions": p.manifest.get("regions") or {},
        "static": props.available(p, None),
        "runs": runs,
        "ensembles": [{"name": k, "members": v} for k, v in p.ensembles().items()],
    }
