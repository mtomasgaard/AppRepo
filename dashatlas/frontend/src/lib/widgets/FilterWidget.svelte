<!--
  Filter panel. Category columns get a checklist with row counts, numeric and date columns a
  range slider. Filters are shared by column name: every widget on every page whose dataset has
  that column follows them.
-->
<script lang="ts">
  import type { Widget } from '$lib/dash/model.svelte';
  import { data, type Filter } from '$lib/data/store.svelte';
  import type { Column } from '$lib/data/types';
  import { fmt } from '$lib/charts/fmt';
  import { fdate, fnum } from '$lib/plots/kit';
  import RangeSlider from '$lib/ui/RangeSlider.svelte';
  import { ensureFor, names } from './common';

  let { w }: { w: Widget } = $props();
  const ds = $derived(w.dataset ?? '');
  const cols = $derived.by(() => {
    const want = names(w.bind?.columns);
    const metas = data.columns(ds);
    if (want.length) return want.filter((n) => metas.some((c) => c.name === n));
    return metas.filter((c) => c.kind === 'cat').slice(0, 3).map((c) => c.name);
  });
  $effect(() => ensureFor(ds, cols));

  const total = $derived(data.meta(ds)?.rows ?? 0);
  const passing = $derived(ds ? data.rows(ds).length : 0);
  let q = $state<Record<string, string>>({});

  function counts(c: Column): number[] {
    const n = new Array(c.labels!.length).fill(0);
    const d = c.data;
    for (let i = 0; i < d.length; i++) if (d[i] >= 0) n[d[i]]++;
    return n;
  }
  const filterOf = (n: string): Filter | undefined => data.filters.find((f) => f.col === n);

  function toggle(c: Column, lab: string, only = false) {
    const f = filterOf(c.name);
    const all = c.labels!;
    const cur = new Set(f?.kind === 'set' ? f.values : all);
    if (only) {
      cur.clear();
      cur.add(lab);
    } else if (cur.has(lab)) cur.delete(lab);
    else cur.add(lab);
    data.setFilter(cur.size === all.length ? null : { col: c.name, kind: 'set', values: all.filter((l) => cur.has(l)) }, c.name);
  }
  function range(c: Column, v: [number, number]) {
    const full = v[0] <= c.min && v[1] >= c.max;
    data.setFilter(full ? null : { col: c.name, kind: 'range', min: v[0], max: v[1] }, c.name);
  }
  function extent(c: Column): [number, number] {
    if (Number.isFinite(c.min) && Number.isFinite(c.max)) return [c.min, c.max];
    let lo = Infinity, hi = -Infinity;
    for (const v of c.data) if (Number.isFinite(v)) {
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    return [lo, hi];
  }
</script>

<div class="fw" data-filter>
  <div class="sum">{fmt.int(passing)} of {fmt.plural(total, 'row')}{#if data.filters.length}<button onclick={() => data.clearFilters()}>Reset all</button>{/if}</div>
  {#each cols as n (n)}
    {@const c = (void data.version, data.col(ds, n))}
    {@const f = filterOf(n)}
    {@const t = data.title(n, ds)}
    <section>
      <header><b>{t}</b>{#if f}<button onclick={() => data.setFilter(null, n)}>Reset</button>{/if}</header>
      {#if !c}
        <div class="muted">Loading</div>
      {:else if c.kind === 'cat'}
        {@const cnt = counts(c)}
        {@const sel = f?.kind === 'set' ? new Set(f.values) : null}
        {#if c.labels!.length > 10}
          <input class="q" type="search" placeholder="Find" aria-label="Find {t}" bind:value={q[n]} />
        {/if}
        <ul>
          {#each c.labels! as lab, k (lab)}
            {#if !q[n] || lab.toLowerCase().includes(q[n].toLowerCase())}
              <li>
                <label>
                  <input type="checkbox" checked={!sel || sel.has(lab)} onchange={() => toggle(c, lab)} />
                  <span class="l">{lab}</span>
                  <span class="n">{fmt.int(cnt[k])}</span>
                </label>
                <button class="only" onclick={() => toggle(c, lab, true)} title="Only {lab}">only</button>
              </li>
            {/if}
          {/each}
        </ul>
      {:else}
        {@const [lo, hi] = extent(c)}
        {@const v = f?.kind === 'range' ? ([f.min, f.max] as [number, number]) : ([lo, hi] as [number, number])}
        <RangeSlider label={t} hideLabel min={lo} max={hi} step={c.kind === 'date' ? 86_400_000 : (hi - lo) / 200 || 1} value={v} width="100%" format={c.kind === 'date' ? fdate : fnum} onchange={(r) => range(c, r)} />
      {/if}
    </section>
  {/each}
</div>

<style>
  .fw {
    position: absolute;
    inset: 0;
    overflow: auto;
    padding: 0 12px 10px;
    font-size: var(--fs-sm);
  }
  .sum {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    display: flex;
    gap: 8px;
    margin-bottom: 4px;
  }
  button {
    all: unset;
    cursor: pointer;
    color: var(--accent-ink);
    font-size: var(--fs-xs);
  }
  section {
    padding: 6px 0;
    border-top: 1px solid var(--grid);
  }
  header {
    display: flex;
    justify-content: space-between;
    margin-bottom: 4px;
    color: var(--ink);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  label {
    flex: 1;
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
    cursor: pointer;
    padding: 1px 0;
  }
  .l {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink);
  }
  .n {
    color: var(--ink-3);
    font-variant-numeric: tabular-nums;
    font-size: var(--fs-xs);
  }
  .only {
    opacity: 0;
    padding: 0 2px;
  }
  li:hover .only {
    opacity: 1;
  }
  .q {
    width: 100%;
    box-sizing: border-box;
    height: 24px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 0 6px;
    margin-bottom: 4px;
  }
  .muted {
    color: var(--ink-3);
  }
</style>
