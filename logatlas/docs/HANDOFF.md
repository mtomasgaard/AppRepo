# LogAtlas - where the work stands

A working note for whoever (person or agent) continues this work. The README describes the product;
this file describes the state of the work and what is left. Delete it when the list at the bottom is empty.

**Layout since 2026-12-18:** LogAtlas lives in `logatlas/` of the repository (it was the repository
root on branch `claude/admiring-gauss-mhtdnd`), beside `simatlas/`, on branch `main`. Paths in this
note are relative to `logatlas/`; the Python environment is the shared one in the repository root,
so commands run from `logatlas/` use `../.venv/bin/python` (the e2e harness finds either).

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
16. (2026-11-26) "I will use the dashboard on a large, old field with a very large database. Thus,
    performance is very important, both visualizations and computation. Deploy dedicated agents to
    look into this."
17. (2026-11-26) "Im open to other faster libraries." - for the performance work: libraries may be
    replaced or added where measurements show a gain (engine and UI), within the no-port rule,
    pip-installable wheels on Windows / macOS / Linux, a single-file UI bundle.
18. (2026-11-26) "The data i will be using will mainly come in as dataframes, but can of course be
    converted and saved to disk in other formats. Or read in full in memory? I will also run it on a
    high capacity vdi, however the gpu on the vdi's can be a bit unstable." - consequences: a
    DataFrame way in (`logatlas.from_frames(...)`, in memory) plus ONE columnar on-disk format for
    fast reopening; LAS / CSV parsing speed is secondary; memory is plentiful, so in-memory speed
    first (but never an out-of-memory kill); no view may depend on a working GPU (2D on Canvas 2D,
    the 3D view recovers from a lost WebGL context and runs under software rendering, a `--no-gpu`
    launch option). Not stated, assumed: pandas, long format, a Windows VDI (WebView2 backend,
    which has never been run - only Qt on Linux has).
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

## Layout like SimAtlas (2026-12-18)

After comparing the two apps' maps (the LogAtlas map had 46 % of a 1560 x 960 window, SimAtlas 87 %)
the user typed "Do it": the views get the window.

* Shell (`lib/ui/AppShell.svelte`): the 208 px labelled sidebar is a 52 px icon rail
  (`--sidebar-w`), hover labels with the view's description, the assistant button under the views
  when it is on, project card (name, attribution, path) and theme as pop-overs at the foot. The
  attribution is also on the Overview.
* Map: zone / variable / curve and the well count sit on the map (`views/map/MapPicks.svelte`);
  the settings column (`ControlPanel`, `settings.controlsOpen`) and the results column
  (`settings.resultsOpen`) open on demand, closed at start. The grid property's default moved from
  ControlPanel into MapView (the column is usually closed).
* 3D: the settings column opens from the toolbar (`prefs.panelOpen`, closed at start).
* Log viewer: the well list folds to a 40 px strip with previous / next (`logs.listOpen`).
* Statistics, Spatial, Grid QC, Modelling, Simulation model and the Overview keep their card
  pages (several cards each, so they scroll); they gain the rail's width.
* README gallery (`docs/img/*.png`): shoot it again with `node tests/e2e/gallery.mjs` after a change of look.

Checked: `npm run check`, `npm run e2e` (smoke, linked, chain, perf checks, assistant) all pass.

## Plot design like DashAtlas (2026-12-22)

Same look as DashAtlas and SimAtlas: the Basin palette, warm neutrals, petrol accent.
- `lib/charts/colors.ts` is the one place for colour: `fluid` (oil green, water blue, gas red),
  curve family colours, lithology by name (`lithoColor`, `codeColorIn`: sand yellow, shale
  grey-green, coal near-black, calcite blue), property colour maps (`propertyScale(name)`:
  porosity viridis, Sw water, permeability magma, Vsh shale, depth ramp). `sequential()` stays for
  counts, densities and probabilities.
- Zones skip ochre while there are 7 or fewer (`ZONE_SLOTS`), so no zone reads as sand.
- Log tracks: `FillMode 'auto'` ("By convention") is the default fill: GR sand to shale by value,
  Vsh shale / sand, porosity split into water (phi x Sw) and hydrocarbon, Sw, density-neutron
  shaded both ways. The other fill modes still work. Headers carry the curve's line across the track.
- 3D: the home view keeps the whole axis box on screen; axis labels have a halo.

## UI/UX review fixes (2026-12-22)

From `../docs/ui-ux-review.md` (ids L-1 to L-5, X-1 to X-4):
- `lib/ui/FilterBar.svelte`: the dominance warning drops its action word, then its text, when the
  bar is short (container query on `.right`); it is never drawn over the counts.
