/**
 * Wire types for the geostatistics endpoints (logatlas/api/endpoints_spatial.py,
 * numerics in logatlas/analysis/{variogram,kriging,spatial}.py).
 * Owned by the SPATIAL agent; keep in sync with the Python return values.
 *
 * Conventions used throughout
 * ---------------------------
 * - Lengths in metres; x/y projected map coordinates; TVDSS positive DOWN.
 * - AZIMUTH: degrees clockwise from north (+y). 0 = N-S direction, 90 = E-W. Directions are
 *   undirected, so azimuths are reported in [0, 180) where that matters.
 * - VARIOGRAM MODELS: `sill` is the TOTAL sill (nugget + partial sill). `range` is the PRACTICAL
 *   range for every model type: spherical reaches the sill exactly at `range`; exponential
 *   (1 - exp(-3h/a)) and gaussian (1 - exp(-3h^2/a^2)) reach 95 % of the partial sill at `range`.
 *   gamma(0) = 0; the nugget is the jump just after the origin.
 * - MAP GRIDS (`GridSpec`): `x0, y0` is the CENTRE of the first (south-west) cell. 2-D arrays are
 *   row-major with shape [ny, nx]: element [j * nx + i] is at x = x0 + i*dx, y = y0 + j*dy.
 *   Row 0 is the SOUTHERNMOST row (y increases with j) - flip rows when drawing top-down.
 * - Missing values: `null` in plain JSON, NaN inside typed arrays.
 * - Every endpoint takes the standard `filter` (see Filter in ./types). `zone`, when given,
 *   replaces `filter.zones`.
 */
import type { Filter, Cutoff } from './types';

export type ModelType = 'spherical' | 'exponential' | 'gaussian';
export type Transform = 'none' | 'nscore' | 'log';

/** Units of a variogram model: of the data it was fitted to. */
export type ModelUnits = 'raw' | 'standardized' | 'nscore' | 'log';

/** Variogram model. Units of nugget/sill are those of gamma (standardised when `standardize`).
 *  GAUSSIAN models: fits never return a nugget below 1 % of the sill, and kriging raises a smaller
 *  nugget to 1 % (a gaussian without nugget makes the kriging system near-singular: weights of
 *  200+ and estimates far outside the data range). */
export interface VariogramModelSpec {
  type: ModelType;
  nugget: number;
  /** total sill = nugget + partial sill */
  sill: number;
  /** practical range, metres (major-direction range when anisotropic) */
  range: number;
  /** interpolate_map only: geometric anisotropy major direction (deg from north). Default 0. */
  azimuth?: number;
  /** interpolate_map only: minor range / major range, (0, 1]. Default 1 (isotropic). */
  ratio?: number;
  /** units of the data the model was fitted to (set on models returned by `variogram`).
   *  interpolate_map maps raw per-well ZONE values: a model in other units, or fitted on log samples /
   *  pseudo-blocks (a different SUPPORT: point or thin-layer instead of zone average) has the wrong
   *  sill. Kriging weights are unaffected by a common scale, the kriging std and the nugget-to-sill
   *  ratio are not; interpolate_map warns when units != 'raw' or the sill is outside 0.5-2x the
   *  variance of the mapped values. */
  units?: ModelUnits;
}

/** Experimental variogram, one entry per lag class [edges[k], edges[k+1]). */
export interface LagValues {
  /** mean separation of the pairs in the class (null when the class is empty) */
  h: (number | null)[];
  /** semivariance (null when empty) */
  gamma: (number | null)[];
  nPairs: number[];
}

/** Model fitting is weighted least squares with weights = nPairs of each lag (gstat fit.method 1).
 *  (Formerly nPairs / h^2, which gave the first vertical lag 72-95 % of the weight and ignored the
 *  long lags.) */
