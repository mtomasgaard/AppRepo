# Review: property modelling (`logatlas/modeling/`)

Reviewer: independent geomodelling / geostatistical-simulation review. Status: IN PROGRESS.

Scope: `logatlas/modeling/*.py`, `logatlas/api/endpoints_modeling.py`, `docs/modeling.md`,
`frontend/src/lib/api/types.modeling.ts`, `tests/test_modeling_*.py`.
Scripts used for the independent checks (all outside the repository):
`/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad/review_property-modelling/c*.py`
(`c1_core.py` variogram geometry, `c2_fft.py` FFT field and dual kriging, `c3_drogon_scaleup.py`
scale-up and declustering, `c4_cosim.py` co-simulation, `c5_preview.py` preview = slice,
`c6_facies.py` / `c6b_gibbs.py` truncated Gaussian and Gibbs sampler, `c7_transform.py` /
`c7b_lognormal.py` transforms, kriging median, P10/P90, `c8_simbox.py` simbox geometry).

Test suite: `tests/test_modeling_*.py` all pass.

## Verdict

(pending)

## Findings

### F1 (error) Parametric `normal` target distribution writes negative porosity by default; the methods note says the output is clipped to the data range

* Where: `logatlas/modeling/transform.py:308-312` (output range for parametric laws), `docs/modeling.md:213-216`.
* What the code does: for `distribution.source = normal | lognormal` the default output range is widened to
  `shift + trend_mean ± 4 * sqrt(scale² + Var(trend))`, i.e. ±4 sigma, with no physical bound. For a
  `normal` law this reaches below zero whenever `mean < 4 std`, which is the normal case for porosity.
* Demonstration (`c7_transform.py`, `c7b_lognormal.py`): Drogon Valysar PHIT, `distribution = {source: normal,
  mean: 0.18, std: 0.09}`, no trend: reported `outputRange = {min: -0.18, max: 0.54}`, minimum cell value
  -0.18, **2.9 % of the 268 640 cells have negative porosity**. The note (section 5, "Output range") says the
  property "is clipped to the range of the target data (and to the input truncation), unless `outputRange`
  says otherwise" - that is not true for parametric laws.
* Correct: a porosity / N/G / Sw model must not leave [0, 1] (and permeability must stay > 0, which the lognormal
  law does). Petrel's normal / lognormal data-analysis distributions come with explicit min / max that bound
  the output; RMS likewise truncates.
* Smallest fix: for the `normal` law clip at `max(0, ...)` when every blocked value is >= 0 (and at 1 when every
  value is <= 1), or require `outputRange` with a parametric normal law; state the ±4 sigma widening in the note.

### F2 (misleading) Co-simulation: the entered variogram is the residual's; the result's variogram is dominated by the secondary's, and nothing in the QC shows it - while the Petrel mapping table equates it with Petrel's collocated co-kriging

* Where: `logatlas/modeling/engine.py:405-419` (`Y1 = rho*Y2 + sqrt(1-rho²)*R`), `engine.py:641`
  (result-variogram model curve suppressed when a secondary is used), `docs/modeling.md:373-406, 685, 718-719`,
  `frontend/src/lib/api/types.modeling.ts:132-138` (says only "Collocated co-simulation / co-kriging").
* What the code does: `Y1 = rho Y2 + sqrt(1 - rho²) R`, `R` a conditional Gaussian field with the **entered**
  variogram. Hence `C1(h) = rho² C2(h) + (1 - rho²) C_R(h)` and `C12(h) = rho C2(h)` (Markov model 2). The
  maths of that decomposition is right and the note says, in one bullet, "The variogram entered is the residual's".
* Why it is misleading: in Petrel's co-kriging tab (and in GSLIB/SGeMS collocated cokriging under MM1) the
  variogram the user enters **is the primary's** and the result reproduces it; under MM1 `C12 = rho C1`. A Petrel
  user who enters their permeability variogram here gets something else. Demonstration (`c4_cosim.py`, Drogon
  Valysar): porosity simulated with a 4 000 m spherical range, KLOGH co-simulated with rho = 0.8 and an entered
  400 m spherical range. Variogram of the result's normal scores along I:

  | lag (m) | 75 | 150 | 300 | 450 | 900 | 1500 | 2250 | 3000 |
  |---|---|---|---|---|---|---|---|---|
  | KLOGH, rho = 0 (entered 400 m model) | 0.29 | 0.54 | 0.92 | 1.00 | 1.00 | 1.00 | 0.99 | 0.99 |
  | KLOGH, rho = 0.8 | 0.14 | 0.25 | 0.42 | 0.49 | 0.59 | 0.73 | 0.87 | 0.96 |
  | implied `0.64 γ_phi + 0.36 γ_R` | 0.12 | 0.23 | 0.40 | 0.47 | 0.57 | 0.70 | 0.84 | 0.95 |

  The permeability's effective range is ~3 000 m, not the 400 m entered. Correlation 0.79, std 1.00 as claimed.
  The QC (`result_variograms`) deliberately drops the model curve when a secondary is present, so the user
  sees no comparison.
