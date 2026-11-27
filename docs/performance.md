# Performance on a large, mature field

The app had only been run on Drogon (9 wells, 11 K samples) and Volve (33 wellbores). This note
measures it at the size of a large, old field, says where the time and the memory went, and
records what was changed, with numbers before and after. Engine side only (Python, loading, the
wire); drawing in the browser is the next piece of work - section 9 lists what it starts from.

Drawing and interaction in the browser: [performance-views.md](performance-views.md). The index of
all performance tests, with settings and the procedure for a real field and machine:
[performance-handover.md](performance-handover.md).


**In short.** On a 600-well, 12-million-sample field with a 10-million-cell grid (tier L) the old
engine needed 2 minutes to open the project every time, 10 - 80 s per view, and was killed for
lack of memory in four views. Now: 27 s to open the first time and 12 - 13 s after (cached), 0.03 -
1.6 s for the log, statistics, marking and map views when a control changes, every view runs, and
all answers are identical to before (tested scenario by scenario). Still over budget at L: the
statistics view as a whole (1.2 s, 300 ms budget), the spatial view (3 s), Grid QC the first time
(62 s), the facies modelling preview (65 - 90 s), volumes (4 s) and re-opening (12 s); at 2,500
wells (XL) the analysis views answer in 1 - 7 s. Section 9 says what stands in the way of each.

## 1. How it is measured

### A synthetic field in the app's own formats - `scripts/make_synthetic_field.py`

A seeded generator writes a project folder the way a user's folder looks, so loading goes through
the real parsers: LAS 2.0 (a share in feet, neutron in porosity units, density in kg/m3), RMS well
files with positions, a multi-well CPI CSV at 0.5 m delivered "later" and merged onto the LAS
sampling, deviation surveys (md, inc, azi), `wellheads.csv`, horizon-named picks in `tops.csv`
(three overburden markers excluded by the manifest), a field outline, `project.json`, and a
corner-point grid in ROFF (one subgrid per zone, PHIT / KLOGH / FACIES).

It is meant to look old: wells drilled 1978-2024 from platforms and subsea templates; verticals,
build-and-hold deviated wells, sidetracks, and horizontals landed with a build-hold-build profile
and 1-3 km laterals that undulate through their target zone (so they re-enter zones); curve sets
by vintage (GR / resistivity / RHOB / NPHI / sonic for the old wells, a CPI for the 1990s-2000s,
the full interpretation with facies and a zone log for the modern RMS wells); sampling 0.1524 m,
0.1 m and 0.5 m; logging-run gaps, null runs, tools run over the lower hole only, interpretation
only over the reservoir; thin zones and zones that pinch out over part of the field. Properties
follow anisotropic Gaussian random fields (ranges of km) with regional trends and compaction, a
short-range along-hole component for the vertical variogram, facies by truncated Gaussian with an
N/G trend, and Sw from height above a free-water level that differs across a fault.

| tier | wells | log samples | curves | zones | grid cells | files on disk | generated in |
|---|---|---|---|---|---|---|---|
| S (tests) | 14 | 0.12 M | 20 | 8 | 14 K | 13 MB | 1 s |
| M | 150 | 1.98 M | 20 | 20 | 1 M | 254 MB | 9 s |
| L | 600 | 11.97 M | 25 | 30 | 10 M | 1.74 GB | 55 s |
| XL | 2,500 | 39.5 M | 25 | 40 | none | 4.8 GB | 3.6 min |

    S=<scratch folder>
    python scripts/make_synthetic_field.py --tier M  --out $S/fields/M
    python scripts/make_synthetic_field.py --tier L  --out $S/fields/L
    python scripts/make_synthetic_field.py --tier XL --out $S/fields/XL
    # every size is a parameter: --wells 900 --samples 2e7 --curves 25 --zones 35 --grid 300x250x200 --seed 7

Same seed and sizes give the same folder, whatever `--jobs` is (4 worker processes by default).

### The harness - `scripts/bench.py`

    python scripts/bench.py --sample drogon                      # regression check, ~40 s
    python scripts/bench.py --project <folder> --out r.json --md r.md
    python scripts/bench.py --project <folder> --transport stdio --only stats.,map.

A scenario is the set of calls one view fires on open or on one interaction, with the method
names and parameter shapes recorded from the real UI (e2e harness, Drogon). Each scenario runs
**cold** (first time in the session), **warm** (the same interaction with new parameters: another
zone, curve, cutoff, well, seed - what the user waits for after touching a control; no cached
response can answer it) and **cached** (warm again: the response cache). Transports: in-process
(`Api.call`, JSON encoding included, as in the desktop window) and over the stdio bridge (the
calls of a wave sent at once, as the UI does, so the worker pool, the GIL and the transport are in
the number). Per call: server time, round trip, bytes; per scenario: wall time and peak resident
memory of the engine process (VmHWM, reset before the scenario). Also: start-up to the first
answer, opening the project (first open, re-open in the same process, open in a fresh process),
and over stdio a brush drag (10 marking updates 40 ms apart, as the plot dock sends them, timed
until the last update is answered). A dying engine process (out of memory) is recorded and the
run continues with a new one. The project cache (section 7.2) is pointed at an empty folder for
each run, so "open" is a first open.

Scenarios: `map.open`, `map.kriging`, `logs.open`, `logs.correlation10`, `stats.open` (warm: a
cutoff change), `stats.zone`, `stats.curve`, `quality.rule` (inclination <= 60), `well.toggle`,
`marking.brush`, `marking.lasso`, `spatial.open` (variogram map, horizontal and vertical
variograms with fits, anisotropy), `variogram.fit`, `view3d.open` (paths, INCL / TVDUNC along
wells, grid shell), `gridqc.open` (13 calls: compare per zone, blocked wells, profiles, a layer,
vertical trends), `modeling.preview`, `volumes`, `workflow.status`, `modeling.run`,
`workflow.after` (chain status with a modelled property in it).

Machine: 4 cores, 15 GB RAM (one memory limit for everything), Linux, Python 3.13, numpy 2.5,
pandas 3.1, xtgeo 4.28. Only one heavy job at a time.

## 2. Baseline (before any change)

Engine as of commit `48a52a6` (unchanged up to `0592ab5`; the harness run from an archive of it).
Wall-clock times per scenario; "cold / warm / cached" as above. Budgets are the warm targets at
tier L over stdio.

### Tier M (150 wells, 2.0 M samples, 1 M cells) - over stdio

| | |
|---|---|
| start-up to first answer | 0.7 s |
| open project / re-open in the same process / in a fresh process | 18.8 s / 19.0 s / 18.1 s |
| load grid | 1.4 s |
| resident memory after open | 1.11 GB (peak in the session 3.6 GB) |

| scenario | calls | cold | warm | cached | largest response | peak RSS |
|---|---|---|---|---|---|---|
| map.open | 8 | 15.8 s | 13.1 s | 38 ms | 0.89 MB | 2.0 GB |
| map.kriging | 1 | 1.5 s | 1.6 s | 1 ms | 0.11 MB | 2.0 GB |
| logs.open | 2 | 0.6 s | 0.6 s | 1 ms | 0.18 MB | 2.0 GB |
| logs.correlation10 | 11 | 0.9 s | 0.9 s | 6 ms | 0.17 MB | 2.0 GB |
| stats.open | 8 | 8.5 s | 11.1 s | 14 ms | 0.37 MB | 2.0 GB |
| stats.zone | 7 | 7.0 s | 6.7 s | 4 ms | 0.26 MB | 2.0 GB |
| stats.curve | 4 | 3.4 s | 3.3 s | 2 ms | 0.05 MB | 2.0 GB |
| quality.rule | 8 | 11.0 s | 11.1 s | 7 ms | 0.36 MB | 2.0 GB |
| well.toggle | 7 | 8.3 s | 8.5 s | 12 ms | 0.37 MB | 2.0 GB |
| marking.brush | 3 | 2.5 s | 2.5 s | 5 ms | 0.25 MB | 2.0 GB |
| marking.lasso | 3 | 2.3 s | 2.3 s | 2 ms | 0.02 MB | 2.0 GB |
| spatial.open | 4 | 8.6 s | 8.7 s | 3 ms | 0.10 MB | 2.3 GB |
| variogram.fit | 1 | 1.1 s | 1.3 s | 1 ms | 0.01 MB | 2.1 GB |
| view3d.open | 5 | 3.1 s | 0.2 s | 235 ms | 6.48 MB | 2.6 GB |
| gridqc.open | 13 | 19.9 s | 10.4 s | 176 ms | 1.36 MB | 3.6 GB |
| modeling.preview | 3 | 3.7 s | - (a harness error, fixed later) | | 0.02 MB | 3.3 GB |
| volumes | 2 | 1.3 s | 0.4 s | 2 ms | 0.01 MB | 3.1 GB |
| workflow.status | 1 | 1 ms | 1 ms | 1 ms | 0 | 3.1 GB |
| modeling.run | 2 | 2.4 s | 0.1 s | - | 0.04 MB | 3.4 GB |

Brush drag (10 updates 40 ms apart): the last update was answered **26 s** after it was sent.

### Tier L (600 wells, 12.0 M samples, 10 M cells)

| | stdio | in-process |
|---|---|---|
| start-up to first answer | 0.8 s | |
| open project | 122 s | |
| re-open, same process / fresh process | 118 s / 120 s | |
| load grid | 23.5 s | |
| resident memory after open | 6.3 GB | |
| import engine + endpoints (incl. interpreter) | 1.1 s | |

| scenario | calls | stdio cold | stdio warm | cached | in-process cold / warm | largest response | peak RSS (stdio) |
|---|---|---|---|---|---|---|---|
| map.open | 8 | 78.0 s | 67.2 s | 122 ms | 50.7 / 41.9 s | 4.0 MB | 9.9 GB |
| map.kriging | 1 | 8.9 s | 8.1 s | 3 ms | 7.9 / 8.1 s | 0.23 MB | 9.8 GB |
| logs.open | 2 | 3.3 s | 3.3 s | 1 ms | 3.7 / 3.7 s | 0.20 MB | 9.8 GB |
| logs.correlation10 | 11 | 4.1 s | 3.6 s | 7 ms | 3.5 / 3.9 s | 0.17 MB | 9.8 GB |
| stats.open | 8 | 36.7 s | 53.1 s | 46 ms | 39.4 / 45.2 s | 1.6 MB | 9.9 GB |
| stats.zone | 7 | 33.3 s | 32.2 s | 10 ms | 33.7 / 33.2 s | 0.53 MB | 9.9 GB |
| stats.curve | 4 | 13.7 s | 13.9 s | 3 ms | 15.9 / 15.4 s | 0.05 MB | 10.0 GB |
| quality.rule | 8 | 49.3 s | 47.7 s | 24 ms | 46.5 / 45.6 s | 1.5 MB | 9.9 GB |
| well.toggle | 7 | 35.5 s | 37.2 s | 28 ms | 37.3 / 37.9 s | 1.6 MB | 10.0 GB |
| marking.brush | 3 | 9.7 s | 10.5 s | 4 ms | 12.2 / 12.1 s | 1.0 MB | 10.0 GB |
| marking.lasso | 3 | 9.7 s | 9.5 s | 3 ms | 11.6 / 11.6 s | 0.10 MB | 9.9 GB |
| spatial.open | 4 | 46.9 s, then **killed (out of memory)** | - | - | 32.1 / 38.6 s | 0.40 MB | 12.9 GB |
| variogram.fit | 1 | 8.7 s | 9.0 s | 1 ms | 8.4 / 10.4 s | 0.01 MB | 10.3 GB |
| view3d.open | 5 | 15.4 s | 2.6 s | 2.5 s | 19.5 / 3.0 s | **30.2 MB** | 13.2 GB |
| gridqc.open | 13 | **killed (out of memory)** | | | **killed at 13.9 GB** | | |
| modeling.preview | 3 | **killed (out of memory)** | | | not reached | | |
| volumes | 2 | 19.3 s | 4.1 s | 7 ms | not reached | 0.01 MB | 9.8 GB |
| workflow.status | 1 | 10 ms | 6 ms | 4 ms | not reached | 0 | 8.9 GB |
| modeling.run | 2 | **killed (out of memory)** | | | not reached | | |

