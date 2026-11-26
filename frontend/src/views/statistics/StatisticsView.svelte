<!--
  Statistics: univariate and bivariate statistics of the filtered log samples per zone / well /
  facies - the numbers needed to set up property distributions for a reservoir model.

  One control row (primary curve, group-by, weighting, axis) drives the distribution, summary and
  box-plot cards; the crossplot, correlation matrix and zone table carry their own pickers.
  Everything is scoped by the global filter.

  Linked views: the distribution, raincloud and crossplot are the kit's brushable plots
  ($lib/plots) - brushing one marks those samples in every view, and each shows the marked
  subset against the whole (docs/linked-views.md).
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { marking } from '$lib/state/marking.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import { PERF } from '$lib/perf';
  import type { StatisticsResult } from '$lib/api/types.stats';
  import type { FilterIntervals } from '$lib/api/types.quality';
  import { histogramQueries } from '$lib/plots/queries.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Select from '$lib/ui/Select.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import { st, continuousCurves, discreteCurves, primaryLog, isLogCurve } from './shared.svelte';
  import DistributionCard from './DistributionCard.svelte';
  import SummaryCard from './SummaryCard.svelte';
  import RaincloudCard from './RaincloudCard.svelte';
  import CrossplotCard from './CrossplotCard.svelte';
  import CorrelationCard from './CorrelationCard.svelte';
  import ZoneTableCard from './ZoneTableCard.svelte';

  $effect.pre(() => st.ensureDefaults());

  const s = $derived(project.summary!);
  const info = $derived(project.curve(st.curve));
  const discrete = $derived(info?.kind === 'discrete');

  const curveOptions = $derived([
    ...continuousCurves().map((c) => ({ value: c.name, label: c.unit ? `${c.name} · ${c.unit}` : c.name })),
    ...discreteCurves().map((c) => ({ value: c.name, label: `${c.name} · discrete` })),
  ]);
  const groupOptions = $derived([
    { value: 'none', label: 'No grouping' },
    ...(s.zones.length ? [{ value: 'zone', label: 'Zone' }] : []),
    { value: 'well', label: 'Well' },
    ...discreteCurves()
      .filter((c) => c.name !== st.curve)
      .map((c) => ({ value: c.name, label: c.name })),
  ]);
  // a discrete primary cannot be grouped by itself
  $effect(() => {
    if (st.groupBy !== 'none' && !groupOptions.some((o) => o.value === st.groupBy)) st.groupBy = s.zones.length ? 'zone' : 'none';
  });

  const log = $derived(primaryLog());

  // the histogram, and - while something is marked - the marked subset on the same bins
  const hq = histogramQueries(() =>
    st.curve ? { curve: st.curve, groupBy: st.groupBy, weighted: true, ...(discrete ? {} : { log }), filter: filter.value } : null,
  );
  const hist = hq.base;
  const stats = createQuery<StatisticsResult>(() =>
    st.curve && !discrete
      ? { method: 'statistics', params: { curves: [st.curve], groupBy: st.groupBy, weighted: true, filter: filter.value } }
      : null,
  );

  /** the same summary for the marked subset (linked views): the filter narrowed to the marking */
  const markedStats = createQuery<StatisticsResult>(
    () =>
      st.curve && !discrete && marking.value
        ? { method: 'statistics', params: { curves: [st.curve], groupBy: 'none', weighted: true, filter: marking.keepFilter(filter.value) } }
        : null,
    { debounceMs: PERF.markingDebounceMs },
  );
  const markedSummary = $derived(marking.active && markedStats.data?.curves[0]?.name === st.curve ? markedStats.data : null);

  // headline numbers for the control row
  const head = $derived.by(() => {
    const h = hist.data;
    if (!h || h.curve !== st.curve) return null;
    if (h.kind === 'continuous') return { n: h.overall.stats.n, weight: h.overall.stats.weight, missing: h.overall.stats.nMissing };
    return { n: h.overall.nTotal, weight: h.overall.weights.reduce((a, b) => a + b, 0), missing: h.overall.nMissing };
  });

  let crossplotEl = $state<HTMLDivElement>();
  function sendPair(x: string, y: string) {
    st.xCurve = x;
    st.yCurve = y;
    st.logX = isLogCurve(x);
    st.logY = isLogCurve(y);
    crossplotEl?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  // wells that contribute a sample of the curve (subtitles say "8 of 9 wells")
  const contrib = createQuery<FilterIntervals>(() =>
    st.curve && filter.activeWells.length ? { method: 'filter_intervals', params: { filter: filter.value, wells: filter.activeWells, curve: st.curve } } : null,
  );
  $effect(() => {
    st.contributing = contrib.data ? contrib.data.wells.filter((w) => w.nPass > 0).length : null;
  });
</script>

<div class="view-page">
  <div class="controls" role="toolbar" aria-label="Statistics controls">
    <Select label="Curve" bind:value={st.curve} options={curveOptions} width="200px" />
    <Select label="Group by" bind:value={st.groupBy} options={groupOptions} width="150px" />
    {#if !discrete}
      <div class="field">
        <span class="lbl">Axis</span>
        <Segmented
          label="Axis scale"
          size="sm"
          bind:value={st.axis}
          options={[
            { value: 'auto', label: `Auto (${isLogCurve(st.curve) ? 'log' : 'linear'})` },
            { value: 'linear', label: 'Linear' },
            { value: 'log', label: 'Log' },
          ]}
        />
      </div>
    {/if}
    <!-- the ONE weighting of the app (the filter's): set here or in the filter bar, every view follows (UX-08) -->
    <div class="field">
      <span class="lbl">Weight</span>
      <Segmented label="Weighting (global)" size="sm" bind:value={filter.weighting}
        options={[{ value: 'md', label: 'MD' }, { value: 'tvd', label: 'TVD' }, { value: 'equal', label: 'Equal' }]} />
    </div>
    <ZoneChips compact label="" />
    <div class="spacer"></div>
    {#if head}
      <p class="head-n">
        <strong>{fmt.int(head.n)}</strong> samples with {st.curve}
        <span class="sep">·</span>{filter.weighting === 'equal' ? `${fmt.int(head.weight)} (count)` : fmt.metres(head.weight)}
        {#if head.missing}<span class="sep">·</span>{fmt.int(head.missing)} without a value{/if}
      </p>
    {/if}
  </div>

  <div class="view-grid">
    <div class="span-7">
      <RaincloudCard curve={st.curve} {discrete} {log} />
    </div>
    <div class="span-5">
      <DistributionCard query={hist} marked={hq.marked} curve={st.curve} />
    </div>
    <div class="span-12">
      <SummaryCard {stats} {hist} curve={st.curve} {discrete} {log} groupBy={st.groupBy} marked={markedSummary} />
    </div>
    <div class="span-7" bind:this={crossplotEl}>
      <CrossplotCard />
    </div>
    <div class="span-5">
      <CorrelationCard onpick={sendPair} />
    </div>
    <div class="span-12">
      <ZoneTableCard />
    </div>
  </div>
</div>

<style>
  .controls {
    display: flex;
    align-items: center;
    gap: 16px;
    flex-wrap: wrap;
    min-height: 32px;
  }
  .field {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .lbl {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .spacer {
    flex: 1;
  }
  .head-n {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  .head-n strong {
    color: var(--ink);
    font-weight: 600;
  }
  .sep {
    margin: 0 6px;
    color: var(--ink-3);
  }
</style>
