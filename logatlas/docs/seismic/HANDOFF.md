# Seismic forward modelling - where the work stands

Working note for whoever (person or agent) continues this. Built on branch `claude/great-darwin-lg3mx7`;
since 2026-12-18 it is on `main`, inside LogAtlas's folder: paths here are relative to `logatlas/`
(the engine is `logatlas/logatlas/seismic`, imported as `logatlas.seismic`).
Read this, then (from `logatlas/`) `git log --oneline -- docs/seismic logatlas/seismic tests/test_seismic_*`.

## What the user asked for (2026-12-10, their words)

"I want to look into seismic modeling. The starting point will be a simulation model, probably
converted to a more easily injested format like 4d array or similar. I will also have a rock physocs
model to convert to acoustic properties. What i want you to implement is the workflow of sesimic
modeling from acoustic grid properties to seismic traces. Performance is key, as i want yo run this
quickly with multiple realizations. But even more important is accuracy and theoretical soundness,
so make sure of correct implementation. I want to look into different ways of modeling, maybe 1d and
psf as options? Do it properly with one parallel agent at the time and careful when running out of
session limits that we dont loose anythin."
Then: "I also want you to have full web access for proper research" (the cloud environment's network
was set to unrestricted).

Rules that follow: ONE subagent at a time; commit and
push at every stable point; keep this file current.

## Documents

* `docs/seismic/research.md` - literature and open-source review (equations, conventions, sources).
* `docs/seismic/design.md` - the design the implementation follows; section 12 records deviations.
* `docs/seismic/methods.md` - what the engine computes, measured accuracies (each a named test),
  performance (what / how / why / result), limits.
* `docs/seismic/README.md` - quick start for users (inputs, methods, outputs, the Drogon demo).
* `docs/seismic/performance.md` - performance and settings: seconds per realisation-step, memory,
  threads / processes, chunk, precision, psf passes, and a recipe to rescale on another machine.
* `docs/seismic/bench/` - raw benchmark JSON (`scripts/bench_seismic.py`, `scripts/seismic_demo_4d.py`).

## Plan and state

| # | Step | Who | State |
|---|------|-----|-------|
| 1 | Research (`research.md`) | subagent | done (commit 48a2556) |
| 2 | Design (`design.md`) reconciled with the research | lead session | done (draft 2) |
| 3 | Core: wavelets, reflectivity, geometry -> times, method 1d, angle stacks, batch, 4D outputs, tests, methods note | subagent | done (commits f35b119, ffc9729, 1a5dc13, 1e4853c) |
| 4 | Method psf (vertical-time resolution function), depth output, tests, figures | subagent | done (see "Step 4 state") |
| 5 | Adapters (xtgeo / zcorn, lattice resampling), SEG-Y / npz, quick-start, a 4D demo on a sample grid, speed-ups, large benchmarks | subagent | done (commits a7e1dfa, e890478, a2abe9d, b9f4f50, 7ea957a, 02cd3db, 94c6034 and the step-5 close; see "Step 5 state") |
| 6 | Independent theory review, then fixes | reviewer subagent | done (commits 896b2ef ... ecd933a and the closing push; see "Step 6 state", methods.md 15) |

Assumptions not confirmed by the user: engine in this repo as `logatlas/seismic/`, usable from
Python with numpy arrays, no UI; input arrays `(..., ni, nj, nk)` with batch dims in front.

Environment notes: the research agent installed bruges 0.5.4, pylops 2.9.0 and `setuptools<80` into
`.venv` for cross-checks (dev only, not dependencies; tests must skip when they are missing).

## State after step 3 (core)

Package `logatlas/seismic/`: `wavelets.py` (tables, Ricker / Ormsby / sampled, Hilbert pairs,
exact table spectrum), `reflection.py` (exact Zoeppritz + linear forms, `interface_reflectivity`),
`geometry.py` (`TraceGeometry`), `earth.py` (`Earth`, `Layers`, time-depth helpers), `conv1d.py`
(numpy reference of method 1d), `_numba.py` (kernels `zoe_stack`, `conv_uniform`, `conv_at`),
`synth.py` (`synthesize`, `angle_plan`, `element_order`, `reflectivity` QC). Tests: 5 files
`tests/test_seismic_*.py` (68 with Numba; with `LOGATLAS_NUMBA=0` two Numba comparisons skip).
Kernel hook: `_ON_DEMAND = {"seismic": "logatlas.seismic._numba"}` in `logatlas/kernels/__init__.py`
(built by `require("seismic")` only). Deviations: design.md 12 (14 items). segyio not used, no extra
added to pyproject.

