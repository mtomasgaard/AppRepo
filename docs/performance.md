# Performance on a large, mature field

The app had only been run on Drogon (9 wells, 11 K samples) and Volve (33 wellbores). This note
measures it at the size of a large, old field, says where the time and the memory went, and
records what was changed, with numbers before and after. Engine side only (Python, loading, the
wire); drawing in the browser is the next piece of work - section 9 lists what it starts from.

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
| XL | 2,500 | ~40 M (run pending) | 25 | 40 | none | | |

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

## 7. What was changed, and the numbers after

(In progress: the fixes are in the following commits; this section and the before / after tables are filled in as they are measured.)
