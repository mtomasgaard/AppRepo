/**
 * Statistics view: view-local UI state (module level, so it survives navigating away and back)
 * and small helpers shared by the cards.
 */
import type { SummaryStats } from '$lib/api/types.stats';
import { project } from '$lib/state/project.svelte';
import { filter } from '$lib/state/filter.svelte';
import { fmt } from '$lib/charts/fmt';
import { isLogCurve } from '$lib/plots/curves';

// chart helpers live in the kit (lib/plots) since the plot dock shares these charts
export { axisLabel, continuousCurves, discreteCurves, groupColor, isLogCurve, unitOf, val } from '$lib/plots/curves';
export { barPath, logTicks, logTickText, makeScale, type Scale } from '$lib/plots/scale';

export type AxisPref = 'auto' | 'linear' | 'log';

/** Petrophysical families in the order a geomodeller usually reads them. */
const MAIN_FAMILIES = ['porosity', 'perm', 'sw', 'vsh', 'gr', 'density', 'neutron', 'resistivity', 'sonic'];

class StatsUi {
  /** project generation the defaults below were chosen for */
  gen = $state(-1);
  curve = $state('');
  /** 'none' | 'zone' | 'well' | <discrete curve> */
  groupBy = $state('none');
  weighted = $state(true);
  axis = $state<AxisPref>('auto');

  distMode = $state<'hist' | 'cdf'>('hist');
  distLayout = $state<'multiples' | 'overlay'>('multiples');

  /** raincloud card: full raincloud or the compact box plot */
  rcMode = $state<'raincloud' | 'box'>('raincloud');
  rcRain = $state(true);
  rcPoints = $state(500);
  rcScaling = $state<'height' | 'area'>('height');

  xCurve = $state('');
  yCurve = $state('');
  /** 'none' | 'zone' | <curve> */
  colorBy = $state('zone');
  fit = $state<'none' | 'linear' | 'rma'>('none');
  logX = $state(false);
  logY = $state(false);
  cloud = $state<'points' | 'density'>('points');
  /** how a drag on the crossplot marks points */
  brushTool = $state<'lasso' | 'box'>('lasso');

  corrCurves = $state<string[]>([]);
  coefficient = $state<'pearson' | 'spearman'>('pearson');

  ztCurves = $state<string[]>([]);
  ztZones = $state<string[] | null>(null);
  netOn = $state(false);
  netCuts = $state<{ curve: string; min: number | null; max: number | null }[]>([]);

  /** Choose sensible defaults for the open project (once per project load). */
  ensureDefaults() {
    const s = project.summary;
    if (!s || this.gen === project.generation) return;
    this.gen = project.generation;
    const cont = s.curves.filter((c) => c.kind === 'continuous' && c.nSamples > 0);
    const byFam = (f: string) => cont.find((c) => c.family === f)?.name;
    const main = mainCurves();
    this.curve = byFam('porosity') ?? cont[0]?.name ?? s.curves[0]?.name ?? '';
    this.groupBy = s.zones.length ? 'zone' : 'none';
    this.axis = 'auto';
    this.xCurve = byFam('porosity') ?? cont[0]?.name ?? '';
    this.yCurve = byFam('perm') ?? cont.find((c) => c.name !== this.xCurve)?.name ?? this.xCurve;
    this.logX = isLogCurve(this.xCurve);
    this.logY = isLogCurve(this.yCurve);
    this.colorBy = s.zones.length ? 'zone' : 'none';
    this.fit = 'none';
    this.corrCurves = main.slice(0, 8);
    this.ztCurves = main.slice(0, 3);
    this.ztZones = null;
    this.netOn = false;
    const vsh = byFam('vsh');
    this.netCuts = vsh ? [{ curve: vsh, min: null, max: 0.4 }] : cont[0] ? [{ curve: cont[0].name, min: null, max: null }] : [];
  }
}
export const st = new StatsUi();

/** One continuous curve per main petrophysical family present (project order within a family). */
export function mainCurves(): string[] {
  const s = project.summary;
  if (!s) return [];
  const cont = s.curves.filter((c) => c.kind === 'continuous' && c.nSamples > 0);
  const out: string[] = [];
  for (const f of MAIN_FAMILIES) {
    const c = cont.find((cc) => cc.family === f);
    if (c) out.push(c.name);
  }
  for (const c of cont) if (out.length < 4 && !out.includes(c.name)) out.push(c.name);
  return out;
}

/** Log axis for the primary curve, honouring the view's axis preference. */
export function primaryLog(): boolean {
  const c = project.curve(st.curve);
  if (!c || c.kind !== 'continuous') return false;
  return st.axis === 'auto' ? isLogCurve(st.curve) : st.axis === 'log';
}

export function groupByLabel(g: string): string {
  if (g === 'none') return 'no grouping';
  if (g === 'zone') return 'zone';
  if (g === 'well') return 'well';
  return g;
}

/** Text describing the global filter scope, e.g. "3 zones · 9 wells · VSH ≤ 0.4". */
export function scopeText(): string {
  const s = project.summary;
  if (!s) return '';
  const parts: string[] = [];
  const zones = filter.value.zones;
  parts.push(zones ? fmt.plural(filter.activeZones.length, 'zone') : 'all depths');
  const logged = filter.activeWells.filter((w) => (project.well(w)?.nSamples ?? 0) > 0).length;
  parts.push(fmt.plural(logged, 'logged well'));
  for (const c of filter.cutoffs) {
    if (!c.curve || (c.min == null && c.max == null)) continue;
    if (c.min != null && c.max != null) parts.push(`${fmt.num(c.min)} ≤ ${c.curve} ≤ ${fmt.num(c.max)}`);
    else if (c.min != null) parts.push(`${c.curve} ≥ ${fmt.num(c.min)}`);
    else if (c.max != null) parts.push(`${c.curve} ≤ ${fmt.num(c.max)}`);
  }
  for (const r of filter.selections) parts.push(`${r.mode === 'keep' ? 'only' : 'without'} ${r.label || 'a selection'}`);
  // data-quality rules (filter bar's quality panel); weighting is reported by weightText()
  if (filter.wellTypes) parts.push(`well types: ${filter.wellTypes.join(', ')}`);
  if (filter.maxInclination != null) parts.push(`inclination ≤ ${fmt.num(filter.maxInclination)}°`);
  if (filter.maxTvdUncertainty != null) parts.push(`TVD uncertainty ≤ ${fmt.num(filter.maxTvdUncertainty)} m`);
  const nExcl = filter.qualityRuleCount - (filter.wellTypes ? 1 : 0) - (filter.maxInclination != null ? 1 : 0) - (filter.maxTvdUncertainty != null ? 1 : 0) - (filter.weighting !== 'md' ? 1 : 0);
  if (nExcl > 0) parts.push(fmt.plural(nExcl, 'excluded interval'));
  return parts.join(' · ');
}

/** How the statistics are weighted: the view's on/off switch combined with the filter's weighting. */
export function weightText(weighted: boolean): string {
  if (!weighted || filter.weighting === 'equal') return 'per sample (unweighted)';
  return filter.weighting === 'tvd' ? 'TVD-thickness-weighted' : 'MD-thickness-weighted';
}

/** Statistics are only meaningful with a few samples: n < this is flagged in the UI. */
export const MIN_N = 3;

export function hasSpread(s: SummaryStats | undefined): boolean {
  return !!s && s.n >= MIN_N && s.p10 != null && s.p90 != null;
}
