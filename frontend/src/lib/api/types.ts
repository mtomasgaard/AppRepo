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
  /** wells that penetrate the zone */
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
  /** surface location */
  x: number;
  y: number;
  kb: number;
  mdMin: number | null;
  mdMax: number | null;
  tvdssMin: number | null;
  tvdssMax: number | null;
  nSamples: number;
  /** curves with at least one valid sample in this well */
  curves: string[];
  /** zone names penetrated, in stratigraphic order */
  zones: string[];
  tops: TopInfo[];
  /** max inclination from vertical along the path, degrees */
  maxInclination: number | null;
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
  curves: CurveInfo[];
  /** stratigraphic order, shallowest first */
  zones: ZoneInfo[];
  /** zone names the project marks as the reservoir interval of interest (default filter) */
  focusZones: string[];
  bounds: Bounds;
  polylines: MapPolyline[];
  grid: GridSummary | null;
  /** non-fatal problems found while loading (skipped files, wells without trajectory...) */
  warnings: string[];
}

export interface ZoneInterval {
  zone: string;
  run: number;
  topMd: number;
  baseMd: number;
  topTvdss: number;
  baseTvdss: number;
}

/** `well_logs` response: curves of one well, optionally decimated for display. */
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
}

/** `trajectories` response: every well path, decimated for map / 3D display. */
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

/** `wells_curve` response: one curve sampled along every well path (3D colouring, map tracks). */
export interface WellsCurve {
  curve: string;
  min: number | null;
  max: number | null;
  wells: {
    name: string;
    md: Float32Array;
    x: Float64Array;
    y: Float64Array;
    tvdss: Float32Array;
    value: Float32Array;
  }[];
}
