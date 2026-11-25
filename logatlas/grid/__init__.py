"""Optional 3D-grid support (corner-point grids via xtgeo, imported lazily).

``import logatlas.grid`` never imports xtgeo; functions that need it raise
:class:`GridError` with an install hint when it is missing.
"""

from .model import XTGEO_MISSING, GridError, GridModel, GridProp, GridZone, load_grid, xtgeo_available

__all__ = ["XTGEO_MISSING", "GridError", "GridModel", "GridProp", "GridZone", "load_grid", "xtgeo_available"]
