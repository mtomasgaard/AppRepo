/**
 * Wire types for the property-modelling endpoints (logatlas/api/endpoints_modeling.py).
 * Owned by the modelling engine; theory and conventions are in docs/modeling.md.
 *
 * The interactive loop
 *   modeling_describe()                      -> ModelingDescription   what can be modelled
 *   modeling_defaults(ModelingDefaultsParams) -> ModelingDefaults      a full ModelingParams proposed from the data
 *   modeling_data({params})                  -> ModelingData          "data analysis": blocked cells, transforms, variograms
 *   modeling_preview({params, axis?, index?, realization?}) -> ModelingPreview   one slice, ~0.05 s on a 270k-cell zone
 *   modeling_run({params, name, realization?}) -> ModelingRun         whole interval -> grid property + QC      [mutates]
 *   modeling_realizations({params, name, n?, keep?}) -> ModelingRealizations                                  [mutates]
 *   modeling_net_to_gross({facies, netCodes, name?}) -> ModelingNetToGross                                    [mutates]
 *   modeling_qc({property, interval?})       -> { property, intervals: Record<interval, ModelingRun> }
 *   modeling_properties()                    -> ModelingProperties    results and realisation sets
 *   modeling_rename({name, newName})         -> { renamed: Record<old, new> }                                 [mutates]
 *   modeling_remove({name})                  -> { removed: string[] }   a result, or a whole realisation set  [mutates]
 *   modeling_export({names, directory, format?}) -> ModelingExport   ROFF / GRDECL, one file per property
 *
 * Results are ordinary grid properties: read layers / meshes / comparisons through the grid_*
 * endpoints (types.grid.ts). A preview is EXACTLY the slice of the run with the same params,
 * seed and realisation, so the picture the user tunes is the model they get.
 *
 * Conventions
 * - Every numeric array from these endpoints is a typed array (Float32Array / Int32Array),
 *   whatever its length; 2D arrays are flat row-major with `shapeOf(arr)` = [rows, cols].
 *   NaN = undefined. The few plain `number[]` are marked.
 * - I, J, K and K ranges are 1-based inclusive grid indices, as in the grid endpoints.
 * - Lengths in metres. Variogram ranges are PRACTICAL ranges (spherical: reaches the sill;
 *   exponential / gaussian: 95 % of it), the same convention as the spatial endpoints.
 *   Azimuth = direction of the major range, degrees clockwise from north.
 * - The simulated variable is a normal score: variogram sill = 1, nugget and nested sills are
 *   fractions of it.
 * - Percentiles: P10 = 10 % of the values are LOWER (the low case), P90 the high case - the opposite
 *   of the exceedance convention of reserves reporting (SPE-PRMS P90 = low). Label them "P10 (low)".
 *   Cell-wise P10 / P50 / P90 / mean properties of a realisation set are summaries, NOT realisations.
 * - A grid must be loaded; without xtgeo every method fails with the grid endpoints' message.
 */
import type { Cutoff, Filter } from './types';
import type { GridCode } from './types.grid';

// =========================================================================== parameters

export type VariogramType = 'spherical' | 'exponential' | 'gaussian';

/** A further (nested) variogram structure; `sill` is its fraction of the total sill (1). */
export interface VariogramStructure {
  type: VariogramType;
  sill: number;
  majorRange: number;
  minorRange?: number;
  verticalRange: number;
  azimuth?: number;
  dip?: number;
}

/**
 * Variogram of the normal-score variable in the simbox. The flat fields are the first
 * structure, whose sill is 1 - nugget - sum(nested sills).
 */
export interface VariogramParams {
  type: VariogramType;
  /** fraction of the sill, 0 <= nugget < 1 (default 0) */
  nugget?: number;
  /** range along `azimuth` within the layers (m) */
  majorRange: number;
  /** range perpendicular to the azimuth within the layers (m), <= majorRange (default = majorRange) */
  minorRange?: number;
  /** range across the layers (m of simbox thickness = layers x average layer thickness) */
  verticalRange: number;
  /** degrees clockwise from north (default 0) */
  azimuth?: number;
  /** degrees the major axis plunges below the layering along the azimuth (default 0; rarely wanted) */
  dip?: number;
  nested?: VariogramStructure[];
}

export type ScaleUpMethod = 'arithmetic' | 'harmonic' | 'geometric' | 'median' | 'rms' | 'minimum' | 'maximum';

