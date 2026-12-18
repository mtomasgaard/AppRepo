"""The permission policy: what the assistant may do without asking, what it must ask for, and
what it can never reach.

Rules (docs/assistant.md, "Permissions"):

1. Reading is free. A tool that only reads the project runs without a prompt.
2. Driving the view the user looks at (navigate, filter, marking, view settings, dock plots)
   does not ask; it is shown as an activity line and the panel can undo it.
3. Changing asks. Every endpoint registered ``mutates=True`` (it changes the project or its
   model), every endpoint that writes a file outside the app's own cache, and every long
   computation is behind an approval the USER answers in the panel: allow once, allow this
   kind of change for the rest of the conversation, or deny. No answer within the timeout is a
   denial. The policy is checked again when the tool runs, whatever the runtime decided.
4. Never: native file dialogs, the assistant's own endpoints, shell, files, code execution.
"""

from __future__ import annotations

import threading

READ, VIEW, CHANGE = "read", "view", "change"

# endpoints that do not mutate app state but write files the user did not pick in a dialog
FILE_WRITERS = {
    "export_csv": "write a CSV file",
    "export_file": "write a file",
    "grid_property_export": "write a grid property file",
    "modeling_export": "write modelling results to files",
    "simready_export": "write simulator include files",
}
# endpoints no tool may reach, with the reason (the coverage test reads this)
EXCLUDED = {
    "pick_path": "opens a native file dialog: only the user picks files and folders",
    "api_methods": "replaced by the api_search / api_describe tools",
    "ping": "a transport check, nothing to learn",
}
EXCLUDED_PREFIXES = {"assistant_": "the assistant's own endpoints: it cannot drive or approve itself",
                     "_": "private endpoints (tests register some)"}
# changes the user approves ONE AT A TIME: "allow for this conversation" is not offered for them,
# because each call names a different file or folder on the machine, replaces the whole project,
# or removes something (the coverage test checks every file / path endpoint is here)
ASK_EVERY_TIME = {
    "open_sample", "open_project", "import_data",  # replace the open project
    "grid_load", "grid_unload",  # read files from a path / drop the grid and every model on it
    "grid_property_remove", "modeling_remove", "workflow_forget",  # remove results
    "export_csv", "export_file", "grid_property_export", "modeling_export", "simready_export",  # write files
}

# what a change does, in the user's words (the approval sentence starts with it)
CHANGE_VERBS = {
    "open_sample": "Open the sample project {id}",
    "open_project": "Open the project folder {path}",
    "import_data": "Build a project from {n_paths} file(s)",
    "grid_load": "Load the 3D grid",
    "grid_unload": "Remove the 3D grid from the project",
    "grid_property_remove": "Remove grid property {name}",
    "set_exclusions": "Replace the manual exclude-intervals ({n_exclusions} interval(s))",
    "set_position_uncertainty": "Change the position-uncertainty assumptions",
    "set_zonation": "Re-derive the zones from {source}",
    "modeling_run": "Run modelling into grid property {name}",
    "modeling_realizations": "Run {n} realisations into {name}_*",
    "modeling_net_to_gross": "Compute N/G from facies into {name}",
    "modeling_remove": "Remove modelling result {name}",
    "modeling_rename": "Rename modelling result {name} to {newName}",
    "sat_set_contacts": "Replace the saved fluid contacts",
    "sat_set_model": "Save a new saturation-height model",
    "sat_grid_apply": "Compute the saturation-height Sw on the grid into {name}",
    "simready_derive": "Compute derived property {name} ({operation})",
    "workflow_forget": "Take step {id} out of the model chain",
    "workflow_set_volumes": "Define and compute the model's in-place volumes",
    "workflow_settings": "Change the chain's 'Update downstream' setting",
    "workflow_update": "Re-run the out-of-date steps of the model chain",
    "workflow_whatif": "Run a what-if of step {id} and everything downstream (nothing stored)",
    "export_csv": "Write a CSV file {defaultName}",
    "export_file": "Write a file {defaultName}",
    "grid_property_export": "Write grid property {name} to {path}",
    "modeling_export": "Write modelling results to {directory}",
    "simready_export": "Write simulator include files to {folder}",
}

