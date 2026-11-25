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
9. "Filtering views by clicking other views, eg selecting points from distribution plot to filter log
   values in 2d/3d view ... a collapsable view inside the 2d/3d views where plots can be used to
   filter displayed well data ... and possibly vice versa by clicking wells in the 2d/3d viewers ...
   Deploy fable agent to look into these things and implement it thoughtfully as this may
   restructure the app."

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

## In progress when this note was last updated

* **Both engines are merged and tested**: `logatlas/modeling/` (finished, methods note
  `docs/modeling.md`) and `logatlas/saturation/` + `logatlas/simready/` (code, endpoints, types and
  tests finished; its Fable agent was cut off by a usage limit before writing the methods notes
  `docs/saturation.md` and `docs/simulation-ready.md` - its own status is `docs/saturation-STATUS.md`).
* **Two Opus view agents** are building `frontend/src/views/modeling/` (facies, porosity,
  permeability, N/G with live preview) and `frontend/src/views/simready/` (contacts, saturation
  height, grid Sw, derived properties, volumes, checks, export). Both views are registered in
  `frontend/src/views/index.ts` with placeholders; the agents work on worktree branches and commit
  as they go - look for `worktree-agent-*` branches with commits not on this branch and merge them.
* **A Fable agent ("linked views")** is designing and implementing request 9: a shared *marking*
  (transient selection) across plots, map, 3D and logs, a collapsible plot dock in the spatial views,
  shared brushable chart components; design note to be `docs/linked-views.md`. Brief content is
  request 9 above; it works on a worktree branch and commits as it goes.
* **Three Opus fix agents** are acting on the finished review reports (well-data-statistics,
  geostatistics, saturation-volumetrics); each appends a "## Resolution" section to its report.
* **Four Opus reviewers** are auditing the theory, each writing to `docs/review/<area>.md`
  (geostatistics, property-modelling, saturation-volumetrics, well-data-statistics) and saving as
  they go. Their findings still have to be fixed.

## Still to do

1. Merge the two views when finished; rebuild the bundle (`cd frontend && npm run build`); smoke test.
2. Fix the reviewers' `error` and `misleading` findings (and decide on the `gap`s); keep the review
   reports in `docs/review/` with a note on what was fixed.
3. Methods notes for saturation height and the simulation hand-over (`docs/saturation.md`,
   `docs/simulation-ready.md`), written from the code and `docs/saturation-STATUS.md`.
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
