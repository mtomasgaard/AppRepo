/**
 * Statistics view: view-local UI state (module level, so it survives navigating away and back)
 * and small helpers shared by the cards.
 */
import type { CurveInfo } from '$lib/api/types';
import type { GroupInfo, SummaryStats } from '$lib/api/types.stats';
import { project } from '$lib/state/project.svelte';
import { filter } from '$lib/state/filter.svelte';
import { ui } from '$lib/state/ui.svelte';
import { chartTheme, codeColor, curveColor, zoneColor } from '$lib/charts/colors';
import { fmt, tickFormat } from '$lib/charts/fmt';
import { scaleLinear, scaleLog } from 'd3-scale';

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

/** Log axis for the primary curve, honouring the view's axis preference. */
export function primaryLog(): boolean {
  const c = project.curve(st.curve);
  if (!c || c.kind !== 'continuous') return false;
  return st.axis === 'auto' ? isLogCurve(st.curve) : st.axis === 'log';
}

export function unitOf(curve: string): string {
  const u = project.curve(curve)?.unit ?? '';
  return u;
}
/** "PHIT (v/v)" */
export function axisLabel(curve: string): string {
  const u = unitOf(curve);
  return u ? `${curve} (${u})` : curve;
}

export function groupByLabel(g: string): string {
  if (g === 'none') return 'no grouping';
  if (g === 'zone') return 'zone';
  if (g === 'well') return 'well';
  return g;
}

/**
 * Colour of a statistics group. Zones keep their project colour, discrete codes their code
 * colour; wells are told apart by position (one colour), the highlighted well in ink.
 */
export function groupColor(g: Partial<GroupInfo> & { key: string }, groupBy: string, curve: string): string {
  const t = chartTheme();
  if (g.key === 'all') return curveColor(curve);
  if (groupBy === 'zone') return zoneColor(g.zone ?? g.key);
  if (groupBy === 'well') return ui.highlightedWell === (g.well ?? g.key) ? t.highlight : curveColor(curve);
  if (g.code != null) return codeColor(groupBy, g.code);
  return t.other;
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

/** Value with the curve's unit, adaptive precision. */
export function val(v: number | null | undefined, curve: string): string {
  const u = unitOf(curve);
  if (v == null || !Number.isFinite(v)) return fmt.num(v);
  return u && u !== 'v/v' ? `${fmt.num(v)} ${u}` : fmt.num(v);
}

/** Path of a bar with a 4px rounded data-end, square at the baseline. dir: 'up' | 'right'. */
export function barPath(x: number, y: number, w: number, h: number, dir: 'up' | 'right', r = 4): string {
  if (w <= 0 || h <= 0) return '';
  if (dir === 'up') {
    const rr = Math.min(r, w / 2, h);
    return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
  }
  const rr = Math.min(r, h / 2, w);
  return `M${x},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h - rr}Q${x + w},${y + h} ${x + w - rr},${y + h}H${x}Z`;
}

/** Statistics are only meaningful with a few samples: n < this is flagged in the UI. */
export const MIN_N = 3;

export function hasSpread(s: SummaryStats | undefined): boolean {
  return !!s && s.n >= MIN_N && s.p10 != null && s.p90 != null;
}

/** Nice log-axis ticks: powers of ten (plus 2 and 5 when the span is short). */
export function logTicks(lo: number, hi: number): number[] {
  if (!(lo > 0) || !(hi > lo)) return [];
  const a = Math.floor(Math.log10(lo));
  const b = Math.ceil(Math.log10(hi));
  const mult = b - a <= 2 ? [1, 2, 5] : [1];
  const out: number[] = [];
  const step = b - a > 8 ? 2 : 1;
  for (let e = a; e <= b; e += step) for (const m of mult) {
    const v = m * 10 ** e;
    if (v >= lo * 0.999 && v <= hi * 1.001) out.push(v);
  }
  return out;
}

export interface Scale {
  (v: number): number;
  ticks: number[];
  format: (v: number) => string;
  domain: [number, number];
  range: [number, number];
  log: boolean;
  invert: (px: number) => number;
}

/** A linear or log10 scale with nice ticks and a matching tick formatter. */
export function makeScale(domain: [number, number], range: [number, number], log: boolean, nTicks = 5): Scale {
  let [d0, d1] = domain;
  if (log) {
    if (!(d0 > 0)) d0 = d1 > 0 ? d1 / 1000 : 1e-3;
    if (!(d1 > d0)) d1 = d0 * 10;
    const s = scaleLog().domain([d0, d1]).range(range);
    let ticks = logTicks(d0, d1);
    if (ticks.length < 2) ticks = s.ticks(3);
    const f = Object.assign((v: number) => (v > 0 ? s(v) : NaN), {
      ticks,
      format: logTickText,
      domain: [d0, d1] as [number, number],
      range,
      log: true,
      invert: (px: number) => s.invert(px),
    });
    return f;
  }
  if (!(d1 > d0)) {
    const pad = Math.abs(d0) * 0.05 || 0.5;
    d0 -= pad;
    d1 += pad;
  }
  const s = scaleLinear().domain([d0, d1]).range(range);
  const ticks = s.ticks(nTicks);
  const tf = tickFormat(Math.max(Math.abs(d0), Math.abs(d1)));
  return Object.assign((v: number) => s(v), {
    ticks,
    format: tf,
    domain: [d0, d1] as [number, number],
    range,
    log: false,
    invert: (px: number) => s.invert(px),
  });
}

/** Compact tick text for log axes: 0.001, 0.01 ... 1,000, 10K. */
export function logTickText(v: number): string {
  if (v >= 10_000) return fmt.compact(v);
  if (v >= 1) return fmt.int(v);
  return String(+v.toPrecision(1));
}
