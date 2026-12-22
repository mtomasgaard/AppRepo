/**
 * Custom plot: drawn from a small declarative spec (a grammar of graphics), for what neither an
 * app's visual nor a library plot shows. The agent writes the spec; the plot keeps the library's
 * look (frame, ramps, fixed category colours, marking).
 *
 *   { "mark": "bar", "x": {"field": "zone"}, "y": {"field": "PHIE", "agg": "mean"}, "color": {"field": "zone"} }
 *   { "layers": [ {"mark": "point", "x": {"field": "PHIE"}, "y": {"field": "PERM", "scale": "log"}, "color": {"field": "facies"}},
 *                 {"mark": "line",  "x": {"field": "PHIE", "bin": 12}, "y": {"field": "PERM", "agg": "median"}} ],
 *     "rules": [{"x": 0.08, "label": "Cut-off"}] }
 *
 * Marks: point, line, area, bar, rect (heat map cells), text, rule. Encodings: x, y, color, size,
 * text, series; each {field, agg, bin, scale, title, sort} or a constant {value}. A layer inherits
 * the top-level encodings. Grouping happens when any encoding aggregates or bins: rows group by the
 * plain (non-aggregated) fields. The fields used are bound to the widget's `fields` role so the
 * engine loads them; `specFields` lists them.
 */
import { midTitle } from '$lib/data/names';
import { chartTheme, fixedCss } from '$lib/charts/colors';
import { aggregate, AGGS, isNum, values, type Agg } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import {
  bar, Boxes, dot, fdate, fmonth, fnum, FONT, frame, haloText, labelColor, lutColor, markerFor, message, need, Points,
  padRange, polyline, roundRect, seqMap, validRows, withAlpha, type AxisSpec, type Frame, type Gradient, type LegendItem,
} from './kit';
import type { Hit, Model, PlotCtx, PlotDef } from './types';

export const MARKS = ['point', 'line', 'area', 'bar', 'rect', 'text', 'rule'] as const;
export type Mark = (typeof MARKS)[number];
export const CHANNELS = ['x', 'y', 'color', 'size', 'text', 'series'] as const;
type Channel = (typeof CHANNELS)[number];

export interface Enc {
  field?: string;
  value?: string | number;
  agg?: Agg;
  /** true (20 bins), a bin count, or { step } (bins of that width, edges on its multiples) / { count } */
  bin?: number | boolean | { step?: number; count?: number; anchor?: number };
  scale?: 'linear' | 'log';
  title?: string;
  sort?: 'asc' | 'desc';
  zero?: boolean;
}
export interface Layer extends Partial<Record<Channel, Enc>> {
  mark: Mark;
  opacity?: number;
  stack?: boolean;
}
export interface Spec extends Partial<Record<Channel, Enc>> {
  mark?: Mark;
  layers?: Partial<Layer>[];
  rules?: { x?: number; y?: number; label?: string }[];
  legend?: boolean;
  opacity?: number;
  stack?: boolean;
}

/** the spec of a widget option: an object, or JSON text typed in the properties panel */
export function parseSpec(v: unknown): Spec | null {
  if (v && typeof v === 'object') return v as Spec;
  if (typeof v === 'string' && v.trim()) {
    try {
      const o = JSON.parse(v);
      return o && typeof o === 'object' ? (o as Spec) : null;
    } catch {
      return null;
    }
  }
  return null;
}

export function layersOf(spec: Spec): Layer[] {
  const base: Partial<Layer> = {};
  for (const ch of CHANNELS) if (spec[ch]) base[ch] = spec[ch];
  if (spec.opacity != null) base.opacity = spec.opacity;
  if (spec.stack != null) base.stack = spec.stack;
  const ls = spec.layers?.length ? spec.layers : [{ mark: spec.mark }];
  return ls.map((l) => ({ ...base, ...l, mark: (l.mark ?? spec.mark ?? 'point') as Mark }));
}

/** column names a spec reads (bind them to the `fields` role) */
export function specFields(spec: Spec | null): string[] {
  if (!spec) return [];
  const out = new Set<string>();
  for (const l of layersOf(spec)) for (const ch of CHANNELS) if (l[ch]?.field) out.add(l[ch]!.field!);
  return [...out];
}

