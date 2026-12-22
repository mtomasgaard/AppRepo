<!--
  Data table: virtualised rows (any row count), click a header to sort, click a row to mark it
  (Ctrl adds, Alt removes). Marked rows are tinted. Options: `bars` (numeric columns drawn as
  in-cell bars, scaled to the column's largest value in view) and `spark` ({dataset, key, x, y}:
  a trend column per row, joined on a shared category column such as well).
-->
<script lang="ts">
  import type { Widget } from '$lib/dash/model.svelte';
  import { data, markMode } from '$lib/data/store.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { cell, ensureFor, names, rowsOf } from './common';

  let { w }: { w: Widget } = $props();
  const RH = 24;
  const ds = $derived(w.dataset ?? '');
  const cols = $derived.by(() => {
    const want = names(w.bind?.columns);
    const all = data.columns(ds).map((c) => c.name);
    return want.length ? want.filter((n) => all.includes(n)) : all.slice(0, 14);
  });
  $effect(() => ensureFor(ds, cols, w.where));

  // in-cell bars: the bar columns' largest absolute value over the rows in view
  const barCols = $derived(new Set(Array.isArray(w.opts?.bars) ? (w.opts!.bars as string[]) : []));
  // sparkline: another dataset's y over x, per value of the key column
  interface Spark { dataset: string; key: string; x: string; y: string }
  const spark = $derived.by((): Spark | null => {
    const sp = w.opts?.spark as Partial<Spark> | undefined;
    return sp && sp.dataset && sp.key && sp.x && sp.y ? (sp as Spark) : null;
  });
  $effect(() => {
    if (spark) ensureFor(spark.dataset, [spark.key, spark.x, spark.y]);
    if (spark) ensureFor(ds, [spark.key], w.where);
  });
  const SW = 84, SH = 16;
  const sparkPaths = $derived.by(() => {
    void data.version;
    void data.filters;
    if (!spark) return null;
    const k = data.col(spark.dataset, spark.key), x = data.col(spark.dataset, spark.x), y = data.col(spark.dataset, spark.y);
    if (!k || !x || !y || k.kind !== 'cat') return null;
    const by = new Map<string, [number, number][]>();
    for (const r of data.rowsWhere(spark.dataset, undefined)) {
      const kv = k.data[r], xv = x.data[r], yv = y.data[r];
      if (kv < 0 || !Number.isFinite(xv) || !Number.isFinite(yv)) continue;
      const lab = k.labels![kv];
      let a = by.get(lab);
      if (!a) by.set(lab, (a = []));
      a.push([xv, yv]);
    }
    const [x0, x1] = [...by.values()].flat().reduce(([a, b], [xv]) => [Math.min(a, xv), Math.max(b, xv)], [Infinity, -Infinity]);
    const out = new Map<string, { d: string; ex: number; ey: number; last: number }>();
    for (const [lab, pts] of by) {
      pts.sort((a, b) => a[0] - b[0]);
      let lo = Infinity, hi = -Infinity;
      for (const [, yv] of pts) (lo = Math.min(lo, yv)), (hi = Math.max(hi, yv));
      const step = Math.max(1, Math.floor(pts.length / 80));
      const sx = (v: number) => 1 + ((v - x0) / (x1 - x0 || 1)) * (SW - 4);
      const sy = (v: number) => SH - 2 - ((v - Math.min(lo, 0)) / (hi - Math.min(lo, 0) || 1)) * (SH - 4);
      let d = '';
      for (let i = 0; i < pts.length; i += step) d += `${d ? 'L' : 'M'}${sx(pts[i][0]).toFixed(1)},${sy(pts[i][1]).toFixed(1)}`;
      const lp = pts[pts.length - 1];
      d += `L${sx(lp[0]).toFixed(1)},${sy(lp[1]).toFixed(1)}`;
      out.set(lab, { d, ex: sx(lp[0]), ey: sy(lp[1]), last: lp[1] });
    }
    return out;
  });
  const keyCol = $derived((void data.version, spark ? data.col(ds, spark.key) : undefined));

  let sort = $state<{ col: string; dir: 1 | -1 } | null>(null);
  let top = $state(0);
  let height = $state(300);

  const rows = $derived.by(() => {
    void data.version;
    const r = rowsOf(ds, !!w.limit, w.where);
    const s = sort;
    const c = s ? data.col(ds, s.col) : undefined;
    if (!s || !c) return r;
    const d = c.data;
    const lab = c.kind === 'cat' ? c.labels! : null;
    const out = Int32Array.from(r);
    out.sort((a, b) => {
      const va = d[a], vb = d[b];
      if (lab) return s.dir * ((va < 0 ? '' : lab[va]).localeCompare(vb < 0 ? '' : lab[vb], undefined, { numeric: true }));
      const fa = Number.isFinite(va), fb = Number.isFinite(vb);
      if (!fa || !fb) return fa ? -1 : fb ? 1 : 0;
      return s.dir * (va - vb);
    });
    return out;
  });
  const columns = $derived((void data.version, cols.map((n) => data.col(ds, n))));
  const barMax = $derived.by(() => {
    const out = new Map<string, number>();
    columns.forEach((c, j) => {
      if (!c || c.kind === 'cat' || !barCols.has(cols[j])) return;
      let m = 0;
      for (const r of rows) {
        const v = Math.abs(c.data[r]);
        if (Number.isFinite(v) && v > m) m = v;
      }
      if (m > 0) out.set(cols[j], m);
    });
    return out;
  });
  const barStyle = (n: string, v: number) => {
    const m = barMax.get(n);
    if (!m || !Number.isFinite(v)) return '';
    const pct = Math.max(0, Math.min(100, (Math.abs(v) / m) * 100));
    return `--bar:${pct.toFixed(1)}%`;
  };
  const marked = $derived(data.markedMask(ds));
  const first = $derived(Math.max(0, Math.floor(top / RH) - 4));
  const last = $derived(Math.min(rows.length, Math.ceil((top + height) / RH) + 4));
  const slice = $derived(Array.from(rows.subarray(first, last)));

  function sortBy(n: string) {
    sort = sort?.col === n ? (sort.dir === 1 ? { col: n, dir: -1 } : null) : { col: n, dir: 1 };
  }
