"""SimAtlas: analysis of reservoir simulation results (no network port).

Typical use::

    import simatlas
    project = simatlas.open_project("D:/fields/myfield.simatlas")
    run = project.run("base")
    p = run.dynamic("PRESSURE", step=-1)          # (nactive,) memory-mapped
    simatlas.show(project)                         # the desktop window

Writing the store from your own arrays: :mod:`simatlas.store` (``write_grid``, ``write_static``,
``write_run``). Converting Eclipse / OPM output: ``python -m simatlas convert CASE.DATA out.simatlas``.
"""

from .store import Project, Run, open_project  # noqa: F401


def show(project, block=None):
    """Open the SimAtlas window on a store (path or Project)."""
    from .app import show as _show

    return _show(project, block)

__version__ = "0.1.0"
