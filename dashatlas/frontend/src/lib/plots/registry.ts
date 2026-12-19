/** Every plot type of the library, by id and by group. */
import { COLORMAPS } from '$lib/charts/colors';
import { BASIC } from './basic';
import { UNCERTAINTY } from './uncertainty';
import { PETRO } from './petro';
import { PRODUCTION } from './production';
import { SPATIAL } from './spatial';
import { CUSTOM } from './custom';
import { GROUPS, type OptDef, type PlotDef } from './types';

/** Every plot can take another sequential colour map (palette theme and fixed colours are dashboard-wide). */
export const COLORMAP_OPT: OptDef = {
  key: 'colormap', label: 'Colour map', type: 'select', default: 'auto',
  options: [['auto', 'Plot default'], ...COLORMAPS.map((m) => [m, m[0].toUpperCase() + m.slice(1)] as [string, string])],
};

const withCommon = (p: PlotDef): PlotDef => (p.options?.some((o) => o.key === 'colormap') ? p : { ...p, options: [...(p.options ?? []), COLORMAP_OPT] });

export const PLOT_LIST: PlotDef[] = [...BASIC, ...UNCERTAINTY, ...PETRO, ...PRODUCTION, ...SPATIAL, ...CUSTOM].map(withCommon);

export const PLOTS: Record<string, PlotDef> = Object.fromEntries(PLOT_LIST.map((p) => [p.id, p]));

export function byGroup(): [string, string, PlotDef[]][] {
  return GROUPS.map(([g, name]) => [g, name, PLOT_LIST.filter((p) => p.group === g)] as [string, string, PlotDef[]]).filter(([, , l]) => l.length);
}
