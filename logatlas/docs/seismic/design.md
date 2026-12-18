# Seismic forward modelling - design

Status: draft 2 (2026-12-10), reconciled with `research.md` (its section 0.2 answers the open
points of draft 1; section 11 below says what changed). The implementers follow this document; deviations are recorded
in section 12 with the reason.

## 1. Scope

From elastic properties on a reservoir-simulation grid to seismic traces:

```
Vp, Vs, rho per cell (+ batch dims: realisations, time steps)      <- the user's rock-physics model
   + layer geometry (corner-point interface depths per column)
   -> per trace: layer stack in depth -> exact two-way times of every interface
   -> reflection coefficients R_k(theta) (exact Zoeppritz or a linearised form)
   -> method "1d":  s(t) = sum_k R_k w_theta(t - t_k), evaluated exactly at the output times
      method "psf": the same reflectivity, filtered laterally and vertically by a resolution
                    function H(kx, ky, f) (simulated prestack-depth-migrated image, in vertical time)
   -> angle stacks (average over an angle range), time or depth domain, float32 cubes
```

Not in scope: rock physics (the user's), multiples, transmission loss, attenuation, noise,
offset-domain gathers with ray tracing (angle domain only), full-wave modelling.
Engine only (Python, arrays in, arrays out); no UI until the user asks.

Package: `logatlas/seismic/`, importable without the rest of the app (it imports only numpy,
scipy, and optionally numba through `logatlas.kernels`). Optional extra `seismic = ["segyio"]`
for SEG-Y output.

## 2. Conventions (fixed; every module uses them)

* Units SI: metres, seconds, m/s. Density in any unit (only ratios enter R). Angles are degrees
  in the public API, radians inside.
* Depth `z` positive downwards. Two-way vertical time `t` (s), positive downwards.
* Grid index order `(i, j, k)`: `k = 0` is the top layer. Property arrays are `(..., ni, nj, nk)`;
  any leading dims are batch dims (e.g. `(n_real, n_step)`), broadcast against each other.
* `theta` is the local P-wave incidence angle in the medium above the interface (angle-domain
  modelling, as in angle gathers after migration). Not offset.
* Polarity: an impedance increase downwards gives R > 0 and, with a zero-phase wavelet of
  positive peak, a positive peak (`polarity=+1`, the default; `-1` flips the output).
* Fourier convention numpy's: `X(f) = sum x(t) exp(-i 2 pi f t)`. A delay `t_k` multiplies by
  `exp(-i 2 pi f t_k)`.
* Complex (post-critical) Zoeppritz coefficients are computed in Aki & Richards' convention
  (time factor `exp(-i omega t)`, evanescent `cos(theta_2)` with `Im >= 0`). In numpy's
  convention a positive frequency is multiplied by `conj(R)`; in the time domain the reflected
  pulse is `Re(R) w(t) + Im(R) H[w](t)`, with `H` the standard Hilbert transform
  (`H[cos] = sin`). (Derivation in section 4.3; to be confirmed by research and by a test.)

## 3. Geometry and the layer stack

### 3.1 Traces

A `TraceGeometry` holds, for `ntr` traces (laid out as `(nx, ny)` when they form a lattice):

* `zi`: interface depths `(..., nx, ny, nk + 1)` - top of cell k is `zi[..., k]`, bottom is
  `zi[..., k + 1]`. Batch dims allowed (compaction, structural realisations).
* `cell index` of each trace `(nx, ny) -> (i, j)` (a refined lattice maps several traces to one
  column).
* `x, y` of each trace; for a lattice also `dx, dy` (m) and the azimuth of the lattice x axis
  (needed only for azimuth-dependent illumination).

Constructors:

1. `from_zcorn(coords, zcorn, refine=(1, 1))` - xtgeo layout, the one `logatlas/kernels/cells.py`
   already uses: `zcorn (ncol+1, nrow+1, nlay+1, 4)`, value index 0..3 = the cell SW, SE, NW, NE
   of the pillar; `coords (ncol+1, nrow+1, 6)` pillar top and bottom xyz. One trace per column
   at the column centre, or `refine=(rx, ry)` sub-traces per column at local positions
   `u = (a + 0.5) / rx`, `v = (b + 0.5) / ry`; each interface depth is the bilinear
   interpolation of that column's four corner depths for that interface (exact for vertical
   pillars; faults stay sharp because zcorn is discontinuous across columns). Trace x, y from the
   pillars at the grid's mean depth (inclined pillars: approximation, noted).
2. `from_cell_tops(top, bottom, dx, dy)` - the "already converted to arrays" case: cell top and
   bottom depth at the column centre, `(ni, nj, nk)`. Interface k = `top[k]`; last = `bottom[-1]`.
   A gap or overlap between `bottom[k-1]` and `top[k]` larger than `gap_tol` (default 0.01 m) is
   reported; the interface is put at `top[k]` (the gap belongs to the cell above).
