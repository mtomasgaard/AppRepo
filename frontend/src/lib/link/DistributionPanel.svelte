<!--
  Dock panel: the distribution of one curve under the global filter - histogram, CDF or
  raincloud (proportion bars for a discrete curve). Brushing it marks that value range (or
  code) in the view above; whatever is marked elsewhere is drawn against the whole.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { HistogramContinuousResult, HistogramDiscreteResult, RaincloudResult } from '$lib/api/types.stats';
  import { fmt } from '$lib/charts/fmt';
  import { continuousCurves, discreteCurves } from '$lib/plots/curves';
  import Histogram from '$lib/plots/Histogram.svelte';
  import Proportions from '$lib/plots/Proportions.svelte';
  import { histogramQueries } from '$lib/plots/queries.svelte';
  import Raincloud from '$lib/plots/Raincloud.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { dock } from './dock.svelte';
  import { marking } from '$lib/state/marking.svelte';

  /** height available to the panel, px */
  let { height }: { height: number } = $props();

  const info = $derived(project.curve(dock.curve));
  const discrete = $derived(info?.kind === 'discrete');
  const curveOptions = $derived([
    ...continuousCurves().map((c) => ({ value: c.name, label: c.unit ? `${c.name} · ${c.unit}` : c.name })),
    ...discreteCurves().map((c) => ({ value: c.name, label: `${c.name} · discrete` })),
  ]);
  const hasZones = $derived((project.summary?.zones.length ?? 0) > 0);
  const groupBy = $derived(dock.distGroup === 'zone' && hasZones ? 'zone' : 'none');
  const rain = $derived(dock.distKind === 'raincloud' && !discrete);

  const hq = histogramQueries(() =>
    dock.curve && !rain ? { curve: dock.curve, groupBy, weighted: true, filter: filter.value } : null,
  );
  const rc = createQuery<RaincloudResult>(() =>
    dock.curve && rain ? { method: 'raincloud', params: { curve: dock.curve, groupBy, maxPoints: 400, filter: filter.value } } : null,
  );
  const h = $derived(hq.base.data);
  const hc = $derived(h?.kind === 'continuous' && h.curve === dock.curve ? (h as HistogramContinuousResult) : null);
  const hd = $derived(h?.kind === 'discrete' && h.curve === dock.curve ? (h as HistogramDiscreteResult) : null);
  const rd = $derived(rc.data && rc.data.curve === dock.curve ? rc.data : null);
  const q = $derived(rain ? rc : hq.base);
  const n = $derived(rain ? rd?.overall.stats.n : hc ? hc.overall.stats.n : hd?.overall.nTotal);

  let panelW = $state(0);
  const narrow = $derived(panelW > 0 && panelW < 540);

  const HEAD = 34;
  /** plot height that fits: panel minus its header, the chart's own axis band and one foot line */
  const plotHeight = $derived(Math.max(70, height - HEAD - 12 - 38 - 26));
</script>

<section class="panel" style:height="{height}px" bind:clientWidth={panelW} aria-label="Distribution of {dock.curve}">
  <header>
    <Select label="Curve" hideLabel bind:value={dock.curve} options={curveOptions} width={narrow ? '112px' : '150px'} />
    {#if !discrete}
      {#if narrow}
        <Select label="Chart" hideLabel bind:value={dock.distKind} width="118px"
          options={[{ value: 'hist', label: 'Histogram' }, { value: 'cdf', label: 'CDF' }, { value: 'raincloud', label: 'Raincloud' }]} />
      {:else}
        <Segmented label="Chart" size="sm" bind:value={dock.distKind}
          options={[{ value: 'hist', label: 'Histogram' }, { value: 'cdf', label: 'CDF' }, { value: 'raincloud', label: 'Raincloud' }]} />
      {/if}
    {/if}
    {#if hasZones}
      <Segmented label="Grouping" size="sm" bind:value={dock.distGroup} options={[{ value: 'none', label: 'All' }, { value: 'zone', label: 'By zone' }]} />
    {/if}
    {#if marking.active && !rain && !discrete && dock.distKind === 'hist' && groupBy === 'none'}
      <button class="vs" class:on={dock.distCompare !== false} aria-pressed={dock.distCompare !== false} data-dist-compare
        title="Marked vs rest, each normalised to 100 % (automatic when the marked share is under 20 %); off: the marked share of every bar"
        onclick={() => (dock.distCompare = dock.distCompare === false ? true : false)}>vs rest</button>
    {/if}
    {#if !narrow}<span class="n num" class:stale={q.stale}>{n != null ? `n = ${fmt.int(n)}` : ''}</span>{/if}
  </header>
  <div class="body" class:stale={q.stale}>
    {#if q.error && !h && !rd}
      <ErrorNotice error={q.error} onretry={q.refetch} compact />
    {:else if n === 0}
      <EmptyState compact title="No {dock.curve} values in the current filter" icon="filter" />
    {:else if rain && rd}
      <Raincloud data={rd} compact />
    {:else if hc}
      <Histogram data={hc} marked={hq.marked} mode={dock.distKind === 'cdf' ? 'cdf' : 'hist'} layout="overlay" {plotHeight} compact compare={dock.distCompare} />
    {:else if hd}
      <Proportions data={hd} compact />
    {/if}
    <LoadingVeil show={q.loading && !h && !rd} />
  </div>
</section>

<style>
  .panel {
    flex: 1 1 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    padding: 0 12px;
  }
  header {
    flex: none;
    height: 34px;
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .n {
    margin-left: auto;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }
  .vs {
    height: 24px;
    padding: 0 8px;
    border-radius: 12px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-xs);
    cursor: pointer;
    white-space: nowrap;
  }
  .vs.on {
    border-color: var(--accent);
    color: var(--ink);
  }
  .n.stale {
    opacity: 0.55;
  }
  .body {
    flex: 1;
    min-height: 0;
    position: relative;
    overflow: hidden auto;
    transition: opacity 0.2s;
  }
  .body.stale {
    opacity: 0.6;
  }
</style>
