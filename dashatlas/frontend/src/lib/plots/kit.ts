/**
 * Drawing kit shared by every plot: scales, the axes frame, colour roles, legends, markers,
 * point hit-testing and selection.
 *
 *   const f = frame(g, w, h, theme, { x: { type: 'linear', domain: [0, 1], label: 'PHIE' }, y: ... });
 *   g.fillRect(f.sx(0.2), f.sy(10), 4, 4);
 *
 * Rules (dataviz reference): one y scale per chart, recessive grid and axes, 2 px lines,
 * ringed markers, categorical colours in fixed order (8 slots, then "other"), single-hue
 * sequential ramps, marking drawn with the reserved mark colour.
 */
import { scaleLinear, scaleLog, scaleUtc } from 'd3-scale';
import { format } from 'd3-format';
import { autoColormap, colormap, domainColors, fluidColor, type ChartTheme, type RefSpec } from '$lib/charts/colors';
import type { Column } from '$lib/data/types';
import { isNum } from '$lib/data/stats';
import type { Hit, Model, PlotCtx, Selection, View } from './types';

const FAMILY = 'system-ui, -apple-system, "Segoe UI", sans-serif';
export const FONT = `11px ${FAMILY}`;
export const FONT_B = `600 11px ${FAMILY}`;
/** tick labels: a half step smaller than text, so data and titles lead */
export const FONT_TICK = `10.5px ${FAMILY}`;
/** axis titles */
export const FONT_TITLE = `500 11px ${FAMILY}`;