Brush drag: the last of 10 updates was answered **106 s** after it was sent.

Every budget was missed at L except `workflow.status`; four scenarios could not be run at all (the
engine was killed by the kernel at the 15 GB limit of the machine); the in-process run died in
Grid QC. A grid load took 23.5 s and opening the project 2 minutes, every time.

### Tier XL (2,500 wells, ~40 M samples)

Not run on the old engine: at L it already held 6.3 GB after opening and was killed in four
views; XL has 3.3 times the samples. Opening alone would take about 7 minutes (lasio scales
linearly) and extrapolating the resident size after opening gives about 20 GB - more than the machine has (not measured).
## 3. Where the time went (baseline profiles, cProfile on tier M, in-process)

**Opening a project.** 85 % of `open_project` was lasio's pure-Python data reader:
`lasio/reader.py:368 read_data_section_iterative_normal_engine` and its `items()` generator (9 M
calls for 94 LAS files, about 3 us per value), called from `logatlas/io/las.py:read_las`. RMS well
files (numpy `loadtxt`) and CSV tables were not a problem. Then, per file in one process:
`build_project` (`io/project.py`), `project_summary_dict` (`api/endpoints_project.py:138`, 1.6 s at
M: per-well pandas `notna` scans) and `update_geometry_curves`. Re-opening the same folder paid all
of it again; a fresh process too.

**Every analysis request: `Project.samples` (`model.py:471`).** It rebuilt the long sample table by
looping over the wells *on every call*: per well a new DataFrame of the reserved columns,
`sample_thickness` (a pandas rolling median over the well - 1.4 s of 3.5 s for three calls at M),
weight columns, a copy of every requested curve, per-well masks, then `pd.concat` and a categorical
of 12 M strings at L. O(all samples) per request with a large constant: 1.2 s per call at M,
3 - 8 s at L, for a selection of a few percent of the rows. `filter_summary` asks for every curve
(25 at L), `zone_table` for three plus geometry; a view fires 7 - 13 such calls at once.

**Zone geometry per request.** `zone_table`, the map, the kriging inputs and the spatial views go
through `analysis/zones.py:_zone_geometry`, which recomputed `Project.zone_intervals` (a Python loop
over every zone run of every well, `model.py:593`) and then aggregated it with pandas `itertuples`
and `.loc` per (well, zone) group (`_first_crossing`, 2.2 s of 3.5 s at M). `unzoned_stretches`
recomputed `sample_thickness` for every well. None of this depends on the filter's cutoffs.

**`filter_intervals`** (log viewer, map, 3D, statistics): the sample table, a groupby, then
`np.isin(md, passing_md)` per well.

**Grid QC and modelling.** `grid/wells.py:block_wells` located every filtered sample in the grid
with `xtgeo.Grid.get_ijk_from_points` on each request, under the one xtgeo lock - at L 12 M points
in one call, which built several full-size work tables: the in-process run was killed by the
kernel at 13.9 GB in `gridqc.open`. Loading a 10 M-cell grid called `xtgeo get_xyz_corners`, which
allocates 24 float64 properties plus 24 work arrays (about 4 GB) before the float32 copies the app
keeps.

**Paths for the map and 3D.** `trajectories` ran Ramer-Douglas-Peucker on every data row of every
well, re-running it from scratch for each tolerance tried while searching the point budget.
## 4. What does not scale, and what blocks what (baseline)

**Per request O(all samples).** Every analysis call rebuilt the sample table from all wells
(above). The cost grows with the number of samples in the *project*, not with the selection: a
zone filter that keeps 5 % of the samples still paid for 100 %. Same for `filter_intervals`,
`filter_summary` (every curve), `zone_table` (geometry of every zone run, again per call), the
cell location of every filtered sample in Grid QC and modelling, and the paths for the map / 3D.

**Faster than linear.** Nothing quadratic dominated at these sizes. The horizontal variogram's
all-pairs within a zone layer is O(blocks per layer squared) - at L about 500 blocks per layer,
125 K pairs, harmless; it would matter at several thousand wells *in one zone layer* (XL: about
2,000 blocks, 2 M pairs per layer, still fine). Kriging systems are per map node with a
neighbourhood; declustering is O(n x offsets). The superlinear costs that did bite were memory,
not time: xtgeo's cell location and corner extraction.

**What blocks what.**

* *GIL.* The stdio bridge answers read-only calls on 4 threads, but the per-request work was
  pandas / Python code holding the GIL, so a view's 8 calls ran one after the other: `stats.open`
  over stdio (37 s cold at L) is the sum of its calls, not the slowest.
* *The read/write lock* (`api/core.py`): a state change (open, grid load, set exclusions, a
  modelling run) waits for every call in flight and holds new ones back. With calls of 30 - 80 s a
  click on "Exclude" waited that long before it even started.
* *xtgeo's lock* (`XTGEO_LOCK`, its C core is not thread-safe) serialises all cell location: Grid
  QC's 13 calls queued behind one another, and behind modelling.
* *Superseded requests are not cancelled.* The UI drops answers it no longer needs, but the engine
  computes them all. Brush drag over stdio: the answer to the *last* of 10 updates sent 40 ms apart
  came 26 s after it was sent at M (106 s at L).

## 5. Memory (baseline)

At L the engine held 6.3 GB right after opening (the logs as float64 DataFrames are about 1.9 GB;
the rest was parse garbage glibc kept mapped, and lasio's intermediate lists), 9.8 - 10 GB after
the first analysis calls (each request built a full sample table: copies of every requested curve
for all wells, plus `pd.concat`), 13 GB with the grid shell, and the kernel killed it in spatial,
Grid QC (cell location of 12 M points in one xtgeo call) and modelling (the same location for all
samples). A 10 M-cell grid load peaked about 4 GB above the grid's own size (xtgeo corner
extraction). The response cache had no size bound (96 entries; a grid shell is 30 MB at L).

## 6. Ranked plan (as made after the baseline)

| # | change | expected gain | effort | risk |
|---|---|---|---|---|
| 1 | columnar sample store built once; filter = vectorised mask; cached selections | every analysis view 10 - 100 x; memory per request from GB to MB | medium | results must stay bit-identical: old-vs-new tests on every scenario |
| 2 | zone geometry, zone runs, unzoned stretches computed once per project state | zone table / map / kriging inputs seconds -> ms | small | invalidation on zonation change |
| 3 | LAS data with numpy instead of lasio's Python reader; parallel parsing; binary cache of the parsed project | open 2 min -> ~20 s first time, seconds re-open | medium | cache invalidation (file changed / added / loader code) |
| 4 | cell location memoised per sample and chunked; grid corners without xtgeo's 24 temporary properties | Grid QC and modelling run at all at L; grid load memory -4 GB | small | xtgeo private arrays: bit-identical check + fallback |
| 5 | paths: RDP once per well | map / 3D open: seconds | small | none (same points) |
| 6 | bounded response cache, memory released after state changes | bounded memory | small | none |
| 7 | superseded requests (cancel / skip) | brush drag pile-up | needs a wire change (request ids from the UI) | deferred: see 9 |
| 8 | binary transport for large arrays, server-side decimation of 3D payloads | 30 MB 3D responses | UI work | the visualisation agent's subject |

## 7. What was changed

Every change keeps the answers identical. `tests/test_perf_equality.py` answers every benchmark
scenario on Drogon twice through the real API - with the current engine and with the replaced code
swapped back in (`tests/perf_reference.py` keeps the old implementations verbatim) - and requires
identical JSON (timings aside); `tests/test_perf_store.py`, `test_perf_load.py` and
`test_perf_grid.py` compare old and new on Drogon, Volve and the synthetic tier S, and test the
invalidation of every cache. No approximation was introduced, so there is no new flag for the UI.

### 7.1 A columnar sample store (`model.py: SampleStore`)

All wells' samples as one array per column, built once per project state: the reserved columns
and `DMD` (sample thickness, the rolling median computed once instead of per well per request)
eagerly, a curve on first use (an LRU of curve columns bounded by `LOGATLAS_STORE_MB`, default
1 GB). `Project.samples()` is now a vectorised mask over those arrays (wells, exclusions, zones,
cutoffs, codes, depth ranges; markings are evaluated only on the rows still in, since they are
per-row predicates) and a gather of the passing rows; the well column is built from category codes.
The selected rows of a filter are remembered (LRU, 32 filters / a quarter of the budget): the 7 - 13
calls of a view share one filter. The values are the `Well.data` values, unchanged (float64).

Invalidation: the store is keyed by a project data version and the identity and shape of every
well's DataFrame; the zonation and the geometry curves (`set_zonation`,
`set_position_uncertainty`) call `Project.touch()`. Exclusions are read per request and are part of
the selection key. Tested: replacing a well's data, an in-place change with `touch()`, zonation and
uncertainty changes through the API, exclusions added and removed, polygons longer than numpy's
print threshold.

Geometry that depends only on the data and zonation - `zone_intervals`, the per (well, zone)
geometry behind every zone table / map / kriging input, the unzoned stretches - is computed once
per state (`Project.derived`) and the filter's wells and zones select rows from it; the per-group
aggregation now works on numpy arrays instead of `itertuples` / `.loc`. `filter_intervals` reads
the passing rows from the store instead of building a table and calling `isin` per well.

### 7.2 Loading: a numpy LAS reader, parallel parsing, a project cache

* `io/las.py`: lasio still reads the header (it handles every header variant); the `~A` section is
  read with numpy's C `loadtxt` when the file is unwrapped and every row is plain numbers, one per
  curve. Anything else (wrapped files, text columns, run-on numbers, decimal commas, short rows)
  goes through lasio as before. Same arrays, notes and units (tested on the Volve LAS and every
  synthetic vintage, including feet and percent).
