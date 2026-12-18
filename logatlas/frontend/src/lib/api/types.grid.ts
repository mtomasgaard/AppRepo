/**
 * Wire types for the 3D-grid endpoints (logatlas/api/endpoints_grid.py).
 * Owned by the grid module; keep in sync with the Python return values.
 *
 * Conventions
 * - xtgeo is optional on the Python side. When it is missing EVERY grid_* method fails with a
 *   user error "3D grid support needs the optional xtgeo package: pip install xtgeo"
 *   (AppInfo.capabilities.grid tells the UI in advance).
 * - I, J, K indices are 1-based (RMS / Eclipse convention). K ranges are 1-based INCLUSIVE
 *   pairs [k0, k1]; same for iRange / jRange.
 * - Depths (z, tvdss) are TVDSS in metres, positive DOWN.
 * - Map / mesh x,y are float32 OFFSETS in metres from the grid `origin` [x0, y0] (absolute
 *   projected coordinates = origin + offset). `origin` is the same for every response of one
 *   loaded grid (also in GridSummary.origin). Outline rings and blocked-well x/y are absolute.
 * - Large arrays arrive as typed arrays; NaN inside them means "missing".
 * - Layer selection params: give at most ONE of `zone` (grid zone name), `kRange`, or `k`
 *   (grid_layer only); none = all layers.
 */
import type { Filter } from './types';

/** One code of a discrete property (facies...). */
export interface GridCode {
  code: number;
  /** code name from the file; the code as text when the file has no name for it */
  name: string;
}

export interface GridPropertyInfo {
  name: string;
  kind: 'continuous' | 'discrete';
  /** canonical well-log curve this property models (e.g. 'PHIT'), or null when not linked */
  curve: string | null;
  /** source file (absolute path); null for a property computed in this session */
  file: string | null;
  /** 'file' = read from disk; 'computed' = made in this session (modelling result, derived property) */
  origin: 'file' | 'computed';
  /** active cells with a defined value */
  nDefined: number;
  min: number | null;
  max: number | null;
  /** continuous only (null for discrete); statistics over active cells, one count per cell */
  mean: number | null;
  std: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  /** discrete only (empty for continuous): codes present or named, with the fraction of defined cells */
  codes: (GridCode & { fraction: number })[];
}

/** A named layer range of the grid. */
export interface GridZoneInfo {
  name: string;
  /** project zone code with the same name, or null when the project has no such zone */
  code: number | null;
  /** 1-based inclusive layer range */
  k0: number;
  k1: number;
  /** active cells in the range */
  nActive: number;
}

export interface GridSummary {
  name: string;
  /** [ncol, nrow, nlay] */
  dimensions: [number, number, number];
  /** ncol * nrow * nlay */
  nCells: number;
  nActive: number;
  /** [x0, y0] absolute map coordinates that all offset coordinates are relative to */
  origin: [number, number];
  /** bounding box of the active cells' corners; x/y absolute, z = TVDSS (m, positive down) */
  bounds: { xmin: number; xmax: number; ymin: number; ymax: number; zmin: number; zmax: number };
  /** median active-cell edge lengths along I (dx) and J (dy), and median thickness dz (m) */
  cellSize: { dx: number | null; dy: number | null; dz: number | null };
  layers: {
    /** active cells per layer (length nlay; index 0 = layer K=1) */
    nActive: number[];
  };
  /** grid zones (stratigraphic order); empty when the grid is un-zoned */
  zones: GridZoneInfo[];
  /**
   * how `zones` were obtained: 'manifest' (explicit table), 'subgridNames' (ROFF subgrids named
   * like project zones), 'subgridOrder' (subgrids matched to project zones by order, equal
   * counts), 'none' (un-zoned: select layers by K range)
   */
  zoneSource: 'manifest' | 'subgridNames' | 'subgridOrder' | 'none';
  /** ROFF subgrids as stored in the file (useful K-range presets even when un-zoned); code is null */
  subgrids: GridZoneInfo[];
  properties: GridPropertyInfo[];
  files: { geometry: string | null; properties: Record<string, string | null> };
}

