# LogAtlas

Geospatial analysis of well-log data ahead of a reservoir-modelling task: where the wells are,
what each zone looks like across the field, how properties vary vertically and laterally, and
whether a 3D grid honours the wells. A Svelte UI in a native desktop window with a Python engine
behind it - and **no network port anywhere**.

![Map view](docs/img/map.png)

| | |
|---|---|
| ![Log viewer](docs/img/logs.png) Log viewer | ![Statistics](docs/img/statistics.png) Statistics with raincloud plots |
| ![Spatial analysis](docs/img/spatial.png) Variograms and trends | ![3D view](docs/img/view3d.png) Wells and grid in 3D |
| ![Linked views](docs/img/linked.png) Mark in a plot, see it on the map | ![Grid QC](docs/img/gridqc.png) Logs, blocked wells and grid |
| ![Modelling](docs/img/modelling.png) Property modelling per zone | ![Simulation model](docs/img/simulation-model.png) Contacts, saturation and volumes |

## Quick start

```sh
pip install -e ".[desktop,grid]"     # Linux also needs a GUI toolkit: pip install "pywebview[qt]"
python -m logatlas --sample volve    # or: --sample drogon, or a path to your own project folder
```

For a large field add the `fast` extra (`pip install -e ".[desktop,grid,fast]"`): Numba compiles
the heaviest loops (a modelling preview in about a second instead of a minute at 600 wells). It is
optional - the results are identical without it, and `LOGATLAS_NUMBA=0` turns it off.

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
| **Modelling** | Facies, porosity, permeability (co-simulated) and N/G from the wells with a live preview of every parameter (`docs/modeling.md`). |
| **Simulation model** | Contacts, saturation height (J-function family), grid Sw, derived properties, volumes, readiness checks and Eclipse / ROFF export (`docs/saturation.md`, `docs/simulation-ready.md`). |

Both modelling views share a **live model chain** (`docs/model-chain.md`): every computed property keeps
its recipe and inputs, so going back to porosity, changing the variogram and running it re-runs the
co-simulated permeability, the Sw and the volumes, and the strip at the top shows the STOIIP move.
Recipes are saved beside the project; "Rebuild model" regenerates the model after reopening it.

A global filter (wells, zones, cutoffs, data quality) scopes every view. Every chart has a table
view and CSV export; numbers always come with their sample count.

## Linked views: mark in one display, see it in all

The filter is the scope of the analysis; a **marking** is a selection inside it that every view
highlights without changing a single number. *Plots* at the bottom of the Map, the 3D view, the
Log viewer and Spatial analysis opens a dock with a distribution, a crossplot and a depth plot:

* drag over the high-porosity tail of the histogram - the marked stretches light up along the
  well paths on the map and in 3D, as bands in the log tracks, as solid points in the crossplot;
* lasso a cluster on the poro-perm crossplot to see which wells and depths it comes from;
* Shift-click wells, or Shift-drag a lasso, on the map or in 3D - the plots show those samples
  against all the others; *Mark interval* in the Log viewer does the same for a depth range;
* brushes in different plots intersect (Shift adds to a brush, Alt subtracts); each is a chip
  in the marking bar.

When the selection is worth keeping: **Keep only** / **Exclude** make it a rule of the filter,
**Exclude as intervals** saves the marked stretches as manual exclusions with a reason. Each can
be undone. Design and rules: `docs/linked-views.md`.

## AI assistant (switched off)

**Switched off since 2026-12-18**: no button, no Ctrl+I, nothing imported. To turn it back on,
start with `LOGATLAS_ASSISTANT=auto` (or `simulated` for the scripted demo), put `{"mode": "auto"}`
in `assistant.json`, or set `DEFAULT_MODE = "auto"` in `logatlas/assistant/config.py` for everyone.
Everything below describes it when it is on.