// ------------------------------------------------------------------ build
type AxisKind = 'band' | 'num' | 'time';
interface Item {
  x: number;
  y: number;
  /** bin ends (bars, cells) */
  x1?: number;
  y1?: number;
  c: number | string | null;
  s: number;
  t: string;
  key: number;
  rows: number[];
}
interface Prepared {
  layer: Layer;
  items: Item[];
  cols: Partial<Record<Channel, Column>>;
  xBins: number[] | null;
  yBins: number[] | null;
}

const AGG_NAME = Object.fromEntries(AGGS);
/** point ids: layer * ID + item */
const ID = 1_000_000;

/** bin edges: n equal bins over the data, or bins of width `step` with edges at anchor + k * step (the last bin is closed) */
function edges(c: Column, rows: ArrayLike<number>, b: { count: number; step: number; anchor: number }): number[] {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < rows.length; i++) {
    const v = c.data[rows[i]];
    if (isNum(v)) {
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  if (!isNum(lo)) [lo, hi] = [0, 1];
  const out: number[] = [];
  if (b.step > 0) {
    const a = b.anchor + Math.floor((lo - b.anchor) / b.step + 1e-9) * b.step;
    const n = Math.min(500, Math.max(1, Math.ceil((hi - a) / b.step - 1e-9)));
    for (let i = 0; i <= n; i++) out.push(+(a + i * b.step).toPrecision(12));
    return out;
  }
  if (!(hi > lo)) hi = lo + 1;
  for (let i = 0; i <= b.count; i++) out.push(lo + ((hi - lo) * i) / b.count);
  return out;
}
const binOf = (e: number[], v: number) => Math.max(0, Math.min(e.length - 2, Math.floor(((v - e[0]) / (e[e.length - 1] - e[0])) * (e.length - 1))));
/** a bin setting as { count, step } (null: not binned) */
function binSpec(b: Enc['bin']): { count: number; step: number; anchor: number } | null {
  if (b === true) return { count: 20, step: 0, anchor: 0 };
  if (typeof b === 'number') return { count: Math.max(2, Math.min(200, Math.round(b))), step: 0, anchor: 0 };
  if (b && typeof b === 'object') {
    if (typeof b.step === 'number' && b.step > 0) return { count: 0, step: b.step, anchor: typeof b.anchor === 'number' ? b.anchor : 0 };
    if (typeof b.count === 'number' && b.count > 0) return { count: Math.max(2, Math.min(200, Math.round(b.count))), step: 0, anchor: 0 };
  }
  return null;
}

function prepare(ctx: PlotCtx, layer: Layer, byName: Map<string, Column>): Prepared | string {
  const cols: Partial<Record<Channel, Column>> = {};
  for (const ch of CHANNELS) {
    const f = layer[ch]?.field;
    if (!f) continue;
    const c = byName.get(f);
    if (!c) return `No column "${f}"`;
    cols[ch] = c;
  }
  const rows = validRows(ctx.rows, ...Object.values(cols));
  const xb = cols.x && cols.x.kind !== 'cat' ? binSpec(layer.x?.bin) : null;
  const yb = cols.y && cols.y.kind !== 'cat' ? binSpec(layer.y?.bin) : null;
  const xBins = xb ? edges(cols.x!, rows, xb) : null;
  const yBins = yb ? edges(cols.y!, rows, yb) : null;
  const aggOf = (ch: Channel) => layer[ch]?.agg;
  const grouped = !!(xBins || yBins || CHANNELS.some((ch) => aggOf(ch)));
  // a binned axis with nothing on the other: count
  if ((xBins && !layer.y?.field && !aggOf('y')) || (yBins && !layer.x?.field && !aggOf('x'))) {
    if (xBins) layer = { ...layer, y: { ...(layer.y ?? {}), agg: 'count' } };
    else layer = { ...layer, x: { ...(layer.x ?? {}), agg: 'count' } };
  }
  const posOf = (ch: 'x' | 'y', r: number) => {
    const c = cols[ch];
    if (!c) return 0;
    const bins = ch === 'x' ? xBins : yBins;
    return bins ? binOf(bins, c.data[r]) : c.data[r];
  };
  const items: Item[] = [];
  const keyCols = (['x', 'y', 'color', 'series', 'text', 'size'] as Channel[]).filter((ch) => cols[ch] && !layer[ch]?.agg);
  const make = (rs: number[]): Item => {
    const r0 = rs[0];
    const val = (ch: Channel): number => {
      const e = layer[ch];
      const c = cols[ch];
      if (e?.agg) return e.agg === 'count' ? rs.length : c ? aggregate(values(c, rs), e.agg) : Number.NaN;
      if (ch === 'x' || ch === 'y') return posOf(ch, r0);
      return c ? c.data[r0] : Number.NaN;
    };
    const it: Item = {
      x: val('x'), y: val('y'), c: null, s: Number.NaN, t: '', key: 0, rows: rs,
    };
    if (xBins && !layer.x?.agg) [it.x, it.x1] = [xBins[it.x], xBins[it.x + 1]];
    if (yBins && !layer.y?.agg) [it.y, it.y1] = [yBins[it.y], yBins[it.y + 1]];
    if (cols.color || layer.color?.agg) it.c = cols.color?.kind === 'cat' && !layer.color?.agg ? cols.color.data[r0] : val('color');
    if (cols.size || layer.size?.agg) it.s = val('size');
    const tc = cols.text;
    if (layer.text?.agg) it.t = fnum(val('text')); // {agg: count} needs no field
    else if (tc) it.t = tc.kind === 'cat' ? (tc.labels![tc.data[r0]] ?? '') : tc.kind === 'date' ? fdate(tc.data[r0]) : fnum(tc.data[r0]);
    else if (layer.text?.value !== undefined) it.t = String(layer.text.value);
    const sc = cols.series ?? (cols.color?.kind === 'cat' && !layer.color?.agg ? cols.color : undefined);
    it.key = sc ? sc.data[r0] : 0;
    return it;
  };
  if (grouped) {
    const groups = new Map<string, number[]>();
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const k = keyCols.map((ch) => (ch === 'x' || ch === 'y' ? posOf(ch, r) : cols[ch]!.data[r])).join('|');
      let g = groups.get(k);
      if (!g) groups.set(k, (g = []));
      g.push(r);
    }
    for (const rs of groups.values()) items.push(make(rs));
  } else {
    for (let i = 0; i < rows.length; i++) items.push(make([rows[i]]));
  }
  return { layer, items: items.filter((it) => isNum(it.x) || !cols.x) as Item[], cols, xBins, yBins };
}

