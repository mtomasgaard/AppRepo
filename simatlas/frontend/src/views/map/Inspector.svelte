<!-- Right-hand panel of the map / 3D / section views: the picked cell's history and the picked well's rates. -->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SeriesResponse } from '$lib/api/types';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import { runColor, vectorColor, chartTheme } from '$lib/charts/colors';
  import IconButton from '$lib/ui/IconButton.svelte';
  import { pickStep } from '$lib/state/time';

  const runs = $derived(app.summary?.runs ?? []);
  const idxOf = (id: string | null) => Math.max(0, runs.findIndex((r) => r.id === id));
  const colQ = createQuery<{ cells: number; unit: string; agg: string; a: { t: Float64Array; v: Float32Array }; b?: { t: Float64Array; v: Float32Array } }>(
    () =>
      app.cell
        ? {
            method: 'column_history',
            params: {
              i: app.cell.i,
              j: app.cell.j,
              prop: app.prop,
              k0: app.k0,
              k1: app.k1,
              run: app.runA,
              agg: app.agg,
              runB: app.compare === 'run' ? app.runB : null,
            },
          }
        : null,
  );
  const cellSeries = $derived.by((): Series[] => {
    const d = colQ.data;
    if (!d) return [];
    const out: Series[] = [{ t: d.a.t, v: d.a.v, color: runColor(idxOf(app.runA)), label: app.run?.name ?? 'A', width: 2 }];
    if (d.b) out.push({ t: d.b.t, v: d.b.v, color: runColor(idxOf(app.runB)), label: app.runBInfo?.name ?? 'B', width: 1.6, dash: [5, 3] });
    return out;
  });

  const wellInfo = $derived(app.well);
  const runIds = $derived(app.compare === 'run' && app.runB ? [app.runA!, app.runB] : [app.runA!]);
  const wq = createQuery<SeriesResponse>(() =>
    wellInfo
      ? { method: 'series', params: { vectors: ['WOPR', 'WWCT', 'WGOR', 'WWIR', 'WBHP'].map((k) => `${k}:${wellInfo}`), runs: runIds } }
      : null,
  );
  function seriesFor(kw: string): Series[] {
    const d = wq.data;
    if (!d || !wellInfo) return [];
    const name = `${kw}:${wellInfo}`;
    const out: Series[] = [];
    runIds.forEach((rid, n) => {
      const r = d.runs[rid];
      const v = r?.vectors[name];
      if (v) out.push({ t: r.t, v: v.v, color: vectorColor(kw, idxOf(rid), runIds.length), label: runs.find((x) => x.id === rid)?.name ?? rid, width: n ? 1.4 : 1.8, dash: n ? [5, 3] : undefined });
    });
    const h = d.history[name];
    if (h) out.push({ t: h.t, v: h.v, color: chartTheme().ink2, label: 'history', dots: true });
    return out;
  }
  const panels = $derived.by(() => {
    if (!wq.data) return [];
    const have = (kw: string) => seriesFor(kw).some((s) => !s.dots && Array.from(s.v).some((x) => x !== 0));
    const list = ['WOPR', 'WWCT', 'WGOR', 'WWIR', 'WBHP'].filter(have);
    return list.slice(0, 4).map((kw) => ({ kw, series: seriesFor(kw), unit: wq.data!.units[`${kw}:${wellInfo}`] ?? '', label: wq.data!.labels[`${kw}:${wellInfo}`] ?? kw }));
  });
</script>

<svelte:window
  onkeydown={(e) => {
    // an open menu takes Esc first; a field keeps it
    if (e.key !== 'Escape' || e.defaultPrevented || (e.target as HTMLElement).closest?.('input, textarea, select')) return;
    app.well = null;
    app.cell = null;
  }}
/>

<aside class="insp">
  {#if app.cell}
    <section>
      <header>
        <strong>Cell {app.cell.i + 1}, {app.cell.j + 1}</strong>
        <span>K{app.k0 + 1}{app.k1 !== app.k0 ? `–${app.k1 + 1}` : ''}{colQ.data ? ` · ${colQ.data.agg}` : ''}</span>
        <IconButton icon="x" label="Close" size="sm" onclick={() => (app.cell = null)} />
      </header>
      {#if cellSeries.length}
        <LineChart series={cellSeries} height={150} compact title={app.propInfo?.label ?? app.prop} unit={colQ.data?.unit} cursorMs={app.dateMs}
          onpick={(ms) => pickStep(ms)} />
      {/if}
    </section>
  {/if}
  {#if wellInfo}
    <section>
      <header>
        <strong>{wellInfo}</strong>
        <span></span>
        <IconButton icon="x" label="Close" size="sm" onclick={() => (app.well = null)} />
      </header>
      {#each panels as p (p.kw)}
        <LineChart series={p.series} height={118} compact title={p.label} unit={p.unit} cursorMs={app.dateMs} onpick={(ms) => pickStep(ms)} />
      {/each}
    </section>
  {/if}
</aside>

<style>
  .insp {
    width: 320px;
    flex: none;
    border-left: 1px solid var(--border);
    background: var(--surface);
    overflow-y: auto;
    padding: 8px 10px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  header { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; font-size: 12px; }
  header span { color: var(--ink-2); flex: 1; }
  strong { font-size: 13px; }
</style>
