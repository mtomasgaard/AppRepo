"""Datasets and dashboards: the API every host (Python, C#) answers the same way."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from .. import __version__, dashboards
from ..encoding import nd
from ..store import StoreError, from_frame, import_types, read_table_file, slug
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
    apps = [{"id": mod, "name": name, "description": desc, "available": importlib.util.find_spec(mod) is not None}
            for mod, name, desc in SOURCE_APPS]
    return {"name": "DashAtlas", "version": __version__, "backend": "python", "desktop": api.window is not None,
            "home": str(dashboards.home()), "apps": apps, "datasets": len(api.catalog.all()),
            "importTypes": import_types()}


@endpoint
def source_apps(api, app: str | None = None):
    """The apps (or the one named) with the projects to choose from. Not part of app_info: listing imports the apps."""
    return [{**a, "samples": _app_samples(a["id"]) if a["available"] else []} for a in app_info(api)["apps"] if app in (None, a["id"])]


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
    """Read a CSV / TSV / Parquet / Arrow / Excel file into a dataset. A file that is already
    imported is read again into the same dataset (its new rows replace the old ones)."""
    p = Path(path).expanduser()
    known = _imported(api, p)
    ds = _read_file(p, known.id if known else slug(name or p.stem), name or (known.name if known else p.stem))
    api.catalog.add(ds, replace=known is not None)
    api.invalidate()
    return ds.meta()


def _imported(api, p: Path):
    """the dataset an earlier import made from this file"""
    return next((d for d in api.catalog.all() if d.source == "import" and d.path == str(p.resolve())), None)


def _read_file(p: Path, id: str, name: str):
    try:
        df = read_table_file(p)
        if df.empty:
            raise ApiError(f"{p.name}: no rows")
        ds = from_frame(df, id, name, f"Imported from {p}", source="import")
    except StoreError as exc:
        raise ApiError(str(exc)) from exc
    ds.path = str(p.resolve())
    return ds


def ensure_file(api, src: dict) -> None:
    """Open a file source of a dashboard (``{app: "file", path, id, name}``) under the id its tiles
    use; nothing to do when that dataset is open already."""
    id, path = str(src.get("id") or ""), str(src.get("path") or "")
    if not id or not path:
        raise ApiError("a file source has an id and a path")
    p = Path(path).expanduser()
    try:
        have = api.catalog.get(id)
    except StoreError:
        have = None
    if have is not None:
        if have.source == "import":
            return  # the same data, or a newer import the user chose for it
        raise ApiError(f"{p.name}: the id {id!r} belongs to another dataset")
    api.catalog.add(_read_file(p, id, str(src.get("name") or p.stem)))
    api.invalidate()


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
    """A dashboard document; the files and app sources it uses (``doc.sources``) are opened first,
    and those that cannot be (app not installed, file or project moved) are listed in ``missingSources``."""
    from .endpoints_sources import ensure_source

    try:
        doc = dashboards.load(id)
    except StoreError as exc:
        raise ApiError(str(exc)) from exc
    missing = []
    for src in doc.get("sources") or []:
        try:
            if src.get("app") == "file":
                ensure_file(api, src)
            else:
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
