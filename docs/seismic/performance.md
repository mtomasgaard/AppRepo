# Performance and settings

For whoever sets up a run (a person or an agent): which method, precision, chunk, threads, memory
and lateral spacing for a given machine and grid. Every rule has a measured number behind it; the
raw records are committed in [bench/](bench/).

![Cores and the Drogon 10 x 4 run](img/perf_step5.png)

**In short** (4-core VM, numbers from the 2026-12-11 run; Drogon re-measured after the step-6 review,
last section):

* 1d: ~4e7 wavelet placements per second. 1e6 traces x 150 layers x 3 stacks: 33 s per
  realisation-step; the Drogon grid (485070 traces): 2.8 s per step, 11 s per realisation of 4
  steps (2.5-2.7 s per step before the review).
* psf: 1.25-2.3x the 1d time on the benchmark model, more when post-critical angles double its
  frequencies (Drogon: 4.9x).
* Cores: one process with 4 threads is 3.6x (1d) and 2.7-3.1x (psf) faster than one thread; 4
  one-thread processes give 3.9x and 4.2x throughput at 4x the memory.
* Memory: about model + output + work (estimate below); psf all stacks in one pass is 1.4-1.8x faster
  than one pass per stack when `memory_gb` allows it.
* Shared VMs vary: the same code on another instance of the same VM type ran 1.0-1.6x slower. Compare
  within one run and re-measure on the target machine (last section, ~1 minute).

## What was measured, how

| Record | What | Command |
|---|---|---|
| [bench_step5_2026-12-11.json](bench/bench_step5_2026-12-11.json) | **The main record, all 24 cases in one run**: 1e6 traces x 150 / 300 layers (1d); 1e6 x 150 psf double / single (3 passes) and single in 1 pass; 1e5 x 150 with 1 / 2 / 4 threads, 4 one-thread processes at once, chunk 2048 / 16384 / 65536, psf 1 vs 3 passes; Drogon 10 realisations x 4 steps (1d with and without the skip, pressure + saturation or saturation only; psf) | `.venv/bin/python scripts/bench_seismic.py --suite step5 --resume` (2026-12-11, commit 94c6034; 27 minutes) |
| [bench_step5_2026-12-10.json](bench/bench_step5_2026-12-10.json) | First run of 17 of these cases, another instance of the same VM type: the repeat (variance) | `.venv/bin/python scripts/bench_seismic.py --suite step5` (2026-12-10, commit 7ea957a) |
| [bench_step5_2026-12-11_only.json](bench/bench_step5_2026-12-11_only.json) | The new-machine recipe (last section) run here: 1 thread and all cores, 1d and psf, 1e5 x 150 | `--suite step5 --only 1d_1e5x150_threads1,psf_1e5x150_threads1,1d_1e5x150_allcores,psf_1e5x150_allcores` |
| [bench_step6_2026-12-11.json](bench/bench_step6_2026-12-11.json) | After the step-6 review (commit ecd933a): 1d 1e6 x 150, 1d and psf 1e5 x 150 (4 threads), Drogon 10 x 4 1d (pressure + saturation, saturation only) and psf, all with the skip | `.venv/bin/python scripts/bench_seismic.py --suite step5 --only 1d_1e6x150,1d_1e5x150_threads4,psf_1e5x150_threads4,drogon_1d_10x4_pressure_skip1,drogon_1d_10x4_saturation_only_skip1,drogon_psf_10x4_pressure_skip1 --out docs/seismic/bench/bench_step6_2026-12-11.json` |
| [bench_step6_2026-12-11_first.json](bench/bench_step6_2026-12-11_first.json) | The same cases at commit f92a1fd, before the near-critical pairs were integrated once per distinct pair (the cost that change removed) | the same |
| [demo4d_2026-12-11.json](bench/demo4d_2026-12-11.json) | Drogon demo after the step-6 review (commit ecd933a) | `.venv/bin/python scripts/seismic_demo_4d.py --check-pillars` |
| [demo4d_2026-12-10.json](bench/demo4d_2026-12-10.json) | Drogon demo: geometry, 1d and psf, 4 steps (step 5) | `.venv/bin/python scripts/seismic_demo_4d.py --check-pillars` |
| [bench_2026-12-10.json](bench/bench_2026-12-10.json), [bench_psf_2026-12-10.json](bench/bench_psf_2026-12-10.json) | steps 3 and 4, before the step-5 speed-ups (methods.md 12) | `scripts/bench_seismic.py`, `--method psf` |

