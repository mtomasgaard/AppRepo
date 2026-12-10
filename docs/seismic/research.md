# Seismic forward modelling - research notes

Status: draft 1 (2026-12-10). Written for the design and implementation of `logatlas/seismic`
(grid of Vp, Vs, rho per corner-point cell, batch dims for time steps and realisations -> angle
stacks in time and depth; methods "1d" and "psf"). Answers the open points of
`docs/seismic/design.md` section 11 (see 0.2).

Provenance tags used on every statement that matters:

* **[P: source, location]** - checked in a primary source I read in full or in the relevant part
  (paper, book page, or the source code of a tool).
* **[N]** - verified numerically in this work (scripts described in Appendix A; their outputs are
  quoted). Numbers marked [N] are safe to use as test oracles.
* **[S]** - secondary source read (review, documentation, web page, abstract only).
* **[M]** - from memory / general knowledge, not re-checked here. Treat as a hypothesis.

---

## 0. Executive summary

### 0.1 Recommendations (what the engine should do, and why)

1. **Reflectivity: exact P-P Zoeppritz by default**, explicit Aki & Richards form, complex
   arithmetic, evaluated at the incidence angle theta_1 in the upper medium of each interface.
   The explicit form agrees with an independent solve of the welded-interface boundary conditions
   to 4e-16, pre- and post-critical [N]. Linearised forms (Aki-Richards, Shuey 2/3, Fatti) as
   options only: they are 1-15 % off at 30-40 deg for typical shale/gas-sand contrasts [N] and
   meaningless beyond the critical angle. Sign: impedance increase downwards -> R > 0 [N].
2. **Post-critical:** compute R in A&R's convention (Im cos > 0 for evanescent waves, time factor
   exp(-i omega t)). With numpy's FFT convention multiply positive-frequency spectra by conj(R);
   in the time domain the reflected pulse is `Re(R) w(t) + Im(R) H[w](t)` with H the standard
   Hilbert transform (H[cos] = sin, `imag(scipy.signal.hilbert(w))`). Verified to 3e-16 [N].
   Note bruges returns conj(R_AR) post-critically and pylops returns NaN (real input) or silently
   drops the imaginary part (complex input) - neither can be used as the post-critical oracle [N].
3. **1D convolution: exact band-limited placement**, `s(t_n) = sum_k R_k w(t_n - tau_k)` with the
   wavelet evaluated at the exact non-sample-aligned delays from an oversampled table
   (linear interpolation from a table at <= dt/64, or cubic from <= dt/8; max error < 3e-5 of the
   peak for a 30 Hz Ricker [N]). Never snap reflectors to samples: for a 0.5 ms 4D time shift at
   4 ms sampling, snapping deletes a difference signal of 8.6 % of the peak amplitude [N].
   Equinor's seismic-forward does exact placement but linear interpolation of a 1 ms table
   (error 0.66 % of peak, comparable to the difference produced by a 0.04 ms shift) [P code + N].
4. **Angle stacks**: average traces over sub-angles inside the stack range (Gauss-Legendre or
   1-2 deg spacing); with a single wavelet for all sub-angles this is the same as averaging R and
   costs nothing extra in the convolution. Using only the mid angle is a documented
   approximation, not the default (non-linearity of R in theta; error grows with stack width).
5. **Angle stretch**: the vertical wavelet stretch of an angle-domain (migrated) image is
   `w_theta(t) = w(t cos theta)` with theta the half-opening (incidence) angle at the reflector
   [derivation in 2.2; NMO equivalent; to be cross-checked against Tygel et al. 1994 - see 2.2].
   Apply it when ONE wavelet is used for all angles; do not apply it when per-stack wavelets
   extracted from real angle stacks are used (they already contain it). seismic-forward applies
   no stretch in angle mode and a physical NMO stretch only in offset mode [P code].
6. **PSF method**: filter the reflectivity in the (k_x, k_y, k_z) [or (k_x, k_y, f)] domain with the
   resolution function `H(K) = W_z(|K|) * A(K)` where W_z is the depth-domain (stretched) wavelet
   spectrum and A the illumination aperture (dip cone, tapered); normalised so a flat reflector of
   coefficient r images as `r * w_z`. Requires a regular lateral lattice fine enough for the
   steepest illuminated dip (dx <= v / (4 f_max sin(phi_max)); 13-25 m for 60 Hz, 3000 m/s,
   30-45 deg) - coarser than that, the PSF is aliased. Vertical-difference reflectivity
   under-represents dipping reflectors by cos(phi); correct with 1/cos(phi) (see 3.3).
7. **Geometry**: one trace per (i, j) column for the "1d" method (exact, cheapest, directly
   comparable with grid properties); interpolate layer surfaces (not traces) to a regular lattice
   when a seismic lattice is wanted or for "psf". Remove zero-thickness cells before computing
   reflectivity (their interfaces coincide in time and the exact R does not add); fill inactive
   cells and the overburden/underburden explicitly (choices in 2.3); report gaps/overlaps.
