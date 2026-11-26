<!--
  Distribution of the primary curve: the kit's brushable Histogram (continuous: histogram or
  CDF; single, small multiples or overlay) or Proportions (discrete: code shares per group),
  with this view's controls, notes and table. Dragging along the value axis marks that range
  in every view; the marked subset is drawn against the whole.
-->
<script lang="ts">
  import type { Query } from '$lib/api/query.svelte';
  import type { HistogramContinuousResult, HistogramDiscreteResult, HistogramResult } from '$lib/api/types.stats';
  import { codeColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Histogram from '$lib/plots/Histogram.svelte';
  import Proportions from '$lib/plots/Proportions.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import { st, scopeText, weightText, MIN_N } from './shared.svelte';

  interface Props {
    query: Query<HistogramResult>;
    /** the marked subset on the same bins (null when nothing is marked) */
    marked: HistogramContinuousResult | null;
    curve: string;
  }
  let { query, marked, curve }: Props = $props();

  const h = $derived(query.data);
  const hc = $derived(h?.kind === 'continuous' ? (h as HistogramContinuousResult) : null);
  const hd = $derived(h?.kind === 'discrete' ? (h as HistogramDiscreteResult) : null);

  const facets = $derived(hc ? (hc.groupBy === 'none' ? [hc.overall] : hc.groups) : []);
  const canOverlay = $derived(!!hc && hc.groupBy !== 'none' && hc.groupBy !== 'well' && facets.length >= 2 && facets.length <= 4);
  const mode = $derived(st.distMode);

  const subtitle = $derived.by(() => {
    const parts = [scopeText()];
    if (h) parts.push(weightText(h.weighted));
    if (hc?.log) parts.push('log bins');
    return parts.join(' · ');
  });

  // ----------------------------------------------------------------- table
  const dRows = $derived(hd ? (hd.groupBy === 'none' ? [hd.overall] : [hd.overall, ...hd.groups]) : []);
  const tableRows = $derived.by(() => {
    if (hc) {
      return hc.edges.slice(0, -1).map((e0, i) => {
        const row: Record<string, number> = { lo: e0, hi: hc.edges[i + 1] };
        facets.forEach((f, k) => {
          row[`f${k}`] = f.fraction[i];
          row[`n${k}`] = f.counts[i];
        });
        return row;
      });
    }
    if (hd) {
      return dRows.flatMap((r) =>
        hd.codes.map((c, j) => ({ key: `${r.key}|${c.code}`, group: r.label, code: c.name, fraction: r.fraction[j], weight: r.weights[j], n: r.n[j] })),
      );
    }
    return [];
  });
  const tableCols = $derived.by(() => {
    if (hc) {
      const u = hc.unit;
      return [
        { key: 'lo', label: 'Bin from', unit: u },
        { key: 'hi', label: 'Bin to', unit: u },
        ...facets.flatMap((f, k) => [
          { key: `f${k}`, label: facets.length > 1 ? f.label : 'Fraction', unit: '%', format: (v: unknown) => fmt.pct(v as number) },
          { key: `n${k}`, label: 'n', format: (v: unknown) => fmt.int(v as number) },
        ]),
      ];
    }
    return [
      { key: 'group', label: 'Group' },
      { key: 'code', label: hd?.curve ?? 'Code', swatch: (r: Record<string, unknown>) => (hd ? codeColor(hd.curve, hd.codes.find((c) => c.name === r.code)?.code ?? -1) : null) },
      { key: 'fraction', label: 'Proportion', unit: '%', format: (v: unknown) => fmt.pct(v as number) },
      { key: 'weight', label: hd?.weighted ? 'Thickness' : 'Samples', unit: hd?.weighted ? 'm' : '' },
      { key: 'n', label: 'n', format: (v: unknown) => fmt.int(v as number) },
    ];
  });

  const notes = $derived.by(() => {
    const out: string[] = [];
    if (hc) {
      const o = hc.overall;
      const outside = o.fractionBelow + o.fractionAbove;
      if (outside > 0.0005) out.push(`${fmt.pct(outside)} of the ${hc.weighted ? 'thickness' : 'samples'} lies beyond the axis range (extreme tails trimmed)`);
      if (o.nNonPositive) out.push(`${fmt.plural(o.nNonPositive, 'sample')} ≤ 0 not shown on the log axis`);
      const thin = facets.filter((f) => f.stats.n < MIN_N).map((f) => f.label);
      if (thin.length) out.push(`fewer than ${MIN_N} samples: ${thin.join(', ')}`);
    }
    if (h && h.groupBy !== 'none' && h.nUngrouped) out.push(`${fmt.plural(h.nUngrouped, 'sample')} outside every group (in “All” only)`);
    if (hd && hd.overall.nMissing) out.push(`${fmt.plural(hd.overall.nMissing, 'sample')} without a ${hd.curve} code`);
    return out;
  });

  const empty = $derived(!!h && (hc ? hc.overall.stats.n === 0 : hd ? hd.overall.nTotal === 0 : false));
</script>

<Card title="Distribution · {curve}" {subtitle} stale={query.stale}>
  {#snippet actions()}
    {#if hc}
      {#if canOverlay && mode === 'hist'}
        <Segmented label="Group layout" size="sm" bind:value={st.distLayout} options={[{ value: 'multiples', label: 'Panels' }, { value: 'overlay', label: 'Overlay' }]} />
      {/if}
      <Segmented label="Chart" size="sm" bind:value={st.distMode} options={[{ value: 'hist', label: 'Histogram' }, { value: 'cdf', label: 'CDF' }]} />
    {/if}
  {/snippet}
  {#snippet table()}
    <DataTable rows={tableRows} columns={tableCols} maxHeight="420px" dense exportName="distribution-{curve}" />
  {/snippet}

  {#if query.error && !h}
    <ErrorNotice error={query.error} onretry={query.refetch} />
  {:else if empty}
    <EmptyState title="No {curve} values in the current selection" message="Widen the global filter (wells, zones, cutoffs) or pick another curve." icon="filter" />
  {:else if hc}
    <Histogram data={hc} {marked} {mode} layout={st.distLayout} />
  {:else if hd}
    <Proportions data={hd} />
  {/if}
  {#if notes.length}
    <div class="notes">{#each notes as n (n)}<span class="note">{n}</span>{/each}</div>
  {/if}
  <LoadingVeil show={query.loading && !h} />
</Card>

<style>
  .notes {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 14px;
    margin-top: 4px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
