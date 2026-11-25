<!--
  Cell declustering: declustered mean against cell size with the naive mean as reference and
  the chosen cell size marked; naive vs declustered mean / std as stat tiles; per-well weights
  as a ranked bar list (declustered share, with the equal naive share as a tick).
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import { scaleLinear } from 'd3-scale';
  import { createQuery } from '$lib/api/query.svelte';
  import type { DeclusteringResult } from '$lib/api/types.spatial';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import StatTile from '$lib/ui/StatTile.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import Warnings from './Warnings.svelte';
  import { sig } from './numfmt';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  const info = $derived(project.curve(curve));
  const discrete = $derived(info?.kind === 'discrete');
  const q = createQuery<DeclusteringResult>(() =>
    discrete ? null : { method: 'declustering', params: { curve, zone, filter: filter.value } },
  );
  const res = $derived(q.data);
  const t = $derived(chartTheme());
  const hl = $derived(ui.highlightedWell);

  /** how the cell size was chosen (backend rule: nominal spacing of the sparse area by default) */
  const CHOICE: Record<string, string> = { spacing: 'well spacing', min: 'minimum', max: 'maximum', given: 'given' };
  const curvePts = $derived(res ? res.cellSizes.map((c, i) => ({ c, m: res.declusteredMeans[i] })) : []);
  const diff = $derived(res ? res.declustered.mean - res.naive.mean : null);
  const rel = $derived(res && res.naive.mean ? (diff ?? 0) / Math.abs(res.naive.mean) : null);
  const u = $derived(info?.unit ?? '');
  const signed = (v: number | null) => (v == null ? '–' : `${v >= 0 ? '+' : '−'}${sig(Math.abs(v))}`);

  // ranked weights
  const ROW = 22;
  const NAME_W = 110;
  const VAL_W = 56;
  let width = $state(0);
  const ranked = $derived(res ? [...res.wells].sort((a, b) => b.declusteredFraction - a.declusteredFraction) : []);
  const wx = $derived(
    scaleLinear()
      .domain([0, Math.max(0.01, ...ranked.map((w) => Math.max(w.declusteredFraction, w.naiveFraction)))])
      .range([0, Math.max(40, width - NAME_W - VAL_W)]),
  );
  let hover = $state<{ w: (typeof ranked)[number]; x: number; y: number } | null>(null);
  function barPath(x0: number, y0: number, w: number, h: number, r = 4) {
    const rr = Math.min(r, w / 2, h / 2);
    if (w <= 0) return '';
    return `M${x0},${y0}H${x0 + w - rr}Q${x0 + w},${y0} ${x0 + w},${y0 + rr}V${y0 + h - rr}Q${x0 + w},${y0 + h} ${x0 + w - rr},${y0 + h}H${x0}Z`;
  }
</script>

