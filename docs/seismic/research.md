# Seismic forward modelling - research notes

Status: draft 2 (2026-12-10). Written for the design and implementation of `logatlas/seismic`
(Vp, Vs, rho per corner-point cell with batch dims for time steps and realisations -> angle
stacks in time and depth; methods "1d" and "psf"). Section 0.2 answers the open points of
`docs/seismic/design.md` section 11.

Provenance tags on every statement that matters:

* **[P: source, location]** - checked in a primary source I read (paper, patent, manual, or the
  source code of a tool, with file/function).
* **[N]** - verified numerically in this work. Scripts and outputs are summarised in Appendix A
  (the oracle code itself is inlined there). Numbers tagged [N] can be used as test oracles.
* **[S]** - secondary source read (abstract, search-engine excerpt, slides, review).
* **[M]** - from memory / general knowledge, not re-checked here. Treat as a hypothesis.
* **[D]** - my own derivation (shown, short); where also checked numerically, tagged [N].

Not read in full (paywalled / blocked from this environment): Aki & Richards (book), Gelius et al.
2002, Lecomte 2008, Lecomte et al. 2015, Lecomte et al. 2016, Jensen et al. 2021 (open access, but
the hosts refused automated download), Tygel et al. 1994, Kallweit & Wood 1982, Widess 1973. What
the document says about them is [S] or [M]; the method itself is covered by [P] sources (the NORSAR
patent US 7,376,539 B2 by Lecomte, and Toxopeus et al. 2008) and by [N] checks.

---

## 0. Executive summary

### 0.1 Recommendations

1. **Exact P-P Zoeppritz is the default reflectivity**, explicit Aki & Richards form written with
   vertical slownesses (no `arcsin`), complex only where needed, evaluated at the incidence angle
   theta_1 in the upper medium of each interface. Verified against an independent solve of the
   welded-interface boundary conditions to 4e-16, pre- and post-critical [N]. A Numba real-
   arithmetic kernel runs at 2.6e8 evaluations/s on 4 threads (numpy complex: 1.4e6/s on one
   thread) [N], so exactness costs nothing that matters. Linear forms (Aki-Richards, Shuey 2/3,
   Fatti) are options only: 4-23 % off at 30-40 deg in the two test cases of 1.4 [N]; undefined
   beyond the critical angle. Sign: impedance increase downwards -> R > 0 [N].
2. **Post-critical**: compute R in A&R's convention (evanescent `cos` with Im > 0; time factor
   exp(-i omega t)); with numpy's FFT convention multiply positive-frequency spectra by conj(R); in
   time `s(t) = Re(R) w(t) + Im(R) H[w](t)`, H the standard Hilbert transform (H[cos] = sin,
   `imag(scipy.signal.hilbert(w))`) [N, 3e-16]. design.md 2 and 4.3 are correct. bruges returns
   conj(R_AR) post-critically; pylops returns NaN (real input) or silently drops the imaginary part
   (complex input) - not usable as post-critical oracles [P code + N].
3. **1D: exact band-limited placement** `s(t_n) = sum_k R_k w(t_n - tau_k)` with the wavelet
   evaluated at the exact delays (analytic, or a table: linear interpolation at <= dt/64 or cubic at
   <= dt/8 keeps the error below 3e-5 of the peak for a 30 Hz Ricker) [N]. Never snap: at 4 ms
   sampling snapping a 0.5 ms 4D time shift removes a difference signal of 8.6 % of peak [N].
   Measured: 2.9e7 interface-evaluations/s (32 taps each) on 4 threads with a simple Numba kernel
   [N]. Equinor seismic-forward also places exactly, but evaluates `w(tau_k - t)` (time-reversed
   wavelet: wrong for non-symmetric wavelets) and interpolates file wavelets linearly at ~1 ms
   (0.66 % peak error) [P code + N].
4. **Angle stacks**: mean of R(theta) (or of traces, if the wavelet depends on theta) over n_q
   sub-angles in the stack range; with one wavelet for all sub-angles averaging R first is exact and
   free. Mid-angle evaluation is an approximation (exact R is non-linear in sin^2 theta).
5. **Angle stretch** `w_theta(t) = w(t cos theta)` (theta = half-opening angle at the reflector;
   peak preserved) follows from `|K| = 2 omega cos(theta) / v` [D, consistent with the scattering
   wavenumber of the NORSAR patent, P] and from NMO in a constant-velocity layer [D]. Apply when
   one wavelet serves all angles; not when wavelets were extracted per real angle stack. Dips add a
   further 1/cos(phi) on vertical traces [P: Toxopeus et al. 2008, p. T5; N].
6. **PSF**: multiply the 3D spectrum of the reflectivity by the resolution function
   `H(K) = W_z(|K|) A(K_hat)` (wavelet spectrum along the radius, illumination/dip aperture as a
   pass/stop region) - this is exactly the published decomposition "spatial-resolution filter =
   band-limitation filter x angle filter" [P: Toxopeus et al. 2008 p. T3] and the K-filter of the
   NORSAR simulator [P: US 7,376,539 col. 10-14]. Normalise so a flat reflector of coefficient r
   images as r x the (stretched) 1D wavelet [D, N]. Vertically differenced reflectivity images a
   reflector of dip phi with amplitude r cos(phi); multiplying H by 1/cos(dip_K) restores r to
   < 1 % [N]. No published dip correction found in what I could read; Toxopeus et al. state that
   peaks "correspond to the reflectivity values" for dips to 60 deg, which disagrees with the
   cos(phi) factor unless their reflectivity was defined along the normal (not stated) - see 3.3.
7. **PSF sampling**: the lateral lattice must satisfy `dx <= v / (4 f_max sin(phi_max))`
   (11.8-16.5 m for 45 deg and v = 2500-3500 m/s with f_max = 75 Hz for a 30 Hz Ricker) [D]. Typical
   simulation cells (50-100 m) are far too coarse: refine laterally before PSF filtering, or the
   steep part of the aperture is aliased. 3D PSF for 30 Hz, 3000 m/s: lateral FWHM 44 / 31 / 19 m
   for phi_max 30 / 45 / 60 deg, 1 %-extent 140 / 100 / 90 m [N].
8. **Geometry**: one trace per (i, j) column for "1d" (exact, cheapest, comparable with grid
   properties); interpolate layer surfaces and properties (not traces) to a regular lattice when a
   seismic lattice is wanted and always for "psf". Remove zero-thickness cells before reflectivity;
   make over/underburden and inactive-cell fill an explicit choice (2.3).
9. **4D products**: provide (a) each vintage in its own time (contains time shifts), (b) each
   vintage mapped to the base TWT layer by layer (time shifts removed, as Equinor's sim2seis
   "timeshift" output does [P manual + fmu-sim2seis config]), (c) the exact time-shift volume.
10. **Performance**: 1D cost is dominated by the convolution (N_interfaces x taps), not by
   Zoeppritz (if Numba). The typical case (1e5 traces x 100 interfaces x 3 stacks x 10 steps x 10
   realisations = 3e9 interface-evaluations) is ~100 s on 4 cores at the measured rate; the
   largest (1e6 x 300 x 3 x 10 x 100 = 9e11) needs ~3 h on 16 cores - skip unchanged traces /
   intervals between time steps, float32 output, and reuse R for all sub-angles. PSF: FFT2 per
   frequency slice in the wavelet band, ~1e10 flop per 1000 x 1000 lattice cube (section 6).

### 0.2 Answers to design.md section 11