- `views/map/MapView.svelte` `onEsc`: Esc closes one thing at a time - the opened warning, the
  results, the settings. An open menu or a brush being dragged comes first, the marking last.
- `lib/ui/AppShell.svelte`: petrol square with the app's letter, as in SimAtlas and DashAtlas; no
  hover label over the open view.
- `views/simready`: the FWL scan has depth numbers and starts level with the depth plot beside it
  (shared grid rows, `.depth` / `.scan`).
- `lib/charts/colors.ts`: dark shades of shale and coal that can be told apart (same in DashAtlas).
- `app.css`: `--ink-3` at 4.5:1 on every surface, `--on-accent` for text on the accent.
- `lib/assistant/store.svelte.ts`: undo snapshots are reactive. Before, the Undo button was
  missing when an action arrived one poll after its row (seen on a busy machine only).
Test: `tests/e2e/workflow.mjs` (real clicks and keys).

Two choices of the same review, taken on the user's go-ahead:
- `views/logs`: one bar above the tracks (was three rows of controls). What is drawn is in the
  *Show* menu (`ViewMenu.svelte`: picks, geometry track, dimming, zones, reset); what a drag does is
  one switch, *Pan / Mark / Exclude* (`dragTool`; Esc goes back to Pan); status text is in the legend
  row. The tracks gained 72 px at 1480x940, 45 px at 1280x800 and 79 px at 1100x700.
- `views/overview/CoverageMatrix.svelte`: opens on *Gaps*: only the curves that some wells lack or
  log in part (under 90 % of the logged interval), with the wells named; *All* is the full matrix.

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

Requests 1 - 15 are implemented and merged. Requests 16 - 18 (performance at the scale of a large
mature field, data arriving as DataFrames, no reliable GPU) are in progress, ONE Opus agent at a
time on `worktree-agent-*` branches. The briefs are in the session scratchpad (`perf_*.md`); what
each must do is also summarised here.

1. Engine (done, merged): a seeded generator of a synthetic large field
   (`scripts/make_synthetic_field.py`, tiers M 150 wells / 2 M samples, L 600 / 12 M, XL 2,500 /
   40 M - assumed sizes until the user gives real ones), a benchmark harness (`scripts/bench.py`),
   and `docs/performance.md`: baseline, what was changed (columnar sample store, cached geometry,
   numpy LAS reader, parallel parsing, project cache, grid memory), before / after per tier, budgets
   met and missed, libraries compared. At tier L most interactions went from 10 - 70 s to
   0.03 - 1.6 s and nothing is killed for memory any more; results are identical
   (`tests/test_perf_equality.py`).
2. Data in (done, merged): `logatlas.from_frames(...)` / `save` / `load` / `show`
   (`logatlas/frames.py`, `logatlas/desktop.py`), ONE columnar project folder (`*.logatlas`: Arrow
   IPC, uncompressed, memory-mapped; `logatlas/io/columnar.py`) that also replaced the pickle
   cache, `python -m logatlas convert`, log values held once, exact-name-first well linking.
   Tier L: re-open 12.4 s -> 1.5 s, resident after open 3.0 -> 0.95 GB, `from_frames` 9 s.
   `docs/performance.md` section 16; raw results in `docs/perf-results/data-in/`.
   NOT done: tier XL through the new path (needs the columns written to disk well by well -
   section 16.8); folded into 4.
3. Visualisation (done, merged): `tests/e2e/perf.mjs` (UI benchmark, GPU off first),
   `docs/performance-views.md`, settings in `frontend/src/lib/perf.ts`; canvas paths in chunks,
   the map's content as a cached layer, one request in flight per query (`createQuery`), the 3D
   view under software rendering with context-loss recovery, `--no-gpu`, elapsed time on long
   loads. Tier L: map pan 36.8 s -> 0.8 s, the 12 s Modelling freeze gone, 3D rotate 7.7 -> 14.8
   fps. After the merge (by hand): the default 3D frame no longer depends on which answer arrives
   first, the Overview folds and groups load warnings. NOT done (its section 13): a batch call for
   Statistics, a coarse grid shell while the 3D camera moves (`grid_mesh` cell stride), the map's
   marking as its own layer, progress / cancel for long jobs, the JS heap drift.
