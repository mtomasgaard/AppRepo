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
  keywords: string[];
  nrms: Float32Array; // (nwells, nkw)
  bias: Float32Array;
  historyEndMs: number | null;
}