/** "Scale up well logs". Discrete logs are always blocked by the code with most length ("most of"). */
export interface ScaleUpParams {
  /** averaging of a continuous log within a cell (default 'arithmetic') */
  method?: ScaleUpMethod;
  /** 'length' (default): samples weigh by along-hole length ("as lines"); 'equal': "as points" */
  weighting?: 'length' | 'equal';
  /** drop cells with fewer samples (default 1) */
  minSamples?: number;
  /** drop cells where along-hole length / cell thickness is below this, 0..1 (default 0). Along-hole: a corner clip of a deviated well can pass it; for laterals use minSamples */
  minCoverage?: number;
  /** discrete log to bias to: only the samples of the cell's most-of code are averaged */
  biasCurve?: string | null;
  /** use a sample only when its zone log equals the grid zone of its cell (default true) */
  zoneMatch?: boolean;
}

export type VerticalTrendMode = 'none' | 'data' | 'linear' | 'user';
export type DistributionSource = 'blocked' | 'declustered' | 'logs' | 'normal' | 'lognormal';

/** "Data analysis": the transformation sequence, applied in this order (and inverted on the way back). */
export interface TransformParams {
  /** input truncation: values outside are set to the limit; also bounds the output */
  truncate?: { min?: number | null; max?: number | null };
  /** work in log10 (permeability); non-positive values are dropped */
  log?: boolean;
  verticalTrend?: {
    /** 'data': smoothed layer means of the blocked cells; 'linear': a straight line; 'user': `values` */
    mode: VerticalTrendMode;
    /** half-width in layers of the smoothing window for 'data' (default 2; 0 = raw layer means) */
    smooth?: number;
    /** 'user': property values from top to base of the interval (any length >= 2, resampled to the layers) */
    values?: number[];
  };
  /** polynomial trend surface over the map: 0 = none (default), 1 = plane, 2 = quadratic */
  lateralTrend?: { order: 0 | 1 | 2 };
  distribution?: {
    /**
     * the target distribution of the normal-score transform:
     * 'blocked' = blocked cells, one count each (default); 'declustered' = blocked cells with
     * declustering weights; 'logs' = the raw log samples behind them (keeps log-scale spread;
     * the samples of a cell share that cell's declustering weight, so every cell counts once
     * however many samples it holds);
     * 'normal' / 'lognormal' = parametric law with `mean` / `std` (omit both to take them from the data)
     */
    source: DistributionSource;
    /**
     * parametric laws: mean / standard deviation of the PROPERTY before truncation (lognormal:
     * arithmetic moments; 'normal' with `log` on: log10 units). The law is truncated to the
     * output range; `TransformInfo.distribution.expected` gives the moments it actually has.
     */
    mean?: number | null;
    std?: number | null;
    /** lateral declustering cell size in metres (default: average well spacing) */
    declusterCell?: number | null;
  };
  /**
   * output range of the back-transformed property. Default: table-based targets - the range of
   * the target data; parametric laws - the physical range of the curve family (porosity, Sw,
   * Vsh, N/G: [0, 1]; permeability: > 0, no upper bound), else the data range. A parametric law
   * is TRUNCATED to it (quantiles of the truncated law), never widened beyond it.
   */
  outputRange?: { min?: number | null; max?: number | null };
}

export type ModelingAlgorithm = 'grfs' | 'kriging' | 'movingAverage' | 'sgs';

/**
 * Co-simulation (or co-kriging) with an exhaustive secondary grid property:
 * Y1 = rho Y2 + sqrt(1 - rho^2) R in normal-score space, R independent of Y2 and conditioned to
 * the wells (exact, no variance inflation; cross-covariance rho C2 - the "Markov model 2").
 */
export interface SecondaryParams {
  /** a grid property, or the name of a stored realisation set (member r is used for realisation r) */
  property: string;
  /** correlation coefficient of the normal scores, -1..1 */
  correlation: number;
  /**
   * what the entered `variogram` means (default 'property'):
   * 'property' - the variogram of the modelled property, as in Petrel / RMS. The residual gets
   *   C_R = (C_1 - rho^2 C_2) / (1 - rho^2) (C_2 = the secondary's experimental covariance), so the
   *   result follows the entered variogram - when that is possible (`SecondaryVariogram.admissible`);
   * 'residual' - the variogram of R; the property then follows rho^2 gamma_2 + (1 - rho^2) gamma_entered.
   */
  variogramOf?: 'property' | 'residual';
}

export interface FaciesOverride {
  variogram?: VariogramParams;
  transform?: TransformParams;
  secondary?: SecondaryParams;
}

/**
 * The complete description of one modelling job: one curve, one grid interval.
 * `curve` + `variogram` are required; everything else has a default. Use
 * `modeling_defaults` for a data-driven starting point.
 */
