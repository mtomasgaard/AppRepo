# Geostatistics review

Scope: `logatlas/analysis/variogram.py`, `logatlas/analysis/kriging.py`, `logatlas/analysis/spatial.py`,
`logatlas/api/endpoints_spatial.py`, the conventions in `frontend/src/lib/api/types.spatial.ts`, and
`tests/test_spatial_*.py`, `tests/helpers_spatial.py`.

All checks were run with scripts outside the repository, in
`/tmp/claude-0/-home-user-AppRepo/ab4da0a4-63c8-5c3e-896f-1a2a85463057/scratchpad/review_geostatistics/scripts/`
(named below as `scripts/<name>.py`). The reference kriging is PyKrige 1.7.3, installed in a separate venv.
The existing spatial tests pass (`pytest tests/test_spatial_*.py`: 45 passed).

## Verdict

The core numerics are correct. Ordinary and universal kriging, the kriging variance, Dubrule's
leave-one-out, the experimental variogram engines, cell declustering, the trend surface with its
F-statistic and gradient, and the azimuth, range and grid conventions all match independent
implementations to round-off.

The weak points are in the inference layer, not the linear algebra:

* The Moran's I test on trend residuals is wrong in theory and has almost no power with 7 to 9 wells.
* Nothing guards against an ill-conditioned gaussian kriging system.
* The default variogram-fit weighting is dominated by the first lag.
* The normal-score reference distribution is weighted by measured depth (MD), so horizontal wells
  dominate it.
* With the sample projects (7 to 9 wells), every kriging map uses an arbitrary fallback variogram.
  Its kriging standard deviation is overconfident by a factor of 2 to 4, and no warning says so.

You can rely on the tool for experimental variograms and for kriging with a variogram model you
supply and check yourself. Treat the automatic fits, the kriging standard deviation, the residual
Moran's I and the trend p-values as indicative only until the findings below are fixed.

## Findings

### F1 (error): Gaussian model with zero or tiny nugget makes kriging numerically unstable, with no guard or warning
`logatlas/analysis/kriging.py:222-230`. The only conditioning safeguard is `1e-10 x sill` added to
the covariance diagonal. With a gaussian structure and nugget 0, the kriging matrix is near-singular
whenever the range is not small compared with the well spacing. The weights then blow up, and so does
the estimate.

Demonstration (`scripts/k3.py`): 9 wells in a 2 x 2 km square with values 0.146-0.226 (porosity),
gaussian model, sill 4e-4, 61 x 61 map:

| nugget | range | cond(K) | estimate min / max on the map | max abs weight |
|---|---|---|---|---|
| 0 | 4000 m | 6.6e9 | -13.2 / 5.9 | 214 |
| 0 | 2000 m | 7.9e7 | -2.03 / 1.18 | 35 |
| 0 | 1000 m | 2.1e6 | -0.16 / 0.48 | 6.2 |
| 1e-3 x sill | 4000 m | 7.5e6 | 0.099 / 0.275 | 5.3 |

The `variogram` endpoint with `modelType: 'best'` can return a gaussian with nugget fraction 0
(the bound is [0, 1], `variogram.py:388`). On Drogon it already returns gaussian models
(Valysar horizontal; Volve Hugin vertical, stratigraphic coordinate). A user who copies such a model
into `interpolate_map` gets results like those in the table. The auto-fit inside `interpolate` uses
spherical only (`spatial.py:788`), so it is not affected.

Correct practice: the pure gaussian model is known to give unstable kriging systems and
"screen-effect" oscillations (Wackernagel, *Multivariate Geostatistics*, 3rd ed., ch. 8 and 16;
Deutsch & Journel, *GSLIB* 2nd ed., sect. II.3; Armstrong, *Basic Linear Geostatistics*, 1998,
sect. 4.4). Standard tools add a small nugget or warn.