| Open point | Answer | Basis |
|---|---|---|
| Sign/convention of complex Zoeppritz; design 4.3 | Correct as written. A&R branch Im cos > 0 (decay for omega > 0); numpy positive frequencies use conj(R); `s = Re R w + Im R H[w]`, H[cos] = sin | [D] + [N] (BC solve, FFT vs Hilbert form 3e-16) |
| A&R angle: average vs incidence | A&R's form: `1/(2cos^2 theta_bar)` with theta_bar = (theta_1+theta_2)/2 and `beta_bar^2 p^2`, p = sin(theta_1)/alpha_1. bruges `akirichards` = this; bruges `shuey`/`fatti`, pylops `akirichards`/`fatti`, seismic-forward use the given angle, no averaging | [P code]; [N] |
| "Shuey 3 is an exact rearrangement of A&R" (4.1) | Only when the K^2 sin^2 terms are evaluated as `beta_bar^2 p^2` (and theta_bar in tan^2). With K = beta_bar/alpha_bar and sin^2 theta_bar the difference is 5e-4 at 40 deg (shale/gas sand). Fix the test or the definition | [N] |
| Stretch exactly 1/cos(theta)? | Yes, half-opening angle at the reflector, for a flat reflector (depth migration: k_z = 2 omega cos(theta)/v; NMO in constant v: dt0/dtx = 1/cos theta). Vertical trace through a dipping reflector: 1/(cos theta cos phi) | [D]; [P Toxopeus T5 for the dip part]; [N] |
| Published sim2seis default stretch | seismic-forward: none in angle mode; offset mode produces NMO stretch physically (events at T_x, then NMO by cubic-spline resampling). fmu-sim2seis example configs use offset mode with NMO stretch (0-2000 m) | [P manual, code, configs] |
| PSF reflectivity grid, normalisation, dip correction, validation | 3.2-3.6. Grid of reflectivity ("as defined for AVO-AVA with angle dependency", or Born object function), K-filters per reflection-angle set [P patent]; normalisation not stated explicitly in what I read - derive it (3.2); dip: design 7.2 formula reproduces r for planar dips [N]; validation: qualitative agreement with migrated synthetic data (patent, Toxopeus, Duarte et al. 2017), RTM comparison in Jensen et al. 2021 [S] | |
| Ricker tuning closed form | opposite-polarity wedge tunes at two-way thickness sqrt(3/2)/(pi f_p) = 0.38985/f_p = 1/(2.565 f_p) (the Ricker peak-to-side-lobe time), amplitude 1.44626 r | [N] |
| Reference AVO numbers | Table 1.4 | [N] |
| seismic-forward choices | 4.1 | [P] |
| design 7.2 vertical-time PSF formulas | Consistent: in constant v, f_tau = f cos(theta) cos(phi), k_h = 4 pi f_tau tan(phi)/v, H = W(f_tau/(cos theta cos phi))/(cos theta cos phi) A gives `r w(cos theta cos phi (tau - tau0))` on vertical traces. Same result as my depth-domain check | [D] + [N] (depth form) |

---

## 1. P-P reflection coefficients

### 1.1 Exact Zoeppritz, explicit form

Aki & Richards (1980) eqs. 5.39-5.40 [M for equation numbers; formula verified [N]]. Medium 1
above (incident side), medium 2 below; alpha = Vp, beta = Vs, rho = density; i1 = P incidence
angle in medium 1 from the interface normal; `p = sin(i1)/alpha1`; vertical slownesses
`q_a1 = cos(i1)/alpha1 = sqrt(1/alpha1^2 - p^2)`, `q_a2 = cos(i2)/alpha2`,
`q_b1 = cos(j1)/beta1`, `q_b2 = cos(j2)/beta2` (same form):

```
a = rho2 (1 - 2 beta2^2 p^2) - rho1 (1 - 2 beta1^2 p^2)
b = rho2 (1 - 2 beta2^2 p^2) + 2 rho1 beta1^2 p^2
c = rho1 (1 - 2 beta1^2 p^2) + 2 rho2 beta2^2 p^2
d = 2 (rho2 beta2^2 - rho1 beta1^2)
E = b q_a1 + c q_a2          F = b q_b1 + c q_b2
G = a - d q_a1 q_b2          H = a - d q_a2 q_b1
D = E F + G H p^2
R_PP = [ (b q_a1 - c q_a2) F - (a + d q_a1 q_b2) H p^2 ] / D
```

* Write it with q's (as above), not with angles and `arcsin`: avoids complex-arcsin branch
  ambiguity and is cheaper; the q's are shared by all terms.
* Normal incidence: `R = (rho2 alpha2 - rho1 alpha1)/(rho2 alpha2 + rho1 alpha1)` - impedance
  increase downwards gives R > 0 [N: case O gives -0.167395 = (Z2 - Z1)/(Z2 + Z1)].
* Independent check [N]: 4x4 system built from scratch (plane waves `u = A d exp(i omega (p x +- q z
  - t))`, z down, P polarisation along propagation, continuity of u_x, u_z, sigma_xz, sigma_zz at
  z = 0; code in Appendix A). Max |explicit - solve| over 0-60 deg for a soft and a hard interface:
  4e-16, both branches. bruges `zoeppritz_rpp` / `scattering_matrix` and pylops `zoeppritz_pp`
  agree to 5 digits pre-critically [N].
* Fluid layer (beta = 0): q_b -> infinity; the formula has removable singularities. Not expected in
  a reservoir column; if water is ever part of the column use the fluid-solid formula or a tiny Vs
  and test.
* Numba real kernel (pre-critical fast path, flag post-critical for a complex path): 2.6e8
  evaluations/s on 4 threads, max diff to the complex numpy version 3.4e-16 [N].

### 1.2 Post-critical angles and the phase of the reflected pulse

* A&R's time factor is exp(-i omega t); a downgoing plane wave in medium 2 is
  `exp[i omega (p x + q z - t)]`, z down. When `p alpha2 > 1`, q is imaginary; decay for z > 0 and
  omega > 0 requires **Im q > 0**, i.e. `cos(i2) = +i sqrt(sin^2(i2) - 1)` [D]. Negative omega:
  conjugate (real signal). Same rule for every q that becomes imaginary.
* numpy synthesises with exp(+i 2 pi f t): numpy's positive f is A&R's negative omega, so
  **multiply positive-frequency spectra by conj(R_AR)** (equivalently evaluate with Im q < 0) [D].
* Time domain [D, N]: R_AR = a + i b -> `s(t) = a w(t) + b H[w](t)`, H with spectrum -i sgn(f) in
  numpy's convention (H[cos] = sin). Check: FFT route vs this formula, 30 Hz Ricker, 45 deg on case
  H: max difference 2.8e-16.
* Example, case H (2500/1200/2.3 over 4000/2200/2.6; P critical angle 38.682 deg) [N]:

| theta_1 (deg) | R_AR | abs R | arg R_AR (deg) |
|---|---|---|---|
| 35 | 0.28397 | 0.28397 | 0 |
| 38.68 | 0.89401 | 0.89401 | 0 |
| 40 | 0.52374 - 0.66646 i | 0.84763 | -51.84 |
| 45 | -0.23938 - 0.63453 i | 0.67818 | -110.67 |
| 50 | -0.48735 - 0.40752 i | 0.63528 | -140.10 |
| 60 | -0.65976 - 0.15746 i | 0.67829 | -166.58 |

  |R| < 1 beyond the P critical angle because transmitted S still propagates (p beta2 < 1).
* Libraries [P code + N]: bruges returns `conj(R_AR)` (numpy's complex arcsin gives cos with
  Im < 0) - numerically the value to use with numpy positive frequencies, but the opposite of A&R.
  pylops `zoeppritz_scattering` builds the matrix with `dtype="float"`: NaN for real inputs, and
  for complex inputs the imaginary parts are dropped (0.9057 instead of 0.5237 - 0.6665 i at
  40 deg). A test must fix the branch from the decay requirement, not from a library.
* Relevance: critical angle < 40 deg needs alpha2/alpha1 > 1.556: shale over tight/cemented
  stringers, carbonates, salt, a hard underburden default.

### 1.3 Linearised forms

Delta x = x2 - x1, x_bar = (x1 + x2)/2.

* **Aki & Richards (1980) eq. 5.44** [M for eq. no.; P: bruges code; N]:
  ```
  R = 1/2 (1 - 4 beta_bar^2 p^2) Delta rho/rho_bar + 1/(2 cos^2 theta_bar) Delta alpha/alpha_bar
      - 4 beta_bar^2 p^2 Delta beta/beta_bar,
  p = sin(theta_1)/alpha_1,  sin(theta_2) = p alpha_2,  theta_bar = (theta_1 + theta_2)/2
  ```
  bruges `akirichards` implements exactly this [P: reflection.py l. 439-500, bruges 0.5.4 @
  905fe4f]. Beyond the critical angle theta_2 does not exist: return NaN or fall back to exact.
