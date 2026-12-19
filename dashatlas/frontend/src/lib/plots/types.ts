/**
 * A plot type = data roles + options + a `build` that turns bound columns into a drawable model.
 *
 *   build(ctx) -> { draw(g, w, h, view), hit(x, y), pick(selection) }
 *
 * `PlotView.svelte` hosts any plot: canvas sizing, theme, hover tooltip, rectangle / lasso
 * marking, pan-zoom (maps) and orbit (3D). A plot never fetches data: the host loads the
 * bound columns and hands over the filtered rows and the marking.
 */
import type { ChartTheme } from '$lib/charts/colors';
import type { Column } from '$lib/data/types';
import type { GlyphName } from './glyphs';

export type RoleKind = 'num' | 'cat' | 'date' | 'numdate' | 'any';

export interface RoleDef {
  key: string;
  label: string;
  kind: RoleKind;
  required?: boolean;
  /** several columns (y series, parallel axes, log tracks) */
  multi?: boolean;
}

export interface OptDef {
  key: string;
  label: string;
  /** column: a category column of the tile's dataset (trellis) */
  type: 'bool' | 'number' | 'select' | 'text' | 'json' | 'column';
  default: unknown;
  options?: [string, string][];
  min?: number;
  max?: number;
  step?: number;
}

export type Group = 'basic' | 'uncertainty' | 'petro' | 'production' | 'spatial';

export const GROUPS: [Group, string][] = [
  ['basic', 'Basic & statistical'],
  ['uncertainty', 'Uncertainty'],
  ['petro', 'Petrophysics & geology'],
  ['production', 'Production & reservoir'],
  ['spatial', 'Maps & 3D'],
];

export type Binding = Record<string, string | string[]>;

export interface Sample {
  dataset: string;
  bind: Binding;
  opts?: Record<string, unknown>;
  dataset2?: string;
  bind2?: Binding;
}

/** One dataset as a plot sees it. */
export interface Side {
  ds: string;
  /** rows passing the filters (and the marking, when the widget is limited to it) */
  rows: Int32Array;
  /** per-row marking of this dataset (null: nothing marked) */
  marked: Uint8Array | null;
  col(role: string): Column | undefined;
  cols(role: string): Column[];
}

export interface PlotCtx extends Side {
  opt<T = unknown>(key: string): T;
  second: Side | null;
  theme: ChartTheme;
}

export interface View {
  zoom: number;
  px: number;
  py: number;
  yaw: number;
  pitch: number;
}

export type Selection = { kind: 'rect'; x0: number; y0: number; x1: number; y1: number } | { kind: 'poly'; pts: [number, number][] };

export interface Hit {
  x: number;
  y: number;
  title?: string;
  lines: [string, string][];
  color?: string;
  /** rows a click marks (primary dataset) */
  rows?: ArrayLike<number>;
}

export interface Model {
  draw(g: CanvasRenderingContext2D, w: number, h: number, view: View): void;
  hit?(x: number, y: number): Hit | null;
  pick?(sel: Selection): ArrayLike<number> | null;
  /** nothing to draw: say why */
  empty?: string;
  /** a short reading of the panel (trellis prints it after the panel title, e.g. a Chan verdict) */
  badge?: string;
}

export interface PlotDef {
  id: string;
  name: string;
  group: Group;
  glyph: GlyphName;
  blurb: string;
  roles: RoleDef[];
  /** a second dataset (tops for a log plot, a surface under a map) */
  second?: { label: string; roles: RoleDef[]; grid?: boolean };
  options?: OptDef[];
  interaction?: 'xy' | 'map' | 'orbit' | 'none';
  sample: Sample;
  build(ctx: PlotCtx): Model;
}