Smallest acceptable fix: in `Kriging.__init__`, for `type == "gaussian"`, enforce a minimum nugget
(for example 1e-3 to 1e-2 x sill), or compute `cond(K)` and the maximum |weight| and return a
warning above a threshold. Also mention the restriction in `VariogramModelSpec`.

### F2 (error): Moran's I on trend residuals has the wrong expected value and an invalid permutation test
`logatlas/analysis/spatial.py:965-966` calls `morans_i` (`spatial.py:326-369`) on OLS trend
residuals exactly as on raw values. It reports `expected = -1/(n-1)` and a permutation p-value.

OLS residuals are not exchangeable. Under the null, their expected Moran's I is
`(n/S0) * tr(M W)/(n-p)`, with `M = I - X(X'X)^-1 X'` (Cliff & Ord 1981, *Spatial Processes*,
sect. 8.3; Anselin 1988, *Spatial Econometrics*). The residuals are negatively autocorrelated by
construction. A permutation reference distribution destroys that correlation, so it is centred too
high. The test therefore almost never rejects.

Demonstration (`scripts/m1.py`, `scripts/m2.py`): 9 random wells in a 5 km square, idw weights.

* Correct E[I] for plane residuals: -0.214. The tool reports -0.125.
* Iid noise, size at 5 %: the tool rejects in 0.0 % of 1000 simulations (raw values: 4.9 %).
* Correlated residuals (spherical field, range 3 km), power of the tool's test vs a correct
  Monte-Carlo residual null:

| wells | tool's test | correct residual null |
|---|---|---|
| 9 | 0.00 | 0.13 |
| 20 | 0.17 | 0.57 |
| 40 | 0.78 | 0.93 |

On Drogon Valysar mean PHIT, the tool reports residual I = -0.62, E = -0.125, p = 0.99. The UI
labels this output "is there spatial structure left after the trend?" (`types.spatial.ts:397`).
With 7 to 9 wells the answer will essentially always read "no", whatever the data.

Smallest acceptable fix: compute E[I] and Var[I] for residuals by Cliff-Ord (normal approximation),
or simulate the null with iid noise, refit the trend and recompute I. Report that expected value.
At minimum, label the residual p-value as not valid.

### F3 (misleading): With 7 to 9 wells every map uses an arbitrary, overconfident fallback variogram; the kriging standard deviation and MSSE are not flagged
`logatlas/analysis/spatial.py:788-806`. With fewer than 8 locations, or when the fit fails, the
model is spherical, nugget 0, sill = data variance, range = half the maximum well separation. The
choice is stated in `modelNote`, but `warnings` stays empty. The standard-deviation map is returned
and drawn like any other.

The fallback assumes a perfectly continuous field (nugget 0) with a range set only by the well
geometry, so the kriging standard deviation it produces is not data-based. Results on the bundled
samples (`scripts/s2.py`):

| project / zone / variable | method | modelSource | CV r | MSSE |
|---|---|---|---|---|
| Drogon Valysar mean PHIT | OK | fallback | 0.02 | 5.49 |
| Drogon Valysar mean PHIT | UK1 | fallback | 0.41 | 14.8 |
| Drogon Therys mean PHIT | UK1 | fallback | - | 2.76 |
| Volve Hugin thickness | OK | fallback | - | 3.84 |

An MSSE of 5.5 means the kriging standard deviation is too small by a factor of about 2.3; 14.8
means a factor of about 3.8. In the Drogon Valysar OK case, cross-validation shows no spatial
predictability at all (r = 0.02), yet the map carries a smooth surface with a small standard
deviation.

With trend order 1 or 2, two further biases enter:

* The fallback sill is `np.var(residuals)` with ddof 0 (`spatial.py:791`). That is 0.67 x the
  unbiased residual variance for n = 9, p = 3.
* Variograms of OLS residuals are biased low in general (Cressie 1993, *Statistics for Spatial
  Data*, sect. 3.4.3). This explains part of the UK MSSE of 14.8.

