"""Cache of parsed projects, so re-opening a large project skips parsing.

Parsing hundreds of LAS / RMS / CSV files is the bulk of opening a large field (tens of
seconds); the parsed :class:`~logatlas.model.Project` is written once to a per-user cache
folder as a columnar project folder (``logatlas.io.columnar``, the same format as a
converted project) and memory-mapped back the next time the same, unchanged folder is
opened.

Validity: an entry is used only when everything the project is built from is unchanged -
the manifest's content, and the path, size and modification time (ns) of every file the
project reads (well files, picks, wellheads, trajectories, polylines, project.json) - and
the loader code is the same (a hash of the ``logatlas.io`` modules, ``families.py``,
``model.py`` and ``marking.py``) and the columnar format version too. All of it is one key,
the entry's name, and is checked again against the entry's manifest. Anything else (a file
edited, added or removed, a newer LogAtlas) misses and the project is parsed again; a
damaged entry is a miss, never an error. User edits (exclusions, position-uncertainty
settings) are kept apart in their sidecar beside the source and applied after loading, so
they never touch the cache. Nothing is unpickled: the entries are data only.

Location: ``LOGATLAS_CACHE_DIR``, else the platform's user cache folder (``%LOCALAPPDATA%``
on Windows, ``~/Library/Caches`` on macOS, ``$XDG_CACHE_HOME`` or ``~/.cache`` elsewhere)
under ``logatlas/projects``. ``LOGATLAS_CACHE_DIR=off`` disables it. Only projects whose
source files total at least ``LOGATLAS_CACHE_MIN_MB`` (default 20 MB) are cached - small
ones parse in well under a second - and at most ``LOGATLAS_CACHE_KEEP`` (default 3)
projects are kept, least recently used dropped first.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from . import columnar

if TYPE_CHECKING:
    from ..model import Project
    from .project import Sources

log = logging.getLogger(__name__)
CACHE_FORMAT = 2  # 1 was a pickle of the Project
_CODE_HASH: str | None = None


def cache_dir() -> Path | None:
    env = os.environ.get("LOGATLAS_CACHE_DIR")
    if env is not None:
        return None if env.strip().lower() in ("", "0", "off", "none", "false") else Path(env).expanduser()
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "logatlas" / "projects"


def _code_hash() -> str:
    """Hash of the loader code: a changed parser must never be served an old parse."""
    global _CODE_HASH
    if _CODE_HASH is None:
        pkg = Path(__file__).resolve().parent.parent
        h = hashlib.blake2b(digest_size=12)
        for f in sorted((pkg / "io").glob("*.py")) + [pkg / "families.py", pkg / "model.py", pkg / "marking.py"]:
            h.update(f.name.encode())
            h.update(f.read_bytes())
        _CODE_HASH = h.hexdigest()
    return _CODE_HASH


def _inputs(src: "Sources") -> list[str]:
    files = list(src.logs) + list(src.tops) + list(src.wellheads) + list(src.trajectories)
    files += [p["file"] for p in src.polylines if p.get("file")]
    if src.root:
        files.append(str(Path(src.root) / "project.json"))
    return sorted(dict.fromkeys(str(Path(f).resolve()) for f in files))


def source_key(src: "Sources") -> tuple[str, int]:
    """(key, total bytes of the inputs) for the project described by ``src``."""
    h = hashlib.blake2b(digest_size=16)
    h.update(f"{CACHE_FORMAT}|{columnar.VERSION}|{_code_hash()}|{src.root}|".encode())
    h.update(json.dumps(src.manifest, sort_keys=True, default=str).encode())
    h.update(json.dumps(src.warnings).encode())
    total = 0
    for f in _inputs(src):
        try:
            st = os.stat(f)
            h.update(f"|{f}|{st.st_size}|{st.st_mtime_ns}".encode())
            total += st.st_size
        except OSError:
            h.update(f"|{f}|missing".encode())
    return h.hexdigest(), total


def _min_bytes() -> float:
    try:
        return float(os.environ.get("LOGATLAS_CACHE_MIN_MB", "20")) * 1e6
    except ValueError:
        return 20e6


def entry_path(folder: Path, key: str) -> Path:
    return folder / f"{key}{columnar.SUFFIX}"


def load(src: "Sources") -> tuple["Project | None", str | None]:
    """(cached project or None, key to store under or None when caching does not apply)."""
    folder = cache_dir()
    if folder is None or src.root is None:
        return None, None
    key, total = source_key(src)
    if total < _min_bytes():
        return None, None
    path = entry_path(folder, key)
    if not path.is_dir():
        return None, key
    try:
        project = columnar.load(path, expected={"sourceKey": key})
    except Exception:  # noqa: BLE001 - a broken entry is a miss, never an error
        log.warning("project cache entry %s unreadable; parsing the project", path, exc_info=True)
        shutil.rmtree(path, ignore_errors=True)
        return None, key
    try:
        os.utime(path / columnar.MANIFEST)  # least recently used is dropped first
    except OSError:
        pass
    project.path = src.root  # the project is the source folder (edits live beside it), not the entry
    project.meta["sources"] = src
    log.info("project read from cache %s", path)
    return project, key


def store(key: str | None, project: "Project") -> None:
    """Write the freshly parsed ``project`` under ``key`` (failures only logged)."""
    folder = cache_dir()
    if key is None or folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = entry_path(folder, key)
        if not path.exists():
            columnar.save(project, path, extra={"sourceKey": key})
        _prune(folder)
    except Exception:  # noqa: BLE001 - a cache that cannot be written is just not used
        log.warning("could not write the project cache", exc_info=True)


def _prune(folder: Path) -> None:
    try:
        keep = max(1, int(os.environ.get("LOGATLAS_CACHE_KEEP", "3")))
    except ValueError:
        keep = 3
    import time

    for stale in list(folder.glob("*.pickle")) + list(folder.glob(f"*{columnar.SUFFIX}.tmp-*")):
        try:  # the pickles of earlier versions; folders of a write interrupted over a day ago
            if stale.is_file():
                stale.unlink()
            elif time.time() - stale.stat().st_mtime > 86400:
                shutil.rmtree(stale)
        except OSError:
            pass

    def used(p: Path) -> float:
        try:
            return (p / columnar.MANIFEST).stat().st_mtime
        except OSError:
            return 0.0

    entries = sorted((p for p in folder.glob(f"*{columnar.SUFFIX}") if p.is_dir()), key=used, reverse=True)
    for old in entries[keep:]:
        shutil.rmtree(old, ignore_errors=True)  # an entry still mapped by a running app (Windows) stays