* **Shuey (1985) 3-term**, Vp/Vs/rho rearrangement [M for Shuey's own parameterisation in Poisson's
  ratio]: `R = A + B sin^2 theta + C sin^2 theta tan^2 theta`, `A = 1/2 (Delta alpha/alpha_bar +
  Delta rho/rho_bar)`, `B = 1/2 Delta alpha/alpha_bar - 2 K^2 (Delta rho/rho_bar + 2 Delta
  beta/beta_bar)`, `C = 1/2 Delta alpha/alpha_bar`, K = beta_bar/alpha_bar. 2-term: drop C.
  Identical to A&R only if `K^2 sin^2 theta := beta_bar^2 p^2` and theta := theta_bar in tan^2 [N].
* **Fatti et al. (1994)** [M for paper; P: bruges and pylops code agree]:
  `R = (1 + tan^2 theta) R_P - 8 K^2 sin^2 theta R_S - (1/2 tan^2 theta - 2 K^2 sin^2 theta) R_D`,
  `R_P = Delta I_P/(2 I_P_bar)`, `R_S = Delta I_S/(2 I_S_bar)`, `R_D = Delta rho/rho_bar`. Exact at
  normal incidence (impedance ratio), unlike A&R/Shuey [N: -0.16739 vs -0.16846].