The auto-fit for 8 to 20 wells (`min_pairs=3`, 4 to 6 lags) is labelled `fitted` but is barely
constrained. `scripts/f1.py` uses a true spherical model with range 2000 m, 300 realisations each:

| wells | fits accepted | fitted range P10 / P50 / P90 |
|---|---|---|
| 9 | 84 of 300 | 694 / 2113 / 3129 m |
| 20 | 249 of 300 | 1209 / 2083 / 3861 m |

Smallest acceptable fix:

* Put the fallback into `warnings` with an explicit statement that the kriging standard deviation is
  not data-based.
* Add a warning when the cross-validation MSSE is outside roughly [0.5, 2] or when CV r is below
  about 0.3.
* Use ddof = p for residual variances.
* Consider a fallback with a nugget, for example a pure nugget when Moran's I of the values is not
  significant.

### F4 (misleading): The default WLS weights N/h^2 let the first lag dominate the fit; the weighted R^2 hides the misfit, and "no sill reached" goes unreported
`logatlas/analysis/variogram.py:339-343`, `variogram.py:399-406`. The weights N_j/h_j^2 are
gstat's `fit.method = 7`, so the choice is legitimate and documented in `FitQuality`. With the
automatic vertical lag, however, the first lag class has a mean h of about 0.2 m and the last about
8.7 m. The weights then span three orders of magnitude.

Drogon Valysar PHIT, vertical, all defaults (`scripts/v1.py`, `scripts/w1.py`):

* Lag 1 carries 76 % of the total weight; lags 1-3 carry 93 %; lags 13-25 carry 0.85 %.
* Fitted model: exponential, nugget 0.0002, sill 0.0059, range 9.2 m. At the last five lags the
  model gives 0.0054-0.0056, while the experimental values are 0.0063-0.0083 and still rising.
  The data variance is 0.0095.
* Reported (weighted) R^2 is 0.957; the unweighted R^2 is 0.80.
* No warning is raised. The range-at-bound test does not fire because 9.2 m is below
  3 x max(h) = 26 m.

A user would read "range 9 m, sill 0.006" from a variogram that has not reached a sill.

Smallest acceptable fix, any one of:

* Use Cressie's N_j / gamma_model(h_j)^2, or N_j alone.
* Cap the h^-2 factor, for example at h >= lag.
* Report the unweighted R^2 next to the weighted one.
* Warn when the experimental gamma at the last fitted lags exceeds the model by more than about 15 %
  (no plateau within the lags).

### F5 (misleading): The normal-score reference distribution is the MD-weighted pool, not the analysed population, so the "nscore" variogram sill is not 1
`logatlas/analysis/spatial.py:115-116` applies `normal_score(v, W)` to all filtered samples, with
`W` = DMD, the measured-depth step. Horizontal and high-angle wells therefore dominate the reference
distribution:

* Drogon: 55_33-A-4 holds 8963 of the 11342 PHIT samples, 79 % of the weight.
* Volve: F-11 B and F-1 C hold 57 % of the weight.

The vertical variogram then rejects most high-angle nodes, and the pseudo-blocks weight wells
differently again. The analysed data are therefore not N(0,1) (`scripts/n2.py`, `scripts/v1.py`):

* Drogon PHIT, all zones: per-well nscore variance is 1.5-3.2 in the vertical wells and 0.67 in A-4.
* Drogon Valysar, vertical nscore: node variance 2.30, fitted sill 1.48.
* Drogon Valysar, horizontal nscore: block variance 1.85.
* Volve Hugin, vertical nscore: node variance 0.81.

For SGS, the nscore variogram must have unit sill under the same reference distribution used for
the back-transform. Petrel and GSLIB transform the (declustered) zone data that are modelled
(Deutsch & Journel 1998, `nscore` and `sgsim`; Pyrcz & Deutsch, *Geostatistical Reservoir
Modeling*, 2nd ed., ch. 2). A variogram fitted here and entered in a simulator with sill 1 has the
wrong nugget-to-sill ratio unless the user also ticks `standardize`. The docs (`types.spatial.ts:73`)
say "DMD-weighted" but not what that implies.

