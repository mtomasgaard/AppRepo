"""DashAtlas: Spotfire-style subsurface dashboards - a library of ~50 plot types on a blank
canvas, fed by datasets (no network port).

    python -m dashatlas                 # the desktop window
    python -m dashatlas --stdio         # the JSON API on stdin/stdout (tests, scripting)
    python -m dashatlas samples         # rewrite the synthetic sample datasets

From Python::

    from dashatlas.store import Catalog, from_frame
    cat = Catalog()
    cat.get("wells").column("cum_oil").data
"""

__version__ = "0.1.0"