</script>

<div class="tw" data-table>
  <div class="scroll" bind:clientHeight={height} onscroll={(e) => (top = (e.currentTarget as HTMLElement).scrollTop)}>
    <table style:--cols={cols.length}>
      <thead>
        <tr>
          {#each cols as n, j (n)}
            {@const c = columns[j]}
            <th class:num={c && c.kind !== 'cat'} aria-sort={sort?.col === n ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
              <button onclick={() => sortBy(n)}>{data.title(n, ds)}{#if c?.unit}<small> {c.unit}</small>{/if}{#if sort?.col === n}<i>{sort.dir === 1 ? '▲' : '▼'}</i>{/if}</button>
            </th>
          {/each}
          {#if spark}<th class="sp"><span>{data.title(spark.y, spark.dataset)} trend</span></th>{/if}
        </tr>
      </thead>
      <tbody>
        {#if first > 0}<tr class="pad" style:height="{first * RH}px"><td colspan={cols.length + (spark ? 1 : 0)}></td></tr>{/if}
        {#each slice as r (r)}
          <tr class:mk={marked?.[r] === 1} onclick={(e) => data.mark(ds, [r], markMode(e))}>
            {#each columns as c, j (cols[j])}
              {#if c && barMax.has(cols[j])}
                <td class="num bar" style={barStyle(cols[j], c.data[r])}>{cell(c, r)}</td>
              {:else}
                <td class:num={c && c.kind !== 'cat'}>{cell(c, r)}</td>
              {/if}
            {/each}
            {#if spark}
              {@const p = keyCol && keyCol.data[r] >= 0 ? sparkPaths?.get(keyCol.labels![keyCol.data[r]]) : undefined}
              <td class="sp">{#if p}<svg width={SW} height={SH} role="img" aria-label={`${data.title(spark.y, spark.dataset)} trend, last ${p.last.toFixed(0)}`}><path d={p.d} /><circle cx={p.ex} cy={p.ey} r="2" /></svg>{/if}</td>
            {/if}
          </tr>
        {/each}
        {#if last < rows.length}<tr class="pad" style:height="{(rows.length - last) * RH}px"><td colspan={cols.length + (spark ? 1 : 0)}></td></tr>{/if}
      </tbody>
    </table>
  </div>
  <div class="foot">{fmt.plural(rows.length, 'row')}{#if marked}<span> · {fmt.int(slice.length ? rows.reduce((n, r) => n + (marked[r] ?? 0), 0) : 0)} marked</span>{/if}</div>
</div>

<style>
  .tw {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
  }
  .scroll {
    flex: 1;
    min-height: 0;
    overflow: auto;
  }
  table {
    border-collapse: separate;
    border-spacing: 0;
    width: 100%;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  th {
    position: sticky;
    top: 0;
    background: var(--surface);
    z-index: 1;
    border-bottom: 1px solid var(--border-strong);
    padding: 0;
    text-align: left;
    white-space: nowrap;
  }
  th button {
    all: unset;
    cursor: pointer;
    display: block;
    box-sizing: border-box;
    width: 100%;
    padding: 4px 8px;
    font-weight: 600;
    color: var(--ink);
  }
  th.num button {
    text-align: right;
  }
  th small {
    color: var(--ink-3);
    font-weight: 400;
    margin-left: 4px;
  }
  th i {
    font-style: normal;
    font-size: 9px;
    margin-left: 4px;
    color: var(--ink-2);
  }
  td {
    height: 23px;
    padding: 0 8px;
    border-bottom: 1px solid var(--grid);
    white-space: nowrap;
    color: var(--ink-2);
    max-width: 220px;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  td.num {
    text-align: right;
  }
  /* in-cell bar: left-anchored behind the right-aligned number */
  td.bar {
    background: linear-gradient(to right, color-mix(in srgb, var(--accent) 24%, transparent) var(--bar, 0%), transparent var(--bar, 0%)) no-repeat;
    background-size: calc(100% - 66px) 12px; /* the track stops short of the number */
    background-position: 6px center;
    min-width: 120px;
    color: var(--ink);
  }
  td.sp {
    padding: 0 8px;
    width: 96px;
  }
  td.sp svg {
    display: block;
  }
  td.sp path {
    fill: none;
    stroke: var(--ink-2);
    stroke-width: 1.25;
    stroke-linejoin: round;
  }
  td.sp circle {
    fill: var(--accent);
  }
  th.sp span {
    display: block;
    padding: 4px 8px;
    font-weight: 600;
    color: var(--ink);
  }
  tbody tr:not(.pad) {
    cursor: pointer;
  }
  tbody tr:not(.pad):hover td {
    background: var(--surface-hover);
  }
  tr.mk td {
    background: var(--mark-wash);
    color: var(--ink);
  }
  tr.pad td {
    border: 0;
    padding: 0;
  }
  .foot {
    flex: none;
    font-size: var(--fs-xs);
    color: var(--ink-3);
    padding: 3px 10px;
    border-top: 1px solid var(--grid);
  }
</style>
