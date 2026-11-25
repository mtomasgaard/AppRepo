<!--
  Data spacing (collapsible): nearest-neighbour distances and the pairwise-distance histogram
  of the wells' zone locations - which lateral scales the wells can actually resolve.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import type { ApiCallError } from '$lib/api/client';
  import type { WellSpacingResult } from '$lib/api/types.spatial';
  import { fmt } from '$lib/charts/fmt';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import { settings } from './mapState.svelte';

  interface Props {
    data: WellSpacingResult | undefined;
    stale: boolean;
    error: ApiCallError | null;
  }
  let { data, stale, error }: Props = $props();

  const bins = $derived(
    data ? data.pairwise.counts.map((c, i) => ({ x0: data.pairwise.edges[i], x1: data.pairwise.edges[i + 1], count: c })) : [],
  );
  const columns = [
    { key: 'well', label: 'Well' },
    { key: 'nearestDistance', label: 'Nearest well', unit: 'm', format: (v: unknown) => fmt.int(v as number) },
  ];
</script>

<Card
  title="Data spacing"
  subtitle={data ? `${data.basis} · n = ${fmt.plural(data.n, 'well')} · median nearest ${fmt.metres(data.nearest.median)}` : 'Well spacing'}
  {stale}
>
  {#snippet actions()}
    <IconButton icon={settings.spacingOpen ? 'chevronDown' : 'chevronRight'} label={settings.spacingOpen ? 'Collapse' : 'Expand'}
      pressed={settings.spacingOpen} onclick={() => (settings.spacingOpen = !settings.spacingOpen)} />
  {/snippet}
  {#snippet table()}
    <DataTable rows={data?.wells ?? []} {columns} rowKey="well" dense maxHeight="260px" exportName="map-well-spacing" />
  {/snippet}
  {#if error}
    <ErrorNotice {error} compact />
  {:else if data && settings.spacingOpen}
    <dl class="kv">
      <dt>Nearest neighbour</dt><dd>P10 {fmt.metres(data.nearest.p10)} · median {fmt.metres(data.nearest.median)} · P90 {fmt.metres(data.nearest.p90)}</dd>
      <dt>Convex hull</dt><dd>{fmt.num(data.hullAreaKm2)} km²{data.wellsPerKm2 != null ? ` · ${fmt.num(data.wellsPerKm2)} wells/km²` : ''}</dd>
      <dt>Pairs</dt><dd>{fmt.int(data.pairwise.nPairs)}, up to {fmt.metres(data.pairwise.max)} apart</dd>
    </dl>
    {#if bins.length}
      <PlotFigure
        height={150}
        label="Histogram of distances between well pairs"
        plot={(ctx) => ({
          marginLeft: 36,
          x: { label: 'Distance between wells (m)', tickFormat: (v: number) => fmt.compact(v), ticks: 4 },
          y: { label: 'Pairs', grid: true, ticks: 3 },
          marks: [
            Plot.rectY(bins, { x1: 'x0', x2: 'x1', y: 'count', fill: ctx.theme.cat[0], insetLeft: 1, insetRight: 1, rx: 2 }),
            Plot.ruleY([0], { stroke: ctx.theme.axis }),
            Plot.tip(bins, Plot.pointerX({ x1: 'x0', x2: 'x1', y: 'count',
              title: (b: { x0: number; x1: number; count: number }) => `${fmt.int(b.x0)}–${fmt.int(b.x1)} m\n${fmt.plural(b.count, 'pair')}` })),
          ],
        })}
      />
      <p class="note">Lags shorter than the nearest-neighbour distances are not sampled laterally: variogram ranges and map detail below that scale come from the model, not the data.</p>
    {/if}
  {/if}
</Card>

<style>
  .kv {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 4px 12px;
    margin: 0 0 8px;
    font-size: var(--fs-sm);
  }
  dt {
    color: var(--ink-2);
  }
  dd {
    margin: 0;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    margin-top: 4px;
  }
</style>