export interface FitQuality {
  /** weighted SSE / sum of weights; weights = nPairs */
  wsse: number | null;
  /** unweighted RMS misfit over the lags used */
  rmse: number | null;
  /** pair-weighted R^2 of model vs experimental gamma */
  r2: number | null;
  /** R^2 with every lag counted equally - shows a misfit at long, less populated lags */
  r2Unweighted: number | null;
  nLagsUsed: number;
}

/** Model evaluated on 100 points from h = 0 to the last lag edge (first point is (0, 0)). */
export interface ModelCurve {
  h: number[];
  gamma: number[];
}

// ======================================================================= variogram
export interface VariogramParams {
  curve: string;
  /** default 'vertical' */
  direction?: 'vertical' | 'horizontal';
  zone?: string | null;
  filter?: Filter;
  /** 'log' = log10 of the samples (non-positive values dropped, with a warning).
   *  'nscore' = normal-score transform of the ANALYSED data - the resampled nodes (vertical) or the
   *  pseudo-blocks (horizontal), each counted once as in the variogram - so they are N(0, 1) and the
   *  sill is ~1, as needed for SGS. Ties are broken at random (fixed seed), not in depth order.
   *  Default 'none'. */
  transform?: Transform;
  /** divide gamma by the variance of the analysed (blocked) data so the sill is ~1. Default false. */
  standardize?: boolean;
  /** number of lag classes. Default 25 (vertical) / 12 (horizontal). */
  nLags?: number;
  /** lag class width, metres. Default: automatic (see VariogramResult.autoLag). */
  lag?: number;
  /** evaluate this model instead of fitting one (fit quality is still reported) */
  model?: VariogramModelSpec;
  /** 'auto' (default) fits when no model is given; 'none' returns the experimental variogram only */
  fit?: 'auto' | 'none';
  /** model type to fit; 'best' (default) fits all three and keeps the lowest weighted SSE */
  modelType?: ModelType | 'best';
  /** lags with fewer pairs are excluded from the fit. Default 30 (vertical) / 10 (horizontal). */
  minPairs?: number;

  // ---- vertical only
  /** 'tvdss' (default) or 'stratigraphic' = proportional position in the zone run x mean zone
   *  thickness (complete runs), removing thickness variation between wells. */
  coordinate?: 'tvdss' | 'stratigraphic';
  /** resampling step along the vertical coordinate, metres. Default max(native step, lag/5, maxLag/200). */
  step?: number;
  /** vertical: pairs (and resampled nodes) whose horizontal offset exceeds this are dropped, so
   *  high-angle wells do not contaminate the vertical variogram. Default max(5, 2*lag).
   *  horizontal: max distance of a pair from the azimuth line (directional only; default none). */
  bandwidth?: number;
  /** vertical: also return one variogram per well. Default false. */
  perWell?: boolean;

  // ---- horizontal only
  /** proportional layers per zone for pseudo-blocking (1 = whole-zone average). Default 10. */
  nLayers?: number;
  /** a run's samples within a layer are cut every this many metres of lateral travel, so a
   *  horizontal well yields several laterally distinct blocks. Default 50. */
  horizontalStep?: number;
  /** directional variogram azimuth (deg from north). Omit for omnidirectional. */
  azimuth?: number | null;
  /** half-angle tolerance around `azimuth`, degrees. Default 22.5. */
  azimuthTolerance?: number;
}

export interface VariogramPerWell {
  well: string;
  h: (number | null)[];
  gamma: (number | null)[];
  nPairs: number[];
}

