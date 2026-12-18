"""Registry of the bundled sample projects.

The sample folders live in ``data/`` beside the ``logatlas`` package directory
(a source checkout or an editable install). Set ``LOGATLAS_DATA`` to point at
another folder that holds ``volve/`` and ``drogon/``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SAMPLES = (
    {
        "id": "volve",
        "name": "Volve (North Sea)",
        "description": "Real North Sea oil field (Equinor open data): 33 wellbores with official picks, "
                       "7 with logs and quick-look petrophysics, Hugin reservoir, simulation grid.",
    },
    {
        "id": "drogon",
        "name": "Drogon (synthetic)",
        "description": "Equinor's synthetic field: 9 wells with porosity, permeability, Sw, facies and elastic logs, "
                       "a three-zone reservoir and a 3D grid with porosity and facies.",
    },
)


def data_dir() -> Path:
    env = os.environ.get("LOGATLAS_DATA")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent.parent / "data"


def sample_path(sample_id: str) -> Path:
    return data_dir() / sample_id


def _has_grid(path: Path) -> bool:
    try:
        grid = json.loads((path / "project.json").read_text(encoding="utf-8")).get("grid") or {}
    except (OSError, ValueError):
        return False
    geometry = grid.get("geometry")
    return bool(geometry) and (path / geometry).is_file()


def list_samples() -> list[dict]:
    """[{id, name, description, path, available, hasGrid}]"""
    out = []
    for s in SAMPLES:
        p = sample_path(s["id"])
        available = (p / "project.json").is_file() and (p / "wells").is_dir()
        out.append({**s, "path": str(p), "available": available, "hasGrid": available and _has_grid(p)})
    return out


def get_sample(sample_id: str) -> dict | None:
    return next((s for s in list_samples() if s["id"] == sample_id), None)
