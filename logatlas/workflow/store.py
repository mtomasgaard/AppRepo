"""Where a project's model chain is kept.

The recipes are decisions the user made about the model, like the data-quality
edits and the saturation set-up, so they live in a sidecar file
``logatlas.workflow.json`` beside ``logatlas.edits.json`` (project folder, or
``~/.logatlas`` when the folder is read-only). Source data are never touched.
The grid properties themselves are not saved: "Rebuild model" regenerates every
computed property from its recipe (the same seeds give the same model).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from weakref import WeakKeyDictionary

from ..edits import edits_paths
from ..model import Project
from .graph import Node

SIDECAR_FILENAME = "logatlas.workflow.json"
VERSION = 1
log = logging.getLogger(__name__)


@dataclass
class Workflow:
    """The chain of one project: its nodes by id, and where it is saved."""

    nodes: dict[str, Node] = field(default_factory=dict)
    path: str | None = None
    origin: str = "empty"  # 'saved' (read from the sidecar) | 'empty'
    auto_update: bool = True  # the "Update downstream" setting, kept with the recipes

    def node_list(self) -> list[Node]:
        return list(self.nodes.values())


_WORKFLOWS: "WeakKeyDictionary[Project, Workflow]" = WeakKeyDictionary()


def sidecar_paths(project: Project) -> list[Path]:
    """Candidate sidecar locations, preferred first (the folders of the data-quality edits)."""
    return [p.with_name(SIDECAR_FILENAME) if p.parent.name != "edits" else p.with_name(p.stem + ".workflow.json")
            for p in edits_paths(project)]


def _read(project: Project) -> Workflow:
    for path in sidecar_paths(project):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            nodes = [Node.from_dict(d) for d in data.get("nodes") or []]
            return Workflow({n.id: n for n in nodes}, str(path), "saved", bool(data.get("autoUpdate", True)))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("ignoring unreadable model chain %s: %s", path, exc)
            project.meta.setdefault("warnings", []).append(f"Could not read the saved model chain ({path.name}): {exc}")
    return Workflow()


def get_workflow(project: Project) -> Workflow:
    """The project's chain (read from the sidecar on first use)."""
    wf = _WORKFLOWS.get(project)
    if wf is None:
        wf = _read(project)
        _WORKFLOWS[project] = wf
    return wf


def save_workflow(project: Project, wf: Workflow) -> Path | None:
    """Write the chain to the first writable sidecar location."""
    payload = {"version": VERSION, "autoUpdate": wf.auto_update, "nodes": [n.to_dict() for n in wf.nodes.values()]}
    text = json.dumps(payload, indent=1, default=str) + "\n"
    for path in sidecar_paths(project):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            wf.path = str(path)
            return path
        except OSError as exc:
            log.warning("cannot write the model chain to %s: %s", path, exc)
    return None