interface VariogramCommon {
  curve: string;
  zone: string | null;
  transform: Transform;
  standardize: boolean;
  lags: LagValues;
  /** lag class edges, length nLags + 1, starting at 0 */
  edges: number[];
  lag: number;
  nLags: number;
  /** true when `lag` was chosen automatically */
  autoLag: boolean;
  /** variance of the analysed data (resampled nodes / pseudo-blocks), after transform, before standardising */
  variance: number;
  /** level to draw as the theoretical sill: 1 when standardised, else `variance` */
  theoreticalSill: number;
  /** fitted or given model (with `units`); null when fit = 'none' or the fit was impossible */
  model: VariogramModelSpec | null;
  modelSource: 'fitted' | 'given' | null;
  /** false when the experimental variogram is still rising at the last lags (pair-weighted mean of
   *  the last third of the lags > 1.1 x that of the middle third): no sill within the analysed
   *  distance, so the model's sill and range only describe the part seen (a warning says so).
   *  null with fewer than 6 usable lags. */
  sillReached: boolean | null;
  fitQuality: FitQuality | null;
  /** every model type tried (modelType 'best' -> three), with its quality; [] when not fitted */
  candidates: (VariogramModelSpec & FitQuality)[];
  modelCurve: ModelCurve | null;
  /** number of data values analysed (resampled nodes / pseudo-blocks) */
  n: number;
  /** raw log samples behind them */
  nSamples: number;
  /** wells contributing pairs, and their names */
  nWells: number;
  wells: string[];
  /** e.g. "fewer than 30 pairs in 4 of 12 lags; 2 of 12 lags are empty", "fitted range ran into its
   *  upper limit...", "the experimental variogram is still rising...", "the model is 25 % below the
   *  experimental variogram over the last third of the lags", "well X provides 79 % of the analysed
   *  blocks..." */
  warnings: string[];
}

/** Vertical: pairs within one well and one contiguous zone run (unzoned stretches count as runs
 *  with coordinate 'tvdss'). Each run is first block-averaged (DMD-weighted) to nodes `step` apart
 *  along the vertical coordinate; pairs are formed by shifted differences of those nodes.
 *  Automatic lag: a fine pilot variogram finds the separation where gamma first reaches 90 % of
 *  the variance; max lag = 3x that (capped at half the typical run length), then shrunk to the last
 *  lag class that has pairs; lag = maxLag / nLags.
 *  Deviated wells: a pair h apart in TVD along a well inclined at theta is h*tan(theta) apart
 *  laterally; pairs beyond `bandwidth` are dropped (GSLIB gamv). A 30-degree well with the default
 *  5 m bandwidth therefore contributes only up to ~8.7 m, so the set of wells behind each lag
 *  changes with the lag. The 'stratigraphic' coordinate is closer to layer-wise (grid k) variograms. */
export interface VerticalVariogramResult extends VariogramCommon {
  direction: 'vertical';
  coordinate: 'tvdss' | 'stratigraphic';
  step: number;
  bandwidth: number;
  perWell: VariogramPerWell[] | null;
}

/** Horizontal: pseudo-blocks = DMD-weighted average per (well zone run, proportional layer,
 *  `horizontalStep` chunk of lateral travel) at the mean X,Y of its samples. Pairs only between
 *  blocks of the SAME zone and layer. Automatic lag: (half the maximum pair separation) / nLags.
 *  Runs that cross the zone once, top to base, at a low apparent inclination use their own top and
 *  base. Other runs (laterals, high-angle crossings) take the zone top/base interpolated (inverse
 *  distance) from those wells, shifted to pass through the boundary crossing the run itself makes
 *  (its entry or exit pick). This is an approximation whose error grows with the distance from the
 *  reference wells and mixes supports (vertical-well blocks = one layer at one X,Y; horizontal
 *  blocks = `horizontalStep` m of lateral travel). Samples still outside that frame, or of runs with
 *  no reference and no crossing, are LEFT OUT and counted in a warning - never forced into the
 *  top/bottom layer (Drogon Valysar: 0 % left out, was 43 % clipped; Volve Hugin: 12 %, was 55 %). */
export interface HorizontalVariogramResult extends VariogramCommon {
  direction: 'horizontal';
  nLayers: number;
  horizontalStep: number;
  azimuth: number | null;
  azimuthTolerance: number | null;
  bandwidth: number | null;
  /** largest separation between two blocks in one layer, metres */
  maxSeparation: number;
  perWell: null;
}

