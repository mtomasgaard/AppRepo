<!--
  Data table: virtualised rows (any row count), click a header to sort, click a row to mark it
  (Ctrl adds, Alt removes). Marked rows are tinted.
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
              <button onclick={() => sortBy(n)}>{n}{#if c?.unit}<small> {c.unit}</small>{/if}{#if sort?.col === n}<i>{sort.dir === 1 ? '▲' : '▼'}</i>{/if}</button>
            </th>
          {/each}
        </tr>
      </thead>
      <tbody>
        {#if first > 0}<tr class="pad" style:height="{first * RH}px"><td colspan={cols.length}></td></tr>{/if}
        {#each slice as r (r)}
          <tr class:mk={marked?.[r] === 1} onclick={(e) => data.mark(ds, [r], markMode(e))}>
            {#each columns as c, j (cols[j])}
              <td class:num={c && c.kind !== 'cat'}>{cell(c, r)}</td>
            {/each}
          </tr>
        {/each}
        {#if last < rows.length}<tr class="pad" style:height="{(rows.length - last) * RH}px"><td colspan={cols.length}></td></tr>{/if}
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