8. **Performance**: the time-domain sum with a tabulated wavelet is the cheapest exact 1D
   formulation (cost ~ N_interfaces x wavelet taps per trace); reflectivity (Zoeppritz) is the
   other main cost and is independent of the wavelet. Numba parallel over traces. For PSF, FFT2
   over (x, y) per frequency slice restricted to the wavelet band (see 6).

### 0.2 Answers to design.md section 11

| Open point | Answer | Basis |
|---|---|---|
| Sign / convention of complex Zoeppritz and design 4.3 | design 2 and 4.3 are correct: A&R branch Im cos > 0; numpy positive frequencies use conj(R); `s = Re R w + Im R H[w]`, H[cos] = sin | [N] derivation + BC solve + FFT check |
| A&R angle: average vs incidence | A&R's formula uses the average angle in the 1/(2cos^2) term and p = sin(theta_1)/Vp1 in the beta^2 p^2 terms; bruges `akirichards` implements exactly that; bruges `shuey`/`fatti`, pylops `akirichards`/`fatti` and seismic-forward use the angle passed in (incidence or "the" angle) without averaging | [P code bruges, pylops, seismic-forward] |
| "Shuey 3-term is an exact rearrangement of A&R" (design 4.1) | Only if the K^2 sin^2 terms are evaluated as beta_bar^2 p^2 (not (beta_bar/alpha_bar)^2 sin^2 theta_bar). With theta_bar and K = beta_bar/alpha_bar it differs by up to 5e-4 at 40 deg (shale/gas sand). Make the test use the p-form or relax it | [N] |
| Stretch 1/cos(theta) | Yes for the half-opening angle theta at the reflector (depth migration, flat reflector; NMO in constant velocity). See 2.2 for dip | [N] derivation; primary check pending |
| PSF reflectivity / normalisation / dip correction / validation | see section 3 | |
| Ricker tuning thickness | opposite-polarity wedge: tuning two-way time = sqrt(3/2) / (pi f_p) = 0.38985 / f_p = 1 / (2.565 f_p), exactly the Ricker peak-to-side-lobe time; peak amplitude at tuning 1.4463 r | [N] |
| Reference AVO numbers | Table 1.4 | [N] |
| seismic-forward choices | section 4.1 | [P code + manual] |

---

## 1. P-P reflection coefficients

### 1.1 Exact Zoeppritz, explicit form

Aki & Richards (1980, 2002) eqs. 5.39-5.40 [M for the equation numbers; formula verified [N]].
Medium 1 above (incident side), medium 2 below; alpha = Vp, beta = Vs, rho = density;
`p = sin(i1) / alpha1` (horizontal slowness, conserved); i1 the P incidence angle in medium 1
measured from the interface normal; i2, j1, j2 the transmitted-P, reflected-S, transmitted-S
angles (Snell: sin i2 = p alpha2, sin j1 = p beta1, sin j2 = p beta2).

```
a = rho2 (1 - 2 beta2^2 p^2) - rho1 (1 - 2 beta1^2 p^2)
b = rho2 (1 - 2 beta2^2 p^2) + 2 rho1 beta1^2 p^2
c = rho1 (1 - 2 beta1^2 p^2) + 2 rho2 beta2^2 p^2
d = 2 (rho2 beta2^2 - rho1 beta1^2)
E = b cos(i1)/alpha1 + c cos(i2)/alpha2
F = b cos(j1)/beta1  + c cos(j2)/beta2
G = a - d cos(i1)/alpha1 cos(j2)/beta2
H = a - d cos(i2)/alpha2 cos(j1)/beta1
D = E F + G H p^2
R_PP = [ (b cos(i1)/alpha1 - c cos(i2)/alpha2) F - (a + d cos(i1)/alpha1 cos(j2)/beta2) H p^2 ] / D
```

* Compute the cosines from vertical slownesses, not from `arcsin`:
  `cos(x)/v = q = sqrt(1/v^2 - p^2)` with the branch in 1.2. This avoids complex arcsin branch
  ambiguity (bruges/pylops use `arcsin`, see 1.5).
* Normal incidence reduces to `R = (rho2 alpha2 - rho1 alpha1) / (rho2 alpha2 + rho1 alpha1)`:
  **an impedance increase downwards gives R > 0** [N: Ostrander-type case gives -0.167395 =
  (Z2 - Z1)/(Z2 + Z1) to 6 digits].
* Independent check [N]: I built the 4x4 system from scratch (plane waves
  `u = A d exp(i omega (p x +- q z - t))`, z down, P polarisation along the propagation direction,
  continuity of u_x, u_z, sigma_xz, sigma_zz at z = 0) and solved it numerically. Max |difference|
  to the explicit form over 0-60 deg for a soft and a hard (post-critical) interface: 4e-16, for
  both branch choices. bruges `zoeppritz_rpp`, bruges `scattering_matrix` and pylops
  `zoeppritz_pp` agree to the printed 5 digits pre-critically.