export type VariogramResult = VerticalVariogramResult | HorizontalVariogramResult;

// =================================================================== variogram_map
export interface VariogramMapParams {
  curve: string;
  zone?: string | null;
  filter?: Filter;
  /** default 10 */
  nLayers?: number;
  /** default 50 */
  horizontalStep?: number;
  /** cell size of the lag grid, metres. Default (half the max separation) / nLags. */
  lag?: number;
  /** cells on each side of the origin. Default 10 -> 21 x 21 grid. */
  nLags?: number;
  transform?: Transform;
  standardize?: boolean;
}

export interface VariogramMapResult {
  curve: string;
  zone: string | null;
  transform: Transform;
  standardize: boolean;
  lag: number;
  nLags: number;
  nLayers: number;
  horizontalStep: number;
  /** shape [ny, nx] = [2*nLags+1, 2*nLags+1]; NaN where no pairs. Point-symmetric. */
  gamma: Float32Array;
  /** shape [ny, nx]; pair counts (each pair counted at +(dx,dy) and -(dx,dy)) */
  nPairs: Int32Array;
  /** lag grid: x = dx offset (east +), y = dy offset (north +); x0 = y0 = -nLags*lag is the centre
   *  of the first cell; row 0 = most southerly dy. Cell centres sit on multiples of `lag`. */
  grid: GridSpec;
  variance: number;
  theoreticalSill: number;
  /** number of pseudo-blocks */
  n: number;
  /** distinct pairs before mirroring */
  nPairsTotal: number;
  warnings: string[];
}

// ===================================================================== anisotropy
export interface AnisotropyParams {
  curve: string;
  zone?: string | null;
  filter?: Filter;
  /** default [0, 22.5, ..., 157.5] */
  azimuths?: number[];
  /** default 22.5 */
  azimuthTolerance?: number;
  bandwidth?: number | null;
  lag?: number;
  /** default 10 */
  nLags?: number;
  nLayers?: number;
  horizontalStep?: number;
  transform?: Transform;
  standardize?: boolean;
  /** default 'spherical' ('best' is not accepted here) */
  modelType?: ModelType;
  /** default 10 */
  minPairs?: number;
}

export interface AnisotropyDirection {
  /** degrees from north, in [0, 180) */
  azimuth: number;
  lags: LagValues;
  /** range of this direction from the joint fit (common nugget/sill); null if not fittable */
  range: number | null;
  /** range hit a fitting limit: not resolved by the data */
  rangeAtBound: boolean;
  nPairs: number;
  nLagsWith30Pairs: number;
  /** curve with the common nugget/sill and this direction's range */
  modelCurve: ModelCurve | null;
}

export interface AnisotropyResult {
  curve: string;
  zone: string | null;
  transform: Transform;
  standardize: boolean;
  modelType: ModelType;
  /** common nugget / total sill of the per-direction fit */
  nugget: number | null;
  sill: number | null;
  lag: number;
  nLags: number;
  azimuthTolerance: number;
  bandwidth: number | null;
  nLayers: number;
  horizontalStep: number;
  directions: AnisotropyDirection[];
  /** ONE geometric-anisotropy model fitted jointly to all directional variograms (more robust
   *  than an ellipse through independently fitted ranges). Range in direction t:
   *  majorRange / sqrt(cos^2(t - majorAzimuth) + sin^2(t - majorAzimuth) / ratio^2). */
  ellipse: {
    /** degrees from north, [0, 180) */
    majorAzimuth: number;
    majorRange: number;
    minorRange: number;
    /** minorRange / majorRange, (0, 1] */
    ratio: number;
    nugget: number;
    sill: number;
    type: ModelType;
  } | null;
  /** false whenever `reasons` is non-empty or no ellipse could be fitted */
  reliable: boolean;
  /** why the result should not be trusted (thin pair counts, unresolved ranges, few wells...) */
  reasons: string[];
  variance: number;
  n: number;
  nWells: number;
}

