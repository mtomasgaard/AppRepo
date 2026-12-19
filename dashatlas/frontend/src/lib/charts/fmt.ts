/**
 * Number / unit formatters. Use these everywhere so numbers look the same in every
 * view (tables, tooltips, axes, stat tiles). All return '–' for null / NaN.
 *
 *   fmt.int(18240)            -> "18,240"
 *   fmt.compact(18240)        -> "18.2K"
 *   fmt.num(0.23456)          -> "0.235"   (3 significant-ish digits, sensible for logs)
 *   fmt.num(2563.4)           -> "2,563"
 *   fmt.fixed(0.2345, 2)      -> "0.23"
 *   fmt.pct(0.234)            -> "23.4%"   (input is a fraction)
 *   fmt.depth(2563.42)        -> "2,563.4 m"
 *   fmt.metres(12840)         -> "12,840 m"  (lengths, totals)
 *   fmt.coord(456123.4)       -> "456,123"  (map coordinates, no unit)
 *   fmt.unit(0.23, 'v/v')     -> "0.23 v/v"
 *   fmt.value(v, curveInfo)   -> formatted by the curve's magnitude + unit
 *   fmt.range(a, b, 'm')      -> "2,500 – 2,710 m"
 */
import { format } from 'd3-format';
type CurveInfo = { unit?: string | null; kind?: string; codes?: { code: number; name: string }[] | null };

export const DASH = '–';

const intF = format(',.0f');
const compactF = format('.3~s');
const pctF = format('.1%');

function ok(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Adaptive precision: ~3-4 significant digits, thousands separators, no exponent for normal ranges. */
function num(v: number | null | undefined): string {
  if (!ok(v)) return DASH;
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 1000) return intF(v);
  if (a >= 100) return format(',.1~f')(v);
  if (a >= 10) return format('.2~f')(v);
  if (a >= 0.01) return format('.3~f')(v);
  return format('.2~e')(v);
}

export const fmt = {
  num,
  int: (v: number | null | undefined) => (ok(v) ? intF(v) : DASH),
  /** 1,284 / 12.9K / 4.2M - for stat tiles and compact axis ticks */
  compact: (v: number | null | undefined) =>
    !ok(v) ? DASH : Math.abs(v) < 10_000 ? intF(v) : compactF(v).replace('G', 'B').replace('k', 'K'),
  fixed: (v: number | null | undefined, digits = 2) => (ok(v) ? format(`,.${digits}f`)(v) : DASH),
  /** fraction -> percent */
  pct: (v: number | null | undefined) => (ok(v) ? pctF(v) : DASH),
  /** depth with one decimal and unit */
  depth: (v: number | null | undefined) => (ok(v) ? `${format(',.1f')(v)} m` : DASH),
  /** length / thickness in whole metres */
  metres: (v: number | null | undefined) => (ok(v) ? `${intF(v)} m` : DASH),
  /** projected map coordinate */
  coord: (v: number | null | undefined) => (ok(v) ? intF(v) : DASH),
  /** angle in degrees */
  deg: (v: number | null | undefined) => (ok(v) ? `${format('.1f')(v)}°` : DASH),
  unit: (v: number | null | undefined, unit?: string | null) =>
    ok(v) ? (unit ? `${num(v)} ${unit}` : num(v)) : DASH,
  /** a curve value: discrete curves show the code label, continuous get the unit */
  value: (v: number | null | undefined, curve?: CurveInfo) => {
    if (!ok(v)) return DASH;
    if (curve?.kind === "discrete" && curve.codes) return curve.codes.find((c) => c.code === v)?.name ?? String(v);
    return curve?.unit ? `${num(v)} ${curve.unit}` : num(v);
  },
  range: (a: number | null | undefined, b: number | null | undefined, unit?: string) => {
    if (!ok(a) && !ok(b)) return DASH;
    const s = `${num(a)} – ${num(b)}`;
    return unit ? `${s} ${unit}` : s;
  },
  /** milliseconds -> "120 ms" / "1.4 s" */
  duration: (ms: number | null | undefined) =>
    !ok(ms) ? DASH : ms < 1000 ? `${Math.round(ms)} ms` : `${format('.2~f')(ms / 1000)} s`,
  /** "1 well" / "12 wells" */
  plural: (n: number, one: string, many = one + 's') => `${intF(n)} ${n === 1 ? one : many}`,
};

/** Axis-tick formatter: full numbers under 10,000, compact above (one style per axis). */
export function tickFormat(domainMax: number): (v: number) => string {
  return Math.abs(domainMax) >= 10_000 ? (v) => fmt.compact(v) : (v) => num(v);
}