The engine code is the same in both step-5 runs (94c6034 only adds a note to the psf report); the
2026-12-11 run wrote a new file because the file name carries the date, so it is complete on its own.

Machine: cloud VM, 4 cores (Intel Xeon 2.3 GHz, one thread per core), 15.7 GB, Linux; Python 3.13.18,
numpy 2.5.5, scipy 1.18.1, numba 0.68.1 (OpenMP threading layer). Every case runs in its own process;
`peak_rss_gb` is that process's high-water mark during `synthesize` (model, output and Python
included). Models: random layers over a 300 m interval at 2000 m, 3 stacks (5-15, 15-25, 25-35 deg)
of 3 sub-angles with the stretch, Ricker 30 Hz, dt 4 ms, automatic window, float32 output; vp / vs /
rho float32 in the 1e6 cases (as a simulator export); psf max dip 45 + 5 deg, 99 frequencies. Drogon:
the demo's grid, waterflood and illustrative rock physics on the 12.5 m lattice (485070 traces, 92
segments), one stack 5-25 deg, time shifts on, 10 realisations (porosity x 0.95 ... 1.05) x 4 steps
streamed through `batch_callback`, psf max dip 30 + 5 deg.

**Variance.** Within the 2026-12-11 run two records with the same psf settings (1e5 x 150, 4
threads, one pass: `psf_1e5x150_threads4`, `psf_1e5x150_passes1`) took 6.0 and 5.2 s: +-7 %. Between
the two runs:

| Case | 2026-12-10 | 2026-12-11 | ratio |
|---|---|---|---|
| 1d 1e6 x 150 | 45.3 s | 33.5 s | 1.35 |
| psf 1e6 x 150 double | 110.4 s | 75.6 s | 1.46 |
| 1d 1e5 x 150, 1 thread / 4 threads | 11.4 / 4.3 s | 10.4 / 2.9 s | 1.10 / 1.51 |
| psf 1e5 x 150, 1 thread / 4 threads | 16.9 / 6.0 s | 16.2 / 6.0 s | 1.04 / 1.01 |
| Drogon 1d, 10 x 4 | 130.8 s | 108.0 s | 1.21 |
| Drogon psf, 10 x 4 | 785 s | 598 s | 1.31 |

One thread varied by 4-12 % (also within a day: psf 14.3 vs 16.2 s), the multi-thread and large
cases by up to 1.5x, though not all of them (psf 4 threads: 1.01). The cause (other load on the host,
another host) is not visible from inside the VM. Plan with a margin of +50 % on a shared VM.

**Why**: the user runs many realisations x steps on a Windows VDI whose cores and memory are not
known here; these numbers turn "cores, GB, traces, layers" into a run time and a setting.

## Seconds per realisation-step, 4 cores

| Model | 1d | psf | Peak memory |
|---|---|---|---|
| 1e5 traces x 150 layers, 3 stacks | 2.9 | 5.2-6.0 (1 pass) | 1.3 / 2.6 GB |
| 1e6 x 150, 3 stacks | 33 | 76 double, 70 single (3 passes, `memory_gb=4`); **42** single in 1 pass (`memory_gb=8`) | 4.4 / 8.8 / 6.5 / 10.9 GB |
| 1e6 x 300, 3 stacks | 64 | - | 7.3 GB |
| Drogon, 485070 traces x 94 segments, 1 stack, time shifts (after step 6) | 2.8; 1.85 with the skip when only Sw changes | 13.6 | 5.2 / 10.2 GB |
| the same before step 6 (92 segments) | 2.5-2.7; 1.9 | 14.9 | 5.9 / 10.9 GB |
| Drogon geometry (vertical lines, once per grid) | 16-19 s (step 6; 15.5-16.6 s before its side surfaces, 18.2-18.8 s after, same machine and day) | | |