Before every commit touching code: `.venv/bin/python -m pytest tests/test_seismic_*.py
tests/test_kernels.py -q` and again with `LOGATLAS_NUMBA=0` (pyproject already adds `-q`, so a
second `-q` hides the summary line: drop it, or look for F / E in the progress dots). The full benchmark takes ~15 minutes.

### For step 4 (method psf)

* Building blocks (documented in methods.md 14): `Earth.layers(index, traces)` -> `Layers` with
  `t (n, nk+1)` exact interface times, `z`, media `vp, vs, rho (n, nk+2)` = [above, cells, below]
  (interface k between columns k and k+1), `v_above`, `valid`. `reflection.interface_reflectivity(
  vp, vs, rho, theta_rad, weights, method, average, kernel)` -> `(Rr (n, nq_out, nk+1), Ri or None,
  n_post)`, stack weights already folded in (`average=True`: summed over sub-angles, nq_out = 1).
  `synth.angle_plan(stacks, angles, n_q, angle_stretch)` -> per stack `theta` (rad), `weights`,
  `cq = cos(theta)`, `average`. `synth.element_order(earth)` -> (index, previous step, base).
* R is in Aki & Richards' convention: the spike-train DTFT of design 7.3 step 1 in numpy's
  convention uses `conj(R) = Rr - i Ri`. `Wavelet.spectrum(f)` is the exact spectrum of the table
  function the 1d path reads (time zero = the reflector), so psf and 1d use the same wavelet; the
  stretched spectrum is `W(f / c) / c`.
* `synthesize` processes an element in trace chunks (`chunk`, default 16384) - psf needs the whole
  lattice of an element per frequency (lateral FFT), so its loop differs; reuse the window,
  report, base caching, time-reference, timeshift, skip-unchanged (careful: a lateral filter makes
  a trace depend on its neighbours, so the per-trace skip is not exact for psf) and streaming code.
  `method="psf"` currently raises right after argument checking.
* Limiting case 7.4 "laterally invariant = 1d with stretch": compare with `angle_stretch=True` and
  the same window; 1d accuracy is the table's (6.7e-7 of the peak inside the support, 1e-5 at the
  cut), so a tolerance of 1e-6 relative may need the cut taken into account (see `bound()` in
  `tests/test_seismic_conv1d.py`).
* Test 12 (design 10) is yours; depth output for psf (design 8: cubic interpolation from an
  oversampled time grid, error < 1e-4 of the peak) is yours too - 1d evaluates `t(z)` directly.
* New Numba kernels go into `logatlas/seismic/_numba.py` `build()` (same on-demand entry); keep
  them bit-identical to the numpy path or document the tolerance.

### Step 4 state (method psf) - updated at every push

* Piece 1 (8abfc29): `logatlas/seismic/psf.py` (Illumination, Spectrum, Lattice, numpy reference,
  run loop), Numba kernels `psf_dtft`, `psf_filter` in `_numba.py`, dispatch in `synth.py` (1d loop moved
  to `_run_1d`), `tests/test_seismic_psf.py` core tests.
* Piece 2: tests for the point scatterer (spectrum in cone and band, symmetry), azimuthal max dip,
  azimuth convention, 4D / depth vs 1d, whole-element skip, single precision, lattice warning (20 tests).
  Next: figures (`scripts/seismic_figures.py`), benchmark psf cases, methods.md PSF section, design.md 12
  deviations (pad cross-fade, 3-wavelength pad, automatic time pad, f_J from phi = 0, alias warning at
  1e-3, time grid from the window only, tolerance includes the table cut).
* Piece 3: period T = window + (hi_e - lo_e) (was counting the wavelet margins twice): 1e5 traces x
  150 layers x 3 stacks 5.6 s per element (n_freq 99), peak RSS 2.8 GB. Figures next.
* Piece 4: `scripts/seismic_figures.py` -> `docs/seismic/img/psf_sections.png`, `psf_vs_1d.png`,
  `psf_4d.png` (5 s). Next: psf cases in `scripts/bench_seismic.py`, methods.md PSF section, design.md 12.