An assistant plugged in through the GitHub Copilot SDK answers questions about the project's
data and the app's workflows, runs app workflows on request (every change waits for your
approval), drives the views (undoable), draws charts and drafts reports. It acts only through
the app's own tools: no shell, no file access, no code execution; it sees compact summaries,
never bulk log samples, and everything it was sent is in its activity log.
`pip install -e ".[assistant]"` (Python 3.11+), then `python -m logatlas assistant-check`;
without a Copilot licence `LOGATLAS_ASSISTANT=simulated` shows the plumbing with a scripted
stand-in (labelled "Simulated - no language model"). Off by default unless set up; the app
imports none of it at start. Set-up, what leaves the machine, and what was tested with the real
SDK and what was simulated: [docs/assistant.md](docs/assistant.md).

The panel: the sparkle button at the top of the sidebar, or **Ctrl+I**, opens it on the right
(beside the view on a wide window, over it on a narrow one; drag its edge to resize). To try it
without a licence, start the app with `LOGATLAS_ASSISTANT=simulated`, or click "Try the scripted
demo" in the panel when it says what is missing. The label at its top always says which backend
answers; the demo reads "Simulated - no language model".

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
Grid QC compares it with. A declared grid is loaded by itself in the background when the project
opens (the views that need it say "grid loading" meanwhile). Files that cannot be read are reported
as warnings, each with what to add to fix it (e.g. a `wellheads.csv` with `well, x, y, kb` for wells
without a location); the rest still loads.

Large projects: well files are parsed by several processes, and the parsed project is cached in
your user cache folder (`~/.cache/logatlas`, `%LOCALAPPDATA%\logatlas`, `~/Library/Caches/logatlas`)
so re-opening an unchanged folder takes seconds; a changed, added or removed file is noticed and
re-read. `LOGATLAS_CACHE_DIR=off` turns the cache off. Measurements on synthetic fields of up to
2,500 wells and what to expect on yours: [docs/performance.md](docs/performance.md); what was
tested, how and why, and how to tune it for a given field and machine:
[docs/performance-handover.md](docs/performance-handover.md).

### From DataFrames

```python
import logatlas

project = logatlas.from_frames(
    logs=logs_df,                  # one row per sample (or {well: frame}); pandas, Polars or PyArrow
    wells=heads_df,                # optional
    trajectories=survey_df,        # optional: md, inc, azi  or  md, x, y, tvdss
    tops=picks_df,                 # optional: zones from the picks
    columns={"DEPTH_M": "MD", "UWI": "well"},   # rename what is not recognised
    units={"depth": "ft", "PHIT": "%"},         # metres and fractions otherwise
    codes={"FACIES": {0: "Shale", 1: "Sand"}},
    name="My field",
)
print(project.meta["warnings"])                 # what could not be used, and what to change
logatlas.save(project, "D:/fields/myfield.logatlas")
logatlas.show(project)                          # the window; in Jupyter it does not block
```

| frame | needs | optional |
|---|---|---|
| `logs` | well, MD | X, Y, TVDSS (positive down) or TVD, ZONE (names or codes), any curves |
| `wells` | well, X, Y | KB |
| `trajectories` | well, MD + INC, AZI or X, Y, TVDSS | |
| `tops` | well, pick name, MD | TVDSS, X, Y |

A `.logatlas` folder is the columnar project format (Arrow files, memory-mapped): it opens in
seconds, also as `python -m logatlas D:/fields/myfield.logatlas` or with *Open folder...*.
`python -m logatlas convert <project folder> <new>.logatlas` converts a folder of LAS / CSV / RMS files.
Install: `pip install -e ".[desktop,grid]"` (pyarrow is a dependency).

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
npm run e2e                           # headless browser + stdio bridge: all views on both samples, then linked views with real gestures
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox \
  python tests/desktop_smoke.py       # the real pywebview window, headless
python scripts/bench.py --sample drogon   # engine timings per view (docs/performance.md)
python scripts/make_synthetic_field.py --tier L --out /tmp/L   # a 600-well synthetic field to bench on
```

Layout: `logatlas/model.py` (data model and conventions), `logatlas/io/` (loaders),
`logatlas/analysis/` (statistics, variograms, kriging, trends), `logatlas/grid/` (3D grids),
`logatlas/api/` (one function per API method, registered with `@endpoint`), `frontend/` (Svelte;
`frontend/README.md` documents the UI kit and how to add a view).
