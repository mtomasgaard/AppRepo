/**
 * Curve helpers shared by the kit's plots and the views that host them: which curves can be
 * plotted, how an axis is labelled, how a value is written, what colour a statistics group has.
 * All read the open project (and the theme), so call them in templates / $derived.
 */
import type { CurveInfo } from '$lib/api/types';
import type { GroupInfo } from '$lib/api/types.stats';
import { chartTheme, codeColor, curveColor, zoneColor } from '$lib/charts/colors';
import { fmt } from '$lib/charts/fmt';
import { project } from '$lib/state/project.svelte';
import { ui } from '$lib/state/ui.svelte';

/** Position columns every sample has; usable as a plot axis and in marking clauses. */
export const DEPTH_AXES: Record<string, { label: string; unit: string }> = {
  TVDSS: { label: 'TVDSS', unit: 'm' },
  MD: { label: 'MD', unit: 'm' },
};

export function continuousCurves(): CurveInfo[] {
  return (project.summary?.curves ?? []).filter((c) => c.kind === 'continuous' && c.nSamples > 0);
}
export function discreteCurves(): CurveInfo[] {
  return (project.summary?.curves ?? []).filter((c) => c.kind === 'discrete' && c.nSamples > 0);
}

/** A curve conventionally shown on a log axis (permeability, resistivity, or display scale 'log'). */
export function isLogCurve(name: string): boolean {
  const c = project.curve(name);
  return !!c && (c.scale === 'log' || c.family === 'perm' || c.family === 'resistivity');
}

export function unitOf(curve: string): string {
  return DEPTH_AXES[curve]?.unit ?? project.curve(curve)?.unit ?? '';
}
/** "PHIT (v/v)" */
export function axisLabel(curve: string): string {
  const u = unitOf(curve);
  return u ? `${curve} (${u})` : curve;
}
/** Value with the curve's unit, adaptive precision. */
export function val(v: number | null | undefined, curve: string): string {
  const u = unitOf(curve);
  if (v == null || !Number.isFinite(v)) return fmt.num(v);
  return u && u !== 'v/v' ? `${fmt.num(v)} ${u}` : fmt.num(v);
}

/** The curve a plot opens on: the first of the given families present, else the first continuous curve. */
export function defaultCurve(families: string[], not?: string): string {
  const cont = continuousCurves().filter((c) => c.family !== 'geometry');
  for (const f of families) {
    const c = cont.find((cc) => cc.family === f && cc.name !== not);
    if (c) return c.name;
  }
  return cont.find((c) => c.name !== not)?.name ?? cont[0]?.name ?? '';
}

/**
 * Colour of a statistics group. Zones keep their project colour, discrete codes their code
 * colour; wells are told apart by position (one colour), the focus well in ink.
 */
export function groupColor(g: Partial<GroupInfo> & { key: string }, groupBy: string, curve: string): string {
  const t = chartTheme();
  if (g.key === 'all') return curveColor(curve);
  if (groupBy === 'zone') return zoneColor(g.zone ?? g.key);
  if (groupBy === 'well') return ui.highlightedWell === (g.well ?? g.key) ? t.highlight : curveColor(curve);
  if (g.code != null) return codeColor(groupBy, g.code);
  return t.other;
}