export interface ModelingParams {
  /** log curve to model. A discrete curve is simulated as facies, others as a continuous property. */
  curve?: string | null;
  /**
   * instead of `curve`: model N/G from the net indicator these cutoffs define on the logs
   * (1 where every cutoff is met), upscaled as a cell fraction and modelled as a continuous property
   */
  netCutoffs?: Cutoff[];
  /** override the default by curve kind ('continuous' for a 0/1 net flag curve is the default for family netflag) */
  kind?: 'continuous' | 'facies';
  /** grid zone to model as one simbox (or `kRange`; optional when the grid has a single zone) */
  zone?: string | null;
  kRange?: [number, number] | null;
  /** the app's sample filter; its zone selection is ignored here (the interval is chosen above) */
  filter?: Filter;
  scaleUp?: ScaleUpParams;
  /** continuous only */
  transform?: TransformParams;
  variogram: VariogramParams;
  /**
   * 'grfs' (default): Gaussian random function simulation, conditional;
   * 'kriging': the smooth estimate (+ `<name>_kstd`); 'movingAverage': inverse-distance interpolator;
   * 'sgs': sequential Gaussian simulation, reference implementation limited to `limits.sgsMaxCells`.
   * Facies are always simulated with truncated Gaussian fields ('grfs').
   */
  algorithm?: ModelingAlgorithm;
  kriging?: {
    /** 'simple' (default; mean 0 in normal-score space) | 'ordinary' (one global mean from the data) */
    type?: 'simple' | 'ordinary';
    /**
     * kriging variance: 'auto' (default: exact when n_data^2 x cells of the ZONE is affordable, else
     * Monte Carlo - decided per zone, so preview and run always use the same method) | 'exact' |
     * 'monteCarlo' (200 simulated kriging errors, +-5 % on the std per cell) | 'none'
     */
    variance?: 'auto' | 'exact' | 'monteCarlo' | 'none';
  };
  /** inverse-distance power (default 2) and search radius in units of the variogram ranges (default 2) */
  movingAverage?: { power?: number; radius?: number };
  sgs?: { maxNeighbours?: number };
  /** continuous only */
  secondary?: SecondaryParams | null;
  /**
   * continuous only: model each facies of a discrete grid property separately (own data, transform,
   * variogram) and merge. `property` may also name a stored facies realisation set.
   */
  perFacies?: { property: string; overrides?: Record<string, FaciesOverride> } | null;
  /** integer; realisation r of a set uses the same seed with realisation index r (default 1) */
  seed?: number;
  /** facies only */
  truncation?: {
    /** 'hierarchical' (default): bodies in a background, any contact; 'ordered': a succession, neighbours only */
    rule?: 'ordered' | 'hierarchical';
    /**
     * facies codes in truncation order (hierarchical: last = background). Default: ordered rule - code
     * order; hierarchical - the background (below) last, the other facies rarest first
     */
    order?: number[];
    /**
     * hierarchical rule: the background facies code. Default: the facies whose name denotes the
     * non-reservoir matrix (floodplain, offshore, shale, mud, clay, overbank, background, non-net ...),
     * else the most abundant (declustered). Reported in `FaciesProportions.background`.
     */
    background?: number;
    /** hierarchical rule: variogram per facies code (default: `variogram`). A gaussian facies variogram needs nugget >= 0.05. */
    variograms?: Record<string, VariogramParams>;
    /**
     * Gibbs sweeps of the well-cell Gaussian values (default 20, allowed 10-500). Two chains are
     * run and the sweeps doubled while they disagree (R-hat > 3), up to 500: see FieldInfo.gibbs.
     */
    sweeps?: number;
  };
  /** facies only: vertical proportion curves */
  proportions?: {
    /** 'curve' (default): from the blocked facies per layer; 'constant': global fractions; 'user': `values` */
    mode?: 'curve' | 'constant' | 'user';
    /** half-width in layers of the smoothing window (default 2) */
    smooth?: number;
    /** weight, in blocked cells, of the global proportions in every layer (default 3) */
    prior?: number;
    /** 'user': rows top -> base, one column per facies in truncation order (resampled to the layers) */
    values?: number[][];
    /** global fractions to honour, by facies code; the curves are rescaled to them */
    target?: Record<string, number>;
  };
}

// =========================================================================== describe / defaults