<Card
  title="Declustering"
  subtitle={res ? `${zone ?? 'all zones'} · ${res.level === 'well' ? 'one zone mean per well' : 'log samples'} · n = ${fmt.int(res.n)} at ${fmt.plural(res.nLocations, 'location')}` : (zone ?? '')}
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
      exportName="declustering-weights-{curve}-{zone ?? 'all'}"
      columns={[
        { key: 'well', label: 'Well' },
        { key: 'naiveFraction', label: 'Naive weight', format: (v) => fmt.pct(v as number) },
        { key: 'declusteredFraction', label: 'Declustered weight', format: (v) => fmt.pct(v as number) },
        { key: 'weightFactor', label: 'Factor', format: (v) => (v == null ? '–' : `×${fmt.fixed(v as number, 2)}`) },
      ]}
    />
  {/snippet}

  {#if discrete}
    <EmptyState compact title="Needs a continuous curve" message="Declustered statistics are computed for continuous curves." />
  {:else if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res && res.n === 0}
    <EmptyState compact title="No values" message="No {curve} values in this zone with the current filter." />
  {:else if res}
    <div class="tiles">
      <StatTile label="Naive mean" value={fmt.value(res.naive.mean, info)} detail="std {sig(res.naive.std)}" />
      <StatTile label="Declustered mean" value={fmt.value(res.declustered.mean, info)} detail="{signed(diff)} {u} ({rel == null ? '–' : `${rel >= 0 ? '+' : '−'}${fmt.pct(Math.abs(rel))}`})" />
      <StatTile label="Declustered std" value={sig(res.declustered.std)} detail="{signed(res.declustered.std - res.naive.std)} vs naive" />
    </div>

    <h4 class="sub">Declustered mean vs cell size</h4>
    <PlotFigure
      height={220}
      stale={q.stale}
      label="Declustered mean against cell size"
      plot={(ctx) => ({
        marginLeft: 60,
        marginBottom: 38,
        marginTop: 26,
        x: { label: 'Cell size (m)', grid: true, zero: true },
        y: { label: `Mean ${curve}${u ? ` (${u})` : ''}`, grid: true, nice: true, tickFormat: (v: number) => sig(v) },
        marks: [
          Plot.ruleY([res.naive.mean], { stroke: ctx.theme.ink2, strokeWidth: 1 }),
          Plot.text([res.naive.mean], { y: (d: number) => d, frameAnchor: 'right', text: () => 'naive mean', dy: -7, fill: ctx.theme.ink2, stroke: ctx.theme.surface, strokeWidth: 3, paintOrder: 'stroke' }),
          Plot.ruleX([res.chosenCellSize], { stroke: ctx.theme.axis }),
          Plot.line(curvePts, { x: 'c', y: 'm', stroke: ctx.theme.cat[0], strokeWidth: 2 }),
          Plot.dot([{ c: res.chosenCellSize, m: res.declustered.mean }], { x: 'c', y: 'm', r: 5, fill: ctx.theme.cat[0], stroke: ctx.theme.surface, strokeWidth: 2 }),
          Plot.text([{ c: res.chosenCellSize, m: res.declustered.mean }], {
            x: 'c',
            y: 'm',
            text: () => `chosen ${fmt.int(res.chosenCellSize)} m (${CHOICE[res.choice] ?? res.choice})`,
            dy: -12,
            textAnchor: res.chosenCellSize > (res.cellSizes[res.cellSizes.length - 1] ?? 0) * 0.6 ? 'end' : 'start',
            fill: ctx.theme.ink,
            stroke: ctx.theme.surface,
            strokeWidth: 3,
            paintOrder: 'stroke',
          }),
          Plot.tip(curvePts, Plot.pointerX({ x: 'c', y: 'm', title: (d: { c: number; m: number }) => `cell ${fmt.int(d.c)} m\nmean ${sig(d.m)}` })),
        ],
      })}
    />

    <h4 class="sub">Per-well weight <span class="muted">· declustered share, tick = equal naive share</span></h4>
    <div class="bars" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
      {#if width > 0}
        <svg {width} height={ranked.length * ROW + 4} role="group" aria-label="Per-well declustering weights">
          {#each ranked as w, i (w.well)}
            {@const yy = i * ROW}
            {@const on = w.well === hl}
            <g
              role="button"
              tabindex="0"
              aria-label="{w.well}: declustered weight {fmt.pct(w.declusteredFraction)}"
              class="row"
              onclick={() => (ui.highlightedWell = on ? null : w.well)}
              onkeydown={(e) => e.key === 'Enter' && (ui.highlightedWell = on ? null : w.well)}
              onpointermove={(e) => {
                const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                hover = { w, x: e.clientX - b.left, y: e.clientY - b.top };
              }}
            >
              <rect class="hit" class:on={hover?.w.well === w.well} x="0" y={yy} {width} height={ROW} rx="4" />
              <text class="name" class:hl={on} x="4" y={yy + ROW / 2} dy="0.35em">{w.well}</text>
              <path d={barPath(NAME_W, yy + ROW / 2 - 5, wx(w.declusteredFraction), 10)} fill={on ? t.highlight : t.cat[0]} />
              <line x1={NAME_W + wx(w.naiveFraction)} x2={NAME_W + wx(w.naiveFraction)} y1={yy + 4} y2={yy + ROW - 4} stroke={t.ink} stroke-width="1.5" />
              <text class="val" x={width - 4} y={yy + ROW / 2} dy="0.35em" text-anchor="end">×{fmt.fixed(w.weightFactor, 2)}</text>
            </g>
          {/each}
        </svg>
        <Tooltip
          open={!!hover}
          x={hover?.x}
          y={hover?.y}
          title={hover?.w.well}
          rows={hover
            ? [
                { label: 'declustered', value: fmt.pct(hover.w.declusteredFraction), color: t.cat[0], key: 'rect' },
                { label: 'naive', value: fmt.pct(hover.w.naiveFraction) },
                { label: 'factor', value: `×${fmt.fixed(hover.w.weightFactor, 2)}` },
              ]
            : []}
        />
      {/if}
    </div>
    <Warnings items={res.warnings} />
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
  .bars {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
  }
  .row {
    cursor: pointer;
    outline: none;
  }
  .row:focus-visible .hit {
    stroke: var(--accent);
  }
  .hit {
    fill: transparent;
  }
  .hit.on {
    fill: var(--surface-hover);
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .name.hl {
    font-weight: 600;
  }
  .val {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
</style>