Smallest acceptable fix: either

* use TVD-thickness weights or declustering weights for the transform and say so; or
* transform the analysed population itself (nodes or blocks) after blocking.

In addition, always report the analysed nscore variance and warn when it differs from 1 by more
than about 10 %.

### F6 (misleading): The trend-surface F-test p-value assumes independent residuals, so "significant" trends appear in stationary fields
`logatlas/analysis/kriging.py:347-349`, reported as `pValue` (`types.spatial.ts:384-386`).
This is the classical OLS F-test. Spatially correlated residuals make it strongly anti-conservative
(Haining, *Spatial Data Analysis*, 2003, ch. 9; Clifford, Richardson & Hemon 1989).

`scripts/l2.py`: stationary field with no trend, 9 random wells in 5 km, F-test at 5 %:

| field range | rejection rate |
|---|---|
| 1 km | 7 % |
| 3 km | 22 % |
| 6 km | 40 % |

Drogon Valysar mean PHIT reports p = 0.045 with 9 wells. The trend-caution warning fires only for
n < 3p, so it does not fire at n = 9 (`spatial.py:951`).

Smallest acceptable fix: a sentence in the result or UI saying that the p-value assumes uncorrelated
residuals and is optimistic when the property is spatially continuous. Optionally, give a
geostatistical alternative: compare UK and OK by cross-validation, which the tool already computes.

### F7 (misleading): The declustering cell-size choice picks an extreme of a noisy curve; with 7 to 9 wells there is no warning
`logatlas/analysis/spatial.py:1022-1023` chooses the cell size of the minimum declustered mean when
the mean of the curve is below the naive mean, otherwise the maximum. With few locations the curve
is flat, and its minimum or maximum mostly reflects noise and the offsets. Selecting an extreme from
25 candidates biases the result towards over-correction.

Standard guidance is to choose the cell size from the nominal spacing of the sparse area, and to use
the minimum or maximum only when preferential sampling is evident (Deutsch 1989; Pyrcz & Deutsch,
*Declustering and debiasing*, CCG). The only warning fires below 5 locations (`spatial.py:1033`).

Results (`scripts/d2.py`):

| project / zone | wells | naive | declustered | choice | weight factors |
|---|---|---|---|---|---|
| Drogon Valysar | 9 | 0.1903 | 0.1809 | min | 0.64-1.50 |
| Volve Hugin | 7 | 0.196 | 0.203 | max | - |

The numbers are plausible, but nothing tells the user that they cannot be distinguished from 0.
Fix: warn below about 15-20 locations, and report the spread of `declusteredMeans` next to the chosen
value.

### F8 (gap): Nothing checks that a supplied kriging model matches the data in units or support
`interpolate_map` accepts any `VariogramModelSpec` (`spatial.py:850-852`). The natural workflow is
to fit a variogram on log samples or pseudo-blocks, possibly standardised or normal-scored, and pass
it to a map of per-well zone averages. That model has the wrong sill: point or thin-layer support,
or units of 1 / nscore. The weights are invariant to a common scaling of the model, but the kriging
standard deviation and the nugget-to-sill ratio are not.

The variogram result carries `standardize` and `transform`, but the model spec does not, so
`interpolate` cannot detect the mismatch. Fix: carry `units` (raw / standardised / nscore / log)
with the model, and warn when the model sill differs from the variance of the mapped values by more
than a factor of about 2. Mention support (sample vs zone average) in the docs.

### F9 (minor): Ordinary and universal kriging produce negative values for non-negative variables, with no clip or warning
Volve Hugin thickness: OK map minimum -3.4 m, UK1 map minimum -37 m (`scripts/s2.py`). This is
standard kriging behaviour, but `interpolate_map` returns it silently. Fix: warn when the estimate
leaves the data's physical bounds (thickness and depth >= 0; fractions in [0, 1]).

