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

10. "We need to go easier on parallel agents, to avoid hitting the session limit. Max 2 parallel.
    When done, provide screenshots of each page for me to review."
11. "Make all the workflows so that I can go back and edit a parameter and then rerun to instantly
    see the effect (eg edit porosity modeling and see volume calculations directly afterwards)."
12. "I think we have to do one subagent at the time actually. Just let them finish now, but do one at
    the time for the rest." (This replaces "max 2 parallel" in request 10.)
13. (21:05 UTC, 2026-11-25) "Pause after this agent is done, then continue after the next limit reset
    in about 4 hours." - the linked-views agent is the one running; after it is merged, nothing new
    starts until about 01:15 UTC on 2026-11-26 (a scheduled message resumes the session then).
14. "And run a ui/ux reviewer as well at a logical place, to evaluate how the analysis would work -
    clicking, and viewing different parts of the app together etc etc."
15. "Careful not to put too much info and text on the pages! At least for the analysis parts, the
    visualisations is the key elements!!" - applies to all UI work: explanations into tooltips /
    popovers, warnings as one chip with details on demand, the chart / map / tracks the largest
    thing on screen.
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

## State when this note was last updated

Finished and merged: both engines (`logatlas/modeling/`, `logatlas/saturation/`, `logatlas/simready/`)
with methods notes `docs/modeling.md`, `docs/saturation.md`, `docs/simulation-ready.md`; the
Modelling and Simulation model views; four expert reviews (`docs/review/*.md`); the review fixes for
**geostatistics** and **saturation / volumetrics / hand-over** (each report ends with a
"## Resolution" section listing what was fixed, deferred or disputed).

Merged and verified (pytest, svelte-check, `npm run e2e` incl. the linked-views scenario, desktop
smoke): all four review-fix branches (every report in `docs/review/` ends with a "## Resolution"
section) and request 9, linked views (`docs/linked-views.md`: filter vs marking, the marking bar,
the plot dock, brushable plots in `frontend/src/lib/plots/`).

One agent at a time (request 12). Order of the remaining work:

* Merged: request 11, the live model chain (`logatlas/workflow/`, `workflow_*` endpoints, the model
  strip in `frontend/src/lib/workflow/`, `docs/model-chain.md`, `tests/test_workflow.py`,
  `tests/e2e/chain.mjs`, which is part of `npm run e2e`). The what-if is a button (4 - 5 s on
  Drogon), not live while a slider is dragged.
* Merged: request 14, the UI/UX review - `docs/review/ux.md` (1 blocker, 12 major, 19 minor,
  6 polish, 9 bugs; a fix plan in its section 6). The blocker, UX-01: the Simulation model defaults
  to the IMPORTED porosity / facies and N/G = 1, so editing the porosity model hardly moves the
  volumes although the chain looks live.
* Running: ONE Opus agent on a `worktree-agent-*` branch fixes the findings group by group in the
  order of that plan (UX-01 first, with a regression check), committing after every group, and ends
  with a "## Resolution" section in `docs/review/ux.md` (merge that branch if it has commits not on
  this one; resume the agent with a message if it was cut off). It also adds the missing
  side-by-side the review asked for (UX-12: a Log panel in the plot dock).
* Then: a screenshot of every page sent to the user for review (request 10), README screenshots.

## Still to do

1. Merge the branches above when finished; after each: `cd frontend && npm run build`,
   `npm run check`, `python -m pytest -q`, `npm run e2e`. When everything is in: send the user a
   screenshot of every page (request 10).
2. Check that the two review reports still open have a "## Resolution" section, and that the
   deferred items across all four are acceptable or get done (notably: a better stratigraphic
   layering frame for high-angle wells in the horizontal variogram, which needs the zone-crossing
   information the well-data fixes add; exact geometry of cells with diverging pillars in the
   above-contact fraction; simulator-side verification with OPM Flow, whose Python bindings could
   not be installed here).
3. Grid backend refinements requested by views: `grid_compare.byZone` with std / percentiles,
   I/J/K and zone on its `pairs`, per-well zone agreement; `grid_layer` for a list of zones;
   `grid_section` for an existing property (I / J sections in the Modelling view).
4. README: add the modelling / saturation / export workflow, the linked views, and fresh
   screenshots (`docs/img`); delete `docs/modeling-STATUS.md` once nothing in it is unique.
5. Cloud environment `apprepo` (personal): a setup script is saved (apt Qt libraries, venv +
   `pip install -e ".[desktop,grid,dev]" "pywebview[qt]"`, `npm ci` in `frontend/`, the sample
   grids via `scripts/fetch_sample_grids.py`; about 3 minutes; tested in a scratch clone, not yet
   proven in a fresh session).
6. Decide whether to commit the sample grids (`data/*/grid`, ~37 MB, git-ignored; rebuilt by
   `scripts/fetch_sample_grids.py`). The Volve grid comes via a CC BY-NC-SA repository - see
   `data/volve/NOTICE.md`.

## How to verify quickly

```sh
.venv/bin/python -m pytest -q
cd frontend && npm run build && npm run check && npm run e2e
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox .venv/bin/python tests/desktop_smoke.py
node tests/e2e/shot.mjs --sample drogon --view statistics --theme light --size 1480x940 --out /tmp/x.png
```