/** The simulation box of an interval: the regular index-space lattice the algorithms run in. */
export interface SimBoxInfo {
  zone: string | null;
  /** [ni, nj, nk] cells of the box (cropped to the active columns of the interval) */
  dimensions: [number, number, number];
  nCells: number;
  nActive: number;
  /** grid index ranges covered by the box, 1-based inclusive */
  iRange: [number, number];
  jRange: [number, number];
  kRange: [number, number];
  /** metres per I / J step (median cell edge lengths) and per K step (mean active-cell thickness) */
  dx: number;
  dy: number;
  dz: number;
  /** box size in metres along I, J, K */
  extent: [number, number, number];
  /** map direction of the +I and +J axes, degrees clockwise from north */
  iAzimuth: number;
  jAzimuth: number;
  /** thickness of the interval over its columns (m): how far the single `dz` is from the truth */
  thickness: { mean: number; p10: number; p50: number; p90: number } | null;
}

export interface ModelingDescription {
  grid: string;
  /** one per grid zone; a single entry with zone = null for an un-zoned grid */
  intervals: { zone: string | null; kRange: [number, number]; simbox: SimBoxInfo }[];
  /** log curves with data (geometry and zone curves excluded) */
  curves: {
    name: string;
    family: string;
    unit: string;
    kind: 'continuous' | 'discrete';
    /** what `kind` defaults to for this curve */
    defaultModel: 'continuous' | 'facies';
    /** a log10 transform is suggested (permeability family or log display scale) */
    log: boolean;
    codes: GridCode[];
  }[];
  /** every grid property: candidates for `secondary.property` (continuous) and `perFacies.property` (discrete) */
  properties: {
    name: string;
    kind: 'continuous' | 'discrete';
    origin: 'file' | 'computed';
    curve: string | null;
    /** made by the modelling engine */
    modeling: boolean;
    role: ModelingRole | null;
    set: string | null;
    codes: GridCode[];
  }[];
  options: {
    algorithms: ModelingAlgorithm[];
    variogramTypes: VariogramType[];
    scaleUpMethods: ScaleUpMethod[];
    distributions: DistributionSource[];
    verticalTrends: VerticalTrendMode[];
    krigingTypes: ('simple' | 'ordinary')[];
    truncationRules: ('ordered' | 'hierarchical')[];
    proportionModes: ('curve' | 'constant' | 'user')[];
  };
  limits: { sgsMaxCells: number };
}

/** `modeling_defaults` params. */
export interface ModelingDefaultsParams {
  curve?: string | null;
  netCutoffs?: Cutoff[];
  zone?: string | null;
  kRange?: [number, number] | null;
  filter?: Filter;
  kind?: 'continuous' | 'facies';
  /** taken over into the proposal */
  scaleUp?: ScaleUpParams;
  perFacies?: { property: string } | null;
}

export interface ModelingDefaults {
  /** a complete, valid parameter object */
  params: ModelingParams;
  /** where each variogram number came from: fitted to the blocked data, or a rule of thumb */
  sources: Record<'majorRange' | 'minorRange' | 'verticalRange' | 'nugget', 'data' | 'default'>;
  /** plain-language reasons for the proposal (show them) */
  notes: string[];
  diagnostics: {
    nWells: number;
    nCells: number;
    /** wells placing two or more cells per layer on average (high-angle / horizontal) */
    lateralWells: string[];
    /** largest / smallest declustering weight */
    weightRatio: number;
    /** lateral declustering cell size used (m) */
    declusterCell: number;
    /** continuous: adjusted share of variance explained by layer means */
    verticalTrendR2?: number;
    /** continuous: shortest well-to-well separation with enough pairs (m); ranges below it are unresolved */
    lateralResolution?: number | null;
  };
  suggestions: {
    /** continuous properties ranked by |normal-score correlation| with the blocked data at the well cells */
    secondary: { property: string; dataCorrelation: number; n: number }[];
    /** discrete grid properties usable for `perFacies` */
    faciesProperties: string[];
  };
  simbox: SimBoxInfo;
  interval: string;
  kind: 'continuous' | 'facies';
}

// =========================================================================== data analysis

