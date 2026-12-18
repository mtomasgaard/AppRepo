/**
 * Wire types for the project / data-access endpoints (logatlas/api/endpoints_project.py).
 *
 * Conventions: lengths in metres; x/y are projected map coordinates; `tvdss` is true
 * vertical depth below mean sea level, positive DOWN; `md` is measured depth along hole.
 * Large numeric arrays arrive as typed arrays (decoded from `$nd` payloads by the
 * transport); NaN inside a typed array means "missing". Scalars that may be missing are
 * `number | null`.
 */
import type { GridSummary } from './types.grid';

export type NumArray = Float32Array | Float64Array | Int32Array | Int16Array | Uint8Array | Uint32Array;

/** Sample selection understood by every analysis endpoint (see logatlas.model.Filter). */
export interface Filter {
  /** Well names to include. Omit for all wells. */
  wells?: string[];
  /** Zone names to include. Omit for every sample (zoned or not). */
  zones?: string[];
  /** Keep samples whose curve value lies within [min, max] (either bound optional). */
  cutoffs?: Cutoff[];
  /** Keep samples whose discrete-curve code is in the list, e.g. { FACIES: [1, 2] }. */
  discrete?: Record<string, number[]>;
  tvdssRange?: [number, number];
  mdRange?: [number, number];
  /**
   * How samples are weighted in every statistic: 'md' (default) = along-hole length each
   * sample represents; 'tvd' = its vertical thickness (along-hole length x |cos(inclination)|),
   * which stops long laterals from dominating; 'equal' = one count per sample.
   */
  weighting?: 'md' | 'tvd' | 'equal';
  /** honour the project's manual exclude-intervals (default true); see types.quality.ts */
  applyExclusions?: boolean;
  /**
   * Markings made part of the filter: each rule keeps only / drops the samples its marking
   * selects (a value range, a lasso, wells, depth intervals). See types.marking.ts.
   */
  selections?: import('./types.marking').SelectionRule[];
}

export interface Cutoff {
  curve: string;
  min?: number | null;
  max?: number | null;
}

export interface SampleInfo {
  id: string;
  name: string;
  description: string;
  /** false when the sample's files are not present on disk */
  available: boolean;
  hasGrid: boolean;
}

export interface AppInfo {
  version: string;
  samples: SampleInfo[];
  capabilities: {
    /** xtgeo is installed, so 3D grids can be loaded */
    grid: boolean;
    /** native file dialogs are available (desktop window); false under the stdio test bridge */
    dialogs: boolean;
  };
  /** what the command line asked to open, if anything */
  startup: { project: string | null; sample: string | null } | null;
  /** the currently open project, if any */
  project: ProjectSummary | null;
}

export interface CurveInfo {
  /** canonical name, identical in every well (e.g. PHIT, SW, VSH, GR, KLOGH) */
  name: string;
  /** gr | porosity | sw | vsh | perm | density | neutron | sonic | resistivity | caliper | facies | netflag | other ... */
  family: string;
  unit: string;
  kind: 'continuous' | 'discrete';
  /** display hint */
  scale: 'linear' | 'log';
  displayMin: number | null;
  displayMax: number | null;
  description: string;
  /** discrete curves only */
  codes: { code: number; name: string }[];
  /** number of wells carrying this curve, and total valid samples */
  nWells: number;
  nSamples: number;
  min: number | null;
  max: number | null;
  mean: number | null;
}

export interface ZoneInfo {
  code: number;
  name: string;
  /** optional project-defined colour (hex); null -> the UI assigns one */
  color: string | null;
  /** wells with at least one sample (log or position row) in the zone */
  nWells: number;
}

export interface TopInfo {
  name: string;
  md: number;
  tvdss: number | null;
  x: number | null;
  y: number | null;
}

export interface WellInfo {
  name: string;
  /** surface location; null when none is known (own data without wellheads / coordinates) */
  x: number | null;
  y: number | null;
  kb: number;
  mdMin: number | null;
  mdMax: number | null;
  tvdssMin: number | null;
  tvdssMax: number | null;
  /** log samples with at least one valid curve value (0 for picks-only wells) */
  nSamples: number;
  /** curves with at least one valid sample in this well (zone logs excluded, see ProjectSummary.zoneCurves) */
  curves: string[];
  /** valid (non-missing) sample count per curve in this well, for every name in `curves` */
  curveSamples: Record<string, number>;
  /** zone names penetrated, in stratigraphic order */
  zones: string[];
  tops: TopInfo[];
  /** max inclination from vertical along the path, degrees (approximate for trajectories from picks) */
  maxInclination: number | null;
  /**
   * Free-text facts about the well. Keys set by the loader:
   * `trajectory` ('log file' | 'position table' | 'survey (minimum curvature)' |
   *   'approximated from picks' | 'vertical'), `kbSource`, `source` (file names),
   * `curveSources` (e.g. "RHOB<-DEN, NPHI<-NEU"), `logs` ('none (picks only)'),
   * `wellhead` ('from shallowest pick').
   */
  meta: Record<string, string>;
}