// =================================================================== per-well values
/** Per-well zone variables, exactly as in logatlas.analysis.zones.zone_values (shared with the
 *  statistics tables). 'mean' | 'mean_net' | 'std' | 'min' | 'max' need `curve`; 'net_thickness'
 *  and 'ntg' (and 'mean_net') need `net` cutoffs. Thickness = vertical (TVD) thickness along the path. */
export type ZoneVariable =
  | 'mean' | 'mean_net' | 'std' | 'min' | 'max'
  | 'thickness' | 'md_thickness' | 'net_thickness' | 'ntg' | 'top_depth' | 'base_depth';

/** Map grid request. Priority: cellSize (square cells); else both nx and ny (exact counts, cells may
 *  be rectangular); else one of them (square cells, the other count from the aspect ratio); else
 *  100 square cells along the longer side. padding (metres added on every side of the data extent) defaults to 10 % of the
 *  longer extent (>= 100 m) for interpolate_map and to 0 for lateral_trend. */
export interface GridRequest {
  nx?: number;
  ny?: number;
  cellSize?: number;
  padding?: number;
}

/** See the header: x0,y0 = centre of the south-west cell; arrays [ny, nx], row 0 = south. */
export interface GridSpec {
  x0: number;
  y0: number;
  dx: number;
  dy: number;
  nx: number;
  ny: number;
}

export interface MoranResult {
  /** global Moran's I */
  i: number;
  /** E[I] under no spatial structure. Raw values: -1/(n-1). Trend residuals (null =
   *  'regression residuals'): (n/S0) tr(MW)/(n-p) with M = I - X(X'X)^-1 X' (Cliff & Ord 1981) -
   *  clearly below -1/(n-1) because OLS residuals are negatively correlated by construction
   *  (9 wells, plane: -0.21 vs -0.125). */
  expected: number;
  /** Var[I] under the null (Cliff & Ord, normal errors); null for raw values (permutation test) */
  variance: number | null;
  /** one-sided p-value for positive autocorrelation, (1 + #{I_null >= I}) / (1 + nPermutations).
   *  Raw values: permutation null. Residuals: Monte Carlo draws of the exact null (iid normal errors
   *  -> residuals of the same trend design -> I); a permutation null would be centred too high and
   *  reject almost never (0 % at 5 % with 9 wells). Size verified ~5 % by simulation. With 7-9 wells
   *  the test still has little power (~0.1-0.3 for a 3 km range in 5 km): "not significant" is not
   *  evidence of no structure. */
  pValue: number;
  /** number of permutations (raw values) or Monte Carlo draws (residuals) */
  nPermutations: number;
  null: 'permutation' | 'regression residuals';
  /** 'idw' = 1/distance (floored at 1 % of the median separation); 'knn' = binary k nearest, symmetrised */
  weights: 'idw' | 'knn';
  k: number | null;
  n: number;
}

// ================================================================== lateral_trend
export interface LateralTrendParams {
  variable: ZoneVariable;
  zone: string;
  curve?: string | null;
  filter?: Filter;
  net?: Cutoff[];
  /** polynomial order, 1 (plane, default) or 2 */
  order?: 1 | 2;
  grid?: GridRequest;
  /** Moran's I weights. Default 'idw'. */
  weights?: 'idw' | 'knn';
  /** neighbours for 'knn'. Default 6. */
  k?: number;
  /** default 999 */
  nPermutations?: number;
  /** drop partially penetrated zones for thickness / depth variables (zone_values). Default true. */
  requireComplete?: boolean;
}