// --------------------------------------------------------------------------- grid_load

/** One property to load. */
export interface GridPropertySpec {
  /** property name; also the parameter / keyword looked up in the file (PORO, PHIT, ...) */
  name: string;
  /** ROFF / GRDECL / INIT file; default = the geometry file. Relative paths resolve against the project folder. */
  file?: string;
  /** linked log curve; default = a project curve with the same name (case-insensitive) */
  curve?: string;
  /** force discrete (codes are rounded); default = as stored in the file */
  discrete?: boolean;
}

/**
 * `grid_load` params. With no params, loads what the project manifest declares.
 * Geometry format by extension: .roff, .egrid, .grdecl (.bgrdecl).
 * Without `geometry`, `properties` / `zones` override the manifest's lists.
 */
export interface GridLoadParams {
  geometry?: string;
  properties?: GridPropertySpec[];
  /** grid layer -> project zone mapping, 1-based inclusive K ranges */
  zones?: { zone: string; k0: number; k1: number }[];
  name?: string;
}
/** `grid_load` result: GridSummary. `grid_unload` result: { unloaded: true }. `grid_summary`: GridSummary | null. */
export type GridLoadResult = GridSummary;

/**
 * `grid_prefetch` (no params): reads the manifest's grid WITHOUT changing the project (not
 * state-changing, so other calls are not held back); a following `grid_load()` with no params
 * attaches it at once. `ready` false: `reason` 'loaded' (a grid is loaded) | 'no grid declared'.
 */
export interface GridPrefetchResult {
  ready: boolean;
  reason?: 'loaded' | 'no grid declared';
}

// ------------------------------------------------------- grid_property_remove / _export

/** `grid_property_remove` params; result: GridSummary. Files on disk are never touched. */
export interface GridPropertyRemoveParams {
  name: string;
}

/**
 * `grid_property_export` params. ROFF (binary) is read by RMS and Petrel; GRDECL is an Eclipse
 * keyword include (keyword = property name upper-cased, max 8 characters; undefined and inactive
 * cells are written as 0). A relative path is written inside the project folder.
 */
export interface GridPropertyExportParams {
  name: string;
  path: string;
  /** default: from the extension (.roff -> roff, anything else -> grdecl) */
  format?: 'roff' | 'grdecl';
}
export interface GridPropertyExportResult {
  path: string;
  format: 'roff' | 'grdecl';
}

// --------------------------------------------------------------------------- grid_layer

export type GridLayerStat = 'mean' | 'isochore' | 'top';

export interface GridLayerParams {
  /** required for stat 'mean'; ignored for 'isochore' / 'top' */
  property?: string;
  /** single layer (1-based) */
  k?: number;
  kRange?: [number, number];
  zone?: string;
  /**
   * 'mean' (default): single layer -> the cell value; a range -> thickness(dz)-weighted mean over
   *   active cells (continuous) or the code with the largest total thickness (discrete).
   * 'isochore': summed vertical thickness of the active cells in the range (m).
   * 'top': TVDSS (m) of the top face of the first active cell in the range.
   */
  stat?: GridLayerStat;
}

/** One quad per grid column that has an active cell (and, for 'mean', a defined value). */
export interface GridLayer {
  property: string | null;
  stat: GridLayerStat;
  /** layers used, 1-based inclusive */
  kRange: [number, number];
  zone: string | null;
  origin: [number, number];
  /** number of quads */
  n: number;
  /**
   * shape (n, 4, 2) flattened: x,y offsets of the 4 corners of the column's top face (top face of
   * its first active cell in the range), in ring order -> draw as a polygon directly.
   */
  quads: Float32Array;
  /** shape (n): value per quad (property value / code, isochore m, or top TVDSS m) */
  values: Float32Array;
  /** shape (n, 2) flattened: 1-based I, J of each quad's column (for hover read-out) */
  ij: Int32Array;
  kind: 'continuous' | 'discrete';
  /** discrete property: named codes */
  codes: GridCode[];
  /** [min, max] of `values`; [null, null] when n = 0 */
  valueRange: [number | null, number | null];
}