1d scales with traces x (non-zero) interfaces x stacks x sub-angles: 4.1e7 placements per second at
1e6 x 150 (1e6 x 151 x 9 / 33.5 s), 4.7e7 at 1e5 x 150; twice the layers 1.9x the time; 10x the traces
11.6x. Where the 1d time goes at 1e6 x 150: synthesis 26.0 s, reflectivity 5.9 s, layer stacks 0.8 s,
window pre-pass 0.8 s. psf adds per element a DTFT (traces x interfaces x frequencies), lateral FFTs
(frequencies x padded lattice) and an inverse FFT per trace; at 1e6 x 150 in one pass: DTFT 17.8 s,
reflectivity 8.5 s, FFTs 6.5 s, filter 3.4 s, inverse 3.0 s.

**Budget rule.** Run time = seconds per realisation-step (table; scale 1d by traces x layers, psf by
traces x frequencies) x realisations x steps, plus the geometry once per grid (it does not depend on
the properties: build one `TraceGeometry` and reuse it, or put the realisations in the batch dims of
one `Earth`). Drogon 10 x 4 in 1d: 112 s plus 17-19 s geometry, about 11 s per realisation of 4
steps; psf: 543 s, 54 s per realisation (after step 6; 98-108 s and 598 s before it, on another day of
the VM: compare within a run).

## Method: 1d or psf

| Case (same run) | psf / 1d time |
|---|---|
| 1e5 x 150, 3 stacks, one pass | 1.8-2.1 (1.4 on 2026-12-10) |
| 1e6 x 150, 3 stacks, double, 3 passes | 2.3 |
| 1e6 x 150, 3 stacks, single, 1 pass | 1.25 |
| Drogon 10 x 4, 1 stack, post-critical far angle | 4.9 (543 s / 112 s, both with the skip; 5.5 before step 6) |
| Drogon demo, same model, 4 steps | 5.0 (56 s / 11 s; 5.8 before step 6) |

The psf cost grows with the number of frequencies, i.e. the period: the model's time span plus the
wavelet, and the Hilbert tails (+-0.43 s for the 30 Hz Ricker) when any interface can be post-critical
at the largest stack angle (`report["psf"]["hilbert_support_in_period"]`). In the Drogon model soft
high-porosity sands against calcite stringers are post-critical at 25 deg: period 1.85 s, 216
frequencies, against 99 for the benchmark model; and with one stack the 1d side is cheap. Choose by
physics (README section 5), then budget with these ratios.

## Precision

* Output: `dtype="float32"` (default) - the cube is 4 bytes per sample.
* psf `Illumination(precision="single")`: spectra and FFTs in complex64; differs from double by
  1.1e-7 of the peak (test). At 1e6 x 150, 3 passes: 70 s vs 76 s (FFTs 5.9 vs 10.5 s; the DTFT, 48 s,
  is the same) and 6.5 vs 8.8 GB (-26 %). **Rule**: single when memory is the limit, for example to
  get all stacks into one pass (1e6 x 150: 6.6 GB of spectra single, 13.3 GB double); double
  otherwise; never for accuracy reasons.
* Your vp / vs / rho may be float32: the engine converts per chunk to float64; the model then takes
  half the memory (1e6 x 300: 7.3 GB peak with float32 properties).

## Memory

Peak ~ model + output + work:

* model: vp, vs, rho (your dtype) for every batch element you pass + the interface depths in float64
  (traces x (layers + 1) x 8 B);
* output: elements x stacks x traces x samples x 4 B, unless streamed with `batch_callback` (then one
  element);
* 1d work: ~ chunk x layers x 100 B, 0.25 GB at the default chunk with 150 layers;
* psf work: the spectra of one pass, sets x frequencies x traces x 16 B (8 B single), sets = 3
  sub-angles x stacks in the pass, plus ~0.6 GB of frequency blocks. The report gives
  `spectra_bytes_per_pass` and `memory_gb_for_one_pass`.

`estimate_gb` in the bench script adds these up: 6-16 % above the measured peak at 1e6 traces, 25-50 %
above at 1e5 (fixed overheads); it ignores the chunk (below).

**psf passes.** With the spectra of all stacks over `Illumination(memory_gb=4)` the stacks go one
per pass, and each pass repeats the layer build and the DTFT exponentials. One pass against three:

