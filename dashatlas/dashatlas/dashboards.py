"""Dashboard documents: JSON files. Examples ship read-only beside the sample datasets; the user's
own dashboards live in ``<home>/dashboards`` (``DASHATLAS_HOME``, else a per-user folder).

A user dashboard with the id of an example shadows it (saving an example keeps your copy)."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from .store import StoreError, samples_dir

FORMAT = "dashatlas/1"


def home() -> Path:
    env = os.environ.get("DASHATLAS_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "DashAtlas"
    return Path.home() / ".dashatlas"


def _examples() -> Path:
    return samples_dir() / "dashboards"


def _user() -> Path:
    return home() / "dashboards"


_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _check_id(id: str) -> str:
    if not isinstance(id, str) or not _ID.match(id):
        raise StoreError(f"bad dashboard id {id!r} (lower-case letters, digits, - and _)")
    return id


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:48]
    return s or "dashboard"


def _entry(path: Path, source: str) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {"id": path.stem, "name": doc.get("name") or path.stem, "source": source,
            "description": doc.get("description", ""), "pages": len(doc.get("pages") or []),
            "modified": path.stat().st_mtime * 1000}


def list_all() -> list[dict]:
    out: dict[str, dict] = {}
    for folder, source in ((_examples(), "example"), (_user(), "user")):
        if folder.is_dir():
            for p in sorted(folder.glob("*.json")):
                e = _entry(p, source)
                if e:
                    if source == "user" and e["id"] in out:
                        e["shadows"] = True
                    out[e["id"]] = e
    return sorted(out.values(), key=lambda e: (e["source"] != "user", e["name"].lower()))


def load(id: str) -> dict:
    _check_id(id)
    for folder in (_user(), _examples()):
        p = folder / f"{id}.json"
        if p.exists():
            doc = json.loads(p.read_text(encoding="utf-8"))
            doc["id"] = id
            return doc
    raise StoreError(f"no dashboard {id!r}")


def save(doc: dict, id: str | None = None) -> dict:
    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list):
        raise StoreError("a dashboard needs a list of pages")
    folder = _user()
    if id:
        _check_id(id)
    else:  # a new dashboard never replaces one that happens to have the same name
        base = id = slugify(doc.get("name", ""))
        k = 2
        while (folder / f"{id}.json").exists():
            id, k = f"{base}-{k}", k + 1
    folder.mkdir(parents=True, exist_ok=True)
    doc = {**doc, "format": FORMAT, "id": id, "saved": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tmp = folder / f".{id}.json.tmp"
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, folder / f"{id}.json")
    return {"id": id, "path": str(folder / f"{id}.json")}


def delete(id: str) -> dict:
    p = _user() / f"{_check_id(id)}.json"
    if not p.exists():
        raise StoreError(f"{id!r} is not one of your dashboards (examples cannot be deleted)")
    p.unlink()
    return {"id": id}