3. `from_interfaces(zi, dx, dy, ...)` - direct.

Negative cell thickness (inverted corner-point cells) is clamped to 0 and counted in the report.

### 3.2 Media per trace

* Cell properties `vp, vs, rho (..., ni, nj, nk)` gathered to traces through the cell index.
* NaN / inactive cells (an optional `active` mask, and any NaN in vp / vs / rho): `fill=None`
  (default) raises with the count and the options when there are any; `fill="copy"` takes the
  nearest valid cell above in the column (else below, else the `above` half-space) and so invents
  no contrast; `fill=(vp, vs, rho)` (scalars or arrays broadcastable to the cells) a background
  medium. No silent default: the properties of inactive cells change the seismic and only the user
  knows what they are (research 2.3; seismic-forward changed its defaults in 5.0 because of
  artificial contrasts).
* Half-spaces: `above=(vp, vs, rho)` and `below=(vp, vs, rho)` - scalars or per-trace arrays.
  `None` means "the first / last cell continues" (no top / base reflection), reported.
* Zero-thickness cells (pinch-outs, `h < h_min`, default 0.01 m; seismic-forward uses 0.1 m) are removed from the stack: the
  interface above them gets R = 0 and the next interface sees the contrast between the media that
  actually touch. Test: a model with a zero-thickness cell equals the same model without it.

### 3.3 Two-way time

* Grid top: `t_top = t_datum + 2 (z_top - z_datum) / v_overburden` with `v_overburden` a scalar
  or a per-trace array (average velocity datum -> grid top), or `twt_top` given directly per
  trace. Defaults: `z_datum = 0`, `t_datum = 0`; `v_overburden` is required (no invented
  default; the docs give 2000 m/s as an example only).
* Inside: `t_{k+1} = t_k + 2 h_k / vp_k`. Below the grid: `below` vp.
* Overburden is the same for all batch elements; reservoir velocity changes therefore shift
  everything below them in time (the 4D time shift), exactly.

## 4. Reflectivity

### 4.1 Functions (vectorised, broadcast over arrays)

`rpp(vp1, vs1, rho1, vp2, vs2, rho2, theta, method)` with `method` in

* `"zoeppritz"` (default): exact P-P, explicit Aki & Richards form; complex beyond critical.
* `"aki-richards"`: A&R (1980) linearisation; `theta` = average of incidence and transmission
  angles, `p = sin(theta1) / vp1`, arithmetic means of the two media.
* `"shuey"` (3-term, Shuey 1985 as usually written: `A + B sin^2 + C (tan^2 - sin^2)` at the
  average angle, `K = beta_bar / alpha_bar`) and `"shuey2"` (2-term). Not an exact rearrangement of
  A&R (that needs `beta_bar^2 p^2` in place of `K^2 sin^2`; 5e-4 apart at 40 deg - research 0.2);
  tested to agree with A&R to second order in the contrasts.
* `"normal"`: `(Z2 - Z1) / (Z2 + Z1)` at every angle (acoustic, for comparisons).

### 4.2 Angle stacks

A stack `(theta_a, theta_b)` is the average of the angle-dependent trace over the range:
`s = 1/(theta_b - theta_a) int s_theta d theta`, computed with `n_q` Gauss-Legendre points
(default 3 per stack; the convergence is a test). When one wavelet serves all sub-angles of a stack
(`angle_stretch=False`), R is averaged first and the stack costs one convolution (exact, by
linearity); with stretch the average is over traces. `angles=[...]` gives single-angle sections.

### 4.3 Complex R in the time domain (derivation to be checked)

A&R synthesise with `exp(-i omega t)`, so their spectrum is `W_AR(omega) = conj(W_np(f))` and
`s(t) = 2 Re int_0^inf conj(R) W_np(f) exp(i 2 pi f t) df`: a positive numpy frequency is
multiplied by `conj(R)`. With `R = a + i b`: `s = a w(t) + b H[w](t)`.

## 5. Wavelets

`Wavelet` = a continuous function `w(t)` (and its Hilbert transform `H[w](t)` and spectrum
`W(f)`) given by:

* `ricker(f_peak)`, `ormsby(f1, f2, f3, f4)` (zero-phase), `from_samples(samples, dt, t0)` (any
  phase; `t0` = time of the first sample relative to the wavelet's time zero);
* modifiers: `phase(deg)` (constant phase rotation `cos(phi) w + sin(phi) H[w]`), `scale(a)`,
  `normalise("peak" | "rms" | "energy")`.

Evaluation at arbitrary times uses a table oversampled to `dt_tab` (default 0.01 ms, 4 bytes x
support / dt_tab) and linear interpolation; for sampled wavelets the table is made by band-limited
(FFT zero-padding) interpolation of the samples. The error of the table is a test (< 1e-5 of the
peak for Ricker 10-60 Hz). The support is cut where `|w| < 1e-5 max|w|` over the rest of the
tail (reported).

Angle stretch: `w_theta(t) = w(t cos(theta))` (peak preserved, spectrum
`W(f / cos(theta)) / cos(theta)`), on by default (`angle_stretch=True`): the angle-domain image of
a reflector at half-opening angle theta has vertical wavenumber `2 omega cos(theta) / v`.
Set False when the wavelets were extracted from the corresponding real angle stacks (which already
contain the stretch); `wavelet` may then be a list, one per stack.

## 6. Method "1d"

For each trace, batch element and angle:

```
s(t_n) = polarity * sum_k [ Re R_k w_theta(t_n - t_k) + Im R_k H[w_theta](t_n - t_k) ]
```

evaluated exactly at the output times `t_n = t_start + n dt` (no snapping of reflectors to
samples; the output is a sampling of the band-limited continuous trace, exact while the wavelet is
band-limited below the output Nyquist - checked, warned otherwise). Only taps inside the wavelet
support are visited. Imaginary parts are skipped when all R are real (the common case).

Output window: given `(t_start, t_end)` or automatic `[min t_top - L, max t_bottom + L]` over all
traces and batch elements, rounded to `dt`, so all batch elements share one time axis.

Time orientation: the wavelet is evaluated as `w(t_n - t_k)` (seismic-forward evaluates
`w(t_k - t_n)`, which time-reverses non-symmetric wavelets - research 4.1); a test with a causal
wavelet checks that nothing arrives before `t_k`.

4D shortcut (exact): along a time-step axis, a trace whose cells did not change from the previous
step is copied, not recomputed (unswept regions, aquifer); any velocity change makes every
interface below it move, so the test is per trace, over the whole column.

Kernel: Numba `prange` over traces (through `logatlas.kernels`, the numpy path the reference;
results identical or within 1e-12 relative, documented which); numpy path vectorised over traces,
looping over interfaces (for a fixed interface each trace writes its own row - no collisions).

## 7. Method "psf" (simulated PSDM, in vertical two-way time)

### 7.1 Why vertical time

The PSF is the image of a point scatterer. In depth, its vertical scale depends on the local
velocity; inside a heterogeneous reservoir a single depth PSF is wrong by the ratio of local to
reference velocity (+-15 % is common). In vertical two-way time the vertical axis is exact for any
layering, exactly as in the 1D method, and the reference velocity enters only the mapping of
lateral wavenumbers to dips. Depth output is made afterwards (section 8).

### 7.2 The resolution function in (kx, ky, f)

Illumination at half-opening angle theta and reflector dip phi (azimuth psi) maps wavelet frequency
`f_w` to image wavenumbers (depth): `|K| = 4 pi f_w cos(theta) / v`, `K` along the reflector
normal. In vertical time `tau = 2 z / v`: `f_tau = f_w cos(theta) cos(phi)`,
`k_h = 4 pi f_tau tan(phi) / v` (rad/m). Inverting, for an image wavenumber `(kx, ky, f_tau)`:

```
k_h = hypot(kx, ky);  tan(phi) = v k_h / (4 pi f_tau);  psi = atan2(ky, kx)
H(kx, ky, f_tau) = W(f_tau / (cos(theta) cos(phi))) / (cos(theta) cos(phi)) * A(phi, psi)
```

Normalisation (the reason for the `1 / (cos theta cos phi)`): the vertical trace through a planar
reflector of coefficient r and dip phi inside the aperture is `r w(cos(theta) cos(phi) (tau - tau_0))`
- peak r, wavelet stretched by `1 / (cos theta cos phi)`, the known angle and dip stretch. For
`phi = 0` this is the 1D result with angle stretch.

The reflectivity is the vertical contrast between vertically adjacent media (as in 1D, same R_k
and t_k). Vertical spikes of a dipping interface represent `r cos(phi)` per unit normal length; the
`1/cos(phi)` in H restores r (the "dip correction", `dip_correction=True` by default; False gives
the uncorrected vertical-reflectivity result of the published ray-based workflow, for comparison).

`A(phi, psi)`: the illumination: 1 for `phi <= max_dip` (default 45 deg, optionally a function of
azimuth, or a user callable / table), cosine taper of `taper` degrees (default 5) above it, 0 beyond.
`v` = the reference (background) velocity of the target: default the thickness-weighted average
`2 dz / dt` over the grid of the first batch element, fixed for all batch elements (the same
migration velocity for base and monitor), overridable.

### 7.3 Pipeline (per batch element and angle)

1. Per trace, the DTFT of the spike train at the band frequencies only:
   `D(f_j) = sum_k conj(R_k) exp(-i 2 pi f_j (t_k - t_start))`, `f_j = j / T`, `j = 0..J`,
   `T` >= window + stretched wavelet length (no wrap-around), `f_J` where `|W(f / (cos theta cos
   phi_max))|` falls below 1e-5 of its peak. Exact sub-sample placement; recurrence for the
   complex exponentials.
2. Lateral pad (edge traces replicated, `lateral_pad` default 2 dominant wavelengths) and FFT2
   over (x, y) for each `f_j`.
3. Multiply by `H(kx, ky, f_j)` (real, built once per angle, cached).
4. Inverse FFT2, crop the pad.
5. Per trace, inverse real DFT to the output times (zeros outside the band), times polarity.

Checks built in: warn when the illuminated `k_h` at `f_J` exceeds the lateral Nyquist `pi / dx`
(the lattice cannot carry the steep dips: refine laterally).

### 7.4 Limiting cases (tests)

* Laterally invariant model: equals method "1d" with angle stretch (rtol 1e-6).
* H made independent of (kx, ky): equals "1d" for any model (code-path cross-check).
* Planar dipping reflector, phi < max_dip: vertical trace = `r w(cos theta cos phi (tau - tau0))`
  (dip correction on) or `r cos(phi) ...` (off); phi > max_dip + taper: ~0.
* Point scatterer: the image is the PSF; its 3D spectrum is supported only in the aperture cone.

## 8. Depth domain output

Depth traces are the time traces read at `t(z)`, the trace's own piecewise-linear time-depth
relation (overburden, cells, below). `td_reference="own"` (default: each batch element with its
own velocities - a depth image with exact velocities, no 4D shifts in depth) or `"base"` (every
element mapped with element 0's relation - like 4D PSDM with one velocity model, where time shifts
become depth shifts). Method 1d evaluates the continuous trace at `t(z)` exactly; PSF reads its
band-limited result through an oversampled time grid with cubic interpolation (error a test,
< 1e-4 of the peak).

## 8a. 4D outputs (research 0.1 item 9)

Batch dims may include a time-step axis, named by `step_axis` (default None; index 0 along it is
the base). Then:

* `time_reference="own"` (default): each element in its own two-way time - contains the 4D time
  shifts.
* `time_reference="base"`: each element's reflection coefficients placed at the base element's
  interface times (time shifts removed, amplitude changes only) - what seismic-forward's
  `timeshift-twt` does and what is compared with warped / aligned 4D data.
* `timeshift=True`: the exact time-shift volume `t_own - t_base` on the base time axis
  (interface values, linear between interfaces; above the grid 0), and the shift at the grid base.

## 9. API sketch

```python
import logatlas.seismic as seis

geom = seis.TraceGeometry.from_zcorn(coords, zcorn, refine=(2, 2))
earth = seis.Earth(geom, vp, vs, rho,                     # (..., ni, nj, nk)
                   above=(2600, 1200, 2350), below=(2700, 1300, 2400),
                   fill=None, v_overburden=2000.0)
wav = seis.Wavelet.ricker(30)
out = seis.synthesize(earth, wav,
                      method="1d" | "psf",
                      stacks=[(5, 15), (15, 25), (25, 35)],   # or angles=[0, 20]
                      reflectivity="zoeppritz", angle_stretch=True,
                      psf=seis.Illumination(max_dip=45, taper=5, velocity=None, dip_correction=True),
                      domain="time", dt=0.002, window=None, dtype="float32")
out.data       # (..., n_stack, nx, ny, nt)
out.t, out.x, out.y, out.report   # axes and what was assumed / clamped / filled
seis.reflectivity(earth, theta, method)   # R_k and t_k, for QC
```

Batch elements can also be streamed: `synthesize(..., batch_callback=fn)` calls `fn(index, cube)`
per element instead of holding all outputs (1000 runs x 300 MB do not fit in memory).

## 10. Verification and performance

Tests in `tests/test_seismic_*.py`; every accuracy claim in the methods note is a test.

1. Zoeppritz explicit vs the 4x4 linear system solved numerically (independent), random media,
   0-89 deg, pre- and post-critical; reference numbers from the literature (research section).
2. theta = 0: all methods = `(Z2 - Z1) / (Z2 + Z1)`.
3. Linearised forms vs Zoeppritz: error quadratic in the contrast (log-log slope ~2).
4. Shuey 3-term = Aki-Richards (same angle and means) to 1e-14.
5. Wavelets: Ricker analytic; table interpolation error; `from_samples` reproduces its samples;
   Hilbert pair of Ricker vs a numerical Hilbert transform; phase rotation.
6. One interface at a sub-sample time: output = `R w(t_n - t_k)`; equals a brute-force reference
   (model at 0.005 ms, convolution, decimation) to its accuracy.
7. Two-way times of a layered model vs hand computation.
8. Wedge: synthetic vs the analytic two-wavelet sum at every thickness; tuning thickness of the
   Ricker wavelet = 0.38985 / f_p two-way, amplitude 1.44626 r (section 11).
9. 4D time shift below a reservoir whose velocity changes: measured by cross-correlation with
   sub-sample interpolation, equals `2 h (1/v2 - 1/v1)` to 0.01 ms at 4 ms sampling.
10. Angle stretch: `R w(cos(theta) (t - t_k))`; stack quadrature convergence.
11. Post-critical: time path (`Re R w + Im R H[w]`) = frequency path.
12. PSF limiting cases (7.4).
13. Numba = numpy; batch result = element-by-element results; zero-thickness and fill rules.
14. Causal (minimum-phase) wavelet: nothing before `t_k`; `time_reference="base"` removes the
    time shift exactly; the time-shift volume equals the analytic shift; unchanged-trace skip gives
    results identical to full recomputation.

Benchmarks (`scripts/bench_seismic.py`, results in `docs/seismic/bench/`, recorded as the user
asks: what, how, why, result): 1e4 / 1e5 / 1e6 traces x 50 / 150 / 300 layers x 3 stacks, 1d and
psf, numba on / off, 1 / 4 cores; time per realisation-step and per trace-interface-angle.

## 11. What the research settled (research.md 0.2) and what changed from draft 1

* Confirmed: the complex-R convention (2, 4.3); the 1/cos(theta) stretch for the half-opening
  angle and 1/(cos theta cos phi) on vertical traces through dipping reflectors; the vertical-time
  PSF formulas, its normalisation and the 1/cos(phi) dip correction (numerical checks in research
  3.2-3.3); exact placement (snapping removes 8.6 % of the peak from a 0.5 ms 4D shift at 4 ms).
* Changed: Shuey is not an exact rearrangement of A&R (4.1); `fill="copy"` named; zero-thickness
  limit 0.01 m; 4D outputs added (8a); averaging R over sub-angles when the wavelet is shared;
  per-trace skip of unchanged columns along the step axis; wavelet orientation test.
* Reference numbers for tests: research 1.4 (Zoeppritz / AVO table), Appendix A (the independent
  4x4 boundary-condition solver - copy it into the tests as the oracle), Ricker tuning: opposite-
  polarity wedge tunes at two-way thickness `sqrt(1.5) / (pi f_p) = 0.38985 / f_p`, amplitude
  `1.44626 r`.
* PSF lattice: `dx <= v / (4 f_max sin(phi_max))` (12-16 m at 45 deg): simulation cells must be
  refined laterally for "psf" (warning when violated).
* Known limitation (stated in the methods note): no published dip correction exists; ours follows
  from the derivation and is switchable. Toxopeus et al. report peaks = reflectivity to 60 deg dip
  without saying how their reflectivity was defined.

## 12. Deviations from this design

Core step (wavelets, reflectivity, geometry, earth, method 1d, stacks, depth output for 1d, 4D
outputs; `docs/seismic/methods.md` describes the result):

1. Module `reflectivity.py` is called `reflection.py`: `seis.reflectivity` is the public QC function
   (section 9), and a module of the same name in the package shadowed it on import.
2. Test 2 (theta = 0): only `"zoeppritz"` and `"normal"` equal `(Z2 - Z1)/(Z2 + Z1)`. The linear forms
   give `1/2 (dVp/Vp + drho/rho)` with arithmetic means, which differs by the third-order term
   `R_lin (r a / 4) / (1 + r a / 4)`; the test checks that identity (1e-15) instead.
3. Zero-thickness cells (3.2): implemented as "the thin cell takes the medium of the nearest thicker
   cell above" (its R are 0, the contrast moves to where the touching media meet). Its thickness
   (< h_min) is traversed at that medium's velocity: <= 2 h_min |1/v1 - 1/v2| (< 0.013 ms) of time.
   A model with a zero-thickness cell equals the model without it bit for bit.
4. Wavelet table (5): the error bound is `max(h^2/8 max|w''|, cut)` = `max(7.4e-10 f_p^2, 1e-5)` of the
   peak, both measured; one sample below the cut is kept at each end of the support so the linear
   interpolation never ramps from an above-cut value to 0 (without it the edge error was 1.002e-5).
   `w` and `H[w]` have separate supports, each cut at 1e-5 of its own peak (`H` of a 30 Hz Ricker:
   +-434 ms against +-41 ms).
5. Kernel arithmetic (6): the table index is formed as `base + n step` (affine in the sample index,
   branch-free tap loop) instead of `(t_n - t_k) / dt_tab`; the two differ by a few ulps of an index
   ~1e4 (1e-13 relative, see the causal-wavelet test). numpy and Numba use the same form and are
   bit-identical (the design allowed 1e-12).
6. `ormsby(...)` needs an explicit `length=` (its tails decay as 1/t^2; `None` = cut at 1e-5, several
   seconds long): no invented default length.
7. `domain="depth"` needs `dz` (no default); `synthesize` without `stacks` / `angles` models `angles=[0]`.
8. 4D (8a): "base" = step 0 of the same realisation along `step_axis`; without a step axis, element 0
   (flat order). The time-shift volume above the grid is linear from 0 at the datum to the shift at
   the grid top (0 when the overburden is shared, as in 3.3; non-zero only for structural batches).
9. Sampling check (6): warning when the table function's spectrum above the output Nyquist exceeds
   2e-3 of its peak (Ricker at 4 ms: 40 Hz 1.5e-3 passes, 50 Hz 3.3e-2 warns; research 2.1).
10. Automatic window (6): needs a pre-pass over all elements' layer stacks (10-20 % of the run time);
    it is built from the support of `w`, so the long `H[w]` tails of post-critical events may extend
    beyond it (values inside the window are complete).
11. `fill="copy"` (3.2) for a column without any valid cell copies the `above` half-space, else
    `below`, else the trace is empty (zero output, counted and warned).
12. Negative thickness (3.1) is clamped by a running maximum down the column (an interface above its
    predecessor moves down to it; the cells below keep their depths) - "clamped to 0" made precise.
13. Kernel registry (6): on-demand entry `_ON_DEMAND` in `logatlas/kernels` (built by `require` only,
    never by `warm_up`); reasons in methods.md 10.
14. Benchmarks (10): this step ran 1e4 / 1e5 traces x 50 / 150 layers x 3 stacks, method 1d, Numba on /
    off, 4 cores; 1e6 traces, 300 layers, method psf and 1-core runs are left to steps 4-5.

PSF step (method `"psf"`, `logatlas/seismic/psf.py`; methods.md 7a has the result and the measured
numbers):

15. Band top (7.3): `f_J` is where `|W(f / c_theta)|` falls below 1e-5 of its peak, i.e. at dip 0, not
    at `phi_max`. The design's `f / (cos theta cos phi_max)` would cut the band of flat reflectors
    (whose spectrum reaches the highest `f_tau`) at `cos(phi_max)` of its width; steep dips only
    compress the band, they never extend it.
16. Lateral pad (7.3 step 2): edge traces replicated over the inner half of each pad, then cross-faded
    (cosine) to the opposite edge over the outer half. Plain replication leaves a step where the two
    pads meet in the periodic FFT; its image leaked 4.9e-3 of the peak into the far lattice edge.
    Default pad 3 dominant wavelengths `3 v / f_peak` (design: 2); lateral leakage of a layer ending
    at one edge, against a 6 km pad: 3.7e-4 (2 wavelengths), 8.5e-5 (3), 4.2e-5 (4) of the peak.
17. Period (7.3 step 1): `T` = window + one stretched wavelet span at the steepest illuminated dip
    (`[lo, hi] / (min c_theta cos phi_lim)`, plus the Hilbert support when the pre-pass finds a
    post-critical pair) + `2 time_pad`. The design's "window + stretched wavelet length" leaves out
    the PSF's aperture-edge tails, which reach large time offsets at large lateral offsets (a fault's
    image wrapped 9.4e-3 of the peak with no pad); default `time_pad = 2 x 2 tan(phi_lim) / f_peak`
    (the tails out to two wavelengths laterally): 2.7e-4 against a 1 s pad. Reflectors outside
    `[t_start - hi, t_end - lo]` cannot reach the window and are left out. The time grid depends on
    the window only, so batch = element by element bit for bit.