// --------------------------------------------------------------------------- grid_mesh

export interface GridMeshParams {
  /** colour by this property (and enables valueRange / codes); omit for geometry only */
  property?: string;
  zone?: string;
  kRange?: [number, number];
  iRange?: [number, number];
  jRange?: [number, number];
  /** keep cells with min <= value <= max (either bound may be null); continuous property */
  valueRange?: [number | null, number | null];
  /** keep cells whose code is listed; discrete property */
  codes?: number[];
  /** refuse (user error naming the count) above this many triangles; default 1 500 000, hard max 5 000 000 */
  maxTriangles?: number;
}

/**
 * Shell of the selected cells: every face of a selected active cell whose neighbour across the
 * face (by index) is unselected, inactive or outside the grid. Peel the grid with zone / K / I / J
 * ranges or a property range. Faces have UNSHARED vertices: face f owns vertices 4f..4f+3 and
 * triangles 2f, 2f+1. Triangle winding is not consistent -> render double-sided.
 * Payload is ~55 bytes per triangle (168k triangles ≈ 9 MB for the full Drogon shell).
 */
export interface GridMesh {
  property: string | null;
  origin: [number, number];
  kRange: [number, number];
  iRange: [number, number];
  jRange: [number, number];
  /** selected cells */
  nCells: number;
  nFaces: number;
  nTriangles: number;
  /** shape (4 * nFaces, 3) flattened: x, y offsets from origin, z = TVDSS (m, positive DOWN) */
  vertices: Float32Array;
  /** shape (2 * nFaces, 3) flattened: vertex indices of the triangles */
  indices: Uint32Array;
  /** ONE VALUE PER FACE (length nFaces; vertex v belongs to face v >> 2); null without property */
  values: Float32Array | null;
  /**
   * owning cell of each face as a 0-based linear index c = i + ncol * (j + nrow * k);
   * 1-based I = c % ncol + 1, J = floor(c / ncol) % nrow + 1, K = floor(c / (ncol * nrow)) + 1
   */
  faceCell: Uint32Array;
  /** which face of the cell: 0 top, 1 bottom, 2 I-, 3 I+, 4 J-, 5 J+ */
  faceKind: Uint8Array;
  kind: 'continuous' | 'discrete';
  codes: GridCode[];
  /** [min, max] of the face values; [null, null] without property or faces */
  valueRange: [number | null, number | null];
}

// --------------------------------------------------------------------------- grid_outline

export interface GridOutlineParams {
  zone?: string;
  kRange?: [number, number];
}

/** Map-view boundary of the columns having an active cell in the layer range. */
export interface GridOutline {
  kRange: [number, number];
  /** closed rings (last point connects to the first), largest first */
  rings: {
    /** shape (m, 2) flattened: ABSOLUTE x, y */
    xy: Float64Array;
    /** true for a hole inside the active area (inactive columns surrounded by active ones) */
    hole: boolean;
  }[];
}

// --------------------------------------------------------------------------- grid_vertical_profile

export interface GridVerticalProfileParams {
  property: string;
  zone?: string;
  kRange?: [number, number];
  /** add the blocked-well counterpart (needs a linked curve); default true */
  blocked?: boolean;
  /** samples the blocked side is built from (wells, INCL / TVDUNC cutoffs, exclusions ...) */
  filter?: Filter;
  /** blocking average per curve, see `BlockingAverage` */
  methods?: Record<string, BlockingAverage>;
}

/**
 * How the samples in a cell are averaged (each weighted by its along-hole length): default
 * 'geometric' for log-scale curves (permeability, resistivity), 'arithmetic' otherwise.
 * Geometric and harmonic use positive values only.
 */
export type BlockingAverage = 'arithmetic' | 'geometric' | 'harmonic';

/**
 * Per-layer statistics over the active cells of each layer (one count per cell). Arrays have
 * one entry per layer of kRange, top layer first.
 */