* **seismic-forward** (Equinor): `a1 = 0.5 (1 + tan^2 theta)`, `a2 = -4 K^2 sin^2 theta`,
  `a3 = 0.5 (1 + a2)` on Delta Vp/Vp_bar, Delta Vs/Vs_bar, Delta rho/rho_bar, K = Vs_bar/Vp_bar,
  theta as given = Shuey 3-term at theta [P: src/seismic_parameters.cpp `FindReflections`; N]. The
  manual prints `a3 = 0.5 (1 - a2)` - a manual typo, the code is right [P manual "Calculation of
  reflection coefficients"].
* **pylops** `avo.akirichards(theta, vsvp)`: G1 = 1/(2 cos^2 theta), G2 = -4 K^2 sin^2 theta,
  G3 = 1/2 - 2 K^2 sin^2 theta, theta in **degrees**, K a background ratio; the modelling operators
  apply them to the time derivative of ln(m) on the sample grid [P: pylops/avo/avo.py l. 334-405,
  poststack.py l. 194-218, pylops 2.9.0 @ b0db70a]. With discrete samples this is
  `ln(x2/x1)` instead of `Delta x/x_bar` (3rd-order difference: case O 0 deg -0.16899 vs -0.16846)
  [N]. `approx_zoeppritz_pp` is, despite its name, the exact explicit formula in real arithmetic
  [P l. 249-331].
* bruges defects [P code bruges 0.5.4]: `shuey(..., return_gradient=True)` returns `G sin^2 theta`
  though documented as G; `reflectivity()` places the interface between samples i and i+1 at
  index i (half a sample early); `fatti`/`shuey` use theta_1, not theta_bar; a 3-tuple theta
  passes a float `num` to `linspace`; `import bruges` needs `setuptools<81` (`pkg_resources`) on
  Python 3.13 [N: installed setuptools<80 to import it].

### 1.4 Reference numbers (test oracles) [N]

Exact = explicit A&R form = independent boundary-condition solve (4e-16) = bruges
`zoeppritz_rpp` = pylops `zoeppritz_pp` (5 digits, pre-critical). theta_1 in degrees. A&R with
theta_bar and p; Shuey and Fatti at theta_1 (as bruges).

Case O - "Ostrander-type" shale over gas sand: Vp 3048 -> 2438 m/s (10000 -> 8000 ft/s), Poisson's
ratio 0.4 -> 0.1 (Vs 1244.3 -> 1625.6 m/s; I used 1244 and 1626), rho 2.40 -> 2.14. Ostrander's
patent US 4,316,267 apparently states 2.40 -> 2.16 [S: search excerpt]; the table uses 2.14 and is
valid as an oracle regardless of the attribution.

| theta_1 | 0 | 10 | 20 | 30 | 35 | 40 | 50 |
|---|---|---|---|---|---|---|---|
| exact | -0.16739 | -0.17487 | -0.19723 | -0.23442 | -0.25868 | -0.28692 | -0.35685 |
| Aki-Richards | -0.16846 | -0.17683 | -0.20178 | -0.24311 | -0.27004 | -0.30145 | -0.38009 |
| Shuey 3 | -0.16846 | -0.17881 | -0.20995 | -0.26271 | -0.29823 | -0.34125 | -0.46061 |
| Shuey 2 | -0.16846 | -0.17871 | -0.20822 | -0.25344 | | -0.30891 | |
| Fatti | -0.16739 | -0.17775 | -0.20889 | -0.26160 | -0.29706 | -0.33997 | -0.45878 |

Case H - hard interface 2500/1200/2.3 over 4000/2200/2.6 (post-critical values in 1.2):

| theta_1 | 0 | 10 | 20 | 30 | 35 |
|---|---|---|---|---|---|
| exact | 0.28793 | 0.27465 | 0.24134 | 0.22373 | 0.28397 |
| Aki-Richards | 0.29199 | 0.26820 | 0.20929 | 0.17314 | 0.24367 |
| Shuey 3 | 0.29199 | 0.27774 | 0.23942 | 0.19122 | 0.17129 |
| Fatti | 0.28793 | 0.27396 | 0.23642 | 0.18923 | 0.16976 |

Case B - bruges' own unit test (ft/s): 12250/6200/2.66 over 11600/6650/2.34 at 40 deg asserts
`zoeppritz = -0.112236` (5 places) [P bruges/reflection/test/reflection_test.py]; our explicit
form gives -0.1122361 [N].

AVO classes (Rutherford & Williams 1989 I-III, Castagna & Swan 1997 IV [M for the class
definitions]). Parameter sets **constructed here** to fall in each class (not taken from a
publication); A, B = Shuey intercept and gradient (1.3); R exact [N]:

| class | upper Vp/Vs/rho | lower Vp/Vs/rho | A | B | R 0 | R 10 | R 20 | R 30 | R 40 |
|---|---|---|---|---|---|---|---|---|---|
| I | 3000/1400/2.40 | 3600/2100/2.35 | +0.0804 | -0.3472 | 0.08046 | 0.07095 | 0.04433 | 0.00718 | -0.02410 |
| II | 3000/1400/2.40 | 3150/1900/2.25 | -0.0079 | -0.2875 | -0.00787 | -0.01557 | -0.03777 | -0.07171 | -0.11250 |
| III | 3000/1400/2.40 | 2500/1600/2.10 | -0.1576 | -0.1702 | -0.15663 | -0.16086 | -0.17379 | -0.19624 | -0.23030 |
| IV | 3240/1620/2.34 | 2300/1150/2.12 | -0.2190 | +0.2190 | -0.21718 | -0.21074 | -0.19343 | -0.17131 | -0.15443 |

Further oracle checks that need no numbers: (i) explicit form = BC solve for random media
(0.5 < alpha2/alpha1 < 2, 0.3 < beta/alpha < 0.65, density ratio 0.8-1.25) and theta 0-89 deg,
both branches; (ii) continuity of R at the critical angle; (iii) R(theta) for identical media = 0;
(iv) swapping media at normal incidence flips the sign.

### 1.5 Angle stacks: mid angle vs average over the range

* A processed angle stack is approximately the mean of the angle-gather traces between theta_a and
  theta_b (fold and mutes ignored) [M].
* Exact R is non-linear in sin^2 theta, so `mean R(theta) != R(theta_mid)`; with Shuey 2-term
  averaging equals evaluation at `theta_eff = arcsin(sqrt(mean sin^2 theta))` [D].
* seismic-forward models a list of single angles (`theta-0, dtheta, theta-max`) and can write
  their stack [P manual `<angle>`, `<seismic-stack>`]; fmu-sim2seis models
  near/far stacks as separate model files (offset ranges with NMO stretch) [P configs].
* Recommendation: stack = mean over n_q sub-angles (Gauss-Legendre in theta or uniform 1-2 deg);
  without stretch, average R first (exact by linearity); with stretch each sub-angle needs its own
  stretched wavelet (cost x n_q) unless approximated by the stretch at theta_eff.
* Angle reference: in angle mode use the same theta at every interface (angle-gather convention,
  as seismic-forward). A migrated angle gather's theta is computed in the smooth migration
  velocity; the incidence angle in a blocky cell is then `arcsin(sin theta v_cell/v_smooth)`. The
  difference is small except near critical; make it an option (`angle_reference`) [D].

---

## 2. 1D convolutional modelling done properly

### 2.1 Exact placement of reflectors at non-sample-aligned times

* `s(t) = sum_k R_k w(t - tau_k)` (primaries only); evaluated at the samples t_n this is the exact
  sampling of the band-limited continuous synthetic. Frequency form:
  `S(f) = W(f) sum_k R_k exp(-i 2 pi f tau_k)` (the DTFT of the spike train - exact; the FFT of a
  spike train snapped to samples is not) [D].
* Wavelet at arbitrary delays: analytic (Ricker, Ormsby) or an oversampled table made by
  band-limited (FFT zero-pad) interpolation of the sampled wavelet, then linear or cubic
  interpolation. Max error relative to the peak, 30 Hz Ricker [N]:

  | table step | linear | cubic spline |
  |---|---|---|
  | 1 ms | 6.6e-3 | 1.3e-5 |
  | 0.5 ms | 1.7e-3 | 7.7e-7 |
  | 0.25 ms | 4.2e-4 | 4.8e-8 |
  | 0.0625 ms | 2.6e-5 | 1.9e-10 |

  (linear error ~ step^2 f^2: design.md's 0.01 ms table gives ~7e-7 at 30 Hz.)
* Snapping [N, 30 Hz Ricker, 4 ms]: a 0.5 / 1 / 2 ms shift of a reflector changes the trace by up
  to 8.6 / 17.6 / 35.9 % of peak; snapping returns 0 or a whole-sample jump. 4D sensitivity
  `max |w'| = 184 /s` = 1.84 % of peak per 0.1 ms. Unacceptable for 4D and for thin-bed tuning.
* Fine-sampling the earth model (e.g. 0.1 ms) then decimating still has up to half a fine step of
  placement error, needs an anti-alias filter, and costs more [D].
* Output sampling: the wavelet must be band-limited below Nyquist. Ricker amplitude spectrum
  relative to its peak is `(f/f_p)^2 exp(1 - (f/f_p)^2)` [N: FFT of the sampled Ricker agrees to 1e-12]: at 125 Hz (dt = 4 ms) it is
  1.3e-6 for f_p = 30 Hz, 1.5e-3 for 40 Hz, 3.3e-2 for 50 Hz -> 4 ms is fine up to f_p ~ 40 Hz;
  warn above.

### 2.2 Angle-dependent wavelet stretch

* Depth migration, flat reflector, constant v at the reflector, half-opening (incidence) angle
  theta: the scattering wavenumber is `K = omega (u_s + u_r)/v` (sum of unit propagation vectors
  towards source and receiver; the NORSAR patent defines K as the difference of incident and
  scattered wavenumbers, "the opposite vector ... being as valid") [P: US 7,376,539 col. 7 eq. 1,
  col. 14 l. 1-3]. Its length is `2 omega cos(theta)/v` and it is normal to the reflector [D; the
  patent states qualitatively that |K| depends on omega and the incident angle and K is normal to
  the reflector: P col. 8 l. 1-7]. So the depth wavelet is `w(2 z cos(theta)/v)` and, in vertical
  time t = 2z/v, `w(t cos theta)`: stretch 1/cos(theta), peak preserved [D].
* NMO (constant v): `t_x^2 = t_0^2 + x^2/v^2`, `dt_0/dt_x = t_x/t_0 = 1/cos(theta)` -> a wavelet of
  length T at offset x occupies T/cos(theta) after NMO [D] (classical; Dunkin & Levin 1973 [M]).
* Dip phi: K stays normal to the reflector, so along the normal the stretch is 1/cos(theta); on a
  vertical trace an extra 1/cos(phi) appears. Toxopeus et al. (2008): "with increasing geologic
  dip angle, the wavelets of the simulated migration images are stretched ... The stretch amounts
  to 1/cos(angle of geologic dip) ... at a 60 deg geologic dip ... a wavelet that is twice as long"
  [P p. T5]. Tygel, Schleicher & Hubral (1994, Geophysics 59, 1561-1569) give the general
  depth-migration pulse stretch [S: title/biblio only; content M: stretch v/(2 cos theta cos beta)
  in depth, consistent with the above].
* When to apply: one wavelet for all angles (theoretical, or a near-stack wavelet used for far
  stacks) -> apply. Wavelets extracted from each real angle stack already contain stretch,
  residual moveout and offset-dependent absorption -> do not apply. Engine: wavelet per stack +
  explicit stretch flag. seismic-forward: angle mode no stretch; offset mode physical NMO stretch
  [P manual "NMO stretch"].

### 2.3 Time-depth conversion and the column

* Per column (i, j): top/base depth of each cell at the column centre = mean of the four ZCORN
  values of the top / base face. dz_k = z_base,k - z_top,k. Interface k = top face of cell k.
* Two-way time: `tau_top,0 = t_ref(i, j)` (overburden, below); `tau_base,k = tau_top,k +
  2 dz_k / Vp_k`; next top = this base plus `2 gap / Vp_fill` if a gap exists (fill medium
  explicit; flag it). seismic-forward: `twt(k) = twt(k-1) + 2000 (z(k) - z(k-1))/vp(k)` (ms) from a
  top-time constant (default 1000 ms) or surface at the top of the grid [P manual "Theory",
  `<top-time>`].
* Overburden: t_ref from (a) a top-reservoir time surface (matches real data; fmu-sim2seis uses
  this [P config `top-time-surface`]), (b) an average velocity, (c) an overburden velocity model.
  Keep it fixed across time steps unless geomechanical overburden time shifts are modelled
  (R-factor, Hatchell & Bourne 2005 [M]) - outside a flow grid.
* Inactive cells (ACTNUM = 0): background value, nearest active cell above/below, or a user
  background array. A constant default creates reflections at every active/inactive boundary;
  copying creates none. seismic-forward 5.0: overburden/reservoir/underburden defaults or copy of
  the nearest defined cell, chosen per part of the column [P manual "Filling of empty cells",
  release notes 5.0]. Make it explicit; the default should not invent contrasts (copy), with a
  background model as the realistic option.
* Zero-/near-zero-thickness cells: no time, two coincident interfaces. For ln-linear forms the two
  coefficients add exactly; for exact Zoeppritz they do not [D]. Remove dz < eps before reflectivity
  (seismic-forward: 0.1 m default, the cell takes the value of the cell above [P]).
* Negative thickness / overlaps (reverse faults, bad ZCORN): report and clamp (seismic-forward
  writes `negative_dz_points.rxat`, optional zeroing [P]).
* Above/below the grid: default (cap-rock) values produce a top-reservoir reflection - realistic
  only if the values are; copying the first/last cell produces none. seismic-forward 5.0 changed
  its defaults because of "artificial contrasts in the overburden and underburden" [P release
  notes 5.0].
* Lateral lattice: per-column traces need nothing. For a seismic lattice seismic-forward
  interpolates each layer's top/base depth (Delaunay triangles over cell centre points, or corner
  points) and the properties to the lattice, then models one trace per node [P manual "Resampling
  of depth"/"of elastic parameters"]. Interpolating surfaces and properties (not traces) keeps
  thin-layer timing exact.

### 2.4 What 1D primaries-only convolution neglects

* Transmission losses (two-way factor prod(1 - R_i^2) at normal incidence), internal multiples,
  mode conversions, geometric spreading, Q, anisotropy, and all lateral effects (diffraction,
  limited illumination, focusing) [M]. In a workflow calibrated with a wavelet extracted at the
  reservoir, spreading, overburden transmission and overburden Q are absorbed in the wavelet scale
  [M]. Inside the reservoir (|R| ~ 0.02-0.1, ~100 interfaces) transmission loss is a few percent
  and short-period multiples act as a small apparent attenuation and delay (O'Doherty & Anstey
  1971) [M]; strong contrasts (coal, carbonate stringers, gas caps with |R| > 0.15) make them
  significant - a 1D full-wave (reflectivity / Kennett) code is the cross-check [M].
* Published comparison: 2D pre-stack elastic finite-difference vs 1D convolution over the flow
  model of a West of Shetland turbidite reservoir: "with the appropriate parameterization for 1D
  convolution, the differences in 3D and 4D seismic responses ... are negligible"; FD "does not
  offer any tangible benefit in our target-oriented case" [S: abstract of Amini, MacBeth & Shams
  2020, Geophysical Prospecting 68(5), doi 10.1111/1365-2478.12936].
* Lateral effects are what the PSF method adds.

---

## 3. PSF / simulated-PSDM modelling

### 3.1 Concept and published definitions

* The PSDM image of a point scatterer in a smooth background is the point-spread function (PSF);
  its 3D Fourier transform (the resolution function) is non-zero only at the scattering
  wavenumbers K covered by survey and overburden. "Resolution functions (RF) are thus obtained ...
  simply affecting a constant value at each K, possibly with some weighting factors conditioned by
  the GF. After (F)FT we get a spatial image ... Point-Spread Functions"; a filter for reflectors
  rather than isolated scatterers is a "Reflector-Spread Function" (Gelius et al. 2002) [P: US
  7,376,539 B2 col. 8 l. 43-51, col. 3 def. RSF].
* K: `K(r) = k_g(r) - k_s(r)`, `k(r) = omega/V(r) u_hat(r)`; "V(r) can be different for k_g and k_s"
  (P-S); the opposite sign convention is "as valid" [P: patent col. 7 eq. 1, col. 14]. The polar
  radius of K "is dependent on the angular frequency omega and the incident angle theta ... If
  reflected energy is attached to this incident/scattered wavenumber couple, K is normal to the
  reflector" [P col. 8 l. 1-7]. Explicitly `|K| = 2 omega cos(theta)/V` for PP in a locally
  homogeneous background [D].
* Simulated PSDM ("SimPLI"): take the FFT of the target structure (a regular grid of
  "reflectivity, for example as defined for AVO-AVA analyses with angle-dependency", or the Born
  object function), multiply by the K-filter (survey, background model, wave phases, reflection
  angle, wavelet), inverse FFT [P col. 10 l. 57-64, col. 12 l. 13-27, col. 14 l. 40-47]. For AVO
  "it would be more correct to extract the K/omega as constant reflection-angle set (or a range of
  angles) in order to apply them separately to the corresponding target structures" [P col. 11
  l. 52-58]. Amplitudes (spreading, transmission loss) "could be accounted for" to simulate
  non-amplitude-preserving PSDM [P col. 11 l. 61 - col. 12 l. 1].
