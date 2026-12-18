<!--
  Well spacing in the zone: nearest-neighbour distance per well (ranked dots), the histogram of
  all well-pair distances with the current horizontal variogram's lag range overlaid as a
  bracket (which lags the wells can actually support), hull area and well density.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import { createQuery } from '$lib/api/query.svelte';
  import type { WellSpacingResult } from '$lib/api/types.spatial';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import StatTile from '$lib/ui/StatTile.svelte';
  import { sv } from './state.svelte';

  interface Props {
    zone: string | null;
  }
  let { zone }: Props = $props();

  const q = createQuery<WellSpacingResult>(() => ({ method: 'well_spacing', params: { zone, filter: filter.value } }));
  const res = $derived(q.data);
  const hl = $derived(ui.highlightedWell);

  const ranked = $derived(
    res ? res.wells.filter((w) => w.nearestDistance != null).sort((a, b) => a.nearestDistance! - b.nearestDistance!) : [],
  );
  const bins = $derived(
    res ? res.pairwise.counts.map((c, i) => ({ x1: res.pairwise.edges[i], x2: res.pairwise.edges[i + 1], c })) : [],
  );
  /** lag range of the horizontal variogram the user currently has (same zone) */
  const lagRange = $derived.by<[number, number] | null>(() => {
    const h = sv.hResult;
    if (!h || h.zone !== zone) return null;
    return [0, h.edges[h.edges.length - 1]];
  });
  const lagSupport = $derived.by(() => {
    if (!res || !lagRange) return null;
    let inR = 0;
    res.pairwise.counts.forEach((c, i) => {
      if (res.pairwise.edges[i + 1] <= lagRange[1] + 1e-6) inR += c;
    });
    return inR;
  });
</script>

<Card
  title="Well spacing"
  subtitle={res ? `${zone ?? 'all zones'} · ${fmt.plural(res.n, 'well')} · location = ${res.basis}` : (zone ?? '')}
  stale={q.stale}
>
  {#snippet table()}
    <DataTable
      rows={res ? res.wells.map((w) => ({ ...w })) : []}
      rowKey="well"
      dense
      maxHeight="380px"
      selectedKey={hl}
      onrowclick={(r) => (ui.highlightedWell = hl === r.well ? null : r.well)}
      exportName="well-spacing-{zone ?? 'all'}"
      columns={[
        { key: 'well', label: 'Well' },
        { key: 'x', label: 'Easting', unit: 'm', format: (v) => fmt.coord(v as number) },
        { key: 'y', label: 'Northing', unit: 'm', format: (v) => fmt.coord(v as number) },
        { key: 'nearestDistance', label: 'Nearest well', unit: 'm', format: (v) => fmt.int(v as number) },
      ]}
    />
  {/snippet}

  {#if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res && res.n < 2}
    <EmptyState compact title="Too few wells" message="Spacing needs at least two wells in this zone with the current filter." />
  {:else if res}
    <div class="tiles">
      <StatTile label="Nearest neighbour, median" value={fmt.metres(res.nearest.median)} detail="P10 {fmt.metres(res.nearest.p10)} · P90 {fmt.metres(res.nearest.p90)}" />
      <StatTile label="Hull area" value="{fmt.num(res.hullAreaKm2)} km²" detail="convex hull of the wells" />
      <StatTile label="Density" value={res.wellsPerKm2 == null ? '–' : `${fmt.num(res.wellsPerKm2)} /km²`} detail={res.wellsPerKm2 == null ? 'wells collinear' : 'wells per km²'} />
    </div>

    <h4 class="sub">Pairwise distances <span class="muted">· number of well pairs per distance class, {fmt.int(res.pairwise.nPairs)} in total</span></h4>
    <PlotFigure
      height={210}
      stale={q.stale}
      label="Histogram of well-pair distances"
      plot={(ctx) => {
        const top = Math.max(1, ...bins.map((b) => b.c));
        return {
          marginLeft: 44,
          marginBottom: 38,
          marginTop: lagRange ? 34 : 14,
          x: { label: 'Distance between wells (m)', grid: false, zero: true },
          y: { label: null, grid: true, domain: [0, top * 1.05] },
          marks: [
            Plot.rectY(bins, { x1: 'x1', x2: 'x2', y: 'c', fill: ctx.theme.cat[0], inset: 1, rx: 2 }),
            Plot.ruleY([0], { stroke: ctx.theme.axis }),
            ...(lagRange
              ? [
                  Plot.link([lagRange], { x1: (d: number[]) => d[0], x2: (d: number[]) => d[1], y1: top * 1.12, y2: top * 1.12, stroke: ctx.theme.cat[1], strokeWidth: 2, clip: false }),
                  Plot.ruleX(lagRange, { y1: top * 1.05, y2: top * 1.12, stroke: ctx.theme.cat[1], strokeWidth: 2, clip: false }),
                  Plot.text([lagRange], {
                    x: 0,
                    y: top * 1.12,
                    dy: -10,
                    textAnchor: 'start',
                    text: () => `variogram lags 0 – ${fmt.int(lagRange[1])} m · ${fmt.int(lagSupport)} pairs`,
                    fill: ctx.theme.ink,
                    stroke: ctx.theme.surface,
                    strokeWidth: 3,
            paintOrder: 'stroke',
                    clip: false,
                  }),
                ]
              : []),
            Plot.tip(bins, Plot.pointerX({ x1: 'x1', x2: 'x2', y: 'c', title: (b: { x1: number; x2: number; c: number }) => `${fmt.int(b.x1)} – ${fmt.int(b.x2)} m\n${fmt.int(b.c)} pairs` })),
          ],
        };
      }}
    />
    {#if !lagRange}
      <p class="note">Open Variograms once to overlay the horizontal variogram's lag range.</p>
    {/if}

    <h4 class="sub">Nearest-neighbour distance per well</h4>
    <PlotFigure
      height={Math.max(120, ranked.length * 18 + 48)}
      stale={q.stale}
      label="Nearest-neighbour distance per well"
      plot={(ctx) => ({
        marginLeft: 110,
        marginBottom: 36,
        r: { type: 'identity' },
        x: { label: 'Distance to nearest well (m)', grid: true, zero: true },
        y: { label: null, domain: ranked.map((w) => w.well), tickSize: 0 },
        marks: [
          Plot.ruleY(ranked, { y: 'well', x1: 0, x2: 'nearestDistance', stroke: ctx.theme.grid }),
          Plot.dot(ranked, {
            y: 'well',
            x: 'nearestDistance',
            r: (d: { well: string }) => (d.well === hl ? 5.5 : 4.5),
            fill: (d: { well: string }) => (d.well === hl ? ctx.theme.highlight : ctx.theme.cat[0]),
            stroke: ctx.theme.surface,
            strokeWidth: 2,
          }),
          Plot.tip(ranked, Plot.pointerY({ y: 'well', x: 'nearestDistance', title: (d: { well: string; nearestDistance: number }) => `${d.well}\nnearest well ${fmt.metres(d.nearestDistance)}` })),
        ],
      })}
    />
  {/if}
  <LoadingVeil show={q.loading && !res} />
</Card>

<style>
  .tiles {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px;
  }
  .tiles :global(.tile) {
    background: var(--surface-2);
    border-color: transparent;
  }
  .tiles :global(.value) {
    font-size: var(--fs-xl);
  }
  .sub {
    margin: 14px 0 4px;
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  .muted {
    color: var(--ink-2);
    font-weight: 400;
  }
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
