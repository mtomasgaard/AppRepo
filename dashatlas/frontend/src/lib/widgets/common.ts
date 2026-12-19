/** Helpers shared by the non-plot widgets: aggregation, value formatting, light markdown. */
import { untrack } from 'svelte';
import { data } from '$lib/data/store.svelte';
import type { Column } from '$lib/data/types';
import { fdate, fnum } from '$lib/plots/kit';

export const AGGS = ['sum', 'mean', 'max', 'min', 'count', 'median', 'last'] as const;
export type Agg = (typeof AGGS)[number];

/** aggregate `c` over `rows` (count works without a column) */
export function aggregate(c: Column | undefined, rows: ArrayLike<number>, agg: Agg | string): number {
  if (agg === 'count' || !c) return rows.length;
  const d = c.data;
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
  return Number.isFinite(v) ? fnum(v) : '';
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


/** load `cols` of `ds` plus what its filters and the marking link need (call inside an $effect) */
export function ensureFor(ds: string | undefined, cols: string[]) {
  if (!ds || !data.meta(ds)) return;
  const jobs: [string, string[]][] = [[ds, [...cols, ...data.filterColumns(ds)]]];
  for (const [d, c] of data.markingNeeds(ds)) jobs.push([d, [c]]);
  untrack(() => jobs.forEach(([d, n]) => void data.ensure(d, n.filter((x) => !!x))));
}

/** filtered rows of `ds`, optionally only the marked ones */
export function rowsOf(ds: string, limit = false): Int32Array {
  let rows = data.rows(ds);
  if (limit) {
    const m = data.markedMask(ds);
    rows = m ? rows.filter((r) => m[r] === 1) : new Int32Array(0);
  }
  return rows;
}