// ------------------------------------------------------------------ formats
const f3 = format('.3~r');
const fc = format('.3~s');
export function fnum(v: number | null | undefined): string {
  if (v === null || v === undefined || !isNum(v)) return '–';
  const a = Math.abs(v);
  if (a !== 0 && a < 1e-3) return format('.2~e')(v).replace('e-', 'e−');
  if (a >= 1e5) return fc(v).replace('G', 'B');
  if (a >= 1000) return format(',.0f')(v);
  return f3(v);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fdate(ms: number): string {
  if (!isNum(ms)) return '–';
  const d = new Date(ms);
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
}
export function fmonth(ms: number): string {
  const d = new Date(ms);
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** a calendar year held as a number: written 2025, not 2,025 */
export function isYear(c: { name: string; min?: number | null; max?: number | null }): boolean {
  return /(^|[_\s])year$/i.test(c.name) && (c.min ?? 0) >= 1800 && (c.max ?? 9999) <= 2300;
}

/** format a value of a column for tooltips */
export function fval(c: Column | undefined, row: number): string {
  if (!c) return '–';
  const v = c.data[row];
  if (c.kind === 'cat') return v >= 0 ? c.labels![v] : '–';
  if (c.kind === 'date') return fdate(v);
  if (isYear(c) && isNum(v)) return String(Math.round(v));
  return fnum(v) + (c.unit ? ` ${c.unit}` : '');
}

export function label(c: Column | undefined, fallback = ''): string {
  if (!c) return fallback;
  return c.unit ? `${c.title} (${c.unit})` : c.title;
}

// ------------------------------------------------------------------- scales
export type AxisType = 'linear' | 'log' | 'time';
export interface AxisSpec {
  type?: AxisType;
  domain: [number, number];
  label?: string;
  reverse?: boolean;
  nice?: boolean;
  ticks?: number;
  fmt?: (v: number) => string;
  /** draw no tick labels / grid on this axis */
  hidden?: boolean;
  /** category names at integer positions 0..n-1 (band axis) */
  bands?: string[];
  /** tick values of a linear axis, as given (bin edges); the domain is kept as given too */
  at?: number[];
  /** the values drawn along this axis (aggregates), for stat references (mean, P50...); else the bound column matched by label */
  vals?: ArrayLike<number>;
}

export interface Scale {
  (v: number): number;
  invert(px: number): number;
  ticks: number[];
  fmt: (v: number) => string;
  domain: [number, number];
}

export function makeScale(ax: AxisSpec, r0: number, r1: number): Scale {
  let [a, b] = ax.domain;
  if (!isNum(a) || !isNum(b)) [a, b] = [0, 1];
  if (a === b) {
    const d = a === 0 ? 1 : Math.abs(a) * 0.05;
    a -= d;
    b += d;
  }
  const range: [number, number] = ax.reverse ? [r1, r0] : [r0, r1];
  const n = ax.ticks ?? Math.max(2, Math.round(Math.abs(r1 - r0) / 70));
  if (ax.bands) {
    const lin = scaleLinear().domain([-0.5, ax.bands.length - 0.5]).range(range);
    const s = ((v: number) => lin(v)) as Scale;
    s.invert = (px) => lin.invert(px);
    s.ticks = ax.bands.map((_, i) => i);
    s.fmt = (v) => ax.bands![Math.round(v)] ?? '';
    s.domain = [-0.5, ax.bands.length - 0.5];
    return s;
  }
  if (ax.type === 'log') {
    const lo = Math.max(Math.min(a, b), 1e-12);
    const hi = Math.max(a, b, lo * 10);
    const sc = scaleLog().domain([lo, hi]).range(range);
    if (ax.nice !== false) sc.nice();
    const s = ((v: number) => (v > 0 ? sc(v) : Number.NaN)) as Scale;
    s.invert = (px) => sc.invert(px);
    const decades = sc.ticks().filter((t) => Math.abs(Math.log10(t) - Math.round(Math.log10(t))) < 1e-9);
    s.ticks = decades.length >= 2 ? decades : sc.ticks(n);
    s.fmt = ax.fmt ?? ((v) => (v >= 1e4 || v < 1e-2 ? format('.0e')(v).replace('e+', 'e') : fnum(v)));
    s.domain = sc.domain() as [number, number];
    return s;
  }
  if (ax.type === 'time') {
    const sc = scaleUtc().domain([new Date(a), new Date(b)]).range(range);
    if (ax.nice !== false) sc.nice();
    const s = ((v: number) => sc(v)) as Scale;
    s.invert = (px) => +sc.invert(px);
    s.ticks = sc.ticks(n).map((d) => +d);
    s.fmt = ax.fmt ?? timeFmt(s.ticks);
    s.domain = sc.domain().map((d) => +d) as [number, number];
    return s;
  }
  const sc = scaleLinear().domain([a, b]).range(range);
  if (ax.nice !== false && !ax.at) sc.nice(n);
  const s = ((v: number) => sc(v)) as Scale;
  s.invert = (px) => sc.invert(px);
  s.ticks = ax.at ? ax.at.filter((t) => t >= Math.min(a, b) - 1e-9 && t <= Math.max(a, b) + 1e-9) : sc.ticks(n);
  const tf = sc.tickFormat(n, '~s');
  const span = Math.abs(sc.domain()[1] - sc.domain()[0]);
  s.fmt = ax.fmt ?? ((v) => (span >= 1e4 ? tf(v).replace('G', 'B') : fnum(v)));
  s.domain = sc.domain() as [number, number];
  return s;
}

/** Short time tick labels: years as 2024, months as Mar (January as its year), days as Mar 05. */
function timeFmt(ticks: number[]): (v: number) => string {
  const step = ticks.length > 1 ? ticks[1] - ticks[0] : 365 * 864e5;
  const day = 864e5;
  if (step >= 360 * day) return (v) => String(new Date(v).getUTCFullYear());
  if (step >= 28 * day)
    return (v) => {
      const d = new Date(v);
      return d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : MONTHS[d.getUTCMonth()];
    };
  if (step >= day)
    return (v) => {
      const d = new Date(v);
      return `${MONTHS[d.getUTCMonth()]} ${String(d.getUTCDate()).padStart(2, '0')}`;
    };
  return (v) => {
    const d = new Date(v);
    return `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
  };
}

/**
 * lo..hi widened by a fraction of the span on each side. Padding never crosses 0 (data from 0
 * starts at 0), and data inside 0..1 (fractions: SW, NTG, WCT) stays inside 0..1.
 */
export function padRange(lo: number, hi: number, pad: number): [number, number] {
  const p = (hi - lo) * pad;
  let a = lo - p, b = hi + p;
  if (lo >= 0 && a < 0) a = 0;
  if (hi <= 0 && b > 0) b = 0;
  if (lo >= 0 && hi <= 1 && b > 1) b = 1;
  return [a, b];
}

/** min / max of a column over rows (finite values; with optional padding fraction) */
export function extent(c: Column | undefined, rows: ArrayLike<number>, pad = 0): [number, number] {
  let lo = Infinity, hi = -Infinity;
  if (c) {
    const d = c.data;
    for (let i = 0; i < rows.length; i++) {
      const v = d[rows[i]];
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  if (!(lo <= hi)) return [0, 1];
  return padRange(lo, hi, pad);
}

export function extentOf(vals: Iterable<number>, pad = 0): [number, number] {
  let lo = Infinity, hi = -Infinity;
  for (const v of vals) {
    if (!isNum(v)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (!(lo <= hi)) return [0, 1];
  return padRange(lo, hi, pad);
}

export function positiveExtent(c: Column | undefined, rows: ArrayLike<number>): [number, number] {
  let lo = Infinity, hi = -Infinity;
  if (c)
    for (let i = 0; i < rows.length; i++) {
      const v = c.data[rows[i]];
      if (v > 0 && v < lo) lo = v;
      if (v > 0 && v > hi) hi = v;
    }
  return lo <= hi ? [lo, hi] : [0.1, 10];
}

export const axisType = (c: Column | undefined, log = false): AxisType => (c?.kind === 'date' ? 'time' : log ? 'log' : 'linear');

// ------------------------------------------------------------------- legend
export interface LegendItem {
  label: string;
  color: string;
  kind?: 'dot' | 'line' | 'box' | 'dash';
  /** a well symbol in place of the swatch */
  sym?: WellKind;
}

export interface Gradient {
  title: string;
  lo: number;
  hi: number;
  map: string;
  fmt?: (v: number) => string;
}

// -------------------------------------------------------------------- frame
export interface FrameSpec {
  x: AxisSpec;
  y: AxisSpec;
  legend?: LegendItem[];
  gradient?: Gradient | null;
  /** extra space reserved to the right of the plot (labels at line ends) */
  right?: number;
  top?: number;
  xTop?: boolean;
  /** at least this left margin (stacked panels share one x position: see yAxisWidth) */
  minLeft?: number;
  /**
   * Gridlines: across value axes only. Default: none along a band (category) axis, none along
   * time on line charts, both ways on crossplots.
   */
  grid?: 'x' | 'y' | 'xy' | 'none';
  /** which axes take the tile's reference lines (default both; stacked panels give the secondary ones fewer) */
  refs?: 'x' | 'y' | 'xy' | 'none';
}

export interface Frame {
  sx: Scale;
  sy: Scale;
  left: number;
  top: number;
  right: number;
  bottom: number;
  w: number;
  h: number;
  inside(x: number, y: number): boolean;
}

function textW(g: CanvasRenderingContext2D, s: string): number {
  return g.measureText(s).width;
}

/** s shortened with an ellipsis to fit maxW pixels in the current font */
export function clip(g: CanvasRenderingContext2D, s: string, maxW: number): string {
  if (textW(g, s) <= maxW) return s;
  let lo = 0, hi = s.length;
  while (lo < hi) {
    const m = (lo + hi + 1) >> 1;
    if (textW(g, s.slice(0, m) + '…') <= maxW) lo = m;
    else hi = m - 1;
  }
  return lo ? s.slice(0, lo) + '…' : '';
}

/** Spread label centre positions so neighbours are at least gap apart, staying inside [lo, hi]. */
export function spread(ys: number[], gap: number, lo: number, hi: number): number[] {
  const idx = ys.map((_, i) => i).sort((a, b) => ys[a] - ys[b]);
  const out = ys.slice();
  let prev = -Infinity;
  for (const i of idx) {
    out[i] = Math.max(out[i], prev + gap, lo);
    prev = out[i];
  }
  let next = Infinity;
  for (let k = idx.length - 1; k >= 0; k--) {
    const i = idx[k];
    out[i] = Math.min(out[i], next - gap, hi);
    next = out[i];
  }
  return out;
}

/**
 * Greedy label placement: draws each label (in priority order) at the first of four slots
 * around its anchor that collides with no label drawn before; labels with no free slot are
 * skipped. Never a number on every point - callers pass the few that matter first.
 */
export function placeLabels(
  g: CanvasRenderingContext2D,
  items: { x: number; y: number; text: string; r?: number }[],
  th: ChartTheme,
  bounds?: { left: number; top: number; right: number; bottom: number },
  max = 60,
) {
  g.font = FONT;
  g.textBaseline = 'middle';
  const taken: [number, number, number, number][] = [];
  let drawn = 0;
  for (const it of items) {
    if (drawn >= max) break;
    const tw = textW(g, it.text), th2 = 12, r = (it.r ?? 3) + 3;
    const slots: [number, number, CanvasTextAlign][] = [
      [it.x + r, it.y, 'left'], [it.x - r, it.y, 'right'], [it.x, it.y - r - 6, 'center'], [it.x, it.y + r + 6, 'center'],
    ];
    for (const [sx, sy, al] of slots) {
      const x0 = al === 'left' ? sx : al === 'right' ? sx - tw : sx - tw / 2;
      const box: [number, number, number, number] = [x0 - 1, sy - th2 / 2, x0 + tw + 1, sy + th2 / 2];
      if (bounds && (box[0] < bounds.left || box[2] > bounds.right || box[1] < bounds.top || box[3] > bounds.bottom)) continue;
      if (taken.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
      taken.push(box);
      g.textAlign = al;
      haloText(g, it.text, sx, sy, th.ink2, th.surface);
      drawn++;
      break;
    }
  }
}

/** Legend items with every series drawn in the neutral "other" colour folded into one "Other". */
export function foldLegend(items: LegendItem[] | undefined, th: ChartTheme): LegendItem[] | undefined {
  if (!items) return items;
  const keep = items.filter((it) => it.color !== th.other);
  const rest = items.filter((it) => it.color === th.other);
  if (rest.length <= 1 || keep.length === 0) return items;
  return [...keep, { label: 'Other', color: th.other, kind: rest[0].kind }];
}

// ---------------------------------------------------------------- references
interface Ref {
  axis: 'x' | 'y';
  a: number;
  b?: number;
  stat: string | null;
  label: string;
  color?: string;
}

const STATS: Record<string, [string, number]> = {
  mean: ['Mean', -1], avg: ['Mean', -1], average: ['Mean', -1], median: ['Median', 0.5], p50: ['P50', 0.5],
  p10: ['P10', 0.9], p90: ['P90', 0.1], min: ['Min', 0], max: ['Max', 1],
};
const sortedCache = new WeakMap<object, Map<string, Float64Array>>();

function sortedOf(key: object, name: string, get: () => ArrayLike<number>): Float64Array {
  let m = sortedCache.get(key);
  if (!m) sortedCache.set(key, (m = new Map()));
  let v = m.get(name);
  if (!v) {
    const src = get();
    const out: number[] = [];
    for (let i = 0; i < src.length; i++) if (isNum(src[i])) out.push(src[i]);
    v = Float64Array.from(out).sort();
    m.set(name, v);
  }
  return v;
}

function statOf(sorted: Float64Array, stat: string): number {
  const n = sorted.length;
  if (!n) return Number.NaN;
  const q = STATS[stat][1];
  if (q < 0) {
    let s = 0;
    for (let i = 0; i < n; i++) s += sorted[i];
    return s / n;
  }
  const pos = q * (n - 1), i = Math.floor(pos), t = pos - i;
  return i + 1 < n ? sorted[i] * (1 - t) + sorted[i + 1] * t : sorted[i];
}

/** the tile's reference specs as numbers on this frame's axes (unknown stats, band axes and bad values dropped) */
function resolveRefs(th: ChartTheme, spec: FrameSpec): Ref[] {
  // a legend-only frame (both axes hidden) takes none
  const which = spec.x.hidden && spec.y.hidden ? 'none' : (spec.refs ?? 'xy');
  const out: Ref[] = [];
  for (const r of th.look?.refs ?? []) {
    const axis: 'x' | 'y' = r.x !== undefined ? 'x' : 'y';
    if (!which.includes(axis)) continue;
    const ax = axis === 'x' ? spec.x : spec.y;
    if (ax.bands) continue;
    const raw = axis === 'x' ? r.x : r.y;
    const parts = Array.isArray(raw) ? raw.slice(0, 2) : [raw];
    let stat: string | null = null;
    const nums = parts.map((v) => {
      if (typeof v === 'number') return v;
      const s = String(v ?? '').trim().toLowerCase();
      if (STATS[s]) {
        stat = s;
        const vals = ax.vals;
        let sorted: Float64Array | null = null;
        if (vals) sorted = sortedOf(vals as object, '', () => vals);
        else if (th.refData && ax.label) {
          const c = th.refData.cols.find((cc) => cc.kind !== 'cat' && (label(cc) === ax.label || cc.title === ax.label));
          if (c) {
            const rows = th.refData.rows;
            sorted = sortedOf(rows, c.name, () => Array.from(rows, (row) => c.data[row]));
          }
        }
        return sorted ? statOf(sorted, s) : Number.NaN;
      }
      const n = Number(s);
      if (s && isNum(n)) return n;
      const d = ax.type === 'time' ? Date.parse(String(v)) : Number.NaN;
      return isNum(d) ? d : Number.NaN;
    });
    if (!nums.every(isNum)) continue;
    const time = ax.type === 'time';
    const fmt = (v: number) => (time ? fdate(v) : fnum(v));
    const st = stat as string | null;
    const auto = nums.length === 2 ? `${fmt(Math.min(nums[0], nums[1]))}–${fmt(Math.max(nums[0], nums[1]))}` : st ? `${STATS[st][0]} ${fmt(nums[0])}` : fmt(nums[0]);
    out.push({
      axis, a: nums[0], b: nums.length === 2 ? nums[1] : undefined, stat: st,
      label: typeof r.label === 'string' && r.label.trim() ? r.label.trim() : auto,
      color: typeof r.color === 'string' && r.color.trim() ? r.color.trim() : undefined,
    });
  }
  return out;
}

/** callouts and reference lines wait for the data to be drawn; drawModel runs them after the plot */
let overlay: (() => void)[] = [];

/** a plot model's draw, then its reference lines and callouts on top; the empty-state message it drew, if any */
export function drawModel(m: Model, g: CanvasRenderingContext2D, w: number, h: number, view: View): string | null {
  const outer = shown;
  shown = null;
  overlay = [];
  try {
    m.draw(g, w, h, view);
    for (const fn of overlay) fn();
    return shown;
  } finally {
    overlay = [];
    shown = outer;
  }
}

/** the shared callout style: small text in the text ink, haloed off whatever lies beneath */
export function callout(g: CanvasRenderingContext2D, th: ChartTheme, s: string, x: number, y: number, align: CanvasTextAlign = 'left', base: CanvasTextBaseline = 'middle') {
  g.font = FONT;
  g.textAlign = align;
  g.textBaseline = base;
  haloText(g, s, x, y, th.ink2, th.surface);
}

function drawRefs(g: CanvasRenderingContext2D, th: ChartTheme, refs: Ref[], sx: Scale, sy: Scale, box: { left: number; top: number; right: number; bottom: number }) {
  const { left, top, right, bottom } = box;
  const clampX = (v: number) => Math.max(left, Math.min(right, v)), clampY = (v: number) => Math.max(top, Math.min(bottom, v));
  // bands now, under the data
  for (const r of refs) {
    if (r.b === undefined) continue;
    g.fillStyle = withAlpha(r.color ?? th.ink3, th.mode === 'dark' ? 0.16 : 0.1);
    if (r.axis === 'y') {
      const y0 = clampY(sy(r.a)), y1 = clampY(sy(r.b!));
      g.fillRect(left, Math.min(y0, y1), right - left, Math.abs(y1 - y0));
    } else {
      const x0 = clampX(sx(r.a)), x1 = clampX(sx(r.b!));
      g.fillRect(Math.min(x0, x1), top, Math.abs(x1 - x0), bottom - top);
    }
  }
  const at = g.getTransform();
  overlay.push(() => {
    g.save();
    g.setTransform(at);
    g.font = FONT;
    const yLabels: { y: number; text: string; above: boolean }[] = [];
    // x labels along the top, in up to four rows so neighbours do not collide
    const taken: [number, number, number][] = [];
    const later: (() => void)[] = []; // labels after every line, so no line crosses one
    const xLabel = (text: string, x: number, align: CanvasTextAlign) => {
      const tw = g.measureText(text).width;
      const x0 = align === 'right' ? x - tw : x, x1 = x0 + tw;
      let row = 0;
      while (row < 3 && taken.some(([a, b, rr]) => rr === row && x0 < b + 6 && x1 > a - 6)) row++;
      taken.push([x0, x1, row]);
      later.push(() => callout(g, th, text, x, top + 8 + row * 13, align));
    };
    for (const r of refs) {
      const band = r.b !== undefined;
      if (r.axis === 'y') {
        const y = sy(band ? Math.max(r.a, r.b!) : r.a);
        const yb = band ? sy(Math.min(r.a, r.b!)) : y;
        const top2 = Math.min(y, yb);
        if (!isNum(top2)) continue;
        if (band && (Math.max(y, yb) < top || top2 > bottom)) continue;
        if (!band && (y < top - 1 || y > bottom + 1)) {
          // off the scale: named at that edge with an arrow
          yLabels.push({ y: y < top ? top + 8 : bottom - 8, text: `${r.label} ${y < top ? '↑' : '↓'}`, above: true });
          continue;
        }
        if (!band) {
          g.strokeStyle = r.color ?? th.ink2;
          g.lineWidth = 1.25;
          g.setLineDash(r.stat ? [5, 3] : []);
          g.beginPath();
          g.moveTo(left, Math.round(y) + 0.5);
          g.lineTo(right, Math.round(y) + 0.5);
          g.stroke();
          g.setLineDash([]);
        }
        // above the line (inside the top of a band), below it when there is no room above
        const ly = band ? clampY(top2) + 8 : y - 9;
        yLabels.push({ y: ly < top + 6 ? y + 9 : ly, text: r.label, above: true });
      } else {
        const x = sx(band ? Math.min(r.a, r.b!) : r.a);
        if (!isNum(x)) continue;
        if (band && (x > right || sx(Math.max(r.a, r.b!)) < left)) continue;
        if (!band && (x < left - 1 || x > right + 1)) {
          if (x < left) xLabel(`← ${r.label}`, left + 4, 'left');
          else xLabel(`${r.label} →`, right - 4, 'right');
          continue;
        }
        if (!band) {
          g.strokeStyle = r.color ?? th.ink2;
          g.lineWidth = 1.25;
          g.setLineDash(r.stat ? [5, 3] : []);
          g.beginPath();
          g.moveTo(Math.round(x) + 0.5, top);
          g.lineTo(Math.round(x) + 0.5, bottom);
          g.stroke();
          g.setLineDash([]);
        }
        const tw = g.measureText(r.label).width;
        const flip = !band && x + 5 + tw > right;
        xLabel(clip(g, r.label, Math.max(40, (flip ? x - left : right - clampX(x)) - 8)), band ? clampX(x) + 5 : flip ? x - 5 : x + 5, flip ? 'right' : 'left');
      }
    }
    for (const fn of later) fn();
    if (yLabels.length) {
      const ys = spread(yLabels.map((l) => l.y), 13, top + 6, bottom - 6);
      yLabels.forEach((l, i) => callout(g, th, clip(g, l.text, right - left - 8), right - 4, ys[i], 'right'));
    }
    g.restore();
  });
}

const Y_TITLE = 20;

/**
 * Axes, grid, labels and legend; returns the scales of the plot area.
 * Style: horizontal axis titles (the y title sits over its tick labels, the x title at the end of
 * its axis), gridlines only across value axes, a single baseline, no tick marks or box.
 */
/** the left margin frame() gives this y axis at this size (stacked panels take the widest as minLeft) */
export function yAxisWidth(g: CanvasRenderingContext2D, w: number, h: number, y: AxisSpec): number {
  g.font = FONT_TICK;
  const yTmp = makeScale(y, 0, Math.max(40, h - 40));
  const yLabW = y.hidden ? 0 : Math.max(14, ...yTmp.ticks.map((t) => textW(g, yTmp.fmt(t))));
  return Math.min(w * 0.4, 8 + yLabW + 8);
}

export function frame(g: CanvasRenderingContext2D, w: number, h: number, th: ChartTheme, spec: FrameSpec): Frame {
  const look = th.look;
  const refs = look?.refs?.length ? resolveRefs(th, spec) : [];
  // value references outside the data widen the axis (a target above every bar still shows)
  for (const r of refs) {
    if (r.stat) continue;
    const ax = r.axis === 'x' ? spec.x : spec.y;
    const d = ax.domain;
    const vs = [r.a, ...(r.b !== undefined ? [r.b] : [])].filter((v) => ax.type !== 'log' || v > 0);
    if (!vs.length || ax.at) continue;
    const lo = Math.min(d[0], d[1], ...vs), hi = Math.max(d[0], d[1], ...vs);
    // at most 60 % more axis: a value further off (other units?) is flagged at the edge, the data keeps its room
    const span = (v0: number, v1: number) => (ax.type === 'log' ? Math.log10(v1 / v0) : v1 - v0);
    const was = span(Math.min(d[0], d[1]), Math.max(d[0], d[1]));
    if (was > 0 && span(lo, hi) > was * 1.6) continue;
    const dom: [number, number] = d[0] <= d[1] ? [lo, hi] : [hi, lo];
    if (r.axis === 'x') spec = { ...spec, x: { ...spec.x, domain: dom } };
    else spec = { ...spec, y: { ...spec.y, domain: dom } };
  }
  if (look) {
    if (look.legend === false) spec = { ...spec, legend: undefined, gradient: null };
    if (look.xTitle !== undefined) spec = { ...spec, x: { ...spec.x, label: look.xTitle || undefined } };
    if (look.yTitle !== undefined) spec = { ...spec, y: { ...spec.y, label: look.yTitle || undefined } };
  }
  if (th.legendSink && spec.legend?.length) {
    th.legendSink(foldLegend(spec.legend, th) ?? []);
    spec = { ...spec, legend: undefined };
  }
  const legend = foldLegend(spec.legend, th);
  g.font = FONT_TICK;
  // y tick labels decide the left margin
  const yTmp = makeScale(spec.y, 0, Math.max(40, h - 40));
  const yLabW = spec.y.hidden ? 0 : Math.max(14, ...yTmp.ticks.map((t) => textW(g, yTmp.fmt(t))));
  const legendH = legendHeight(g, w, legend, spec.gradient);
  const yTitle = !!spec.y.label && !spec.y.hidden;
  const xTitle = !!spec.x.label && !spec.x.hidden;
  const top0 = (spec.top ?? 8) + legendH;
  const top = top0 + (spec.xTop ? 18 + (xTitle || yTitle ? Y_TITLE : 0) : yTitle ? Y_TITLE : 2);
  const left = Math.max(spec.minLeft ?? 0, Math.min(w * 0.4, 8 + yLabW + 8));
  const right = w - 12 - (spec.right ?? 0);
  // category names that do not fit their band go on two staggered rows (each then has two bands of room)
  g.font = FONT_TICK;
  const nb = spec.x.bands?.length ?? 0;
  const bandW = nb ? (right - left) / nb : 0;
  const maxBandW = nb ? Math.max(...spec.x.bands!.map((b) => textW(g, b))) : 0;
  // many short names (wells): set upright when even two rows would cut them, so each is whole
  const rotH = nb > 1 && !spec.x.hidden && !spec.xTop && maxBandW > 2 * bandW - 10 && bandW >= 10 ? Math.min(maxBandW, 70, h * 0.3) : 0;
  const stagger = !rotH && nb > 1 && !spec.x.hidden && !spec.xTop && maxBandW > bandW - 10;
  const bottom = h - (spec.xTop ? 8 : spec.x.hidden ? 6 : rotH ? 6 + rotH + 8 + (xTitle ? 15 : 0) : 6 + 16 + (stagger ? 13 : 0) + (xTitle ? 15 : 0));
  const sx = makeScale(spec.x, left, right);
  const sy = makeScale(spec.y, bottom, top);
  const mode = spec.grid ?? (spec.y.bands ? 'x' : spec.x.bands || spec.x.type === 'time' ? 'y' : 'xy');
  // grid
  g.lineWidth = 1;
  g.strokeStyle = th.grid;
  g.beginPath();
  if (!spec.y.hidden && (mode === 'y' || mode === 'xy'))
    for (const t of sy.ticks) {
      const y = Math.round(sy(t)) + 0.5;
      if (y < top - 1 || y > bottom - 1) continue;
      g.moveTo(left, y);
      g.lineTo(right, y);
    }
  if (!spec.x.hidden && (mode === 'x' || mode === 'xy'))
    for (const t of sx.ticks) {
      const x = Math.round(sx(t)) + 0.5;
      if (x < left + 1 || x > right + 1) continue;
      g.moveTo(x, top);
      g.lineTo(x, bottom);
    }
  g.stroke();
  // reference bands under the data; their labels and the reference lines over it (drawModel)
  if (refs.length) drawRefs(g, th, refs, sx, sy, { left, top, right, bottom });
  // one baseline: the category axis of horizontal bars, else the x axis
  g.strokeStyle = th.axis;
  g.beginPath();
  if (spec.y.bands) {
    g.moveTo(left + 0.5, top);
    g.lineTo(left + 0.5, bottom);
  } else {
    const ax = spec.xTop ? top + 0.5 : Math.round(bottom) + 0.5;
    g.moveTo(left, ax);
    g.lineTo(right, ax);
  }
  g.stroke();
  // tick labels
  g.fillStyle = th.ink2;
  g.font = FONT_TICK;
  if (!spec.y.hidden) {
    g.textAlign = 'right';
    g.textBaseline = 'middle';
    let lastY = Infinity;
    const ticks = [...sy.ticks].sort((a, b) => sy(b) - sy(a));
    for (const t of ticks) {
      const y = sy(t);
      if (y < top - 1 || y > bottom + 1) continue;
      if (lastY - y < 11) continue; // no collisions (bands on a short axis)
      g.fillText(clip(g, sy.fmt(t), left - 10), left - 7, y);
      lastY = y;
    }
  }
  if (!spec.x.hidden) {
    g.textBaseline = spec.xTop ? 'bottom' : 'top';
    const lastEnd = [-Infinity, -Infinity];
    const ty = spec.xTop ? top - 5 : bottom + 6;
    for (const t of sx.ticks) {
      const x = sx(t);
      if (x < left - 1 || x > right + 1) continue;
      if (rotH) {
        g.save();
        g.translate(Math.round(x), ty);
        g.rotate(-Math.PI / 2);
        g.textAlign = 'right';
        g.textBaseline = 'middle';
        g.fillText(clip(g, sx.fmt(t), rotH), 0, 0);
        g.restore();
        continue;
      }
      // category names shorten to their room rather than vanish
      const row = stagger ? Math.round(t) % 2 : 0;
      const s = spec.x.bands ? clip(g, sx.fmt(t), Math.max(14, bandW * (stagger ? 2 : 1) - 10)) : sx.fmt(t);
      const tw = textW(g, s);
      // keep the end labels inside the tile rather than clipped by it
      let x0 = x - tw / 2;
      if (x0 + tw > w - 3) x0 = w - 3 - tw;
      if (x0 < 2) x0 = 2;
      if (x0 < lastEnd[row] + 8) continue; // no collisions
      g.textAlign = 'left';
      g.fillText(s, x0, ty + row * 13);
      lastEnd[row] = x0 + tw;
    }
  }
  // axis titles, horizontal: y over its tick labels, x at the end of its axis
  g.font = FONT_TITLE;
  g.fillStyle = th.ink2;
  const titleY = spec.xTop ? top0 + 7 : top - 14;
  if (yTitle) {
    g.textAlign = 'left';
    g.textBaseline = 'middle';
    g.fillText(clip(g, spec.y.label!, spec.xTop ? w * 0.45 : w - 16), Math.max(4, left - 7 - yLabW), titleY);
  }
  if (xTitle) {
    g.textAlign = 'right';
    if (spec.xTop) {
      g.textBaseline = 'middle';
      g.fillText(clip(g, spec.x.label!, w * 0.5), right, titleY);
    } else {
      g.textBaseline = 'bottom';
      g.fillText(clip(g, spec.x.label!, right - left), right, h - 2);
    }
  }
  drawLegend(g, w, th, legend, spec.gradient, spec.top ?? 8);
  return {
    sx, sy, left, top, right, bottom, w, h,
    inside: (x, y) => x >= left && x <= right && y >= top && y <= bottom,
  };
}

const LEG_ROW = 17;
const itemW = (g: CanvasRenderingContext2D, it: LegendItem) => 15 + textW(g, it.label) + 14;

/** the colour ramp of a legend: its x and width, and where its title starts (items keep left of that) */
function rampBox(g: CanvasRenderingContext2D, w: number, grad: Gradient) {
  const gw = Math.min(150, w * 0.38);
  const x0 = w - gw - 14;
  g.font = FONT_TITLE;
  const tw = Math.min(g.measureText(grad.title).width, x0 - 18);
  return { x0, gw, left: x0 - 10 - tw - 14 };
}

function legendRows(g: CanvasRenderingContext2D, maxW: number, items: LegendItem[]): number {
  g.font = FONT;
  let x = 0, rows = 1;
  for (const it of items) {
    const iw = itemW(g, it);
    if (x + iw > maxW && x > 0) {
      rows++;
      x = 0;
    }
    x += iw;
  }
  return rows;
}

/** items beside a colour ramp need room for two rows of them; in a narrow tile they go under the ramp, over the full width */
function underRamp(g: CanvasRenderingContext2D, w: number, grad: Gradient, items: LegendItem[]): boolean {
  const beside = rampBox(g, w, grad).left - 12;
  g.font = FONT;
  return beside < Math.max(...items.map((it) => itemW(g, it))) || legendRows(g, beside, items) > 2;
}
const RAMP_H = 30;

export function legendHeight(g: CanvasRenderingContext2D, w: number, items?: LegendItem[], grad?: Gradient | null): number {
  const many = !!items && items.length >= 2;
  if (grad && many && underRamp(g, w, grad, items!)) return RAMP_H + Math.min(legendRows(g, w - 16, items!), 2) * LEG_ROW + 2;
  if (grad) return many ? Math.max(RAMP_H, Math.min(legendRows(g, rampBox(g, w, grad).left - 12, items!), 2) * LEG_ROW + 4) : RAMP_H;
  if (!many) return 0;
  return Math.min(legendRows(g, w - 16, items!), 3) * LEG_ROW + 4;
}

export function roundRect(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  const rr = Math.min(r, w / 2, h / 2);
  g.beginPath();
  g.moveTo(x + rr, y);
  g.arcTo(x + w, y, x + w, y + h, rr);
  g.arcTo(x + w, y + h, x, y + h, rr);
  g.arcTo(x, y + h, x, y, rr);
  g.arcTo(x, y, x + w, y, rr);
  g.closePath();
}

export function drawLegend(g: CanvasRenderingContext2D, w: number, th: ChartTheme, items?: LegendItem[], grad?: Gradient | null, top = 8) {
  if (th.look?.legend === false) return;
  g.font = FONT;
  g.textBaseline = 'middle';
  g.textAlign = 'left';
  let maxX = w - 4, maxRows = 3, y0 = top + 7;
  if (grad) {
    // a rounded ramp, title at its left, low and high values under its ends; category items (well symbols) to its left
    const { x0, gw, left } = rampBox(g, w, grad);
    const under = !!items && items.length >= 2 && underRamp(g, w, grad, items);
    if (under) y0 = top + RAMP_H + 4;
    else maxX = left;
    maxRows = 2;
    g.textBaseline = 'middle';
    const y = top + 5;
    const lut = colormap(grad.map);
    const gr = g.createLinearGradient(x0, 0, x0 + gw, 0);
    for (let i = 0; i <= 8; i++) {
      const k = Math.round((i / 8) * 255) * 3;
      gr.addColorStop(i / 8, `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`);
    }
    g.fillStyle = gr;
    roundRect(g, x0, y, gw, 7, 3.5);
    g.fill();
    const f = grad.fmt ?? fnum;
    g.font = FONT_TITLE;
    g.fillStyle = th.ink2;
    g.textAlign = 'right';
    g.fillText(clip(g, grad.title, x0 - 18), x0 - 10, y + 4);
    g.font = FONT_TICK;
    g.textAlign = 'left';
    g.fillText(f(grad.lo), x0, y + 17);
    g.textAlign = 'right';
    g.fillText(f(grad.hi), x0 + gw, y + 17);
    g.font = FONT;
    g.textAlign = 'left';
  }
  if (!items || items.length < 2) return;
  let x = 12, y = y0, rows = 1;
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    const iw = itemW(g, it);
    if (x + iw > maxX && x > 12) {
      if (rows === maxRows) {
        // the rest, counted
        g.fillStyle = th.ink2;
        g.fillText(`+${items.length - i} more`, x, y);
        return;
      }
      rows++;
      x = 12;
      y += LEG_ROW;
    }
    swatch(g, x, y, it, th);
    g.fillStyle = th.ink2;
    g.fillText(it.label, x + 15, y);
    x += iw;
  }
}

export function swatch(g: CanvasRenderingContext2D, x: number, y: number, it: LegendItem, th: ChartTheme) {
  if (it.sym) return wellSymbol(g, x + 5, y, 3.6, it.sym, it.color, th);
  g.fillStyle = it.color;
  g.strokeStyle = it.color;
  if (it.kind === 'line' || it.kind === 'dash') {
    g.lineWidth = 2.5;
    g.lineCap = it.kind === 'dash' ? 'butt' : 'round';
    g.setLineDash(it.kind === 'dash' ? [3.5, 2.5] : []);
    g.beginPath();
    g.moveTo(x, y);
    g.lineTo(x + 10, y);
    g.stroke();
    g.setLineDash([]);
    g.lineCap = 'butt';
  } else if (it.kind === 'box') {
    roundRect(g, x, y - 4.5, 10, 9, 2.5);
    g.fill();
  } else {
    g.beginPath();
    g.arc(x + 5, y, 4, 0, Math.PI * 2);
    g.fill();
  }
}

// ------------------------------------------------------------------ markers
export function dot(g: CanvasRenderingContext2D, x: number, y: number, r: number, fill: string, ring?: string, ringW = 1.25) {
  if (ring && ringW > 0) {
    g.beginPath();
    g.arc(x, y, r + ringW, 0, Math.PI * 2);
    g.fillStyle = ring;
    g.fill();
  }
  g.beginPath();
  g.arc(x, y, r, 0, Math.PI * 2);
  g.fillStyle = fill;
  g.fill();
}

// ------------------------------------------------------------- well symbols
/**
 * Map symbols by well type, after the usual subsurface convention: oil a filled circle, gas a
 * circle with rays, oil and gas half filled with rays, injectors a down triangle, dry / P&A a
 * crossed open circle, shut in a ringed dot, exploration / observation an open circle, planned a
 * dashed one.
 */
export type WellKind = 'oil' | 'gas' | 'oilgas' | 'water' | 'winj' | 'ginj' | 'dry' | 'shut' | 'expl' | 'planned' | 'other';

export function wellKind(labelText: string): WellKind {
  const t = labelText.toLowerCase().split(/[^a-z0-9&]+/).filter(Boolean);
  const has = (...w: string[]) => w.some((x) => t.includes(x));
  const pre = (...w: string[]) => t.some((x) => w.some((p) => x.startsWith(p)));
  if (pre('plan', 'propos', 'future', 'locat', 'candidat')) return 'planned';
  if (pre('inject') || has('inj', 'wi', 'gi', 'wag')) return has('gas', 'gi', 'co2') ? 'ginj' : 'winj';
  if (has('dry', 'p&a', 'pa', 'plugged') || pre('abandon')) return 'dry';
  if (pre('shut', 'suspend', 'inactiv', 'closed')) return 'shut';
  if (pre('explor', 'apprais', 'observ', 'monitor', 'obs', 'pilot', 'wildcat')) return 'expl';
  if ((has('gas') && has('oil')) || pre('condens')) return 'oilgas';
  if (has('gas')) return 'gas';
  if (has('water', 'source', 'disposal')) return 'water';
  if (has('oil', 'producer', 'production', 'prod', 'producing')) return 'oil';
  return 'other';
}

/** a well kind's domain colour (domain colours on), else null */
export function wellColor(th: ChartTheme, k: WellKind): string | null {
  if (!th.semantic) return null;
  const f = ({ oil: 'oil', gas: 'gas', oilgas: 'condensate', water: 'water', winj: 'injection', ginj: 'gas', shut: 'oil' } as Partial<Record<WellKind, string>>)[k];
  return f ? fluidColor(th, f) : null;
}

export function wellSymbol(g: CanvasRenderingContext2D, x: number, y: number, r: number, k: WellKind, color: string, th: ChartTheme) {
  const ring = () => {
    g.beginPath();
    g.arc(x, y, r, 0, Math.PI * 2);
  };
  g.save();
  g.lineWidth = Math.max(1.25, r / 3.2);
  g.strokeStyle = color;
  g.fillStyle = color;
  g.setLineDash([]);
  const rays = () => {
    // eight short rays round the circle (gas)
    g.lineWidth = Math.max(1, r / 4);
    g.beginPath();
    for (let i = 0; i < 8; i++) {
      const a = (i * Math.PI) / 4, c = Math.cos(a), s = Math.sin(a);
      g.moveTo(x + c * (r + 1.2), y + s * (r + 1.2));
      g.lineTo(x + c * (r * 1.75 + 1.2), y + s * (r * 1.75 + 1.2));
    }
    g.stroke();
  };
  const halo = (rr: number) => {
    g.beginPath();
    g.arc(x, y, rr, 0, Math.PI * 2);
    g.fillStyle = th.surface;
    g.fill();
    g.fillStyle = color;
  };
  switch (k) {
    case 'oil':
    case 'water':
      halo(r + 1.25);
      ring();
      g.fill();
      break;
    case 'gas':
      halo(r + 1.25);
      ring();
      g.fill();
      rays();
      break;
    case 'oilgas':
      halo(r + 1.25);
      ring();
      g.stroke();
      g.beginPath();
      g.arc(x, y, r, Math.PI / 2, (3 * Math.PI) / 2);
      g.closePath();
      g.fill();
      rays();
      break;
    case 'winj':
    case 'ginj': {
      const s = r * 1.3;
      g.beginPath();
      g.moveTo(x - s, y - s * 0.75);
      g.lineTo(x + s, y - s * 0.75);
      g.lineTo(x, y + s * 0.95);
      g.closePath();
      g.lineWidth = 2.5;
      g.strokeStyle = th.surface;
      g.lineJoin = 'round';
      g.stroke();
      g.fill();
      break;
    }
    case 'dry': {
      halo(r + 1);
      ring();
      g.stroke();
      const d = r * 1.55 * Math.SQRT1_2;
      g.beginPath();
      g.moveTo(x - d, y - d);
      g.lineTo(x + d, y + d);
      g.moveTo(x - d, y + d);
      g.lineTo(x + d, y - d);
      g.stroke();
      break;
    }
    case 'shut':
      halo(r + 1);
      ring();
      g.stroke();
      g.beginPath();
      g.arc(x, y, r * 0.42, 0, Math.PI * 2);
      g.fill();
      break;
    case 'planned':
      g.setLineDash([2, 2]);
      ring();
      g.stroke();
      g.setLineDash([]);
      break;
    default:
      halo(r + 1);
      ring();
      g.stroke();
  }
  g.restore();
}

/**
 * The symbol layer of a well plot: kind and colour per row from a well-type column (colours from
 * the colour column when one is bound, else the type's domain colour), and its legend.
 */
export function wellSymbols(th: ChartTheme, c: Column | undefined, colorOf: ((row: number) => string) | null, rows: ArrayLike<number>): {
  kind: (row: number) => WellKind;
  color: (row: number) => string;
  legend: LegendItem[];
} | null {
  if (!c || c.kind !== 'cat' || !c.labels) return null;
  const kinds = c.labels.map(wellKind);
  const fallback = colorOf ? null : c.labels.map((_, k) => wellColor(th, kinds[k]) ?? (kinds[k] === 'dry' || kinds[k] === 'expl' || kinds[k] === 'planned' || kinds[k] === 'other' ? th.ink2 : th.cat[0]));
  const kind = (row: number) => (c.data[row] >= 0 ? kinds[c.data[row]] : 'other');
  const color = (row: number) => (colorOf ? colorOf(row) : c.data[row] >= 0 ? fallback![c.data[row]] : th.ink2);
  const present = new Set<number>();
  for (let i = 0; i < rows.length; i++) present.add(c.data[rows[i]]);
  const legend: LegendItem[] = c.labels.flatMap((l, k) => (present.has(k) ? [{ label: l, color: fallback ? fallback[k] : th.ink2, sym: kinds[k] }] : []));
  return { kind, color, legend };
}

/**
 * Marker size for n points: full 4 px dots with a surface ring when sparse, smaller dots with a
 * hairline ring in clouds, and plain translucent dots in dense clouds (no "bubble wrap").
 */
export function markerFor(n: number, base = 4): { r: number; ring: number; alpha: number } {
  if (n <= 400) return { r: base, ring: 1.25, alpha: 1 };
  if (n <= 2500) return { r: Math.max(2.5, base - 0.75), ring: 0.75, alpha: 0.95 };
  if (n <= 12000) return { r: Math.max(2, base - 1.5), ring: 0, alpha: 0.8 };
  return { r: Math.max(1.5, base - 2), ring: 0, alpha: 0.65 };
}

export function haloText(g: CanvasRenderingContext2D, s: string, x: number, y: number, ink: string, halo: string) {
  g.lineWidth = 3.5;
  g.strokeStyle = halo;
  g.lineJoin = 'round';
  g.strokeText(s, x, y);
  g.fillStyle = ink;
  g.fillText(s, x, y);
}

export type Reading = { text: string; color: string; dash?: number[] };

/**
 * The readings block: a title over one row per series (a line swatch in the series colour and its reading), haloed,
 * in a corner of the plot box the caller knows to be empty ('tl', 'tr', 'bl', 'br' or 'tc'). Rows are given ranked;
 * at most 8, and only as many as fit in `share` of the box height. Returns how many rows it drew.
 */
export function readings(
  g: CanvasRenderingContext2D, th: ChartTheme, box: { left: number; top: number; right: number; bottom: number },
  title: string, rows: Reading[], corner: 'tl' | 'tr' | 'bl' | 'br' | 'tc', share = 0.5,
): number {
  const lh = 15;
  const fit = Math.max(0, Math.floor(((box.bottom - box.top) * share) / lh) - 1);
  const list = rows.slice(0, Math.min(8, fit));
  g.font = FONT;
  g.textAlign = 'left';
  g.textBaseline = 'alphabetic';
  const w = Math.max(g.measureText(title).width, ...list.map((r) => g.measureText(r.text).width)) + 17;
  const x0 = corner === 'tc' ? (box.left + box.right - w) / 2 : corner[1] === 'l' ? box.left + 8 : box.right - 8 - w;
  let y = corner[0] === 'b' ? box.bottom - 8 - list.length * lh : box.top + 14;
  haloText(g, title, x0 + 17, y, th.ink2, th.surface);
  for (const r of list) {
    y += lh;
    polyline(g, [x0, x0 + 12], [y - 4, y - 4], r.color, 2, r.dash ?? []);
    haloText(g, r.text, x0 + 17, y, th.ink2, th.surface);
  }
  return list.length;
}

/** rounded top bar (data end rounded 4px, baseline square) */
export function bar(g: CanvasRenderingContext2D, x: number, y0: number, w: number, y1: number, fill: string, horizontal = false) {
  g.fillStyle = fill;
  const r = 4;
  if (!horizontal) {
    const top = Math.min(y0, y1), h = Math.abs(y1 - y0);
    const up = y1 < y0;
    const rr = Math.min(r, h, w / 2);
    g.beginPath();
    if (up) {
      g.moveTo(x, y0);
      g.lineTo(x, top + rr);
      g.quadraticCurveTo(x, top, x + rr, top);
      g.lineTo(x + w - rr, top);
      g.quadraticCurveTo(x + w, top, x + w, top + rr);
      g.lineTo(x + w, y0);
    } else {
      g.moveTo(x, y0);
      g.lineTo(x, top + h - rr);
      g.quadraticCurveTo(x, top + h, x + rr, top + h);
      g.lineTo(x + w - rr, top + h);
      g.quadraticCurveTo(x + w, top + h, x + w, top + h - rr);
      g.lineTo(x + w, y0);
    }
    g.closePath();
    g.fill();
  } else {
    // x = baseline px, y0 = top px, w = bar height, y1 = end px
    const left = Math.min(x, y1), len = Math.abs(y1 - x);
    const right = y1 > x;
    const rr = Math.min(r, len, w / 2);
    g.beginPath();
    if (right) {
      g.moveTo(x, y0);
      g.lineTo(left + len - rr, y0);
      g.quadraticCurveTo(left + len, y0, left + len, y0 + rr);
      g.lineTo(left + len, y0 + w - rr);
      g.quadraticCurveTo(left + len, y0 + w, left + len - rr, y0 + w);
      g.lineTo(x, y0 + w);
    } else {
      g.moveTo(x, y0);
      g.lineTo(left + rr, y0);
      g.quadraticCurveTo(left, y0, left, y0 + rr);
      g.lineTo(left, y0 + w - rr);
      g.quadraticCurveTo(left, y0 + w, left + rr, y0 + w);
      g.lineTo(x, y0 + w);
    }
    g.closePath();
    g.fill();
  }
}

export function polyline(g: CanvasRenderingContext2D, xs: ArrayLike<number>, ys: ArrayLike<number>, color: string, width = 2, dash: number[] = []) {
  g.strokeStyle = color;
  g.lineWidth = width;
  g.setLineDash(dash);
  g.lineJoin = 'round';
  g.lineCap = 'round';
  g.beginPath();
  let pen = false;
  for (let i = 0; i < xs.length; i++) {
    const x = xs[i], y = ys[i];
    if (!isNum(x) || !isNum(y)) {
      pen = false;
      continue;
    }
    if (pen) g.lineTo(x, y);
    else g.moveTo(x, y);
    pen = true;
  }
  g.stroke();
  g.setLineDash([]);
}

export function withAlpha(css: string, a: number): string {
  if (css.startsWith('#') && css.length === 7) {
    const n = parseInt(css.slice(1), 16);
    return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
  }
  if (css.startsWith('rgb(')) return css.replace('rgb(', 'rgba(').replace(')', `,${a})`);
  return css;
}

// -------------------------------------------------------------------- colour
export interface Colorer {
  of(row: number): string;
  legend: LegendItem[];
  gradient: Gradient | null;
  /** category code of a row (cat colour), -1 otherwise */
  code(row: number): number;
  /** the tile highlights some of this column's categories: is the row one of them (others are grey context) */
  focus: ((row: number) => boolean) | null;
}

/**
 * Focus + context: the tile's highlight option names categories (wells, platforms...) to bring
 * forward; the rest of the plot goes grey. The category codes of c named there, or null when the
 * tile highlights nothing of c.
 */
export function focusCodes(th: ChartTheme, c: Column | undefined): Set<number> | null {
  const hl = th.look?.highlight;
  if (!hl?.length || !c || c.kind !== 'cat' || !c.labels) return null;
  const want = new Set(hl);
  const out = new Set<number>();
  c.labels.forEach((l, k) => want.has(l.toLowerCase()) && out.add(k));
  return out.size ? out : null;
}

/** is a name (a series, a y column) one the tile highlights; null when the tile highlights none of these names */
export function focusNames(th: ChartTheme, names: string[]): ((name: string) => boolean) | null {
  const hl = th.look?.highlight;
  if (!hl?.length) return null;
  const want = new Set(hl);
  return names.some((n) => want.has(n.toLowerCase())) ? (n) => want.has(n.toLowerCase()) : null;
}

/**
 * the widget's sequential colour map (its "Colour map" option); on "auto", the property's usual map
 * (autoColormap: depth, porosity, Sw, oil, gas, perm / pressure) when the plot's default is the
 * generic blues, else the plot's default
 */
export function seqMap(ctx: PlotCtx, fallback = 'blues', col?: { name: string } | null): string {
  const m = ctx.opt<string>('colormap');
  if (m && m !== 'auto') return m;
  return (fallback === 'blues' && col && autoColormap(col.name)) || fallback;
}

/** colour of a category label, honouring dashboard-wide fixed colours */
export function labelColor(th: ChartTheme, column: string, labelText: string, slot: number, labels?: string[]): string {
  return th.fixed?.[column]?.[labelText] ?? (labels ? domainColors(th, column, labels)?.[labelText] : undefined) ?? catColor(th, slot);
}

export function catColor(th: ChartTheme, k: number): string {
  return k >= 0 && k < th.cat.length ? th.cat[k] : th.other;
}

export function lutColor(map: string, t: number): string {
  const lut = colormap(map);
  const k = Math.min(255, Math.max(0, Math.round((isNum(t) ? t : 0) * 255))) * 3;
  return `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`;
}

const INK_DARK = '#16191d';
function inkFor(r: number, gr: number, b: number): string {
  const lin = (c: number) => ((c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  // 0.2 is where white and near-black give the same contrast; pick the stronger one
  return 0.2126 * lin(r) + 0.7152 * lin(gr) + 0.0722 * lin(b) < 0.2 ? '#fff' : INK_DARK;
}

/** Label ink that reads on a colour-map cell: white on dark steps, near-black on light ones. */
export function lutInk(map: string, t: number): string {
  const lut = colormap(map);
  const k = Math.min(255, Math.max(0, Math.round((isNum(t) ? t : 0) * 255))) * 3;
  return inkFor(lut[k], lut[k + 1], lut[k + 2]);
}

/** Label ink for text on a filled mark (#rgb, #rrggbb or rgb()/rgba()). */
export function inkOn(fill: string): string {
  let m = /^#([0-9a-f]{6})/i.exec(fill);
  if (m) { const n = parseInt(m[1], 16); return inkFor(n >> 16, (n >> 8) & 255, n & 255); }
  m = /^#([0-9a-f]{3})$/i.exec(fill);
  if (m) { const [r, gr, b] = [...m[1]].map((c) => parseInt(c + c, 16)); return inkFor(r, gr, b); }
  const p = /rgba?\(\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)/.exec(fill);
  return p ? inkFor(+p[1], +p[2], +p[3]) : '#fff';
}

/**
 * Colour role: categories in fixed slot order (by label order of the column, so colour follows
 * the entity whatever the filter), the 9th+ category folds into "Other"; numbers and dates on a
 * single-hue ramp (or the chosen map) with a gradient legend.
 */
export function colorer(ctx: PlotCtx, c: Column | undefined, fallback?: string, map = 'blues'): Colorer {
  const th = ctx.theme;
  const base = fallback ?? th.cat[0];
  map = seqMap(ctx, map, c?.kind === 'num' ? c : null);
  if (!c) return { of: () => base, legend: [], gradient: null, code: () => -1, focus: null };
  if (c.kind === 'cat') {
    const present = new Set<number>();
    for (let i = 0; i < ctx.rows.length; i++) {
      const v = c.data[ctx.rows[i]];
      if (v >= 0) present.add(v);
    }
    const codes = [...present].sort((a, b) => a - b);
    // fixed colours (dashboard-wide) first, then domain colours (fluids, lithology); the other
    // categories take the remaining slots in order
    const dom = domainColors(th, c.name, c.labels!);
    const fixed = dom || th.fixed?.[c.name] ? { ...dom, ...th.fixed?.[c.name] } : undefined;
    const color = new Map<number, string>();
    const used = new Set<string>();
    if (fixed) c.labels!.forEach((lab, code) => {
      if (fixed[lab]) color.set(code, fixed[lab]), used.add(fixed[lab]);
    });
    const free = th.cat.filter((css) => !used.has(css));
    const allCodes = c.labels!.map((_, i) => i).filter((k) => !color.has(k));
    // slots follow the column's label order (stable across filters) while it fits
    let k = 0;
    for (const code of c.labels!.length <= 8 ? allCodes : codes.filter((x) => !color.has(x))) {
      if (k < free.length) color.set(code, free[k++]);
    }
    // highlight: the named categories keep their colours (or take a free slot), the rest go grey
    const fc = focusCodes(th, c);
    if (fc) {
      for (const code of [...color.keys()]) if (!fc.has(code)) color.delete(code);
      const left = th.cat.filter((css) => ![...color.values()].includes(css));
      let q = 0;
      for (const code of [...fc].sort((a, b) => a - b)) if (!color.has(code) && q < left.length) color.set(code, left[q++]);
    }
    const legend: LegendItem[] = [];
    let other = false;
    for (const code of codes) {
      const css = color.get(code);
      if (css) legend.push({ label: c.labels![code], color: css });
      else other = true;
    }
    if (other) legend.push({ label: 'Other', color: th.other });
    return {
      of: (row) => {
        const v = c.data[row];
        return v >= 0 ? (color.get(v) ?? th.other) : th.other;
      },
      legend,
      gradient: null,
      code: (row) => c.data[row],
      focus: fc ? (row) => fc.has(c.data[row]) : null,
    };
  }
  const [lo, hi] = extent(c, ctx.rows);
  const span = hi - lo || 1;
  const t = (v: number) => 0.12 + 0.88 * ((v - lo) / span);
  return {
    of: (row) => {
      const v = c.data[row];
      return isNum(v) ? lutColor(map, t(v)) : th.other;
    },
    legend: [],
    gradient: { title: c.title, lo, hi, map, fmt: c.kind === 'date' ? fmonth : fnum },
    code: () => -1,
    focus: null,
  };
}

// --------------------------------------------------------- hit and selection
/** Screen positions of drawn points, for hover and marking. */
export class Points {
  xs: Float32Array;
  ys: Float32Array;
  rows: Int32Array;
  n = 0;
  constructor(cap: number) {
    this.xs = new Float32Array(cap);
    this.ys = new Float32Array(cap);
    this.rows = new Int32Array(cap);
  }
  push(x: number, y: number, row: number) {
    if (this.n >= this.xs.length) return;
    this.xs[this.n] = x;
    this.ys[this.n] = y;
    this.rows[this.n++] = row;
  }
  reset() {
    this.n = 0;
  }
  nearest(x: number, y: number, r = 8): number {
    let best = -1, bd = r * r;
    for (let i = 0; i < this.n; i++) {
      const dx = this.xs[i] - x, dy = this.ys[i] - y;
      const d = dx * dx + dy * dy;
      if (d <= bd) {
        bd = d;
        best = i;
      }
    }
    return best;
  }
  select(sel: Selection): number[] {
    const out: number[] = [];
    if (sel.kind === 'rect') {
      const x0 = Math.min(sel.x0, sel.x1), x1 = Math.max(sel.x0, sel.x1);
      const y0 = Math.min(sel.y0, sel.y1), y1 = Math.max(sel.y0, sel.y1);
      for (let i = 0; i < this.n; i++) {
        const x = this.xs[i], y = this.ys[i];
        if (x >= x0 && x <= x1 && y >= y0 && y <= y1) out.push(this.rows[i]);
      }
    } else {
      for (let i = 0; i < this.n; i++) if (inPoly(this.xs[i], this.ys[i], sel.pts)) out.push(this.rows[i]);
    }
    return out;
  }
}

export function inPoly(x: number, y: number, pts: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i], [xj, yj] = pts[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Boxes drawn (bars, cells): hover and marking by containment. */
export class Boxes {
  items: { x: number; y: number; w: number; h: number; rows: ArrayLike<number>; hit: () => Hit }[] = [];
  reset() {
    this.items = [];
  }
  add(x: number, y: number, w: number, h: number, rows: ArrayLike<number>, hit: () => Hit) {
    this.items.push({ x: Math.min(x, x + w), y: Math.min(y, y + h), w: Math.abs(w), h: Math.abs(h), rows, hit });
  }
  at(x: number, y: number) {
    for (let i = this.items.length - 1; i >= 0; i--) {
      const b = this.items[i];
      if (x >= b.x - 1 && x <= b.x + b.w + 1 && y >= b.y - 1 && y <= b.y + b.h + 1) return b;
    }
    return null;
  }
  select(sel: Selection): number[] {
    const out: number[] = [];
    for (const b of this.items) {
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2;
      const ok = sel.kind === 'rect'
        ? cx >= Math.min(sel.x0, sel.x1) && cx <= Math.max(sel.x0, sel.x1) && cy >= Math.min(sel.y0, sel.y1) && cy <= Math.max(sel.y0, sel.y1)
        : inPoly(cx, cy, sel.pts);
      if (ok) for (let i = 0; i < b.rows.length; i++) out.push(b.rows[i]);
    }
    return out;
  }
}

/** rows of ctx having finite values in every given column */
export function validRows(rows: Int32Array, ...cols: (Column | undefined)[]): Int32Array {
  const use = cols.filter((c): c is Column => !!c);
  if (!use.length) return rows;
  const out = new Int32Array(rows.length);
  let k = 0;
  outer: for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    for (const c of use) {
      const v = c.data[r];
      if (c.kind === 'cat' ? v < 0 : !isNum(v)) continue outer;
    }
    out[k++] = r;
  }
  return out.subarray(0, k);
}

/** the empty-state message the plot being drawn showed (drawModel returns it; render lists such tiles) */
let shown: string | null = null;

/** Draw a message centred (empty states inside a plot); report false for one panel of several */
export function message(g: CanvasRenderingContext2D, w: number, h: number, th: ChartTheme, s: string, report = true) {
  if (report) shown = s;
  g.font = FONT;
  g.fillStyle = th.ink2;
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  g.fillText(s, w / 2, h / 2);
}

export const need = (msg: string) => ({ draw() {}, empty: msg });

/** Rows split by a category column (series), in label order; [-1, rows] when none */
export function seriesOf(rows: Int32Array, c: Column | undefined): [number, Int32Array][] {
  if (!c || c.kind !== 'cat') return [[-1, rows]];
  const buckets = new Map<number, number[]>();
  for (let i = 0; i < rows.length; i++) {
    const k = c.data[rows[i]];
    if (k < 0) continue;
    let a = buckets.get(k);
    if (!a) buckets.set(k, (a = []));
    a.push(rows[i]);
  }
  return [...buckets.entries()].sort((a, b) => a[0] - b[0]).map(([k, a]) => [k, Int32Array.from(a)]);
}

/** sort rows by a column's value */
export function sortRows(rows: Int32Array, c: Column): Int32Array {
  const out = Int32Array.from(rows);
  const d = c.data;
  out.sort((a, b) => d[a] - d[b]);
  return out;
}

export function isMarked(m: Uint8Array | null, row: number): boolean {
  return !!m && m[row] === 1;
}