export interface LateralTrendResult {
  variable: ZoneVariable;
  zone: string;
  curve: string | null;
  order: 1 | 2;
  /** number of wells */
  n: number;
  /** coefficients on CENTRED/SCALED coordinates u = (x - centre.x)/scale, v = (y - centre.y)/scale;
   *  terms '1','u','v' (+ 'u^2','uv','v^2' for order 2) */
  coefficients: { term: string; value: number }[];
  centre: { x: number; y: number };
  scale: number;
  r2: number | null;
  r2Adjusted: number | null;
  /** overall F-test of the trend vs a constant */
  fStatistic: number | null;
  /** p-value of that F-test. It ASSUMES INDEPENDENT RESIDUALS; spatially correlated residuals make
   *  it anti-conservative. Simulated with 9 random wells in 5 km and NO trend (stationary spherical
   *  field), p < 0.05 occurs in 7 % / 22 % / 40 % of realisations for ranges 1 / 3 / 6 km (nominal
   *  5 %). Show it with `pValueNote`, and as indicative when `pValueIndicative`. */
  pValue: number | null;
  /** true with fewer than 30 wells (residual correlation cannot be ruled out) or when the residual
   *  Moran's I is significant */
  pValueIndicative: boolean;
  /** one sentence to show next to the p-value (assumption + what to do instead) */
  pValueNote: string;
  residualStd: number | null;
  /** order 1 only: direction of steepest INCREASE (deg from north, [0, 360)) and its magnitude
   *  in value units per km; dzdx/dzdy per metre */
  gradient: { azimuth: number; perKm: number; dzdx: number; dzdy: number } | null;
  grid: GridSpec;
  /** trend surface, shape [ny, nx] */
  surface: Float32Array;
  wells: { well: string; x: number; y: number; value: number; fitted: number; residual: number }[];
  /** null with fewer than 4 wells or constant values */
  moranValues: MoranResult | null;
  /** "is there spatial structure left after the trend?" - tested against the null distribution of
   *  regression residuals (see MoranResult); low power with few wells */
  moranResiduals: MoranResult | null;
  warnings: string[];
}

// ================================================================ interpolate_map
export type InterpolationAlgorithm = 'kriging' | 'idw' | 'nearest' | 'trend';

export interface InterpolateMapParams {
  variable: ZoneVariable;
  zone: string;
  curve?: string | null;
  filter?: Filter;
  net?: Cutoff[];
  /** NOTE: named `algorithm`, not `method` (the API dispatcher reserves `method`). Default 'kriging'. */
  algorithm?: InterpolationAlgorithm;
  /** kriging: variogram model to use (may include azimuth/ratio anisotropy). Omit to auto-fit. */
  model?: VariogramModelSpec;
  grid?: GridRequest;
  /** idw power. Default 2. */
  power?: number;
  /** idw: use only the k nearest wells. Default all. */
  neighbours?: number | null;
  /** kriging: 0 = ordinary kriging (default), 1/2 = universal kriging with a linear/quadratic
   *  drift. algorithm 'trend': polynomial order (0 is treated as 1). */
  trendOrder?: 0 | 1 | 2;
  /** leave-one-out cross-validation. Default true. */
  crossValidate?: boolean;
  /** mask (NaN) cells farther than this from the nearest well, metres */
  maxDistance?: number | null;
  /** mask cells outside the convex hull of the wells expanded by this margin, metres */
  hullMargin?: number | null;
  /** wells closer than this are averaged into one location (sidetracks sharing a slot).
   *  Default max(1 m, 1e-4 x data extent). */
  mergeDistance?: number | null;
  /** see LateralTrendParams.requireComplete */
  requireComplete?: boolean;
  /** truncate the estimate to the variable's physical limits (`InterpolateMapResult.bounds`).
   *  Default false: values outside are only counted and reported in `warnings`. */
  clip?: boolean;
  /** kriging: multiply the model's nugget and sill by the cross-validation MSSE, so the kriging std
   *  scales by sqrt(MSSE) and matches the leave-one-out errors (MSSE = 1). The estimate does not
   *  change. Explicit option, never automatic. Default false. */
  calibrateStd?: boolean;
}