| Case | 1 pass | 3 passes | speed-up | memory |
|---|---|---|---|---|
| 1e5 x 150, double | 5.2 s | 7.4 s | 1.43 (1.81 on 2026-12-10) | 2.6 vs 1.6 GB |
| 1e6 x 150, single | 42.0 s | 69.8 s | 1.66 (DTFT 17.8 vs 48.0 s) | 10.9 vs 6.5 GB |

**Rule**: set `memory_gb` to what is free after model and output (the report's
`memory_gb_for_one_pass` says what one pass needs and the report notes it whenever the run was
split); if one pass does not fit in double, try single.

**Streaming.** Many realisations x steps: `batch_callback` (README section 7). The Drogon 10 x 4 run
held 5.2 GB with streaming (5.9 GB before step 6); kept in memory its 40 cubes alone would take 8.8 GB.

## Chunk

`chunk` (traces per layer-build block, default 16384), 1e5 x 150, same run:

| chunk | 1d time | 1d peak | psf time | psf peak |
|---|---|---|---|---|
| 2048 | 3.19 s | 1.10 GB | 5.38 s | 2.53 GB |
| 16384 (default) | 2.88 s | 1.34 GB | 5.2-6.0 s | 2.66 GB |
| 65536 | 2.96 s | 2.01 GB | 5.83 s | 4.18 GB |

The time differences are within the run's spread (+-7 %); memory grows with the chunk. **Rule**: keep
the default; 2048 when memory is tight (0.25 GB less in 1d at 150 layers, more with more layers);
never larger.

## Threads and processes

`NUMBA_NUM_THREADS` sets the compiled kernels, the psf FFT workers and the vertical-line threads; set
it before Python starts (Windows: `set NUMBA_NUM_THREADS=8` in cmd, `$env:NUMBA_NUM_THREADS=8` in
PowerShell). Unset, it is the logical processor count. 1e5 x 150, seconds per element (2026-12-10 in
brackets):

| | 1d | psf |
|---|---|---|
| 1 thread | 10.4 (11.4) | 16.2 (16.9) |
| 2 threads | 5.9 (6.9) | 8.7 (12.7) |
| 4 threads | 2.9 (4.3): 3.6x | 6.0 (6.0): 2.7x; 5.2 in the pass record: 3.1x |
| 4 one-thread processes, throughput | 2.63: 3.9x, 5.4 GB in all | 3.88: 4.2x, 10.6 GB in all |

The psf parts scale differently from 1 to 4 threads: DTFT 3.9x (8.2 -> 2.1 s), lateral FFTs 1.9x
(2.9 -> 1.5 s, memory-bound), filter 2.6x, inverse 1.4x. Separate processes avoid that because each
does all its parts on one core; each holds its own model, output and work.

**Rule**: one process with all physical cores by default (1d is within 10 % of the throughput of
separate processes). For psf with many realisations: if k copies of the single-process peak fit in
the RAM, run k processes with cores / k threads each on their own share of the realisations (on 4
cores: 1.35-1.55x the psf throughput of one 4-thread process). Hyperthreads (two logical processors
per core) were not measured here (this VM has one thread per core): try both on the target with the
recipe below.

## Lateral spacing

* 1d: traces do not interact, so the spacing only has to sample the geology (faults, pinch-outs);
  time is linear in the number of traces.
* psf: the lattice must carry the steepest illuminated dip at the wavelet's top frequency:
  `dx <= v / (4 f_max sin(max_dip + taper))`, with `f_max` where the spectrum falls to 1e-3 of its peak
  (3.2 f_peak for a Ricker): the report's `lateral_sampling.dx_needed_for_warning_level_m`, and the
  warning when it is not met. Drogon (v = 2984 m/s, 30 Hz, 30 + 5 deg): 13.7 m -> the 12.5 m lattice.
  Halving dx quadruples traces, time and memory, so take the largest dx that meets it; lower
  `max_dip` to what the real survey images rather than refining.

## Window, skip, stretch, sampling

* Fixed `window`: saves the automatic-window pre-pass, ~10 % of the Drogon 1d run (9.7-11.8 s of
  98-108 s) and 2-5 % at 1e6 x 150; it also gives every run the same time axis.
