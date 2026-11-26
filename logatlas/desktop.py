"""``logatlas.show`` (the desktop window on a project from a script or a notebook) and the
``logatlas convert`` command."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def interactive_session() -> bool:
    """Whether this is an interactive Python session (IPython / Jupyter / ``python -i``)."""
    ipython = sys.modules.get("IPython")
    if ipython is not None and getattr(ipython, "get_ipython", lambda: None)() is not None:
        return True
    return hasattr(sys, "ps1") or bool(sys.flags.interactive)


def shown_folder(name: str) -> Path:
    """Where :func:`show` saves a project that was given no path."""
    import re

    from .io.cache import cache_dir

    base = cache_dir()
    base = base.parent if base is not None else Path.home() / ".logatlas"
    safe = re.sub(r"[^\w.\- ]+", "_", name).strip(" .") or "project"
    return base / "shown" / f"{safe}.logatlas"


def show(project, path=None, block: bool | None = None):
    """See :func:`logatlas.show`."""
    import subprocess

    from . import save
    from .model import Project

    if isinstance(project, Project):
        folder = save(project, path or shown_folder(project.name))
        project.path = str(folder)  # its edits are kept in that folder
    else:
        folder, project = Path(project).expanduser().resolve(), None
        if not folder.is_dir():
            raise FileNotFoundError(f"Project folder not found: {folder}")
    if block is None:
        block = not interactive_session()
    if block:
        from . import app

        code = app.run(project=None if project is not None else str(folder), opened=project)
        if code:
            raise RuntimeError("the LogAtlas window could not start (see the message above)")
        return None
    log_file = folder.parent / f"{folder.name}.log" if folder.parent.is_dir() else None
    err = open(log_file, "ab") if log_file else subprocess.DEVNULL  # noqa: SIM115 - handed to the child
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": err}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        return subprocess.Popen([sys.executable, "-m", "logatlas", str(folder)], **kwargs)
    finally:
        if err is not subprocess.DEVNULL:
            err.close()


def convert(argv: list[str]) -> int:
    """``logatlas convert <source> <destination>``: any project folder to a columnar folder."""
    parser = argparse.ArgumentParser(
        prog="logatlas convert",
        description="Convert a project folder (LAS / CSV / RMS files, or a columnar folder) to a columnar "
                    "project folder (<name>.logatlas) that opens in seconds.",
    )
    parser.add_argument("source", help="project folder to read")
    parser.add_argument("destination", help="columnar folder to write (.logatlas is added when missing)")
    args = parser.parse_args(argv)

    import time

    from . import save
    from .io.project import load_project

    t0 = time.perf_counter()
    try:
        project = load_project(args.source)
        if not project.wells:
            print(f"No wells found in {args.source}: " + " ".join(project.meta.get("warnings", [])[:5]), file=sys.stderr)
            return 1
        out = save(project, args.destination)
    except (OSError, ValueError) as exc:
        print(f"logatlas convert: {exc}", file=sys.stderr)
        return 1
    rows = sum(len(w.data) for w in project.wells.values())
    size = sum(f.stat().st_size for f in out.iterdir() if f.is_file())
    print(f"{out}: {len(project.wells)} wells, {rows:,} samples, {len(project.meta.get('warnings') or [])} load "
          f"warnings, {size / 1e6:,.0f} MB, {time.perf_counter() - t0:.1f} s")
    return 0