Separately, for the geometry reviewer: Volve Hugin TVD thicknesses of 217-282 m in F-14 and F-15 D
look implausible. These wells have approximated trajectories.

### F10 (minor): Normal-score ties are broken by data order (well, then MD), not at random
`variogram.py:124` uses `argsort(kind="stable")`. Tied values, such as clipped VSH = 0 or 1 or
PHIT = 0 (Volve VSH: 3631 samples at 1.0 and 2278 at 0.0), receive distinct scores in MD order.
That creates small artificial vertical continuity.

Effect on the Volve VSH vertical nscore variogram, lags 1-5 (`scripts/n1.py`):

* stable order: 0.085 / 0.186 / 0.260 / 0.306 / 0.323
* random tie-break: 0.090 / 0.184 / 0.253 / 0.296 / 0.312

GSLIB `nscore` breaks ties at random, or by despiking. Fix: random tie-breaking with a fixed seed,
or give tied values a common score.

### F11 (minor): The vertical bandwidth makes deviated wells contribute only to short lags
`spatial.py:578` sets the default bandwidth to max(5, 2 x lag). In a well deviated by theta, a TVD
lag h has a lateral offset of h x tan(theta). For a 30 degree well with a 5 m bandwidth, pairs beyond
8.7 m are dropped. The population of wells therefore changes with lag, a known gamv effect. This is
standard behaviour, but it is undocumented in `VerticalVariogramResult`. Petrel computes vertical
variograms along grid layers k, which is closer to the `stratigraphic` option. Fix: one sentence in
the docs; optionally report, per lag, how many wells contribute.

### F12 (minor): Empty lags are counted as "fewer than 30 pairs"
Volve Hugin vertical PHIT uses an automatic maximum lag of 41 m, but runs end near 27 m. Eight of the
25 lags are empty, and the warning reads "fewer than 30 pairs in 8 of 25 lags" (`scripts/v1.py`).
Cap the automatic maximum lag at the longest run span, and count empty lags separately.

### F13 (minor): Docstring disagrees with the code
`variogram.py:514` says `fit_anisotropic` returns `(VariogramModel, wsse)`; it returns a 3-tuple with
an at-bound flag.

### F14 (minor, stated approximation): Pseudo-blocks mix supports, and horizontal-well layer assignment relies on IDW-interpolated tops and bases
`spatial.py:221-322`. Vertical-well blocks are one proportional layer at one X,Y. Horizontal-well
blocks are 50 m of lateral travel. Samples of high-angle or partial runs are placed in layers using
zone top and base interpolated by inverse distance (power 2) from steep complete runs. Samples that
fall outside the interpolated zone are clipped into layer 0 or n-1 (`spatial.py:265`), without a
count or warning.

This is a reasonable approximation and is documented in `types.spatial.ts:170-174`, but its error
grows with the distance from the steep wells. Fix: report the number of clipped samples, and the
distance from each horizontal-well block to the nearest steep reference.

## Confirmed correct

* **Ordinary kriging** estimate, kriging standard deviation and exactness at data points, for
  spherical and exponential models with a nugget. Agrees with PyKrige 1.7.3 to 3e-12 on 300 targets
  (`scripts/k1_tool.py`, `scripts/k1_ref.py`). The covariance-form variance sigma^2 = C(0) -
  lambda'c0 - mu'f0 is correct. The estimate is exact at data (|est - z| < 5e-12), and the standard
  deviation there is 3e-7. The documented convention, "nugget = micro-scale variance, exact
  interpolation", is GSLIB's.
* **Dubrule (1983) closed-form leave-one-out** for OK: equals brute-force PyKrige re-solves to 2e-12
  in both estimate and standard deviation. The correction for the 1e-10 regularisation is correct.
