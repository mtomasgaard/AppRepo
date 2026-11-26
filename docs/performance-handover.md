# Performance: what was tested, how, why - and how to set LogAtlas up for a real field

Written for the coding agent (or person) who takes this project to the user's own data and
machine. It is the index of the performance work: every test, the command that reproduces it, the
question it answers, where the numbers are, which settings exist and how to choose them. The
detailed write-ups are linked, not repeated.

**Status of this document:** engine, data-in and views parts complete; the compute-kernel part is
*pending* and filled in when that work is merged (see `docs/HANDOFF.md` for what is running).

**The short route for the user's data** (details in `README.md` "From DataFrames" and
`docs/performance.md` section 16):

```python
import logatlas
project = logatlas.from_frames(logs=df, wells=heads, trajectories=surveys, tops=picks,
                               columns={"DEPTH_M": "MD", "UWI": "well"}, units={"depth": "ft"})
print(project.meta["warnings"])                      # what could not be used, and what to change
logatlas.save(project, "D:/fields/myfield.logatlas") # columnar folder on a LOCAL disk: re-opens in seconds
logatlas.show(project)                               # the window (does not block in Jupyter / IPython)
```

## 1. The situation in five lines

* The user: a subsurface professional with "a large, old field with a very large database";
  "performance is very important, both visualizations and computation".
* Their data "will mainly come in as dataframes"; the machine is "a high capacity vdi, however the
  gpu on the vdi's can be a bit unstable"; they are "open to other faster libraries".
* The app had only ever run on 9 and 33 wells. Nobody had measured anything at scale.
* The real field's size, the frame layout and the machine's facts are **not known yet** (section 8
  holds the questions). Every size below is an assumption made to have something to measure.
* Product rules that limit the options: no network port (in-process bridge only), results must not
  change silently (an approximation is deterministic, visible and documented), and the pages show
  visualisations, not text.

## 2. Where it was tested, and how that differs from where it will run

