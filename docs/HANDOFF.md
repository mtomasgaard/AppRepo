# LogAtlas - where the work stands

A working note for whoever (person or agent) continues this branch
(`claude/admiring-gauss-mhtdnd`). The README describes the product; this file describes the state
of the work and what is left. Delete it when the list at the bottom is empty.

## What the user asked for (in their words, in order)

1. "A svelte/python no-port app for geospatial analysis of well data ... public data - maybe volve ...
   I will use it with my own data later ... logs like porosity, gr, sw ... a zone log ... map view,
   maybe 3d ... nice looking data plots ... a good way to analyse data going into a modeling task,
   so maybe optionally loading in a grid ... good geospatial analysis functionality."
2. "No port I'm thinking without a localhost."
3. "It all needs to work for horizontal wells ... logs are less reliable in horizontal sections,
   including placement uncertainty, so there must be some kind of filtering techniques so users
   can select what to use and not for the analysis and visualizations."
4. "On the modeling, if it would be possible to quickly play with parameters and see the effect in
   grid properties ... theory behind the methods to be sound and similar to existing modeling
   software like petrel."
5. "Handle everything after grid building up to a model ready for simulation. J function may also
   be covered."
6. "Deploy some agents for full review of the entire workflows once done to make sure the theory is
   sound" - later specified: the reviewers should be **Opus**, not Fable.
7. "Should also be possible to filter by zones in the visualizations."
8. Raincloud plots as inspiration (article "From Default to Publication-Ready: The Raincloud Plot").

Agent models the user chose: ordinary subagents **not Fable** (Opus was used); the two modelling
engines were explicitly given to **Fable** agents; the final reviewers **Opus**.

## Done and on this branch (tests green, UI bundle rebuilt)

* Core: data model, API registry, no-port bridges (pywebview + stdio), exclusive state-changing
  endpoints, sample projects (Volve, Drogon) and loaders for LAS / CSV / RMS wells / picks /
  surveys / project folders.
* Engine: statistics, trends, raincloud layers, variograms, kriging, lateral trend, declustering,
  spacing, 3D-grid support (layers, shell mesh, blocked wells, logs-vs-grid), computed grid
  properties with ROFF / GRDECL export.
* Horizontal wells: derived `INCL` / `TVDUNC` curves, well-type / inclination / uncertainty
  filters, sample weighting, manual exclude-intervals (sidecar `logatlas.edits.json`).
* UI: Overview, Map, Log viewer, Statistics (with raincloud), Spatial analysis, 3D view, Grid QC;
  global filter incl. Data quality; zone selection is a display filter in logs / map / 3D.
* Verification: `python -m pytest`, `npm run e2e`, `tests/desktop_smoke.py` (real pywebview window,
  asserts no listening TCP socket).

## In progress when this note was written

Two Fable agents were building backends in their own worktrees; **their work up to that moment is
merged here** (packages below import and their tests pass), but they had not delivered final
reports, so treat both as unreviewed:

* `logatlas/modeling/` + `logatlas/api/endpoints_modeling.py` + `types.modeling.ts` +
  `docs/modeling.md`: scale-up of logs, transforms and trends, variogram in the simbox, Gaussian
  random function simulation / kriging / SGS, facies, porosity, permeability, N/G, realisations,
  QC. Endpoints `modeling_*`. Brief: scratch file `modeling_engine.md` (content summarised in
  request 4-5 above).
* `logatlas/saturation/`, `logatlas/simready/` + endpoints `sat_*`, `simready_*` + types:
  contacts and regions, J-function family and BVW saturation-height fits from logs, grid Sw,
  derived properties (Kv/Kh), volumetrics, readiness checks, Eclipse / ROFF export.

If a later session finds worktree branches `worktree-agent-a78057f3fc787770e` (modelling) or
`worktree-agent-a18a98902bbb7deba` (saturation) with commits not on this branch, merge them; if
those branches are gone, what is here is all there is. Each agent was asked to keep a
`docs/modeling-STATUS.md` / `docs/saturation-STATUS.md` with its own state.

## Still to do

1. Finish and review the two engines above (final reports, methods notes `docs/modeling.md`,
   `docs/saturation.md`, `docs/simulation-ready.md`).
2. **Modelling view** (new view id, e.g. `modeling`, registered in `frontend/src/views/index.ts`):
   a stepper - scale-up -> facies -> porosity -> permeability / N/G -> contacts and saturation
   (J-function) -> volumetrics -> readiness checks and export - with an interactive preview
   (change a parameter, see the layer / section and QC plots update). Results are grid properties,
   so Map, 3D and Grid QC can already show them.
3. **Opus expert review** of every workflow for theoretical soundness, by area: geostatistics and
   simulation; petrophysics, saturation height and volumetrics; well-data handling (zonation,
   thickness, horizontal wells, weighting, upscaling / blocking); end-to-end numerical checks on
   the samples. Then fix the findings.
4. Grid backend refinements requested by the Grid QC view: per-zone std / percentiles in
   `grid_compare.byZone`, I/J/K and zone on its `pairs`, per-well zone agreement, and
   `grid_vertical_profile` blocked means honouring the filter; `grid_layer` taking a list of zones.
5. README: add the modelling / saturation / export workflow and fresh screenshots (`docs/img`).
6. Cloud environment: the session moved to a personal environment `apprepo` (allows the Substack
   hosts used for request 8). A setup script (uv venv, `pip install -e ".[desktop,grid,dev]"
   "pywebview[qt]"`, apt libs `libegl1 libxkbcommon-x11-0 libxcb-cursor0`, `npm ci` in `frontend/`)
   was not yet saved to it.
7. Decide whether to commit the sample grids (`data/*/grid`, ~37 MB, git-ignored; rebuilt by
   `scripts/fetch_sample_grids.py`). The Volve grid comes via a CC BY-NC-SA repository - see
   `data/volve/NOTICE.md`.

## How to verify quickly

```sh
.venv/bin/python -m pytest -q
cd frontend && npm run build && npm run check && npm run e2e
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox .venv/bin/python tests/desktop_smoke.py
node tests/e2e/shot.mjs --sample drogon --view statistics --theme light --size 1480x940 --out /tmp/x.png
```