function axisKind(ps: Prepared[], ch: 'x' | 'y'): AxisKind {
  for (const p of ps) {
    const c = p.cols[ch];
    if (c && !p.layer[ch]?.agg && !(ch === 'x' ? p.xBins : p.yBins)) return c.kind === 'cat' ? 'band' : c.kind === 'date' ? 'time' : 'num';
    if (c && c.kind === 'date' && !p.layer[ch]?.agg) return 'time';
  }
  return 'num';
}

export function buildCustom(ctx: PlotCtx): Model {
  const spec = parseSpec(ctx.opt('spec'));
  if (!spec) return need('Write a spec (Options)');
  const byName = new Map(ctx.cols('fields').map((c) => [c.name, c]));
  const th = ctx.theme;
  const layers = layersOf(spec);
  const bad = layers.find((l) => !(MARKS as readonly string[]).includes(l.mark));
  if (bad) return need(`Unknown mark "${bad.mark}"`);
  const ps: Prepared[] = [];
  for (const l of layers) {
    const p = prepare(ctx, l, byName);
    if (typeof p === 'string') return need(p);
    ps.push(p);
  }
  const xk = axisKind(ps, 'x'), yk = axisKind(ps, 'y');
  const enc = (ch: 'x' | 'y') => ({ ...(spec[ch] ?? {}), ...(ps.find((p) => p.layer[ch])?.layer[ch] ?? {}) }) as Enc;
  const ex = enc('x'), ey = enc('y');

  // band axes: category labels in column order, or sorted by the first layer's other value
  const bands = (ch: 'x' | 'y'): { names: string[]; pos: Map<number, number> } => {
    const other = ch === 'x' ? 'y' : 'x';
    const c = ps.find((p) => p.cols[ch]?.kind === 'cat')?.cols[ch];
    if (!c) return { names: [], pos: new Map() };
    const seen = new Map<number, number>();
    for (const p of ps) if (p.cols[ch] === c) for (const it of p.items) if (!seen.has(it[ch])) seen.set(it[ch], it[other]);
    let codes = [...seen.keys()].sort((a, b) => a - b);
    const dir = (ch === 'x' ? ex : ey).sort;
    if (dir) codes = codes.sort((a, b) => (dir === 'asc' ? 1 : -1) * ((seen.get(a) ?? 0) - (seen.get(b) ?? 0)));
    return { names: codes.map((k) => c.labels![k] ?? '?'), pos: new Map(codes.map((k, i) => [k, i])) };
  };
  const bx = xk === 'band' ? bands('x') : null;
  const by = yk === 'band' ? bands('y') : null;
  const px = (it: Item) => (bx ? (bx.pos.get(it.x) ?? -1) : it.x);
  const py = (it: Item) => (by ? (by.pos.get(it.y) ?? -1) : it.y);

  // the axis a bar / area measures along (the other one holds its categories or bins)
  function valueAxis(p: Prepared): 'x' | 'y' {
    return p.layer.mark === 'bar' && ((yk === 'band' && xk !== 'band') || (!!p.yBins && !p.xBins)) ? 'x' : 'y';
  }
  // stacking (bar / area with stack: true): running totals per band / x
  for (const p of ps) {
    if (!p.layer.stack || !['bar', 'area'].includes(p.layer.mark)) continue;
    const horiz = valueAxis(p) === 'x';
    const acc = new Map<number, [number, number]>();
    for (const it of [...p.items].sort((a, b) => a.key - b.key)) {
      const at = horiz ? py(it) : px(it);
      const v = horiz ? it.x : it.y;
      const [pos, neg] = acc.get(at) ?? [0, 0];
      const base = v >= 0 ? pos : neg;
      (it as Item & { base?: number }).base = base;
      if (horiz) it.x = base + v;
      else it.y = base + v;
      acc.set(at, v >= 0 ? [base + v, neg] : [pos, base + v]);
    }
  }

  // numeric domains
  const dom = (ch: 'x' | 'y'): [number, number] => {
    let lo = Infinity, hi = -Infinity;
    const take = (v: number | undefined) => {
      if (v !== undefined && isNum(v)) {
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    };
    for (const p of ps) for (const it of p.items) {
      take(it[ch]);
      take(ch === 'x' ? it.x1 : it.y1);
      const b = (it as Item & { base?: number }).base;
      if (b !== undefined && valueAxis(p) === ch) take(b);
    }
    for (const r of spec.rules ?? []) take(r[ch]);
    const e = ch === 'x' ? ex : ey;
    const filled = ps.some((p) => (p.layer.mark === 'bar' || p.layer.mark === 'area') && ((ch === 'y' && xk === 'band') || (ch === 'x' && yk === 'band') || (ch === 'y' && p.xBins) || (ch === 'x' && p.yBins) || (ch === 'y' && p.layer.mark === 'area')));
    if (e.scale !== 'log' && (e.zero ?? filled)) {
      lo = Math.min(lo, 0);
      hi = Math.max(hi, 0);
    }
    if (!isFinite(lo)) return [0, 1];
    if (e.scale === 'log') lo = Math.max(lo, hi * 1e-6, 1e-12);
    return [lo, hi];
  };
  const titleOf = (ch: 'x' | 'y', e: Enc) => {
    if (e.title !== undefined) return e.title;
    const p = ps.find((q) => q.layer[ch]?.field || q.layer[ch]?.agg);
    const l = p?.layer[ch];
    if (!l) return '';
    const c = p!.cols[ch];
    const t = c ? (l.agg ? midTitle(c) : c.title) : '';
    const name = c?.unit ? `${t} (${c.unit})` : t;
    return l.agg ? (l.agg === 'count' ? 'Count' : `${AGG_NAME[l.agg] ?? l.agg} of ${name}`) : name;
  };
  const axis = (ch: 'x' | 'y', k: AxisKind, b: typeof bx): AxisSpec => {
    const e = ch === 'x' ? ex : ey;
    if (k === 'band') return { domain: [0, 0], bands: b!.names, label: titleOf(ch, e), reverse: ch === 'y' };
    const [lo, hi] = dom(ch);
    const binned = ps.find((p) => (ch === 'x' ? p.xBins : p.yBins) && (p.layer.mark === 'bar' || p.layer.mark === 'rect'));
    const pad = e.scale === 'log' || binned ? 1 : 0;
    // bins of a set width: ticks on their edges (while they stay readable)
    const be = binned && binSpec(binned.layer[ch]?.bin)?.step ? (ch === 'x' ? binned.xBins : binned.yBins) : null;
    return {
      type: k === 'time' ? 'time' : e.scale === 'log' ? 'log' : 'linear',
      domain: pad ? [lo, hi] : padRange(lo, hi, 0.04),
      label: titleOf(ch, e),
      fmt: k === 'time' ? fmonth : undefined,
      ...(be && be.length <= 16 && k !== 'time' && e.scale !== 'log' ? { at: be } : {}),
    };
  };

  // colour: categories in fixed slot order; numbers on the sequential ramp; constants by hue name
  const base = chartTheme().cat;
  const catCols = new Map<string, { col: Column; slot: Map<number, number> }>();
  for (const p of ps) {
    const c = p.cols.color;
    if (!c || c.kind !== 'cat' || p.layer.color?.agg || catCols.has(c.name)) continue;
    const present = new Set<number>();
    for (const it of p.items) if (typeof it.c === 'number' && it.c >= 0) present.add(it.c);
    const codes = c.labels!.length <= 8 ? c.labels!.map((_, i) => i) : [...present].sort((a, b) => a - b);
    catCols.set(c.name, { col: c, slot: new Map(codes.map((k, i) => [k, i < 8 ? i : -1])) });
  }
  const numRange = new Map<Prepared, [number, number]>();
  for (const p of ps) {
    if (!(p.cols.color && (p.cols.color.kind !== 'cat' || p.layer.color?.agg)) && !(p.layer.color?.agg === 'count')) continue;
    let lo = Infinity, hi = -Infinity;
    for (const it of p.items) if (typeof it.c === 'number' && isNum(it.c)) (lo = Math.min(lo, it.c)), (hi = Math.max(hi, it.c));
    numRange.set(p, [lo, hi]);
  }
  const map = seqMap(ctx, 'blues');
  const colorOf = (p: Prepared, it: Item): string => {
    const e = p.layer.color;
    if (!e) return th.cat[0];
    if (e.value !== undefined) return fixedCss(th, base, String(e.value));
    const c = p.cols.color;
    if (c && c.kind === 'cat' && !e.agg) {
      const k = it.c as number;
      const slot = catCols.get(c.name)?.slot.get(k) ?? -1;
      return labelColor(th, c.name, c.labels![k] ?? '', slot, c.labels!);
    }
    const r = numRange.get(p);
    if (!r || !isNum(it.c as number)) return th.other;
    const t = (Number(it.c) - r[0]) / (r[1] - r[0] || 1);
    return lutColor(map, 0.12 + 0.88 * t);
  };
  const legend: LegendItem[] = [];
  let gradient: Gradient | null = null;
  if (spec.legend !== false) {
    for (const { col, slot } of catCols.values()) {
      let other = false;
      for (const [k, s] of slot) {
        if (s < 0) other = true;
        else legend.push({ label: col.labels![k], color: labelColor(th, col.name, col.labels![k], s, col.labels!), kind: ps.some((p) => p.layer.mark === 'line' && p.cols.color === col) ? 'line' : 'dot' });
      }
      if (other) legend.push({ label: 'Other', color: th.other });
    }
    const [p, r] = [...numRange.entries()][0] ?? [];
    if (p && r && isFinite(r[0])) {
      const e = p.layer.color!;
      gradient = { title: e.title ?? (e.agg === 'count' ? 'Count' : `${e.agg ? `${AGG_NAME[e.agg]} of ` : ''}${p.cols.color ? (e.agg ? midTitle(p.cols.color) : p.cols.color.title) : ''}`), lo: r[0], hi: r[1], map };
    }
  }
  if (legend.length > 9) legend.splice(9);
  if (legend.length === 1) legend.length = 0; // one series: no legend

  const sizeOf = (p: Prepared, it: Item, r: number) => {
    const e = p.layer.size;
    if (!e) return r;
    if (e.value !== undefined) return Math.max(1, Math.min(20, Number(e.value)));
    let hi = 0;
    for (const q of p.items) if (isNum(q.s)) hi = Math.max(hi, Math.abs(q.s));
    return isNum(it.s) && hi > 0 ? 2.5 + 10 * Math.sqrt(Math.abs(it.s) / hi) : r;
  };

  const points = new Points(200000);
  const boxes = new Boxes();
  const hitOf = (p: Prepared, it: Item, x: number, y: number, color: string): Hit => {
    const lines: [string, string][] = [];
    const fmt = (ch: Channel, v: number) => {
      const c = p.cols[ch];
      const e = p.layer[ch];
      if (e?.agg) return fnum(v);
      if (c?.kind === 'cat') return c.labels![v] ?? '';
      if (c?.kind === 'date') return fdate(v);
      return fnum(v);
    };
    for (const ch of ['x', 'y', 'color', 'size'] as Channel[]) {
      const e = p.layer[ch];
      if (!e || (!e.field && !e.agg)) continue;
      const v = ch === 'x' ? it.x : ch === 'y' ? it.y : ch === 'color' ? Number(it.c) : it.s;
      const name = e.agg === 'count' ? 'Count' : `${e.agg ? `${AGG_NAME[e.agg]} ` : ''}${p.cols[ch] ? (e.agg ? midTitle(p.cols[ch]!) : p.cols[ch]!.title) : ''}`;
      const bins = ch === 'x' ? it.x1 : ch === 'y' ? it.y1 : undefined;
      lines.push([name, bins !== undefined ? `${fnum(v)} – ${fnum(bins)}` : fmt(ch, v)]);
    }
    if (it.rows.length > 1) lines.push(['Rows', String(it.rows.length)]);
    return { x, y, title: it.t || undefined, lines, color, rows: it.rows };
  };

  return {
    draw(g, w, h) {
      points.reset();
      boxes.reset();
      if (!ps.some((p) => p.items.length)) return message(g, w, h, th, 'No rows');
      const f: Frame = frame(g, w, h, th, { x: axis('x', xk, bx), y: axis('y', yk, by), legend, gradient, grid: xk === 'band' ? 'y' : yk === 'band' ? 'x' : undefined });
      const X = (it: Item) => f.sx(px(it));
      const Y = (it: Item) => f.sy(py(it));
      // points and labels sit at the middle of a bin
      const CX = (it: Item) => (it.x1 !== undefined ? f.sx((it.x + it.x1) / 2) : X(it));
      const CY = (it: Item) => (it.y1 !== undefined ? f.sy((it.y + it.y1) / 2) : Y(it));
      const bandW = (ch: 'x' | 'y') => Math.abs(ch === 'x' ? f.sx(1) - f.sx(0) : f.sy(1) - f.sy(0));
      g.save();
      g.beginPath();
      g.rect(f.left, f.top - 1, f.w + 1, f.h + 2);
      g.clip();
      const dim = (css: string, it: Item) => (ctx.marked ? (it.rows.some((r) => ctx.marked![r]) ? th.mark : withAlpha(css, 0.35)) : css);
      ps.forEach((p, li) => {
        const L = p.layer;
        const n = p.items.length;
        const id = (ii: number) => li * ID + ii;
        const alpha = L.opacity ?? 1;
        g.globalAlpha = alpha;
        if (L.mark === 'point') {
          const m = markerFor(n);
          g.globalAlpha = alpha * m.alpha;
          for (const it of p.items) {
            const x = CX(it), y = CY(it);
            if (!isFinite(x) || !isFinite(y)) continue;
            dot(g, x, y, sizeOf(p, it, m.r), dim(colorOf(p, it), it), m.ring ? th.surface : undefined, m.ring);
          }
          p.items.forEach((it, ii) => points.push(CX(it), CY(it), id(ii)));
        } else if (L.mark === 'line' || L.mark === 'area') {
          const groups = new Map<number, Item[]>();
          for (const it of p.items) {
            let gi = groups.get(it.key);
            if (!gi) groups.set(it.key, (gi = []));
            gi.push(it);
          }
          for (const gi of groups.values()) {
            gi.sort((a, b) => px(a) - px(b));
            const xs = gi.map((it) => (it.x1 !== undefined ? f.sx((it.x + it.x1) / 2) : X(it)));
            const ys = gi.map(Y);
            const color = colorOf(p, gi[0]);
            if (L.mark === 'area') {
              const y0 = Math.min(f.top + f.h, Math.max(f.top, f.sy(Math.max(f.sy.domain[0], 0))));
              g.beginPath();
              g.moveTo(xs[0], y0);
              xs.forEach((x, i) => g.lineTo(x, ys[i]));
              g.lineTo(xs[xs.length - 1], y0);
              g.closePath();
              g.fillStyle = withAlpha(color, 0.22);
              g.fill();
            }
            polyline(g, xs, ys, ctx.marked ? withAlpha(color, 0.5) : color, 2);
            gi.forEach((it, i) => points.push(xs[i], ys[i], id(p.items.indexOf(it))));
          }
        } else if (L.mark === 'bar') {
          const horiz = valueAxis(p) === 'x';
          const keys = [...new Set(p.items.map((it) => it.key))].sort((a, b) => a - b);
          const dodge = !L.stack && keys.length > 1 && (horiz ? by : bx) !== null;
          for (const it of p.items) {
            const color = dim(colorOf(p, it), it);
            const b0 = (it as Item & { base?: number }).base ?? 0;
            if (horiz) {
              let y0: number, hh: number;
              if (it.y1 !== undefined) [y0, hh] = [f.sy(it.y1) + 1, Math.abs(f.sy(it.y) - f.sy(it.y1)) - 2];
              else {
                const bw = bandW('y') * 0.72;
                const sub = dodge ? (bw - 2 * (keys.length - 1)) / keys.length : bw;
                y0 = Y(it) - bw / 2 + (dodge ? keys.indexOf(it.key) * (sub + 2) : 0);
                hh = sub;
              }
              const a = f.sx(Math.max(f.sx.domain[0], b0)), b = f.sx(it.x);
              bar(g, a, y0, hh, b, color, true);
              boxes.add(Math.min(a, b), y0, Math.abs(b - a), hh, it.rows, () => hitOf(p, it, b, y0 + hh / 2, color));
            } else {
              let x0: number, ww: number;
              if (it.x1 !== undefined) [x0, ww] = [f.sx(it.x) + 1, Math.max(1, f.sx(it.x1) - f.sx(it.x) - 2)];
              else {
                const bw = bandW('x') * 0.72;
                const sub = dodge ? (bw - 2 * (keys.length - 1)) / keys.length : bw;
                x0 = X(it) - bw / 2 + (dodge ? keys.indexOf(it.key) * (sub + 2) : 0);
                ww = sub;
              }
              const a = f.sy(Math.max(yk === 'num' && ey.scale === 'log' ? f.sy.domain[0] : b0, f.sy.domain[0])), b = f.sy(it.y);
              bar(g, x0, a, ww, b, color);
              boxes.add(x0, Math.min(a, b), ww, Math.abs(b - a), it.rows, () => hitOf(p, it, x0 + ww / 2, b, color));
            }
          }
        } else if (L.mark === 'rect') {
          for (const it of p.items) {
            const [x0, x1] = it.x1 !== undefined ? [f.sx(it.x), f.sx(it.x1)] : [X(it) - bandW('x') / 2, X(it) + bandW('x') / 2];
            const [y0, y1] = it.y1 !== undefined ? [f.sy(it.y1), f.sy(it.y)] : [Y(it) - bandW('y') / 2, Y(it) + bandW('y') / 2];
            const color = dim(colorOf(p, it), it);
            g.fillStyle = color;
            roundRect(g, Math.min(x0, x1) + 1, Math.min(y0, y1) + 1, Math.max(1, Math.abs(x1 - x0) - 2), Math.max(1, Math.abs(y1 - y0) - 2), 2);
            g.fill();
            boxes.add(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0), it.rows, () => hitOf(p, it, (x0 + x1) / 2, Math.min(y0, y1), color));
          }
        } else if (L.mark === 'text') {
          g.font = FONT;
          // with bars on the plot, value labels sit just past the bar's end (above it, or right of a horizontal one)
          const onBars = ps.some((q) => q.layer.mark === 'bar');
          const sideways = onBars && !!L.x?.agg;
          const upward = onBars && !sideways && !!L.y?.agg;
          g.textAlign = sideways ? 'left' : 'center';
          g.textBaseline = upward ? 'bottom' : 'middle';
          p.items.slice(0, 2000).forEach((it, ii) => {
            const x = CX(it) + (sideways ? 4 : 0), y = CY(it) - (upward ? 3 : 0);
            if (!isFinite(x) || !isFinite(y)) return;
            haloText(g, it.t, x, y, th.ink, th.surface);
            points.push(x, y, id(ii));
          });
        } else if (L.mark === 'rule') {
          for (const it of p.items) {
            const color = colorOf(p, it);
            g.strokeStyle = withAlpha(color, 0.8);
            g.lineWidth = 1.5;
            g.beginPath();
            if (L.x && !L.y) {
              g.moveTo(X(it), f.top);
              g.lineTo(X(it), f.top + f.h);
            } else {
              g.moveTo(f.left, Y(it));
              g.lineTo(f.left + f.w, Y(it));
            }
            g.stroke();
          }
        }
        g.globalAlpha = 1;
      });
      // reference rules
      g.setLineDash([4, 3]);
      g.strokeStyle = th.ink3;
      g.lineWidth = 1;
      g.font = FONT;
      for (const r of spec.rules ?? []) {
        g.beginPath();
        if (r.x !== undefined) {
          const x = f.sx(xk === 'band' ? r.x : r.x);
          g.moveTo(x, f.top);
          g.lineTo(x, f.top + f.h);
          g.stroke();
          if (r.label) {
            g.textAlign = 'left';
            g.textBaseline = 'top';
            haloText(g, r.label, x + 4, f.top + 2, th.ink2, th.surface);
          }
        } else if (r.y !== undefined) {
          const y = f.sy(r.y);
          g.moveTo(f.left, y);
          g.lineTo(f.left + f.w, y);
          g.stroke();
          if (r.label) {
            g.textAlign = 'right';
            g.textBaseline = 'bottom';
            haloText(g, r.label, f.left + f.w - 2, y - 2, th.ink2, th.surface);
          }
        }
      }
      g.setLineDash([]);
      g.restore();
    },
    hit(x, y) {
      const b = boxes.at(x, y);
      if (b) return b.hit();
      const i = points.nearest(x, y, 10);
      if (i < 0) return null;
      const [p, it] = itemOf(points.rows[i]);
      return p && it ? hitOf(p, it, points.xs[i], points.ys[i], colorOf(p, it)) : null;
    },
    pick(sel) {
      const out = new Set<number>(boxes.select(sel));
      for (const code of points.select(sel)) itemOf(code)[1]?.rows.forEach((r) => out.add(r));
      return [...out];
    },
  };

  function itemOf(code: number): [Prepared | null, Item | null] {
    const p = ps[Math.floor(code / ID)] ?? null;
    return [p, p?.items[code % ID] ?? null];
  }
}

export const CUSTOM: PlotDef[] = [
  {
    id: 'custom', name: 'Custom plot', group: 'basic', glyph: 'custom',
    blurb: 'Your own plot from a spec: point, line, area, bar, rect, text and rule layers',
    roles: [{ key: 'fields', label: 'Fields', kind: 'any', required: true, multi: true }],
    options: [{ key: 'spec', label: 'Spec (JSON)', type: 'json', default: null }],
    interaction: 'xy',
    sample: {
      dataset: 'logs', bind: { fields: ['PHIE', 'PERM', 'facies'] },
      opts: {
        spec: {
          layers: [
            { mark: 'point', x: { field: 'PHIE' }, y: { field: 'PERM', scale: 'log' }, color: { field: 'facies' }, opacity: 0.7 },
            { mark: 'line', x: { field: 'PHIE', bin: 12 }, y: { field: 'PERM', agg: 'median' }, color: { value: 'red' } },
          ],
          rules: [{ x: 0.08, label: 'Cut-off' }],
        },
      },
    },
    build: buildCustom,
  },
];
