# Performance and settings

For whoever sets up a run (a person or an agent): which method, precision, chunk, threads, memory
and lateral spacing for a given machine and grid. Every rule has a measured number behind it; the
raw records are committed in [bench/](bench/).

![Thread scaling and the Drogon 10 x 4 run](img/perf_step5.png)

## What was measured, how

| Record | What | Command |
|---|---|---|
| [bench_step5_2026-12-10.json](bench/bench_step5_2026-12-10.json) | 1e6 traces x 150 / 300 layers (1d), 1e6 x 150 (psf, double / single, 3 passes / 1 pass), 1 / 2 / 4 threads, 4 one-thread processes at once, chunk 2048 / 16384 / 65536, psf 1 vs 3 passes, Drogon 10 realisations x 4 steps | `.venv/bin/python scripts/bench_seismic.py --suite step5` (later cases added with `--resume`) |
| [demo4d_2026-12-10.json](bench/demo4d_2026-12-10.json) | Drogon demo: geometry, 1d and psf, 4 steps | `.venv/bin/python scripts/seismic_demo_4d.py --check-pillars` |
| [bench_2026-12-10.json](bench/bench_2026-12-10.json), [bench_psf_2026-12-10.json](bench/bench_psf_2026-12-10.json) | steps 3 and 4, before the step-5 speed-ups (methods.md 12) | `scripts/bench_seismic.py`, `--method psf` |

Machine: cloud VM, 4 cores (Intel Xeon 2.3 GHz, one thread per core), 15.7 GB, Linux; Python 3.13.18,
numpy 2.5.5, scipy 1.18.1, numba 0.68.1 (OpenMP threading layer); commit 7ea957a. Every case runs in its
own process; `peak_rss_gb` is that process's high-water mark during `synthesize` (model, output and
Python included). Models: random layers over a 300 m interval at 2000 m, 3 stacks (5-15, 15-25,
25-35 deg) of 3 sub-angles with the stretch, Ricker 30 Hz, dt 4 ms, automatic window, float32 output;
vp / vs / rho float32 in the 1e6 cases (as a simulator export); psf max dip 45 + 5 deg. Drogon: the
demo's grid, waterflood and illustrative rock physics on the 12.5 m lattice (485070 traces, 92
segments), one stack 5-25 deg, time shifts on, 10 realisations (porosity x 0.95 ... 1.05) x 4 steps
streamed through `batch_callback`. Shared VM: the same case varies by about 10 % within a run (psf
1e5 x 150: 6.0 and 6.5 s) and more between machines.

**Why**: the user runs many realisations x steps on a Windows VDI whose cores and memory are not
known here; these numbers turn "cores, GB, traces, layers" into a run time and a setting.

## Seconds per realisation-step, 4 cores

| Model | 1d | psf | Peak memory |
|---|---|---|---|
| 1e5 traces x 150 layers, 3 stacks | 4.3 | 6.0 (1 pass) | 1.3 / 2.6 GB |
| 1e6 x 150, 3 stacks | 45 | 110 double, 102 single (3 passes); ONEPASS_S single, 1 pass | 4.4 / 8.8 / 6.5 / ONEPASS_GB GB |
| 1e6 x 300, 3 stacks | 85 | - | 7.3 GB |
| Drogon, 485070 traces x 92 segments, 1 stack, time shifts | 3.0; 2.0 with the skip when only Sw changes | DROGON_PSF_S | 5.9 / DROGON_PSF_GB GB |
| Drogon geometry (vertical lines, once per grid) | 17-19 s | | |

1d scales with traces x (non-zero) interfaces x stacks x sub-angles: 4.1e7 placements per second on 4
cores at 1e6 x 150 and at 1e6 x 300 (85 / 45 = 1.9 for twice the layers; 1e5 -> 1e6 traces: 10.5x).
psf adds per element a DTFT (traces x interfaces x frequencies), lateral FFTs (frequencies x padded
lattice) and an inverse FFT per trace.

**Budget rule.** Run time = seconds per realisation-step (table; scale 1d by traces x layers, psf by
traces x frequencies) x realisations x steps, plus the geometry once per grid (it does not depend on
the properties: build one `TraceGeometry` and reuse it, or put the realisations in the batch dims of
one `Earth`). Drogon 10 x 4 in 1d: 119 s plus 19 s geometry, 12 s per realisation of 4 steps.

## Method: 1d or psf

| Case | psf / 1d time |
|---|---|
| 1e5 x 150, 3 stacks, one pass | 1.4 |
| 1e6 x 150, 3 stacks, 3 passes | 2.4 |
| Drogon demo, 1 stack, post-critical far angle | 5.8 (73 s / 13 s for 4 steps) |

The psf cost grows with the number of frequencies, i.e. the period: the model's time span plus the
wavelet, and the Hilbert tails (+-0.43 s for the 30 Hz Ricker) when any interface can be post-critical
at the largest stack angle (`report["psf"]["hilbert_support_in_period"]`). In the Drogon demo soft
high-porosity sands against calcite stringers are post-critical at 25 deg: period 1.85 s, 216
frequencies, against 99 for the benchmark model. Choose by physics (README section 5), then budget
with these ratios.

## Precision

