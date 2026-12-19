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
            self._apps = self.api.invoke("app_info")["apps"]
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



def canvas_for(api, doc: dict | None, page: int = 0, warn: Callable[[str], None] | None = None) -> Canvas:
    from .. import dashboards

    sources = api.state.get("ai_sources")
    if sources is None:
        sources = api.state["ai_sources"] = ApiSources(api, dashboards.home() / "cache" / "sources")
    metas = {m["id"]: m for m in api.invoke("datasets")}
    for s in (doc or {}).get("sources", []):
        try:
            for m in sources.visuals(s.get("app"), s.get("sample"), s.get("path"))["metas"]:
                metas[m["id"]] = m
        except Exception as exc:  # noqa: BLE001 - say which source failed, keep going
            if warn:
                warn(f"source {s} could not be opened: {exc}")
    return Canvas(doc, catalog=load_catalog(), datasets=list(metas.values()), page=page, sources=sources)
