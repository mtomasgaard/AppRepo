/** Every plot type of the library, by id and by group. */
import { COLORMAPS, type ChartTheme, type RefSpec } from '$lib/charts/colors';
import { BASIC } from './basic';
import { UNCERTAINTY } from './uncertainty';
import { PETRO } from './petro';
import { PRODUCTION } from './production';
import { SPATIAL } from './spatial';
import { CUSTOM } from './custom';
import { COMPARE } from './compare';
import { SUBSURFACE } from './subsurface';
import { GROUPS, type OptDef, type PlotDef } from './types';

/** Every plot can take another sequential colour map (palette theme and fixed colours are dashboard-wide). */
export const COLORMAP_OPT: OptDef = {
  key: 'colormap', label: 'Colour map', type: 'select', default: 'auto',
  options: [['auto', 'Plot default'], ...COLORMAPS.map((m) => [m, m[0].toUpperCase() + m.slice(1)] as [string, string])],
};

/** Legend on or off, for every plot. */
export const LEGEND_OPT: OptDef = { key: 'legend', label: 'Legend', type: 'select', default: 'auto', options: [['auto', 'Automatic'], ['off', 'Hidden']] };
/** Axis titles, for plots with x / y axes: empty is the plot's own (the column), `none` hides it. */
export const XTITLE_OPT: OptDef = { key: 'xtitle', label: 'X axis title', type: 'text', default: '' };
export const YTITLE_OPT: OptDef = { key: 'ytitle', label: 'Y axis title', type: 'text', default: '' };
/** Trellis: the plot once per category of a column (small multiples), for every plot but the 3D ones. */
export const TRELLIS_OPT: OptDef = { key: 'trellis', label: 'Trellis by', type: 'column', default: '' };
/** Focus + context: categories (wells, platforms, series) to bring forward, comma separated; the rest go grey. */
export const HIGHLIGHT_OPT: OptDef = { key: 'highlight', label: 'Highlight', type: 'text', default: '' };
/** Reference lines and bands on the axes: [{"y": 0.15, "label": "Cut-off"}, {"y": "mean"}, {"x": ["2030-01-01", "2032-01-01"]}]. */
export const REFS_OPT: OptDef = { key: 'refs', label: 'Reference lines', type: 'json', default: null };
const NO_TRELLIS = new Set(['scene3d', 'scatter3d']);
/** plots without plain x / y axes (no axis-title options) */
const NO_AXES = new Set(['treemap', 'parallel', 'corrmatrix', 'splom', 'ternary', 'map', 'contour', 'scene3d', 'scatter3d', 'rose', 'stereonet', 'logtrack', 'correlation', 'spider', 'tornadomc', 'variogram']);

function withCommon(p: PlotDef): PlotDef {
  const have = new Set((p.options ?? []).map((o) => o.key));
  const cats = p.roles.some((r) => r.kind === 'cat' || r.kind === 'any') || p.id === 'line';
  const add = [
    COLORMAP_OPT, LEGEND_OPT,
    ...(NO_AXES.has(p.id) ? [] : [XTITLE_OPT, YTITLE_OPT, REFS_OPT]),
    ...(cats ? [HIGHLIGHT_OPT] : []),
    ...(NO_TRELLIS.has(p.id) ? [] : [TRELLIS_OPT]),
  ].filter((o) => !have.has(o.key));
  return add.length ? { ...p, options: [...(p.options ?? []), ...add] } : p;
}

/** a tile's look options as the theme carries them (see ChartTheme.look) */
export function lookOf(opts: Record<string, unknown>): ChartTheme['look'] | undefined {
  const t = (v: unknown) => (typeof v === 'string' && v.trim() ? (v.trim().toLowerCase() === 'none' ? '' : v.trim()) : undefined);
  const hl = Array.isArray(opts.highlight) ? opts.highlight.map(String) : typeof opts.highlight === 'string' ? opts.highlight.split(',') : [];
  const highlight = hl.map((x) => x.trim().toLowerCase()).filter(Boolean);
  let refs = opts.refs;
  if (typeof refs === 'string') {
    try {
      refs = JSON.parse(refs);
    } catch {
      refs = null;
    }
  }
  if (refs && !Array.isArray(refs)) refs = [refs];
  const rs = Array.isArray(refs) ? (refs.filter((r) => r && typeof r === 'object' && ('x' in r || 'y' in r)) as RefSpec[]).slice(0, 12) : [];
  const look = {
    legend: opts.legend === 'off' ? false : undefined, xTitle: t(opts.xtitle), yTitle: t(opts.ytitle),
    highlight: highlight.length ? highlight : undefined, refs: rs.length ? rs : undefined,
  };
  return Object.values(look).every((v) => v === undefined) ? undefined : look;
}

export const PLOT_LIST: PlotDef[] = [...BASIC, ...COMPARE, ...UNCERTAINTY, ...PETRO, ...PRODUCTION, ...SPATIAL, ...SUBSURFACE, ...CUSTOM].map(withCommon);

export const PLOTS: Record<string, PlotDef> = Object.fromEntries(PLOT_LIST.map((p) => [p.id, p]));

export function byGroup(): [string, string, PlotDef[]][] {
  return GROUPS.map(([g, name]) => [g, name, PLOT_LIST.filter((p) => p.group === g)] as [string, string, PlotDef[]]).filter(([, , l]) => l.length);
}