* **Universal kriging** (linear and quadratic drift on centred and scaled coordinates): estimate and
  variance equal an independent gamma-form solver on raw coordinates to 5e-12 (`scripts/k2.py`).
* **Model functions and the practical-range convention**: exponential and gaussian reach
  0.9502 = 1 - e^-3 of the partial sill at `range`; spherical reaches 1. Sill is the total sill,
  and gamma(0) = 0. This matches `types.spatial.ts:11-14` and the GSLIB / Petrel convention. Note
  that PyKrige's gaussian uses (4/7)a, so its ranges differ from these by about 1 %.
* **Geometric anisotropy**: `reduced_distance` and `ellipse_range` are mutually consistent (a vector
  of ellipse-range length in any azimuth has reduced distance equal to the major range), and the
  azimuth is clockwise from north (`scripts/t1.py`).
* **Directional mask**: undirected, half-angle tolerance, bandwidth measured perpendicular to the
  direction line, as in GSLIB gamv. Checked at azimuth 20 with tolerances 22.5 and 15, and with
  azimuth 200 (`scripts/t1.py`).
* **Series (vertical) variogram** with NaN gaps, two runs (one deviated 40 degrees) and a bandwidth:
  pair counts identical, and gamma equal to a brute-force pair loop to 6e-16 (`scripts/sv.py`).
  Pairs never cross runs.
* **WLS weights** are N/h^2, as stated (gstat method 7). The nugget <= sill constraint holds by
  construction.
* **Cell declustering**: weights equal an independent GSLIB-`declus`-style implementation (equal
  weight per occupied cell, 1/n_in_cell within it, diagonal origin offsets) to 3e-18, at 4 cell sizes
  (`scripts/d1.py`).
* **Moran's I statistic** for raw values equals an independent computation. Its permutation test on
  raw values has the correct size (4.9 % at 5 %, `scripts/m1.py`). Only the residual use is wrong
  (F2).
* **Trend surface**: coefficients, gradient per metre (matches raw-coordinate OLS), gradient azimuth
  (direction of increase, clockwise from north), F, p, R^2 and adjusted R^2 equal an independent
  computation (`scripts/t1.py`).
* **Grid convention**: x0, y0 are the centre of the SW cell, row 0 is south, row-major [ny, nx], as
  documented (`scripts/t1.py`). The variogram-map grid is consistent with it.
* **IDW** (all wells and k nearest) equals an independent computation to 3e-13 and is exact at data
  (`scripts/i1.py`).
* **Caution with few wells, where present**: the horizontal variogram warns below 10 wells. The
  anisotropy result is marked `reliable: false`, with reasons, on both samples (Drogon: 0 directions
  with 3 lags of 30+ pairs; Volve: the same, plus an unresolved major range). The variogram-map
  warning counts thin cells, and lateral trend warns for n < 3p. These are appropriate; the gaps are
  in the kriging and trend outputs (F2, F3, F6, F7).

## Not reviewed

* The correctness of `pseudo_blocks` layer assignment against the Drogon grid layering (I checked
  only by reading). `zone_values`, `well_zone_table` and `zone_intervals` (inputs from other modules)
  were not reviewed.
* `variogram_map_bins` and `fit_directional` / `fit_anisotropic`: read and covered by the repository
  tests, not re-derived numerically by me.
* `merge_coincident` (union-find): read only.
* The UI rendering of these results (whether `modelNote`, `reasons` and `warnings` are shown).
* Performance and large-grid behaviour.

## Resolution

Fixed on branch `worktree-agent-a548ee97f524b49a3` (commits below). Each fix has a test that asserts
numbers; the reviewer's scripts were re-run against the fixed code. Test suite: 346 passed, 1 skipped;
svelte-check clean; e2e smoke passed.