export interface GridVerticalProfile {
  property: string;
  kind: 'continuous' | 'discrete';
  kRange: [number, number];
  /** 1-based layer numbers */
  k: Int32Array;
  /** grid zone name of each layer, null when unmapped */
  zone: (string | null)[];
  /** mean TVDSS (m) of the layer's active cell centres (NaN when the layer has none) */
  tvdss: Float32Array;
  /** cells with a defined value per layer */
  n: Int32Array;
  /** continuous only (NaN for empty layers) */
  mean?: Float32Array;
  p10?: Float32Array;
  p50?: Float32Array;
  p90?: Float32Array;
  /** discrete only: codes present in the range */
  codes?: GridCode[];
  /** discrete only: shape (nLayers, codes.length) flattened; proportion of cells per code */
  fraction?: Float32Array;
  /**
   * blocked-well cells in the same layers, blocked from the samples passing `filter`, using the
   * property's linked curve; null when the property has no linked curve or blocked=false
   */
  blocked: {
    curve: string;
    /** blocked cells per layer */
    n: Int32Array;
    /** continuous: mean of the blocked values per layer (NaN where n = 0) */
    mean?: Float32Array;
    /** continuous: the in-cell averaging used for the blocked values */
    method?: BlockingAverage;
    /** discrete: shape (nLayers, codes.length) flattened */
    fraction?: Float32Array;
  } | null;
}

// --------------------------------------------------------------------------- grid_blocked_wells

export interface GridBlockedWellsParams {
  /** log curves to upscale; default = the curves linked to grid properties */
  curves?: string[];
  /** samples to use (cutoffs, wells, zones by the zone log...) */
  filter?: Filter;
  /** blocking average per curve (default geometric for log-scale curves, else arithmetic) */
  methods?: Record<string, BlockingAverage>;
}

/** How samples are located and upscaled (human-readable, show in a tooltip). */
export interface GridBlockingMethod {
  continuous: string;
  discrete: string;
  /** we use no bias (no facies/zone-biased averaging) */
  bias: string;
  cellAssignment: string;
}

/** Where the filtered log samples with a value of a blocked curve landed (the filter bar's units). nActive + nInactive + nOutside + nNoCoordinates = nSamples */
export interface GridLocationStats {
  nSamples: number;
  /** in an active cell -> used for blocking */
  nActive: number;
  /** inside the grid but in an inactive cell -> not used */
  nInactive: number;
  /** above, below or beside the grid -> not used */
  nOutside: number;
  /** sample without X/Y/TVDSS -> not used */
  nNoCoordinates: number;
}

/**
 * Well zone log vs grid zone of the cell each sample lands in, counted over samples in active
 * cells whose zone-log zone is a mapped grid zone.
 */
export interface GridZoneAgreement {
  n: number;
  nAgree: number;
  /** nAgree / n, null when n = 0 (e.g. un-zoned grid) */
  fraction: number | null;
  byZone: { zone: string; n: number; nAgree: number; fraction: number | null }[];
}

/** One row per (well, cell) pair, ordered along each well by first entry (well order of `wells`). */
export interface GridBlockedWells {
  /** project well names; cells.well indexes this list */
  wells: string[];
  curves: string[];
  properties: string[];
  method: GridBlockingMethod;
  /** averaging used per continuous curve */
  methods: Record<string, BlockingAverage>;
  location: GridLocationStats;
  zoneAgreement: GridZoneAgreement;
  nCells: number;
  cells: {
    well: Int16Array;
    /** 1-based cell indices */
    i: Int32Array;
    j: Int32Array;
    k: Int32Array;
    /** DMD-weighted mean MD of the samples in the cell, and min / max sample MD */
    md: Float32Array;
    mdTop: Float32Array;
    mdBase: Float32Array;
    /** DMD-weighted mean sample position in the cell; x/y ABSOLUTE, tvdss positive down */
    x: Float64Array;
    y: Float64Array;
    tvdss: Float32Array;
    nSamples: Int32Array;
    /** project zone code: most common zone-log code in the cell / zone of the grid layer; -1 = none */
    logZone: Int16Array;
    gridZone: Int16Array;
  };
  /** blocked (upscaled) log values per curve; NaN where the cell had no valid sample of that curve */
  logs: Record<string, Float32Array>;
  /** grid property values in the same cells, per grid property */
  grid: Record<string, Float32Array>;
}