export interface BlockedSummary {
  interval: string;
  scaleUp: Required<ScaleUpParams>;
  /** where the filtered log samples of ALL intervals fall in the grid */
  location: { nSamples: number; nActive: number; nInactive: number; nOutside: number; nNoCoordinates: number };
  counts: {
    /** samples located in the interval's box */
    nSamples: number;
    /** ... without a value of the modelled curve */
    nMissing: number;
    /** ... dropped because their zone log differs from the grid zone (zoneMatch) */
    nZoneMismatch: number;
    /** ... dropped by the bias to the facies log */
    nBiasDropped: number;
    nUsed: number;
    /** cells dropped by minSamples / minCoverage */
    nCellsDropped: number;
    nCells: number;
    nWells: number;
  };
  /** lateral declustering cell size (m) */
  declusterCell: number;
  wells: {
    well: string;
    nCells: number;
    nLayers: number;
    /** > 1 for high-angle wells: several cells in one layer */
    cellsPerLayer: number;
    /**
     * This well's share (0..1) of each candidate target distribution, so that dominance by one
     * well is visible whatever `transform.distribution.source` is:
     * blockedShare - 'blocked' (one count per cell) = nCells / counts.nCells;
     * declusteredShare - 'declustered', and also 'logs' (the raw samples of a cell share that
     * cell's declustering weight) and the data moments of 'normal' / 'lognormal';
     * rawSampleShare - the raw log samples weighted by the filter weighting only (the 'logs'
     * population of the QC histogram; a horizontal well usually dominates it).
     */
    blockedShare: number;
    declusteredShare: number;
    rawSampleShare: number;
  }[];
}

export interface TransformInfo {
  log: boolean;
  truncate: { min: number | null; max: number | null; nClipped: number };
  /** blocked cells used */
  nData: number;
  /** blocked cells the transform cannot take (non-positive under log) */
  nDropped: number;
  /** moments of the working variable (after truncation / log10) */
  workingMoments: { naive: { mean: number; std: number }; declustered: { mean: number; std: number } };
  /** `values` (property units, one per layer, plain arrays) is null for mode 'none' */
  verticalTrend: { mode: VerticalTrendMode; k: number[]; values: number[] | null };
  /** range of the lateral trend surface in working units */
  lateralTrend: { order: number; min: number; max: number };
  distribution: {
    source: DistributionSource;
    /** values behind the target distribution */
    n: number;
    residualMean: number;
    residualStd: number;
    /** the normal-score table (<= 200 points, plain arrays): residual vs cumulative probability; null for parametric laws */
    table: { residual: number[]; p: number[] } | null;
    /**
     * share (0..1) of each well in the target distribution actually used by this group, largest
     * first (plain array). 'logs': each cell keeps its declustering weight, shared by its samples.
     * Null for a parametric law whose mean and std are both given (the data do not enter).
     */
    wellShares: { well: string; share: number }[] | null;
    /**
     * parametric laws: mean / std (property units) of the law as truncated to the output range,
     * trends included - what an unconditioned field has. Null for table-based targets.
     */
    expected: { mean: number; std: number } | null;
  };
  /** normal scores of the blocked data: mean 0 / std 1 only when the data ARE the target distribution */
  normalScores: { mean: number; std: number; min: number; max: number };
  /** null = unbounded on that side (permeability with a parametric law has no upper bound) */
  outputRange: { min: number | null; max: number | null };
}

export interface SecondaryInfo {
  property: string;
  correlation: number;
  /** correlation of the blocked normal scores with the secondary's normal scores at the well cells */
  dataCorrelation: number | null;
  n: number;
  /** std of the residual data; near 1 when `correlation` agrees with the wells */
  residualStd: number | null;
  variogramOf: 'property' | 'residual';
  /** what the co-simulation does to the variogram: show `expected` against `entered` */
  variogram: SecondaryVariogram;
}

/** Variograms of a co-simulation along the simbox I, J, K axes (normal scores). */
export interface SecondaryVariogram {
  variogramOf: 'property' | 'residual';
  /**
   * 'property' only: the variogram obtained stays within 0.1 of the entered one. False when the
   * entered variogram cannot be reached with this correlation (it must stay above rho^2 x the
   * secondary's, and the residual must be a valid variogram); the closest admissible residual
   * was used and a note says so. Null for 'residual'.
   */
  admissible: boolean | null;
  /** relative variance of the negative residual spectrum that was set to 0 (0 for 'residual') */
  spectrumClipped: number;
  /**
   * the residual covariance used: 'projected' (C_R, negative spectrum clipped), 'enteredForResidual'
   * (C_R was far from admissible - more than half its variance clipped - so the entered model was
   * used for R; a note says so), 'residual' (variogramOf 'residual')
   */
  residualCovariance: 'projected' | 'enteredForResidual' | 'residual';
  /** largest |expected - entered| over the axes */
  maxDeviation: number;
  axes: Record<'i' | 'j' | 'k', {
    /** lag (m) along the axis */
    h: Float32Array;
    /** the entered model */
    entered: Float32Array;
    /** the secondary's experimental variogram (normal scores) */
    secondary: Float32Array;
    /** the variogram the modelled property is expected to have */
    expected: Float32Array;
  }>;
}

