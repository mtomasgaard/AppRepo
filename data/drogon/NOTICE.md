# Drogon sample project - data notice

**Drogon synthetic field © Equinor ASA, from equinor/xtgeo-testdata (LGPL-3.0-or-later).**

Drogon is a fully synthetic field model published by Equinor as open test data.

## Sources and licence

| What | Repository (commit) | Licence |
|---|---|---|
| Wells (`wells/drogon/1/*.rmswell`), grid (`3dgrids/drogon/2/geogrid*.roff`), polygons (`polygons/drogon/*/*.pol`) | https://github.com/equinor/xtgeo-testdata (be9bfe5ad7b1d7a03f015ba4bc493aa590647a20) | LGPL-3.0-or-later - full text in `LICENSE.md` next to this file |
| Well picks (`observed_data/drogon_well_picks/wellpicks.csv`) | https://github.com/equinor/webviz-subsurface-testdata (0553a92b60e5a8527599b9a0fce449ba54232c97) | not stated in that repository (published by Equinor as open example data) |

Rebuild with `python scripts/prepare_samples.py --fetch --only drogon` (grid: `python scripts/fetch_sample_grids.py`).

## Modifications

* **Wells** (`wells/*.rmswell`, RMS ASCII well format): trimmed to the logged reservoir
  interval (first to last sample with any of PHIT, KLOGH, Sw, VSH, Facies) plus 25 m MD of
  the original rows above and below it (logs missing there, Zone = Above/Below), so the
  top and base of the zoned interval are real boundaries; log SI dropped;
  kept: MDepth, PHIT, KLOGH, Sw, VSH, VPHYL, Zone, Facies, VP, VS, AI, DENS, VPVS. Values
  rewritten with 5 significant digits (coordinates 3 decimals).
* **Trajectories** (`trajectories/*.csv`): the full well paths from the original files
  (surface to TD), simplified to a 0.25 m tolerance, columns MD, X, Y, TVDSS.
* **Picks** (`tops.csv`): the `MSL` rows removed; otherwise unchanged.
* **Polylines**: `outline.pol` and `drogon_boundary.pol` copied unchanged.
* **Grid** (`grid/`): `geogrid.roff`, `geogrid--phit.roff`, `geogrid--facies.roff` copied
  unchanged. The zone names of the three ROFF subgrids (stored as subgrid_0..2) are assigned
  in `project.json` from the wells' zone logs.