18. Lattice warning (7.3): the literal check "illuminated `k_h` at `f_J` above `pi / dx`" fires for
    every practical lattice (at 30 Hz Ricker, 45 + 5 deg, 3000 m/s it asks for dx <= 7.9 m), because
    `f_J` is where the spectrum is 1e-5 of its peak. Implemented: warn when the wavelet spectrum at the
    frequency where the steepest illuminated dip starts to alias, `f_alias = v k_Nyq / (4 pi c sin
    phi_lim)`, exceeds 1e-3 of its peak; the report gives that level, `f_alias` and the `dx` needed.
19. Spectrum `W` (7.2): the exact spectrum of the 1d path's table function (zero-padded FFT, times the
    `sinc^2` of its linear interpolation and the origin phase), on a grid `df <= 1 / (256 max|t|)`, read
    by 4-point cubic Lagrange (1e-10 of the peak), zero above the frequency where it falls below 1e-5.
    The laterally invariant psf therefore equals 1d to the table cut, `sum |R| (1e-5 + table bound)`:
    the band limit at 1e-5 also removes the table's 1e-5 support-cut step (measured 5e-6 |R| for one
    reflector); "rtol 1e-6" in 7.4 is below what any band-limited path can give.
20. Dip correction (7.2): implemented as designed (`1/cos phi` in H, `dip_correction=False` multiplies
    by `cos phi`). The design's "published ray-based workflow" does not state a dip correction; this
    is derived here (vertical spikes of a dipping interface carry `r cos phi` per unit normal length).