* Output: `dtype="float32"` (default) - the cube is 4 bytes per sample.
* psf `Illumination(precision="single")`: spectra and FFTs in complex64; differs from double by
  1.1e-7 of the peak (test). At 1e6 x 150: 102 s vs 110 s and 6.5 vs 8.8 GB (-26 %). **Rule**: single
  when memory is the limit (it is the cheapest 25 % of memory), double otherwise; never for accuracy
  reasons.
* Your vp / vs / rho may be float32: the engine converts per chunk to float64; the model then takes
  half the memory (1e6 x 300: 7.3 GB peak with float32 properties).

## Memory

Peak ~ model + output + work, measured within 5-15 % of this estimate (`estimate_gb` in the bench):

* model: vp, vs, rho (your dtype) for every batch element you pass + the interface depths in float64
  (traces x (layers + 1) x 8 B);
* output: elements x stacks x traces x samples x 4 B, unless streamed with `batch_callback` (then one
  element);
* 1d work: ~0.3 GB at 150 layers (chunk 16384);
* psf work: the spectra of one pass, sets x frequencies x traces x 16 B (8 B single), sets = 3
  sub-angles x stacks in the pass, plus ~0.6 GB of frequency blocks. The report gives
  `spectra_bytes_per_pass` and `memory_gb_for_one_pass`.

**psf passes.** With the spectra of all stacks over `Illumination(memory_gb=4)` the stacks go one
per pass and each pass repeats the layer build and the DTFT exponentials. Measured at 1e5 x 150: one
pass 6.5 s, three passes 11.8 s (1.8x) at 2.6 vs 1.6 GB; at 1e6 x 150 single: ONEPASS_S s in one pass
(memory_gb=8, ONEPASS_GB GB) vs 102 s in three. **Rule**: set `memory_gb` to what is free after
model and output (the report's `memory_gb_for_one_pass` says what one pass needs; the report also
notes it whenever the run was split).

**Streaming.** Many realisations x steps: `batch_callback` (README section 7). The Drogon 10 x 4 run
held 5.9 GB with streaming; kept in memory its 40 cubes alone would take 9.4 GB.

## Chunk

`chunk` (traces per layer-build block, default 16384): CHUNK_TEXT

## Threads

`NUMBA_NUM_THREADS` sets the compiled kernels, the psf FFT workers and the vertical-line threads (set
it before Python starts). Speed-up over one thread, 1e5 x 150:

| Threads | 1d s / element | psf s / element |
|---|---|---|
| 1 | 11.4 | 16.9 |
| 2 | 6.9 | 12.7 |
| 4 | 4.3 (2.6x) | 6.0 (2.8x) |

Four one-thread processes at once (one realisation each): CONC_TEXT

**Rule**: THREADS_RULE

## Lateral spacing

* 1d: traces do not interact, so the spacing only has to sample the geology (faults, pinch-outs);
  time is linear in the number of traces (1e5 -> 1e6: 10.5x).
* psf: the lattice must carry the steepest illuminated dip at the wavelet's top frequency:
  `dx <= v / (4 f_max sin(max_dip + taper))`, with `f_max` where the spectrum falls to 1e-3 of its peak
  (3.2 f_peak for a Ricker): the report's `lateral_sampling.dx_needed_for_warning_level_m`, and the
  warning when it is not met. Drogon (v = 2984 m/s, 30 Hz, 30 + 5 deg): 13.7 m -> the 12.5 m lattice.
  Halving dx quadruples traces, time and memory, so take the largest dx that meets it; lower
  `max_dip` to what the real survey images rather than refining.

## Window, skip, stretch, sampling

* Fixed `window`: saves the automatic-window pre-pass, 11 % of the Drogon 1d run (13 s of 119 s) and
  2-5 % at 1e6 x 150; it also gives every run the same time axis.
* `skip_unchanged` (1d copies traces whose cells did not change along the step axis; psf only whole
  unchanged elements): Drogon, only Sw changing: 82 s instead of 116 s (49 % of the traces copied);
  with the pressure changing everywhere nothing can be copied and the check costs ~0.3 s per element
  (131 s vs 119 s). **Rule**: on when changes are local (saturation only, or pressure cut off where it
  is negligible), off when every cell changes every step.
* `angle_stretch=True` costs one synthesis per sub-angle (1e5 x 150: 6.2 vs 3.8 s, methods.md 12):
  keep it unless the wavelets come from the real angle stacks.
* dt 2 ms instead of 4 ms: 1.26x (twice the taps; methods.md 12).
* First run on a machine, or a new dtype of your arrays: the kernels compile once (a few seconds,
  then cached on disk).

## A recipe for a new machine

1. `NUMBA_NUM_THREADS` = physical cores (THREADS_RULE_SHORT).
2. Method by physics; psf: dx from the report's `dx_needed_for_warning_level_m`.
3. Estimate memory (above). If psf's `memory_gb_for_one_pass` fits next to model and output, set
   `memory_gb` to it; else `precision="single"`; else stream with `batch_callback` and pass fewer
   realisations per call.
4. Fix `window` for multi-realisation runs; `skip_unchanged` on when changes are local.
5. Time one realisation-step and multiply (budget rule). On a new machine (the user's VDI), run
   `scripts/bench_seismic.py --suite step5 --only 1d_1e5x150_threads4,psf_1e5x150_threads4` (2 minutes;
   writes `bench_step5_<date>_only.json`) and scale these tables by the ratio.