export interface CrossValidationPoint {
  /** well name, or "A + B" for a merged location */
  well: string;
  x: number;
  y: number;
  observed: number;
  /** prediction with this location left out */
  predicted: number;
  /** predicted - observed */
  error: number;
  /** kriging standard deviation of the left-out prediction (kriging only) */
  std: number | null;
  /** error / std (kriging only) */
  standardizedError: number | null;
}

export interface CrossValidationSummary {
  n: number;
  /** mean error (bias), predicted - observed */
  me: number | null;
  rmse: number | null;
  mae: number | null;
  /** correlation observed vs predicted */
  r: number | null;
  /** mean squared standardised error (kriging only; ~1 when the kriging variance is honest).
   *  The kriging std is off by a factor of about sqrt(MSSE): MSSE 5.5 = std about 2.3x too small.
   *  Outside 0.5-2 a warning spells this out. */
  msse: number | null;
  /** sqrt(msse): how many times too small (> 1) or too large (< 1) the kriging std is */
  stdRatio: number | null;
}

export interface InterpolateMapResult {
  variable: ZoneVariable;
  zone: string;
  curve: string | null;
  algorithm: InterpolationAlgorithm;
  grid: GridSpec;
  /** shape [ny, nx]; NaN where masked */
  estimate: Float32Array;
  /** kriging standard deviation, shape [ny, nx] (null for other algorithms). 0 at wells. Only as good
   *  as the variogram model: see `stdCalibrated` / `stdNote`. */
  std: Float32Array | null;
  /** the per-well input values (before merging coincident wells); n = valid samples behind each */
  points: { well: string; x: number; y: number; value: number; n: number }[];
  /** number of wells */
  n: number;
  /** number of distinct locations after merging */
  nLocations: number;
  merged: { wells: string[]; x: number; y: number; value: number; values: number[] }[];
  mergeDistance: number;
  /** kriging: model actually used (azimuth 0 / ratio 1 when isotropic; gaussian nugget >= 1 % of the
   *  sill; nugget and sill x MSSE with calibrateStd) */
  model: Omit<Required<VariogramModelSpec>, 'units'> | null;
  /** 'given' = supplied by the caller; 'fitted' = auto-fitted to the per-well values (to the trend
   *  residuals with trendOrder > 0; flagged as poorly constrained below 20 wells); 'fallback' = too
   *  few wells (< 8) / unreliable fit -> an ASSUMED model, not a result: spherical, nugget 0,
   *  sill = unbiased variance of the values (ddof 1) or of the trend residuals (ddof = number of trend
   *  terms), range = half the maximum well separation. A fallback always adds a warning. */
  modelSource: 'given' | 'fitted' | 'fallback' | null;
  /** human-readable explanation of the model choice */
  modelNote: string | null;
  /** kriging: whether the std can be read as an uncertainty. false for an assumed (fallback) model
   *  or when the cross-validation MSSE is outside 0.5-2; true when MSSE is within it or the std was
   *  rescaled with calibrateStd. null for other algorithms. */
  stdCalibrated: boolean | null;
  /** kriging: one line on how far the std can be trusted (label for the std map); null otherwise */
  stdNote: string | null;
  /** calibrateStd applied: MSSE before rescaling and the factor applied to the std */
  calibration: { msseBefore: number; stdFactor: number } | null;
  /** kriging: condition number of the kriging matrix (covariance as correlation; > 1e10 is refused
   *  as numerically singular) and the largest |weight| on the map (> 3 adds a warning) */
  krigingDiagnostics: { condition: number; maxAbsWeight: number } | null;
  /** physical limits of the variable (thickness, std >= 0; ntg and fraction curves such as porosity,
   *  Sw, Vsh in [0, 1]; permeability, resistivity, GR >= 0), the number of unmasked cells outside
   *  them and whether they were clipped; null when unbounded (depths, other curves) */
  bounds: { min: number | null; max: number | null; nOutside: number; clipped: boolean } | null;
  trendOrder: number;
  power: number | null;
  neighbours: number | null;
  crossValidation: { points: CrossValidationPoint[]; summary: CrossValidationSummary } | null;
  mask: { maxDistance: number | null; hullMargin: number | null; nMasked: number };
  /** of the unmasked estimate */
  range: { min: number | null; max: number | null; mean: number | null };
  warnings: string[];
}