* Piece 5: `bench_seismic.py --method psf` (each case in its own process, peak RSS during synthesize);
  fix: a view of the spectra kept the previous pass's spectra alive (peak was 2x the spectra: 12.1 GB
  at 1e6 traces x 50 layers). Next: rerun of the benchmark, methods.md 7a, design.md 12 items 15-27.
* Piece 6: methods.md 7a (psf equations, normalisation, dip correction, discretisation, accuracy,
  figures) and design.md 12 items 15-27 drafted. Benchmark rerun after the fix: 1e6 x 50 double 42 s,
  peak 7.7 GB (container restarted during the single-precision case). Next: rerun benchmark to JSON,
  methods.md 11-13 rows (tests, performance, limits).
* Piece 7 (step 4 done): benchmark `docs/seismic/bench/bench_psf_2026-12-10.json` (writes after every
  case), methods.md 11 (psf test rows), 12.1 (psf performance), 13 (psf limits), 14 (usage);
  design.md 12 items 15-28. 20 psf tests (17 functions); suite 115 passed with Numba, 87 + 28 skipped without.

### Open for step 5 (performance and adapters)

* At 1e5 traces x 150 layers, per element (with stretch): synthesis 3.4 s, layer stacks 1.25 s
  (numpy), reflectivity 0.8 s, automatic-window pre-pass 0.6 s. A compiled layer builder and a
  times-only pre-pass would save up to half the run without stretch.
* psf (methods.md 12.1): 1.4x method 1d at 1e5 x 150; DTFT is the largest item. At 1e6 traces the
  spectra of all sub-angle sets (13.7 GB) exceed `memory_gb` (default 4), so each stack is a pass that
  recomputes layers, reflectivity and exponentials (DTFT 45 % of 64 s): sharing the exponentials
  across passes, or a pass per sub-angle with an accumulator, are the next gains. Peak 7.7 GB at
  1e6 x 50 (double), 5.3 GB single; 1e6 x 150 estimated 10.7 / 8.3 GB (not run).
* psf needs a regular lattice (`dx`, `dy`): `TraceGeometry.from_zcorn` lattices are taken as regular
  with the median spacing (reported). Real corner-point grids (rotated, irregular, faulted) need a
  resampling onto a regular lattice before psf; refine laterally where the warning says (a 25 m grid
  at 30 Hz, 45 + 5 deg aliases steep dips above 38 Hz; 8 m carries the whole band).
* psf lattice edges continue flat into the pad: keep a few hundred metres of grid around the area
  to be interpreted (diffractions of the lattice ends, methods.md 7a.2).
* Benchmarks not yet run: 300 layers, 1e6 x 150, 1 core.

### Step 5 state - updated at every push

* Piece 1: `gridmap.py` (vertical lines through a corner-point grid: exact crossings with every interface of
  every column met, inclined pillars and faults; segment -> grid cell map), `Lattice` (regular rotated
  lattice, `covering`, `from_segy`, `refined`), `TraceGeometry.from_zcorn(lattice=, pillars=auto|exact|vertical)`,
  `from_xtgeo`; `Earth` gathers per segment through `geom.cell`, thin missing cells need no fill, outside
  traces counted. Tests `tests/test_seismic_cornerpoint.py` (10). Drogon: pillars move up to 322 m (median
  32 m) over the grid's depth range -> 'exact' is the default there. 
* Piece 2: `output.py`: `Synthetic.to_npz` / `load_npz` (everything incl. report and lattice), `to_segy`
  (one file per element and stack, inline / crossline / cdp x y from the Lattice, delay rounding warned, depth
  interval in mm), `Synthetic.lattice`; extra `seismic = ["segyio"]` in pyproject; tests
  `tests/test_seismic_output.py` (3).
* Piece 3: `docs/seismic/README.md` quick start (snippets run on a synthetic grid); `Lattice.covering` takes a
  grid file; psf report adds `dx_needed_for_warning_level_m` (no aliasing above 1e-3). Next: Drogon 4D demo
  `scripts/seismic_demo_4d.py` -> `img/demo4d_sections.png`, `img/demo4d_maps.png` (README links them).