# app state each change touches: the panel refreshes these after a successful change
REFRESH = {
    "open_sample": ["project", "grid", "exclusions", "workflow", "modelProperties", "saturation"],
    "open_project": ["project", "grid", "exclusions", "workflow", "modelProperties", "saturation"],
    "import_data": ["project", "grid", "exclusions", "workflow", "modelProperties", "saturation"],
    "grid_load": ["project", "grid", "workflow", "modelProperties"],
    "grid_unload": ["project", "grid", "workflow", "modelProperties"],
    "grid_property_remove": ["grid", "workflow", "modelProperties"],
    "set_exclusions": ["exclusions", "quality", "workflow"],
    "set_position_uncertainty": ["quality", "workflow"],
    "set_zonation": ["project", "workflow"],
    "modeling_run": ["grid", "workflow", "modelProperties"],
    "modeling_realizations": ["grid", "workflow", "modelProperties"],
    "modeling_net_to_gross": ["grid", "workflow", "modelProperties"],
    "modeling_remove": ["grid", "workflow", "modelProperties"],
    "modeling_rename": ["grid", "workflow", "modelProperties"],
    "sat_set_contacts": ["saturation", "workflow"],
    "sat_set_model": ["saturation", "workflow"],
    "sat_grid_apply": ["grid", "saturation", "workflow", "modelProperties"],
    "simready_derive": ["grid", "workflow", "modelProperties"],
    "workflow_forget": ["workflow"],
    "workflow_set_volumes": ["workflow", "volumes"],
    "workflow_settings": ["workflow"],
    "workflow_update": ["grid", "workflow", "modelProperties", "volumes"],
    "workflow_whatif": [],
}


def is_excluded(method: str) -> str | None:
    if method in EXCLUDED:
        return EXCLUDED[method]
    for p, why in EXCLUDED_PREFIXES.items():
        if method.startswith(p):
            return why
    return None


def endpoint_kind(method: str) -> str | None:
    """READ / CHANGE for an endpoint, None when no tool may reach it (or it does not exist)."""
    from ..api.core import _REGISTRY, is_mutating

    if is_excluded(method):
        return None
    mutating = is_mutating(method)  # also fills the registry on first use
    if method not in _REGISTRY:
        return None
    if mutating or method in FILE_WRITERS:
        return CHANGE
    return READ


def session_allowed(grant_key: str) -> bool:
    """Whether "allow for this conversation" may be offered (and kept) for this grant key."""
    if grant_key.startswith("api_change:"):
        return grant_key.split(":", 1)[1] not in ASK_EVERY_TIME
    return True


def _paths(values, limit: int = 3) -> str:
    """File names an approval sentence shows in full: the user approves THESE paths."""
    items = [str(v) for v in (values if isinstance(values, (list, tuple)) else [values]) if v]
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def change_sentence(method: str, params: dict) -> str:
    """One sentence saying what an endpoint call will change."""
    p = dict(params or {})
    fmt = {k: v for k, v in p.items() if isinstance(v, (str, int, float))}
    fmt.setdefault("n_paths", len(p.get("paths") or []))
    fmt.setdefault("n_exclusions", len(p.get("exclusions") or []))
    template = CHANGE_VERBS.get(method, f"Call {method}")
    try:
        text = template.format_map(_Missing(fmt))
    except (ValueError, IndexError):
        text = template
    if method == "modeling_run":
        mp = p.get("params") or {}
        bits = [f"{mp.get('curve', '?')} in zone {mp.get('zone', '?')}"]
        v = mp.get("variogram") or {}
        if v.get("majorRange") is not None:
            bits.append(f"major range {v['majorRange']:,.0f} m")
        text += " (" + ", ".join(bits) + ")"
    elif method == "import_data":
        text += ": " + (_paths(p.get("paths")) or "?")
        if p.get("mode") == "extend":
            text += " (added to the open project)"
    elif method == "grid_load":
        files = [p.get("geometry"), *(p.get("properties") or []), *(p.get("zones") or [])]
        files = [f.get("path") if isinstance(f, dict) else f for f in files]
        text += " from " + _paths(files) if any(files) else " the project declares"
    elif method in ("export_csv", "export_file"):
        text += f" to {p['path']}" if p.get("path") else " where you choose (a save dialog, else your Downloads folder)"
    return text + "."


class _Missing(dict):
    def __missing__(self, key):
        return "?"


class Grants:
    """Approvals the user gave "for this conversation", by grant key (a tool, or a tool and an
    endpoint for the generic change tool). Thread-safe; cleared on reset."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: set[str] = set()

    def has(self, key: str) -> bool:
        with self._lock:
            return key in self._keys

    def add(self, key: str) -> None:
        with self._lock:
            self._keys.add(key)

    def clear(self) -> None:
        with self._lock:
            self._keys.clear()

    def list(self) -> list[str]:
        with self._lock:
            return sorted(self._keys)