* `skip_unchanged` (1d copies traces whose cells did not change along the step axis; psf only whole
  unchanged elements): Drogon, only Sw changing: 75 s instead of 94 s (-21 %; 49 % of the
  traces copied; 82 vs 116 s on 2026-12-10). With the pressure changing everywhere
  nothing can be copied and the check costs ~0.25 s per element (108 s vs 98 s; 131 vs 119 s on
  2026-12-10). **Rule**: on when changes are local (saturation only, or pressure cut off where it is
  negligible), off when every cell changes every step.
* `angle_stretch=True` costs one synthesis per sub-angle (1e5 x 150: 6.2 vs 3.8 s, methods.md 12):
  keep it unless the wavelets come from the real angle stacks.
* dt 2 ms instead of 4 ms: 1.26x (twice the taps; methods.md 12).
* First run on a machine, or a new dtype of your arrays: the kernels compile once (a few seconds,
  then cached on disk).

## After the step-6 review

The review (methods.md 15) made two parts exact that cost time, and then made them cheaper:

* Stacks whose range is near a critical angle are integrated exactly (methods.md 7). Drogon has 44
  million such (trace, interface) pairs over the 40 elements of the 10 x 4 run, but only ~1 in 60 is a
  distinct media pair (a grid cell pair is seen by every lattice trace through it): each distinct pair is
  integrated once (1.8 microseconds in numpy), and the compiled kernel flags them. Drogon 1d
  reflectivity 20 -> 38 s of the 112 s run (0.45 s more per element); psf 26 -> 44 s of 543 s; the
  1e6 x 150 benchmark model: 5.8 s (5.9 s before). Before the once-per-pair integration
  (`bench_step6_2026-12-11_first.json`): Drogon 1d 191 s, psf 657 s.
* Vertical lines are cut at the column side surfaces (methods.md 3.1a): geometry +17 % (same machine
  and day), once per grid. The pass's freed work memory is given back to the system at its end (glibc
  only; the Drogon demo's psf stage peaked 1.6 GB higher without it, and a run was killed for lack of
  memory on this 15.7 GB VM).

Totals in the step-6 run: Drogon 1d 10 x 4 112 s (step-5 run 108 s), saturation only 74 s (75 s), psf
543 s (598 s), peaks 5.2 / 5.3 / 10.2 GB (5.9 / 6.0 / 10.9); demo 88 s (108 s), 11.4 GB (11.8 GB). The
VM ran this day ~1.3x faster on the unchanged parts (1e6 x 150 synthesis 19.3 vs 26.0 s), so the
reflectivity times above are the comparison to use.

## A recipe for a new machine (the user's VDI, CPU only)

1. Cores and memory: Windows Task Manager, Performance, CPU ("Cores", "Logical processors") and
   Memory; in Python `os.cpu_count()` gives the logical processors.
2. Measure (1 minute here, plus the kernel compilation the first time; nothing else running):
   `.venv\Scripts\python scripts\bench_seismic.py --suite step5 --only 1d_1e5x150_threads1,psf_1e5x150_threads1,1d_1e5x150_allcores,psf_1e5x150_allcores`
   (Linux: `.venv/bin/python scripts/bench_seismic.py ...`). It writes
   `docs/seismic/bench/bench_step5_<date>_only.json`; the `allcores` cases use `NUMBA_NUM_THREADS`
   if set, else every logical processor. For hyperthreads, run it once more with
   `NUMBA_NUM_THREADS` = physical cores and keep the faster.
3. Scale: multiply the tables above by (your `allcores` seconds / 3.0 s) for 1d and (your seconds /
   6.0 s) for psf. This machine, 4 cores: 3.06 s and 6.22 s
   ([bench_step5_2026-12-11_only.json](bench/bench_step5_2026-12-11_only.json), the recipe run;
   2.9 and 5.2-6.0 s in the main run). The one-thread cases (10.4-10.6 s and 14.3-16.2 s here) tell
   the speed of one core alone, so with more cores than 4 you see how far the scaling carries.
4. Settings: `NUMBA_NUM_THREADS` from step 2; method by physics, psf dx from the report's
   `dx_needed_for_warning_level_m`; `memory_gb` to what is free after model and output (one pass if
   it fits, else `precision="single"`, else stream with `batch_callback` and pass fewer realisations
   per call); a fixed `window` for multi-realisation runs; `skip_unchanged` on when changes are local;
   with RAM for k copies, k processes (threads section).
5. Time one realisation-step of the real model and multiply (budget rule).