21. theta at a dipping reflector: theta is read as the half-opening angle about the reflector normal
    (as in migrated angle gathers), so `cos theta cos phi` in H is exact for dipping reflectors too and
    R(theta) of the vertically adjacent media is the R of the interface (same media). Not modelled:
    the illumination A depends on dip and azimuth only, not on theta (in a real survey the steepest
    dip imaged at a given opening angle depends on the offsets recorded); one A serves every stack.
22. Dip azimuth: the azimuth passed to a user function / `max_dip(azimuth)` is that of the direction
    in which the reflector deepens, degrees clockwise from north. For `f > 0` a plane wave
    `exp(i (k . x - 2 pi f tau))` deepens opposite to `k`; lattice axes from `TraceGeometry.azimuth`
    and the trace positions (left-handed lattices included). Tested with a reflector dipping east.
23. Skip of unchanged elements (8a): a lateral filter mixes traces, so only a batch element whose
    every column is unchanged is copied (the 1d per-trace skip does not apply).
24. Depth output (8) for psf: the inverse DFT goes to a fine time grid `dt = 1 / (16 f_band)` over the
    whole batch's reflector time range, read at `t(z)` by 4-point cubic Lagrange (9.3e-6 of the peak
    against the time path in the test); this grid depends on the batch (depth output of an element
    alone can differ in the last bits from the batch run).
