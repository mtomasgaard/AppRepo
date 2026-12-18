# Review: property modelling (`logatlas/modeling/`)

Reviewer: independent geomodelling / geostatistical-simulation review. Status: complete for the items listed;
see "Not reviewed".

Scope: `logatlas/modeling/*.py`, `logatlas/api/endpoints_modeling.py`, `docs/modeling.md`,
`frontend/src/lib/api/types.modeling.ts`, `tests/test_modeling_*.py`.
Scripts used for the independent checks (all outside the repository):
`/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad/review_property-modelling/c*.py`
(`c1_core.py` variogram geometry, `c2_fft.py` FFT field and dual kriging, `c3_drogon_scaleup.py`
scale-up and declustering, `c4_cosim.py` co-simulation, `c5_preview.py` preview = slice,
`c6_facies.py` / `c6b_gibbs.py` truncated Gaussian and Gibbs sampler, `c7_transform.py` /
`c7b_lognormal.py` transforms, kriging median, P10/P90, `c8_simbox.py` simbox geometry, `c9_sgs_ntg.py`
SGS and N/G spikes, `c10_drogon_claims.py` / `c11_logs_target.py` / `c12_volve.py` the sample-project
numbers of the note, `c13_coverage.py` coverage definition). Shared helper: `common.py`.

Test suite: `tests/test_modeling_*.py` all pass.

## Verdict

The Gaussian core is sound and I could reproduce it independently: the variogram geometry, the FFT
moving-average generator with its padding rule, dual kriging with all data, conditioning by kriging, the
normal-score transform, scale-up and declustering all agree with independent implementations to round-off
or to the stated 1e-3 covariance tail, and the realisations sample the multi-Gaussian law (mean -> SK
estimate, variance -> SK variance, within Monte-Carlo error). The simbox approximation is small on both
sample grids. Two transform options give wrong numbers and must not be used until fixed: the `logs` target
distribution ignores the number of samples per cell, so one horizontal well dominates it (F1), and a
parametric `normal` law writes negative porosity by default (F2). Co-simulation is correct for what it is
(an MM2 residual decomposition) but a Petrel user will enter the wrong variogram unless the UI says
otherwise (F3). With the defaults (`blocked` / `declustered` target, GRFS, no secondary or a secondary with the
caveat understood) the numbers can be relied on for parameter exploration.

## Findings

### F1 (error) The `logs` target distribution is dominated by horizontal wells: declustering weights are applied per sample, not per cell

* Where: `logatlas/modeling/engine.py:294-299` (`"w": raw["W"] * weights[raw_cell]`),
  `transform.py:271-280`; claim in `docs/modeling.md:189` and the protection table `docs/modeling.md:548`.
* What the code does: each raw log sample gets `W` (its filter weight, ~0.15 m) times the declustering weight
  of its cell. A cell's total weight in the target is therefore `w_cell x (sum of W over its samples)`, i.e.
  proportional to the along-hole length inside the cell. A lateral cell holds ~75 m of hole, a vertical-well
  cell ~0.9 m, so the declustering is overwhelmed.
* Demonstration (`c11_logs_target.py`, Drogon Valysar PHIT, no trend): A-4 holds 173.5 samples per cell
  against 6.1 for the other wells. Share of A-4 in the target: blocked cells 16.1 %, declustered cells 7.7 %,
  **raw-log target 68.4 %**. Target mean / std: `blocked` 0.194 / 0.090, `declustered` 0.182 / 0.094, `logs`
  **0.230 / 0.070** (raw mean of A-4 0.255, of all other wells 0.176). The blocked well scores under this table
  have mean -0.13 and std 1.28 (`c10_drogon_claims.py`), i.e. the table does not describe the wells either.
  This is the exact failure section 3 and the table of section 9 say the tool protects against.
* Correct: the raw-sample weights should be normalised within each cell so that the samples of a cell share
  that cell's declustering weight, `w_s = w_cell * W_s / sum_{s' in cell} W_s'` (this keeps the within-cell
  log-scale spread, which is the purpose of the option, and the between-cell declustering).
* Smallest fix: that normalisation in `engine.py:298`.

### F2 (error) Parametric `normal` target distribution writes negative porosity by default; the methods note says the output is clipped to the data range

* Where: `logatlas/modeling/transform.py:308-312` (output range for parametric laws), `docs/modeling.md:213-216`.
* What the code does: for `distribution.source = normal | lognormal` the default output range is widened to
  `shift + trend_mean ± 4 * sqrt(scale² + Var(trend))`, i.e. ±4 sigma, with no physical bound. For a
  `normal` law this reaches below zero whenever `mean < 4 std`, which is the normal case for porosity.
