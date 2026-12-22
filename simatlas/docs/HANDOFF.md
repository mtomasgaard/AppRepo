# SimAtlas - where the work stands (restart here)

Working note for whoever (person or agent) continues this. Branch: `main` (built on `claude/wizardly-cori-3mkmwk`)
of mtomasgaard/apprepo. SimAtlas lives in `simatlas/` (its own Python package and frontend),
beside LogAtlas (`logatlas/`; it was the repository root until the 2026-12-18 merge on `main`).
Read this file, then `git log --oneline -- simatlas`.

## What the user asked for (2026-12-17, their words)

1. "Im thinking about a similar app to the geospatial anslysis tool, but for analysing simulation
   model results, and potentially running some quick scenarios etc. i will be reading simulation
   data files and storing it locally in an efficient format, then they can to into this app. Im
   thinking map, 3d, timeseries, well comparizons, cross sections, tim sliders, etc etc. everything
   used for this type of think. Svelte and python no-port"
2. "As with geospatial one, performance and ui/ux is key"
3. "You will likely run out of tokens, so follow the session limits and make restart easy"

Rules carried over from LogAtlas (see `logatlas/docs/HANDOFF.md`): no port / no localhost (pywebview
JS bridge + stdio bridge); large old field performance; little text on analysis views - the
visualisations are the key elements; no view may depend on a working GPU (Canvas 2D first, WebGL
with context-loss recovery); one subagent at a time if agents are used; commit + push at every
stable point and keep THIS file current.

## Assumptions (questions asked, not answered - change when the user says otherwise)

* Input: the user converts their own files into the SimAtlas store (documented below, writable
  from numpy / pandas with `simatlas.store.write_*`). Reference converter from Eclipse / OPM
  binary output (EGRID, INIT, UNRST, SMSPEC/UNSMRY) with `resfo` (pure Python, all platforms).
* Size: a large old field - 1-5 M active cells, several hundred wells, 100-300 report steps.
* Several runs per project (base + sensitivities / history-match iterations), compared side by side
  and as differences. Ensembles later.
* "Quick scenarios" = fast proxies first (decline curves per well, capacitance-resistance model for
  injection re-allocation), what-ifs across existing runs; re-running a simulator is later / optional.

## Sample data

* **Reek** (Equinor synthetic, real Eclipse output: 40x64x14, 35,817 active, 5 wells, 4 restart
  steps, summary with ~7,600 vectors). Raw files from
  `https://raw.githubusercontent.com/equinor/res2df/master/tests/data/reek/eclipse/model/2_R001_REEK-0.{EGRID,INIT,UNRST,SMSPEC,UNSMRY,RFT,DATA}`
  (res2df, GPL-3.0). `simatlas/scripts/fetch_reek.py` downloads + converts (do not commit raw files).
* **Synthetic large field** generator (`simatlas/scripts/make_synthetic.py`, tiers below) for
  performance work and for many time steps (Reek has only 4 restart steps).
* **synthetic-ens**: tier ENS (48x60x12) with a base run and 40 realisations sampled from a prior
  (`synth.make(..., ensemble=40)`, `python -m simatlas synth out --tier ENS --runs 1 --ensemble 40`).

Eclipse facts checked on Reek (resfo): UNRST per step = SEQNUM, INTEHEAD (date at [64..66] = day,
month, year; NWELLS [16], NCWMAX [17], NIWELZ [24], NZWELZ [27], NICONZ [32]), DOUBHEAD[0] = days,
PRESSURE / SWAT / SGAS / RS (active-cell arrays), IWEL (per well: [0..1] head I,J (1-based),
[4] n connections, [6] type 1=prod 2=oil inj 3=water inj 4=gas inj, [10] status), ZWEL (name in
item 0 of NZWELZ), ICON (per conn: [1..3] I,J,K 1-based, [5] status >0 open, [13] direction).
Wells appear in UNRST only from the first step they exist. EGRID: COORD, ZCORN, ACTNUM, MAPAXES.
INIT: PORV (all cells), other props active-only.

## Store format `<name>.simatlas/` (version simatlas/1)

```
manifest.json          {"format": "simatlas/1", "name", "crs", "units", "grid": {nx, ny, nz, nactive}, "runs": [ids]}
grid/coord.npy         (ny+1, nx+1, 6) f4  pillars top xyz, bottom xyz
grid/zcorn.npy         (nz, ny, nx, 8) f4  corner depths, corner order: top NW NE SW SE, bottom NW NE SW SE
grid/actnum.npy        (nz, ny, nx) u1
static/<PROP>.npy      (nactive,) f4 / i4   PORO PERMX NTG PORV FIPNUM SATNUM ...
runs/<id>/run.json     {"name", "start", "dates": [ISO per report step], "days": [...], "source"
                        [, "ensemble": name, "realization": n]}
runs/<id>/dynamic/<PROP>.npy  (nsteps, nactive) f4   PRESSURE SWAT SGAS SOIL RS ...
runs/<id>/summary.arrow       Arrow IPC (uncompressed): DATE (timestamp), DAYS, then vectors "FOPR", "WOPR:OP_1", ...
runs/<id>/wells.arrow         well, type, head_i, head_j (from restart or user)
runs/<id>/connections.arrow   step, well, i, j, k, active_index, open, order [, orat, wrat, grat]
runs/<id>/rft.arrow           well, date, i, j, k, depth, pressure [, swat, sgas]   (optional)
observed/rft.arrow            well, date, depth, pressure [, error, i, j, k]        (optional, measured)
```