25. Precision: complex128 by default; `precision="single"` (complex64 spectra and FFTs) differs by
    1.1e-7 of the peak (below 1e-5, test) and lowers the peak memory by 26 % (1e5 traces) to 30 %
    (1e6) at 8-16 % less time; it is offered, not the default.
26. Reference velocity: the default (thickness-weighted `2 dz / dt` of element 0) needs the pre-pass,
    which now always runs for psf (it also gives the reflector time range for the period).
27. `from_zcorn` lattices: the trace positions are taken as a regular lattice with the median spacing
    (noted in the report); a strongly irregular corner-point grid needs resampling first (step 5).
28. Benchmarks (10) for psf: 1e4 / 1e5 traces x 50 / 150 layers x 3 stacks, Numba on / off, single
    precision, 1d on the same model, and 1e6 traces x 50 layers (64 s, 7.7 GB double; 54 s, 5.3 GB
    single). 300 layers, 1e6 x 150 and 1-core runs are left to step 5.

Step 5:

29. Inclined pillars (3.1, "x, y at the grid's mean depth"): replaced by exact vertical lines through
    the corner-point cells (`pillars="exact"`, chosen automatically when any pillar moves more than
    1 mm; methods.md 3.1a). The old mapping stays as `pillars="vertical"`, with a warning when the
    largest pillar move exceeds a quarter of the trace spacing. On Drogon (pillars move up to 322 m)
    it is far off (methods.md 3.1a, `--check-pillars` of the demo).
