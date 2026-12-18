/**
 * Axis scales and small drawing helpers shared by the kit's plots (histogram, raincloud,
 * crossplot) and by views that draw their own SVG charts.
 */
import { scaleLinear, scaleLog } from 'd3-scale';
import { fmt, tickFormat } from '$lib/charts/fmt';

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
  const lo = Math.min(d0, d1);
  const hi = Math.max(d0, d1);
  const ticks = s.ticks(nTicks).filter((t) => t >= lo && t <= hi);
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

/** A brushed value rounded to what a person would type (4 significant digits). */
export function tidy(v: number): number {
  return Number.isFinite(v) ? +v.toPrecision(4) : v;
}