* Vs = 0 in a layer (fluid, e.g. water above the grid) makes j1 or j2 undefined but the formula
  stays finite as long as beta appears as beta^2 or cos(j)/beta = q_s (use the q form, q_s = sqrt(1/beta^2 - p^2) -> infinite for beta -> 0;
  handle a fluid layer with the fluid-solid formula or by a tiny Vs, e.g. 1 m/s, and test). For
  a reservoir grid this matters only if water is part of the column (not expected).

### 1.2 Post-critical angles and the phase of the reflected pulse

Vertical slowness `q = sqrt(1/v^2 - p^2)` becomes imaginary when `p v > 1`.

* A&R use the time factor exp(-i omega t) (plane wave exp[i omega (p x + q z - t)], z down). The
  transmitted (downgoing, z > 0) evanescent wave must decay, so for omega > 0 **Im q > 0**, i.e.
  `cos(i2) = + i sqrt(sin^2(i2) - 1)` [derived; consistent with A&R's choice as I remember it, M
  for the page]. For omega < 0 the conjugate (R(-omega) = conj R(omega), real signal).
* numpy synthesises with exp(+i 2 pi f t) (`np.fft.ifft`): numpy's positive frequency is A&R's
  negative frequency. Hence **multiply the positive-frequency wavelet spectrum by conj(R_AR)**, or
  equivalently evaluate the explicit formula with Im q < 0.
* Time domain: with R_AR = a + i b, `s(t) = a w(t) + b H[w](t)`, H the Hilbert transform with
  spectrum -i sgn(f) in numpy's convention (H[cos] = sin; `H[w] = imag(scipy.signal.hilbert(w))`).
  [N: FFT route vs this formula, 30 Hz Ricker, 45 deg post-critical, max diff 3e-16.]
* Example (hard interface 2500/1200/2.3 over 4000/2200/2.6, critical angle 38.68 deg) [N]:

| theta_1 (deg) | R_AR (A&R branch) | abs R | arg R_AR (deg) |
|---|---|---|---|
| 35 | 0.28397 | 0.28397 | 0 |
| 38.68 (critical) | 0.89401 | 0.89401 | 0 |
| 40 | 0.52374 - 0.66646 i | 0.84763 | -51.84 |
| 45 | -0.23938 - 0.63453 i | 0.67818 | -110.67 |
| 50 | -0.48735 - 0.40752 i | 0.63528 | -140.10 |
| 60 | -0.65976 - 0.15746 i | 0.67829 | -166.58 |

  |R| < 1 beyond the P critical angle here because transmitted S still carries energy
  (p beta2 < 1). The phase sign is the only thing that depends on the convention; a test must fix
  it via the decay requirement, not via a library.