export interface Bounds {
  xmin: number; xmax: number;
  ymin: number; ymax: number;
  zmin: number | null; zmax: number | null;
}

/** Closed or open polyline in map coordinates (field outline, licence boundary, fault trace...). */
export interface MapPolyline {
  name: string;
  closed: boolean;
  x: Float64Array;
  y: Float64Array;
}

export interface ProjectSummary {
  name: string;
  path: string | null;
  description: string;
  /** data source / licence attribution to display */
  attribution: string;
  crs: string | null;
  wells: WellInfo[];
  /** log curves (zone logs read from files are NOT listed here; see zoneCurves) */
  curves: CurveInfo[];
  /** discrete zone-log curves available as a zonation source for `set_zonation` (e.g. ['ZONELOG']) */
  zoneCurves: string[];
  /** stratigraphic order, shallowest first */
  zones: ZoneInfo[];
  /** zone names the project marks as the reservoir interval of interest (default filter) */
  focusZones: string[];
  /** the zone a view should open on: the focus zone with the most porosity data (the reservoir); null without zones */
  primaryZone: string | null;
  bounds: Bounds;
  polylines: MapPolyline[];
  /** summary of the LOADED grid; null until `grid_load` has been called (see gridDeclared) */
  grid: GridSummary | null;
  /** the project manifest declares a grid (project.meta.grid), whether or not it is loaded yet */
  gridDeclared: boolean;
  /** how the current zones were derived; null when the project has no zonation */
  zonation: Zonation | null;
  /** non-fatal problems found while loading (skipped files, wells without trajectory...) */
  warnings: string[];
}

/** Current zonation source (also the params of `set_zonation`). */
export interface Zonation {
  /** 'tops': from well picks; 'curve': from a discrete zone log */
  source: 'tops' | 'curve';
  /** canonical zone-log curve name when source = 'curve' (e.g. 'ZONELOG'), else null */
  curve: string | null;
  /** pick names (tops) or zone-log labels (curve) ignored / mapped to no zone */
  exclude: string[];
  /**
   * tops only: picks of a zone crossed again from inside that zone, and how they were read -
   * "leaving it upward" (a climbing well and horizon-named picks) or "a repeated pick, zone kept"
   * (a hole going down too steeply to cross the surface from below). Worth a check.
   */
  notes?: string[];
}

export interface ZoneInterval {
  zone: string;
  run: number;
  topMd: number;
  baseMd: number;
  topTvdss: number;
  baseTvdss: number;
}

/** `well_logs` params. */
export interface WellLogsParams {
  well: string;
  /** canonical curve names; omit for every log curve of the well (zone logs only when named explicitly) */
  curves?: string[];
  /** default 6000; decimation keeps per-bucket min & max of continuous curves */
  maxSamples?: number | null;
  mdRange?: [number, number];
}

/**
 * `well_logs` response: curves of one well, optionally decimated for display.
 * When decimated, each depth bucket becomes TWO rows (at its first and last sample MD):
 * continuous curves carry the bucket min and max in depth order (spikes/thin beds survive);
 * positions, zone and discrete curves carry actual sample values (never averaged).
 */
export interface WellLogs {
  well: string;
  md: Float32Array;
  tvdss: Float32Array;
  x: Float64Array;
  y: Float64Array;
  /** zone code per sample, -1 = none */
  zone: Int16Array;
  curves: Record<string, Float32Array>;
  tops: TopInfo[];
  zoneIntervals: ZoneInterval[];
  /** true when the arrays were decimated to honour maxSamples */
  decimated: boolean;
  /** number of samples before decimation (within mdRange) */
  nTotal: number;
}

/**
 * `trajectories` params: { maxPointsPerWell?: number (default 1500) }.
 * Response: every well path from the surface/first station to TD, simplified by distance
 * tolerance (curvature kept; first/last point and zone boundaries always kept).
 * Path parts outside the well's sampled data have zone -1.
 */
export interface Trajectories {
  wells: {
    name: string;
    md: Float32Array;
    x: Float64Array;
    y: Float64Array;
    tvdss: Float32Array;
    zone: Int16Array;
  }[];
}

/** `wells_curve` params. */
export interface WellsCurveParams {
  curve: string;
  filter?: Filter;
  /** default 2000; larger wells keep the min- and max-valued actual sample of each depth bucket */
  maxPointsPerWell?: number | null;
  /** budget for the whole answer: per well maxPoints / wells (at least 100, at most maxPointsPerWell) */
  maxPoints?: number | null;
}