| | test machine (all numbers in these documents) | target (the user's) |
|---|---|---|
| OS | Linux 6.18 in a container / micro-VM | Windows remote desktop (VDI) - assumed |
| CPU | 4 logical cores, Intel Xeon 2.1 GHz | "high capacity" - unknown |
| Memory | 15 GB, ONE limit for the engine, the test harness and the file cache | "high capacity" - unknown |
| Disk | local | unknown; a project on a network share is likely |
| GPU | none (software rendering) | present but unreliable |
| Window | QtWebEngine (PyQt 6.12) offscreen, and headless Chromium (Playwright 1.63) | WebView2 (Edge) through pywebview - **never run** |
| Python | 3.13.18, numpy 2.5.5, pandas 3.1.1, scipy 1.18.1, pyarrow 26.0.1, xtgeo 4.28.0 | unknown |
| Data | synthetic fields as LAS / RMS / CSV files, as pandas frames and as a columnar folder | DataFrames from a database |

What follows from the differences:

* **Absolute times will differ; ratios and scaling laws should hold.** Re-measure on the target
  (section 7) before deciding anything; compare with `docs/perf-results/`.
* **Memory kills here are a property of the 15 GB limit.** Several findings ("killed at the
  spatial view at 2,500 wells") may simply not occur on a machine with 32 GB or more. The peak
  resident memory per scenario is recorded so the machine can be sized from it.
* **More cores help only part of the engine.** Loading from files uses worker processes; the
  analysis runs in Python threads that share the GIL, so a view's 7 - 8 concurrent requests do not
  speed up with cores (`docs/performance.md` section 9).
* **Windows-specific paths are untested**: process start method (`spawn`), the cache folder
  (`%LOCALAPPDATA%\logatlas`), memory release after a state change (glibc's `malloc_trim` is a
  no-op elsewhere - resident memory may stay higher on Windows), WebView2, GPU flags.

## 3. The test data, and why it looks the way it does

`scripts/make_synthetic_field.py` (seeded; same seed and sizes give the same folder) writes a
project in the app's own input formats, so loading is measured through the real parsers. It is
made to look like an old field because that is what stresses the code: wells from 1978 - 2024,
verticals, deviated wells, sidetracks and 1 - 3 km horizontals that re-enter zones, curve sets that
differ by vintage, three sampling rates, gaps and null runs, thin and pinched-out zones, spatially
correlated properties with trends (so variograms and kriging have structure to find), and a
corner-point grid. Details: `docs/performance.md` section 1.

| tier | wells | log samples | curves | zones | grid cells | why this size |
|---|---|---|---|---|---|---|
| S | 14 | 0.12 M | 20 | 8 | 14 K | fast enough for the test suite |
| M | 150 | 2 M | 20 | 20 | 1 M | a mid-size field; every budget is met here |
| L | 600 | 12 M | 25 | 30 | 10 M | "the size the app must feel fluent at" - my assumption of a large mature field |
| XL | 2,500 | 40 M | 25 | 40 | none | "must at least open and answer" - the upper end |

    python scripts/make_synthetic_field.py --tier L --out <dir>          # 55 s, 1.7 GB
    python scripts/make_synthetic_field.py --out <dir> --wells 900 --samples 2e7 --curves 25 --zones 35 --grid 300x250x200

**Check against the real field first:** well count, samples per well (long horizontals logged at
0.1 m dominate), number of curves actually used, number of zones, share of horizontals, grid size.
Generate a synthetic field with the real field's numbers (every size is a parameter) when the real
data cannot be used for a test.

## 4. What was tested - the inventory

Each row: what, how to reproduce, why (the question it answers), where the result is.

### 4.1 Engine: response time, memory and payload per user action (done)

Harness: `scripts/bench.py` (`--project <dir>` or `--sample drogon`; `--transport inproc|stdio|both`;
`--only` / `--skip` scenario prefixes; `--out r.json --md r.md`). A scenario is the set of calls one
view fires on open or on one interaction, recorded from the real UI. Each runs **cold** (first time
in the session), **warm** (the same interaction with new parameters - what the user waits for
after touching a control; no cached response can answer it) and **cached**. Over stdio the calls of
a view are sent at once, as the UI sends them, so the thread pool, the GIL and the transport are in
the number. Recorded per scenario: wall time, peak resident memory of the engine, largest response.

| scenario | the user action it stands for | budget (warm, tier L) | why it is in the list |
|---|---|---|---|
| open / re-open / fresh process | opening the field, and opening it again tomorrow | re-open < 10 s | the first thing the user does; decides the on-disk format |
| `map.open`, `map.kriging` | opening the map; changing the zone of a kriged map | 1 s | maps are the main geospatial display |
| `logs.open`, `logs.correlation10` | one well's logs; a 10-well correlation panel | 0.3 s / 1 s | must not depend on field size |
| `stats.open`, `stats.zone`, `stats.curve` | opening Statistics; changing zone or curve | 0.3 s | the most frequent interaction: every control change re-asks 4 - 8 cards |
| `quality.rule`, `well.toggle` | an inclination limit; switching one well off | 0.3 s | a filter change invalidates everything; the data-quality filters exist for horizontal wells |
| `marking.brush`, `marking.lasso`, brush drag | brushing a histogram / lassoing a crossplot; 10 updates 40 ms apart | 0.3 s | linked views send a request per pointer move: shows the pile-up of superseded requests |
| `spatial.open`, `variogram.fit` | Spatial analysis; one fitted variogram | 1 s | the O(n^2)-prone algorithms |
| `view3d.open` | 3D view: paths, curves along wells, grid shell | 1 s | the largest payloads (30 MB) |
| `gridqc.open` | Grid QC: logs vs blocked wells vs grid | 1 s | every sample must be located in a 10 M-cell grid |
| `modeling.preview`, `modeling.run`, `volumes`, `workflow.*` | a facies preview, one modelling step, volumes, the model chain | 3 s | "quickly play with parameters" is a user requirement |

Results: `docs/performance.md` sections 2 (before), 8 (after), 9 (budgets missed and what stands
in the way of each). Raw files, before and after, per tier: `docs/perf-results/engine/`
(`<tier>-before|after.json|md`; the JSON holds every call's time and size).

The budgets are mine, chosen as: under 0.3 s feels immediate for a control change; 1 s for a
display that is recomputed (map, variogram); 3 s for a heavy computation, beyond which it needs a
progress display; 10 s to re-open a field.

### 4.2 Engine: where the time went (done)

cProfile of the slow scenarios on tier M, in-process (`docs/performance.md` section 3), and a list
of what does not scale and what blocks what (section 4: per-request work proportional to all
samples, the read / write lock, the GIL, xtgeo's lock). Why: so that fixes followed measurements.
The ranked plan made from it is section 6; what was actually changed is section 7.

### 4.3 Engine: results unchanged (done)

| test file | what it proves |
|---|---|
| `tests/test_perf_equality.py` | every benchmark scenario on Drogon answered by the new engine and by the old code swapped back in (`tests/perf_reference.py` keeps it verbatim) gives identical JSON |
| `tests/test_perf_store.py` | the columnar sample store equals the old per-request table on Drogon, Volve and tier S; every invalidation (data replaced, zonation, uncertainty settings, exclusions) |
| `tests/test_perf_load.py` | the numpy LAS reader, parallel parsing and the project cache give the same project as the serial lasio path; cache hit / changed file / added file / new loader code / corrupt entry / off |
| `tests/test_perf_grid.py` | cell corners from the pillars are bit-identical to xtgeo's; cell location is independent of batching |

Why: the speed-ups replaced the core data path, and a geomodeller must be able to trust that no
number moved. One documented exception exists (an inverse-distance matrix processed in chunks only
when it would exceed 2 GB; never reached at tier L) - `docs/performance.md` section 7.

### 4.4 Libraries compared (done for the engine)

Polars, DuckDB (in-process) and orjson against the numpy column store on the hot path at tier L
(`docs/performance.md` section 11). Outcome: no new dependency - the time left sits in the
analysis functions (pandas), not in filtering; Polars would matter only together with a rewrite
of `logatlas/analysis` or to escape the GIL. **Worth re-opening if** the target has many cores and
the Statistics view's 1.2 s matters: the GIL is what stands in the way there.

### 4.5 Data in: DataFrames and the on-disk format (done)

Write-up with a what / how / why / result record per measurement: `docs/performance.md` section 16.
Raw files and the probe scripts that produced them: `docs/perf-results/data-in/`.

| test (record) | question it answers | how | result at tier L |
|---|---|---|---|
| format comparison (F1) | which on-disk format: Arrow IPC (plain, lz4, zstd) or Parquet (snappy, zstd)? | `docs/perf-results/data-in/formats.py write / open`, fresh process, cold and warm file cache, single runs | Arrow IPC uncompressed, memory-mapped: opens in 0.3 s with 0.11 GB resident (Parquet: 5 - 10 s, 6.9 GB). Chosen. 3.2 GB on disk against 0.9 GB compressed |
| open times (O1, B1) | how long until the field answers, tomorrow? | `open_probe.py`; `scripts/bench.py --project <dir> --transport stdio` | fresh process 12.4 s -> 1.5 s; resident after open 3.0 -> 0.95 GB. First open of a LAS folder 26.7 -> 40.1 s (it now writes the columnar cache, once) |
| frames (D1) | how long from a DataFrame in memory to a project? | `frames_probe.py`, a sorted long pandas table | 8.9 s, plus about 9 s to the first answer (geometry curves and summary, computed once; a saved folder stores them) |
| memory accounting (M1) | are the log values held once? | resident memory after open and after a statistics call, old engine against new | columnar folder and sorted float64 frames: held once (the store adopts the arrays). LAS folder: once, but dense (NaN where a well lacks a curve) |
| functional tests | same answers from frames as from files; round trip; cache validity; bad input; well names | `tests/test_frames.py`, `tests/test_perf_load.py` (table in section 16.6) | green |

Not run: **tier XL** through the new path (building it needs one dense 11 GB copy - too much for
the shared 15 GB test machine; writing the columns to disk well by well is the open step,
`docs/performance.md` 16.8), a network share, Windows, unsorted frames at tier L.

Things the data-in work established that matter on the real data:

* A frame sorted by (well, MD) with float64 columns is adopted **without a copy**; anything else
  (float32, nullable dtypes, unsorted rows) is converted, i.e. copied once. Check the dtypes first.
* Columns are dense over all wells: a curve that exists in 5 of 600 wells still costs 8 bytes per
  sample of the whole field. Pass only the curves that are used.
* Bad input becomes warnings in `project.meta["warnings"]`, never a traceback or a silent drop
  (examples in section 16.1). Read them after every `from_frames`.

### 4.6 Views: drawing and interaction (done)

Write-up with test records (what / how / why / result), things tried and rejected, and which check
proves what: `docs/performance-views.md`. Raw files: `docs/perf-results/views/` (per tier and GPU
configuration, before and after, plus `*-compare.md`).

Harness: `tests/e2e/perf.mjs` - the real UI bundle in headless Chromium with the real engine over
stdio; `--project <dir>`, `--gpu off|on|both`, `--views`, `--interactions`, `--out r.json --md r.md`,
`--compare a.json b.json`. Per view and interaction: time to the settled frame (no request in
flight, then the frame that shows the result), frame times while the pointer moves (frames over
50 ms, the worst frame = main thread blocked), requests sent and how many were already superseded,
bytes, DOM nodes, JS heap. `tests/desktop_perf.py <folder> [--no-gpu]` takes the key timings in the
real desktop window.

| scenario | the user action | budget (tier L, GPU off) | why |
|---|---|---|---|
| open (every view) | clicking the view in the sidebar | usable < 1 s | the wait the user notices first |
| zone / rule / well toggle / curve | a filter or property change | result < 0.3 s where the engine answers in that time | the most frequent interactions |
| pan / zoom / hover (map, logs) | moving around a display | 30 fps, no frame > 100 ms | jank is felt at once, and worse over a remote display |
| brush, lasso, dock | linked views: marking in a plot or on the map | settles < 0.5 s after the pointer stops | a request per pointer move piles up |
| well list, search, well picker | finding one of 600 wells | no frame > 100 ms while typing | lists that render every row block typing |
| rotate (3D) | orbiting | 15 fps under software rendering | the one display that needs WebGL |
| heap over 20 view switches | a working session | stable | leaks show after hours of use |

Why GPU off is the primary configuration: the target's GPU is unreliable, so the bad day is the
design case. Note that the test machine has no GPU at all - "GPU on" there only exercises
Chromium's GPU code path on a software renderer. **A real GPU has never been measured.**

Result at tier L, GPU off (single runs; differences under about 30 % are noise): map pan 36.8 s ->
0.8 s, zoom 5.5 -> 0.6 s, hover 23 -> 0.7 s (worst frame 33 ms); a brush sends 10 requests instead
of 60; the 12 s frozen frame in Modelling is gone (167 ms); 3D rotate 7.7 -> 14.8 fps. What is
left is engine time: map open 12.8 s cold, statistics 2.1 s, spatial 6 s, Grid QC first open 74 s,
Modelling open about 4 minutes (section 4.7). Lists of 600 wells needed no virtualisation.
JS heap over 20 view switches grew 15.8 -> 43 MB and the drift was not traced.

What decided the outcome (so nobody repeats the search): the 2D cost was not the number of marks
but (a) Skia's CPU rasteriser being far worse than linear in the shapes per canvas path - paths
are now cut into chunks of 128 - and (b) redrawing everything on every pointer move - the map now
moves a cached layer and redraws at rest. No chart library and no WebGL for 2D was needed.

Functional checks (`tests/e2e/perfchecks.mjs`, part of `npm run e2e`): request coalescing, a lost
WebGL context restored in place (camera and marking kept), the 3D view without WebGL, the default
3D frame independent of loading order. `tests/test_no_gpu.py`, `tests/test_views_payloads.py`.

### 4.7 Compute kernels (*pending - agent running*)

What the views still wait for at tier L, all of it engine time: opening Modelling (about 4
minutes; the facies preview is a Python loop, O(n^2) in the conditioning cells), Grid QC's first
open (74 s: every sample located in the grid once), the map's first open (13 s), volumes the first
time (17 - 18 s), the frame behind the variograms (3 - 6 s), the Statistics view's 7 - 8 requests
sharing Python's GIL (2 s). `docs/performance.md` sections 9 and 12 and `docs/performance-views.md`
section 9 say what stands in the way of each.

## 5. What the numbers say, in short (tier L, warm, engine + transport, before -> after)

Open from LAS files 122 s -> 27 - 40 s the first time, re-open 118 s -> 1.5 s (columnar cache);
from DataFrames 9 s; map 67 s -> 1.6 s; statistics view 53 s -> 1.2 s;
zone change 32 s -> 0.25 s; log viewer 3.3 s -> 0.03 s; brush 10 s -> 0.5 - 0.9 s; four views that
were killed for memory now run. Memory (before the data-in work, with the 10 M-cell grid loaded):
4.5 GB after opening, 5 - 7 GB in the analysis views, 8 - 12 GB in the grid views; a columnar
folder now opens at 0.95 GB without the grid (memory-mapped: pages are read when a view needs them
and can be reclaimed). The per-view peaks have not been re-measured after the data-in work.
Scaling, as measured (`docs/performance.md` section 13):

* opening from files: about 1.5 s per 100 MB of well files on 4 cores;
* memory: about 0.17 GB per million log samples, plus about 1 GB per 10 million grid cells, plus
  working space (up to 2 - 3x in the grid views);
* a filter / zone / curve change costs in proportion to the samples that pass the filter, not to
  the size of the project; the first touch of a zone or of the grid costs more and is remembered.

## 6. Settings, and how to choose them

Environment variables read by the engine (all optional):

| setting | default | what it does | how to choose |
|---|---|---|---|
| `LOGATLAS_MMAP` (`logatlas.load(memory_map=)`) | map the columnar folder, except on a network share (detected: UNC paths, mapped network drives) | `1` map / `0` read fully into memory | local SSD: map (opens in about a second, low resident memory). Network share: read fully, or better copy the folder to a local disk. Measure the "open the columnar folder" line of the bench with 0 and 1 |
| `logatlas.save(compression=)` | none | `"lz4"` makes the folder 3x smaller but it is decompressed into memory on open | none on a local disk; lz4 only when the folder must live on a slow share |
| `LOGATLAS_STORE_MB` | 1024 | memory for curve columns the sample store had to build itself (least recently used are dropped); columns adopted from a columnar folder or a sorted float64 frame do not count | leave, unless well data is edited in place (then about 8 MB per million samples per curve in use) |
| `LOGATLAS_CACHE_MB` | 512 | memory for encoded responses (repeat requests answer in milliseconds; a response above a quarter of it is not cached) | raise it when the 3D shell or large maps are re-requested often (the shell of a 10 M-cell grid is 30 MB); shows in the "cached" column of the bench |
| `LOGATLAS_LOAD_WORKERS` | up to 8 (the core count), when there are 8+ well files above 40 MB in total | worker processes for parsing files (`0` = never) | irrelevant once the data comes in as frames or a columnar folder; on Windows process start is slower - measure `open` with 0 and with the core count |
| `LOGATLAS_CACHE_DIR` | the user cache folder (`%LOCALAPPDATA%\logatlas`, `~/.cache/logatlas`) | where a project parsed from files is cached as a columnar folder, and where `show()` saves an unsaved project; `off` disables the cache | must be a LOCAL disk with room for about 2x the size of the well files (3.4 GB for 1.7 GB of LAS at tier L); a roaming or network profile folder would make re-opening slow |
| `LOGATLAS_CACHE_MIN_MB` / `LOGATLAS_CACHE_KEEP` | 20 / 3 | smallest project that is cached / number of projects kept | raise KEEP when switching between several fields |

Built-in thresholds worth knowing (constants in the code, not settings): a project above 5 M
samples is closed before the next one is opened (`api/endpoints_project.py:
CLOSE_BEFORE_OPEN_SAMPLES` - avoids holding two fields at once; on a machine with ample memory it
could be raised); cells are located in chunks (`grid/wells.py: LOCATE_CHUNK`); `grid_mesh` refuses
above `maxTriangles` (1.5 M by default).

Choices that are not settings but decide speed and memory: float64 everywhere (float32 would halve
the logs and change results in the 7th digit - not done); dense columns (above); which curves are
passed in at all. The full table with every data-in setting: `docs/performance.md` section 16.7.

Launch options and view settings:

| setting | default | what it does | how to choose |
|---|---|---|---|
| `--no-gpu` / `LOGATLAS_NO_GPU=1` | off | keeps the webview off the GPU (Qt: `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu`; WebView2: `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--disable-gpu`, untested) | on when the VDI's GPU misbehaves (black or flickering views, a lost 3D view). The 2D views are drawn on the CPU either way; only 3D gets slower. `logatlas.show()` honours the environment variable |
| `frontend/src/lib/perf.ts` | (constants; rebuild with `npm run build`) | every threshold of the views in one module: request debounce (120 ms), live brush interval (140 ms), canvas path chunk (128), when the map moves a cached layer instead of redrawing (a draw slower than 12 ms), how soon the sharp picture returns (140 / 180 ms), smallest along-hole segment (1.5 px), 3D pixel ratio at rest / while moving under software rendering (1 / 0.5), 3D along-hole point budget (240,000) | table with what each trades and how to choose it: `docs/performance-views.md` section 10. Over a slow remote display raise the "rest" times and the debounce; with a working GPU raise the 3D budgets |
| Windows "show animations" off | follows the OS | removes every animation the app has (`prefers-reduced-motion`) | recommended on a remote display |

How to reason from machine and data to settings (the engine part):

* **Memory.** From the measurements: resident after opening about 0.17 - 0.25 GB per million log
  samples; the analysis views peak at roughly 0.35 - 0.5 GB per million samples (7 GB at 12 M,
  13 GB at 40 M); the grid views add roughly 0.5 GB per million grid cells at their peak (the
  first Grid QC at 10 M cells: +5 GB, of which xtgeo's search structure is 3.8 GB and is freed
  afterwards). Compare the sum with the machine. If it does not fit: load only the curves that are
  used, or leave the grid out, before touching any setting. (The data-in work aims to lower the
  per-sample figure; re-measure after it.)
* **Cores.** They speed up loading from files and BLAS-heavy steps (kriging, simulation), not the
  per-view analysis calls (GIL). A very large core count is not a reason to expect faster filters.
* **Disk.** Project cache and columnar folder on local SSD. A network share is acceptable as the
  source that is converted once.
* **GPU.** Assume none: the 2D views do not use it. The 3D view is the only one that does; it
  says "Software 3D" when WebGL runs on the CPU, recovers from a lost context without a reload,
  and shows one message when there is no WebGL at all. Whether to start with `--no-gpu` is decided
  by looking: `edge://gpu` in Edge on the VDI, then the 3D view with and without the switch.

## 7. Procedure on the real machine with the real field

1. Collect the facts of section 8 (data and machine). Do not guess them.
2. Install, then run the functional checks: `python -m pytest -q`,
   `python tests/desktop_smoke.py` (opens the real window; on Windows this is the first time
   WebView2 is exercised - expect to fix things here).
3. Regression check that the machine behaves like the test machine:
   `python scripts/bench.py --sample drogon --out drogon.json` and compare with
   `docs/perf-results/engine/drogon-after.json`. Large differences on this tiny sample point at the
   environment (antivirus scanning Python start-up, a slow profile folder, BLAS threads), not at
   data size.
4. A synthetic field of the real field's size (section 3), then
   `python scripts/bench.py --project <dir> --out synth.json --md synth.md`; compare with
   `L-after.json`. This separates "the machine" from "the data".
5. The real field: build it with `logatlas.from_frames(...)` (time it, note the resident memory,
   read `project.meta["warnings"]`), `logatlas.save(project, "<local disk>/field.logatlas")`, then
   `python scripts/bench.py --project <that folder> --out real.json --md real.md`.
   Scenarios pick their zones, curves and wells from the project, so they run on any field; read
   the per-call times in the JSON for the scenario that misses its budget.
6. Only then change settings (section 6), one at a time, re-running the scenarios it affects
   (`--only stats.,map.`), and keep every result file with a `--label`. Result files describe
   themselves (machine, library versions, settings in effect, scenario definitions);
   `python scripts/bench.py --compare a.json b.json` prints two of them side by side with ratios.
7. The views: `node tests/e2e/perf.mjs --project <that folder> --gpu both --out views.json --md
   views.md` (Node 22 and Playwright's Chromium; `LOGATLAS_PYTHON` points at the environment's
   `python.exe`), compare with `docs/perf-results/views/L-gpu-off-after.json`; then
   `python tests/desktop_perf.py <folder>` with and without `--no-gpu` - that is the real WebView2
   window, which headless Chromium is not. Last, by hand over the remote display: pan the map,
   brush in the plot dock, rotate the 3D view - repaint traffic cannot be measured from inside.
8. Report to the user in their terms: how long the field takes to open, what a zone or filter
   change costs, what does not fit - with the result files beside it.

## 8. Facts still to be collected (asked on 2026-11-26, not yet answered)

Data: dataframe library and version; one long table or a frame per well; column names with dtypes;
which columns are well id, MD, TVD / TVDSS, X / Y; sampling steps; how missing values are stored;
curve names and units; discrete curves and their coding; trajectories as positions or surveys;
depth reference and sign; zones from picks or from a zone log, and how many; metres or feet; CRS;
where the frames come from and how long loading takes today.
Size: wells, total log rows, rows per well (median, max), curves, share of horizontal wells.
Grid: source software, export formats available, dimensions, active cells, properties, zone-to-layer
table.
Machine: OS and version, RAM, cores; GPU model and driver, and whether WebGL is hardware
accelerated in Edge (`edge://gpu`); remote-display protocol and resolution; WebView2 Runtime
installed; pip access (internet, mirror, offline wheels); free local disk.

## 9. Known gaps

* Nothing has been run on Windows or in WebView2.
* Nothing has been run on real field data larger than Volve; the synthetic field is tidy compared
  with a real database (naming, units, duplicated runs, depth shifts between runs).
* All timings are from single runs or a few repetitions on a shared 4-core machine; treat
  differences below about 20 % as noise.
* Tier XL (2,500 wells, 40 M samples) has not been run since the data-in work; before it, the
  engine was killed at the spatial view on the 15 GB test machine.
* Found and not changed: zonation from picks assumes beds dip less than 10 degrees
  (`io/zonation.py: MAX_BED_DIP`; `docs/performance.md` section 14).
* Found and fixed: well names were matched across files ignoring punctuation, so "NX7-A1-12" and
  "NX7-A-112" were merged into one well; now an exact name always wins and an ambiguous link is a
  warning (`docs/performance.md` section 16.9). Worth a look at the warnings on real well names.