// ==================================================================== declustering
export interface DeclusteringParams {
  curve: string;
  zone?: string | null;
  filter?: Filter;
  /** square cell sizes to test, metres. Default 25 sizes from extent/40 to extent. */
  cellSizes?: number[];
  /** 'spacing' (default): cell size = nominal spacing of the sparsely sampled area = 90th percentile
   *  of the distance from each location to the nearest location of another well. Stable: it does
   *  not depend on the noisy declustered-mean curve. 'extreme': the classic minimum (high values
   *  clustered) / maximum of the curve - use only when preferential sampling is evident; with few
   *  wells it chases noise. With exactly one cellSizes entry, that size is used. */
  cellChoice?: 'spacing' | 'extreme';
  /** 'well' = one zone mean per well (needs zone; default when zone given);
   *  'sample' = log samples, DMD-weighted (default without zone) */
  level?: 'well' | 'sample';
  /** cell-origin offsets averaged per cell size. Default 5. */
  nOffsets?: number;
  /** histogram bins. Default 30. */
  bins?: number;
}

export interface DeclusteringResult {
  curve: string;
  zone: string | null;
  level: 'well' | 'sample';
  /** values in the statistics (wells or samples) */
  n: number;
  nSamples: number;
  /** distinct map locations declustered */
  nLocations: number;
  nWells: number;
  cellSizes: number[];
  /** declustered mean for each cell size (the classic curve; plot against cellSizes with the naive mean as a line) */
  declusteredMeans: number[];
  nOffsets: number;
  /** how the cell size was chosen: 'spacing' (default rule, see cellChoice), 'min' / 'max'
   *  (cellChoice 'extreme': high values clustered -> minimum of the curve, else maximum), 'given'
   *  (one cell size supplied) */
  choice: 'spacing' | 'min' | 'max' | 'given';
  chosenCellSize: number;
  /** smallest and largest declustered mean over cellSizes: with few locations (< 20, warned) the
   *  difference from the naive mean is often within this spread */
  meanSpread: { min: number; max: number };
  /** naive = equal weights per well ('well') or DMD (thickness) weights ('sample') */
  naive: { mean: number; std: number };
  declustered: { mean: number; std: number };
  /** fraction of total weight per well, naive and declustered; weightFactor = declustered / naive */
  wells: { well: string; naiveFraction: number; declusteredFraction: number; weightFactor: number | null }[];
  /** weighted histogram inputs: bin edges (bins + 1) and relative frequencies (each sums to 1) */
  histogram: { edges: number[]; naive: number[]; declustered: number[] };
  warnings: string[];
}

// ==================================================================== well_spacing
export interface WellSpacingParams {
  zone?: string | null;
  filter?: Filter;
  /** pairwise histogram bins. Default 20. */
  bins?: number;
}

export interface SpreadSummary {
  n: number;
  min: number | null;
  p10: number | null;
  median: number | null;
  mean: number | null;
  p90: number | null;
  max: number | null;
}

export interface WellSpacingResult {
  zone: string | null;
  /** which location represents each well: the zone midpoint (zone given), the thickness-weighted
   *  midpoint of the selected zones, or the mean position of the selected samples (no zonation) */
  basis: string;
  n: number;
  wells: { well: string; x: number; y: number; nearestDistance: number | null }[];
  /** nearest-neighbour distance distribution, metres */
  nearest: SpreadSummary;
  /** histogram of all well-pair distances: which variogram lags are actually supported */
  pairwise: { edges: number[]; counts: number[]; nPairs: number; max: number | null };
  hullAreaKm2: number;
  /** null when the hull area is 0 (fewer than 3 non-collinear wells) */
  wellsPerKm2: number | null;
}
