/**
 * Wire types for the statistics endpoints (logatlas/api/endpoints_stats.py, built on
 * logatlas/analysis/{zones,stats,trends}.py). Keep exactly in sync with the Python results.
 *
 * Conventions shared by every endpoint here
 * -----------------------------------------
 * - Every method takes the standard `filter` param (see `Filter` in ./types).
 * - WEIGHTING: sample statistics (means, std, percentiles, histograms, fits, Pearson r) are
 *   weighted by the filter's `weighting` - along-hole sample length (DMD, metres) by default, so
 *   irregular or mixed sample rates do not bias results (a sample beside a gap in the log
 *   represents at most half the local sampling step on that side). Along-hole weighting lets a
 *   long lateral carry most of the weight of a pooled number: `filter_summary` reports that
 *   share, and `weighting: 'tvd'` (vertical thickness) stops it. Pass `weighted: false` for
 *   per-sample statistics. The raw sample count `n` is always reported.
 * - PERCENTILES are plain statistical percentiles: p10 < p50 < p90 (NOT the oil-industry
 *   exceedance convention where P90 is the low case). Computed from the (weighted) empirical
 *   CDF with each sample at the middle of its weight (Hazen / Hyndman-Fan type 5), linearly
 *   interpolated and clamped to [min, max]. Unweighted this equals numpy method="hazen".
 * - `std` is the population (ddof = 0) standard deviation, weighted like the mean.
 * - LOG-SCALE curves (`CurveRef.log`: permeability, resistivity, or display scale 'log')
 *   additionally report a geometric mean; permeability also a harmonic mean. Both use only
 *   positive values; `nNonPositive` counts the others.
 * - Missing numbers (no data) are `null`. Lengths/depths in metres, TVDSS positive down.
 * - Long arrays arrive as typed arrays (decoded `$nd` payloads); multi-dimensional ones are
 *   row-major with `shapeOf(arr)` giving the shape (see client.ts). NaN inside = missing.
 * - Expected problems (unknown curve, discrete curve where continuous is needed, bad
 *   groupBy, ...) are `kind: 'user'` errors. Empty selections return valid, empty results.
 */
import type { Cutoff, Filter } from './types';

// ---------------------------------------------------------------------------- shared

/**
 * How samples are grouped:
 * - 'none'      - no groups (`groups` is empty; use `overall`)
 * - 'zone'      - one group per zone, stratigraphic order (samples with no zone are left out
 *                 and counted in `nUngrouped`)
 * - 'well'      - one group per well, project order
 * - 'well_zone' - one group per (well, zone), well order then zone order
 * - <name of a discrete curve> (e.g. 'FACIES') - one group per code, ascending code order,
 *                 labelled with the code name (samples with no code -> `nUngrouped`)
 * Empty groups are omitted.
 */
export type GroupBy = 'none' | 'zone' | 'well' | 'well_zone' | (string & {});

/** Identifies one group. `key` is stable: zone name, well name, "well|zone", or the code as text. */
export interface GroupInfo {
  key: string;
  /** display label: zone / well name, "W1 · Hugin", or the facies name for discrete groups */
  label: string;
  /** present for 'well' and 'well_zone' groups */
  well?: string;
  /** present for 'zone' and 'well_zone' groups */
  zone?: string;
  /** present for discrete-curve groups */
  code?: number;
}

/** The 'all filtered samples' pseudo-group that accompanies every grouped result. */
export interface OverallInfo {
  key: 'all';
  label: 'All';
}

export interface CurveRef {
  name: string;
  unit: string;
  family: string;
  kind: 'continuous' | 'discrete';
  /** log-scale curve: gets geomean (and harmean for permeability); log axes by default */
  log: boolean;
}

/** Summary statistics of one curve over one sample set. */
export interface SummaryStats {
  /** valid (non-NaN) samples */
  n: number;
  /** samples in the set where this curve is NaN */
  nMissing: number;
  /** summed weight of the valid samples (m of hole for 'md', of vertical thickness for 'tvd') when
   *  weighted, else equal to n. 0 when every weight is 0 (e.g. 'tvd' on horizontal hole): mean,
   *  std and percentiles are then null */
  weight: number;
  mean: number | null;
  std: number | null;
  min: number | null;
  p10: number | null;
  p25: number | null;
  p50: number | null;
  p75: number | null;
  p90: number | null;
  max: number | null;
  /** log-scale curves only: weighted geometric mean of the positive values */
  geomean?: number | null;
  /** log-scale curves only: valid samples <= 0, excluded from geomean/harmean */
  nNonPositive?: number;
  /** permeability (family 'perm') only: weighted harmonic mean of the positive values */
  harmean?: number | null;
}