* **F1 - fixed** (7821f9f). A gaussian model is always kriged with a nugget of at least 1 % of the sill
  (`GAUSSIAN_MIN_NUGGET`; 0.1 % still gave weights of 5.6 and negative porosity on the review's case), and
  the change is reported in `warnings`. Every fit (`fit_variogram`, `fit_directional`, `fit_anisotropic`, so
  also `modelType: 'best'`) bounds the gaussian nugget fraction at 1 %. `Kriging` computes the condition
  number of the system (covariance as correlation) and refuses above 1e10 with a clear message; the largest
  |weight| on the map is reported (`krigingDiagnostics`) and warned above 3. The review's case (`k3.py`,
  range 4 km): estimate 0.180-0.213 and max |weight| 2.7, against -13.2 / 5.9 and 214 before.
* **F2 - fixed** (51343ae). Moran's I of trend residuals now uses the regression-residual null:
  E[I] = (n/S0) tr(MW)/(n-p) and Var[I] by Cliff & Ord, p-value from Monte Carlo draws of the exact null
  (iid normal errors -> residuals of the same design -> I). Checked by simulation in the tests: E[I] = -0.214
  on the review's configuration (was -0.125); the analytic variance matches the simulated one within 10 %;
  size 4-5 % at nominal 5 % for plane and quadratic trends (was 0 %); power with 20 wells and a 3 km range
  > 0.35 and at least 1.8 times the former test's. `MoranResult` gains `variance` and `null`.
