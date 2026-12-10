# Seismic forward modelling - where the work stands

Working note for whoever (person or agent) continues this on branch `claude/great-darwin-lg3mx7`.
Read this, then `git log --oneline -- docs/seismic logatlas/seismic tests/test_seismic_*`.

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
* `docs/seismic/bench/` - raw benchmark JSON (`scripts/bench_seismic.py`).

## Plan and state

| # | Step | Who | State |
|---|------|-----|-------|
| 1 | Research (`research.md`) | subagent | done (commit 48a2556) |
| 2 | Design (`design.md`) reconciled with the research | lead session | done (draft 2) |
| 3 | Core: wavelets, reflectivity, geometry -> times, method 1d, angle stacks, batch, 4D outputs, tests, methods note | subagent | done (commits f35b119, ffc9729, 1a5dc13, 1e4853c) |
| 4 | Method psf (vertical-time resolution function), depth output, tests, figures | subagent | done (see "Step 4 state") |
| 5 | Adapters (xtgeo / zcorn, lattice resampling), SEG-Y / npz, quick-start, a 4D demo on a sample grid, speed-ups, large benchmarks | subagent | running |
| 6 | Independent theory review, then fixes | reviewer subagent | not started |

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