/** Straight-line fit, computed in transformed (log10) space when an axis is logarithmic. */
export interface LineFit {
  /**
   * 'linear' = OLS of y on x: PREDICTS y from x (conditional mean) - the one to use as a model
   * transform, e.g. log10(k) from porosity; 'rma' = reduced major axis (slope sign(r)*sy/sx):
   * DESCRIBES the relation when both carry error, reproduces the spread, but is not a predictor.
   * In log10 space the back-transform 10^fit is the conditional median (geometric mean).
   */
  method: 'linear' | 'rma';
  slope: number | null;
  intercept: number | null;
  /** Pearson r of the (transformed) x and y; weighted when `weighted` */
  r: number | null;
  r2: number | null;
  /** samples the fit used (ALL qualifying samples, never the decimated display set) */
  n: number;
  /** e.g. "log10(KLOGH) = 14.2*PHIT - 1.1" (4 significant digits); '' when undefined */
  equation: string;
  /** the fitted line between the min and max x of the fitted samples, in DATA units:
   *  draw it as a straight segment on axes using the same log/linear scales. null if undefined */
  line: { x: [number, number]; y: [number, number] } | null;
}

// --------------------------------------------------------------------- zone_table

export interface ZoneTableParams {
  /** curves to summarise; default: every continuous curve. Discrete curves -> user error */
  curves?: string[];
  filter?: Filter;
  /** net cutoffs (e.g. [{curve:'VSH',max:0.4},{curve:'PHIT',min:0.1}]): adds net columns */
  net?: Cutoff[];
}

/** Per-curve statistics in one (well, zone): thickness-weighted over samples passing `filter`. */
export interface ZoneCurveStats {
  mean: number | null;
  std: number | null;
  min: number | null;
  max: number | null;
  n: number;
  /** valid-sample thickness / zone md thickness (0..1) */
  coverage: number | null;
  /** only with `net`: mean over net samples */
  meanNet?: number | null;
}

/**
 * Why a (well, zone) has - or has no - zone thickness:
 * - 'ok'                 one full crossing (zone above -> zone below, or back) at an apparent
 *                        inclination <= `ZoneTableResult.maxInclination`: tvdThickness is valid
 * - 'open_top' / 'open_base'  the zone top / base is not reached (the log starts / ends inside the
 *                        zone, or the neighbouring rock is unknown)
 * - 'partial'            entered and left through the same boundary (a lateral in the zone)
 * - 'high_angle'         a full crossing, but too oblique: the TVD difference would mostly be
 *                        structure along the path (error ~ offset x tan(dip))
 * - 'multiple_crossings' more than one valid crossing (repeated section): ambiguous, not summed
 */
export type ThicknessStatus = 'ok' | 'open_top' | 'open_base' | 'partial' | 'high_angle' | 'multiple_crossings';

/**
 * One row per (well, zone) penetrated. Geometry ignores the filter's cutoffs (it is the gross
 * zone in the well); curve statistics use the whole filter. Rows: project well order, then
 * stratigraphic zone order. Map positions are absolute map coordinates.
 */