4. Compute kernels (done, merged 2026-11-27): `logatlas/kernels/` - optional Numba (`fast`
   extra, in `all`; `LOGATLAS_NUMBA=0` turns it off; without it the numpy code gives the same
   results) for the facies preview's Gibbs sweeps, cell location (xtgeo's cells without xtgeo's
   search structure; every sample located in the background after a grid load and kept in
   `<cache>/cells`), bulk volumes and contact reductions, the stratigraphic frame's weights.
   Tier L: modelling preview 68 s -> 1.3 s, Modelling open 248 s -> 14 s, volumes 4.8 -> 1.7 s
   (18 -> 2.1 s first time), one variogram 2.8 -> 0.9 s, Grid QC first open 74 -> 30 s; per-view
   memory re-measured (2.6 GB after open with the grid, 5 - 5.5 GB analysis views, 6.7 - 8.4 GB
   grid views). Bit-identical (`tests/test_kernels.py`; the suite also passes with
   `LOGATLAS_NUMBA=0`). `docs/performance.md` section 17; raw results in
   `docs/perf-results/kernels/`. After the merge (by hand): parallel kernels run one at a time
   (Numba's fallback threading layer ends the process on concurrent use), each kernel is imported
   on its own so one that cannot be built turns only itself off.
   NOT done (section 17.8): Grid QC first open and Modelling open are still above budget (table
   work per filter / zone), the map's first open (12 s), a batch call for Statistics / marking,
   tier XL through the columnar path, the coarse 3D shell. Untested on Windows.
   The environment needs `numba` for the kernels to be exercised in tests (open item 9); in a
   venv without pip: `uv pip install --python .venv/bin/python numba`.

No performance agent is running. The entry document for whoever continues on the user's own data
and machine is `docs/performance-handover.md`.

After each: merge, `cd frontend && npm run build && npx svelte-check`, `python -m pytest -q`,
`npm run e2e`, desktop smoke, commit the rebuilt bundle, push.

* Request 11, the live model chain: `logatlas/workflow/`, `workflow_*` endpoints, the model strip in
  `frontend/src/lib/workflow/`, `docs/model-chain.md`, `tests/test_workflow.py`,
  `tests/e2e/chain.mjs` (part of `npm run e2e`). The what-if is a button (4 - 5 s on Drogon), not
  live while a slider is dragged.
* Request 14, the UI/UX review and its fixes: `docs/review/ux.md` (38 findings, 9 bugs; its
  "## Resolution" section lists every ID). The blocker UX-01 (Sw and volumes read the imported
  properties, so a porosity edit did not move the volumes) is fixed and covered by regression checks
  that use the default inputs. Also from that work: every call into xtgeo goes through one lock
  (`XTGEO_LOCK`, its compiled core is not thread-safe), a Log panel in the plot dock, the declared
  grid loads by itself on open, "Run all zones" in Modelling.
* Request 15, less text: help sentences are `lib/ui/Info.svelte` tooltips, warnings are one chip or a
  folded "Notes (n)"; the last pass is recorded at the end of `docs/review/ux.md`.
* Request 10: screenshots of every page were sent to the user for review (README gallery in
  `docs/img/`).

## An AI assistant in the app (request 20, 2026-11-27): built, tested against a scripted model only

**Switched off by default on 2026-12-18** at the user's request ("turn the ai thing off (but make it
easy to re-apply)"): `DEFAULT_MODE = "off"` in `logatlas/assistant/config.py`. One line, one
variable (`LOGATLAS_ASSISTANT=auto`) or one file key (`"mode": "auto"`) turns it back on; see the
top of `docs/assistant.md`. Code and tests are kept.

The user's words: "What about having an ai "plugged in" using the github copilot sdk? So the ai
should have some appropriate skills, have full understanding of the app, be able to answer
questions about the data and the app workflows/functionalities/processes, and be able to execute
workflows in the app by request. And maybe more? Reporting, custom visualizations, research, etc.
look into this, and implement if it makes sense. You may not be able to use the copilot sdk, so
try to similate its behaviour and have that clearly written in the handover"

What the look-into found (2026-11-27):

* The Python SDK is now `microsoft-copilot-sdk` 2.0.3 (import `copilot`; `github-copilot-sdk` is
  the deprecated name; classifier Alpha; Python >= 3.11). It drives a native runtime (pinned
  1.0.116, 250 MB, downloaded from GitHub Releases on first use; `COPILOT_CLI_PATH` /
  `COPILOT_CLI_DOWNLOAD_BASE_URL` for a machine that cannot reach it) in-process or as a child
  process over stdio - no port either way, so it fits the app.
* `CopilotClient(mode="empty")` with a replaced system message and custom tools only gives a
  model exactly our prompt and our tools: no shell, no file access.
