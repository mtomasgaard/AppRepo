# SimAtlas

A desktop app for reservoir simulation results: maps, 3D, cross sections, time series, wells,
run comparison and quick scenarios, all following one time bar. Svelte UI in a pywebview
window talking to Python through the webview's JS bridge: **no local server, no port**. Every view
works without a GPU (the 3D view has its own CPU renderer).

| View | What it shows |
|------|---------------|
| Overview | Field profiles across runs, key figures; open a store or a sample |
| Map | A layer, or a layer range aggregated, of any property at the time bar's step; wells with rate bubbles; A − B and Δt differences; for an ensemble, mean / P10 / P50 / P90 / P10 − P90 / std dev over the realisations; click a cell or well for its history |
| 3D | The grid's visible faces (fault walls included) for an I/J/K box, optionally only cells within a value range; wells; click a cell |
| Cross section | Depth against distance along a grid row / column, a line drawn on the map, or a chain of wells; real cell geometry; wells projected |
| Time series | Summary vectors by kind (field, well, group, region, …), runs overlaid, ensemble fans (P90 – P10 band, P50, mean, optionally every realisation), history as dots, linked zoom |
| Wells | History-match misfit heatmap (well × rate, plus RFT), small multiples of every well, well detail: rates, completions against time, RFT (pressure vs depth: measured with error bars, each run, initial profile, zones) and PLT (flow per connection, share by zone over time) |
| Compare runs | KPI table (recovery, cumulatives, peak rate, misfit) with a distribution row per ensemble (a dot per realisation; click one for run A), A − B over time, in place and recovery per region |
| Scenarios | Decline curves (Arps) per run with forecasts and ultimate recovery; injection what-if with a capacitance-resistance model |

## Run

```sh
pip install -e ".[desktop,eclipse]"          # numpy, pandas, pyarrow; pywebview; resfo
python -m simatlas path/to/field.simatlas     # or: python -m simatlas --sample synthetic | synthetic-m | synthetic-ens | reek
python -m simatlas --no-gpu ...               # keep the webview off the GPU (unstable VDI GPUs)
```

From Python: `import simatlas; simatlas.show("field.simatlas")`.

## Getting results in

**From Eclipse / OPM Flow binary output** (EGRID, INIT, UNRST, SMSPEC/UNSMRY, RFT; connection rates
from XCON in the restart):

```sh
python -m simatlas convert CASE.DATA field.simatlas --name "My field"
python -m simatlas convert SENS1.DATA field.simatlas --append --run-id sens1 --run-name "Sensitivity 1"
# an ensemble: every matching case, numbered from its realization-N folder (FMU / ERT layout)
python -m simatlas convert-ensemble 'fmu/realization-*/iter-0/eclipse/model/CASE.DATA' field.simatlas --append --ensemble prior
python -m simatlas convert R7.DATA field.simatlas --append --ensemble prior --realization 7     # or one at a time
```

**From your own reader**, write the store directly from numpy / pandas:

```python
from simatlas import store

p = store.create_project("field.simatlas", "My field", crs="EPSG:23031", units="METRIC")
store.write_grid(p, coord, zcorn, actnum)      # Eclipse-style corner point: (ny+1, nx+1, 6), (nz, ny, nx, 8), (nz, ny, nx)
store.write_static(p, "PORO", poro)            # active-cell values, or a full (nz, ny, nx) array
store.write_static(p, "PORV", porv)
store.write_static(p, "FIPNUM", fipnum.astype("int32"))

# one run; dynamic arrays one report step at a time (bounded memory):
store.write_run(p, "base", name="Base case", dates=report_dates, summary=summary_df,   # DATE column + "FOPR", "WOPR:P1", ...
                wells=wells_df, connections=conns_df, units={"FOPR": "SM3/DAY"})
with store.DynamicWriter(p, "base", "PRESSURE", len(report_dates)) as w:
    for t, d in enumerate(report_dates):
        w[t] = pressure_at(d)                       # (nactive,) or (nz, ny, nx)
```