export interface VariogramLags {
  /** mean separation of the pairs in each lag (m) */
  h: Float32Array;
  gamma: Float32Array;
  nPairs: Int32Array;
}

export interface ModelCurve {
  h: Float32Array;
  gamma: Float32Array;
}

export interface GroupData {
  /** facies code of the group; null when the interval is modelled as one population */
  facies: number | null;
  /** cells the group fills */
  nCells: number;
  /** conditioning cells */
  nData: number;
  transform: TransformInfo;
  /** the variogram in effect for the group (overrides applied), all fields present */
  variogram: Required<Omit<VariogramParams, 'nested'>> & { nested: Required<VariogramStructure>[] };
  secondary: SecondaryInfo | null;
  variograms: {
    /** the model along its principal directions */
    model: { major: ModelCurve; minor: ModelCurve; vertical: ModelCurve };
    /**
     * experimental variograms of the blocked normal scores in the simbox.
     * vertical: pairs within one well and column; lateral: pairs in the same layer from
     * DIFFERENT wells (nSameWellPairs were left out so one lateral cannot define it).
     */
    data: {
      n: number;
      decimated: boolean;
      vertical: VariogramLags | null;
      lateral: VariogramLags | null;
      nSameWellPairs: number;
    };
  };
}

export interface FaciesProportions {
  /** facies in truncation order: columns of the proportion arrays */
  codes: GridCode[];
  rule: 'ordered' | 'hierarchical';
  /**
   * hierarchical rule: the background facies and why it was chosen ('user' = truncation.background,
   * 'order' = last of truncation.order, 'name' = its name denotes the matrix, 'abundance' = most
   * abundant, no name matched). Null for the ordered rule.
   */
  background: { code: number; name: string; rule: 'user' | 'order' | 'name' | 'abundance' } | null;
  /** fraction of blocked cells per facies: plain, and with declustering weights */
  blockedFraction: Float32Array;
  declusteredFraction: Float32Array;
  /** grid layer (1-based) of every row of the proportion arrays */
  k: Int32Array;
}

export interface ModelingData {
  kind: 'continuous' | 'facies';
  curve: string | null;
  interval: string;
  simbox: SimBoxInfo;
  blocked: BlockedSummary;
  notes: string[];
  /** the blocked cells */
  cells: {
    i: Int32Array;
    j: Int32Array;
    k: Int32Array;
    /** upscaled value (facies: code) */
    value: Float32Array;
    /** index into `wells` of the well with most length in the cell */
    well: Int32Array;
    /** declustering weight, mean 1 */
    weight: Float32Array;
    nSamples: Int32Array;
    coverage: Float32Array;
  };
  wells: string[];
  /** continuous: one entry, or one per facies with `perFacies`. Empty for facies. */
  groups: GroupData[];
  /** facies only */
  facies?: FaciesProportions & {
    /** target vertical proportion curves, shape [nk, nCodes] */
    proportions: Float32Array;
    nBlockedPerLayer: Int32Array;
  };
}

// =========================================================================== preview / run

export interface Conditioning {
  /** conditioning cells */
  n: number;
  /**
   * continuous: mismatch between the back-transformed field and the blocked values BEFORE the
   * well cells were set to the blocked values (the stored match is exact)
   */
  maxAbsError: number | null;
  rmsError: number | null;
  /** facies: well cells whose simulated facies differed before being set */
  nMismatchBeforeOverwrite?: number;
}

export interface FieldInfo {
  /** facies code the field belongs to (per-facies model, hierarchical facies rule), else null */
  facies: number | null;
  /** FFT lattice: box + padding */
  paddedDimensions: [number, number, number];
  /** the padding was shortened to stay within memory: long-range covariance is approximate */
  paddingLimited: boolean;
  /** relative variance of the negative spectrum that was clipped (0 = the covariance is reproduced exactly) */
  spectrumClipped: number;
  nData: number;
  /** numerical nugget added to the data covariance matrix (null when no kriging system was needed) */
  jitter: number | null;
  /**
   * facies fields only: convergence of the Gibbs sampler of the well-cell Gaussian values
   * (null without well cells). `converged` false = the bodies near the wells are not trustworthy;
   * a note says so. Absent for continuous fields.
   */
  gibbs?: { sweeps: number; sweepsRun: number; rhatMax: number; rhatMedian: number; converged: boolean } | null;
}

export interface PopulationStats {
  n: number;
  mean: number | null;
  std: number | null;
  min: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  max: number | null;
}