* There is no Copilot login in the cloud environment. The real SDK and the real runtime DO run
  here against a scripted stand-in for the language model (an OpenAI-compatible endpoint on
  127.0.0.1, tests only). So the only simulated piece is the model itself.
* Installed for this in `.venv`: `uv pip install --python .venv/bin/python "microsoft-copilot-sdk>=2.0"`;
  the runtime is in `~/.cache/copilot-sdk/cli/1.0.116/`.

Where it stands (2026-11-27):

1. **Backend - done, merged, reviewed.** `logatlas/assistant/` (settings, the service, the
   Copilot SDK backend in the one module that imports `copilot`, the in-process simulated
   backend, 26 tools over the app's API, the permission policy, 11 skills, the app manual, SVG
   charts, HTML reports, `python -m logatlas assistant-check`), the endpoints
   `logatlas/api/endpoints_assistant.py`, the wire types `frontend/src/lib/api/types.assistant.ts`,
   tests `tests/test_assistant_{unit,service,sdk}.py`. **Read `docs/assistant.md`**: its section 1
   is the table of what is real and what is simulated, section 12 the procedure with a real
   account. The optional extra is `pip install -e ".[assistant]"` (not in `all`).
2. **Review after the merge** (mine, commit 0fae4fe; `docs/assistant.md` sections 5.3, 6, 8):
   an approval was remembered by the model's call id alone and could have been reused by a later
   change with a repeated id - it now holds for one call with the same tool and arguments;
   "allow for this conversation" is not offered for changes that name a file or folder, replace
   the project or remove something; only `COPILOT_GITHUB_TOKEN` is read by default (a `GH_TOKEN`
   set for git is not used for Copilot unless named) and the runtime process gets no token
   variable; text from tool results is declared data in the system message; zone colours are
   checked before they go into chart markup.
3. **The panel (UI) - done, merged** (2026-11-27): `frontend/src/lib/assistant/` (store with the
   poll loop, the panel, activity rows, approval and question cards, a small Markdown renderer
   that produces text nodes only, the chart SVG cleaned before it is adopted, reports in a
   sandboxed frame), `frontend/src/lib/state/apply.ts` (the view-change code shared by the test
   hook and the assistant, with Undo snapshots), `tests/e2e/assistant.mjs` (in `npm run e2e`;
   104 checks against the scripted model), `tests/desktop_smoke.py` opens the panel in the real
   window. The sparkle button in the rail (under the views), or Ctrl+I, opens it. `docs/assistant.md`
   section 9.1 describes it, U1-U4 are its test records. The views' breakpoints became container
   queries so a view beside the panel lays out like a narrower window (needs Chromium 105+).
   Screenshots: `docs/img/assistant/`.
4. **After the panel merge** (mine): the chat's charts are drawn 440 px wide so their text is
   readable in the panel (`charts.PANEL_SIZE`; reports keep 640 px).
5. Not done, and it matters: **no language model has ever answered in this app.** Everything was
   driven by the scripted stand-in. The first session with a real Copilot licence or a company
   endpoint should follow `docs/assistant.md` section 12 (`python -m logatlas assistant-check`
   first) and expect to tune the system message, the tool descriptions and the skills.

**The assistant's open decisions are the next agent's, not the user's.** The questions (which
model service on the VDI, web access, pseudonymised names) were put to the user, who answered on
2026-11-27: "Just make the handover doc such that the coding agent can decide on the ai
implementation questions." `docs/assistant.md` section 0 lists twelve decisions (D1 - D12), each
with what is known, what to find out on the machine, the options, the rule to decide by, how to
apply and check it, and a record to fill in as the report to the user. It also lists what is not
the agent's to change (approvals, no shell or file tools, no port, no bulk samples to a model).
Two measuring aids were added for those decisions: token use per model call and the context
window's fill are in the event log (`usage`, `context` events), `assistant-check` step 5 prints
each model's tool calling, context window, cost multiplier and organisation policy, and
`scripts/assistant_tool_sizes.py <project>` reports what each read tool sends on a given project.

## Open (for the user to decide, or later work)

1. Deferred by the reviews (see each "## Resolution"): a stratigraphic layering frame for
   high-angle wells in the horizontal variogram; dip-corrected thickness; the scale-up coverage
   definition; exact geometry of cells with diverging pillars in the above-contact fraction;
   simulator-side verification with OPM Flow (its Python bindings could not be installed here).
   From the UX review: the locator map in the correlation header (UX-12), toolbar wrapping (UX-20).
