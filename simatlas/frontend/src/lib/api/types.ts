/** Response shapes of the engine API (simatlas/api/endpoints_*.py). */
import type { NumArray } from './client';

export type { NumArray };

export interface PropInfo {
  name: string;
  label: string;
  unit: string;
  kind: 'dynamic' | 'derived' | 'static' | 'region';
}

export interface RunInfo {
  id: string;
  name: string;
  nsteps: number;
  dates: string[];
  days: number[];
  props: PropInfo[];
  nvectors: number;
  wells: number;
  source: string | null;
  ensemble: string | null; // realisation of this ensemble
  realization: number | null;
}

export interface ProjectSummary {
  name: string;
  path: string;
  crs: string | null;
  units: string;
  grid: {
    nx: number;
    ny: number;
    nz: number;
    nactive: number;
    bbox: { xmin: number; xmax: number; ymin: number; ymax: number; zmin: number; zmax: number };
    layerCounts: number[];
    affine: number[] | null;
    verticalPillars: boolean;
    origin: [number, number];
  };
  zones: { name: string; k0: number; k1: number }[];
  regions: Record<string, Record<string, string>>;
  static: PropInfo[];
  runs: RunInfo[];
  ensembles: { name: string; members: string[] }[];
}

export interface EnsembleFan {
  p10: Float32Array; // high case (90th percentile)
  p50: Float32Array;
  p90: Float32Array; // low case (10th percentile)
  mean: Float32Array;
  min: Float32Array;
  max: Float32Array;
  members?: Float32Array; // nmembers x nt
}

export interface EnsembleSeries {
  ensemble: string;
  members: string[];
  t: Float64Array;
  vectors: Record<string, EnsembleFan>;
  history: Record<string, { t: Float64Array; v: Float32Array }>;
  units: Record<string, string>;
  labels: Record<string, string>;
}

export type EnsStat = 'mean' | 'p10' | 'p50' | 'p90' | 'spread' | 'std';

export interface EnsembleKpis {
  ensemble: string;
  members: string[];
  names: string[];
  kpis: Record<string, { values: Float32Array; p10: number; p50: number; p90: number; mean: number; min: number; max: number }>;
  units: Record<string, string>;
}

export interface MapGeometry {
  nx: number;
  ny: number;
  origin: [number, number];
  pillars: Float32Array; // (ny+1, nx+1, 2) local x, y
  affine: number[] | null; // world: x0, y0, ax, ay, bx, by
}

export interface MapValues {
  values: Float32Array; // (ny, nx)
  agg: string;
  step: number;
  date: string | null;
  stats: { count: number; min: number | null; max: number | null; mean: number | null };
  unit: string;
  integer: boolean;
}

export interface MapRange {
  min: number | null;
  max: number | null;
  symmetric: boolean;
}

export interface WellInfo {
  name: string;
  type: 'prod' | 'winj' | 'ginj' | 'oinj' | 'unknown';
  kind: 'vertical' | 'deviated' | 'horizontal';
  first: number;
  last: number;
  open: Uint8Array;
  exists: Uint8Array;
  path: Float32Array; // (n, 3) local x, y, depth
  head: [number, number, number];
  layers: number[];
  cells: number[];
}

export interface WellsResponse {
  wells: WellInfo[];
  origin: [number, number];
}

export interface CellInfo {
  i: number;
  j: number;
  k: number | null;
  active: boolean;
  index?: number;
  xyz?: [number, number, number];
  date?: string | null;
  static?: Record<string, number>;
  dynamic?: Record<string, number>;
  history?: Record<string, Float32Array>;
  step?: number;
}

export interface SeriesResponse {
  runs: Record<string, { t: Float64Array; reportMs: Float64Array; vectors: Record<string, { v: Float32Array; t?: Float64Array }> }>;
  history: Record<string, { t: Float64Array; v: Float32Array; name: string }>;
  units: Record<string, string>;
  labels: Record<string, string>;
}

export interface Catalogue {
  groups: Record<string, Record<string, string[]>>;
  units: Record<string, string>;
  labels: Record<string, string>;
}

export interface Misfit {
  wells: string[];
  keywords: string[]; // may end with 'RFT' (pressure surveys; nrms / bias divided by rftScale)
  nrms: Float32Array; // (nwells, nkw)
  bias: Float32Array;
  historyEndMs: number | null;
  rftScale?: number;
  rftTotalRms?: number | null;
}

export interface ProfileRun {
  id: string;
  step: number;
  depth: Float32Array; // per connection (cell centre)
  k: Int32Array;
  zone: Int16Array; // -1 none
  pressure?: Float32Array; // grid pressure at the step
  initial?: Float32Array; // grid pressure at step 0
  swat?: Float32Array;
  sgas?: Float32Array;
  plt?: { orat: Float32Array; wrat: Float32Array; grat: Float32Array }; // production > 0, injection < 0
  open?: Uint8Array;
  rft?: { t: Float64Array; depth: Float32Array; pressure: Float32Array }; // the run's own RFT output
  atObs?: Float32Array; // simulated pressure at each observed point
}

export interface WellProfile {
  well: string;
  runs: ProfileRun[];
  zones: { name: string; index: number; top: number; base: number }[];
  zoneNames: string[];
  surveys: number[]; // ms, measured or simulated survey dates
  unit: string;
  stepMs: number;
  observed?: { t: Float64Array; depth: Float32Array; pressure: Float32Array; error: Float32Array };
}

export interface ZoneFlow {
  names: string[];
  t: Float64Array;
  available: boolean;
  orat?: Float32Array; // nsteps x groups
  wrat?: Float32Array;
  grat?: Float32Array;
}

export interface SectionWell {
  name: string;
  type: string;
  kind: string;
  d: Float32Array;
  z: Float32Array;
  near: Uint8Array;
  minOff: number;
}

export interface SectionGeometry {
  S: number;
  nz: number;
  length: number;
  zmin: number;
  zmax: number;
  path: Float32Array; // local x, y pairs (map)
  vertices: Float32Array; // distances of the polyline's bends
  d0: Float32Array;
  d1: Float32Array;
  I: Int32Array;
  J: Int32Array;
  zt0: Float32Array; // nz x S
  zt1: Float32Array;
  zb0: Float32Array;
  zb1: Float32Array;
  active: Uint8Array;
  zones: { name: string; k0: number; k1: number }[];
  wells: SectionWell[];
}

export interface SectionValues {
  values: Float32Array; // nz x S
  step: number;
  date: string | null;
  unit: string;
  integer: boolean;
  stats: { count: number; min: number | null; max: number | null; mean: number | null };
}