export interface ZoneTableRow {
  well: string;
  zone: string;
  zoneCode: number;
  /** along-hole-length-weighted midpoint of the zone in the well: where curve statistics are posted */
  x: number;
  y: number;
  /** MD, TVDSS and map position where the well FIRST crosses the zone top; null if it never does */
  topMd: number | null;
  topTvdss: number | null;
  topX: number | null;
  topY: number | null;
  /** the same for the zone base (a well climbing through the zone meets the base first) */
  baseMd: number | null;
  baseTvdss: number | null;
  baseX: number | null;
  baseY: number | null;
  /** first entry into / last exit from the zone (MD) */
  entryMd: number;
  exitMd: number;
  /** along-hole length inside the zone, summed over the runs - a length of hole, not of rock */
  mdThickness: number;
  /**
   * vertical thickness of the one valid crossing (thicknessStatus 'ok'), measured along the well
   * path and NOT corrected for dip (error ~ offset x tan(dip)); null otherwise. Never summed over
   * re-entries.
   */
  tvdThickness: number | null;
  /** why there is (no) thickness */
  thicknessStatus: ThicknessStatus;
  /** horizontal distance (m) between entry and exit of the crossing used (or of the run that
   *  explains the status) */
  offset: number;
  /** apparent inclination (deg from vertical) of the straight line entry -> exit of that run */
  apparentIncl: number;
  /** midpoint of the valid crossing (where a thickness is posted); null without one */
  thicknessX: number | null;
  thicknessY: number | null;
  /** number of separate entries into the zone */
  nRuns: number;
  /** the well's data starts inside the zone */
  openTop: boolean;
  /** the well's data ends inside the zone, e.g. TD in zone */
  openBase: boolean;
  /** has a valid thickness (thicknessStatus === 'ok') */
  complete: boolean;
  /** only with `net`: net along-hole length (m) */
  netMdThickness?: number | null;
  /** only with `net`: ntg x tvdThickness (null without a valid thickness) */
  netTvdThickness?: number | null;
  /** net / evaluated along-hole length over the filtered samples (0..1) */
  ntg?: number | null;
  /** evaluated (filtered, net curves valid) along-hole length / mdThickness (0..1) */
  netCoverage?: number | null;
  curves: Record<string, ZoneCurveStats>;
}

/** A logged stretch below a well's first zone that belongs to no zone (e.g. below a "Base" pick). */
export interface UnzonedStretch {
  well: string;
  /** total along-hole length (m) */
  metres: number;
  intervals: { mdTop: number; mdBase: number; metres: number; /** zone it lies under, if known */ below: string | null }[];
}

/** Column descriptor so a generic table can render the rows. */
export interface ZoneTableColumn {
  /** path into a row: a top-level key ('tvdThickness') or 'curves.<CURVE>.<stat>' */
  key: string;
  label: string;
  /** unit text ('m', 'fraction', curve unit, or '') */
  unit: string;
  group: 'geometry' | 'net' | 'curve';
  curve?: string;
  stat?: keyof ZoneCurveStats;
}

export interface ZoneTableResult {
  rows: ZoneTableRow[];
  columns: ZoneTableColumn[];
  curves: CurveRef[];
  /** the net cutoffs applied (empty when none) */
  net: { curve: string; min: number | null; max: number | null }[];
  /** number of rows */
  n: number;
  /** apparent-inclination limit (deg) of a valid thickness crossing */
  maxInclination: number;
  /** wells with unzoned stretches below their first zone (they drop out of zone-filtered results) */
  unzoned: UnzonedStretch[];
}

// --------------------------------------------------------------------- statistics

export interface StatisticsParams {
  /** continuous curves (a discrete curve -> user error; use histogram for proportions) */
  curves: string[];
  filter?: Filter;
  groupBy?: GroupBy; // default 'none'
  weighted?: boolean; // default true
}

export interface StatisticsResult {
  curves: CurveRef[];
  /** echo of the groupBy param */
  groupBy: GroupBy;
  /** the discrete curve used for grouping, else null */
  groupCurve: string | null;
  weighted: boolean;
  /** samples passing the filter (before per-curve NaN removal) */
  nSamples: number;
  groups: (GroupInfo & { stats: Record<string, SummaryStats> })[];
  overall: OverallInfo & { stats: Record<string, SummaryStats> };
  /** samples left out of every group (no zone / no code) - still included in `overall` */
  nUngrouped: number;
}

// ---------------------------------------------------------------------- histogram

export interface HistogramParams {
  curve: string;
  filter?: Filter;
  groupBy?: GroupBy; // default 'none'
  /** number of bins; default automatic (Freedman-Diaconis, capped to 10..80). Clipped to 1..500 */
  bins?: number;
  /** [min, max] in data units; default automatic: data min..max, but a tail is trimmed to the
   *  0.1/99.9 percentile when its extreme lies more than half the central width beyond it */
  range?: [number, number];
  /** bin on a log10 axis; default true for log-scale curves. Non-positive values are dropped */
  log?: boolean;
  weighted?: boolean; // default true
}

