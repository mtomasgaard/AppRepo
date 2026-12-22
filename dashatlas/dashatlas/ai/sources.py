"""App sources for the agent layer: each source's listing (dataset metas and ready-made visuals)
through the engine's API, cached on disk (``<home>/cache/sources``) so `find` and the checks need
not open the projects again; and :func:`canvas_for`, a Canvas on a document with every dataset
it can bind (the engine's, plus those of the sources the document uses)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from .canvas import Canvas, load_catalog


class ApiSources:
    """App sources through the engine's API, with each source's listing (dataset metas and visuals)
    cached on disk so `find` and the checks need not open the projects again."""

    def __init__(self, api, cache: Path):
        self.api = api
        self.cache = cache
        self._apps: list[dict] | None = None
        from ..api import endpoints_sources  # noqa: PLC0415 - the stamp follows the visual definitions

        self._stamp = f"{Path(endpoints_sources.__file__).stat().st_mtime:.0f}"

    def apps(self) -> list[dict]:
        if self._apps is None:
            self._apps = self.api.invoke("source_apps")
        return self._apps

    def visuals(self, app: str, sample: str | None = None, path: str | None = None) -> dict:
        key = f"{app}|{sample or ''}|{path or ''}"
        f = self.cache / (re.sub(r"[^a-zA-Z0-9_.-]+", "_", key) + ".json")
        stamp = self._stamp + (f"|{Path(path).stat().st_mtime:.0f}" if path and Path(path).exists() else "")
        if f.exists():
            try:
                hit = json.loads(f.read_text(encoding="utf-8"))
                if hit.get("stamp") == stamp:
                    return hit
            except ValueError:
                pass
        metas = self.api.invoke("source_open", app=app, sample=sample, path=path)
        r = self.api.invoke("source_visuals", app=app, sample=sample, path=path)
        out = {"stamp": stamp, "source": r["source"], "metas": metas, "visuals": r["visuals"]}
        self.cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(out), encoding="utf-8")
        return out

    def opened(self) -> list[dict]:
        """every source listed before with the current visual definitions (cached listings): their datasets
        stay bindable from one command to the next without opening the projects again"""
        out = []
        if not self.cache.is_dir():
            return out
        for f in sorted(self.cache.glob("*.json")):
            try:
                hit = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if str(hit.get("stamp", "")).split("|")[0] == self._stamp and hit.get("source"):
                out.append(hit)
        return out



def canvas_for(api, doc: dict | None, page: int = 0, warn: Callable[[str], None] | None = None) -> Canvas:
    from .. import dashboards
    from ..api.endpoints_data import ensure_file

    sources = api.state.get("ai_sources")
    if sources is None:
        sources = api.state["ai_sources"] = ApiSources(api, dashboards.home() / "cache" / "sources")
    files = [s for s in (doc or {}).get("sources", []) if s.get("app") == "file"]
    for s in files:  # imported files are read under the ids the tiles use
        try:
            ensure_file(api, s)
        except Exception as exc:  # noqa: BLE001 - say which file failed, keep going
            if warn:
                warn(f"file {s.get('path')} could not be read: {exc}")
    metas = {m["id"]: m for m in api.invoke("datasets")}
    known: list[tuple[dict, list[dict]]] = [(hit["source"], hit["metas"]) for hit in sources.opened()]
    for key, ids in api.state.get("sources", {}).items():  # what the user opened in the palette
        app, sample, path = key.split("|", 2)
        known.append(({"app": app, **({"sample": sample} if sample else {}), **({"path": path} if path else {})}, [metas[i] for i in ids if i in metas]))
    for s in (doc or {}).get("sources", []):
        if s in files:
            continue
        try:
            r = sources.visuals(s.get("app"), s.get("sample"), s.get("path"))
            known.append((r["source"], r["metas"]))
        except Exception as exc:  # noqa: BLE001 - say which source failed, keep going
            if warn:
                warn(f"source {s} could not be opened: {exc}")
    def data(ds_id: str):
        """a dataset with its values; a source's dataset opens its project in the engine first"""
        if ds_id not in api.catalog:
            src = cv.ds_source.get(ds_id)
            if src:
                api.invoke("source_open", app=src.get("app"), sample=src.get("sample"), path=src.get("path"))
        return api.catalog.get(ds_id)

    # the engine's own datasets, then those of the projects: the same order whatever was opened first
    known.sort(key=lambda k: (k[0].get("app") or "", k[0].get("sample") or "", k[0].get("path") or ""))
    of_apps = {m["id"] for _, ms in known for m in ms}
    cv = Canvas(doc, catalog=load_catalog(), datasets=[m for i, m in metas.items() if i not in of_apps], page=page, sources=sources, data=data)
    for src, ms in known:
        cv.know_source(src, ms)
    return cv