* **F3 - fixed** (7821f9f, 09d894d, 413226f). The fallback is an assumption, so it now goes into `warnings`
  ("ASSUMED model ... its kriging standard deviation is not calibrated"); `stdCalibrated` / `stdNote` say how far
  the std can be trusted, and the Map view labels the std colour bar and the hover read-out "not calibrated".
  The MSSE is interpreted in `warnings` and in the cross-validation card ("MSSE 4.9: the kriging standard
  deviation is about 2.2 times too small"), with `summary.stdRatio = sqrt(MSSE)`. A cross-validation r below 0.3
  is warned. The fallback sill uses ddof = number of trend terms (ddof 1 for ordinary kriging). An auto-fit
  from fewer than 20 wells is flagged as poorly constrained. `calibrateStd` (an explicit option, a Map-panel
  toggle) multiplies the nugget and sill by the MSSE, so the std scales by sqrt(MSSE) and the estimate is
  unchanged. Deferred: a pure-nugget fallback when Moran's I is not significant. With 7-9 wells that test has
  power 0.1-0.3, so "not significant" cannot justify a flat map; the assumed model is labelled instead.
* **F4 - fixed** (7821f9f, 09d894d). The fit weights are now the pair counts N_j (gstat method 1). I compared
  N/h^2, Cressie's N/gamma^2 and N on six sample variograms. With N/h^2, lag 1 got 72-95 % of the weight; with
  Cressie it still got 25-68 %, because gamma is smallest there, and that criterion is biased upwards. N alone
  gave the highest unweighted R^2 in 5 of 6 cases (Drogon Valysar 0.98, was 0.80). `FitQuality.r2Unweighted`
  is reported next to the weighted R^2 in the Spatial view. A rising tail (last third of the lags more than
  10 % above the middle third) sets `sillReached: false` and warns "no sill reached within ... m". A model more
  than 15 % off over the last third of the lags is warned. The modelling-parameters strip marks such ranges
  "no sill". On Valysar the fit now runs into the range limit, and both warnings fire.
* **F5 - fixed** (ff80cac). `nscore` is applied to the analysed population: the resampled nodes (vertical,
  and the pilot that picks the automatic lag) or the pseudo-blocks (horizontal, variogram map, anisotropy),
  each counted once, as in the variogram and its `variance`. Analysed variance after nscore: Drogon Valysar
  vertical 0.999 (was 2.30), horizontal 0.987 (was 1.85), Volve Hugin vertical 1.00 (was 0.81). A well holding
  more than 50 % of the analysed nodes or blocks is warned.
* **F6 - fixed** (51343ae, 413226f). `lateral_trend` returns `pValueIndicative` (fewer than 30 wells, or the
  residual Moran's I is significant) and `pValueNote` (the independence assumption, and to compare with/without
  trend by cross-validation instead). The Spatial and Map views show "(indicative)" and the note, and the reading
  says "Indicative lateral trend". The reviewer's false-positive rates (7 / 22 / 40 %) are in the docstring and
  in `types.spatial.ts`, not in the UI.
* **F7 - fixed** (fe42a90). The default cell size is now the nominal spacing of the sparse area: the 90th
  percentile of the distance to the nearest location of another well. It does not depend on the noisy curve.
  On 200 synthetic clustered layouts it removes about 2/3 of the bias (error 0.087 vs naive 0.26; the extreme
  rule gets 0.042). On 9 unclustered wells it moves the mean by 0.06 data standard deviations, where the extreme
  rule moves it by 0.16 (pure noise). The extreme rule stays available (`cellChoice: 'extreme'`). Below 20
  locations a warning gives the naive mean, the declustered mean and `meanSpread` over the cell sizes.
* **F8 - fixed** (7821f9f, 413226f). Models returned by `variogram` carry `units` (raw / standardized / nscore /
  log). `interpolate_map` warns when a supplied model is not in raw units, or when its sill is outside 0.5-2
  times the unbiased variance of the mapped values or trend residuals. Support (log samples or blocks vs zone
  averages) is documented on `VariogramModelSpec`.
* **F9 - fixed** (7821f9f, 413226f). The physical limits are: thicknesses and std >= 0; ntg and fraction curves
  (porosity, Sw, Vsh, NTG) in [0, 1]; perm, resistivity and GR >= 0. Cells outside them are counted in
  `bounds` and warned (Volve Hugin thickness, OK: 68 cells down to -3.4 m; UK1: 607 cells down to -37 m).
  `clip` (Map-panel toggle) truncates them.
* **F10 - fixed** (ff80cac). Normal-score ties are broken at random with a fixed seed (GSLIB practice). A test
  checks that the tied scores are uncorrelated with data order and that the result is deterministic.
* **F11 - fixed (docs), partly deferred.** The bandwidth / deviation effect is documented on
  `VerticalVariogramResult`. Deferred: per-lag counts of contributing wells; that needs a per-well pair count per
  lag on every call (the `perWell` option already gives it on request).
* **F12 - fixed** (09d894d, 7821f9f). Empty lags are counted separately from thin ones. The automatic vertical
  maximum lag is shrunk to the last lag class that has pairs. Capping at the longest run span, as proposed,
  would not help: on Volve Hugin the runs are longer than 41 m, but pairs stop at 28 m because of the bandwidth
  on deviated runs. Volve Hugin now uses lags up to 28 m with no empty class.
* **F13 - fixed** (7821f9f). The `fit_anisotropic` docstring now states the 3-tuple it returns.
* **F14 - partly fixed** (4675e7d). Samples clipped into the top or bottom layer are counted and warned. The
  count shows the approximation is poor on the samples: 43 % of Drogon Valysar samples (horizontal 55_33-A-4)
  and 55 % of Volve Hugin samples (F-1 C, F-11 B) fall outside the top/base interpolated from the steep wells.
  Deferred: a better local frame (using each high-angle run's own entry and exit picks) and the distance to the
  nearest steep reference. A run's entry and exit picks cannot be used as zone top and base until zonation says
  through which boundary a run enters and leaves: F-11 B re-enters Hugin several times. This should follow the
  well-data fix that posts picks at the crossing position.
  **Follow-up (well-data fix agent, commits 52bd412 and 4770ee0):** runs with a valid top-to-base crossing are now the reference; every other run uses the interpolated zone frame shifted through its own top or base crossing, and samples that still fall outside are left out and counted instead of being pushed into the end layers. Samples without a layer: Drogon Valysar 43 % -> 0 %, Volve Hugin 55 % -> 11.6 %.