* `io/project.py: read_log_files`: above 40 MB of well files (8+ files) the files are parsed by a
  pool of worker processes (`spawn` on every platform; workers send nothing to stdout, which is the
  stdio bridge's protocol stream), biggest first, results put back in file order - the same
  project as a serial parse (tested). `LOGATLAS_LOAD_WORKERS` overrides (0 = never).
* `io/cache.py`: the parsed project is pickled to the user's cache folder and read back when the
  same folder is opened again unchanged. Valid only while the manifest content, and the path,
  size and modification time of every input file, and the loader code (a hash of `logatlas/io`,
  `families.py`, `model.py`, `marking.py`) are unchanged; anything else re-parses and replaces the
  entry. Edits (exclusions, uncertainty settings) live in their sidecar and are applied after
  loading, so they never touch the cache. Projects below 20 MB of input are not cached; 3 projects
  kept. `LOGATLAS_CACHE_DIR=off` disables it. Tested: hit, changed file, added file, new loader
  code, a corrupt entry (a miss, never an error), off, small projects.
* After every state change the engine collects garbage and calls glibc's `malloc_trim`, so the
  resident size drops back after a project or grid is replaced (Linux; elsewhere a no-op).

### 7.3 Grid: corners from the pillars, cell location memoised and chunked

* `grid/model.py: _cell_corners`: the 8 corners of every cell computed from xtgeo's COORD / ZCORN
  arrays one corner at a time, with the same arithmetic as xtgeo's `get_xyz_corners` - bit for bit
  (tested on Drogon, Volve and a box grid with sloping pillars) - instead of 24 float64 properties
  and 24 work arrays at once. Falls back to `get_xyz_corners` if xtgeo's internal layout differs.
* `grid/wells.py: locate_rows`: a sample's cell depends only on its position and the grid, so each
  store row is located once per (grid, well data) and remembered on the grid model; requests pay
  only for rows they are the first to need. Blocked wells, grid comparison, vertical profiles and
  the modelling scale-up share it. xtgeo is called in chunks of 500 K points (its work tables for
  12 M points exhausted memory); location was checked to be independent of the batch.

### 7.4 Paths: Ramer-Douglas-Peucker once

`io/trajectory.py: simplification_levels` runs RDP once per well and records, per point, the
largest tolerance at which it survives; the endpoint's search for the tolerance that fits the point
budget is then a threshold on those levels. Same points for every tolerance (tested against the old
RDP on every synthetic well and a random path). The cross product is written out as numpy computes
it (same rounding).

### 7.5 The response cache is bounded in bytes

`api/core.py`: besides 96 entries, at most `LOGATLAS_CACHE_MB` (512 MB) of encoded responses;
a response above a quarter of that is not cached. A grid shell or a layer of a 10 M-cell grid is
tens of MB; 96 of them could hold gigabytes.

### 7.6 Found while re-measuring

* **Concurrent first requests computed the same thing at once.** The spatial view sends its four
  calls together; three of them build the same pseudo-blocks, and over stdio three threads did so
  in parallel and ran the engine out of memory. Results derived once per project state
  (`Project.derived`) and the small per-filter memo (`Project.memo`, used for the pseudo-blocks)
  now compute each key once; later callers wait for it (tested with threads).
* **Cell location.** xtgeo keeps a search structure of about 0.4 KB per cell on the grid after
  locating points (3.8 GB for 10 M cells, measured) and xtgeo 4.28 hashes the whole geometry on
  every call. The locations are remembered per sample, so the structure is dropped after each
  batch; points outside the box around all cell corners are not sent to xtgeo at all (most samples
  of a field are logged above or below the modelled interval); one blocking runs at a time.
  Blocked wells build the table of the located samples only, not of every filtered sample.
* **The modelling session joined cell locations by (well name, MD)** through a merge on 12 M
  string keys (11 s at L); it now uses the store row.
* **Pseudo-blocks** (spatial view): the inverse-distance frame of laterals computed its weight
  matrix once for top and base instead of twice (same matrix, same products - not split into
  chunks, which changes BLAS rounding: checked, and rejected).
* **Summaries.** `project_summary` (8.5 s at L) and `grid_summary` (2.6 s) are asked for after
  every state change; per-well / per-curve numbers, the primary zone, the grid's geometry part and
  each property's statistics (per values array) are now computed once.
* **`filter_summary`** (every curve, 1.1 - 4.9 s at L) uses a per-row "has any log value" flag
  computed once, except when curve-specific exclusions blank values (then exactly as before).
* **Re-opening a large project** held the old and the new one at once (the 2,500-well field was
  killed re-opening itself). Above 5 M samples the open project is now closed first; a failed open
  then says so. Opening also frees each well's parsed arrays as soon as the well is built.
* **Data edits.** `set_exclusions` is where in-place changes to well data were expected to be
  picked up (a modelling test relies on it), so it rebuilds the store; unchanged depths and
  positions keep their sample thickness and cell locations, so the rebuild costs a concatenation.

## 8. After: numbers per tier

### Tier L (600 wells, 12 M samples, 10 M cells) - over stdio, before and after

(The final L run used a 1.5 GB curve cache; the default is now 1 GB, chosen for XL.) Peak resident memory per scenario is in the in-process table and in the JSON (`scripts/bench.py --out`).

| | before | after |
|---|---|---|
| open project (first time, parsing) | 122 s | 26.7 s |
| re-open, same process / fresh process | 118 s / 120 s | 13.2 s / 12.4 s (project cache); **section 16: 1.3 s (+0.9 s interpreter) from the columnar cache or a saved folder** |
| load grid | 23.5 s | 11.6 s |
| resident memory after open | 6.3 GB | 4.5 GB (3.1 GB in a fresh process from the cache, without grid); **section 16: 0.95 GB from a columnar folder** |
| peak resident memory in the session | killed at the 15 GB limit (4 scenarios) | 11.6 GB (Grid QC, first locating) |
| start-up to first answer | 0.8 s | 1.3 s (0.8 s in-process) |
| brush drag: last of 10 updates answered after | 106 s | 9.7 s |

| scenario | cold before | cold after | warm before | warm after | budget (warm) | met |
|---|---|---|---|---|---|---|
| map.open | 78.0 s | 11.6 s | 67.2 s | 1.6 s | 1.0 s | no |
| map.kriging | 8.9 s | 537 ms | 8.1 s | 463 ms | 1.0 s | yes |
| logs.open | 3.3 s | 45 ms | 3.3 s | 30 ms | 300 ms | yes |
| logs.correlation10 | 4.1 s | 81 ms | 3.6 s | 77 ms | 1.0 s | yes |
| stats.open | 36.7 s | 1.5 s | 53.1 s | 1.2 s | 300 ms | no |
| stats.zone | 33.3 s | 646 ms | 32.2 s | 249 ms | 300 ms | yes |
| stats.curve | 13.7 s | 404 ms | 13.9 s | 454 ms | 300 ms | no |
| quality.rule | 49.3 s | 547 ms | 47.7 s | 455 ms | 300 ms | no |
| well.toggle | 35.5 s | 1.1 s | 37.2 s | 1.1 s | 300 ms | no |
| marking.brush | 9.7 s | 930 ms | 10.5 s | 856 ms | 300 ms | no |
| marking.lasso | 9.7 s | 454 ms | 9.5 s | 510 ms | 300 ms | no |
| spatial.open | killed (memory) | 4.0 s | killed (memory) | 2.9 s | 1.0 s | no |
| variogram.fit | 8.7 s | 1.7 s | 9.0 s | 2.8 s | 1.0 s | no |
| view3d.open | 15.4 s | 4.4 s | 2.6 s | 335 ms | 1.0 s | yes |
| gridqc.open | killed (memory) | 62.3 s | killed (memory) | 6.2 s | 1.0 s | no |
| modeling.preview | killed (memory) | 89.2 s | killed (memory) | 65.3 s | 3.0 s | no |
| volumes | 19.3 s | 17.9 s | 4.1 s | 4.0 s | 3.0 s | no |
| workflow.status | 10 ms | 5 ms | 6 ms | 5 ms | 300 ms | yes |
| modeling.run | killed (memory) | 5.5 s | killed (memory) | 1.4 s | 3.0 s | yes |
| workflow.after | not measured | 192 ms | not measured | 178 ms | 300 ms | yes |

**Section 17 (compute kernels) replaces these "after" numbers for** (before -> after, stdio,
cold / warm): `modeling.preview` 89.2 / 65.3 s -> **6.4 / 1.2 s**; `gridqc.open` 62.3 / 6.2 s ->
31 / 5.4 s; `volumes` 17.9 / 4.0 s -> **2.1 / 1.7 s**; `spatial.open` 4.0 / 2.9 s -> 3.4 - 4.3 /
1.6 s; `variogram.fit` 1.7 / 2.8 s -> **0.8 / 0.9 s** (the numbers above stay as "before").

In-process after (no transport, calls one after the other):

| scenario | cold | warm | cached | largest response | peak RSS |
|---|---|---|---|---|---|
| map.open | 8.5 s | 1.2 s | 46 ms | 4.04 MB | 5.9 GB |
| map.kriging | 542 ms | 390 ms | 2 ms | 0.23 MB | 5.9 GB |
| logs.open | 23 ms | 21 ms | 0 ms | 0.20 MB | 5.9 GB |
| logs.correlation10 | 56 ms | 52 ms | 2 ms | 0.17 MB | 5.9 GB |
| stats.open | 1.9 s | 1.2 s | 32 ms | 1.56 MB | 6.4 GB |
| stats.zone | 676 ms | 208 ms | 7 ms | 0.53 MB | 6.4 GB |
| stats.curve | 540 ms | 461 ms | 1 ms | 0.05 MB | 6.3 GB |
| quality.rule | 567 ms | 455 ms | 25 ms | 1.48 MB | 6.4 GB |
| well.toggle | 1.3 s | 1.3 s | 20 ms | 1.55 MB | 6.4 GB |
| marking.brush | 1.3 s | 1.1 s | 2 ms | 1.04 MB | 6.4 GB |
| marking.lasso | 690 ms | 609 ms | 2 ms | 0.10 MB | 6.4 GB |
| spatial.open | 4.6 s | 5.1 s | 4 ms | 0.40 MB | 8.2 GB |
| variogram.fit | 1.8 s | 3.5 s | 0 ms | 0.01 MB | 8.4 GB |
| view3d.open | 6.6 s | 386 ms | 76 ms | 30.24 MB | 7.9 GB |
| gridqc.open | 73.1 s | 9.2 s | 9 ms | 11.28 MB | 11.7 GB |
| modeling.preview | 91.0 s | 68.6 s | 96 ms | 0.27 MB | 9.8 GB |
| volumes | 17.4 s | 4.0 s | 5 ms | 0.01 MB | 9.0 GB |
| workflow.status | 5 ms | 4 ms | 4 ms | 0.00 MB | 8.1 GB |
| modeling.run | 6.4 s | 1.2 s | - | 0.10 MB | 10.3 GB |
| workflow.after | 169 ms | 234 ms | 193 ms | 0.00 MB | 7.1 GB |

### Tier M (150 wells, 2 M samples, 1 M cells) - over stdio, before and after

Open 18.8 s -> 5.5 s (re-open 19.0 s -> 2.1 s, fresh process 18.1 s -> 2.0 s); grid 1.4 s -> 1.0 s;
resident after open 1.11 -> 0.85 GB; peak 3.6 -> 1.9 GB; brush drag 26 s -> 1.2 s. Every budget is met
at M. (The M baseline's `modeling.preview` warm number is a harness error, fixed afterwards.)

| scenario | cold before | cold after | warm before | warm after | budget (warm) | met |
|---|---|---|---|---|---|---|
| map.open | 15.8 s | 2.4 s | 13.1 s | 443 ms | 1.0 s | yes |
| map.kriging | 1.5 s | 111 ms | 1.6 s | 192 ms | 1.0 s | yes |
| logs.open | 613 ms | 24 ms | 647 ms | 24 ms | 300 ms | yes |
| logs.correlation10 | 864 ms | 62 ms | 868 ms | 65 ms | 1.0 s | yes |
| stats.open | 8.5 s | 322 ms | 11.1 s | 280 ms | 300 ms | yes |
| stats.zone | 7.0 s | 179 ms | 6.7 s | 67 ms | 300 ms | yes |
| stats.curve | 3.4 s | 129 ms | 3.3 s | 107 ms | 300 ms | yes |
| quality.rule | 11.0 s | 172 ms | 11.1 s | 152 ms | 300 ms | yes |
| well.toggle | 8.3 s | 283 ms | 8.5 s | 293 ms | 300 ms | yes |
| marking.brush | 2.5 s | 145 ms | 2.5 s | 130 ms | 300 ms | yes |
| marking.lasso | 2.3 s | 60 ms | 2.3 s | 50 ms | 300 ms | yes |
| spatial.open | 8.6 s | 566 ms | 8.7 s | 511 ms | 1.0 s | yes |
| variogram.fit | 1.1 s | 211 ms | 1.3 s | 283 ms | 1.0 s | yes |
| view3d.open | 3.1 s | 981 ms | 244 ms | 63 ms | 1.0 s | yes |
| gridqc.open | 19.9 s | 5.9 s | 10.4 s | 863 ms | 1.0 s | yes |
| modeling.preview | 3.7 s | 1.3 s | 18 ms | 1.9 s | 3.0 s | yes |
| volumes | 1.3 s | 1.3 s | 365 ms | 375 ms | 3.0 s | yes |
| workflow.status | 1 ms | 2 ms | 1 ms | 1 ms | 300 ms | yes |
| modeling.run | 2.4 s | 562 ms | 130 ms | 217 ms | 3.0 s | yes |
| workflow.after | not measured | 18 ms | not measured | 20 ms | 300 ms | yes |

### Drogon (regression check, `python scripts/bench.py --sample drogon`)

Every scenario is as fast or faster (e.g. `stats.open` over stdio 0.36 -> 0.12 s cold, 0.68 -> 0.05 s
warm; `map.open` 0.64 -> 0.21 s; `gridqc.open` 1.3 -> 0.6 s), except `modeling.run` / `volumes`,
unchanged within noise (0.29 -> 0.33 s, 1.17 -> 1.22 s). Opening Drogon is ~0.03 s slower (the
store and the summaries are built during the open instead of on the first request).

### Tier XL (2,500 wells, 39.5 M samples, no grid) - over stdio, after

Generated in 3.6 min, 4.8 GB of files. Measured over stdio on this 15 GB machine (one memory limit
for the engine, the harness and the page cache):

* **Opens and answers**, with limits. Open (first time, parsing on 4 cores): 115 s; re-open from the
  cache 51 s, in a fresh process 48 s (the cache is a 7 GB pickle); resident memory after open
  9.7 GB. (These open numbers are from the first XL run, whose field loaded as 2,388 wells - see
  section 14 - the later runs were killed before writing their report.)
* Warm answers (last run, 2,500 wells): log viewer 33 ms, correlation panel 114 ms, kriged map
  2.1 s, map view 4.8 s (51 s cold: zone geometry of 2,500 wells, paths), statistics view 7.5 s,
  zone change 5.4 s, curve change 2.6 s, quality rule 5.3 s, well toggle 5.7 s, brush 7.1 s, lasso
  5.5 s; responses up to 14 MB (map), 5 MB (statistics). Peak resident memory 12 - 13.2 GB.
* **Killed for lack of memory** at the spatial view (13.8 GB on a 15 GB machine): the engine holds
  the logs twice in part (`Well.data` and the store's reserved columns, 2 GB at XL) plus the curve
  cache, and the spatial view adds its pseudo-blocks. The 3D view and the later scenarios were not
  reached. On a VDI with 32 GB or more this tier should run; on 16 GB it does not, until the
  duplication goes (section 15: a frame-native store holds the logs once).
* Earlier XL runs were killed while *opening*, once while writing the 7 GB cache (dirty page cache
  counts against a container's memory limit - fixed: the cache is now written in synced steps) and
  once re-opening with the old project still held (fixed: a large project is closed first).

## 9. Budgets at tier L (warm, over stdio)

| budget | met | where it stands |
|---|---|---|
| filter / zone / curve change, statistics and plot data < 300 ms | **partly**: zone change 249 ms, log viewer 30 ms, correlation panel 77 ms; missed by the statistics view as a whole (1.2 s), curve change 454 ms, quality rule 455 ms, well toggle 1.1 s, marking 0.5 - 0.9 s | Each call is now 60 - 300 ms in-process (statistics 107, histogram 154, raincloud 126, crossplot 103, correlation 88 ms at L); a view fires 7 - 8 of them at once and they share one GIL, so the view's time is their sum plus contention (1.2 s). What it would take: (a) one call per view that computes all its cards from one selection (a wire change), or (b) the analysis code on a multi-threaded engine that releases the GIL (Polars, measured below, does the selection in 8 ms on 4 threads), or (c) worker processes per call (the data would have to be in shared memory). |
| map / variogram < 1 s | kriged map yes (463 ms); map view open no (1.6 s warm: the per-filter zone table and spacing; 11.6 s cold, of which trajectories 4 - 9 s once per session); spatial view 2.9 s, one variogram 2.8 s | the pseudo-blocks' stratigraphic frame (inverse distance from reference wells for every lateral sample, `analysis/spatial.py: stratigraphic_position`) is O(lateral samples x reference wells) and runs per zone and filter, 1 - 2 s per zone at L. A KD-tree / nearest-k frame would change the numbers (an approximation to agree on with the geostatistics owner). |
| heavy computation < 3 s, after section 17 | **modelling preview yes** (1.2 - 1.3 s warm, 5 - 6 s the first time; was 65 - 90 s), **volumes yes** (1.7 - 2.1 s; was 4 / 18 s), variogram 0.9 s; Grid QC no (31 s first open, 5.4 s after; was 62 s) | compiled kernels (section 17); Grid QC's remaining time is per-filter table work (17.2 K5) |
| heavy computation < 3 s or progress (before section 17) | modelling step (`modeling.run`) yes, 1.4 s; volumes no (4.0 s warm, 17.9 s cold - the cell volumes of 10 M cells, computed once per grid); Grid QC 6.2 s warm, 62 s cold; modelling preview **no: 65 - 90 s** | Grid QC cold = locating every sample in the grid once (xtgeo, ~40 s for the 12 M samples, then remembered). The facies preview is the truncated-Gaussian Gibbs sampler (`modeling/facies.py: _Chain.sweep`): a Python loop over the conditioning cells of the zone, O(n^2) per sweep (n ~ 1,400 cells at L, 2.3 M truncated-normal draws, 99 % of the 65 s). It needs a compiled kernel (Numba) - which reproduces the numbers only if the random draws and the `log_ndtr` / `ndtri_exp` calls are kept identical - or fewer conditioning data / sweeps (a change of results for the modelling owner to decide). None of these report progress: the engine has no channel to push it (a wire change). |
| re-open < 10 s | **no: 12.4 - 13.2 s** | the time goes to unpickling the 2.1 GB cache, then the geometry curves (inclination / uncertainty per well) and the store / summaries built at open (not broken down further). A columnar, memory-mappable cache (Arrow IPC) holding the derived curves too is the way under 10 s - section 15; not done here. |
| resident memory < 6 GB | after open yes (4.5 GB); in use no: 5.4 - 7 GB in the analysis views, 8 - 11.6 GB with the grid views | the logs as float64 are 2.0 GB, the store's columns 0.6 GB + a curve LRU of up to 1 GB (`LOGATLAS_STORE_MB`; 1.5 GB in the measured run), the grid 1.1 GB; Grid QC's first locating needs xtgeo's 3.8 GB structure, the modelling sessions keep their own copies. float32 logs would halve the first two but change results in the 7th digit. |

## 10. Responses the UI will struggle with (for the visualisation work)

Sizes at tier L, from the final run:

| response | size | time | note |
|---|---|---|---|
| `grid_mesh` (3D shell, all layers) | **30 MB** | 0.4 s | 12 MB for one zone; base64 in JSON. A typed-array transport (binary, no base64: -25 %) and a level of detail (decimate faces by screen size) are the levers. |
| `wells_curve` INCL / TVDUNC along wells (3D view, 800 points per well) | **17 - 18 MB each** | 1.7 - 3.1 s | 600 wells x 800 points x 5 arrays; the 3D view asks for two at once. A per-pixel budget for the whole view (not per well) would cut it 10x. |
| `grid_blocked_wells` | 11 MB (all wells) | 0.2 s warm | per-cell table |
| `wells_curve` on the map | 4 - 7 MB | 0.2 - 1.1 s | |
| `grid_layer` | 2.9 MB | 0.1 s | one 250 x 200 layer |
| `trajectories` | 1.8 MB | 2.6 - 8.7 s cold, cached after | |
| `zone_table` | 1.6 MB | 0.3 - 0.4 s | 600 wells x 30 zones x curves |
| `filter_intervals` / `marking_intervals` (all wells) | 1.1 MB / 1.0 MB | 0.3 - 0.9 s | per well runs as JSON lists (encoding is a third of the time) |
| `crossplot` | 0.26 MB | 0.1 - 0.7 s | already decimated |
| modelling preview | 0.3 MB | **65 - 90 s** | the UI should show it as a job, not as a live preview, at this size |
| Grid QC (13 calls) | | **62 s first time**, 6 s after | first-time cell location |
| volumes | | 18 s first time, 4 s after | |

**No reliable GPU on the target machine (VDI).** These responses presume GPU drawing and need a
bounded variant or a different drawing strategy on Canvas 2D / software rendering:

* `grid_mesh` (30 MB for the shell of all layers of 10 M cells; 12 MB for one zone): far
  beyond what Canvas 2D can fill interactively. It has `maxTriangles` (refuses above it, default
  1.5 M), but no reduced variant; a cell stride (every n-th I / J / K, faces of the coarsened
  selection) with true and returned counts in the response is the engine change to make. Not done
  here.
* `wells_curve` for the 3D view (17 - 18 MB each, up to 800 points per well x 600 wells): bounded
  per well only (`maxPointsPerWell`); a total point budget for the view would make it scale with
  the screen instead of the well count. `trajectories` (1.8 MB) is already bounded per well
  (`maxPointsPerWell`).
* `grid_layer` (2.9 MB, one value per cell of a 250 x 200 layer) draws fine as one image on
  Canvas 2D (a pixel per cell), not as polygons.
* Crossplots and histograms are already decimated / binned on the engine (`maxPoints`, `bins`);
  `wells_curve` on the map (4 - 7 MB) is bounded per well.

Encoding: `json` + base64 of a 17 MB response takes 36 ms, `orjson` 6 ms (measured); not worth a
dependency on its own while the transfer and the drawing cost far more.

Where a different front-end library would pay off (the next agent decides): the 3D view's well
curves and grid shell as GPU buffers built straight from typed arrays (three.js `BufferGeometry`
with `InstancedMesh`, or deck.gl layers) instead of per-well objects; the crossplot and map
scatter of hundreds of thousands of points in WebGL (regl-scatterplot, deck.gl `ScatterplotLayer`);
log tracks of many wells with canvas line plots that decimate per pixel (uPlot-style).

## 11. Libraries compared

Measured at tier L on the hot path (one filter: 3 zones, VSH <= 0.6, INCL <= 60 over 12 M rows;
74 K rows pass):

| | time |
|---|---|
| numpy store: mask + gather of the table (first time for this filter) | 58 ms |
| numpy store: same filter again (remembered selection) | 3 ms |
| Polars 2.2 (4 threads): filter + select | 8 - 10 ms (+1 ms to pandas) |
| Polars: filter + weighted mean by zone | 8 - 10 ms (numpy, remembered selection: 1 ms) |
| DuckDB 2.0 (in-process, over Arrow): filter + select | 25 ms |
| JSON encode of a 17 MB response: json / orjson | 36 / 6 ms |

Chosen: the numpy column store, no new runtime dependency. Polars is faster for a first-time
selection (by ~50 ms) and would release the GIL, but the time now sits in the analysis functions
(pandas groupbys, weighted quantiles, fits) written against pandas DataFrames; moving the sample
table alone would mean converting back to pandas per request, the overlap the brief warns
against, and moving everything is a rewrite of `logatlas/analysis` for a gain below the GIL
contention of a view's concurrent calls. DuckDB was slower here and its strength (SQL over Parquet
larger than memory) is not needed while the logs fit in memory (7 GB at 2,500 wells). orjson: see
section 10. Wheels: all three ship wheels for Windows, macOS and Linux for current Python versions
under permissive licences (MIT / Apache), so the option stays open. Not installed in the project
environment; the comparison ran from a scratch folder.

## 12. Not done, and why

* Superseded requests are still computed. The pile-up is now 9.7 s at L for a 10-update drag
  (106 s before), but the engine cannot tell which pending request a newer one replaces: that
  needs a request identity from the UI's `createQuery` (a wire change), then the bridges can drop a
  queued request whose identity has a newer one. Left for the UI work together with progress
  reporting, which needs the same channel.
* The modelling preview (Gibbs sampler), Grid QC's first cell location and the stratigraphic frame
  of the pseudo-blocks: each needs either a compiled kernel or an approximation the method owners
  should agree to (section 9).
* A columnar project cache (re-open under 10 s), float32 log storage (memory under 6 GB) and a
  binary transport for large arrays (section 10) - each measured as worthwhile, none done for time.
* Warming the derived results in the background after opening (zone geometry, logged flags): would
  move 3 - 8 s of first-view latency into idle time; not done because it competes with the first
  requests for the GIL.

## 13. What to expect on your field

(Updated for section 16: the main way in is now DataFrames.)

* **From your DataFrames** (`logatlas.from_frames`, section 16): a 600-well, 12-million-sample
  long table already in memory becomes a project in about 9 s, and the window answers about 10 s
  later (geometry curves and the summary, once). If the table comes sorted by well and MD in
  float64, its columns are used as they are: the logs are not copied. Save it once with
  `logatlas.save(project, "...logatlas")`; that folder then opens in about 2 s (1.3 s plus the
  interpreter) in a fresh process, whatever the size, because nothing is read until a view needs it.
* **From files** (LAS / RMS / CSV): about 1.5 s per 100 MB on 4 cores the first time (25 - 40 s for
  12 M samples), then the cached copy opens like a saved folder (about 2 s).
* **Memory** after opening a saved folder: under 1 GB at 12 M samples (the logs are read from the
  file on use and the operating system can drop them again); in use 1.5 - 4 GB in the analysis
  views. Held in memory, the logs take 8 bytes per sample per curve, NaN where a well lacks the
  curve (3.4 GB at 12 M samples x 35 columns), plus about 1 GB per 10 million grid cells. From
  DataFrames: your frames plus about 1.2 GB at 12 M samples. 2,500 wells / 40 M samples: section 16.
* **Answers to a filter, zone or curve change** grow with the samples that pass the filter, not
  with the project: the log viewer and the correlation panel stay well under 0.1 s; a statistics
  card is 0.1 - 0.3 s at 12 M samples; a whole view of 7 - 8 cards about 1 s; maps and variograms
  0.5 - 3 s. The first time a zone or the grid is touched costs more (5 - 60 s for the grid views at
  10 M cells) and is then remembered until the data or zonation change.
* **After section 17 (compute kernels, with Numba installed)**: a modelling preview after a
  parameter change about 1.3 s at 12 M samples / 10 M cells (the first one 5 - 6 s), volumes
  about 2 s, a variogram under 1 s; Grid QC's first opening about 30 s (cell location now runs in
  the background after the grid loads and is kept on disk for the next session; what remains is
  per-filter table work); the modelling view about 14 s to open. Without Numba the numbers below
  hold.
* **The slow ones** at large size (before section 17): Grid QC's first opening (cell location, about 40 s for the 12 M samples of tier L
  near the grid), the facies modelling preview (grows with the square of the conditioning cells),
  and volumes (cell volumes once per grid, ~15 s for 10 M cells).

## 14. Found that is wrong rather than slow

* Re-opening a project (or opening another) kept the old one in memory until the new one was
  built: with large fields the engine was killed. Fixed (section 7.6).
* The response cache had no size bound (96 entries of up to 30 MB). Fixed (7.5).
* Concurrent identical first computations (one view's calls) multiplied memory. Fixed (7.6).
* Parallel parsing uses worker processes: a *script* that calls `load_project` at import time
  without an `if __name__ == "__main__":` guard cannot start them; the loader then logs a warning
  and parses in one process (the app, the bridge and the tests are not affected).
* The facies Gibbs sampler is O(n^2) per sweep in the number of conditioning cells of a zone and
  runs in Python: at 2,500 wells a preview would take tens of minutes. A design limit for the
  modelling owner, not a bug.
* Zonation from picks reads a pick crossed again *from inside its zone by a hole going down
  steeper than 80 degrees* as a repeated pick (it assumes beds dip less than 10 degrees,
  `io/zonation.py: MAX_BED_DIP`). The generator's small tier S (strong dips in a small field)
  produced such notes for deviated wells that really re-cross a dipping surface; on a field with
  steeper dips (near faults or salt) this assumption would mis-assign zones. Not changed (a
  geological rule, for the data owner to review).

* Well names are matched across files by a key that drops all punctuation and spaces
  (`io/project.py: well_key`), so "NX7-A1-12" and "NX7-A-112" are one well to the loader and their
  logs were merged. The generator's first XL field had such names (platform "A1" next to "A"); it
  loaded as 2,388 instead of 2,500 wells, with merge warnings. The generator no longer makes such
  names; whether real naming schemes can collide this way is for the data owner to judge (the key
  exists to match "15/9-F-11 A" with "15_9-F-11_A").


## 15. Where a DataFrame way in should enter (note for the follow-up)

Not built here (the user's note about DataFrames came at the end of this work; it is handed on).
What the measurements say about where it belongs:

* **Into the sample store, not through per-well objects.** Everything downstream reads
  `Project.samples()` / `SampleStore` (one array per column over all wells, well order =
  `Project.wells`, rows sorted by MD within a well, `offsets` per well). A long frame sorted by
  (well, MD) *is* that layout: its columns can become the store's arrays without a copy when they
  are float64 (curves, MD, X, Y, TVDSS) / int32 (ZONE). Today the store is built *from*
  `Well.data`; the cheapest correct path is to build `Well.data` per well as slices of the frame's
  columns (pandas keeps views) and let `SampleStore` adopt the frame's arrays when the slices are
  contiguous - one copy of the data instead of two (the store's reserved columns duplicate 0.6 GB
  at tier L, 1.9 GB at XL today).
* **What a frame must carry** (the loader's `_build_well` does it for files): canonical curve names
  (`families.AliasTable` + an explicit mapping), MD in metres, X / Y / TVDSS per sample or a
  trajectory per well (`io/trajectory.py`), wellheads and KB, picks or a zone curve for the
  zonation (`io/project.py: apply_zonation`), discrete codes (`CurveMeta.codes`). Then
  `Api.set_project` adds the geometry curves and the edits, exactly as for a folder.
* **Columnar project folder vs this cache.** The parsed-project cache (`io/cache.py`) is a pickle
  of the `Project`: 2.1 GB at L (re-open 12 - 13 s in total), 7 GB at XL (re-open 51 s). A columnar
  format holding the long table plus a small JSON of metadata (wells, zones, picks, curve meta,
  trajectories) would replace it and serve as the "converted once" project format at the same
  time; Feather / Arrow IPC can be memory-mapped (open time independent of size, no parse), Parquet
  is smaller on disk but must be decoded. pyarrow is already installed with pandas 3 here; it
  ships wheels for Windows, macOS and Linux (Apache 2.0). The cache's validity rules (inputs'
  size / mtime / manifest / loader code) carry over unchanged.
* **Generator / harness**: `scripts/make_synthetic_field.py` builds each well's arrays in
  `well_samples()` before writing files; returning them as a long frame is a small change there.
  `scripts/bench.py` opens projects through `open_project`; an "open from frames" measurement needs
  an endpoint or an in-process path, since frames cannot travel over the stdio bridge.


## 16. DataFrames in, one columnar project format (data-in work)

**In short.** The user's data now comes in as DataFrames: `logatlas.from_frames(...)` (pandas;
Polars and PyArrow tables accepted), `logatlas.save(project, "x.logatlas")`, `logatlas.show(project)`.
One on-disk format, a *columnar project folder* of Arrow IPC files, is both the converted
project and the project cache (the pickle is gone). At tier L (600 wells, 12 M samples):

| | before | after |
|---|---|---|
| re-open in a fresh process (to the first answer, interpreter excluded) | 11.7 s (pickle, 2.1 GB) | **1.3 s** (columnar folder, 3.4 GB on disk) |
| resident memory after that open | 3.0 GB | **0.95 GB** |
| `from_frames` on frames in memory | - | **8.9 s** (+9.5 s to the first answer: geometry curves, summary) |
| frames + project in memory | - | 5.9 GB (frames alone 4.7 GB): the logs are not copied |
| first open of the LAS folder (bench, stdio) | 26.7 s | 40.1 s (+ writing the columnar cache, once) |
| first open of the LAS folder, resident after | 3.0 GB | 3.4 GB (one dense copy, see 16.4) |
| tier XL (2,500 wells, 40 M samples) | killed in the spatial view | **not run** (16.8) |

All answers are unchanged (16.6). What is held once and twice: 16.4.

### 16.1 The way in

```python
import logatlas
project = logatlas.from_frames(logs=df, wells=heads, trajectories=surveys, tops=picks,
                               columns={"DEPTH_M": "MD"}, units={"depth": "ft"}, codes={"FACIES": {...}})
logatlas.save(project, "D:/fields/myfield.logatlas")    # also: python -m logatlas convert <folder> <dst>
logatlas.show(project)        # script: window in this process; IPython / Jupyter: a child process
project = logatlas.load("D:/fields/myfield.logatlas")   # memory-mapped
```

* `logatlas/frames.py`: the tables are turned into the loader's own intermediate records
  (`RawWell`, picks, wellheads, trajectories) and go through the same assembly as files
  (`io/project.py: assemble_project`, split out of `build_project`): alias table, unit
  conversions, trajectories, zonation, warnings are the same code. Long table or `{well: frame}`;
  rows sorted by (well, MD) with a stable sort; wells in order of first appearance, names as given.
* Tolerated, each with a warning in `project.meta["warnings"]` (also one `UserWarning`): float32,
  nullable (`Float64`, `Int64`) and Arrow-backed dtypes; categorical / string well columns;
  integer or text discrete codes (`codes=`, `discrete=`); text zone names (ordered by median depth);
  null markers -999.25 / -999 / -9999 / -99999 plus `nulls=`; unsorted rows; repeated (well, MD)
  rows (first kept); rows without well or MD; text curve columns (not used); TVDSS decreasing with
  MD (flipped). Examples, verbatim:
  * `logs: 3 rows repeat the depth of the row before in 2 well(s) (W-2, W-1); the first row of each depth was kept - give one row per (well, MD)`
  * `logs: 2 rows without a well name (0) or a depth (2) not used - fill in the well and MD of every row`
  * `logs: 1 values equal to a null marker (-999.25, -999, -9999, -99999) read as missing in GR`
  * `logs: column 'NOTE' holds text; not used - list it in discrete=[...] or give its codes=... to read it as a discrete curve, or drop it`
  * `logs: TVDSS decreases with MD in 1 well(s) (W-1): read as elevation (negative down) and flipped - give TVDSS positive down, in metres below sea level`
  * no MD or well column: a `ValueError` saying which names are recognised and how to map one.
* `show`: a Project is saved first (to `path`, or `<user cache>/logatlas/shown/<name>.logatlas`);
  edits made in the window go to `logatlas.edits.json` inside that folder and are kept when the
  same path is saved again. Non-blocking mode starts `python -m logatlas <folder>` with stdout to
  `DEVNULL` (no port, no socket; the child is an ordinary app process).
* Adding files to a project made from frames or read from a `.logatlas` folder is refused with a
  message (there are no source files to re-read).

### 16.2 One format: the columnar project folder (`logatlas/io/columnar.py`)

`manifest.json` (format name and version, wells with their columns and metadata, curves, zones,
zonation, focus zones, polylines, the declared grid by path, warnings, the summary results,
provenance / cache key) + `samples.arrow` (one row per sample, wells in manifest order, MD-sorted:
`_WELL`, every `Well.data` column, `_DMD`, `_UNZONED`) + `picks.arrow` + `trajectories.arrow`.
One record batch per file, uncompressed by default.

Stored derived data and its validity: `INCL` / `TVDUNC` with the position-uncertainty settings
used (recomputed when the user's settings differ, `Project._geometry_token`); `_DMD` (a function of
MD only, adopted while MD is the stored array); the project summary's per-state results
(`Project.derived` entries `wells_info`, `curve_values`, `primary_zone`), used only while the store
key (data version and the identity of every well frame) is the one at load time - any edit,
zonation or geometry change recomputes them. Not stored: grids (they stay ROFF / GRDECL / EGRID,
referenced by path), the zone geometry and cell locations (recomputed on first use).

Version mismatch, a damaged or truncated table, a missing file or an inconsistent manifest is a
`ColumnarError` with a sentence saying what to do (convert again); the API returns it as a user
error, the cache treats it as a miss.

### 16.3 Format comparison (test record F1)

* WHAT: Arrow IPC uncompressed / lz4 / zstd against Parquet snappy / zstd, for the tier-L sample
  table (11.97 M rows x 35 columns).
* HOW: `docs/perf-results/data-in/formats.py write <samples.arrow> <dir>` then
  `formats.py open <file> <variant> cold` (page cache dropped for the file with
  `posix_fadvise(DONTNEED)`) and the same warm; fresh process each; this machine; one run each.
* WHY: the format decision (open time, memory, size, behaviour on a network share).
* RESULT (`docs/perf-results/data-in/L-format-comparison.json`):

| variant | write | size | open + numpy, cold / warm | read every value, cold / warm | resident after open |
|---|---|---|---|---|---|
| Arrow IPC, uncompressed, memory-mapped | 6.6 s | 3.16 GB | 0.3 / 0.2 s | 4.4 / 1.8 s | **0.11 GB** |
| Arrow IPC, lz4 | 3.7 s | 0.99 GB | 1.3 / 0.6 s | 3.0 / 2.2 s | 3.2 GB |
| Arrow IPC, zstd | 2.8 s | 0.86 GB | 1.5 / 0.9 s | 3.4 / 2.5 s | 3.2 GB |
| Parquet, snappy | 10.1 s | 0.87 GB | 10.6 / 5.1 s | 12.3 / 6.8 s | 6.9 GB |
| Parquet, zstd | 11.4 s | 0.74 GB | 9.2 / 5.0 s | 11.1 / 6.8 s | 6.9 GB |

Chosen: **Arrow IPC, uncompressed, memory-mapped**. Opening costs nothing and the columns become
the engine's arrays without a copy (zero-copy numpy views); pages are read when a view needs them
and stay reclaimable file cache. Parquet must decode and its row groups come back as chunks that
numpy has to concatenate (a copy: 6.9 GB resident). Compressed IPC is 3x smaller but decompresses
into anonymous memory on open. **Network share** (reasoned, not measured: no share here): mapping a
file over SMB faults pages across the network on first touch, and a dropped connection can fault
the process; there the folder is read fully into memory instead (automatic for `\\server\...`
paths and mapped network drives on Windows, `LOGATLAS_MMAP=0` to force, `load(memory_map=False)`),
and `save(..., compression="lz4")` cuts the bytes to move by 3 (read fully, decompressed on open;
the reader handles both). Measured read-fully on local disk: open 8.7 s vs 4.5 s mapped (an earlier
build that still read all data for the summary).

### 16.4 Memory: what is held once and what twice (test record M1)

* WHAT: resident memory (VmRSS) after open and after the first statistics call, tier L.
* HOW: `docs/perf-results/data-in/open_probe.py <checkout> <folder>` in a fresh process, old engine
  (commit 1ead923 extracted with `git archive`) and new; local disk, warm cache except where noted;
  single runs, repeated runs agreed within 0.05 GB.
* RESULT (`L-open-probe-before.json`, `L-open-probe-after.json`, `L-frames-after.json`):

| opened from | after open | after a statistics call | held twice |
|---|---|---|---|
| pickle cache (before) | 3.0 GB | 3.5 GB | reserved columns (Well.data and the store: 0.6 GB), each curve used (Well.data and the store's LRU, up to 1 GB) |
| columnar folder (after) | **0.95 GB** | 1.55 GB | nothing: the store adopts the mapped arrays, `Well.data` frames are slices of them |
| LAS folder, first open (after) | 3.4 GB | 3.9 GB | nothing; but one dense array per column, NaN where a well lacks the curve (35 x 12 M x 8 B = 3.4 GB, vs 1.9 GB well by well before) |
| from frames (after) | frames 4.66 GB, frames + project 5.89 GB | | nothing for sorted float64 columns (the caller's arrays are adopted); new: ZONE, INCL, TVDUNC, DMD, positions when recomputed |

How it works (`model.py: SampleColumns`, `consolidate`): every float64 column of every well (and
the int32 ZONE) is one array over all wells; each `Well.data` is a row slice of one pandas frame
over those arrays, so pandas' copy-on-write protects them: writing into a well's frame copies that
well's column first, and the store then sees it is no longer a view and falls back to
concatenating (correct, then twice for that column). The caller's DataFrame columns are adopted
the same way: the Series are kept, so a later edit of the caller's frame copies on their side.
The arrays are read-only; replace a column and call `Project.touch()`, as before.

### 16.5 Open times (test record O1) and frames (test record D1)

* O1 WHAT: fresh process to the first answered request (`open_project` returns the summary).
  HOW: `open_probe.py` as in M1; `L.logatlas` written by `python -m logatlas convert`; cold-ish
  (just written, its pages evicted while writing) then warm. RESULT: 1.25 s / 1.4 s (+0.85 s
  import), before 11.7 s / 11.6 s (two runs). The bench (`L-open-after.json`, 16.7) repeats it
  over stdio. Steps that got it there (each measured, `L-open-probe-after.json`): 6.6 s with the
  summary computed well by well from the mapped data; 4.5 s with the summary vectorised over the
  store's columns; 1.3 s with the summary stored. WHY: re-open budget 10 s, target 5 s.
* D1 WHAT: `from_frames` on tier-L frames already in memory. HOW:
  `docs/perf-results/data-in/frames_probe.py <checkout> L` (frames from
  `make_synthetic_field.make_frames`, a sorted long pandas table), single runs per code version.
  RESULT (`L-frames-after.json`): 16.7 s (first version, every column copied) -> 14.2 s -> 8.9 s
  (sorted float64 columns adopted). Of the 8.9 s: the per-well assembly (unit checks, discrete
  codes) about 4 s, the zonation from 26 K picks about 3 s (`io/zonation.py`, unchanged code),
  consolidation of the new columns 1 s. WHY: target under 10 s.
* `convert` of the L files folder: 40.6 s, 3.4 GB written (`L-convert-after.json`, single run).
* B1, the harness (WHAT: open, re-open, fresh process, frames, columnar folder and the log /
  statistics / kriging scenarios over stdio; HOW: `flock $S/heavy.lock python scripts/bench.py
  --project $S/perf/fields/L --transport stdio --no-grid --only logs.,stats.,map.kriging --out
  docs/perf-results/data-in/L-open-after.json`, empty cache, single run, the machine shared with a
  second agent that held the same lock between runs; RESULT `L-open-after.md`): first open
  **40.1 s** (26.7 s before: the parse is the same, the extra is writing the 3.4 GB columnar cache
  with the summary - once per changed folder); re-open in the same process 1.9 s (13.2 s), in a
  fresh process **1.5 s** (12.4 s), the saved columnar folder 1.5 s, resident 0.96 GB;
  `from_frames` 10.5 s (frames from `to_frames`); warm scenario times as before (stats.open 1.1 s,
  stats.zone 0.26 s, logs.open 27 ms, kriging 0.7 s); cold ones read the mapped pages first
  (stats.open 3.8 s cold vs 1.5 s before). Compare with `scripts/bench.py --compare`.

### 16.6 Results do not change: the functional tests

| test | proves |
|---|---|
| `tests/test_frames.py::test_frames_equal_files` | frames built from a loaded project (`to_frames`) give the same wells, zones, sample tables (every curve but TVDUNC, see below), zone runs and API answers (zone table, statistics by zone, histogram with an INCL cutoff) as the files - Drogon, Volve, synthetic tier S; and the store holds no second copy |
| `test_long_and_per_well_layouts_and_libraries` | long table = `{well: frame}` = PyArrow table = Polars frame (Polars from a scratch install; skipped when absent) |
| `test_tolerant_dtypes_and_warnings`, `test_units_and_orientation`, `test_wells_trajectories_tops_and_grid_from_frames` | the bad-input list of 16.1, feet / percent, column mapping, surveys, picks, wellheads |
| `test_a_sorted_frame_is_used_without_a_copy` | zero copy of the caller's columns, and an edit of the caller's frame afterwards does not change the project |
| `test_save_and_open_round_trip` (mapped, read fully, lz4) | save / open: bit-identical frames, wells, picks, trajectories, metadata, answers; stored INCL / TVDUNC and DMD used, not recomputed |
| `test_columnar_edits_version_and_damage`, `test_convert_command` | edits sidecar kept on re-save, a non-columnar folder never overwritten, version mismatch and damage give clear messages (API: a user error), `convert` with no traceback on error |
| `tests/test_perf_load.py::test_project_cache_hit_and_invalidation` | the cache (now columnar): hit equals a fresh parse; changed, added and removed input file, new loader code, a damaged entry and another format version are misses; no pickle written |
| `test_well_name_rule`, `test_colliding_names_are_separate_wells`, `test_volve_names_still_link` | the well-name rule (16.9) |
| `test_show_saves_and_starts_the_app`, `test_child_process_opens_the_folder`, `tests/desktop_smoke.py` (now also runs `logatlas.show()` from a script in a real offscreen window) | `show` in both modes, no listening socket |
| `tests/test_perf_store.py`, `test_perf_equality.py` (unchanged, green) | the store over the consolidated columns gives the reference answers |

TVDUNC is left out of the frames-vs-files comparison on purpose: a path rebuilt from its stations
is a "position table", so the extra uncertainty term of paths approximated from picks does not
apply (a difference of provenance, not of computation).

### 16.7 Settings (speed and memory) and how to choose them

| setting | default | trades | how to choose |
|---|---|---|---|
| `LOGATLAS_MMAP` / `load(memory_map=)` | map, except on a network share | open time and resident memory vs robustness on SMB | local SSD: map. Network share: read fully (default there), or copy the folder locally. Measure: `bench.py --project <folder>` "open the columnar folder" with `LOGATLAS_MMAP=0` and `1` |
| `save(compression=)` | none | 3x smaller files vs decompressing into memory on open | none on local disk; `"lz4"` on a slow share |
| `LOGATLAS_CACHE_DIR` | user cache folder | where parsed file projects are cached (3.4 GB at L) | a local SSD with room for `KEEP` projects; `off` to disable |
| `LOGATLAS_CACHE_MIN_MB` | 20 | caching small projects is not worth the disk | leave |
| `LOGATLAS_CACHE_KEEP` | 3 | disk space vs re-parsing | number of large fields opened in turn |
| `LOGATLAS_STORE_MB` | 1024 | the store's LRU of concatenated curve columns; adopted (held-once) columns do not count | now matters only for columns that are not views (after in-place edits) - leave |
| `LOGATLAS_CACHE_MB` (`api/core.py`) | 512 | encoded responses kept | larger with plenty of RAM; measure `cached` column of the bench |
| `LOGATLAS_LOAD_WORKERS` | by size: 0 below 40 MB / 8 files, else min(cores, 8, files / 4) | parse time vs memory per worker | cores - 1 on a large VDI for LAS folders; irrelevant for frames / columnar |
| `CLOSE_BEFORE_OPEN_SAMPLES` (`endpoints_project.py`) | 5 M samples | a failed open leaves nothing open vs two fields in memory | raise on a machine with RAM for two fields |
| float64 everywhere | float64 | memory vs results | float32 halves the logs but changes results in the 7th digit (not done) |
| dense columns (NaN where a well lacks a curve) | dense | one copy and zero-copy views vs memory for sparse curve sets | fine when most wells have most curves; a field with many rare curves pays 8 B per sample per curve (16.8) |

### 16.8 What was not done, and why

* **Tier XL was not run.** Building XL in memory, by any route, needs one dense copy (25 curves +
  10 derived / reserved columns x 39.5 M x 8 B = 11 GB) plus the parsed wells or the user's frames
  while it is built: more than this 15 GB machine, which a second agent shared during this work.
  Opening an XL *folder* would map it (resident ~1 - 3 GB in the analysis views by the L numbers),
  but writing one needs the dense copy first. Next step: write the columns into the folder well by
  well (`np.memmap` / a streamed Arrow column), so convert and `from_frames` peak at one well, then
  run `scripts/make_synthetic_field.py --tier XL` + `convert` + `bench.py --project XL.logatlas`.
* `from_frames` to the first answer is 18 s at L: the geometry curves (4 s) and the summary (5 s)
  are computed once; `save()` stores both, so a saved folder opens in 1.3 s.
* Not measured: a network share; Windows; Polars at L (only at test size); frames that are not
  sorted at L (one gather per column: expect +3 - 5 s).

### 16.9 The well-name rule (fixed)

`io/project.py: link_names`. An exact name always wins. The normalised key (case, spaces,
punctuation, country prefix ignored) links a name of one source (picks, trajectories, wellheads)
to a well of another only when exactly one well has that key and no other name of the same source
claims it. Two different names in one source are never merged ("NX7-A1-12" and "NX7-A-112" stay
two wells, with a warning); a name matching several wells is not linked and the warning names them
all; frames take the well id per row as it is. Volve's `trajectories/15_9-F-12.csv` still links
to `15/9-F-12`, and "15_9-F-11_A" to "15/9-F-11 A" (tests).

### 16.10 This machine vs the target (for the agent on the VDI)

This machine: 4 cores, 15 GB shared by everything, Linux container, local disk, no GPU, numpy 2.5,
pandas 3.1, pyarrow 26. The target: Windows VDI, more RAM and cores, data possibly on a network
share. Untested there, by design of this environment: memory-mapped files on Windows (a mapped
file blocks a replace or delete: `save` over an open folder raises a clear error; the cache prunes
what it can), network-drive detection (`GetDriveTypeW`), the child process of `show` on Windows
(`CREATE_NEW_PROCESS_GROUP`), paths with drive letters and UNC prefixes, `fsync` speed on NTFS.
Measure first, in this order: (1) `python -m logatlas convert` of a real export and
`bench.py --project <that>.logatlas --transport stdio --only logs.,stats.` (open, memory); (2) the
same with `LOGATLAS_MMAP=0` if the folder is on a share; (3) `from_frames` on the user's frame
(`frames_probe.py`-style: time and resident memory) - whether it is sorted float64 decides whether
the logs are copied; (4) `bench.py --compare` against `docs/perf-results/data-in/L-open-after.json`.

### 16.11 Found that is wrong rather than slow

* `tests/desktop_smoke.py`, run as a script, imported the *installed* package, not the checkout it
  sits in (a worktree tested the main checkout's code). Fixed: it puts its checkout first.
* The bench recorded an empty git commit in worktrees; it now records the commit (and "+changes").
* `logatlas/web/index.html` is tracked although every build rewrites it: easy to commit by
  accident (`git add -A logatlas`); worth untracking or ignoring.


## 17. Compute kernels: what the views still waited for (compute-kernel work)

**In short.** At tier L (600 wells, 12 M samples, 10 M cells), over stdio, before -> after; the
UI benchmark's view time in brackets:

| user action | before | after, kernels on | after, kernels off | target | met |
|---|---|---|---|---|---|
| Modelling: preview after a parameter change (`modeling.preview` warm) | 67.9 s | **1.2 - 1.3 s** | 65.1 s | < 3 s warm | yes |
| Modelling: first preview of the session (cold) | 88.5 s | 5.3 - 6.5 s | 81.3 s | | |
| Modelling view open (UI) | (247.9 s) | (**14.1 s**) | | < 10 s | no (17.8) |
| Grid QC first open (`gridqc.open` cold) | 65.2 s (UI 74.1 s) | 30.9 - 34.8 s (UI **29.6 s**) | 53.6 s | < 10 s | no (17.8) |
| Grid QC after (warm) | 5.9 s | 5.3 - 5.8 s | 5.2 s | < 2 s | no |
| Volumes, first time / after | 18.0 / 4.8 s (UI 17.3 s) | **2.1 / 1.7 s** (UI 2.2 s) | 16.6 / 4.7 s | < 3 s | yes |
| Spatial view (`spatial.open` cold / warm) | 3.2 / 3.5 s (UI 6.3 s) | 2.1 - 4.3 / **1.6 - 1.7 s** (UI **1.7 s**) | 3.6 / 3.2 s | 1 s | no (closer) |
| One variogram (`variogram.fit` cold / warm) | 1.6 / 2.8 s | **0.8 / 0.9 s** | 1.7 / 2.8 s | 1 s | yes |
| Map first open (`map.open` cold) | 12.2 s (UI 12.8 s) | 11.1 - 12.3 s (UI 12.3 s) | 11.7 s | < 3 s | no: not done (17.8) |
| Statistics view (`stats.open` warm) | 0.94 s (UI 2.1 s) | 1.0 - 1.2 s (UI 1.65 s) | 1.15 s | 0.3 s | no: not done (17.8) |
| Marking update (`marking.brush` warm) | 0.93 s | 0.89 - 0.92 s | 0.97 s | 0.3 s | no: not done (17.8) |

Ranges are two or three single runs (K1, K2). Every answer is unchanged (17.4): seeded facies,
cell indices, volumes, the stratigraphic frame - bit for bit, kernels on, kernels off and the
code before. Tier XL through the columnar path and the 3D coarse shell were not reached (17.8).

### 17.1 What was changed

| where | what | how it stays identical |
|---|---|---|
| `logatlas/kernels/__init__.py` | the one place that decides: `LOGATLAS_NUMBA=0` turns every kernel off; Numba missing or a kernel failing to compile -> the numpy code, one log line; kernels compiled / loaded in the background warm-up thread (`api/core.py: warm_up`, after the endpoint imports; the window and the stdio bridge start it); a request never waits: until a kernel is ready `kernels.get` returns None and the numpy code runs; on-disk cache `<user cache>/logatlas/numba` (`NUMBA_CACHE_DIR`); `kernels.status()` (active kernels, compile times) is written into the bench JSON (`meta.kernels`) | the numpy code stays, and is the reference in the tests |
| `kernels/gibbs.py`, `modeling/facies.py: sample_truncated` | the truncated-Gaussian Gibbs sweeps (the O(n^2) Python loop) compiled; the bound search in a branch-free loop the compiler vectorises while every value is finite (an exact NaN-aware loop otherwise); scipy's own `log_ndtr` / `ndtri_exp` (their compiled entry points in `scipy.special.cython_special`) and the C library's `exp` / `log`; the uniforms drawn by each chain's generator for a block of sweeps at once (`rng.random((m, n))` is the stream of m calls of `rng.random(n)`); the two chains, and the facies levels of a preview (`modeling/engine.py: _facies_fields`), run at the same time in threads (the kernel releases the GIL) | same draws in the same order, same arithmetic order, no fastmath; a max / min is exact in any order; the threads run independent chains with their own generators |
| `kernels/cells.py`, `grid/wells.py: locate` | cell location without xtgeo's spatial index: a bucket grid over the columns, bisection of a column's layers, the cell's corners from the pillars, its trilinear coordinates by Newton's method; points within 1e-6 (trilinear) of a face, or in an unusual cell, are decided by xtgeo's own point-in-cell test (17.3) | 0 differences on every sample of Drogon, Volve, tiers S, M and L (17.3) |
| `grid/wells.py: locate_rows, prelocate`, `api/endpoints_grid.py: grid_load` | with the compiled locator every sample is located in one batch, in a background thread right after a grid is loaded; the locations are kept on disk (`<cache>/cells/<key>.npy`, valid while the grid file's path / size / mtime, its dimensions, the locator version and every sample position are unchanged; 4 kept); `np.unique` skipped where the rows are already sorted and unique (5 s at L) | the same cells; a damaged or stale entry is a miss |
| `kernels/volumes.py`, `simready/geometry.py` | bulk volumes of all cells and the three per-cell reductions of a contact (float32 mean, shallowest top, deepest base), compiled and cell-parallel | numpy's arithmetic in its order, including the order in which `numpy.einsum` adds a 3-term dot product here, (x0 y0 + x2 y2) + x1 y1 (found by comparison), and numpy's pairwise float32 sum of 8 |
| `kernels/idw.py`, `analysis/spatial.py: _idw_surfaces` | the inverse-distance weight matrix of the stratigraphic frame and its row sums, compiled and row-parallel; the matrix-vector products stay numpy's BLAS call on the same matrix | `math.hypot` = `np.hypot` (tested on 2 M pairs), `x ** 2.0` as numpy's `x * x`, numpy's pairwise summation re-implemented (tested on 305 lengths) |
| `pyproject.toml` | extra `fast = ["numba>=0.60"]`, in `all` | |
| `kernels/__init__.py: one_at_a_time` (added after the merge) | the kernels with a parallel loop (`cells.locate`, `volumes.*`, `idw.weights`) run behind one process-wide lock, also for their trial run when they are built. Requests arrive on several threads, and Numba's `workqueue` threading layer - what is left on a machine where neither TBB nor an OpenMP runtime loads - ends the process on concurrent use ("Concurrent access has been detected"; reproduced here with `NUMBA_THREADING_LAYER=workqueue` and four threads). A parallel kernel uses every core anyway | no arithmetic touched |
| `kernels/__init__.py: _MODULES` (added after the merge) | each kernel's module is imported when that kernel is built, inside the same `try`: a module that cannot be imported on a machine (the Gibbs kernel binds C symbols by name) turns only that kernel off. Before, all four were imported together, so one failure disabled all and raised in the warm-up thread. `prelocate` waits for a compilation in flight (`kernels.require`) instead of giving up | |

No change of method was made or switched on (17.6).

### 17.2 Test records

Machine: 4 cores (Xeon 2.1 GHz, AVX-512), 15 GB shared by everything, Linux, Python 3.13,
numpy 2.5, scipy 1.18, numba 0.68.1, xtgeo 4.28; nothing else running (one heavy job at a time);
single runs unless stated. Field: tier L as a columnar folder (`$S/perf/fields/L.logatlas`).
Before = commit `ed78e15` (extracted with `git archive`; same bench scenarios). Raw files in
`docs/perf-results/kernels/`.

**K1 - the engine, before / after, kernels on and off.** WHAT: every scenario that touches the
kernels, cold / warm / cached, peak RSS per scenario. HOW: `python scripts/bench.py --project
L.logatlas --transport stdio --only modeling.preview,gridqc.,volumes,map.,spatial.,variogram.,stats.,marking.
--no-reopen --no-frames`, with the checkout before, with the kernels (`LOGATLAS_NUMBA` unset)
and with `LOGATLAS_NUMBA=0`. WHY: the user's waits per view; kernels off is what a machine
without Numba gets. RESULT: the table above; `L-engine-before.*`, `L-engine-kernels-on-after.*`
(taken before the contact reductions were compiled: volumes 4.9 s there), `L-engine-kernels-off-after.*`.
Kernels off = the code before plus two plain fixes (`np.unique` skipped: Grid QC 65 -> 54 s).
Peak RSS in Grid QC 9.5 -> 6.6 GB with the kernels (no xtgeo search structure).

**K2 - first and second session.** WHAT: the same scenarios twice with a kept cache folder
(Numba cache and cell locations empty the first time, filled the second). HOW: as K1 with
`--keep-cache` and `LOGATLAS_CACHE_DIR` set to an empty folder, run twice. WHY: what the next
day costs. RESULT (`L-final-first-session-after.*`, `L-final-second-session-after.*`): preview
6.4 / 1.2 s, then 5.3 / 1.3 s; Grid QC 30.9 s, then 31.4 s (locations read from disk the second
time: location is no longer where Grid QC's time goes, K5); volumes 2.1 / 1.7 s, then 2.0 /
1.7 s; spatial 4.3 / 1.7 s, then 3.4 / 1.6 s; resident after open 3.6 GB the first time and 2.6 GB the second. *Corrected after the merge:*
the 1 GB is the background location of every sample (the position columns read in from the
memory map, and the work arrays), not the compilation: with the compile cache filled both times,
an empty `<cache>/cells` gives 3.61 GB and a filled one 2.60 GB
(`L-open-memory-cells-located-after.md`, `L-open-memory-cells-from-disk-after.md`; `bench.py
--only volumes --keep-cache`, `LOGATLAS_CACHE_DIR` on an empty folder, run twice). In the first
of those runs the first volumes took 3.5 s instead of 1.5 - 1.8 s: it shared the cores with the
locating. A spot check of K1 on the merged code (`L-spot-check-after-merge.*`): preview 5.5 /
1.3 s, volumes 1.8 / 1.4 s, one variogram 3.0 / 0.9 s.

**K3 - the views in the UI.** WHAT: view open and interactions in the real UI, GPU off. HOW:
`node tests/e2e/perf.mjs --project L.logatlas --gpu off --views map,statistics,spatial,gridqc,modeling,simready`
with an empty cache folder (the kernels compiled in the background at start: a first run on a
new machine). WHY: what the user sees. RESULT (`L-ui-gpu-off-after.*`; before =
`docs/perf-results/views/L-gpu-off-after.*`): modelling open 247.9 -> **14.1 s**; Grid QC open
74.1 -> 29.6 s, its zone change 33.0 -> 24.4 s; simulation model (volumes) 17.3 -> **2.2 s**;
spatial open 6.3 -> **1.7 s**, its curve change 7.5 -> 2.3 s; statistics 2.1 -> 1.7 s and map
12.8 -> 12.3 s (unchanged code: noise).

**K4 - compile time.** WHAT: the first-call cost of every kernel, cold (empty cache) and from the
disk cache. HOW: `python -c "from logatlas import kernels; kernels.warm_up(background=False);
print(kernels.status())"` with a new `NUMBA_CACHE_DIR`, three times. RESULT: cold: Gibbs 1.0 -
1.2 s, cell locator 3.6 - 4.2 s, volumes 0.6 s, IDW 1.1 - 1.2 s (6.3 - 7.3 s in all, in the
background thread, sharing the GIL with the first requests); from the cache 0.09 - 0.11, 0.02,
0.003, 0.004 s (0.13 s in all). Import of numba 0.12 s; all kernels loaded: 0.22 GB resident.
Two things break Numba's disk cache, found here and avoided: kernels defined inside a function
(the closure differs in every process: recompiled each start) and recursion (a recursive cached
function crashed the process when loaded from the cache; the pairwise sum uses a stack).

**K5 - where Grid QC's remaining 30 s go.** WHAT: per call, in-process, after the samples are
located. HOW: `bench.py --transport inproc --only gridqc.,volumes`, cProfile of single calls
(scratch `prof_call.py`); raw `L-gridqc-inproc-calls-after.json`. RESULT: each `grid_compare` /
`grid_vertical_profile` with a new filter builds that filter's blocked-well table
(`grid/wells.py: _block_wells`: the located samples' table, groups by (well, cell), weighted means:
3.4 - 6.9 s each at L); each `vertical_trend` the zone positions (`analysis/trends.py:
zone_positions`, 5 - 6 s; half of it `Project.zone_intervals` the first time, pandas' Arrow
column conversions). Location: 5.9 s for the 6.2 M samples near the grid on 4 cores (xtgeo
17 - 35 s), in the background after the grid loads, then 0. Table work per filter, not one loop.

**K6 - Modelling open: what is left (14 s in the UI).** `modeling_defaults` 4.3 s (the located
samples' table of the zone: `modeling/scaleup.py: located_samples`, pandas), `modeling_describe`
2.6 s (`modeling/simbox.py: box_from_grid` for each of 30 zones: medians and means over 10 M
cells' edges, once per session), the preview 1.2 - 1.8 s, two grid layers 0.2 s; the view's 8
calls run concurrently. At 2,500 wells: a sweep is O(n^2) in the conditioning cells of a zone
level; on synthetic chains n = 1,400 cells x 500 sweeps x 2 chains takes 1.3 s (numpy 33 s); with
four times the wells per zone (n ~ 5,600; the dense kriging allows 8,000) a preview would be
about 16 times that, ~20 s warm on this machine: a job, not a live preview. Not measured at XL
(XL has no grid).

### 17.3 The cell locator: xtgeo's cells, and what happens on a face

xtgeo's C++ source is not in its wheel; its behaviour was established by probing (scratch
`probe_pic*.py`, `probe_order.py`, `probe_concave.py`): `get_ijk_from_points(method="spatial")`
uses the point-in-hexahedron method `Optimized`, which on 2,400 random distorted cells x 150
points always agreed with `Isoparametric` (trilinear coordinates in [0, 1] to ~1e-9), except
for cells whose top or base is concave in map view (then `UsingPlanes`); it tries the previous
point's cell first, then the cells of its index in (i, j, k) order. The compiled locator decides
only where that cannot matter: a point inside one cell by more than 1e-6 (trilinear) and clear of
every other candidate, or clear of all. Everything else - near a face, a cell not strictly
convex in map view, degenerate, folded, not converging, a pinched cell's surface - goes to
xtgeo's own test, in xtgeo's order, previous point's cell first (`grid/wells.py:
_decide_with_xtgeo`). Its cell corners are xtgeo's bit for bit (3,000 cells per grid, tested).

| grid | samples compared (all near the grid) | different cells | undecided -> xtgeo's test | 20,000 random points | compiled / xtgeo |
|---|---|---|---|---|---|
| Drogon | 14,164 | 0 | 123 | 0 different | 0.06 / 0.30 s |
| Volve | 49,033 | 0 | 136 | 0 | 0.22 / 0.26 s |
| tier S | 39,831 | 0 | 0 | 0 | 0.04 / 0.03 s |
| tier M | 1,049,693 | 0 | 21 | 0 | 1.1 / 0.8 s (first call) |
| tier L | 6,151,382 | 0 | 218 | 0 | 5.9 / 17.4 s |

Raw: `<grid>-locator-vs-xtgeo-after.json` (scratch `locate_check.py`). **On a cell face** (a
point within ~1e-9 m of a face, edge or corner shared by cells) the point is in each of them and
xtgeo's answer depends on the point before it in the batch: on Drogon the same point gets
(43, 73, 35) alone and (43, 74, 35) in a batch. The locator follows that rule, which made tier
M's one face sample agree. For 24,000 constructed points on faces / edges / corners of random
cells (consecutive points in unrelated cells) it still picks a different one of the containing
cells than xtgeo for 0.1 - 16 % - always a cell that xtgeo's own test says contains the point
(tested). So a real sample exactly on a face may get the other cell than the old code - which
before could also depend on which view located it first. No sample of the five grids does.
Untested: overlapping cells (crossing pillars); they reach xtgeo only when the kernel sees two
candidates.

### 17.4 Results unchanged: which test proves what

| test | proves |
|---|---|
| `tests/test_kernels.py::test_gibbs_sweeps_bit_identical` | the Gibbs sampler with the kernel = `LOGATLAS_NUMBA=0` = the old code (`perf_reference.reference_sample_truncated`, verbatim): values, diagnostics, the generator's state afterwards; 5 problems up to 220 cells incl. negative correlations |
| `test_gibbs_kernel_on_non_finite_input`, `test_truncated_normal_scalar_identical` | NaN and infinite bounds (the exact loop); the draw on 12 x 12 x 8 x 3 edge and tail values |
| `test_locator_same_cells_as_xtgeo[drogon, volve, S]` | every sample and 5,000 random points in the same cells as the old xtgeo code; corners bit for bit; points on faces / edges / corners in a cell that xtgeo's test says contains them; "in no cell" as xtgeo |
| `test_cell_locations_kept_on_disk` | stored locations = located; a changed grid file and a damaged entry are misses |
| `test_bulk_volumes_bit_identical[drogon, volve, S]` | bulk volumes and `fraction_above` (scalar and per-cell contacts, both rules), bit for bit |
| `test_idw_weights_bit_identical` | the frame's surfaces bit for bit; the pairwise row sum = numpy's for 305 lengths up to 9,000 |
| `test_scenarios_identical_kernels_on_and_off[drogon, volve, S]` | every non-state-changing bench scenario answered identically with the kernels on and off (JSON, timings aside) |
| `tests/test_perf_equality.py` (`sample_truncated`, `_facies_fields`, `locate` added to `perf_reference.REPLACED`) | every scenario on Drogon identical to the old code |
| the whole suite once more with `LOGATLAS_NUMBA=0` | the numpy path works everywhere |
| `test_parallel_kernels_from_several_threads_on_the_fallback_threading_layer` | four threads calling the parallel kernels at once under `NUMBA_THREADING_LAYER=workqueue` (a subprocess): the process survives |
| `test_a_kernel_that_cannot_be_built_turns_only_itself_off` | a kernel module that fails to import is reported in `kernels.status()["failed"]`; the others build, nothing raises |

Tolerances set: none; every comparison is bit for bit. `tests/conftest.py` makes the kernels
ready before a test session (as the app does at start), so every test runs them unless
`LOGATLAS_NUMBA=0`. A saved recipe rebuilds the same model because every piece it goes through
is bit-identical (the modelling run itself is state-changing and not in the on/off scenario
comparison; the modelling and workflow tests pass in both modes).

### 17.5 Settings

| setting | default | trades | how to choose |
|---|---|---|---|
| `LOGATLAS_NUMBA` | on when Numba imports | compiled kernels vs the numpy code | leave on; `0` if Numba misbehaves on the VDI (same results) |
| `NUMBA_CACHE_DIR` | `<user cache>/logatlas/numba` (`%LOCALAPPDATA%\logatlas\numba` on Windows) | 6 - 7 s of compilation once vs 0.13 s | a local, writable folder, not a share |
| `NUMBA_NUM_THREADS` (Numba's) | cores | threads of the cell-parallel kernels (locator, volumes, IDW) | leave; results do not depend on it |
| `NUMBA_THREADING_LAYER` (Numba's) | the first of TBB, OpenMP, workqueue that loads (OpenMP on the test machine) | how the parallel kernels get their threads | leave; the parallel kernels run one at a time, so each layer is safe. `numba -s` lists what a machine has |
| `LOGATLAS_PRELOCATE` | on with the compiled locator | all samples located after a grid load (5.9 s at L on 4 cores; scales with samples near the grid / cores) vs on first use | leave on; off where background CPU hurts |
| cell-location cache (`<cache>/cells`, 4 kept) | on unless `LOGATLAS_CACHE_DIR=off` | 12 bytes per sample on disk (144 MB at 12 M) vs locating again | leave |
| `kernels/cells.py: BAND` | 1e-6 (trilinear) | points this close to a face go to xtgeo's test (0 - 2 % measured) | do not raise: it guarantees xtgeo's cells |
| `modeling/facies.py: MAX_SWEEPS`, `RHAT_LIMIT` (unchanged) | 500, 3.0 | a preview costs ~ sweeps x n^2 per level | see 17.6 |
| Gibbs threads | 2 chains x the levels of a preview | | results independent of cores |

### 17.6 Changes of method: none made

None was needed for the preview target at L (1.2 - 1.3 s). From the profile's call counts
(blocks of sweeps per chain), most levels at L do not reach R-hat <= 3 within 500 sweeps: the
sampler then runs all 500 and reports "not converged", so `MAX_SWEEPS` sets the cost. A search
neighbourhood / maximum of conditioning data (Petrel-style) would make a sweep O(n k) instead of
O(n^2) - the route at 2,500+ wells per zone (K6); it changes results and needs a parameter whose
default keeps today's: not built. A nearest-k frame was not needed (one variogram 0.9 s).

### 17.7 This machine vs the target

More cores on the VDI: the cell-parallel kernels and the parallel chains / levels scale with
cores; one chain's sweep does not. Untested on Windows: Numba's wheel and its disk cache under
`%LOCALAPPDATA%`; `ucrtbase` as the C library whose `exp` / `log` the Gibbs kernel binds (Linux:
libm; Python's `math` uses the same library there, so identity is expected - `test_kernels.py`
checks it); whether numpy's SIMD dispatch adds `einsum`'s 3-term dot product in the same order
on the VDI's CPU (if not, `test_bulk_volumes_bit_identical` fails: switch the volumes kernel off
or adapt it - numpy itself would then differ between the two machines too). Measure first there:
(1) `python -m pytest tests/test_kernels.py`; (2) K4 (compile time, cache folder writable);
(3) K1 with and without `LOGATLAS_NUMBA=0` on the real field; (4) `perf.mjs --views gridqc,modeling`.

### 17.8 Not done, and where to pick up

* **Grid QC first open (31 s) and Modelling open (14 s)**: now table work per filter, not
  location (K5, K6): `grid/wells.py: _block_wells` / `_aggregate` (np.unique + bincount; a
  group-by-first-appearance kernel would give the same groups), `analysis/trends.py:
  zone_positions`, `modeling/scaleup.py: located_samples`, `modeling/simbox.py: box_from_grid`
  (once per session; could run with the background locating). Each is exactness work against
  pandas / numpy reductions.
* **Map first open (12 s)**: trajectories (RDP: 2.7 s in-process, 9.7 s among the view's
  concurrent calls) and the zone geometry, once per session. Storing the RDP levels and the zone
  geometry in the columnar folder (store key as validity) is the route; compiling RDP needs
  `np.linalg.norm`'s BLAS rounding reproduced (not checked). Not started.
* **Statistics (1 - 1.2 s) and marking (0.9 s)**: unchanged. In-process the calls one after the
  other take as long as at once over stdio (section 8), so the GIL is not the limit; their own
  analysis work is (0.1 - 0.3 s each). One batch call sharing intermediate results is the route
  the numbers point to (a wire and UI change). Not started.
* **Tier XL** through the columnar path (the folder written well by well), and the 3D coarse
  shell (`grid_mesh` with a cell stride): not started.
* **Per-view peak memory at L, columnar path, kernels on** (`L-all-scenarios-memory-after.*`,
  VmHWM per scenario, one session in bench order): after open 3.7 GB (2.6 GB when
  the cell locations are read from disk - see K2), log viewer 4.9, map 5.2, statistics 5.1, marking 5.0, spatial 5.5, 3D 7.1, Grid QC 6.7
  (9.5 before), modelling 7.7, volumes 7.1, a modelling run 8.4 GB.

### 17.9 Found that is wrong rather than slow

* xtgeo's cell for a point on a face shared by two cells depends on the point before it in the
  batch (17.3): before, the cell of such a sample could depend on which view located it first.
  Now all samples are located in one batch.
* `locate_rows` ran `np.unique` on 12 M already sorted rows: 5 s at L per first location.
* At L most Gibbs levels do not converge within `MAX_SWEEPS` (R-hat > 3): the preview's "not
  converged" note is the normal case on this field, and its cost is 500 sweeps.