* The note's statement "Far from wells the two coincide: an MM1 collocated simulation with an exhaustive
  secondary also reduces to `rho Y2 + sqrt(1 - rho²) R`" (`docs/modeling.md:402-404`) is **not correct** as a
  general statement. Under MM1 the primary's covariance is `C1` (entered) by definition, under MM2 it is
  `rho² C2 + (1 - rho²) C_R`; the two laws coincide only for the intrinsic model `C1 = C2 = C_R`. In a
  sequential collocated cosimulation "far from wells" does not mean "no primary neighbours": previously
  simulated primary nodes are always in the neighbourhood, so the estimate is `sum lambda_i Y1(x_i) + mu Y2(x)`,
  not `rho Y2(x)`.
* Smallest fix: (1) in the UI/wire docs and the mapping table, say "the variogram is that of the residual R;
  the property's variogram is `rho² γ_secondary + (1 - rho²) γ_entered`"; (2) in the QC, plot the implied model
  (the experimental variogram of `Y2` is available, so `rho² γ̂_2 + (1 - rho²) γ_R` can be drawn); (3) delete or
  correct the "far from wells the two coincide" sentence; (4) optionally offer the MM1-consistent residual
  variogram: given a target primary variogram `γ1` and the secondary's `γ2`, `γ_R = (γ1 - rho² γ2)/(1 - rho²)`
  when that is a valid model.

### F3 (misleading) "Preview is exactly a slice of the full run" fails for the kriging standard deviation

* Where: `logatlas/modeling/engine.py:459-468` (`mode = "exact" if n² x targets <= 1.5e11 else "monteCarlo"`,
  with `targets` = the cells of the requested region).
* The variance method is chosen per call from the number of target cells: a one-layer preview (13 432 cells on
  Drogon Valysar) is evaluated exactly while the full zone (268 640 cells) falls back to 30-simulation Monte
  Carlo once `n > sqrt(1.5e11 / 268 640) ≈ 747` conditioning cells (a few horizontal wells suffice).
* Demonstration (`c5_preview.py`; the budget lowered to sit between slice and zone, which is equivalent to
  ~750+ data cells): property values bit-identical, but `krigingStd` of the preview vs `<name>_kstd` of the run
  differ by up to **0.61** normal-score units (preview `exact`, run `monteCarlo`). With the real budget and the
  193 Drogon cells both are exact and identical. Values for grfs (K and I slices), kriging and facies were
  bit-identical as claimed.
* Smallest fix: decide the variance method from the full-zone target count in both cases (or note the
  exception in section 1 of the note).

### F4 (minor) Monte Carlo kriging variance is noisy at the level a user would read as structure

* `engine.py:44`, `gaussian.py:305-316`: 30 simulations give a relative standard error of the variance of
  sqrt(2/30) = 26 % (13 % on the standard deviation) per cell, uncorrelated between neighbouring cells' errors
  only in part. The method is reported, but a `_kstd` map from it is speckled; 100+ simulations or smoothing
  would be needed for a usable map. The note states the error; the UI should show it next to the map.

### F5 (minor) Gibbs sampler for facies: does not mix for the gaussian variogram without nugget; sweeps = 0 is badly biased

* Where: `logatlas/modeling/facies.py:206-236`, `gaussian.py:234-237` (numerical nugget 1e-4).
* Demonstration (`c6b_gibbs.py`), 8-16 consecutive well cells, comparison of 1 500 Gibbs draws with exact
  rejection sampling (954-3 000 accepted draws): spherical / exponential vertical ranges 6-17 m, default 20
  sweeps: max |mean difference| 0.018-0.068 and |std difference| 0.009-0.032 (consistent with the note's
  "within 0.04"; 0.068 for alternating thin beds drops to 0.008 with 200 sweeps). With `sweeps = 0` (allowed,
  the sequential start draw): mean bias up to 0.56. With a **gaussian** model and no nugget (jitter 1e-4) the
  sampler does not converge: mean error 1.2 and std error 0.9 at 20 and still at 200 sweeps, against an exact
  law that pins the values within 0.01-0.1 of the threshold. Facies at the wells are still honoured, but the
  Gaussian values behind them - and therefore the body geometry near wells - are wrong.
* Smallest fix: refuse `sweeps < 5`; warn (or require a nugget >= 0.01) for a gaussian facies variogram;
  report a convergence diagnostic (e.g. mean of the first vs second half of the sweeps).

## Confirmed correct

* **Variogram geometry** (`variogram.py:49-59`): the reduction matrix was compared with an independent
  rotation (major axis from azimuth/dip in an east-north-down frame, minor = major x down, vertical = minor x
  major), 60 random anisotropic models x 3 types x 200 lags: max difference 1e-15. Practical-range forms
  (spherical 1 at a, exponential `1-exp(-3h/a)`, gaussian `1-exp(-3h²/a²)`) are the GSLIB ones. Nugget and
  nested sills as fractions of 1. (`c1_core.py`)