/** Raw log samples (weighted by the filter's weighting) vs blocked cells vs modelled cells. */
export interface DistributionQc {
  /** bin edges (nBins + 1); empty when there is nothing to show */
  edges: Float32Array;
  scale: 'linear' | 'log';
  populations: Partial<Record<'logs' | 'blocked' | 'result', {
    stats: PopulationStats;
    /** fraction per bin */
    fraction: Float32Array;
    /** CDF at every edge */
    cdf: Float32Array;
  }>>;
}

/** How the kriging standard deviation was obtained. Show `label` next to every kstd map. */
export interface VarianceInfo {
  method: 'exact' | 'monteCarlo';
  /** Monte Carlo: number of simulated kriging errors; null when exact */
  nSimulations: number | null;
  /** one standard error of the std, relative (0.05 = +-5 % per cell); 0 when exact */
  relativeStdError: number;
  /** e.g. "Monte-Carlo estimate from 200 simulated kriging errors, +-5 % (one standard error) per cell" */
  label: string;
}

export interface ModelingPreview {
  kind: 'continuous' | 'facies';
  interval: string;
  algorithm: ModelingAlgorithm;
  seed: number;
  realization: number;
  /** slice axis and its 1-based grid index */
  axis: 'i' | 'j' | 'k';
  index: number;
  /** the two axes of `values`, e.g. ['i', 'j'] for a K slice; rows run along the first */
  axes: [string, string];
  /** [rows, cols] of `values` */
  shape: [number, number];
  /** 1-based grid index of row 0 / column 0 */
  start: [number, number];
  /** the slice, row-major; NaN = inactive / not modelled. Facies: codes. */
  values: Float32Array;
  valueRange: [number | null, number | null];
  stats: { n: number; mean: number | null; std: number | null };
  /** blocked cells lying in the slice: 0-based row / column into `values`, and their value */
  wellCells: { a: Int32Array; b: Int32Array; value: Float32Array };
  /** kriging only: kriging standard deviation of the slice in normal-score units (0 at wells, ~1 far away) */
  krigingStd: Float32Array | null;
  conditioning: Conditioning;
  fields: FieldInfo[];
  varianceMethod: 'exact' | 'monteCarlo' | null;
  /** kriging with variance: method and precision of `krigingStd` (same as the run's) */
  variance: VarianceInfo | null;
  notes: string[];
  /** facies: codes in truncation order */
  codes: GridCode[];
  /** facies: fraction per code in the slice, and the target proportions of the layer (K slices) */
  fractions: { result: Float32Array; target: Float32Array | null } | null;
  /** continuous: histogram of the slice against blocked cells and logs */
  distribution: DistributionQc | null;
  ms: { prepare: number; simulate: number; total: number };
}

export interface ResultVariogram {
  /** lag in metres along the simbox axis and in cells */
  h: Float32Array;
  lagCells: Int32Array;
  gamma: Float32Array;
  nPairs: Int32Array;
  /**
   * the model the field is expected to follow along this axis (with a secondary: the variogram the
   * co-simulation gives, = `SecondaryVariogram.axes[*].expected`), and the practical range of the
   * entered model there (m). Absent only for the merged field of a per-facies model (see
   * `variograms.groups`).
   */
  model?: Float32Array;
  /** with a secondary: the entered model along this axis */
  entered?: Float32Array;
  range?: number;
}

/** QC of one run (`modeling_run` result; also stored per interval for `modeling_qc`). */
export interface ModelingRun {
  kind: 'continuous' | 'facies';
  /** the property written */
  property: string;
  /** further properties written (kriging: `<name>_kstd`) */
  extraProperties: string[];
  realization: number;
  interval: string;
  algorithm: ModelingAlgorithm;
  seed: number;
  simbox: SimBoxInfo;
  blocked: BlockedSummary;
  conditioning: Conditioning;
  fields: FieldInfo[];
  notes: string[];
  /** time of the run in ms */
  ms: number;

  // ---- continuous
  distribution?: DistributionQc;
  /** per layer: mean of the result against the declustered mean of the blocked cells */
  verticalTrend?: { k: Int32Array; result: Float32Array; n: Int32Array; blocked: Float32Array; nBlocked: Int32Array };
  /** mean / std of the simulated normal scores over the interval (simulation algorithms; else null) */
  normalScores?: { mean: number; std: number; n: number } | null;
  /** variograms of the simulated normal-score field along the simbox axes against the model (simulation algorithms; else null) */
  variograms?: {
    result: { i: ResultVariogram; j: ResultVariogram; k: ResultVariogram };
    model: { major: ModelCurve; minor: ModelCurve; vertical: ModelCurve };
    /** per-facies models: each facies' own field (over the whole box; with a secondary over that facies' cells, where the secondary is defined) against its own expected model; [] otherwise */
    groups: { facies: number | null; result: { i: ResultVariogram; j: ResultVariogram; k: ResultVariogram } }[];
  } | null;
  transforms?: (TransformInfo & { facies: number | null })[];
  secondary?: SecondaryInfo[];
  /** with a secondary: what the simulated normal scores achieved against it */
  secondaryResult?: { normalScoreCorrelation: number | null; normalScoreStd: number | null };
  varianceMethod?: 'exact' | 'monteCarlo' | null;
  /** kriging with variance: method and precision of `<name>_kstd` */
  variance?: VarianceInfo | null;