30. A trace's layer stack is its line's segments, not the grid's layers: `geom.nk` = the largest
    number of segments (Drogon 89 for 67 layers: column switches, repeated sections), `geom.cell`
    maps segments to cells and Earth gathers through it. Exactly-zero-thickness segments are dropped
    (same output bits) and the lists padded at the base with zero-thickness segments.
31. (Superseded by 39.) A segment between crossings of two different columns goes to the column holding the line at the
    segment's mid-depth; the switch depth is placed only to within that segment. At a reverse fault
    one segment in a few thousand can get the other side's cell (test allows 1 per case).
32. (The fault-gap and side-entry parts superseded by 39.) Lattice nodes whose line misses the grid are empty traces (`geom.outside`, `above` throughout,
    output 0), counted as `outside_traces`, without the empty-trace warning; a line between grid
    parts gets cell -1 there, a missing cell for the fill rule. A line entering through the grid's
    side or a fault plane has the half-space until its first crossing; a line passing a fault plane
    between the top of one wall and the base of the other crosses no interface and is outside,
    although physically it goes from `above` to `below` there (Drogon: 0.15 % of the traces at
    12.5 m; the fault-plane crossing would need the pillar surfaces - not done).
33. Missing cells thinner than `h_min` need no fill: they take the medium above anyway (3.2), so
    `fill=None` raises only for thick missing cells (Drogon's inactive cells all have zero thickness).
34. `SeismicWarning` is defined in `geometry.py` (exported unchanged) so geometry can warn without an
    import cycle; psf's internal padded lattice class is `PaddedLattice` (the public `Lattice` is the
    trace lattice). The psf lattice warning gives the spacing for the 1e-3 level and for the whole band.