* **Simbox geometry**: on a rotated (I at 120°) left-handed box, the lattice covariance used by the FFT equals
  the true model evaluated at `lag_matrix @ (di,dj,dk)` (spherical 4e-16; exponential/gaussian 2e-4, the
  1e-3 tail cut). On the real grids, simbox map distance vs true cell-centre distance for 20 000 random pairs
  in a mid layer: Drogon Valysar (left-handed, I azimuth 60.25°) P10/P90 -0.5 % / +0.6 %, direction error
  -0.3° / +0.4°; Volve Hugin P10/P90 -7.7 % / +0.6 %, direction -1.5° / +2.6°. Zone thickness P10/P50/P90
  Drogon 11.5/16.4/22.6 m (as stated in the note), Volve Hugin 50/80/108 m: the vertical range in metres
  swells and shrinks by about ±35 % there. (`c2_fft.py`, `c8_simbox.py`)
* **FFT moving-average unconditional field**: variance over 40 seeds 0.98-0.99, mean ≈ 0; experimental
  variogram at index lags (4,0,0), (0,4,0), (0,0,2), (8,8,0) within 0.016 of the model for all three types on
  the rotated left-handed box. Padding rule (period >= n + reach and >= 2 reach) gives a valid periodic
  covariance; clipped negative spectrum 0 (spherical), 3-6e-5 (exponential / gaussian) - not exactly 0 as the
  note says, but negligible.
* **Dual kriging by FFT** against a dense solve with the **true, non-periodic** covariance (150 data, 300
  targets, exponential with nugget 0.1, rotated left-handed box): SK estimate max diff 8.5e-4, SK variance
  2.9e-7, OK estimate 8.8e-4, OK variance 2.2e-5 (OK variance formula with the Lagrange term
  `(1 - 1'C⁻¹c0)² / 1'C⁻¹1` checked). The note quotes 4e-4 for the exponential case; I measure 8.5e-4 - same
  order, the 1e-3 tail cut.
* **Conditioning by kriging**: mismatch at data 1.7e-7; over 300 realisations RMS(mean - SK) = 0.053 vs the
  sampling expectation 0.053, RMS(variance - SK variance) = 0.074 vs 0.069 expected. This is the textbook
  result (Journel & Huijbregts 1978; Chilès & Delfiner 2012 §7.3); the claim "conditional mean and covariance
  exactly" holds with the periodic covariance.
* **Scale-up** (Drogon Valysar PHIT): independent pandas re-implementation (filter -> cells by `I,J,K` ->
  `DMD`-weighted arithmetic mean, zone log == grid zone): 193 cells, identical cell set, max |difference|
  1e-15; zone-mismatch samples 279 of 6 651 as stated; A-4 has 31 cells in 8 layers as stated.
* **Declustering**: independent implementation of per-layer cell declustering with 4 origin shifts
  reproduces the weights exactly; blocked mean 0.1940 (all), 0.1820 (without A-4), 0.1819 (declustered) as
  stated; A-4's share falls from 16.1 % to 7.7 %. The declustered mean varies 0.181-0.187 for cell sizes
  250-6 000 m, so the default cell (2 890 m) is close to the minimum-mean choice GSLIB's `declus` would make.
* **Normal-score table**: identical to GSLIB `nscore` with weights (`p_i = (cw_i - w_i/2)/W`), exact round
  trip, constant tails as documented. The constant tails shrink the back-transformed spread only by the
  half-sample at each end (std 0.795 vs 0.801 for n = 20, negligible for n >= 50).
* **Lognormal law**: arithmetic moments to log10 moments are correct (`σ²_ln = ln(1+cv²)`,
  `μ_ln = ln m - σ²_ln/2`, divided by ln 10): back-transformed N(0,1) gives mean 299.9 / std 596 for a request
  of 300 / 600 (300.0 / 150.0 for 300 / 150).
* **Kriging back-transform is the conditional median**: Drogon KLOGH, kriging output vs P50 of 200 GRFS
  realisations: median |log10 ratio| 0.04 (sampling noise); the realisation mean is 10^0.645 = 4.4 times the
  kriging output. The note's statement (section 5) is right.
* **P10/P50/P90**: `np.percentile` linear interpolation; P10 <= P50 <= P90 in every cell; P10 is the low case
  as documented in both the note and `types.modeling.ts`.
* **Preview = slice**: bit-identical for grfs (K and I slices), kriging values, and facies (see F3 for the
  kriging std exception).
* **Truncation rules**: unconditional proportions reproduce a step VPC within 0.032 (ordered) and 0.025
  (hierarchical) per layer over 20 realisations; the hierarchical thresholds `G⁻¹(p_c / (1 - Σ_{c'<c} p_c'))`
  give the right marginal because the fields are independent. Ordered rule: 0.8 % of lateral facies changes
  are A|C contacts (the note says "a few per cent"); hierarchical: 23 %. Data bounds for each hierarchical
  level (cells taken by an earlier level unconstrained) are correct.