* Demonstration (`c7_transform.py`, `c7b_lognormal.py`): Drogon Valysar PHIT, `distribution = {source: normal,
  mean: 0.18, std: 0.09}`, no trend: reported `outputRange = {min: -0.18, max: 0.54}`, minimum cell value
  -0.18, **2.9 % of the 268 640 cells have negative porosity**. The note (section 5, "Output range") says the
  property "is clipped to the range of the target data (and to the input truncation), unless `outputRange`
  says otherwise"; only the following sentence hints that a parametric law can reach beyond the table. The
  ±4 sigma widening and the possibility of non-physical values are not stated. (Setting `truncate.min = 0`
  does protect, because the output range is also clipped to the input truncation - but nothing prompts the
  user to do that.)
* Correct: a porosity / N/G / Sw model must not leave [0, 1] (and permeability must stay > 0, which the lognormal
  law does). Petrel's normal / lognormal data-analysis distributions come with explicit min / max that bound
  the output; RMS likewise truncates.
* Smallest fix: for the `normal` law clip at `max(0, ...)` when every blocked value is >= 0 (and at 1 when every
  value is <= 1), or require `outputRange` with a parametric normal law; state the ±4 sigma widening in the note.

### F3 (misleading) Co-simulation: the entered variogram is the residual's; the result's variogram is dominated by the secondary's, and nothing in the QC shows it - while the Petrel mapping table equates it with Petrel's collocated co-kriging

* Where: `logatlas/modeling/engine.py:405-419` (`Y1 = rho*Y2 + sqrt(1-rho²)*R`), `engine.py:641`
  (result-variogram model curve suppressed when a secondary is used), `docs/modeling.md:373-406, 685, 718-719`,
  `frontend/src/lib/api/types.modeling.ts:132-138` (says only "Collocated co-simulation / co-kriging").
* What the code does: `Y1 = rho Y2 + sqrt(1 - rho²) R`, `R` a conditional Gaussian field with the **entered**
  variogram. Hence `C1(h) = rho² C2(h) + (1 - rho²) C_R(h)` and `C12(h) = rho C2(h)` (Markov model 2). The
  maths of that decomposition is right and the note says, in one bullet, "The variogram entered is the residual's".
* Why it is misleading: in Petrel's co-kriging tab (and in GSLIB/SGeMS collocated cokriging under MM1) the
  variogram the user enters **is the primary's** and the result reproduces it (up to the known variance
  inflation of collocated cosimulation); under MM1 `C12 = rho C1`. A Petrel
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

### F4 (misleading) "Preview is exactly a slice of the full run" fails for the kriging standard deviation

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

### F5 (misleading) Gibbs sampler for facies: does not mix for the gaussian variogram without nugget; sweeps = 0 is badly biased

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

### F6 (minor) Monte Carlo kriging variance is noisy at the level a user would read as structure

* `engine.py:44`, `gaussian.py:305-316`: 30 simulations give a relative standard error of the variance of
  sqrt(2/30) = 26 % (13 % on the standard deviation) per cell. In the F4 demonstration the Monte Carlo and
  exact `_kstd` of the same layer differ by up to 0.61. The method is reported, but a `_kstd` map from it is speckled;
  100+ simulations or smoothing would be needed for a usable map. The note states the error; the UI should show it next to the map.

### F7 (minor) Mapping table and conventions a Petrel / RMS user can misread

* `docs/modeling.md:685` maps `secondary` to Petrel's "Co-kriging tab: collocated co-kriging" - see F3; the
  variogram semantics differ (residual here, primary in Petrel).
* `docs/modeling.md:688`: "Petrel-style: (truncated Gaussian with independent fields)" for the hierarchical
  rule names no Petrel process; Petrel's truncated Gaussian simulation is the single-field ordered rule. The
  hierarchical rule is a nested-binary pluri-Gaussian model; say "no direct Petrel equivalent". I could not
  confirm "hierarchical truncated pluri-Gaussian" as an RMS name (vendor help not available to me).
* Hierarchical default order (`engine.py:370-372`) is rarest first, so the **most abundant facies in the wells
  becomes the background**. On Drogon Valysar that is the channel facies (declustered 42 % of cells): floodplain,
  crevasse and coal become bodies in a channel background. Statistically consistent, geologically inverted;
  the note should tell the user to set `truncation.order` (background = the matrix facies).