2. Modelling semantics found by the UX fix: with porosity modelled per facies, ONE target
   distribution applies to every facies (coal and floodplain are lifted to the target too), so
   "raise the target mean" moves the volumes less than the cell mean. Per-facies overrides exist in
   the engine (`docs/modeling.md` 7.7); the UI does not offer a target per facies yet.
3. Grid backend refinements requested by views: `grid_compare.byZone` with std / percentiles,
   I/J/K and zone on its `pairs`, per-well zone agreement; `grid_layer` for a list of zones;
   `grid_section` for an existing property.
4. Cloud environment `apprepo` (personal): a setup script is saved (apt Qt libraries, venv +
   `pip install -e ".[desktop,grid,dev]" "pywebview[qt]"`, `npm ci` in `frontend/`, the sample
   grids via `scripts/fetch_sample_grids.py`; about 3 minutes; tested in a scratch clone, not yet
   proven in a fresh session).
5. Whether to commit the sample grids (`data/*/grid`, ~37 MB, git-ignored; rebuilt by
   `scripts/fetch_sample_grids.py`). The Volve grid comes via a CC BY-NC-SA repository - see
   `data/volve/NOTICE.md`.

7. Found by the performance work, not changed: zonation from picks assumes beds dip less than 10
   degrees (`io/zonation.py: MAX_BED_DIP`) and reads a genuine re-crossing of a steeper surface as
   a repeated pick (`docs/performance.md` section 14) - a geological rule for the user to review.
6. Facts about the user's data and machine, asked on 2026-11-26 and not answered yet ("not able to
   do it now"): dataframe library and layout (one long table or a frame per well), column names /
   units / null values, how zones and trajectories come, well and row counts, the grid's source and
   size, and the VDI's operating system, RAM, cores, GPU state, WebView2 and pip access. Until
   then the assumptions under request 18 stand; keep the DataFrame way in tolerant (column
   mapping, both layouts) so the answers need no redesign.
8. From the compute-kernel work, for the user to decide: at 600 wells most facies levels of a
   modelling preview do not converge within the maximum of 500 sweeps ("not converged" is then the
   normal note), and above roughly 2,500 wells per zone a preview is estimated at about 20 s. A
   search neighbourhood (maximum number of conditioning data) would lift that limit but changes
   results; it would be a parameter that defaults to today's behaviour
   (`docs/performance.md` section 17.6). Not built.
9. The cloud environment's setup script (item 4) now installs
   `.[desktop,grid,fast,assistant,dev]` and fetches the Copilot runtime
   (`python -m copilot download-runtime`, about 250 MB into `~/.cache/copilot-sdk`), approved by
   the user on 2026-11-27. Both new lines were run in a scratch clone (pip 36 s, download 5 s);
   the script as a whole is unproven until a fresh session starts on the environment. Without
   the SDK or the runtime, `tests/test_assistant_sdk.py` is skipped and the test header says why.
   If the header says "logatlas kernels: off", Numba is missing: the kernel tests are then skipped.

## Handing the performance work to another agent

The user (2026-11-26): "Its key that these tests are documented properly, so that when handing over
this project to my other coding agent it can see what was tested, how and why. Then it can reason
around my data and machine setup to find the optimum setup for me." The entry point for that agent
is `docs/performance-handover.md` (inventory of every test with its command and its reason, the
test machine against the target, settings and how to choose them, the procedure on the real field,
the facts still to be collected); raw results are committed under `docs/perf-results/`. Every
performance agent is told to record what / how / why / result per measurement and to keep that
document's pending sections fillable; fill them in at each merge.

## How to verify quickly

```sh
cd logatlas                                     # from the repository root
../.venv/bin/python -m pytest
cd frontend && npm run build && npm run check && npm run e2e && cd ..
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS=--no-sandbox ../.venv/bin/python tests/desktop_smoke.py
node tests/e2e/shot.mjs --sample drogon --view statistics --theme light --size 1480x940 --out /tmp/x.png
# the assistant: the real Copilot SDK and runtime with the scripted stand-in for a model (needs the
# `assistant` extra and the runtime; without them the SDK tests are skipped and say so)
../.venv/bin/python -m logatlas assistant-check --simulated-model
# the panel with the scripted demo: Ctrl+I, or the sparkle button in the rail
LOGATLAS_ASSISTANT=simulated ../.venv/bin/python -m logatlas --sample drogon
```

`pytest` puts `data/` back as it found it (tests that change a sample used to leave
`logatlas.workflow.json` / `logatlas.edits.json` there).
