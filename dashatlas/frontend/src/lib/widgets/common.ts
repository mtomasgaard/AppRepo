/** Helpers shared by the non-plot widgets: aggregation, value formatting, light markdown. */
import { untrack } from 'svelte';
import { data, type Filter } from '$lib/data/store.svelte';
import type { Column } from '$lib/data/types';
import { fdate, fnum, isYear } from '$lib/plots/kit';
import { fmt } from '$lib/charts/fmt';

export const AGGS = ['sum', 'mean', 'max', 'min', 'count', 'distinct', 'median', 'last'] as const;
export type Agg = (typeof AGGS)[number];

/** aggregate `c` over `rows` (count works without a column) */
export function aggregate(c: Column | undefined, rows: ArrayLike<number>, agg: Agg | string): number {
  if (agg === 'count' || !c) return rows.length;
  const d = c.data;
  if (agg === 'distinct') {
    const seen = new Set<number>();
    for (let k = 0; k < rows.length; k++) {
      const v = d[rows[k]];
      if (Number.isFinite(v) && (c.kind !== 'cat' || v >= 0)) seen.add(v);
    }
    return seen.size;
  }
  if (c.kind === 'cat') return Number.NaN; // only count and distinct mean something on categories
  let n = 0, s = 0, mx = -Infinity, mn = Infinity, last = Number.NaN;
  const vals: number[] = agg === 'median' ? [] : (null as unknown as number[]);
  for (let k = 0; k < rows.length; k++) {
    const v = d[rows[k]];
    if (!Number.isFinite(v)) continue;
    n++;
    s += v;
    if (v > mx) mx = v;
    if (v < mn) mn = v;
    last = v;
    if (vals) vals.push(v);
  }
  if (!n) return Number.NaN;
  if (agg === 'sum') return s;
  if (agg === 'mean') return s / n;
  if (agg === 'max') return mx;
  if (agg === 'min') return mn;
  if (agg === 'last') return last;
  vals.sort((a, b) => a - b);
  return n % 2 ? vals[(n - 1) / 2] : (vals[n / 2 - 1] + vals[n / 2]) / 2;
}

/** one cell of a column as text */
export function cell(c: Column | undefined, row: number): string {
  if (!c) return '';
  const v = c.data[row];
  if (c.kind === 'cat') return v >= 0 ? c.labels![v] : '';
  if (c.kind === 'date') return Number.isFinite(v) ? fdate(v) : '';
  return Number.isFinite(v) ? (isYear(c) ? String(Math.round(v)) : fnum(v)) : '';
}

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const inline = (s: string) =>
  esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/\*([^*]+)\*/g, '<i>$1</i>');