* Percentiles (`engine.py:785`): P10 = low is stated in the note and the wire types, but it is the opposite
  of the SPE-PRMS / volumetrics convention many Petrel users carry (P90 = low, "90 % exceed"). Show "P10
  (low)" in every label. Also say that cell-wise P10/P50/P90 maps are not realisations: they are smoother than
  any realisation and must not be used as low/base/high models for volumes or flow.
* `std` of a realisation set is the population standard deviation (`ddof = 0`), not stated.

### F8 (minor) Smaller inaccuracies in the methods note

* `docs/modeling.md:288-289`: "`spectrumClipped` 0 whenever the padding is not limited". Measured 2.9e-5
  (exponential) and 5.8e-5 (gaussian) with full padding (`c2_fft.py`) - the 1e-3 tail cut; negligible, but not 0.
* `docs/modeling.md:354-355`: kriging FFT vs dense, exponential, 4e-4; I measured 8.5e-4 on another
  configuration (same cause, same order).
* `docs/modeling.md:67`: coverage = along-hole length / cell thickness. For deviated wells along-hole length
  exceeds the thickness penetrated, so `minCoverage` does not catch corner clips of inclined wells (21 Drogon
  Valysar cells, all A-4, have coverage >= 0.5 by along-hole length but < 0.5 by TVD length, `c13_coverage.py`).
  For a lateral neither definition means "fraction of the cell sampled"; say so.
* `docs/modeling.md:513-515` (N/G spikes): the back-transform keeps the spikes, short by half a sample at each
  end (30 % zeros / 30 % ones in the table -> 29.5 % / 29.6 % in the field, `c9_sgs_ntg.py`). Negligible.
* `docs/modeling.md:402-404`: see F3 (MM1 / MM2 "coincide far from wells" is not correct).
* SGS (section 7.3) "agree in variogram within sampling error (with slight loss of long-lag variance)": on a
  40x40x10 box with 30 data and 20 realisations (`c9_sgs_ntg.py`) SGS is 5-11 % low at **mid** lags (lag 6 east:
  0.81 vs model 0.914, FFT 0.924; lag 3 vertical: 0.70 vs 0.79, FFT 0.82). That is the known neighbourhood
  effect of SGS, consistent with the "reference implementation" label; the wording "long-lag" should be
  "intermediate lags".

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
* **Preview = slice**: bit-identical for grfs (K and I slices), kriging values, and facies (see F4 for the
  kriging std exception).
* **Truncation rules**: unconditional proportions reproduce a step VPC within 0.032 (ordered) and 0.025
  (hierarchical) per layer over 20 realisations; the hierarchical thresholds `G⁻¹(p_c / (1 - Σ_{c'<c} p_c'))`
  give the right marginal because the fields are independent. Ordered rule: 0.8 % of lateral facies changes
  are A|C contacts (the note says "a few per cent"); hierarchical: 23 %. Data bounds for each hierarchical
  level (cells taken by an earlier level unconstrained) are correct.
* **Co-simulation algebra** (as an MM2 decomposition): `corr(Y1, Y2) = rho`, `Var(Y1) = 1`, cross-covariance
  `rho C2`, kriging variance `(1 - rho²) sigma²_R` - all correct; Drogon rho = 0.8: 0.80 / 1.00, Volve rho = 0.7:
  0.70 / 1.00 (`c4_cosim.py`, `c12_volve.py`). Seeds include the variable name, so porosity and permeability
  residuals are independent. Indicator covariance at a median threshold `arcsin(rho)/2π` (note §7.8) is the
  correct bivariate-normal result.
* **Gibbs sampler** for typical (spherical / exponential, with or without nugget) vertical variograms and the
  default 20 sweeps: within 0.02-0.07 of exact rejection sampling (F5 for the exceptions). Facies at well
  cells: 0 mismatches before overwrite on Drogon.
* **SGS**: data exact (0 error), ~23 000 cells/s as stated, mean field correlates with the SK estimate as
  well as the FFT method's does (0.82 vs 0.78 over 20 realisations).

### The note's accuracy table (section 12) and sample-project numbers, re-measured independently