  // ---- facies
  facies?: FaciesProportions & {
    /** global fractions: simulated, and target (the proportion curves weighted by active cells per layer) */
    resultFraction: Float32Array;
    targetFraction: Float32Array;
    /** per layer, shape [nk, nCodes] */
    resultProportions: Float32Array;
    targetProportions: Float32Array;
  };
}

export interface ModelingRealizations {
  /** realisation-set name = `meta.set` of every member */
  set: string;
  kind: 'continuous' | 'facies';
  interval: string;
  n: number;
  seed: number;
  /**
   * summary key -> property name. Continuous: mean, std, p10, p50, p90.
   * Facies: prob_<code> (probability of each facies) and mode (most probable facies).
   */
  summaries: Record<string, string>;
  /**
   * summary key -> label to show with it, e.g. p10: "P10 (low: 10 % of realisations lower) - cell-wise
   * summary of the realisations, not a realisation: ... ; reserves reporting calls this P90 ...".
   * std is the population standard deviation (ddof = 0).
   */
  labels: Record<string, string>;
  /** stored members `<set>_r001` ... (the first `keep`) */
  realizations: string[];
  stats:
    | {
        /** continuous: mean / std of every realisation over the interval: the ergodic fluctuation */
        realizations: { realization: number; mean: number | null; std: number | null }[];
        meanOfMeans: number | null;
        stdOfMeans: number | null;
      }
    | { /** facies: mean fraction per code over the realisations */ meanFraction: Record<string, number> };
  notes: string[];
  ms: number;
}

export interface ModelingNetToGross {
  property: string;
  netFraction: number | null;
  nDefined: number;
  /**
   * QC: per grid zone, the net fraction of the model against the facies LOG of the wells
   * (length-weighted samples located in the zone) and against the model at the cells those
   * samples sit in; the same per well. `curve` is the facies log linked to the facies property
   * (null when it has none: then `log` / `modelAtWells` are null and `wells` is empty).
   * A large log vs modelAtWells gap = the facies property does not honour the log, or wrong net codes.
   */
  qc: {
    curve: string | null;
    netCodes: number[];
    zones: { zone: string; kRange: [number, number]; nCells: number; model: number | null; log: number | null; modelAtWells: number | null; nSamples: number }[];
    wells: { well: string; log: number | null; modelAtWells: number | null; nSamples: number }[];
  };
}

// =========================================================================== results

export type ModelingRole =
  | 'property' | 'realization' | 'mean' | 'std' | 'p10' | 'p50' | 'p90' | 'probability' | 'mode' | 'krigingStd';

export interface ModelingProperties {
  properties: {
    name: string;
    kind: 'continuous' | 'facies';
    role: ModelingRole | null;
    /** realisation set the property belongs to */
    set: string | null;
    /** 0-based realisation index of a stored member */
    realization: number | null;
    curve: string | null;
    /** N/G made from a facies property */
    derivedFrom: { facies: string; netCodes: number[] } | null;
    /** realisation-set summaries: the label to show (see ModelingRealizations.labels); else null */
    label: string | null;
    /** a cell-wise summary of a realisation set (mean, std, P10/P50/P90, probability, mode): NOT a realisation */
    isSummary: boolean;
    /** the intervals modelled into this property so far */
    intervals: {
      interval: string;
      kRange: [number, number] | null;
      algorithm: ModelingAlgorithm | null;
      seed: number | null;
      /** ISO local time */
      created: string | null;
      nRealizations: number | null;
    }[];
    /** `modeling_qc` has QC for it (runs of this session) */
    hasQc: boolean;
  }[];
  sets: {
    name: string;
    kind: 'continuous' | 'facies';
    summaries: Record<string, string>;
    realizations: string[];
  }[];
}

export interface ModelingExport {
  directory: string;
  format: 'roff' | 'grdecl';
  files: { property: string; path: string }[];
}