/** `wells_curve` response: one curve sampled along every well path (3D colouring, map tracks).
 * Only samples passing the filter and with a valid value are returned. */
export interface WellsCurve {
  curve: string;
  /** over all passing samples (before decimation) */
  min: number | null;
  max: number | null;
  /** passing samples (before decimation) */
  n: number;
  /** points sent (after decimation) */
  nReturned: number;
  /** the per-well budget applied (null = none) */
  maxPointsPerWell: number | null;
  wells: {
    name: string;
    md: Float32Array;
    x: Float64Array;
    y: Float64Array;
    tvdss: Float32Array;
    value: Float32Array;
  }[];
}

/** `open_sample` params: { id: 'volve' | 'drogon' } -> ProjectSummary. */
export interface OpenSampleParams { id: string }

/** `open_project` params: a project folder (or its project.json) -> ProjectSummary. */
export interface OpenProjectParams { path: string }

/** `pick_path` params: native dialog (desktop window only). */
export interface PickPathParams {
  kind: 'folder' | 'files' | 'save';
  title?: string;
  /** pywebview filters, e.g. ['LAS files (*.las;*.LAS)', 'All files (*.*)'] */
  fileTypes?: string[];
  /** suggested file name for kind = 'save' */
  defaultName?: string;
}
/** `pick_path` response: chosen paths; empty when cancelled or when no dialogs exist (capabilities.dialogs = false). */
export interface PickPathResult { paths: string[] }

/**
 * `import_data` params -> ProjectSummary. Each path is classified by content: LAS / RMS well /
 * CSV logs, picks tables, deviation surveys or position tables, wellhead tables, polylines;
 * a folder is loaded as a project folder. 'extend' re-reads the open project's sources plus
 * the new files (default 'new'). Files that cannot be used are listed in ProjectSummary.warnings.
 */
export interface ImportDataParams {
  paths: string[];
  mode?: 'new' | 'extend';
}

/** `set_zonation` params -> ProjectSummary (zone codes are re-derived; cached results are dropped). */
export interface SetZonationParams {
  source: 'tops' | 'curve';
  /** zone-log curve for source 'curve' (alias-resolved, e.g. 'Zone' -> 'ZONELOG'); default ZONELOG */
  curve?: string;
  /** tops: pick names to ignore (e.g. 'Seabed'); curve: labels mapped to no zone (e.g. 'Above', 'Below') */
  exclude?: string[];
}

/** `export_csv` params. */
export interface ExportCsvParams {
  /** target file; omit to ask with a save dialog (desktop) or write to ~/Downloads (or home) */
  path?: string;
  defaultName: string;
  columns: string[];
  /** null / NaN become empty cells */
  rows: (string | number | boolean | null)[][];
}
/** `export_csv` response: the written file, or null when the save dialog was cancelled. */
export interface ExportCsvResult { path: string | null }

/**
 * `export_file` params: save binary content produced in the UI (a PNG snapshot...). Browser
 * downloads do not work inside the desktop webview, so use this for every non-CSV "save".
 */
export interface ExportFileParams {
  /** suggested file name including extension, e.g. "logatlas-3d.png" */
  defaultName: string;
  /** file content, base64 (a `data:...;base64,` URL as produced by canvas.toDataURL is accepted) */
  dataBase64: string;
  /** write here without asking; omit to get a save dialog (desktop) or a file in Downloads */
  path?: string;
  /** dialog filter, e.g. ["PNG image (*.png)"] */
  fileTypes?: string[];
}
/** `export_file` response: the written file and its size, or path null when the dialog was cancelled. */
export interface ExportFileResult { path: string | null; bytes?: number }

/** `filter_summary` params: { filter?: Filter }. Cheap; meant for live display while editing a filter. */
export interface FilterSummary {
  /** logged samples passing the filter (rows with at least one valid log value; picks-only position rows not counted) */
  nSamples: number;
  /** wells with at least one passing sample */
  nWells: number;
  /** distinct zones (not counting 'no zone') among passing samples */
  nZones: number;
  /** along-hole length represented by the passing samples (sum of DMD), metres */
  loggedMetres: number;
  /** the filter's sample weighting the two shares below refer to */
  weighting: 'md' | 'tvd' | 'equal';
  /**
   * share (0..1) of the statistical weight of the passing samples that comes from hole steeper
   * than `highAngleDeg` (INCL); null without samples. With 'md' weighting a lateral can carry
   * most of every pooled statistic - warn above `dominanceWarning` and offer 'tvd' weighting.
   */
  highAngleShare: number | null;
  /** the single heaviest well and its share (0..1) of the weight; null without samples */
  topWell: { well: string; share: number } | null;
  /** 60 */
  highAngleDeg: number;
  /** 0.5: the share above which the UI warns */
  dominanceWarning: number;
}