`wells_df` columns: `step, well, type ('prod' | 'winj' | 'ginj' | 'oinj'), open, head_i, head_j` (one row
per well and report step it exists); `connections_df`: `step, well, i, j, k, active, open, order`
(0-based indices; `active` = active-cell index or -1), optionally `orat, wrat, grat` (surface rates per
connection, production > 0, injection < 0: the PLT). `zcorn` holds depths (positive down), corner
`c = 4*bottom + 2*dj + di`.

Pressure surveys (RFT):

```python
store.write_observed_rft(p, obs_df)    # measured: well, date, depth (TVD), pressure [, error, i, j, k]
store.write_rft(p, "base", sim_df)     # a run's simulated RFT: well, date, i, j, k, depth, pressure [, swat, sgas]
```

Without a run's RFT table the app takes the grid pressure at the report step on or before the survey.

Ensembles: tag each realisation's run with `extra={"ensemble": "prior", "realization": 7}` in
`write_run`. Realisations share the grid and static properties; the statistics put every member on
the first member's dates (summary) or the report step at the same date (maps).

### Store format (`simatlas/1`)

```
manifest.json                 format, name, crs, units, grid {nx, ny, nz, nactive}, runs, zones, regions
grid/coord.npy                (ny+1, nx+1, 6) f8   pillar top xyz, bottom xyz (map coordinates)
grid/zcorn.npy                (nz, ny, nx, 8) f4   corner depths
grid/actnum.npy               (nz, ny, nx) u1
static/<PROP>.npy             (nactive,) f4 / i4
runs/<id>/run.json            name, start, dates (one per report step), days [, ensemble, realization]
runs/<id>/dynamic/<PROP>.npy  (nsteps, nactive) f4
runs/<id>/summary.arrow       Arrow IPC: DATE, DAYS, then one column per vector; units in the schema metadata
runs/<id>/wells.arrow, connections.arrow
runs/<id>/rft.arrow           simulated RFT (optional)
observed/rft.arrow            measured RFT (optional)
```

Active cells are in natural order (i fastest, then j, then k), so a layer is one contiguous range
and a layer at one step is one slice of a memory-mapped array: nothing is parsed or loaded on open.
Optional manifest entries: `"zones": [{"name", "k0", "k1"}]` (0-based layers) and
`"regions": {"FIPNUM": {"1": "Main", ...}}` (labels).

## Performance

`python scripts/bench.py [--tiers S,M,L --steps 24 --md docs/PERFORMANCE.md]` times every endpoint on synthetic fields.
Warm times in ms on the reference container (one CPU core in use); all tiers in `docs/PERFORMANCE.md`:

| Call | S: 68 k cells | M: 0.88 M cells, 119 wells | L: 2.2 M cells, 399 wells |
|------|---:|---:|---:|
| Map, all layers aggregated, one step | 1.8 | 16.3 | 41.0 |
| Map, one layer, one step | 0.4 | 1.3 | 2.5 |
| Cross section values, one step | 0.3 | 0.5 | 0.7 |
| 3D values, one step | 1.3 | 6.8 | 12.1 (1.1 MB) |
| 3D shell (geometry, once per box) | 7.6 | 47.8 (4.2 MB) | 92.7 (8.2 MB) |
| Well misfit (all wells × 5 rates) | 2.7 | 14.3 | 35.6 |
| CRM fit (once per run, cold) | 144 | 505 | 1426 |

The 3D view renders 108 k faces in about 25 ms on the CPU (M tier).

## Development

```sh
pip install -e ".[eclipse,dev]"
pytest                                       # engine + API (the Reek test runs once the sample is cached)
python scripts/fetch_reek.py                 # Equinor's Reek test case (real Eclipse output) -> sample cache
cd frontend && npm ci && npm run check && npm run build    # -> simatlas/web/index.html (committed)
node tests/e2e/smoke.mjs [--sample synthetic-m]            # every view through the real bundle + stdio bridge; checks no port
node tests/e2e/shot.mjs --sample synthetic --view section --out shot.png
```

Restart notes for contributors: `docs/HANDOFF.md`.
