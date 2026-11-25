/**
 * Wire types for the 3D-grid endpoints (logatlas/api/endpoints_grid.py).
 * Owned by the grid module; keep in sync with the Python return values.
 */

export interface GridPropertyInfo {
  name: string;
  kind: 'continuous' | 'discrete';
  min: number | null;
  max: number | null;
  mean: number | null;
  codes: { code: number; name: string }[];
}

export interface GridSummary {
  name: string;
  /** [ncol, nrow, nlay] */
  dimensions: [number, number, number];
  nActive: number;
  properties: GridPropertyInfo[];
}