Active cells are in natural order (i fastest, then j, then k), so a layer k is ONE contiguous
range of active indices and a layer at one step is one contiguous slice of a memory-mapped array.
Everything is `.npy` (np.load(mmap_mode="r")) or Arrow IPC: nothing is parsed on open.

## Plan and state

| # | Step | State |
|---|------|-------|
| 1 | Package skeleton, store read/write, grid geometry (corners, centres, layer/column index), Eclipse converter, Reek fetch, synthetic generator, tests | done |
| 2 | API registry + JSON/binary encoding + stdio and pywebview bridges (copied from logatlas, trimmed), `python -m simatlas` | done |
| 3 | Frontend shell: Svelte 5 + Vite single file, UI kit copied from LogAtlas, global time bar (slider, play, date), run picker (A, optional B = difference), property picker | done (first cut) |
| 4 | Map view: layer / k-range aggregate at a step, play through time, wells (type, rate bubbles), difference to step 0 or run B, click cell -> its history | done (first cut) |
| 5 | Time series view: summary vectors, several runs, history vs simulated, time cursor linked to the time bar | done |
| 6 | Wells view: small multiples sim vs history, misfit heatmap (well x vector), well detail (rates, WCT, GOR, BHP, completion layers vs time) | done (`views/wells/`, endpoint `well_completions`) |
| 7 | Cross sections: polyline on the map / between wells / along I or J, depth vs distance at a step, time slider | done (`analysis/section.py`, `api/endpoints_section.py`, `views/section/`) |
| 8 | 3D view: grid shell coloured by property at a step, I/J/K slicing, threshold, wells, time slider; Canvas fallback or software WebGL | done: CPU z-buffer renderer (`views/view3d/raster.ts`, no GPU needed), shell faces in `analysis/shell.py`, endpoints in `api/endpoints_3d.py`. Optional later: WebGL2 fast path with context-loss fallback to the CPU renderer |
| 9 | Compare runs + regions (FIPNUM in-place over time, recovery) | done (`views/compare/`, `api/endpoints_compare.py`, `analysis/regions.py`) |
| 10 | Scenarios: decline curves, CRM | done (`views/scenarios/`, `analysis/dca.py`, `analysis/crm.py`, `api/endpoints_scenarios.py`) |
| 11 | Performance tiers (synthetic), benchmark harness, docs; e2e + screenshots | done: `scripts/bench.py` -> `docs/PERFORMANCE.md` / `docs/bench.json`; `tests/e2e/smoke.mjs` (every view, no errors, no listening port); `README.md` |
| 12a | Quick wins: map cell history gathers all steps at once (175-377 ms -> <6 ms at M); more realistic synthetic field (block tanks, flank aquifer support, drawdown cones, injectors around the field + infill, ~23 % recovery, grid-tied BHP, same history noise in every run, zone-dependent depletion) | done |
| 12b | RFT / PLT: store (`runs/<id>/rft.arrow`, `observed/rft.arrow`, connection `orat/wrat/grat`), Eclipse RFT file + XCON, synthetic surveys; `analysis/rft.py`, `api/endpoints_rft.py` (`well_profile`, `well_zone_flow`, `rft_misfit`), RFT column in `hm_misfit`; Wells detail tabs Rates / RFT / PLT (`views/wells/RftChart.svelte`, `PltChart.svelte`) | done |
| 12c | Ensembles: runs tagged `ensemble` / `realization` in run.json (`Project.ensembles()`); `api/endpoints_ensemble.py` (`ensemble_series` fans, `ensemble_map` / `ensemble_map_range` mean / P10 / P50 / P90 / spread / std per column, `ensemble_kpis`); Shell ensemble + statistic pickers (`app.ens`, `app.ensStat`); Series fans (band, P50, mean, optional realisations), Compare distribution row (dot per realisation, click = run A) + fan, Map statistic (dynamic properties only); `convert --ensemble/--realization`, `convert-ensemble` (glob, FMU `realization-N`); sample `synthetic-ens` (base + 40 prior realisations, 7 s, 0.7 GB) | done |
| 12d | WebGL2 fast path for 3D (CPU renderer stays: fallback + context loss) | todo |
| 12e | Saved views (bookmarks of app state) and report export (PNG per view) | todo |
| 13 | Design review from DashAtlas (`dashatlas/docs/plot-review-proposal.md`): Basin palette and warm neutrals in `app.css`; fluid colours `--fl-oil/water/gas/inj/liquid` (oil green, water blue, gas red) in `colors.ts` (`vectorFluid`, `fluidColor`, `wellTypeColor`, `vectorColor`); wells on map / section / 3D / mini-map by type; PLT and injection scenario by fluid; one run shown → the line takes the vector's fluid colour, several runs → run colours; `LineChart`: neutral date cursor behind the data, value dots at the cursor (≤ 4 lines), lighter history dots, unit in ink-2, `refs` reference lines (A − B has `A = B`) | done |
| 14 | UI/UX review fixes (`../docs/ui-ux-review.md`, ids S-1 to S-9, X-1 to X-4): run key on the overview, A / B buttons in Compare (picking the other's run swaps them), regions in colours no run uses, Esc closes the top panel, `placeLabels` in `views/map/mapDraw.ts` (names that fit, stable while panning), time bar hover with values, wells tiles only for wells with the vector, charts and tiles fill the window, quiet text and accent buttons at 4.5:1 (`--ink-3`, `--on-accent`). Test: `tests/e2e/workflow.mjs` | done |
| 14b | Plain dropdowns look like `lib/ui/Select.svelte`: one `select` rule in `app.css`, no local overrides | done |
| 13b | Next: tile subtitles, last-value labels, a WCT limit line on water-cut charts, focus + context when many runs | todo |

## How to verify

```sh
cd simatlas
../.venv/bin/pip install -e ".[eclipse,dev]"     # once (the repo .venv already has numpy/pyarrow/resfo/pywebview)
../.venv/bin/python -m pytest                     # engine + API tests (Reek test skips unless the sample is cached)
../.venv/bin/python scripts/fetch_reek.py         # downloads + converts Reek into ~/.cache/simatlas
cd frontend && npm ci && npm run check && npm run build && cd ..   # bundle -> simatlas/web/index.html (committed)
node tests/e2e/smoke.mjs [--sample synthetic-m] [--shots /tmp/shots]   # all views; fails on errors or a listening port
node tests/e2e/workflow.mjs [--shots dir]      # everyday work with real clicks and keys
node tests/e2e/shot.mjs --sample synthetic --view map --out /tmp/map.png \
     [--set '{"prop":"PRESSURE","compare":"run","runB":"lowaq","step":30}'] [--click 780,480] \
     [--eval "Object.assign(window.__simatlasSection,{mode:'wells',wells:['P001','P002']})"]   # section / 3D state: __simatlasSection, __simatlas3d
../.venv/bin/python scripts/bench.py --tiers S,M,L --steps 24 --json docs/bench.json --md docs/PERFORMANCE.md   # endpoint timings (L builds ~1 GB once)
```

Use `../.venv/bin/python` (the system python has no pyarrow). The e2e harness uses it by default.

Code map: `simatlas/store.py` (format + writers; Run caches summary column index + vectors), `grid.py`
(geometry), `io/eclipse.py` (converter), `synth.py` (synthetic field), `samples.py`,
`analysis/` (props, maps, summary, wells (well_table cached per run), section, shell (3D faces), regions,
dca, crm), `api/endpoints_*.py` (project, map, summary, wells, section, 3d, compare, scenarios; module
caches for section geometry / 3D mesh / CRM keyed by store path + generation),
`frontend/src/lib/state/app.svelte.ts` (global state: run A/B, compare, step, prop, layers, selection),
`frontend/src/lib/ui/Shell.svelte` + `TimeBar.svelte`, `frontend/src/views/<view>/`,
`lib/charts/LineChart.svelte` (canvas time series), `lib/charts/ColorBar.svelte` (shared by map, section, 3D),
`views/map/mapDraw.ts` (lattice image fast path / binned quads), `views/section/` (SectionView, MiniMap,
sectionState), `views/view3d/raster.ts` (CPU z-buffer renderer: back-face culling, flat shading, cell
edges, id buffer for picking; half resolution while dragging), `views/scenarios/` (Decline, Injection).

Known gaps / ideas noted while building:
* Ensembles: percentiles use a sort-based `_percentiles` (`np.nanpercentile` was ~1 s on 40 x 34 k
  with all-NaN columns). A warm `ensemble_map` costs ~1 ms per realisation at 34 k columns (threads
  were slower); the first touch of each realisation's files dominates (~0.5 s for 40). At M size
  with 100 realisations expect ~0.5-1 s a step: a stacked member-map cache would help playback.
  Static properties belong to the project (same in every realisation), so the map's ensemble
  mode applies to dynamic properties only. Not yet: per-realisation static properties, ensemble
  statistics in the 3D / section views, well-level ensemble fans in the Wells view.
* synthetic data (v6): fine for demos; saturations do not follow the producers' water cut exactly.
  Sample caches are versioned per kind in `samples.py` (`_VERSIONS`): bump after a generator / converter change.
* 3D: very large boxes send 8 MB+ (16-bit quads); a WebGL2 path would also allow smooth shading.
* Cross section through wells projects a well onto the nearest polyline segment: a well across a
  bend folds back (correct, but can look odd).
* CRM ignores bottom-hole pressure changes; on pressure-controlled producers (Reek) it fits poorly -
  the view says so (median R^2).
