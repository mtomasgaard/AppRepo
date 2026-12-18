"""LogAtlas - geospatial analysis of well-log data ahead of reservoir modelling.

From DataFrames::

    import logatlas
    project = logatlas.from_frames(logs=df, wells=heads, tops=picks)
    logatlas.save(project, "D:/fields/myfield.logatlas")   # columnar folder, opens in seconds
    logatlas.show(project)                                  # the desktop window on it

See :func:`logatlas.frames.from_frames`, :func:`save`, :func:`load` and :func:`show`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__version__ = "0.1.0"

if TYPE_CHECKING:
    from pathlib import Path

    from .model import Project

__all__ = ["from_frames", "to_frames", "save", "load", "show", "__version__"]


def from_frames(logs: Any, wells: Any = None, trajectories: Any = None, tops: Any = None, **options: Any) -> "Project":
    """A project from DataFrames; see :func:`logatlas.frames.from_frames` for every option."""
    from .frames import from_frames as build

    return build(logs, wells, trajectories, tops, **options)


def to_frames(project: "Project") -> dict:
    """The project as the arguments of :func:`from_frames` (see :func:`logatlas.frames.to_frames`)."""
    from .frames import to_frames as export

    return export(project)


def save(project: "Project", path: "str | Path", compression: str | None = None) -> "Path":
    """Write ``project`` as a columnar project folder (``.logatlas`` is added to the name when
    missing) and return its path. Open it again with :func:`load`, ``python -m logatlas <path>``
    or *Open folder...* in the app. An existing folder there is replaced, keeping the edits
    saved in it (``logatlas.*.json``); the derived INCL / TVDUNC curves are computed first if
    the project does not have them yet. ``compression="lz4"``: about 3 times smaller files, for a
    folder on a network share (read into memory on open instead of memory-mapped)."""
    from .io.columnar import save as write

    if any(not w.data.empty and "INCL" not in w.data.columns for w in project.wells.values()):
        project.update_geometry_curves()
    return write(project, path, compression=compression)


def load(path: "str | Path", memory_map: bool | None = None) -> "Project":
    """Open a project: a columnar folder (memory-mapped; ``memory_map=False`` reads it into
    memory, the default on a network share) or any project folder of LAS / CSV / RMS files."""
    from .io import columnar
    from .io.project import load_project

    if columnar.is_columnar(path):
        return columnar.load(path, memory_map=memory_map)
    return load_project(path)


def show(project: "Project | str | Path", path: "str | Path | None" = None, block: bool | None = None) -> Any:
    """Open the desktop window on ``project`` (a Project, or the path of a project folder).

    A Project is first saved as a columnar folder - at ``path``, or under the user's cache
    folder (``logatlas/shown/<name>.logatlas``). Edits made in the window (excluded
    intervals, position-uncertainty settings) are saved in ``logatlas.edits.json`` inside that
    folder: they are applied whenever the folder is opened or shown again and are kept when a
    project is saved to the same path again. To keep them with your data, give a ``path`` of
    your own.

    ``block``: True runs the window in this process and returns when it is closed (a plain
    script; edits made there also apply to ``project``); False starts the app as a separate
    process on the folder and returns at once (its ``subprocess.Popen``), so an IPython or
    Jupyter session stays usable. Default: False in an interactive session, else True. No
    network port is opened either way.
    """
    from .desktop import show as launch

    return launch(project, path=path, block=block)
