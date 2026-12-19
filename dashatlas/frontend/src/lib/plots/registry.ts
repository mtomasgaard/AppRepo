/** Every plot type of the library, by id and by group. */
import { BASIC } from './basic';
import { GROUPS, type PlotDef } from './types';

export const PLOT_LIST: PlotDef[] = [...BASIC];

export const PLOTS: Record<string, PlotDef> = Object.fromEntries(PLOT_LIST.map((p) => [p.id, p]));

export function byGroup(): [string, string, PlotDef[]][] {
  return GROUPS.map(([g, name]) => [g, name, PLOT_LIST.filter((p) => p.group === g)] as [string, string, PlotDef[]]).filter(([, , l]) => l.length);
}
