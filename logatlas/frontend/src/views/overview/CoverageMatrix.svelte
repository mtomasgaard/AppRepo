<!--
  EXAMPLE CHART (Observable Plot pattern): curve coverage, wells x curves heat-cells.

  Pattern to copy for statistical charts:
    - <PlotFigure plot={(ctx) => ({...})}>: everything reactive read inside the
      function (props, state, query data) re-renders the figure
    - colours via ctx.theme / ctx.color.* only (house palette, theme-aware)
    - a `tip` for hover; the same values in the Card's table view
    - height computed from the data so the axis bands fit (no nested scroll)
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import type { CurveInfo, WellInfo } from '$lib/api/types';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import { sequential, curveColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Legend from '$lib/ui/Legend.svelte';

  interface Props {
    wells: WellInfo[];
    curves: CurveInfo[];
    /** wells left out because they carry no curves (said in the subtitle) */
    unlogged?: number;
  }
  let { wells, curves, unlogged = 0 }: Props = $props();

  /** Per-well valid-sample counts, when the backend provides them (optional field). */
  type WellWithCounts = WellInfo & { curveSamples?: Record<string, number> };
  const hasCounts = $derived(wells.some((w) => (w as WellWithCounts).curveSamples));

  interface Cell {
    well: string;
    curve: string;
    present: boolean;
    n: number | null;
    /** share of the well's samples where the curve is valid */
    frac: number | null;
  }
  const cells = $derived.by<Cell[]>(() => {
    const out: Cell[] = [];
    for (const w of wells) {
      const have = new Set(w.curves);
      const counts = (w as WellWithCounts).curveSamples;
      for (const c of curves) {
        const n = counts?.[c.name] ?? null;
        out.push({
          well: w.name,
          curve: c.name,
          present: have.has(c.name),
          n,
          frac: n != null && w.nSamples ? n / w.nSamples : null,
        });
      }
    }
    return out;
  });

  const CELL = 20;
  const marginLeft = $derived(Math.min(180, 16 + 6.6 * Math.max(4, ...wells.map((w) => w.name.length))));
  const marginTop = $derived(40);
  const height = $derived(marginTop + wells.length * CELL + 8);

  function tipText(d: Cell) {
    if (!d.present) return `${d.well}\n${d.curve}: not logged`;
    return d.n != null
      ? `${d.well}\n${d.curve}: ${fmt.int(d.n)} samples (${fmt.pct(d.frac)} of well)`
      : `${d.well}\n${d.curve}: present`;
  }

  const tableRows = $derived(
    wells.map((w) => {
      const counts = (w as WellWithCounts).curveSamples;
      const row: Record<string, string | number> = { well: w.name };
      for (const c of curves) row[c.name] = w.curves.includes(c.name) ? (counts?.[c.name] ?? 1) : 0;
      return row;
    }),
  );
</script>

<Card
  title="Curve coverage"
  subtitle="{fmt.plural(wells.length, 'well')} × {fmt.plural(curves.length, 'curve')}{unlogged ? ` · ${fmt.plural(unlogged, 'well')} without logs not shown` : ''}{hasCounts ? ' · shade = share of samples with a value' : ''} · INCL / TVDUNC: computed from the path for every sample"
>
  {#snippet actions()}
    {#if hasCounts}
      <Colorbar domain={[0, 1]} interpolator={sequential()} format={(v) => `${Math.round(v * 100)}%`} length={140} ticks={2} />
    {:else}
      <Legend items={[{ label: 'Logged', color: 'var(--cat-1)' }, { label: 'Absent', color: 'var(--surface-2)' }]} />
    {/if}
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="well"
      maxHeight="480px"
      dense
      columns={[
        { key: 'well', label: 'Well' },
        ...curves.map((c) => ({
          key: c.name,
          label: c.name,
          format: (v: unknown) => (v === 0 ? '–' : hasCounts ? fmt.int(v as number) : '✓'),
        })),
      ]}
    />
  {/snippet}

  <div class="scroll-x">
    <PlotFigure
      {height}
      label="Curve coverage matrix"
      plot={(ctx) => ({
        marginLeft,
        marginTop,
        marginBottom: 8,
        marginRight: 8,
        width: Math.max(Math.min(ctx.width, marginLeft + curves.length * 64 + 8), marginLeft + curves.length * 30),
        padding: 0.12, // 2px-ish surface gap between cells
        x: { axis: 'top', label: null, domain: curves.map((c) => c.name), tickSize: 0 },
        y: { label: null, domain: wells.map((w) => w.name), tickSize: 0 },
        color: hasCounts ? ctx.color.sequential({ domain: [0, 1] }) : undefined,
        marks: [
          // empty cells first (absent curves read as quiet wells), then logged cells
          Plot.cell(cells, { x: 'curve', y: 'well', fill: ctx.theme.surface2, rx: 2 }),
          Plot.cell(
            cells.filter((d) => d.present),
            {
              x: 'curve',
              y: 'well',
              fill: hasCounts ? (d: Cell) => d.frac ?? 1 : ctx.theme.cat[0],
              rx: 2,
            },
          ),
          Plot.tip(cells, Plot.pointer({ x: 'curve', y: 'well', title: tipText })),
        ],
      })}
    />
  </div>
  <div class="families">
    <Legend
      shape="line"
      items={curves.filter((c) => c.kind === 'continuous').map((c) => ({ label: c.name, color: curveColor(c) }))}
      title="Log-track colours"
    />
  </div>
</Card>

<style>
  .scroll-x {
    overflow-x: auto;
    overflow-y: hidden;
  }
  .families {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
  }
</style>
