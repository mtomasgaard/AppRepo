# LogAtlas

Geospatial analysis of well-log data ahead of a reservoir-modelling task: where the wells are,
what each zone looks like across the field, how properties vary vertically and laterally, and
whether a 3D grid honours the wells. A Svelte UI in a native desktop window with a Python engine
behind it - and **no network port anywhere**.

![Map view](docs/img/map.png)

## Quick start

```sh
pip install -e ".[desktop,grid]"     # Linux also needs a GUI toolkit: pip install "pywebview[qt]"
python -m logatlas --sample volve    # or: --sample drogon, or a path to your own project folder
```

The UI bundle is committed (`logatlas/web/index.html`), so Node is not needed to run the app.
`grid` (xtgeo) is optional: without it everything except the 3D-grid features works.

The two bundled samples ship with wells, picks and trajectories. Their 3D grids are large and are
rebuilt on demand from public sources (network needed once):

```sh
python scripts/fetch_sample_grids.py
```

## No port, no localhost

* The UI is one self-contained HTML file loaded from disk (`file://`) in a
  [pywebview](https://pywebview.flowrl.com/) window.
* UI and Python talk through the window's in-process JavaScript bridge
  (`window.pywebview.api.call(method, paramsJson)`), not HTTP or websockets.
* `tests/desktop_smoke.py` opens the real window headlessly, drives the UI and asserts that the
  process tree holds no listening TCP socket. The browser-based end-to-end tests make the same
  check against the Python process they talk to over stdin/stdout.

The only exception is the opt-in `--debug` flag, which turns on the webview inspector; on some
backends that opens a local debugging port.

`python -m logatlas --stdio` serves the same API as newline-delimited JSON on stdin/stdout, which
is handy for scripting:

```sh
printf '%s\n' '{"id":1,"method":"open_sample","params":{"id":"drogon"}}' \
              '{"id":2,"method":"statistics","params":{"curves":["PHIT"],"groupBy":"zone"}}' \
  | python -m logatlas --stdio
```

## What is in it

| View | What it is for |
|---|---|
| **Overview** | Project chooser; wells table, curve coverage, zones, load warnings. |
| **Map** | Wells and trajectories coloured by zone; one value per well per zone (mean of a curve, thickness, N/G, top depth ...); kriging / IDW / trend surfaces with kriging standard deviation and leave-one-out cross-validation; lateral trend with residuals; grid layers and isochores. |
| **Log viewer** | Multi-track log plot (zone track, GR, porosity, Sw, permeability, density-neutron, resistivity, facies), editable tracks, picks, cursor read-out; multi-well correlation flattened on a pick. |
| **Statistics** | Histograms and CDFs per zone / well / facies, summary table, box plots, crossplot with linear or RMA fits, correlation matrix, per-well zone table with net cutoffs. |
| **Spatial analysis** | Vertical and horizontal variograms with an editable model, variogram map and anisotropy, vertical trend / proportion curves, depth trend, lateral trend, declustering, well spacing. |
| **3D view** | Well paths coloured by zone or log, zone tops, wells-only surfaces, the grid shell with slicing and thresholds. |
| **Grid QC** | Logs vs upscaled (blocked) wells vs grid property: distributions, per-zone table, blocked-vs-grid crossplot, vertical profiles. |

A global filter (wells, zones, cutoffs, data quality) scopes every view. Every chart has a table
view and CSV export; numbers always come with their sample count.

## Horizontal wells and data quality

High-angle and horizontal sections are essential in producing fields and are also where logs and
their vertical placement are least reliable. LogAtlas lets you decide what is used:

* Every well carries two derived curves that behave like logs: `INCL` (inclination from vertical)
  and `TVDUNC` (an indicative 1-sigma vertical position uncertainty: inclination error x horizontal
  displacement, plus a depth-proportional term; the assumptions are editable).
* **Data quality** in the filter bar: well path type (vertical / deviated / high-angle /
  horizontal), a maximum inclination, a maximum position uncertainty, and the sample weighting
  (along-hole length, vertical thickness, or equal) so a long lateral need not dominate an average.
* **Manual exclusions**: in the Log viewer, shift-drag (or use *Exclude interval*) to mark a stretch
  of a well as not to be used - for all curves or selected ones - with a reason. They are saved in
  `logatlas.edits.json` beside the project; source files are never modified.
* What the filter removes stays visible but demoted: dimmed in the log viewer, dashed on the map,
  washed out in 3D (with an optional +-1 sigma position band along laterals).

## Using your own data

Point the app at a folder (*Open folder...*, or `python -m logatlas /path/to/project`), or pick
loose files with *Import files...*. A project folder looks like this - everything is optional
except some well data:

```
my-field/
  project.json        optional manifest (below)
  wells/              .las  .csv/.txt  .rmswell/.w (RMS ASCII wells)
  wellheads.csv       well, x, y, kb
  trajectories/       per-well position tables (md, x, y, tvdss) or surveys (md, inc, azi)
  tops.csv            well picks: well, top name, md [, tvdss, x, y]
  polylines/          field outline etc. (.pol or x,y text)
  grid/               ROFF / GRDECL / EGRID geometry and property files
```

Conventions: metres; projected X/Y; `MD` along hole; `TVDSS` positive down. Vendor mnemonics are
mapped to common curve names (`GR`, `VSH`, `PHIT`, `PHIE`, `SW`, `KLOGH`, `RHOB`, `NPHI`, ...; see
`logatlas/families.py`). The **zone log** comes either from well picks (a zone runs from its top
pick to the next pick below) or from a discrete zone curve in the wells.

`project.json` (all keys optional):

```json
{
  "name": "My field",
  "crs": "ED50 / UTM zone 31N",
  "zonation": {"source": "tops"},
  "focusZones": ["Upper reservoir", "Lower reservoir"],
  "aliases": {"PHIT": ["POR_TOT"]},
  "grid": {
    "geometry": "grid/geogrid.roff",
    "properties": [{"name": "PHIT", "file": "grid/geogrid--phit.roff", "curve": "PHIT"}],
    "zones": [{"zone": "Upper reservoir", "k0": 1, "k1": 20}]
  }
}
```

`"zonation": {"source": "curve", "curve": "Zone", "exclude": ["Above", "Below"]}` uses a discrete
log instead of picks. `curve` on a grid property names the well-log curve it models, which is what
Grid QC compares it with. Files that cannot be read are reported as warnings; the rest still loads.

## Sample data and licences

* **Volve** (real, Norwegian North Sea): 33 wellbores with the official well picks, 7 with public
  composite logs. *Volve field data (c) Equinor and former Volve licence partners, shared under the
  Equinor Open Data Licence.* Read `data/volve/NOTICE.md` before redistributing: it lists sources,
  licence notes and every modification. Two things to know when reading results:
  the interpreted curves (VSH, PHIT, PHIE, SW, KLOGH) are a documented quick-look calculation by
  the sample-preparation script, **not** Equinor's interpretation (except well 15/9-19 SR); and
  only one well has a public deviation survey - the other paths are approximated from pick
  coordinates.
* **Drogon** (synthetic, Equinor): 9 wells with full logs, a zone log and facies, plus a matching
  geogrid. From `equinor/xtgeo-testdata` (LGPL-3.0-or-later, licence text in `data/drogon/`).
  Drogon is internally consistent and is the better sample for Grid QC and modelling.

`scripts/prepare_samples.py` rebuilds both sample folders from the public sources.

## Development

```sh
python -m pytest                      # engine tests
cd frontend && npm install            # only needed to change the UI
npm run build                         # -> ../logatlas/web/index.html (single file)
npm run check                         # svelte-check
npm run e2e                           # headless browser + stdio bridge, both samples, all views
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox \
  python tests/desktop_smoke.py       # the real pywebview window, headless
```

Layout: `logatlas/model.py` (data model and conventions), `logatlas/io/` (loaders),
`logatlas/analysis/` (statistics, variograms, kriging, trends), `logatlas/grid/` (3D grids),
`logatlas/api/` (one function per API method, registered with `@endpoint`), `frontend/` (Svelte;
`frontend/README.md` documents the UI kit and how to add a view).