/** One group's continuous histogram (bins shared across all groups). */
export interface HistogramBlock {
  /** raw sample counts per bin (length = edges.length - 1) */
  counts: number[];
  /** summed weight per bin: metres of sample thickness when weighted, else = counts */
  weights: number[];
  /** weights / total weight of the group's usable samples (incl. those outside the range):
   *  sum(fraction) + fractionBelow + fractionAbove = 1 */
  fraction: number[];
  fractionBelow: number;
  fractionAbove: number;
  /** valid samples <= 0 dropped from a log-axis histogram (0 otherwise) */
  nNonPositive: number;
  /** empirical CDF (weighted), <= 200 points: x ascending (data units), f in 0..1 */
  cdf: { x: Float32Array; f: Float32Array };
  /** summary statistics of the group (all valid samples, not range-limited) */
  stats: SummaryStats;
}

export interface HistogramContinuousResult {
  kind: 'continuous';
  curve: string;
  unit: string;
  groupBy: GroupBy;
  groupCurve: string | null;
  weighted: boolean;
  nUngrouped: number;
  /** binned on log10 axis: edges are log-spaced (still in data units) */
  log: boolean;
  /** shared bin edges in DATA units, length nBins + 1 */
  edges: number[];
  overall: OverallInfo & HistogramBlock;
  groups: (GroupInfo & HistogramBlock)[];
}

/** One group's code proportions; arrays align with `codes`. */
export interface ProportionBlock {
  /** sample counts per code */
  n: number[];
  /** thickness per code (m) when weighted, else = n */
  weights: number[];
  /** weights / total: sums to 1 (all zeros when the group has no valid samples) */
  fraction: number[];
  /** samples with a valid code */
  nTotal: number;
  /** samples with no code */
  nMissing: number;
}

export interface HistogramDiscreteResult {
  kind: 'discrete';
  curve: string;
  unit: string;
  groupBy: GroupBy;
  groupCurve: string | null;
  weighted: boolean;
  nUngrouped: number;
  /** declared codes plus any extra codes observed, ascending */
  codes: { code: number; name: string }[];
  overall: OverallInfo & ProportionBlock;
  groups: (GroupInfo & ProportionBlock)[];
}

export type HistogramResult = HistogramContinuousResult | HistogramDiscreteResult;

// ---------------------------------------------------------------------- crossplot

// ------------------------------------------------------------------------ raincloud

/**
 * `raincloud` params. The three layers of a raincloud plot per group of a CONTINUOUS curve:
 * a kernel density ("cloud"), box statistics, and a subsample of the raw values ("rain").
 */
export interface RaincloudParams {
  curve: string;
  filter?: Filter;
  groupBy?: GroupBy;
  /** log10 axis; default: on for log-scale curves (permeability, resistivity) */
  log?: boolean;
  /** weight by `filter.weighting` (default true); false = one count per sample */
  weighted?: boolean;
  /** raw values returned per group, 1..5000 (default 500); stratified by well, reproducible */
  maxPoints?: number;
  /** axis range [min, max] in curve units; default: data range with extreme single spikes trimmed */
  range?: [number, number];
}

export interface RaincloudBlock {
  /** same statistics as the `statistics` endpoint (p10 < p50 < p90; geomean/harmean where they apply) */
  stats: SummaryStats;
  /**
   * kernel density at each `grid` position, in 1 / (axis unit) - per log10 unit when `log`.
   * Gaussian kernel, Silverman bandwidth with the effective (weight-aware) sample size.
   * null when the group has fewer than 3 values or no spread: draw box and rain only.
   */
  density: Float32Array | null;
  densityMax: number | null;
  /** kernel bandwidth in axis units (log10 units when `log`) */
  bandwidth: number | null;
  /** values <= 0 left out because the axis is logarithmic */
  nNonPositive: number;
  /** valid values outside `range` (not shown as rain beyond the axis; still in `stats`) */
  nOutOfRange: number;
  /** the "rain": a subsample of the group's raw values */
  points: {
    value: Float32Array;
    /** index into the result's `wells` */
    well: Int16Array;
    md: Float32Array;
    /** fixed pseudo-random offset in [0, 1) for the jitter, stable across refetches */
    jitter: Float32Array;
  };
  nShown: number;
  /** true when `points` is a subsample (stats and density always use every sample) */
  decimated: boolean;
}