/** markdown subset -> html; the input is escaped first, so the result is safe to inject */
export function md(src: string): string {
  const out: string[] = [];
  let list: 'ul' | 'ol' | null = null;
  const close = () => {
    if (list) out.push(`</${list}>`);
    list = null;
  };
  for (const raw of src.split('\n')) {
    const line = raw.trimEnd();
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    const ul = /^\s*[-*]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+\.\s+(.*)$/.exec(line);
    if (h) {
      close();
      out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`);
    } else if (ul || ol) {
      const want = ul ? 'ul' : 'ol';
      if (list !== want) {
        close();
        out.push(`<${want}>`);
        list = want;
      }
      out.push(`<li>${inline((ul ?? ol)![1])}</li>`);
    } else if (!line.trim()) close();
    else {
      close();
      out.push(`<p>${inline(line)}</p>`);
    }
  }
  close();
  return out.join('');
}

/** names in a binding value */
export const names = (v: string | string[] | undefined): string[] => (Array.isArray(v) ? v : v ? [v] : []);


/** load `cols` of `ds` plus what its filters (shared and the tile's own `where`) and the marking link need (call inside an $effect) */
export function ensureFor(ds: string | undefined, cols: string[], where?: Filter[]) {
  if (!ds || !data.meta(ds)) return;
  const jobs: [string, string[]][] = [[ds, [...cols, ...data.filterColumns(ds), ...data.whereFor(ds, where).map((f) => f.col)]]];
  for (const [d, c] of data.markingNeeds(ds)) jobs.push([d, [c]]);
  untrack(() => jobs.forEach(([d, n]) => void data.ensure(d, n.filter((x) => !!x))));
}

/** filtered rows of `ds` (shared filters and the tile's own `where`), optionally only the marked ones */
export function rowsOf(ds: string, limit = false, where?: Filter[]): Int32Array {
  let rows = data.rowsWhere(ds, where);
  if (limit) {
    const m = data.markedMask(ds);
    rows = m ? rows.filter((r) => m[r] === 1) : new Int32Array(0);
  }
  return rows;
}

/** read an image file as a data URI (over 4 MB is refused: the dashboard file carries it) */
export function readImage(f: File, done: (uri: string) => void, fail: (msg: string) => void) {
  if (!f.type.startsWith('image/')) return fail('Not an image file');
  if (f.size > 4 * 1024 * 1024) return fail('Images up to 4 MB');
  const r = new FileReader();
  r.onload = () => done(String(r.result));
  r.onerror = () => fail('Could not read the file');
  r.readAsDataURL(f);
}

// ------------------------------------------------------------------ live text
/** `{{agg(column)}}`, `{{count()}}`, `{{all()}}`, `{{marked()}}` in text, with an optional format: `{{mean(PHIE) | pct}}` */
export const LIVE = /\{\{\s*([a-z]+)\s*\(\s*([^)]*?)\s*\)\s*(?:\|\s*([a-z0-9]+)\s*)?\}\}/gi;
/** number formats, the same names as the KPI `format` option */
export const NUM_FORMATS = ['auto', 'int', 'dec1', 'dec2', 'pct', 'compact'] as const;

/** a number in one of NUM_FORMATS (pct: a fraction shown as a percentage) */
export function formatNum(v: number, format = 'auto'): string {
  if (!Number.isFinite(v)) return '–';
  if (format === 'int') return Math.round(v).toLocaleString('en-US');
  if (format === 'dec1') return v.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  if (format === 'dec2') return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (format === 'pct') return fmt.pct(v);
  if (format === 'compact') return fmt.compact(v);
  return Math.abs(v) >= 10_000 ? fmt.compact(v) : fnum(v);
}
export const LIVE_FUNCS = ['sum', 'mean', 'median', 'min', 'max', 'last', 'count', 'distinct', 'all', 'marked'] as const;

/** columns that the live values of `src` read */
export function liveColumns(src: string): string[] {
  const out = new Set<string>();
  for (const m of src.matchAll(LIVE)) if (m[2]) out.add(m[2]);
  return [...out];
}

/** `src` with its live values filled in from the filtered rows of `ds` (marked only with `limit`) */
export function fillLive(src: string, ds: string | undefined, limit = false, where?: Filter[]): string {
  if (!src.includes('{{')) return src;
  return src.replace(LIVE, (_all, fn: string, name: string, form?: string) => {
    const f = fn.toLowerCase();
    const num = (v: number) => (form ? formatNum(v, form.toLowerCase()) : fnum(v));
    if (!ds || !data.meta(ds)) return '–';
    if (f === 'all') return num(data.meta(ds)!.rows);
    if (f === 'marked') {
      const m = data.markedMask(ds);
      let n = 0;
      if (m) for (let i = 0; i < m.length; i++) n += m[i];
      return num(n);
    }
    const rows = rowsOf(ds, limit, where);
    if (f === 'count' && !name) return num(rows.length);
    const c = data.col(ds, name);
    if (!c) return data.columnMeta(ds, name) ? '…' : `⚠ ${name}`;
    if (f === 'distinct' || (c.kind === 'cat' && f === 'count')) {
      const s = new Set<number>();
      for (let k = 0; k < rows.length; k++) if (c.data[rows[k]] >= 0) s.add(c.data[rows[k]]);
      return num(s.size);
    }
    if (c.kind === 'cat') return `⚠ ${f}(${name})`;
    const v = aggregate(c, rows, f);
    if (!Number.isFinite(v)) return '–';
    return c.kind === 'date' ? fdate(v) : num(v);
  });
}
