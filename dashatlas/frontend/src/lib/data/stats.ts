/** Numeric helpers for the plots: aggregation, quantiles, binning, fits, densities. */
import type { Column } from './types';

export type Agg = 'sum' | 'mean' | 'count' | 'min' | 'max' | 'median' | 'p10' | 'p90' | 'last' | 'first';
export const AGGS: [Agg, string][] = [
  ['sum', 'Sum'], ['mean', 'Mean'], ['count', 'Count'], ['min', 'Min'], ['max', 'Max'], ['median', 'Median'],
  ['p10', 'P10'], ['p90', 'P90'], ['first', 'First'], ['last', 'Last'],
];

export const isNum = (v: number) => v === v && v !== Infinity && v !== -Infinity;

/** values of `col` at `rows` (finite only) */
export function values(col: Column, rows: ArrayLike<number>): Float64Array {
  const out = new Float64Array(rows.length);
  let k = 0;
  const d = col.data;
  for (let i = 0; i < rows.length; i++) {
    const v = d[rows[i]];
    if (isNum(v)) out[k++] = v;
  }
  return out.subarray(0, k);
}

/** quantile of sorted values, linear interpolation; q in [0, 1] */
export function qSorted(s: ArrayLike<number>, q: number): number {
  if (!s.length) return Number.NaN;
  const x = (s.length - 1) * q;
  const i = Math.floor(x);
  const f = x - i;
  return i + 1 < s.length ? s[i] + (s[i + 1] - s[i]) * f : s[i];
}

export function sorted(v: Float64Array): Float64Array {
  return Float64Array.from(v).sort();
}

export function aggregate(vals: number[] | Float64Array, agg: Agg): number {
  const n = vals.length;
  if (agg === 'count') return n;
  if (!n) return Number.NaN;
  switch (agg) {
    case 'sum': {
      let s = 0;
      for (let i = 0; i < n; i++) s += vals[i];
      return s;
    }
    case 'mean': {
      let s = 0;
      for (let i = 0; i < n; i++) s += vals[i];
      return s / n;
    }
    case 'min': {
      let m = Infinity;
      for (let i = 0; i < n; i++) if (vals[i] < m) m = vals[i];
      return m;
    }
    case 'max': {
      let m = -Infinity;
      for (let i = 0; i < n; i++) if (vals[i] > m) m = vals[i];
      return m;
    }
    case 'first':
      return vals[0];
    case 'last':
      return vals[n - 1];
    default: {
      const s = Float64Array.from(vals).sort();
      return qSorted(s, agg === 'median' ? 0.5 : agg === 'p10' ? 0.1 : 0.9);
    }
  }
}

/** Group `rows` by a category column -> per code: values of `val` (or row counts when no val). */
export function groupBy(rows: ArrayLike<number>, key: Column, val?: Column): Map<number, number[]> {
  const out = new Map<number, number[]>();
  const kd = key.data;
  const vd = val?.data;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const k = kd[r];
    if (k < 0 || !(k === k)) continue;
    const v = vd ? vd[r] : 1;
    if (!isNum(v)) continue;
    let a = out.get(k);
    if (!a) out.set(k, (a = []));
    a.push(v);
  }
  return out;
}

/** Group rows by category code (rows themselves) */
export function rowsBy(rows: ArrayLike<number>, key: Column | undefined): Map<number, number[]> {
  const out = new Map<number, number[]>();
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const k = key ? key.data[r] : 0;
    if (k < 0) continue;
    let a = out.get(k);
    if (!a) out.set(k, (a = []));
    a.push(r);
  }
  return out;
}

export interface Bins {
  edges: number[];
  counts: number[];
}

export function binEdges(lo: number, hi: number, n: number, log = false): number[] {
  if (log) {
    const a = Math.log10(Math.max(lo, 1e-12));
    const b = Math.log10(Math.max(hi, lo * 10, 1e-11));
    return Array.from({ length: n + 1 }, (_, i) => Math.pow(10, a + ((b - a) * i) / n));
  }
  if (hi <= lo) hi = lo + 1;
  return Array.from({ length: n + 1 }, (_, i) => lo + ((hi - lo) * i) / n);
}

export function binIndex(edges: number[], v: number, log = false): number {
  const n = edges.length - 1;
  const a = log ? Math.log10(edges[0]) : edges[0];
  const b = log ? Math.log10(edges[n]) : edges[n];
  const x = log ? Math.log10(v) : v;
  if (!(x >= a && x <= b)) return -1;
  return Math.min(n - 1, Math.floor(((x - a) / (b - a)) * n));
}

