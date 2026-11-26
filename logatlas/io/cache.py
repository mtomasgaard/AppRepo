"""Binary cache of parsed projects, so re-opening a large project skips parsing.

Parsing hundreds of LAS / RMS / CSV files is the bulk of opening a large field (tens of
seconds); the parsed :class:`~logatlas.model.Project` is written once to a per-user cache
folder and read back (a few seconds) the next time the same, unchanged folder is opened.

Validity: an entry is used only when everything the project is built from is unchanged -
the manifest's content, and the path, size and modification time (ns) of every file the
project reads (well files, picks, wellheads, trajectories, polylines, project.json) - and
the loader code is the same (a hash of the ``logatlas.io`` modules, ``families.py`` and
``model.py``). Anything else (a file edited, added or removed, a newer LogAtlas) misses and
the project is parsed again; the stale entry is replaced. User edits (exclusions,
position-uncertainty settings) are kept apart in their sidecar and applied after loading,
so they never touch the cache.

Location: ``LOGATLAS_CACHE_DIR``, else the platform's user cache folder (``%LOCALAPPDATA%``
on Windows, ``~/Library/Caches`` on macOS, ``$XDG_CACHE_HOME`` or ``~/.cache`` elsewhere)
under ``logatlas/projects``. ``LOGATLAS_CACHE_DIR=off`` disables it. Only projects whose
source files total at least ``LOGATLAS_CACHE_MIN_MB`` (default 20 MB) are cached - small
ones parse in well under a second - and at most ``LOGATLAS_CACHE_KEEP`` (default 3)
projects are kept, least recently used dropped first.

The entries are Python pickles: they are read only from this private folder, which only
LogAtlas writes, like any other per-user application cache.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pickle
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model import Project
    from .project import Sources

log = logging.getLogger(__name__)
CACHE_FORMAT = 1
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
    h.update(f"{CACHE_FORMAT}|{_code_hash()}|{src.root}|".encode())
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


def load(src: "Sources") -> tuple["Project | None", str | None]:
    """(cached project or None, key to store under or None when caching does not apply)."""
    folder = cache_dir()
    if folder is None or src.root is None:
        return None, None
    key, total = source_key(src)
    if total < _min_bytes():
        return None, None
    path = folder / f"{key}.pickle"
    if not path.is_file():
        return None, key
    try:
        with open(path, "rb") as fh:
            project = pickle.load(fh)
        os.utime(path)  # least recently used is dropped first
        log.info("project read from cache %s", path)
        return project, key
    except Exception:  # noqa: BLE001 - a broken entry is a miss, never an error
        log.warning("project cache entry %s unreadable; parsing the project", path, exc_info=True)
        try:
            path.unlink()
        except OSError:
            pass
        return None, key


def store(key: str | None, project: "Project") -> None:
    """Write the freshly parsed ``project`` under ``key`` (atomically; failures only logged)."""
    folder = cache_dir()
    if key is None or folder is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(project, _SyncedWriter(fh), protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, folder / f"{key}.pickle")
        _prune(folder)
    except Exception:  # noqa: BLE001 - a cache that cannot be written is just not used
        log.warning("could not write the project cache", exc_info=True)
        try:
            os.unlink(tmp)  # type: ignore[possibly-undefined]
        except (OSError, NameError):
            pass


class _SyncedWriter:
    """File writer that flushes to disk every 256 MB: a cache file of several GB written in
    one go piles up as dirty page cache, which counts against the process's memory limit
    (a container / job object) and got the engine killed while opening a 2,500-well field."""

    STEP = 256 * 1024 * 1024

    def __init__(self, fh) -> None:
        self.fh, self.pending = fh, 0

    def write(self, data) -> int:
        n = self.fh.write(data)
        self.pending += memoryview(data).nbytes
        if self.pending >= self.STEP:
            self.fh.flush()
            os.fsync(self.fh.fileno())
            if hasattr(os, "posix_fadvise"):
                os.posix_fadvise(self.fh.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
            self.pending = 0
        return n


def _prune(folder: Path) -> None:
    try:
        keep = max(1, int(os.environ.get("LOGATLAS_CACHE_KEEP", "3")))
    except ValueError:
        keep = 3
    entries = sorted(folder.glob("*.pickle"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in entries[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