| Claim (note) | Note | Measured here | Script |
|---|---|---|---|
| Range / azimuth / dip / nested conventions | exact | 1e-15 vs independent rotation | c1 |
| Unconditional variogram & variance | max err 0.007-0.036; var 0.99-1.00 | max err 0.016 at 4 lags x 3 types; var 0.983-0.993 (rotated left-handed box) | c2 |
| Geographic azimuth on rotated left-handed grid | within 0.06 | lattice covariance = model at true map lag (2e-4); Drogon is left-handed, map direction error ±0.4° | c2, c8 |
| FFT dual kriging = dense SK/OK | 5e-8 (sph), 4e-4 (exp) | 8.5e-4 estimate, 2.9e-7 / 2.2e-5 variance (exp + nugget, true non-periodic covariance) | c2 |
| Exact conditioning | 1e-7 | 1.7e-7 (normal scores); 2e-8 (Volve, property units) | c2, c12 |
| Mean / variance of realisations -> SK | RMS 0.044 / 0.058 (n=500) | 0.053 / 0.074 against expected 0.053 / 0.069 (n=300) | c2 |
| Same seed, changed range | r 0.994 (+5 %), 0.984 (+10 %) | 0.994 / 0.982 (Drogon box) | c10 |
| Normal-score round trip, weights, ties | exact | identical to GSLIB formula; round trip 9e-16 | c7 |
| Lognormal arithmetic moments | within 2-6 % | 300/600 -> 299.9/596 (unclipped), 300/150 -> 300.0/150.0 | c7b |
| Scale-up methods / zone match | exact | arithmetic + length weights identical; 279 mismatched samples | c3 |
| Declustering, lateral share cut by > half | | 16.1 % -> 7.7 %; weights identical to my implementation | c3 |
| Preview = slice | bit-identical | values bit-identical; kriging std not always (F4) | c5 |
| Co-simulation std 1.00, corr = rho | 1.00 ± 0.04 | 1.00 / 0.80 (Drogon), 1.00 / 0.70 (Volve) | c4, c12 |
| Facies fractions within 0.06 of curves | 0.06 | unconditional 0.025-0.032 per layer; Drogon conditional max 0.053 | c6, c10 |
| Drogon blocked mean all / w/o A-4 / declustered | 0.194 / 0.182 / 0.182 | 0.1940 / 0.1820 / 0.1819 | c3 |
| Drogon A-4 cells / layers | 31 / 8 | 31 / 8 | c3 |
| Drogon thickness P10/P50/P90 | 11.5 / 16.4 / 22.6 | 11.48 / 16.42 / 22.61 | c8 |
| Drogon one population, declustered, trend | 0.167 / 0.093 | 0.167 / 0.093 | c10 |
| Drogon per facies vs geogrid | 0.1542/0.1548, std 0.1009/0.1009; 6 of 193 cells left out | identical, incl. by-facies means | c10 |
| Volve PHIE model vs blocked | 0.177/0.085 vs 0.172/0.087 | 0.177/0.084 vs 0.172/0.086 | c12 |

## Not reviewed

* Timings (section 11) were not re-measured beyond noting that SGS runs at the stated speed.
* `modeling_export` (ROFF / GRDECL round trip), `properties.py`, rename / remove endpoints, and the
  frontend beyond the wire-type comments.
* The `user` vertical trend, order-2 lateral trend and the `target` (IPF) proportions were read but not
  tested numerically; the IPF averages layers without weighting by active cells per layer (equal on
  proportional grids, not on grids with pinch-outs) - not demonstrated.
* `movingAverage` was read only.
* Vendor documentation for Petrel and RMS was not available to me; statements about what those packages do
  are from general practice (Petrel's collocated co-kriging uses the primary variogram and a correlation
  coefficient; its truncated Gaussian simulation uses a single field with ordered facies) and the public
  literature cited in the note (Almeida & Journel 1994; Journel 1999; Shmaryan & Journel 1999; Deutsch &
  Journel 1998; Chilès & Delfiner 2012).

## Resolution

Fixed on branch `worktree-agent-a21e44d5fc1f3c0e2` (commits named below). Every fix has a test that
asserts the number that was wrong; the reviewer's scripts were re-run against the fixed code.

* **F1 fixed** (`df567fb`). The `logs` target normalises the filter weights inside each blocked cell,
  `w_s = w_cell · W_s / Σ W in cell`, so a cell counts once whatever its number of samples. Drogon
  Valysar PHIT: target mean 0.230 → 0.182 (= declustered), std 0.098 (blocked 0.094: the within-cell
  spread is kept), A-4 share 68.4 % → 7.7 %. Every well's share of each candidate target
  (`blockedShare`, `declusteredShare`, `rawSampleShare`) and of the target in use
  (`distribution.wellShares`) is reported and shown in the view. Test
  `test_raw_log_target_counts_every_cell_once...`.