35. Outputs: `Synthetic.to_npz` / `load_npz` (arrays + JSON report + lattice); `to_segy` writes one
    file per batch element and stack (`<stem>[_e<i>-<j>]_s<stack>.sgy`) and the time shifts in ms
    (`_timeshift.sgy`); coordinates in cm (scalar -100), segyio as the optional extra `seismic`.
36. Speed-ups (step 5, all checked against the replaced code in `tests/test_seismic_speed.py`): compiled
    layer build, time-shift volume and per-line crossing order (bit for bit); Zoeppritz's
    angle-independent terms once per interface (same values); psf time inverse by block copy (bit
    for bit); vertical-line chunks on threads (same arrays). Not done, with the reason: (a) psf
    "share the DTFT exponentials across stacks and sub-angles" - already so within a pass since
    step 4 (one kernel call per chunk for every set of the pass; layers and reflectivity once per
    chunk); only when the spectra exceed `memory_gb` does each stack get its own pass and repeat the
    layer build and the exponentials (the bench measures 1 vs 3 passes); (b) 1d across stacks: the
    stacks share only the interface times, already built once per chunk; the per-stack synthesis
    (different stretch per sub-angle) is the work; (c) a times-only pre-pass kernel: the compiled
    layer build already makes the pre-pass ~10 % of a 1d run.
37. Threads: `NUMBA_NUM_THREADS` also sets the scipy.fft workers of psf and the vertical-line threads
    (`_threads.n_threads`; before: always every core), so one variable sets a run's cores.

Step 6 (independent theory review; methods.md "Review" lists every item checked):

38. Stack quadrature near a critical angle: interfaces with a critical angle within 0.75 range widths
    of the stack (n_q = 3; `reflection.near_width`) get product-integration weights (exact R
    integrated against the Lagrange basis of the Gauss-Legendre sub-angles, the range cut at the
    branch points) instead of Gauss-Legendre, which is up to 23 % off there (R has a square-root
    branch point); just beyond the window Gauss-Legendre is within 2.4e-5 of |R|. Clearly better:
    exact without the stretch, 4e-4 / 2e-6 of the peak with it at n_q 3 / 5, other interfaces
    bit-identical; cost only for the flagged interfaces (first a whole range width and 16 nodes in
    complex arithmetic: the demo's 1d reflectivity took 73 s for 5.3 million flagged pairs; now 12
    nodes, 8 well below critical, real arithmetic below critical, 1.8 instead of 18.8 microseconds per
    pair, each distinct media pair once - Drogon has ~60 traces per distinct pair - and the pairs
    flagged inside the compiled kernel: Drogon 1d 10 x 4 reflectivity 20 -> 38 s of 112 s). The linear forms
    now raise when a stack's range reaches beyond a critical angle (before, only when a sub-angle
    did). `StackPlan.span` carries the range; the psf pre-pass tests the range's upper angle for
    complex coefficients.
39. Vertical lines through inclined pillars (31, 32): the line is also cut where it meets a column's
    side surface (the pillar quad at each depth: one quadratic per side), so a column switch inside
    a layer, an entry or exit through a fault plane or the grid's side and a column passed through
    without crossing an interface are at their exact depths; a line through a fault gap gets one
    zero-thickness missing segment (`above` over `below`) where it crosses the fault plane instead of
    being empty. Clearly better: the fraction of line length in a wrong cell goes from 0.5-1.0 % (4.0 %
    inside the lead's thick-layer grid) to 0 on six analytic grids; on Drogon the base 1d stack changes
    by 3.0 % of the data RMS (per trace p90 2.5 %, p99 18 %), 568 empty traces get their fault-plane
    reflection; geometry +17 % time. Convention: the side surface is ruled by horizontal segments (one
    surface per column side); for non-parallel pillars the trilinear hexahedron's face differs from it
    by `t (1 - t) dz ds` (Drogon p99 0.45 m laterally; methods.md 3.1a); measured against trilinear
    hexahedra, 0.045 % of Drogon's line length is outside its cell (0.41 % before). The pass ends by
    giving its freed work memory back where the C library keeps it (glibc `malloc_trim`): without that
    the demo's later stages peaked 1.6-1.8 GB higher (13.3 GB; a run was killed for lack of memory).
