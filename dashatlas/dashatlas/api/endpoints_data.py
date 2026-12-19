"""Datasets and dashboards: the API every host (Python, C#) answers the same way."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from .. import __version__, dashboards
from ..encoding import nd
from ..store import StoreError, from_frame, read_table_file, slug
from .core import ApiError, endpoint

SOURCE_APPS = (("simatlas", "SimAtlas", "Simulation results: maps, 3D, time series, wells, sections, ensembles"),
              ("logatlas", "LogAtlas", "Well logs: maps, log viewer, crossplots, 3D, petrophysics"))


def _ds(api, id: str):
    try:
        return api.catalog.get(id)
    except StoreError as exc:
        raise ApiError(str(exc)) from exc


@endpoint
def app_info(api):
    """Name, version and host; which LogAtlas / SimAtlas engines can supply data and visuals here."""
    apps = []
    for mod, name, desc in SOURCE_APPS:
        ok = importlib.util.find_spec(mod) is not None
        apps.append({"id": mod, "name": name, "description": desc, "available": ok, "samples": _app_samples(mod) if ok else []})
    return {"name": "DashAtlas", "version": __version__, "backend": "python", "desktop": api.window is not None,
            "home": str(dashboards.home()), "apps": apps, "datasets": len(api.catalog.all())}


def _app_samples(mod: str) -> list[dict]:
    try:
        if mod == "simatlas":
            from simatlas.samples import SAMPLES

            return [{"id": k, "name": v.get("name", k)} for k, v in SAMPLES.items()]
        from logatlas.samples import list_samples

        return [{"id": s["id"], "name": s["name"]} for s in list_samples() if s.get("available")]
    except Exception:  # noqa: BLE001 - a broken sibling app must not break this one
        return []


@endpoint
def datasets(api):
    """Every dataset's metadata (columns with kind, unit, labels, range) - no values."""
    return [ds.meta() for ds in api.catalog.all()]


@endpoint(cache=True)
def dataset_columns(api, id: str, columns: list | None = None):
    """Column values as binary arrays: ``{id, rows, columns: {name: $nd}}`` (all columns when omitted)."""
    ds = _ds(api, id)
    names = columns if columns is not None else [c.name for c in ds.columns]
    out: dict[str, Any] = {}
    for n in names:
        try:
            c = ds.column(n)
        except StoreError as exc:
            raise ApiError(str(exc)) from exc
        out[n] = nd(c.data, c.dtype)
    return {"id": ds.id, "rows": ds.rows, "columns": out}


@endpoint(mutates=True)
def dataset_import(api, path: str, name: str | None = None):
    """Read a CSV / TSV / Parquet / Arrow / Excel file into a new dataset."""
    p = Path(path)
    try:
        df = read_table_file(p)
        if df.empty:
            raise ApiError(f"{p.name}: no rows")
        ds = from_frame(df, slug(name or p.stem), name or p.stem, f"Imported from {p}", source="import")
    except StoreError as exc:
        raise ApiError(str(exc)) from exc
    api.catalog.add(ds, replace=False)
    api.invalidate()
    return ds.meta()


@endpoint(mutates=True)
def dataset_remove(api, id: str):
    """Forget an imported dataset (samples stay)."""
    ds = _ds(api, id)
    if ds.source == "sample":
        raise ApiError("sample datasets cannot be removed")
    api.catalog.remove(id)
    api.invalidate()
    return {"id": id}


@endpoint
def dashboards_list(api):
    """Saved dashboards and the bundled examples."""
    return dashboards.list_all()


@endpoint(mutates=True)
def dashboard_load(api, id: str):
    """A dashboard document; the app sources it uses (``doc.sources``) are opened first, and
    those that cannot be (app not installed, project moved) are listed in ``missingSources``."""
    from .endpoints_sources import ensure_source

    try:
        doc = dashboards.load(id)
    except StoreError as exc:
        raise ApiError(str(exc)) from exc
    missing = []
    for src in doc.get("sources") or []:
        try:
            ensure_source(api, src.get("app", ""), src.get("sample"), src.get("path"))
        except ApiError as exc:
            missing.append({**src, "error": str(exc)})
    if missing:
        doc["missingSources"] = missing
    return doc


@endpoint
def dashboard_save(api, doc: dict, id: str | None = None):
    """Write a dashboard document; returns its id (derived from the name when not given)."""
    try:
        return dashboards.save(doc, id)
    except StoreError as exc:
        raise ApiError(str(exc)) from exc


@endpoint
def dashboard_delete(api, id: str):
    try:
        return dashboards.delete(id)
    except StoreError as exc:
        raise ApiError(str(exc)) from exc


def _dialog_constant(kind: str):
    import webview

    fd = getattr(webview, "FileDialog", None)
    if fd is not None:
        return {"folder": fd.FOLDER, "files": fd.OPEN, "save": fd.SAVE}[kind]
    return {"folder": webview.FOLDER_DIALOG, "files": webview.OPEN_DIALOG, "save": webview.SAVE_DIALOG}[kind]


@endpoint
def pick_path(api, kind: str = "files", fileTypes: list | None = None):
    """Native open / folder dialog; ``{paths: []}`` when cancelled or without a desktop window."""
    if kind not in ("folder", "files"):
        raise ApiError("kind must be 'folder' or 'files'")
    if api.window is None:
        return {"paths": []}
    kwargs: dict[str, Any] = {"allow_multiple": kind == "files"}
    if fileTypes:
        kwargs["file_types"] = tuple(fileTypes)
    result = api.window.create_file_dialog(_dialog_constant(kind), **kwargs)
    if not result:
        return {"paths": []}
    return {"paths": [str(p) for p in ([result] if isinstance(result, str) else result)]}
