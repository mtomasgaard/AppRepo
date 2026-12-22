<!--
  Cross table: rows x columns of two category columns, each cell an aggregate of a value column
  (or the row count), shaded on the sequential ramp. Click a cell, row or column header to mark
  its rows (Ctrl adds, Alt removes).
-->
<script lang="ts">
  import type { Widget } from '$lib/dash/model.svelte';
  import { data, markMode } from '$lib/data/store.svelte';
  import { colormap, lutCss } from '$lib/charts/colors';
  import { midTitle } from '$lib/data/names';
  import { fnum } from '$lib/plots/kit';
  import { app } from '$lib/state/app.svelte';
  import { aggregate, ensureFor, rowsOf, type Agg } from './common';

  let { w }: { w: Widget } = $props();
  const MAX_R = 80, MAX_C = 24;
  const ds = $derived(w.dataset ?? '');
  const rName = $derived(typeof w.bind?.rows === 'string' ? w.bind.rows : '');
  const cName = $derived(typeof w.bind?.cols === 'string' ? w.bind.cols : '');
  const vName = $derived(typeof w.bind?.value === 'string' ? w.bind.value : '');
  const agg = $derived((w.opts?.agg as Agg) ?? (vName ? 'sum' : 'count'));
  $effect(() => ensureFor(ds, [rName, cName, vName], w.where));

  const table = $derived.by(() => {
    void data.version;
    const rc = data.col(ds, rName);
    const cc = cName ? data.col(ds, cName) : undefined;
    const vc = vName ? data.col(ds, vName) : undefined;
    if (!rc || rc.kind !== 'cat' || (cName && !cc) || (vName && !vc)) return null;
    const rows = rowsOf(ds, !!w.limit, w.where);
    const nc = cc?.labels?.length ?? 1;
    const cells = new Map<number, number[]>();
    for (let k = 0; k < rows.length; k++) {
      const r = rows[k];
      const i = rc.data[r];
      const j = cc ? cc.data[r] : 0;
      if (i < 0 || j < 0) continue;
      const key = i * nc + j;
      let l = cells.get(key);
      if (!l) cells.set(key, (l = []));
      l.push(r);
    }
    const ri = [...new Set([...cells.keys()].map((k) => Math.floor(k / nc)))].sort((a, b) => rc.labels![a].localeCompare(rc.labels![b], undefined, { numeric: true }));
    const ci = cc ? [...new Set([...cells.keys()].map((k) => k % nc))].sort((a, b) => cc.labels![a].localeCompare(cc.labels![b], undefined, { numeric: true })) : [0];
    const vals = new Map<number, number>();
    let lo = Infinity, hi = -Infinity;
    for (const [k, l] of cells) {
      const v = aggregate(vc, l, agg);
      vals.set(k, v);
      if (Number.isFinite(v)) {
        lo = Math.min(lo, v);
        hi = Math.max(hi, v);
      }
    }
    return { rc, cc, nc, ri: ri.slice(0, MAX_R), ci: ci.slice(0, MAX_C), moreR: Math.max(0, ri.length - MAX_R), moreC: Math.max(0, ci.length - MAX_C), cells, vals, lo, hi };
  });

  const lut = $derived((void app.theme, colormap('blues')));
  const marked = $derived(data.markedMask(ds));

  function shade(v: number | undefined) {
    const t = table;
    if (!t || v === undefined || !Number.isFinite(v)) return { bg: 'transparent', dark: false };
    const u = t.hi > t.lo ? (v - t.lo) / (t.hi - t.lo) : 0.5;
    const s = 0.08 + 0.82 * u;
    return { bg: lutCss(lut, app.theme === 'dark' ? 1 - s : s), dark: app.theme === 'dark' ? s < 0.55 : s > 0.55 };
  }
  function isMarked(l: number[] | undefined) {
    return !!(marked && l?.length && l.every((r) => marked[r] === 1));
  }
  function markRows(rs: number[], e: MouseEvent) {
    if (rs.length) data.mark(ds, rs, markMode(e));
  }
  const rowAll = (i: number) => (table ? table.ci.flatMap((j) => table.cells.get(i * table.nc + j) ?? []) : []);
  const colAll = (j: number) => (table ? table.ri.flatMap((i) => table.cells.get(i * table.nc + j) ?? []) : []);
</script>

<div class="ct" data-crosstab>
  {#if !table}
    <div class="msg" data-msg={rName ? 'No rows' : 'Bind a row category'}>{rName ? '' : 'Bind a row category'}</div>
  {:else}
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th class="corner">{data.title(rName, ds)}{cName ? ` / ${data.title(cName, ds)}` : ''}</th>
            {#each table.ci as j (j)}
              <th class="col"><button onclick={(e) => markRows(colAll(j), e)}>{table.cc ? table.cc.labels![j] : `${agg}${vName ? ` ${midTitle({ name: vName, title: data.title(vName, ds) })}` : ''}`}</button></th>
            {/each}
          </tr>
        </thead>
        <tbody>
          {#each table.ri as i (i)}
            <tr>
              <th class="row"><button onclick={(e) => markRows(rowAll(i), e)}>{table.rc.labels![i]}</button></th>
              {#each table.ci as j (j)}
                {@const k = i * table.nc + j}
                {@const v = table.vals.get(k)}
                {@const s = shade(v)}
                <td style:background={s.bg} class:dk={s.dark} class:mk={isMarked(table.cells.get(k))} onclick={(e) => markRows(table!.cells.get(k) ?? [], e)}>
                  {v === undefined ? '' : fnum(v)}
                </td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
      {#if table.moreR || table.moreC}<div class="more">{table.moreR ? `+${table.moreR} rows` : ''} {table.moreC ? `+${table.moreC} columns` : ''}</div>{/if}
    </div>
  {/if}
</div>

<style>
  .ct {
    position: absolute;
    inset: 0;
  }
  .scroll {
    position: absolute;
    inset: 0 0 0 0;
    overflow: auto;
    padding: 0 8px 8px;
  }
  table {
    border-collapse: separate;
    border-spacing: 2px;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  th {
    font-weight: 600;
    color: var(--ink-2);
    white-space: nowrap;
    background: var(--surface);
  }
  thead th {
    position: sticky;
    top: 0;
    z-index: 1;
  }
  th.row {
    position: sticky;
    left: 0;
    text-align: left;
  }
  th.corner {
    text-align: left;
    font-weight: 400;
    color: var(--ink-3);
    left: 0;
    z-index: 2;
    padding-right: 8px;
  }
  th button {
    all: unset;
    cursor: pointer;
    padding: 2px 6px;
    display: block;
  }
  th button:hover {
    color: var(--ink);
  }
  th.col button {
    text-align: right;
  }
  td {
    min-width: 54px;
    height: 24px;
    padding: 0 8px;
    text-align: right;
    color: var(--ink);
    border-radius: 3px;
    cursor: pointer;
    box-shadow: inset 0 0 0 1px var(--grid);
  }
  td.dk {
    color: var(--on-fill);
  }
  td.mk {
    box-shadow: inset 0 0 0 2px var(--mark);
  }
  td:hover {
    box-shadow: inset 0 0 0 2px var(--ink-3);
  }
  .more {
    font-size: var(--fs-xs);
    color: var(--ink-3);
    padding: 4px;
  }
  .msg {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
</style>