export interface RaincloudResult {
  curve: string;
  unit: string;
  groupBy: GroupBy;
  /** the discrete curve behind a discrete groupBy, else null */
  groupCurve: string | null;
  weighted: boolean;
  log: boolean;
  /** axis range in curve units, shared by all groups */
  range: [number, number];
  /** x positions of the density samples, in curve units (log-spaced when `log`), shared by all groups */
  grid: Float32Array;
  /** well names; `points.well` indexes this list */
  wells: string[];
  nUngrouped: number;
  overall: OverallInfo & RaincloudBlock;
  /** zones in stratigraphic order, wells in project order, discrete groups by code; groups without values omitted */
  groups: (GroupInfo & RaincloudBlock)[];
}

export interface CrossplotParams {
  /** continuous curves for the axes; either may also be 'TVDSS' or 'MD' (a depth plot) */
  x: string;
  y: string;
  /** colour by a curve (continuous or discrete), 'zone' or 'well' */
  color?: string;
  filter?: Filter;
  /** groups for per-group fits (and `points.group`) */
  groupBy?: GroupBy; // default 'none'
  /** max points returned for display (default 8000). Fits/correlations/density use all samples */
  maxPoints?: number;
  /** log10 axes; default true for log-scale curves. Non-positive values are dropped on a log axis */
  logX?: boolean;
  logY?: boolean;
  fit?: 'none' | 'linear' | 'rma'; // default 'none'
  weighted?: boolean; // default true (fits and Pearson r)
}

export interface CrossplotResult {
  x: { curve: string; unit: string; log: boolean };
  y: { curve: string; unit: string; log: boolean };
  /** samples with valid x and y (and > 0 on log axes) */
  nTotal: number;
  /** points returned */
  nShown: number;
  /** true when a subsample is shown: reproducible (fixed seed) random subsample stratified by
   *  (well, zone), each stratum keeping >= min(25, its size) points */
  decimated: boolean;
  /** samples dropped because x or y <= 0 on a log axis */
  nNonPositive: number;
  weighted: boolean;
  /** project well names; `points.well` indexes this list */
  wells: string[];
  /** displayed points, all arrays of length nShown, sorted by original sample order */
  points: {
    x: Float32Array; // data units
    y: Float32Array;
    well: Int16Array; // index into `wells`
    zone: Int16Array; // zone code, -1 = no zone
    md: Float32Array; // measured depth of the sample (tooltips / linked highlighting)
    group: Int16Array; // index into `groups`, -1 = in no group
    color: Float32Array | null; // colour value (curve value, code, zone code or well index); NaN = missing
  };
  /** what `points.color` holds; null when no colour was asked for */
  color: {
    name: string; // curve name, 'zone' or 'well'
    kind: 'continuous' | 'discrete';
    unit?: string; // curve colours only
    log?: boolean; // curve colours only: log-scale curve
    codes?: { code: number; name: string }[]; // discrete curve, zone (code = zone code) or well (code = well index)
  } | null;
  groupBy: GroupBy;
  groupCurve: string | null;
  /** per group: sample count and fit (fit null when fit = 'none') */
  groups: (GroupInfo & { n: number; fit: LineFit | null })[];
  /** fit over all samples; null when fit = 'none' */
  fit: LineFit | null;
  /** over all samples, in transformed (log10) space where an axis is log. Pearson weighted
   *  when `weighted`; Spearman is rank based and unweighted */
  pearson: number | null;
  spearman: number | null;
  /** 2D sample-count histogram over the full data extent of all nTotal samples
   *  (60 x 60 bins, uniform in transformed space; edges in data units) */
  density: {
    xEdges: number[]; // length 61
    yEdges: number[]; // length 61
    counts: Float32Array; // shape [60 (y), 60 (x)]: counts[iy * 60 + ix], raw sample counts
  };
}

// ------------------------------------------------------------- correlation_matrix