* **F2 fixed** (`5063cdd`). Parametric laws are truncated (quantiles of the truncated law, data scored
  with the same law) to the output range; default = the curve family's physical range (porosity, Sw,
  Vsh, N/G [0, 1]; permeability > 0, no upper bound), else the data range; ±4 σ widening removed. Drogon
  `normal` 0.18 / 0.09: 0 % negative cells (was 2.9 %); the moments the truncated law gives are reported
  (`distribution.expected`: 0.185 / 0.085, = the analytic truncated normal). Test
  `test_parametric_law_is_truncated_to_the_physical_range`.
* **F3 fixed** (`92496c7`, `2f326b6`, `1798001`). Default `secondary.variogramOf: 'property'`: the
  residual gets `C_R = (C1 − ρ² C2)/(1 − ρ²)` on the lattice (C2 = the secondary's experimental
  covariance), so the result follows the entered variogram (synthetic: within 0.06; the old meaning was
  > 0.08 off). Inadmissible combinations are projected (negative spectrum clipped) and flagged
  (`admissible: false` when the obtained variogram departs by > 0.1, a note); when the projection would
  add > 50 % of the variance the entered model is used for the residual instead - the projected residual
  was demonstrably unstable there (Drogon coal, where the secondary is white noise: std of the scores 4).
  `'residual'` keeps the old meaning. The QC always carries the expected curve (`model`, with `entered`
  beside it; per facies in `variograms.groups`); on Drogon (4 000 m / 400 m, ρ 0.8) the result follows it
  within 0.015. Note section 7.6 and the mapping table rewritten (MM1 vs MM2 coincide only in the
  intrinsic case; how this differs from collocated cokriging). SGS samples the same lattice covariance.
  Tests `test_cosimulation_residual_makes...`, `test_cosimulation_with_an_inadmissible...`, the
  co-simulation pipeline test.
* **F4 fixed** (`2589f8a`). The kriging-variance method is decided from n² × cells of the zone, never
  from the region requested: preview kstd = run kstd bit for bit with the budget between slice and zone
  (was up to 0.61 apart). Result field `variance` says which method produced it. Test
  `test_kriging_std_method_is_chosen_per_zone_so_preview_equals_run`.
* **F5 fixed** (`7d3e896`). Minimum 10 sweeps (refused below); two chains with Gelman-Rubin R̂, sweeps
  doubled while max R̂ > 3 (up to 500), diagnostic per field (`gibbs`) and a note when not converged;
  gaussian facies variogram with nugget < 0.05 refused (nugget 0.01 still left the sampler 0.3 - 0.5 off).
  Against exact rejection sampling (reviewer's cases, default settings): means within 0.015 - 0.067, std
  within 0.015 - 0.038, all declared converged; gaussian without nugget: R̂ in the hundreds, flagged.
  Test `test_gibbs_sampler_against_exact_rejection_sampling...`.
* **F6 fixed** (`2589f8a`). Monte Carlo kriging variance uses 200 simulated errors (±5 % on the std per
  cell, one standard error), labelled as an estimate with that precision, cached; ordinary kriging is now
  simulated with ordinary kriging errors (was simple). About 10 s on Drogon Valysar.
* **F7 fixed** (`9e18e68`, `5523e99`). Mapping table: no invented names, "no direct equivalent" where
  true, co-kriging row explains MM1/MM2. Hierarchical background: `truncation.background`, else a facies
  whose name denotes the matrix (floodplain, offshore, shale, ...), else the most abundant; reported in
  `facies.background` (Drogon Valysar: Floodplain; Therys: Offshore). Percentiles labelled
  "P10 (low: 10 % of realisations lower)" with the exceedance-convention remark; summary properties
  carry `meta.label` / `meta.summary`, the result carries `labels` and the "not realisations" warning;
  std documented as ddof = 0 (tested).
* **F8 fixed** (`03545ae`, `2f326b6`). spectrumClipped (few 10⁻⁵ with full padding), exponential kriging
  tolerance (up to 9·10⁻⁴), coverage of deviated wells and laterals, N/G spike shortfall, SGS low at
  intermediate lags, MM1/MM2 sentence - all corrected in `docs/modeling.md`; sample-project numbers
  re-measured after the fixes and the geostatistics merge.
* Deferred: coverage is still along-hole length / thickness (documented; a TVD-based coverage would change
  blocked data for every deviated well - a scale-up decision for the user, not a review fix). The IPF of
  `proportions.target` without active-cell weighting per layer (reviewer: "not demonstrated") was not
  changed.
* Disputed: none.
* Also done at the lead's request: `modeling_net_to_gross` returns QC (`qc`: per zone model / facies log /
  model at the wells, per well); `docs/modeling.md` 7.7 describes the per-facies overrides exactly;
  `docs/modeling-STATUS.md` deleted (nothing unique left).