* Piece 4: Drogon 4D demo `scripts/seismic_demo_4d.py` (12.5 m lattice, 485070 traces x 4 steps, 1d + psf,
  `--check-pillars`): 233 s before speed-ups (geometry 47, 1d 52, psf 124 s; 11.3 GB). 'vertical' pillars vs
  exact: 0.69 of the data RMS -> unusable on Drogon. Fault gap lines (0.15 %) are empty traces (documented).
  methods.md 3.1a, design.md 12 items 29-35.
* Piece 5 (speed-ups, `tests/test_seismic_speed.py`, 19 tests, all bit-identical to the replaced code):
  compiled `layers_build` (Earth.layers; numpy kept as `_layers_numpy`), `shift_build` (time-shift volume),
  `line_sort` (vertical-line crossing order), Zoeppritz terms hoisted, psf inverse block copy, vertical
  lines on threads; `NUMBA_NUM_THREADS` also sets FFT workers. Demo: 233 -> 108 s (1d 52 -> 13 s, geometry
  47 -> 17 s, psf 124 -> 73 s), outputs identical. design.md items 36-37 (what was not done and why). Next: large benchmarks
  `scripts/bench_seismic.py --suite step5` (bench_step5_<date>.json, `--resume`), then performance.md.
* Piece 6 (step 5 done): large benchmarks `bench_step5_2026-12-11.json` (24 cases, one run of 27 min, commit 94c6034)
  and its repeat `bench_step5_2026-12-10.json` (17 cases, 1.0-1.6x slower on another VM instance);
  `docs/seismic/performance.md` (settings rules with the numbers behind them, recipe to rescale on the
  user's VDI), figure `img/perf_step5.png` (`scripts/seismic_perf_figure.py`). Headline, 4 cores: 1d
  1e6 x 150 33 s per realisation-step (4.1e7 placements/s), psf 42-76 s (1 pass single / 3 passes
  double); Drogon 10 x 4: 1d 98-108 s, psf 598 s; threads 3.6x (1d) / 2.7-3.1x (psf) on 4 cores,
  4 one-thread processes 3.9x / 4.2x at 4x memory. `bench_seismic.py`: `allcores` cases for a new
  machine (`--only`), peak memory also on Windows / macOS. Test `test_psf_passes_do_not_change_the_result`
  (3 passes = 1 pass, bit for bit). Suite: 148 passed with Numba; 105 passed + 43 skipped with
  `LOGATLAS_NUMBA=0`. Recipe run here: `bench_step5_2026-12-11_only.json` (53 s).

### For step 6 (independent theory review)

Start from methods.md (equations, measured accuracies, section 13 limits) and design.md 12 (37
deviations). Look hardest at: the psf dip correction and the Hilbert-tail period when interfaces are
post-critical (methods 7a; the Drogon model is post-critical at 25 deg); vertical lines through
inclined pillars and the empty fault-gap traces (methods 3.1a, 0.15 % of the Drogon lattice); the
thin-cell merge and the fill modes in the layer build (methods 3.2); the time-shift volume and the
per-trace skip (1d exact, psf whole element only). The compiled kernels are bit-identical to the numpy
references (`tests/test_seismic_speed.py`), so the theory can be checked on the numpy code.

## Lead-session checks after step 4 (2026-12-10)

* Independent spot check of method 1d through the public API (3 layers, 2 steps, 0 and 30 deg,
  exact Zoeppritz from bruges, analytic Ricker with stretch): max error 1.4e-6 at peak 0.17; 4D
  time shift equal to the analytic value to 2.5e-11 s.
* PSF cross-implementation check: lateral FWHM / first zero / side lobe of the point-scatterer image
  (30 Hz Ricker, 3000 m/s, dip correction off) 42.9 / 48.5 m / -1.6 %, 30.6 / 33.7 m / -2.3 %,
  24.8 / 26.3 m / -2.9 % for max dip 30 / 45 / 60 deg, against the research agent's separate
  depth-domain code (research 3.6: 44 / 50 / -1.6, 31 / 38 / -2.1, 19 / 31 / -3.1, quantised to
  6.25 m): consistent within that quantisation. With the dip correction on, steep-dip content is
  boosted (FWHM 42.1 / 29.5 / 23.3 m, side lobes -2.2 / -3.5 / -5.6 %), as intended.
* Justification of the dip correction beyond planar reflectors (for the methods note at review):
  the Born image at scattering wavenumber K is proportional to the derivative of the (elastic)
  impedance along K; vertical differencing gives K_z = |K| cos(phi_K) times that, so dividing by
  cos(phi_K) is right for any linearised medium, not only for planar interfaces.

## Lead-session checks after step 5 (2026-12-11)

* The step-5 subagent stopped once at the usage limit (2026-12-10 12:46 UTC) with work uncommitted; the
  lead session committed it as 94c6034 and resumed the same subagent, which closed the step (47f65bc).
* Tests re-run by the lead session: 148 passed with Numba (71 s); 105 passed + 43 skipped with `LOGATLAS_NUMBA=0` (24 s).
* SEG-Y round trip (rotated lattice, azimuth 30 deg, left-handed, inline step 2, dx 12.5 / dy 25 m, two
  stacks), read back with segyio: samples identical, inline / crossline numbering right, CDP x / y within
  the centimetre rounding of the header (5 mm), delay and interval right; `Lattice.from_segy` recovers the
  lattice (azimuth to 0.0007 deg, spacing to 3e-4 m).
* Vertical lines through inclined pillars, analytic case (parallel pillars leaning 0.3 / 0.15 m per m,
  planar tilted horizons 40 m apart, 100 m columns; cells are then parallelepipeds and the true cell of
  any point is known): every crossing depth on its horizon plane to 7e-13 m. But a column switch inside
  a layer (the line leaving a column through a side face) is placed at the next horizon crossing, not at
  the side face: 4.0 % of the line length is assigned to the neighbouring column's cell of the same layer.
  methods 3.1a says so ("placed to within one segment"), the README says inclined pillars are "followed
  exactly". For the reviewer: decide between exact side-face crossings and a documented approximation with
  its measured error (and correct the README either way). Check script: `scripts/seismic_check_pillars.py`.
* Figures looked at: `img/demo4d_sections.png`, `img/demo4d_maps.png`, `img/perf_step5.png`. Two things
  for the reviewer from the demo: 55773 post-critical interface pairs in a 5-25 deg stack (the
  illustrative rock physics gives a very strong contrast somewhere: plausible or a unit / frame error?),
  and stripes along the grid rows in the "time shift below reservoir" map (layer-thickness pattern of the
  grid, or an artefact of the vertical-line segmentation or the time-shift volume?).

## Step 6 state (independent theory review) - updated at every push

**Done.** The full record is methods.md 15 "Review" (every item, how it was checked, the verdict, the open
questions); design.md 38-39 are the two deviations. Baseline at e20f548: 148 passed with Numba, 105 passed
+ 43 skipped with `LOGATLAS_NUMBA=0`; final: **154 passed with Numba, 111 passed + 43 skipped without**.
Scratch checks independent of the engine were kept outside the repo; their results are in methods.md 15.

Commits: 896b2ef (this section started), 0f1ed5e (stack quadrature near a critical angle), 49f1ed4
(vertical-line side surfaces), 1b5239d (psf dip-correction justification, aliasing note, docs), cf2f6a5 /
a906c6e / ac8aa43 (near-critical integration cheaper: 0.75-width window, 12 / 8 nodes, real arithmetic below
critical, chunks of pairs), f92a1fd (lead: snapshot after a usage-limit stop; its demo record and figures
were the ac8aa43 run, checked), 5c7f0dd (near-critical pairs once per distinct media pair, flagged inside
`zoe_stack`), ecd933a (freed vertical-line work memory given back; gridmap docstring), and the closing push
(benchmark and demo records, performance / README / methods / design numbers, this section).

* **Item 1, reflectivity - one defect fixed.** Exact Zoeppritz, branch, `conj(R)` and the Hilbert part are
  right (own 4x4 solve 3.8e-15; end to end 6e-6 of the peak); A&R / Shuey = bruges to 8e-17. Defect: a stack
  whose range contains or nearly reaches a critical angle was integrated by Gauss-Legendre up to 23 % off (R
  has a square-root branch point). Now product integration for pairs with a critical angle within 0.75
  range widths (design.md 38; `test_stack_across_a_critical_angle`, the window test, the chunk and
  once-per-pair tests).
* **Item 2, wavelets and stretch - correct** (table error = the documented bound; stretch convention).
* **Item 3, time-depth and 4D - correct** (public-API TWT spot check; time shift, skip, fill read against
  the equations). Note: `fill="copy"` may copy from a valid cell thinner than `h_min`.
* **Item 4, psf - correct**; the Born justification of the `1 / cos phi` dip correction written into 7a,
  the aliasing of model dips steeper than the aperture into 7a.2.
* **Item 5, real grids - one defect fixed.** Column switches inside a layer were placed at the next
  interface crossing (0.5-1.0 % of line length in a wrong cell; 4.0 % in the lead's grid) and fault-gap
  lines were empty. Now exact side-surface cuts (design.md 39; 0 wrong on six analytic grids,
  `scripts/seismic_check_pillars.py` 0.0000 from 0.0404); Drogon base stack changes 3.0 % RMS, 568 gap
  traces get their reflection, trilinear-hexahedron mismatch 0.41 % -> 0.045 % (the side-surface convention).
* **Item 6, the demo - answered.** Post-critical pairs: soft oil upper-shoreface sand (Krief-type exponent
  4.5) on calcite stringers, critical 20.9-22.7 deg. The time-shift stripes are the grid's net-sand pattern
  (per-column sum from the cells alone shows them).
* **Item 7, docs against code - corrected** (README "followed exactly", psf cost ratio, 3.1a / 13, the
  gridmap docstring, geometry timings, demo and benchmark numbers).

Cost and memory of the fixes (`bench/bench_step6_2026-12-11.json` at ecd933a; performance.md "After the
step-6 review"): Drogon 1d 10 x 4 112 s (step-5 run 108 s; reflectivity 20 -> 38 s, the comparable part, the
VM ran ~1.3x faster on unchanged parts that day), psf 543 s (598 s), peaks 5.2 / 10.2 GB (5.9 / 10.9);
geometry +17 % (same machine and day). Before the once-per-pair integration: 1d 191 s, psf 657 s
(`bench_step6_2026-12-11_first.json`). Demo (`bench/demo4d_2026-12-11.json`): 88 s, 11.4 GB, no warnings,
94 segments, 3723 outside traces; figures unchanged since f92a1fd (same bits). Without the memory release
(5c7f0dd) the demo peaked 13.3 GB and one run was killed for lack of memory in its psf stage.

Open questions (methods.md 15): `n_q = 5` default for stacks reaching a critical angle (4e-4 vs 2e-6 of the
peak with the stretch); the demo's Krief exponent 4.5; the side-surface convention vs exact hexahedral
faces; `fill="copy"` from thin cells, per-trace half-spaces, interior -1 stretches taking the fill rule; a
compiled near-critical path (not needed for the measured models).

## Lead-session checks after step 6 (2026-12-11)

* The reviewer stopped once at the usage limit with the demo re-run uncommitted; the lead session
  committed it as f92a1fd and resumed the same subagent, which closed the step (0866feb).
* Tests re-run by the lead session at 0866feb: 154 passed with Numba (60 s); 111 passed + 43 skipped with
  `LOGATLAS_NUMBA=0` (36 s).
* Stack across a critical angle, brute force through the public API (half-spaces 2000 / 3500 m/s, critical
  34.8 deg, stack 30-45 deg, 30 Hz Ricker): the stack trace against the trapezoid mean of 4001 single-angle
  traces is 3.1e-6 of the peak without the stretch; with the stretch 3.7e-4 (`n_q = 3`) and 3.3e-6
  (`n_q = 5`), as the reviewer reported.
* `scripts/seismic_check_pillars.py`: 0.0000 of the line length in a wrong cell (was 0.0404).
* `img/demo4d_maps.png` after the fixes: the isolated dark specks in the RMS-difference maps (around 7 km
  east, 5 km north, outside the flood) are gone; the RMS colour range dropped from 0.030 to 0.022.

## Next (waiting for the user)

The engine is complete for steps 1-6. Open questions for the user are the reviewer's list above
(`n_q = 5` default near critical angles; the demo's soft-sand frame; side-surface convention; fill details).
Natural next steps when the user returns: run it on their own 4D arrays and rock-physics model; run the
new-machine benchmark recipe on their VDI (performance.md).
