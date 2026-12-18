"""Persistence of the user's data-quality edits for a project.

Edits are decisions the user makes *about* the data - which stretches of
which wells not to use, and how uncertain well positions are assumed to be.
They are kept apart from the data itself, in a small sidecar file
``logatlas.edits.json`` inside the project folder (or under ``~/.logatlas``
when the folder is read-only or the project has no folder), so the source
files are never modified and the edits travel with the project.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from .model import Exclusion, Project

EDITS_FILENAME = "logatlas.edits.json"
log = logging.getLogger(__name__)


def _fallback_path(project: Project) -> Path:
    key = hashlib.sha1((project.path or project.name).encode("utf-8")).hexdigest()[:16]
    return Path.home() / ".logatlas" / "edits" / f"{key}.json"


def edits_paths(project: Project) -> list[Path]:
    """Candidate sidecar locations, preferred first."""
    paths = []
    if project.path and Path(project.path).is_dir():
        paths.append(Path(project.path) / EDITS_FILENAME)
    paths.append(_fallback_path(project))
    return paths


def load_edits(project: Project) -> Path | None:
    """Apply saved edits to ``project`` (exclusions, position-uncertainty settings).

    Returns the file they came from, or None. A damaged file is ignored with a
    warning rather than blocking the project from opening.
    """
    for path in edits_paths(project):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            project.exclusions = [
                ex for ex in (Exclusion.from_dict(d) for d in data.get("exclusions") or []) if ex.well in project.wells
            ]
            settings = data.get("positionUncertainty")
            if isinstance(settings, dict):
                project.meta["positionUncertainty"] = {
                    k: float(settings[k]) for k in ("inclinationDeg", "depthFraction", "approxFraction") if k in settings
                }
            return path
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("ignoring unreadable edits file %s: %s", path, exc)
            project.meta.setdefault("warnings", []).append(f"Could not read saved data-quality edits ({path.name}): {exc}")
    return None


def save_edits(project: Project) -> Path | None:
    """Write the project's edits to the first writable sidecar location. Returns it."""
    payload = {
        "version": 1,
        "exclusions": [ex.to_dict() for ex in project.exclusions],
        "positionUncertainty": project.position_uncertainty_settings(),
    }
    text = json.dumps(payload, indent=2) + "\n"
    for path in edits_paths(project):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return path
        except OSError as exc:
            log.warning("cannot write edits to %s: %s", path, exc)
    return None