* Toxopeus et al. (2008): the spatial-resolution filter C = M L (migration of modelled data for a
  unit scatterer) decomposes into an **angle filter A** (pass/stop between the minimum and maximum
  angles of wave propagation, from ray tracing, local plane-wave analysis, or the combined
  operator) and a **band-limitation filter B** ("circular and contains the spectrum of the wavelet
  along its radius"), C = B A; the omega axis "scaled with half the velocity" maps lines of
  constant omega onto circles (Stolt) [P p. T3]. Horizontal resolution `lambda / [2 (sin phi2 -
  sin phi1)]`, lambda = c/f_max (8 m for +-70 deg, 2000 m/s, 70 Hz); vertical lambda/4 [P p. T5].
  Dips outside the aperture are not imaged (75 deg with a +-70 deg filter) [P p. T5]. Their filters
  come from one-way wave-equation Green's functions, common-offset modelling and migration; "because
  information on the incidence angle is needed to compute the reflectivity grid properly,
  additional ray tracing is needed" [P p. T4].
* Wave-equation PSFs: Duarte, Riffault & Douma (2017) compute PSFs as columns of the Hessian
  M*M (two-way modelling + RTM, Fletcher et al. 2012 sparse-scatterer trick) and interpolate PSFs
  between a sparse grid of scatterers (non-stationary); the 4D image update is local:
  `r_hat_1 = r_hat_0 + sum_j Delta r_j P_ij` [P: SBGF 2017, eqs. 3-6].
* NORSAR's 4D use: "3D convolution is almost as efficient as 1D convolution but integrates
  illumination and resolution effects"; time-lapse feasibility with 3D PSF convolution
  (Zuhlsdorff, Kaschwich, Lecomte, FORCE 2018) [S: slides].

### 3.2 Normalisation (what makes a flat reflector image with peak r x wavelet)

Not stated explicitly in the sources I could read; derived [D] and checked [N]:

* Define the filter on the image wavenumber directly: `H(K) = W_z(|K|) A(K_hat)`, with W_z the
  spectrum of the depth wavelet `w_z(z) = w(2 z cos(theta)/v)` (zero-phase case; for a phased
  wavelet use `W_z(|K| sgn(K_z))` with the appropriate Hermitian extension). A flat sheet
  `r delta(z - z0)` has its spectrum on K_x = K_y = 0, where H = W_z, so the image is exactly
  `r w_z(z - z0)`: peak r, the 1D result with angle stretch.
* If H is written as `W(omega(K))` (the time wavelet spectrum at `omega = |K| v/(2 cos theta)`),
  multiply by the Jacobian `d omega/d|K| = v/(2 cos theta)` (per unit of the FT convention) to
  keep the peak at r; in vertical time this is design.md's `W(f_tau/(cos theta cos phi))/(cos theta
  cos phi)` [D].
* Discrete check [N]: 2D, v = 3000 m/s, 30 Hz Ricker, dx = dz = 2 m, aperture 70 deg + 5 deg
  taper: flat reflector r = 0.1 -> vertical trace equals `r w_z` to 1.2e-7.

### 3.3 Reflectivity grid and dipping reflectors

* Published practice: reflectivity "as defined for AVO-AVA analyses with angle-dependency" on a
  regular grid [P patent col. 12]; a "normal-incidence reflectivity model" (Toxopeus, synthetic) and
  a "normal-incidence reflectivity grid ... derived from the modeling velocity and density models"
  [P Toxopeus pp. T5, T8]; reflectivity at a given incident angle for each reflection-angle filter
  [P patent col. 11]. How the contrast is taken (vertical neighbour vs along the normal) is not
  stated in what I read.
* Vertical differences between vertically adjacent cells sample the vertical derivative. For a
  planar step of dip phi, the vertical derivative is cos(phi) times the normal derivative, and the
  PSF images along K (the normal) [D]. Check [N] (same 2D setup as 3.2, vertical-difference spikes
  with sub-sample linear split): peak on the vertical trace = 0.1000 / 0.0959 / 0.0861 / 0.0707 /
  0.0499 for dips 0 / 15 / 30 / 45 / 60 deg = r cos(phi) to < 0.7 %; trace = `r cos(phi)
  w(2 (z - z0) cos(phi)/v)` to <= 7e-4 (peak 0.1). With the filter multiplied by `1/cos(dip_K)`
  the peaks are 0.1000 / 0.0993 / 0.0994 / 0.1000 / 0.0998 (r to < 0.7 %).
* So: design.md 7.2's `1/cos(phi)` "dip correction" is right for vertical-difference reflectivity;
  10 deg dip -> 1.5 %, 30 deg -> 13 %, 60 deg -> 50 % without it.
* Disagreement to note: Toxopeus et al. say that on their trace "the peak and trough values
  correspond to the reflectivity values" for dips 0-60 deg and only the stretch changes [P p. T5].
  That holds if the reflectivity model's spikes are the normal-incidence contrast per unit normal
  length (e.g. rasterised with vertical thickness 1/cos(phi)), not if they are vertical
  differences. Their construction is not described in what I read. Recommendation: keep the
  correction on by default, documented, with "off" for comparison.
* Angle at dipping interfaces: in the PSF method theta is the reflection angle relative to the
  local normal (K-sets per reflection angle). Using the vertical-incidence stack angle for a
  dipping interface is an approximation of the same order as the dip correction; for corner-point
  reservoir dips (< 10-15 deg) it is small [D].
* Pinch-outs/faults: the PSF smears lateral terminations over the lateral resolution (Toxopeus'
  8 m and 20 m gaps: the 8 m gap almost smeared with a +-70 deg aperture [P p. T5]).

### 3.4 Stationary vs non-stationary; depth vs time; background velocity

* Published practice is depth domain and locally stationary: one K-filter per "GF-node", the local
  image valid around it, global images by merging local images with interpolation; "K
  distributions are spatial-variant ... an approximation is made when using the same K-filter for
  the whole simulated local image" [P patent col. 12 l. 28-43]. Toxopeus: "limited numbers of
  spatial-resolution filters are computed and are assumed to be constant around the scatterer
  positions" [P p. T3]. Duarte et al.: sparse PSFs interpolated to every point [P].
* Time output: Toxopeus convert the PSF-filtered depth image to time with a linear depth-to-time
  conversion [P p. T7, fig. captions]. design.md's vertical-time formulation is equivalent for a
  locally constant v, and in 1D it equals "PSDM with the true velocities, converted to time with the
  same velocities": the depth wavelet `w(2 z cos(theta)/v_local)` becomes `w(t cos(theta))` in time,
  independent of v [D]. Only the dip <-> lateral-wavenumber mapping uses v_ref: a local velocity
  differing by 15 % changes the effective aperture `tan(phi_max)` by 15 % - a second-order effect
  on the image [D].
* Background velocity: the macro-model used for migration (smooth); in a target-oriented
  sim2seis study a smooth/average reservoir-interval velocity, fixed across time steps and
  realisations (same "migration velocity" for base and monitors) [P patent col. 9 l. 50-56 on the
  macro-model; recommendation D].
* Overburden/acquisition illumination (A as a function of dip azimuth, holes) is where PSFs beat
  1D; with a plain dip cone A, the PSF adds lateral resolution and dip limitation only.

### 3.5 Validation reported

* Patent: near- and far-offset simulated local images vs Kirchhoff (diffraction stack) PSDM of
  synthetic data on a Gullfaks model "show that the simulation process ... gives correct results";
  "a new simulated section is obtained every 20 s" (2003 hardware, 2D) [P col. 13 l. 1-24].
* Toxopeus et al.: their filters are made by one-way modelling + migration of a unit scatterer and
  reproduce that combined operator (C = B A, their Figs. 2-3); 2D dipping-reflector comparison of
  1D convolution vs PSF filtering; a real-data case where horizontal smearing explains the
  karst-collapse expression; simulated 1D inversion shows "large phase and amplitude errors, especially for layers dipping more than
  approximately 25 deg, matching ... the reference data" [P pp. T5-T10].
* Duarte et al. 2017: RTM image vs 1D convolution vs PSF modelling, amplitude along a thin
  reservoir - PSF follows the RTM illumination variations, 1D does not; PSF interpolation errors
  small (RMS %, figure) [P].
* Jensen et al. 2021 (Geophysical Prospecting 69(8-9), 1571-1590, open access): analytical wave-
  and ray-based PSFs in homogeneous media; on the BP Statics benchmark subsection "both wave- and
  ray-based approaches accurately model illumination, resolution and amplitude effects observed in
  the reverse time-migrated image" [S: abstract]. No quantitative error numbers available to me.
* Lecomte et al. 2015/2016, Lubrano-Lavadera et al.: applications (fold-thrust structures,
  outcrop-based models, faults at reservoir-seal interfaces) [S: abstracts]; Jensen et al. 2021
  (Interpretation, paleokarst): PSF convolution at a cost "equivalent to conventional repeated 1D
  convolution" [S].

### 3.6 What a 3D PSF looks like for typical numbers; lattice needed

* Largest lateral wavenumber: `k_h,max = (4 pi f_max cos(theta)/v) sin(phi_max)`; Nyquist pi/dx
  -> `dx <= v / (4 f_max cos(theta) sin(phi_max))` [D]. For a 30 Hz Ricker the amplitude spectrum
  is 3.3 % of peak at 75 Hz, 0.3 % at 90 Hz [N, formula in 2.1]; with f_max = 75 Hz and theta = 0:

  | phi_max | v = 2500 | v = 3000 | v = 3500 |
  |---|---|---|---|
  | 30 deg | 16.7 m | 20.0 m | 23.3 m |
  | 45 deg | 11.8 m | 14.1 m | 16.5 m |
  | 60 deg | 9.6 m | 11.5 m | 13.5 m |

  (seismic bins are 12.5-25 m; simulation cells 50-100 m -> refine laterally 4-8x for PSF.)
* Computed 3D PSF [N] (30 Hz Ricker, v = 3000 m/s, zero-phase, cone aperture + 5 deg taper,
  dx = 6.25 m, dz = 2 m; lateral numbers quantised to 6.25 m):

  | theta | phi_max | lateral FWHM | first lateral zero | lateral extent to 1 % | largest lateral side lobe |
  |---|---|---|---|---|---|
  | 0 | 30 | 44 m | 50 m | 138 m | -1.6 % |
  | 0 | 45 | 31 m | 38 m | 100 m | -2.1 % |
  | 0 | 60 | 19 m | 31 m | 88 m | -3.1 % |
  | 30 | 45 | 31 m | 44 m | 112 m | -2.2 % |

  The vertical profile of a point-scatterer PSF is sharper than the flat-reflector wavelet
  (3D solid-angle weighting ~|K|^2); the flat-reflector image is the 1D (stretched) wavelet
  (3.2). Lateral padding of ~1 PSF extent (100-150 m) each side avoids FFT wrap-around.

---

## 4. Industry / open-source practice

### 4.1 Equinor seismic-forward (github.com/equinor/seismic-forward; manual v5.0, src/)

[P: doc/UserManual.md and src/*.cpp, read at the default-branch HEAD]

* Input: Eclipse grid (GRDECL/EGRID) with Vp, Vs, rho; XML job. Output SEG-Y and STORM in time,
  depth and "time-shifted" time; reflection coefficients, TWT, Vrms, elastic parameters.
* Grid -> traces: each layer's top/base depth resampled to a regular lattice (default 25 m; or
  from a SEG-Y layout, or a surface) by Delaunay triangles over cell centre points (default) or
  corner points; same triangulation for all layers (v4.3) to limit negative thicknesses; elastic
  parameters likewise at top and base of cells; undefined lattice cells filled by vertical
  interpolation, edges by mirroring. One trace per lattice node.
* Reflectivity: linearised (Stolt & Weglein / Shuey 3-term) PP, optional PS. No exact Zoeppritz.
* Time: top-time constant (default 1000 ms) or surface at the top of the grid, then cell by cell
  with Vp; padding half a wavelet above/below (factor adjustable).
* Convolution: `seis(t) = sum_k c(k) w[twt(k) - t]` at each output sample: exact placement, but
  the argument is reversed relative to `w(t - twt(k))`. With `time_vector[i] = dt (i -
  sample_number_peak)` and `FindWaveletPoint(twtx_kk - t)` [P src/wavelet.cpp `FillTimeVector`,
  `FindWaveletPoint`; src/seismic_forward.cpp `SeisConvolution`], a non-symmetric wavelet read from
  file is applied time-reversed (phase +phi becomes -phi). Harmless for Ricker/zero-phase; an
  apparent defect otherwise (no compensating reversal found on reading the reader code). O(n_t x
  n_k) loop per trace with a distance test.
* Wavelet: Ricker analytic; file wavelets (Landmark ASCII) FFT-resampled to ~1 ms and linearly
  interpolated (0.66 % peak error [N]); peak = time zero unless `zero-time-from-header`; length
  where |w| >= 0.001 max (changed from 0.01, which "gave noise in 4D data", v4.3); scale factor.
* Angles: `theta-0, dtheta, theta-max`, constant down the trace, no stretch. Offset mode
  (`nmo-stretch`): Vrms with a water layer (seafloor depth, water velocity), straight-ray angle
  `theta = atan(x/(v_rms T0))`, events at `T_x = sqrt(T0^2 + x^2/v_rms^2)`, NMO correction by
  cubic-spline resampling (NMO stretch produced physically). `offset-without-stretch` uses
  offset-dependent angles at T0.
* Empty cells: overburden/reservoir/underburden defaults or nearest defined cell (v5.0); cells
  thinner than `zero-thickness-limit` (0.1 m) take the value of the cell above; negative dz
  reported, optionally zeroed.
* Depth output: time traces interpolated (cubic spline) at the times of depth samples from the
  model's own depth-TWT relation. "Time-shift" output: each vintage resampled onto a supplied base
  TWT cube (`timeshift-twt`) layer by layer, i.e. aligned to the base [P manual "Depth conversion
  and time shifts", `<seismic-timeshift>`].
* Noise: white noise on traces or on reflectivity. Speed: threads, traces-in-memory buffer.
* Weak points for our purpose: linear R only; reversed wavelet argument; 1 ms linear wavelet
  interpolation (systematic in 4D differences); O(n_t n_k) inner loop; angle mode without stretch
  (fine with per-stack wavelets).

### 4.2 Equinor fmu-sim2seis (github.com/equinor/fmu-sim2seis @ b3531f9, 2026-12-02)

[P: src/fmu/sim2seis/seismic_fwd/*.py, tests/data/sim2seis/model/*.xml]

* ERT/FMU workflow wrapping seismic-forward (pip `seismic-forward`): per date, a PEM GRDECL is
  copied to `pem.grdecl` and seismic-forward runs one XML per stack (near/far/full). For the first
  date `model_file_twt.xml` writes the base TWT cube; monitors use it via `timeshift-twt` ("import
  twt from base survey, and use this as twt also for monitor").
* Example settings: offset mode with NMO stretch (0-2000 m step 400, or 0-1000 m step 200 for the
  TWT run), Ricker 30 Hz, defaults Vp/Vs/rho top 2000/1100/2300, mid 2240/890/2240, bottom
  3000/890/2240, zero-thickness limit 0.1 m, negative dz removed, lattice from a SEG-Y layout,
  dz = 4 m, dt = 4 ms, top-time surface.
* Depth cubes are converted to time with `fmu.tools.DomainConversion` built from interpreted
  time/depth horizon pairs, the same for all dates; 4D differences in depth and in time by
  subtraction. Reading of the code: since each vintage's depth image uses its own velocities and
  the time conversion is fixed, the converted time cubes carry no reservoir-induced time shifts
  (consistent with comparing to aligned/warped 4D data). Not run here - a reading of the flow.

### 4.3 Other tools

* pylops `PoststackLinearModelling`/`PrestackLinearModelling`: `d = w * d ln m/dt` on the sample
  grid (factor 1/2 in the wavelet), linear AVO (A&R, Fatti, PS) with a background Vs/Vp; inherently
  sample-aligned, no stretch [P poststack.py docstring; avo.py]. Useful as an independent check of
  linear forms on sample-aligned models only.
* bruges: AVO equations (1.3), wavelets, `reflectivity()` on sampled logs (sample-aligned, half
  sample early) [P code]. Convolution helpers sample-aligned [M].
* geomodeller/sim2seis (GitHub): a notebook demo of 1D convolution with random properties [P repo
  README] - not a reference.
* OPM / ResInsight: no seismic forward modelling found [M; not searched in depth].
* Commercial: NORSAR SeisRoX (PSF convolution) [S]; RokDoc, Hampson-Russell, Petrel - 1D
  convolution with Zoeppritz/linear options [M].

---

## 5. Verification

* Zoeppritz: Table 1.4 values; explicit vs BC solve on random media/angles and both branches
  (Appendix A); continuity at the critical angle; identical media -> 0; sign flip on swapping
  media at normal incidence; bruges case B (-0.112236 at 40 deg).
* Post-critical phase: time-domain `Re R w + Im R H[w]` = FFT route with conj(R) (3e-16) [N]; and
  the physics: with Im q > 0 (A&R) the transmitted field decays with depth.
* Thin bed / wedge with a Ricker of peak frequency f_p [N]:
  * opposite-polarity wedge (+r top, -r base): composite peak amplitude maximal at two-way
    thickness `sqrt(3/2)/(pi f_p) = 0.389848/f_p` (= 1/(2.565 f_p) = the Ricker peak-to-trough
    time), amplitude 1.446260 r;
  * apparent (peak-to-trough) thickness: 0.3368/f_p at Delta = 0.1/f_p, 0.3458 at 0.2, 0.3631 at
    0.3, 0.3899 at 0.39, 0.4176 at 0.45, 0.4498 at 0.5, 0.5475 at 0.6, 0.7902 at 0.8 (all x 1/f_p):
    it never goes below ~0.336/f_p and equals the true thickness only from ~0.39/f_p;
  * thin-bed limit (Widess): amplitude -> r Delta max|w'| = 6.1317 f_p r Delta;
  * same-polarity wedge: amplitude maximal at zero thickness (2 r).
  Kallweit & Wood (1982) and the "lambda/4 tuning" rule [S: secondary descriptions]; the exact
  numbers above are what a test should check. (A sometimes quoted `1/(2.31 f_p)` could not be
  confirmed and does not match the exact Ricker value.)
* 4D: one reflector shifted by tau = 0.01-2 ms; modelled difference = `w(t - t0 - tau) - w(t -
  t0)` to table accuracy; time-shift recovered by cross-correlation to < 1 % for tau >= 0.1 ms.
* Asymmetric wavelet (90-deg rotated Ricker or minimum phase) on one spike: output must be
  `w(t - tau)`, not `w(tau - t)`.
* Angle stack: n_q convergence (mean over sub-angles vs dense reference).
* PSF: flat reflector = 1D with stretch (1e-6); laterally invariant model = 1D; H independent of
  K_h = 1D for any model; dipping plane = `r w(cos theta cos phi (tau - tau0))` with dip correction
  or `r cos(phi) ...` without (3.3 numbers); dips beyond aperture + taper -> ~0; point scatterer
  -> spectrum confined to the cone; lateral sampling warning when k_h,max > pi/dx.
* Independent cross-checks: bruges/pylops for pre-critical exact and linear forms; pylops
  post-stack operator for sample-aligned models; seismic-forward (pip `seismic-forward`) on a small
  GRDECL with symmetric wavelets and linear reflectivity for end-to-end geometry/time checks.

## 6. Performance

* Measured here (4 threads, Numba 0.68, numpy 2.5) [N]:
  * exact-placement 1D kernel (prange over traces; per interface a 32-tap window from a 64x
    oversampled table, linear interpolation): 1e5 traces x 100 interfaces in 0.35 s =
    2.9e7 interface-evaluations/s (float64; float32 slower in this naive kernel - casting);
  * exact Zoeppritz, Numba real kernel: 2.6e8 evaluations/s; numpy complex: 1.4e6/s (1 thread).
* Budget: N_eval = traces x interfaces x stacks x steps x realisations. Typical 1e5 x 100 x 3 x 10
  x 10 = 3e9 -> ~100 s on 4 cores; largest 1e6 x 300 x 3 x 10 x 100 = 9e11 -> ~9e3 s on 4 cores,
  ~2.5 h on 16 - so for the large end: (i) only traces/intervals whose properties changed need
  recomputing between time steps (overburden, inactive and unswept cells do not change; but all
  interfaces below a velocity change move in time); (ii) one convolution per stack (average R over
  sub-angles first when the wavelet is shared); (iii) float32 output, write streaming;
  (iv) frequency-domain DTFT costs N_interfaces x N_freq complex exponentials per trace (100-300 in
  band) - no cheaper than ~32 taps in time; use only for PSF.
* PSF: per batch element and angle, D(f_j) by DTFT per trace (as 1D), FFT2 over (x, y) for each
  f_j in the band (J ~ f_max T, e.g. 80-150), multiply, inverse. 1000 x 1000 lattice, J = 100:
  ~100 x 5 N log2 N = 1e10 flop ~ seconds with `scipy.fft` workers; 3000 cubes (3 x 10 x 100)
  ~ hours on 16 cores; complex64 halves memory (1e6 x 100 x 8 B = 0.8 GB per cube in flight).
  Published: SimPLI "a new simulated section is obtained every 20 s" (2D, 2003) [P patent];
  "almost as efficient as 1D convolution" [S]; Jensen et al. 2021: cost "equivalent to
  conventional repeated 1D convolution" [S].

---

## 7. References

Primary sources read (at least the cited parts):

* US 7,376,539 B2 (Lecomte, NORSAR, 2008) "Method for simulating local prestack depth migrated
  seismic images", https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7376539 (cols.
  3-14 read).
* Toxopeus, G., Thorbecke, J., Wapenaar, K., Petersen, S., Slob, E., Fokkema, J. (2008) Simulating
  migrated and inverted seismic data by filtering a geologic model. Geophysics 73(2), T1-T10,
  doi 10.1190/1.2827875; https://repository.tudelft.nl/file/File_d178f8a1-7c39-4e8e-b139-51caab515702
* Duarte, W. S., Riffault, D., Douma, H. (2017) Efficient wave-equation-based forward modeling of
  time-lapse post-stack seismic images with illumination variations. 15th SBGf Congress.
  https://sbgf.org.br/mysbgf/eventos/expanded_abstracts/15th_CISBGf/Efficient%20wave-equation-based%20forward%20modeling%20of%20time-lapse%20post-stack%20seismic%20images%20with%20illumination%20variations.pdf
* Equinor seismic-forward, https://github.com/equinor/seismic-forward (doc/UserManual.md v5.0, src/).
* Equinor fmu-sim2seis, https://github.com/equinor/fmu-sim2seis (commit b3531f9).
* bruges 0.5.4, https://github.com/agilescientific/bruges (commit 905fe4f, 2023-12-19).
* pylops 2.9.0, https://github.com/PyLops/pylops (commit b0db70a, 2026-12-09).

Abstracts / slides / excerpts only [S]:

* Jensen, K., et al. (2021) Point-spread function convolution to simulate prestack depth migrated
  images: A validation study. Geophysical Prospecting 69(8-9), 1571-1590, doi
  10.1111/1365-2478.13132 (open access, CC-BY; https://hdl.handle.net/11250/2837854).
* Jensen, K., Johansen, M. K., Lecomte, I., Janson, X., Tveranger, J., Kaschwich, T. (2021)
  Paleokarst reservoirs ... point-spread-function-based convolution modeling. Interpretation,
  doi 10.1190/INT-2020-0130.1.
* Lecomte, I., Lubrano-Lavadera, P., Anell, I., Buckley, S. J., Schmid, D. W., Heeremans, M.
  (2015) Ray-based seismic modeling of geologic models ... Interpretation 3(4), SAC71-SAC89,
  doi 10.1190/INT-2015-0061.1.
* Lecomte, I., Lubrano-Lavadera, P., Anell, I., Buckley, S. J., Eide, C. H., Grippa, A., Mascolo,
  V., Kjoberg, S. (2016) 2(3)D convolution modelling of complex geological targets -
  beyond 1D convolution. First Break 34(5), 99-107.
* Zuhlsdorff, L., Kaschwich, T., Lecomte, I. (2018) 4D seismic simulation using 3D convolution and
  point-spread functions. FORCE seminar, https://sodir.no/globalassets/2-force/2019/bilder-og-illustrasjoner/seminars/previous-seminars/30-years-of-4d-seismic-on-the-ncs/force_2018_zuehlsdorff.pdf
* Amini, H., MacBeth, C., Shams, A. (2020) Seismic modelling for reservoir studies: a comparison
  between convolutional and full-waveform methods for a deep-water turbidite sandstone reservoir.
  Geophysical Prospecting 68(5), doi 10.1111/1365-2478.12936.
* Revelo-Obando, B., Blacquiere, G. (2021) Acquisition geometry analysis with point-spread
  functions. Geophysical Prospecting 69(8-9), 1606-1624 (downloaded, not used in detail).

Not read; cited from memory [M]:

* Aki, K., Richards, P. G. (1980/2002) Quantitative Seismology, ch. 5 (eqs. 5.39-5.44).
* Gelius, L.-J., Lecomte, I., Tabti, H. (2002) Analysis of the resolution function in seismic
  prestack depth imaging. Geophysical Prospecting 50, 505-515, doi 10.1046/j.1365-2478.2002.00331.x.
* Lecomte, I. (2008) Resolution and illumination analyses in PSDM: a ray-based approach. The
  Leading Edge 27(5), 650-663.
* Tygel, M., Schleicher, J., Hubral, P. (1994) Pulse distortion in depth migration. Geophysics 59,
  1561-1569.
* Shuey, R. T. (1985) Geophysics 50(4), 609-614. Fatti, J. L., et al. (1994) Geophysics 59(9),
  1362-1376. Ostrander, W. J. (1984) Geophysics 49(10), 1637-1648. Widess, M. B. (1973) Geophysics
  38(6), 1176-1180. Kallweit, R. S., Wood, L. C. (1982) Geophysics 47(7), 1035-1046. Dunkin, J. W.,
  Levin, F. K. (1973) Geophysics 38, 635-642. O'Doherty, R. F., Anstey, N. A. (1971) Geophysical
  Prospecting 19, 430-458. Hatchell, P., Bourne, S. (2005) The Leading Edge 24, 1222-1225.
  Fletcher, R. P., et al. (2012) SEG abstracts (PSF sparse-scatterer Hessian).

---

## Appendix A. Numerical checks (how the [N] numbers were made)

Environment: `/home/user/AppRepo/.venv` (Python 3.13, numpy 2.5.5, scipy 1.18.1, numba 0.68.1;
bruges 0.5.4 and pylops 2.9.0 installed for cross-checks, plus `setuptools<80` for bruges' import).
Scripts lived in the session scratchpad (not kept); the oracle code needed by tests is below.
The A.1 code was re-run from this file against the explicit form on 3000 random media, angles
(0-89 deg) and both branches: max |difference| 1.5e-15.

A.1 Boundary-condition solve (independent oracle for R_PP; `sign=+1` = A&R branch):

```python
import numpy as np
def q(v, p, sign=+1):            # vertical slowness, evanescent branch Im q = sign * |.|
    x = 1.0 / v**2 - p**2
    return np.sqrt(x + 0j) if x >= 0 else sign * 1j * np.sqrt(-x)