export interface CorrelationMatrixParams {
  /** >= 2 continuous curves; output order = this order */
  curves: string[];
  filter?: Filter;
  /** default 'pearson'. (Named `coefficient`, not `method`: `method` is reserved by the API.) */
  coefficient?: 'pearson' | 'spearman';
  /** curves to log10-transform first (values <= 0 treated as missing); matters for pearson */
  log?: string[];
  weighted?: boolean; // default true (pearson only; spearman is always unweighted)
}

export interface CorrelationMatrixResult {
  curves: string[];
  coefficient: 'pearson' | 'spearman';
  /** curves that were log10-transformed */
  log: string[];
  /** true when the matrix is thickness-weighted (pearson with weighted) */
  weighted: boolean;
  /** symmetric [i][j]; pairwise-complete observations; null when < 3 pairs or no variance.
   *  Diagonal is 1 (null if the curve has < 3 values or is constant) */
  matrix: (number | null)[][];
  /** pairwise sample counts [i][j] (diagonal = valid samples of curve i) */
  n: number[][];
  /** samples passing the filter */
  nSamples: number;
}

// ------------------------------------------------------------------ vertical_trend

export interface VerticalTrendParams {
  curve: string;
  /** zone name */
  zone: string;
  filter?: Filter;
  /** proportional: number of layers (default 20, 1..200). top/base: used only to choose an
   *  automatic layerThickness (median valid zone thickness / nLayers, rounded to 1/2/2.5/5) */
  nLayers?: number;
  /**
   * - 'proportional' (default): 0 (zone top) .. 1 (zone base) along TVDSS between the points
   *   where the well crosses them
   * - 'top':  metres below the zone top (TVDSS)
   * - 'base': metres above the zone base (TVDSS)
   * A sample's stratigraphic position is only known where its run crosses the reference
   * boundary at a low apparent inclination (<= `maxInclination`, 60 deg): proportional needs a
   * full top<->base crossing, top / base need a crossing of that boundary. Laterals (entered and
   * left through the same boundary), high-angle crossings and runs cut by the data are excluded
   * and listed in `excludedRuns` / `excludedWells` - their samples are NOT spread over the zone.
   */
  reference?: 'proportional' | 'top' | 'base';
  /** top/base only: layer thickness in metres (default automatic, see nLayers) */
  layerThickness?: number;
  weighted?: boolean; // default true
}

interface VerticalTrendBase {
  curve: string;
  unit: string;
  zone: string;
  reference: 'proportional' | 'top' | 'base';
  weighted: boolean;
  /** layer bounds/centres, length nLayers: fraction 0..1 (proportional) or metres from the
   *  reference boundary (top/base). Layer 0 is at the reference boundary (top for proportional) */
  layerTop: number[];
  layerBase: number[];
  layerCentre: number[];
  /** metres for top/base, null for proportional */
  layerThickness: number | null;
  /** valid samples that received a position (and are in the layers) */
  nSamples: number;
  /** valid samples in the zone that got no position (their run was excluded) */
  nSamplesUnpositioned: number;
  /** wells contributing to the layers (rows of `perWell`), project order */
  wells: string[];
  /** wells with data in the zone whose every run of it was excluded, with the reason of the
   *  first one (e.g. "enters and leaves through the zone top (lateral: ...)") */
  excludedWells: { well: string; reason: string }[];
  nWellsExcluded: number;
  /** every excluded zone run (also of wells with another, usable run) */
  excludedRuns: {
    well: string;
    run: number;
    mdTop: number;
    mdBase: number;
    crossing: 'top_to_base' | 'base_to_top' | 'partial';
    /** deg from vertical, entry -> exit */
    apparentIncl: number;
    /** horizontal entry-exit distance (m) */
    offset: number;
    reason: string;
  }[];
  /** apparent-inclination limit (deg) for a run to give positions */
  maxInclination: number;
  /** samples per layer */
  n: number[];
  /** wells contributing per layer */
  nWells: number[];
}

export interface VerticalTrendContinuousResult extends VerticalTrendBase {
  kind: 'continuous';
  /** per layer (null where empty); weighted */
  mean: (number | null)[];
  p10: (number | null)[];
  p50: (number | null)[];
  p90: (number | null)[];
  /** log-scale curves only */
  geomean?: (number | null)[];
  /** per-well layer means, shape [wells.length, nLayers]; NaN where the well has no samples */
  perWell: Float32Array;
  /** statistics of all positioned samples */
  overall: SummaryStats;
}