* Sources disagree on presentation, not on physics: bruges returns `conj(R_AR)` post-critically
  (numpy's `arcsin` of a real > 1 complex argument yields cos with Im < 0) - which happens to be
  the value to use directly with numpy-convention positive frequencies [N]. pylops returns NaN for
  real inputs and, for complex inputs, casts the scattering matrix to float, dropping imaginary
  parts silently (`dtype="float"` in `zoeppritz_scattering`) [P code pylops @ b0db70a; N: 0.9057
  instead of 0.5237 - 0.6665 i at 40 deg].
* Practical relevance: critical angles below 40 deg need alpha2/alpha1 > 1.56 (e.g. shale over
  tight carbonate / cemented stringer, salt). Rare inside a clastic reservoir, possible at
  carbonate stringers and at the base of a model with a hard underburden.

### 1.3 Linearised forms

All use Delta x = x2 - x1 and arithmetic means x_bar = (x1 + x2)/2 of the two media.

* **Aki & Richards (1980) eq. 5.44** [M for eq. number; form verified against bruges code and
  [N] against exact]:
  ```
  R(theta) = 1/2 (1 - 4 beta_bar^2 p^2) Delta rho/rho_bar
           + 1/(2 cos^2 theta_bar) Delta alpha/alpha_bar
           - 4 beta_bar^2 p^2 Delta beta/beta_bar
  p = sin(theta_1)/alpha_1,   theta_bar = (theta_1 + theta_2)/2,   sin(theta_2) = p alpha_2
  ```
  bruges `akirichards` implements exactly this (`(vs/vp1)^2 sin^2(theta1)` = beta_bar^2 p^2,
  `meantheta` in the cos^2 term) [P code bruges 0.5.4 @ 905fe4f, reflection.py l. 439-500].
* **Shuey (1985) 3-term**, Vp/Vs/rho rearrangement of A&R (Shuey's original is in Poisson's
  ratio) [M for attribution detail]:
  ```
  R(theta) = A + B sin^2 theta + C sin^2 theta tan^2 theta
  A = 1/2 (Delta alpha/alpha_bar + Delta rho/rho_bar)
  B = 1/2 Delta alpha/alpha_bar - 2 K^2 (Delta rho/rho_bar + 2 Delta beta/beta_bar),  K = beta_bar/alpha_bar
  C = 1/2 Delta alpha/alpha_bar
  ```
  2-term: drop C. Shuey 3-term equals A&R exactly only if `K^2 sin^2 theta` is read as
  `beta_bar^2 p^2` and the same theta_bar is used in the tan^2 term; with K = beta_bar/alpha_bar
  and theta_bar it differs by 5e-4 at 40 deg on a shale/gas-sand interface [N].
* **Fatti et al. (1994)**:
  ```
  R(theta) = (1 + tan^2 theta) R_P - 8 K^2 sin^2 theta R_S - (1/2 tan^2 theta - 2 K^2 sin^2 theta) R_D
  R_P = Delta I_P / (2 I_P_bar),  R_S = Delta I_S / (2 I_S_bar),  R_D = Delta rho / rho_bar
  ```
  Because R_P uses the impedance ratio, Fatti is exact at normal incidence while A&R/Shuey
  (A = 1/2 (Delta alpha/alpha + Delta rho/rho)) is not (-0.16846 vs exact -0.16739, Table 1.4) [N].
* **seismic-forward** (Equinor) uses `a1 = 0.5(1 + tan^2 theta)`, `a2 = -4 K^2 sin^2 theta`,
  `a3 = 0.5(1 + a2)` on Delta Vp/Vp_bar, Delta Vs/Vs_bar, Delta rho/rho_bar with K =
  Vs_bar/Vp_bar and theta the given angle (no averaging): identical to Shuey 3-term at theta
  [P code src/seismic_parameters.cpp `FindReflections`; N]. Its user manual prints
  `a3 = 0.5(1 - a2)`: a typo in the manual (code is right) [P manual 'Calculation of reflection
  coefficients' vs code].
* **pylops** `avo.akirichards(theta, vsvp)` returns G1 = 1/(2cos^2 theta), G2 = -4 K^2 sin^2 theta,
  G3 = 1/2 - 2 K^2 sin^2 theta with theta in DEGREES and K a background ratio; the modelling
  operators apply them to the derivative of ln(m) (continuous form) - with discrete differences
  `ln(x2/x1)` instead of `Delta x/x_bar` (a 3rd-order difference) [P code pylops/avo/avo.py
  l. 334-405; N]. `pylops.avo.avo.approx_zoeppritz_pp` is, despite its name, the exact explicit
  formula in real arithmetic (NaN post-critical) [P code l. 249-331].
* bruges issues found [P code bruges 0.5.4]: `shuey(..., return_gradient=True)` returns
  `G sin^2 theta` although the docstring says the gradient G; `reflectivity()` places the
  coefficient of the interface between log samples i and i+1 at index i (half-sample early);
  `fatti`/`shuey` use theta_1 not theta_bar; a `theta1` tuple with 3 entries passes a float `num`
  to `linspace` (fails on modern numpy); `import bruges` fails on Python 3.13 without
  `setuptools<81` (`pkg_resources`).

### 1.4 Reference numbers (test oracles)

All values [N]: exact = explicit A&R form AND independent boundary-condition solve (agree to
4e-16), also equal to bruges `zoeppritz_rpp` and pylops `zoeppritz_pp` to 5 digits
pre-critically. Angles are theta_1 (incidence in the upper medium). Linear forms as defined in 1.3
(A&R with theta_bar and p; Shuey and Fatti evaluated at theta_1, i.e. as bruges does).

Case O - "Ostrander-type" shale over gas sand: Vp 3048 -> 2438 m/s (10000 -> 8000 ft/s),
Poisson's ratio 0.4 -> 0.1 (Vs 1244.3 -> 1625.6 m/s), rho 2.40 -> 2.14 g/cc. (Ostrander's patent
US 4316267 apparently uses 2.40 -> 2.16 [S: search excerpt, not read]; the numbers below use 2.14
and are valid as oracles regardless.)

| theta_1 | 0 | 10 | 20 | 30 | 35 | 40 | 50 |
|---|---|---|---|---|---|---|---|
| exact | -0.16739 | -0.17487 | -0.19723 | -0.23442 | -0.25868 | -0.28692 | -0.35685 |
| Aki-Richards | -0.16846 | -0.17683 | -0.20178 | -0.24311 | -0.27004 | -0.30145 | -0.38009 |
| Shuey 3 (theta_1) | -0.16846 | -0.17881 | -0.20995 | -0.26271 | -0.29823 | -0.34125 | -0.46061 |
| Shuey 2 (theta_1) | -0.16846 | -0.17871 | -0.20822 | -0.25344 | | -0.30891 | |
| Fatti (theta_1) | -0.16739 | -0.17775 | -0.20889 | -0.26160 | -0.29706 | -0.33997 | -0.45878 |

Case H - hard interface (post-critical beyond 38.68 deg): 2500/1200/2.3 over 4000/2200/2.6.

| theta_1 | 0 | 10 | 20 | 30 | 35 |
|---|---|---|---|---|---|
| exact | 0.28793 | 0.27465 | 0.24134 | 0.22373 | 0.28397 |
| Aki-Richards | 0.29199 | 0.26820 | 0.20929 | 0.17314 | 0.24367 |
| Shuey 3 (theta_1) | 0.29199 | 0.27774 | 0.23942 | 0.19122 | 0.17129 |
| Fatti (theta_1) | 0.28793 | 0.27396 | 0.23642 | 0.18923 | 0.16976 |

Post-critical values of case H: table in 1.2.

Case B - the bruges unit-test interface (ft/s): 12250/6200/2.66 over 11600/6650/2.34, theta 40
deg: bruges asserts `zoeppritz = -0.112236` (places = 5) [P bruges/reflection/test]. (Check our
exact against it.)

AVO-class examples (Rutherford & Williams 1989 classes I-III, Castagna & Swan 1997 class IV):
see 1.4.1 - added after checking published parameter sets.

### 1.5 Angle stacks: mid angle vs average over the range

* A processed angle stack is (approximately, apart from fold, mutes and per-angle wavelet
  differences) the mean of the angle-gather traces between theta_a and theta_b [M].
* Exact R(theta) is non-linear in sin^2 theta, so `mean R(theta) != R(theta_mid)`. With the
  2-term Shuey form R is linear in sin^2 theta, so averaging equals evaluation at
  `theta_eff = arcsin(sqrt(mean sin^2 theta))` (slightly above the mid angle) [derived].
* seismic-forward models single angles (theta-0, dtheta, theta-max) and writes one cube per angle
  plus an optional stack (`<stack>` output) of all angles [P manual `<angle>`; output section
  to be re-checked].
* Recommendation: stack = mean over n_q sub-angles (Gauss-Legendre in theta, or uniform 1-2 deg);
  without stretch, average R first (exact, since the convolution is linear in R); with stretch,
  each sub-angle has its own stretched wavelet - the cost is n_q x the convolution unless one
  approximates by the stretch at theta_eff.

---

## 2. 1D convolutional modelling done properly

### 2.1 Exact placement of reflectors at non-sample-aligned times

* Model: `s(t) = sum_k R_k w(t - tau_k)` (primaries only, see 2.4), tau_k the two-way time of
  interface k. Evaluated at output samples `t_n`, this is the exact sampling of the band-limited
  continuous synthetic. Equivalent frequency-domain form:
  `S(f) = W(f) sum_k R_k exp(-i 2 pi f tau_k)` (the DTFT of the spike train - exact; an FFT
  of a spike train *snapped* to the grid is not).
* Ways to evaluate w at arbitrary delays:
  * analytic wavelets (Ricker, Ormsby, Klauder) - exact; Ricker costs one exp;
  * a table oversampled from the sampled wavelet by band-limited (FFT zero-pad) interpolation,
    then linear or cubic interpolation. Max error, 30 Hz Ricker [N]:

    | table step | linear | cubic spline |
    |---|---|---|
    | 1 ms | 6.6e-3 | 1.3e-5 |
    | 0.5 ms | 1.7e-3 | 7.7e-7 |
    | 0.25 ms | 4.2e-4 | 4.8e-8 |
    | 0.0625 ms (dt/64 at 4 ms) | 2.6e-5 | 1.9e-10 |

    (error relative to the peak = 1; linear error scales with step^2 and f^2.)
* Snapping reflectors to the nearest sample [N, 30 Hz Ricker, 4 ms sampling]: a 0.5 / 1 / 2 ms
  shift of one reflector should change the trace by up to 8.6 % / 17.6 % / 35.9 % of the peak
  amplitude; snapping produces 0 (or a full-sample 4 ms jump). The 4D sensitivity is
  `max |w'| = 184 /s` -> 1.84 % of the peak per 0.1 ms shift. Typical 4D time shifts are
  0.1-few ms, so snapping is not acceptable for 4D, nor for thin-bed tuning.
* Sampling the earth model finely (e.g. 0.1 ms) then convolving and decimating still has an
  error of up to half the fine step in time placement, costs more, and needs an anti-alias
  filter; the exact sum is cheaper and exact [derived].
* Requirement for the output sampling: the wavelet must be band-limited below the output Nyquist
  (Ricker at f_p has ~ 0.1 % of its peak spectrum at 3 f_p; for dt = 4 ms Nyquist 125 Hz -> f_p
  up to ~ 40 Hz is safe) [M; to be checked numerically in the test].

### 2.2 Angle-dependent wavelet stretch

* Derivation (constant background velocity v at the reflector, flat reflector, half-opening /
  incidence angle theta): source and receiver slowness vectors p_s, p_r each of length 1/v,
  making angle theta with the vertical on either side. The migrated image's wavenumber is
  `K = omega (p_s + p_r)`, `|K| = 2 omega cos(theta)/v`, vertical for a flat reflector
  (Gelius et al. 2002, Lecomte 2008: to be confirmed in section 3). A wavelet frequency omega
  thus images at k_z = 2 omega cos(theta)/v instead of 2 omega/v at theta = 0: the depth wavelet
  is `w(2 z cos(theta)/v)`, i.e. stretched by 1/cos(theta) in depth; converted to vertical time
  (t = 2z/v) it is `w(t cos(theta))` [derived].
* NMO view (constant v): `t_x^2 = t_0^2 + x^2/v^2`, `dt_0/dt_x = t_x/t_0 = 1/cos(theta)`, so a
  wavelet of length T at offset x occupies T/cos(theta) after NMO [derived; classic result,
  e.g. Dunkin & Levin 1973, M]. Same factor.
* Dipping reflector (dip phi, theta measured from the reflector normal): K is along the normal,
  so along the normal the wavelet is stretched by 1/cos(theta); on a vertical trace an extra
  geometric 1/cos(phi) appears (present at theta = 0 too). Tygel, Schleicher & Hubral (1994,
  Geophysics 59, "Pulse distortion in depth migration") give the general depth-migration stretch
  factor [M: to be checked - section 3 will record what they give].
* Amplitude: the stretch `w(t cos theta)` keeps the peak (it is a change of variable, not an
  energy-preserving operation); this is what a true-amplitude migration with K-domain mapping
  gives (normalisation in 3.2).
* When to apply: one wavelet for all angles (a theoretical wavelet, or a near-stack wavelet used
  for far stacks) -> apply. Wavelets extracted from each real angle stack (statistical or
  well-tie) already contain stretch, residual NMO, frequency loss with offset -> do not apply.
  The engine should accept a wavelet per stack and make the stretch an explicit option.

### 2.3 Time-depth conversion and the column (draft)

* Per column (i, j): depth of each cell's top and base at the column centre (mean of the four
  pillar corners of the cell's top face, and of its base face; ZCORN). Cell thickness
  dz_k = z_base,k - z_top,k. Interfaces: the top face of cell k is the interface between the
  medium above it and cell k.
* Two-way time: `tau_top,0 = t_ref(i, j)` (from an overburden model, below), then
  `tau_base,k = tau_top,k + 2 dz_k / Vp_k`, and `tau_top,k+1 = tau_base,k + 2 gap_k / Vp_gap`
  if the next cell does not start where this one ends (gap filled with a medium, or flagged).
  This is what seismic-forward does (`twt(k) = twt(k-1) + 2000 (z(k) - z(k-1))/vp(k)`, ms) with
  a user-given top-time (constant or surface) at the top of the grid [P manual 'Theory'].
* Overburden: the time to the top of the grid must come from somewhere: (a) a top-reservoir time
  surface (from seismic interpretation; best for matching real data), (b) an average velocity to
  top grid, (c) a 1D/3D overburden velocity model. For 4D the overburden is normally kept fixed
  (time shifts come from the reservoir); overburden time shifts from geomechanics (R-factor,
  Hatchell & Bourne 2005) are outside a flow-simulation grid [M].
* Inactive cells (ACTNUM = 0): no flow properties, so no rock-physics output; options:
  (i) background values (a "mid" default), (ii) the value of the nearest active cell vertically
  (seismic-forward 5.0 offers above/below-copy), (iii) a user background model. A default value
  creates a reflection at every active/inactive boundary; copying creates none. Neither is
  "right"; the engine should support a background model array and make the choice explicit.
* Zero- or near-zero-thickness cells (pinch-outs): contribute no time; their two interfaces
  coincide. For linear forms in ln(x) the two coefficients add exactly to the one across the
  merged interface; for exact Zoeppritz they do not. Remove cells with dz < eps (seismic-forward:
  0.1 m default, the cell takes the value of the cell above) and compute R between the remaining
  neighbours.
* Negative thickness / overlaps (reverse faults, bad ZCORN): seismic-forward reports them and
  can set them to zero thickness [P manual]. The engine should report and clamp.
* Above and below the grid: if the cells above the first active cell get a default (shale)
  value, a top-reservoir reflection is produced; for a realistic top/base reflection the
  background must be realistic (a cap-rock property set), otherwise copy the first/last cell
  (no reflection). seismic-forward 5.0 changed its default handling for exactly this reason
  (artificial contrasts in over/underburden) [P manual release notes 5.0].

### 2.4 What 1D primaries-only convolution neglects (draft)

* Transmission losses (two-way factor prod (1 - R_i^2) at normal incidence), internal multiples,
  mode conversions, geometric spreading, attenuation (Q), anisotropy, and all lateral effects
  (diffractions, limited illumination, focusing) [M]. In a sim2seis workflow tied to real data
  by a wavelet extracted at the reservoir, spreading/overburden transmission/Q are absorbed into
  the wavelet scale [M]. Inside the reservoir interval, with |R| ~ 0.02-0.1 and ~100 interfaces,
  transmission loss is a few percent and short-period multiples cause a small apparent
  attenuation and delay (O'Doherty & Anstey 1971) [M]. Strong contrasts (coals, carbonate
  stringers, gas-water contacts with |R| > 0.15) make them non-negligible; a 1D full-wave
  (reflectivity / Kennett) solution is the cross-check for that [M].
* Lateral effects: 1D ignores the lateral resolution of migrated data; this is what the PSF
  method adds.

---

## 3. PSF / simulated-PSDM modelling

(Draft from memory, being checked against the primary papers - every statement here is [M]
until replaced.)

### 3.1 Resolution function

* For a point scatterer in a smooth background, the PSDM image is the PSF; its 3D Fourier
  transform is non-zero only at the scattering wavenumbers `K = omega (p_s + p_r)` covered by the
  survey, with weights given by the wavelet spectrum: `|K| = 2 omega cos(theta)/v` (theta =
  half-opening angle), direction along the bisector of the incident and scattered rays (the
  normal of the reflector that this pair images) [M: Gelius et al. 2002; Lecomte 2008].
* Illumination aperture: the set of K directions (dips/azimuths) covered by the acquisition and
  the overburden; in the simplest model a cone of polar angle <= phi_max around the vertical,
  with a taper [M: Lecomte 2008/2015 "dip / illumination angle" parameter].

### 3.2 Normalisation (derived)

* Define the filter directly as `H(K) = W_z(|K| sgn(K_z)) * A(K_hat)` where `w_z(z) =
  w(2 z cos(theta)/v)` is the stretched depth wavelet and W_z its spectrum. A flat reflector of
  coefficient r is a sheet `r delta(z - z0)` whose spectrum lives on K_x = K_y = 0; the image is
  `r w_z(z - z0)`: peak r, as in 1D with stretch. Writing the filter as W(omega(K)) instead
  needs the Jacobian `d omega/d k_z = v/(2 cos theta)` to keep the peak at r [derived].

### 3.3 Reflectivity grid and dip (derived; literature check pending)

* A vertical difference of properties between vertically adjacent cells, placed at the
  interface, is a sampled version of the vertical derivative of the property. For a planar
  interface of dip phi the vertical derivative of a step across the plane is `cos(phi)` times the
  derivative along the normal; the PSF images along K (the normal), so a PSF normalised for flat
  reflectors images a dipping reflector with amplitude `r cos(phi)`. Correction: divide the
  vertical reflectivity by cos(phi) (local dip from the grid geometry), or compute it as the
  contrast along the normal. 10 deg: 1.5 %; 30 deg: 13 %.

### 3.4 Sampling (derived)

* Largest lateral wavenumber in the image: `k_h,max = (4 pi f_max / v) sin(phi_max)` (theta = 0).
  Lateral Nyquist pi/dx >= k_h,max -> `dx <= v / (4 f_max sin(phi_max))`: 60 Hz, 3000 m/s:
  17.7 m for 45 deg, 25 m for 30 deg, 14.4 m for 60 deg. Simulation cells are usually 50-100 m
  laterally: the reflectivity must be resampled to a finer regular lattice before PSF filtering,
  otherwise steep dips are aliased (or, equivalently, the PSF only acts on dips the lattice can
  carry).

---

## 4. Industry / open-source practice

### 4.1 Equinor seismic-forward (github.com/equinor/seismic-forward, read at HEAD of default branch, manual v5.0)

[P: doc/UserManual.md and src/*.cpp]

* Input: Eclipse grid (EGRID/GRDECL) with Vp, Vs, rho as grid parameters; XML job file. Output
  SEG-Y and STORM grids, in time, depth and "time-shifted" time; also reflection coefficients,
  TWT, Vrms, etc.
* Grid -> traces: each layer's top/base depth is resampled to a **regular lattice** with the
  output lateral cell size (default 25 m) by Delaunay triangulation of cell **centre points**
  (default) or corner points; elastic parameters likewise (values at top and base of cells);
  remaining empty lattice cells are filled by vertical interpolation, edges by mirroring.
  One trace per lattice node, 1D convolution.
* Reflectivity: linearised Aki-Richards type (Stolt & Weglein 1985 form) = Shuey 3-term at the
  given angle, means of the two sides; PS option. No exact Zoeppritz.
* Time: `twt(k) = twt(k-1) + 2000 dz/vp(k)` from a top-time constant (default 1000 ms) or
  surface at the top of the grid; padding of half a wavelet above/below (factor adjustable).
* Convolution: `seis(t) = sum_k c(k) w[twt(k) - t]` evaluated exactly at each output sample
  (no snapping) - O(n_samples x n_reflectors) per trace with a distance test. Ricker analytic;
  file wavelets resampled to ~1 ms by FFT zero-padding and then linearly interpolated.
  NOTE: the wavelet argument is `twt(k) - t`, i.e. the wavelet is **time-reversed** relative to
  `w(t - twt(k))`. Identical for zero-phase (symmetric) wavelets; for a non-symmetric wavelet
  from file the output contains the reversed wavelet (phase -phi instead of +phi) - an apparent
  bug unless the Landmark ASCII wavelet convention is reversed (I found no reversal on reading)
  [P code src/seismic_forward.cpp `SeisConvolution`, src/wavelet.cpp `FindWaveletPoint`,
  `FillTimeVector`].
* Wavelet: peak automatically used as time zero (unless `zero-time-from-header`); length where
  |w| >= 0.001 max (changed from 0.01 because the truncation "gave noise in 4D data" -
  release notes 4.3); scale factor.
* Angles: `theta-0, dtheta, theta-max` - constant angle down the trace, no stretch. Offset mode
  (`nmo-stretch`): RMS velocity (with a water layer from seafloor depth/velocity), straight-ray
  angle `theta = atan(x / (v_rms T0))`, events at `T_x = sqrt(T0^2 + x^2/v_rms^2)`, then NMO
  correction by cubic-spline resampling - so the NMO stretch is produced physically.
  `offset-without-stretch` gives offset-dependent angles at T0.
* Inactive / empty cells: overburden / reservoir / underburden defaults or copy of the nearest
  defined cell (v5.0); cells thinner than `zero-thickness-limit` (0.1 m) take the value of the
  cell above; negative thicknesses reported (`negative_dz_points.rxat`) and optionally zeroed.
* Depth output and time-shift output: by interpolating the time traces at the times
  corresponding to the depth / shifted-time samples (cubic spline).
* Noise: white noise on the traces or on the reflection coefficients.
* Speed: threads (`max-threads`), traces-in-memory buffer; no FFT tricks.

Choices I consider wrong or weak for our purpose: linearised R only; time-reversed wavelet
argument (see above); 1 ms linear interpolation of file wavelets (0.66 % peak error, systematic
in 4D differences); no angle stretch in angle mode (fine with per-stack wavelets only);
trace-by-trace O(nt x nk) loop.

### 4.2 Other tools (pending)

---

## 5. Verification (draft)

* Zoeppritz: Table 1.4 + the boundary-condition solve (Appendix A) at random media and angles
  0-89 deg, both branches; normal incidence = impedance formula; R(p beta stuff) continuity at
  the critical angle (|R| = the value at critical from both sides); energy flux balance
  pre-critically (sum of flux-normalised |R|^2 and |T|^2 = 1).
* Thin bed / wedge (Widess 1973; Kallweit & Wood 1982) with a Ricker of peak frequency f_p [N]:
  * opposite-polarity wedge (+r top, -r base): composite peak amplitude is maximal at two-way
    thickness `Delta = sqrt(3/2)/(pi f_p) = 0.38985/f_p` (= 1/(2.565 f_p)), amplitude 1.44626 r;
    the apparent (peak-to-trough) thickness equals the true one only above ~ 0.39/f_p and tends to
    0.3368/f_p at Delta = 0.1/f_p (it does not go to zero);
  * thin-bed limit: amplitude -> r Delta max|w'| = 6.1317 f_p r Delta (Widess derivative
    behaviour);
  * same-polarity wedge: amplitude maximal at zero thickness (2r).
  The widely quoted "tuning at lambda/4" corresponds to Delta = 1/(2 f) for a sinusoid of
  frequency f; for a Ricker the exact value above is the one to test.
* 4D time-shift: a single reflector shifted by tau = 0.01-2 ms; the modelled difference must
  match `w(t - tau0 - tau) - w(t - tau0)` to the table accuracy; cross-correlation time-shift
  estimate recovers tau to < 1 % for tau >= 0.1 ms.
* Asymmetric wavelet (e.g. 90 deg rotated Ricker, or minimum phase) on a single spike: output must
  be `w(t - tau)`, not `w(tau - t)` (catches the seismic-forward-type reversal).

## 6. Performance (draft)

* Sizes: 1e5-1e6 traces x 50-300 interfaces x 3 stacks x 10 steps x 10-100 realisations.
  The largest case is 9e11 interface-evaluations; with a 64-tap wavelet ~6e13 multiply-adds:
  minutes on 16 cores only at ~1e11 MAC/s, so the largest case needs care (float32, SIMD,
  skipping unchanged parts). The typical case (1e5 x 100 x 3 x 10 x 10 = 3e9 interface
  evaluations) is seconds.
* Exact Zoeppritz ~ 100 flops per evaluation [M] - comparable to a 64-tap convolution; compute
  q's once per interface and angle; skip when properties do not change between time steps
  (overburden, inactive cells).

---

## 7. References (being completed)

* Aki, K., Richards, P. G. (1980/2002) Quantitative Seismology, ch. 5.
* Equinor seismic-forward, https://github.com/equinor/seismic-forward (doc/UserManual.md v5.0, src/).
* bruges 0.5.4, https://github.com/agilescientific/bruges (commit 905fe4f, 2023-12-19).
* pylops 2.9.0, https://github.com/PyLops/pylops (commit b0db70a, 2026-12-09).
* Fatti, J. L., et al. (1994) Geophysics 59(9), 1362-1376.
* Shuey, R. T. (1985) Geophysics 50(4), 609-614.
* Ostrander, W. J. (1984) Geophysics 49(10), 1637-1648.
* Widess, M. B. (1973) Geophysics 38(6), 1176-1180.
* Kallweit, R. S., Wood, L. C. (1982) Geophysics 47(7), 1035-1046.
* Gelius, L.-J., Lecomte, I., Tabti, H. (2002) Geophysical Prospecting 50, 505-515.
* Lecomte, I. (2008) The Leading Edge 27(5), 650-663.
* Toxopeus, G., et al. (2008) Geophysics 73(2), R1-R10.
* Lecomte, I., et al. (2015) Interpretation 3(4), SAC71-SAC89.
* Lecomte, I., et al. (2016) First Break 34(5), 27-35.

## Appendix A. Numerical checks (scripts, to be inlined)