def rpp_bc(a1, b1, r1, a2, b2, r2, th1, sign=+1):
    p = np.sin(th1) / a1
    qa1, qb1, qa2, qb2 = q(a1, p, sign), q(b1, p, sign), q(a2, p, sign), q(b2, p, sign)
    l1, m1, l2, m2 = r1*(a1**2-2*b1**2), r1*b1**2, r2*(a2**2-2*b2**2), r2*b2**2
    def wave(ux, uz, qz, lam, mu):  # [u_x, u_z, s_xz, s_zz] / (i omega)
        return np.array([ux, uz, mu*(p*uz + qz*ux), lam*p*ux + (lam+2*mu)*qz*uz])
    inc = wave(a1*p,  a1*qa1,  qa1, l1, m1)
    Rp  = wave(a1*p, -a1*qa1, -qa1, l1, m1)
    Rs  = wave(b1*qb1, b1*p,  -qb1, l1, m1)
    Tp  = wave(a2*p,  a2*qa2,  qa2, l2, m2)
    Ts  = wave(b2*qb2, -b2*p,  qb2, l2, m2)
    return np.linalg.solve(np.column_stack([Rp, Rs, -Tp, -Ts]), -inc)[0]
```

A.2 Other checks (method; results quoted in the text): linear forms vs bruges/pylops (1.3, 1.4);
FFT-with-conj(R) vs `Re R w + Im R imag(hilbert(w))` (1.2); wavelet-table interpolation errors and
snapping (2.1); Ricker wedge by dense evaluation (step 1e-5/f_p) and bounded scalar optimisation
of the peak amplitude (5); 2D PSF dip check with `np.fft.fft2`, 2048 x 1024 at 2 m, lateral
sin^2 edge taper (3.2, 3.3); 3D PSF on 160 x 160 x 256 at 6.25/6.25/2 m (3.6); Numba kernels for
the 1D convolution and the Zoeppritz throughput (6).