export interface VerticalTrendDiscreteResult extends VerticalTrendBase {
  kind: 'discrete';
  codes: { code: number; name: string }[];
  /** vertical proportion curve, shape [codes.length, nLayers]: weighted fraction of each code
   *  per layer (each layer's column sums to 1; NaN for empty layers) */
  proportions: Float32Array;
  /** proportion of each code over all positioned samples (aligned with codes) */
  globalProportions: (number | null)[];
  /** per-well proportions, shape [wells.length, codes.length, nLayers]; NaN where empty */
  perWell: Float32Array;
}

export type VerticalTrendResult = VerticalTrendContinuousResult | VerticalTrendDiscreteResult;

// --------------------------------------------------------------------- depth_trend

export interface DepthTrendParams {
  /** continuous curve */
  curve: string;
  filter?: Filter;
  /** TVDSS bin size in metres; default automatic (range / 40 rounded to 1/2/2.5/5 x 10^k, >= 1 m) */
  binSize?: number;
  /** 'auto' (default): linear, plus exponential for porosity-family curves */
  fit?: 'auto' | 'linear' | 'exponential' | 'both' | 'none';
  weighted?: boolean; // default true
  /** max scatter points returned (default 5000; stratified by well and zone, fixed seed) */
  maxPoints?: number;
}

export interface DepthTrendResult {
  curve: string;
  unit: string;
  /** log-scale curve: the linear fit is on log10(value); bins also report geomean */
  log: boolean;
  weighted: boolean;
  /** samples with valid value and TVDSS */
  nTotal: number;
  /** metres; null only for an empty selection */
  binSize: number | null;
  /** depth bins aligned on multiples of binSize from the shallowest sample, TVDSS (m) */
  bins: {
    top: number[];
    base: number[];
    centre: number[];
    mean: (number | null)[];
    p10: (number | null)[];
    p50: (number | null)[];
    p90: (number | null)[];
    /** log-scale curves only */
    geomean?: (number | null)[];
    n: number[];
    nWells: number[];
  };
  /** per well: weighted mean TVDSS and value of its filtered samples */
  perWell: { well: string; tvdss: number; mean: number; p50: number; n: number }[];
  /** fits on all samples; keys present per the `fit` param (empty object for empty selections) */
  fits: {
    /** value = intercept + slope * TVDSS (log10(value) when transform = 'log10') */
    linear?: {
      slope: number | null;
      intercept: number | null;
      r: number | null;
      r2: number | null;
      n: number;
      transform: 'log10' | null;
      equation: string;
    };
    /** Athy-type compaction value = phi0 * exp(-c * TVDSS), fitted as a weighted line through
     *  ln(value) (positive values only). phi0 is the value extrapolated to sea level
     *  (TVDSS 0), not to the sea bed, so over a short depth window it can lie far outside the
     *  data; phiRef is the fitted value at zRef (weighted mean TVDSS of the fitted samples) and
     *  is the better number to show. c in 1/m (negative = increasing with depth); r2 in value space */
    exponential?: {
      phi0: number | null;
      c: number | null;
      zRef: number | null;
      phiRef: number | null;
      r2: number | null;
      n: number;
      equation: string;
    };
  };
  /** decimated scatter for display */
  scatter: { tvdss: Float32Array; value: Float32Array; well: Int16Array };
  nShown: number;
  decimated: boolean;
  /** project well names; scatter.well indexes this list */
  wells: string[];
}

// -------------------------------------------------------------------- method map

/** Method name -> [params, result], for a typed `call` helper. */
export interface StatsMethods {
  zone_table: [ZoneTableParams, ZoneTableResult];
  statistics: [StatisticsParams, StatisticsResult];
  histogram: [HistogramParams, HistogramResult];
  raincloud: [RaincloudParams, RaincloudResult];
  crossplot: [CrossplotParams, CrossplotResult];
  correlation_matrix: [CorrelationMatrixParams, CorrelationMatrixResult];
  vertical_trend: [VerticalTrendParams, VerticalTrendResult];
  depth_trend: [DepthTrendParams, DepthTrendResult];
}