/** Least squares y = a + b x; r2 */
export function linfit(xs: ArrayLike<number>, ys: ArrayLike<number>): { a: number; b: number; r2: number; n: number } {
  let n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0, syy = 0;
  for (let i = 0; i < xs.length; i++) {
    const x = xs[i], y = ys[i];
    if (!isNum(x) || !isNum(y)) continue;
    n++;
    sx += x;
    sy += y;
    sxx += x * x;
    sxy += x * y;
    syy += y * y;
  }
  const d = n * sxx - sx * sx;
  const b = d ? (n * sxy - sx * sy) / d : Number.NaN;
  const a = (sy - b * sx) / n;
  const r = Math.sqrt(Math.max(0, n * sxx - sx * sx) * Math.max(0, n * syy - sy * sy));
  const rr = r ? (n * sxy - sx * sy) / r : Number.NaN;
  return { a, b, r2: rr * rr, n };
}

export function pearson(xs: ArrayLike<number>, ys: ArrayLike<number>): number {
  const f = linfit(xs, ys);
  return Math.sign(f.b) * Math.sqrt(f.r2);
}

/** ranks (average for ties) of finite values; NaN stays NaN */
export function ranks(v: ArrayLike<number>): Float64Array {
  const idx = Array.from({ length: v.length }, (_, i) => i).filter((i) => isNum(v[i]));
  idx.sort((a, b) => v[a] - v[b]);
  const out = new Float64Array(v.length).fill(Number.NaN);
  for (let i = 0; i < idx.length; ) {
    let j = i;
    while (j + 1 < idx.length && v[idx[j + 1]] === v[idx[i]]) j++;
    const r = (i + j) / 2 + 1;
    for (let k = i; k <= j; k++) out[idx[k]] = r;
    i = j + 1;
  }
  return out;
}

export function spearman(xs: ArrayLike<number>, ys: ArrayLike<number>): number {
  return pearson(ranks(xs), ranks(ys));
}

/** Gaussian kernel density on `grid` (Silverman bandwidth) */
export function kde(s: Float64Array, grid: number[]): number[] {
  const n = s.length;
  if (n < 2) return grid.map(() => 0);
  let m = 0;
  for (const v of s) m += v;
  m /= n;
  let sd = 0;
  for (const v of s) sd += (v - m) ** 2;
  sd = Math.sqrt(sd / (n - 1));
  const iqr = qSorted(s, 0.75) - qSorted(s, 0.25);
  const h = 0.9 * Math.min(sd, iqr / 1.34 || sd) * Math.pow(n, -0.2) || 1;
  const step = Math.max(1, Math.floor(n / 4000)); // subsample very large sets
  return grid.map((g) => {
    let acc = 0;
    for (let i = 0; i < n; i += step) {
      const u = (g - s[i]) / h;
      acc += Math.exp(-0.5 * u * u);
    }
    return (acc * step) / (n * h * Math.sqrt(2 * Math.PI));
  });
}

/** inverse standard normal CDF (Acklam) */
export function probit(p: number): number {
  const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239];
  const b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572];
  const c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
  const d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416];
  const pl = 0.02425;
  if (p <= 0 || p >= 1) return Number.NaN;
  if (p < pl) {
    const q = Math.sqrt(-2 * Math.log(p));
    return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
  }
  if (p > 1 - pl) return -probit(1 - p);
  const q = p - 0.5;
  const r = q * q;
  return ((((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q) / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
}

/** Arps decline: q(t) = qi / (1 + b Di t)^(1/b); b = 0 exponential. Fit by grid search on b + log-linear LS. */
export function arpsFit(ts: number[], qs: number[]): { qi: number; di: number; b: number; rmse: number } | null {
  const pts = ts.map((t, i) => [t, qs[i]] as [number, number]).filter(([t, q]) => isNum(t) && q > 0);
  if (pts.length < 4) return null;
  const t0 = pts[0][0];
  let best: { qi: number; di: number; b: number; rmse: number } | null = null;
  for (let b = 0; b <= 1.0001; b += 0.05) {
    // for fixed b, ln q = ln qi - (1/b) ln(1 + b Di t): search Di on a log grid, qi by LS in log space
    for (let k = 0; k < 60; k++) {
      const di = 0.01 * Math.pow(10, (k / 59) * 2.3); // 0.01 .. 2 per year
      let sum = 0;
      const f = pts.map(([t]) => (b < 1e-6 ? -di * (t - t0) : (-1 / b) * Math.log(1 + b * di * (t - t0))));
      for (let i = 0; i < pts.length; i++) sum += Math.log(pts[i][1]) - f[i];
      const lnqi = sum / pts.length;
      let err = 0;
      for (let i = 0; i < pts.length; i++) err += (Math.log(pts[i][1]) - lnqi - f[i]) ** 2;
      const rmse = Math.sqrt(err / pts.length);
      if (!best || rmse < best.rmse) best = { qi: Math.exp(lnqi), di, b, rmse };
    }
  }
  return best;
}

export function arpsRate(fit: { qi: number; di: number; b: number }, dt: number): number {
  return fit.b < 1e-6 ? fit.qi * Math.exp(-fit.di * dt) : fit.qi / Math.pow(1 + fit.b * fit.di * dt, 1 / fit.b);
}
