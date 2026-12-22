/** Dataset and column shapes shared by the data engine, the plots and the dashboard. */

export type ColKind = 'num' | 'cat' | 'date';

export interface ColumnMeta {
  name: string;
  /** the name people read (axes, legends, tooltips); the store fills it in when the dataset has none */
  title?: string;
  kind: ColKind;
  dtype?: string;
  unit?: string | null;
  labels?: string[];
  min?: number | null;
  max?: number | null;
  missing?: number;
  /** a calculated column: its expression */
  expr?: string;
}

export interface GridInfo {
  nx: number;
  ny: number;
  x0: number;
  y0: number;
  dx: number;
  dy: number;
}

export interface DatasetMeta {
  id: string;
  name: string;
  description: string;
  kind: 'table' | 'grid';
  rows: number;
  grid: GridInfo | null;
  source: string;
  /** an imported file's path */
  path?: string;
  /** the category column whose every label holds a full set of rows (a simulation run): a tile that does not use it shows one label */
  case?: string;
  columns: ColumnMeta[];
}

/**
 * A loaded column. `num` and `date` hold floats with NaN for missing; `cat` holds Int32 codes
 * into `labels` with -1 for missing (converted on load from the wire's u1 / i2 codes).
 */
export interface Column {
  name: string;
  /** the name people read: write this on a plot, never `name` */
  title: string;
  kind: ColKind;
  unit: string | null;
  data: Float32Array | Float64Array | Int32Array;
  labels: string[] | null;
  min: number;
  max: number;
}

/** A calculated column, stored with the dashboard. */
export interface CalcDef {
  dataset: string;
  name: string;
  expr: string;
}