// --------------------------------------------------------------------------- grid_compare

export interface GridCompareParams {
  property: string;
  /** default = the property's linked curve */
  curve?: string;
  /**
   * filter.zones selects zones (logs by zone log, blocked + grid cells by grid zone).
   * Cutoffs / discrete selections also apply to grid cells when the cutoff curve has a linked
   * grid property; tvdssRange applies to cell centres; wells and mdRange only to logs/blocked.
   */
  filter?: Filter;
  /** histogram bins (5..200, default 40) */
  bins?: number;
  /** blocking average per curve (default geometric for log-scale curves, else arithmetic) */
  methods?: Record<string, BlockingAverage>;
}

/** Percentiles: Hazen (type 5), the same definition as the statistics endpoints. */
export interface GridStats {
  n: number;
  mean: number | null;
  std: number | null;
  min: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  max: number | null;
}

interface GridCompareBase {
  curve: string;
  property: string;
  /** zones tabulated in byZone (the filter's zones, else every mapped grid zone) */
  zones: string[];
  /** filter parts that could not be applied to grid cells, for display */
  notes: string[];
  /** location of the filtered samples used for blocking */
  location: GridLocationStats;
  /** how each population is weighted: logs by the filter's `weighting` (default 'md' = along-hole length), cells one count each */
  weights: { logs: 'md' | 'tvd' | 'equal'; blocked: 'cell'; grid: 'cell' };
  /** in-cell averaging of the blocked curve ('mode' for a discrete curve) */
  blockingMethod: BlockingAverage | 'mode';
}

/** Continuous pair: histograms on shared edges + CDF + stats for the three populations. */
export interface GridCompareContinuous extends GridCompareBase {
  kind: 'continuous';
  /** bins + 1 shared bin edges (log-spaced when the curve displays on a log scale and all values > 0) */
  edges: number[];
  scale: 'linear' | 'log';
  populations: Record<'logs' | 'blocked' | 'grid', {
    stats: GridStats;
    /** per bin, fraction of the population's (weighted) total; values outside edges are clipped into end bins */
    fraction: number[];
    /** cumulative fraction at each edge (length bins + 1, starts at 0) */
    cdf: number[];
  }>;
  /** blocked log value (x) vs grid value (y) in the same cell */
  pairs: {
    n: number;
    /** Pearson correlation, null when n <= 2 or no variance */
    r: number | null;
    /** mean(grid - blocked log) */
    bias: number | null;
    x: Float32Array;
    y: Float32Array;
    /** index into `wells` */
    well: Int16Array;
    wells: string[];
    /** true when x/y were randomly subsampled to 20 000 points (n, r, bias use all) */
    decimated: boolean;
  };
  /** per zone: mean and n of the three populations */
  byZone: {
    zone: string;
    logs: { n: number; mean: number | null };
    blocked: { n: number; mean: number | null };
    grid: { n: number; mean: number | null };
  }[];
}

/** Discrete pair (facies): proportion per code for the three populations. */
export interface GridCompareDiscrete extends GridCompareBase {
  kind: 'discrete';
  /** codes present in any population; populations[*].fraction follows this order */
  codes: GridCode[];
  populations: Record<'logs' | 'blocked' | 'grid', { n: number; fraction: (number | null)[] }>;
  pairs: {
    n: number;
    /** fraction of blocked cells whose blocked code equals the grid code */
    agreement: number | null;
    /** counts[blockedCodeIndex][gridCodeIndex], indices into `codes` */
    matrix: number[][];
  };
  byZone: { zone: string; logs: { n: number }; blocked: { n: number }; grid: { n: number } }[];
}

export type GridCompare = GridCompareContinuous | GridCompareDiscrete;
