<!--
  Curve coverage. Opens on the gaps: one bar per curve that some logged well lacks or has only in part,
  with the wells named (a field with hundreds of wells still fits). "All" is the wells x curves matrix,
  shaded by the share of samples with a value.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import type { CurveInfo, WellInfo } from '$lib/api/types';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import { sequential } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';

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

  // ------------------------------------------------------------ the gaps
  /** below this share of a well's samples a curve counts as "in part" */
  const PART = 0.9;
  interface Gap {
    curve: string;
    missing: string[];
    part: { well: string; frac: number }[];
    full: number;
  }
  const gaps = $derived.by<Gap[]>(() => {
    const by = new Map<string, Gap>(curves.map((c) => [c.name, { curve: c.name, missing: [], part: [], full: 0 }]));
    for (const d of cells) {
      const g = by.get(d.curve)!;
      if (!d.present || d.n === 0) g.missing.push(d.well);
      else if (d.frac != null && d.frac < PART) g.part.push({ well: d.well, frac: d.frac });
      else g.full++;
    }
    return [...by.values()]
      .filter((g) => g.missing.length || g.part.length)
      .sort((a, b) => b.missing.length - a.missing.length || b.part.length - a.part.length);
  });
  let show = $state<'gaps' | 'all'>('gaps');
  const share = (n: number) => `${(100 * n) / Math.max(1, wells.length)}%`;
  const names = (list: string[]) => (list.length <= 3 ? list.join(', ') : fmt.plural(list.length, 'well'));
  function gapText(g: Gap) {
    const out: string[] = [];
    if (g.missing.length) out.push(g.missing.length === wells.length ? 'in no well' : `not in ${names(g.missing)}`);
    if (g.part.length) out.push(`part of ${names(g.part.map((q) => q.well))}`);
    return out.join(' · ');
  }
  function gapTitle(g: Gap) {
    const some = (l: string[]) => (l.length > 40 ? `${l.slice(0, 40).join(', ')} and ${l.length - 40} more` : l.join(', '));
    return [
      `${g.curve}: complete in ${g.full} of ${wells.length} wells`,
      g.missing.length ? `Not logged: ${some(g.missing)}` : '',
      g.part.length ? `In part: ${some(g.part.map((q) => `${q.well} (${fmt.pct(q.frac)})`))}` : '',
    ].filter(Boolean).join('\n');
  }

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
  subtitle="{gaps.length ? `${curves.length - gaps.length} of ${fmt.plural(curves.length, 'curve')} complete` : 'All curves complete'} in {fmt.plural(wells.length, 'logged well')}{unlogged ? ` · ${fmt.plural(unlogged, 'well')} without logs` : ''}"
>
  {#snippet actions()}
    <Segmented label="Coverage shown" size="sm" bind:value={show} options={[{ value: 'gaps', label: 'Gaps' }, { value: 'all', label: 'All' }]} />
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

  {#if show === 'gaps'}
    {#if gaps.length}
      <ul class="gaps">
        {#each gaps as g (g.curve)}
          <li title={gapTitle(g)}>
            <span class="c">{g.curve}</span>
            <span class="bar" aria-hidden="true">
              {#if g.full}<i class="full" style:width={share(g.full)}></i>{/if}
              {#if g.part.length}<i class="part" style:width={share(g.part.length)}></i>{/if}
              {#if g.missing.length}<i class="miss" style:width={share(g.missing.length)}></i>{/if}
            </span>
            <span class="who">{gapText(g)}</span>
          </li>
        {/each}
      </ul>
      <div class="key">
        <span><i class="full"></i>complete</span><span><i class="part"></i>under {Math.round(PART * 100)}% of the samples</span><span><i class="miss"></i>not logged</span>
      </div>
    {:else}
      <p class="none"><Icon name="check" size={16} />Every curve is logged in every well</p>
    {/if}
  {:else}
  <div class="matrixkey">
    {#if hasCounts}
      <Colorbar domain={[0, 1]} interpolator={sequential()} format={(v) => `${Math.round(v * 100)}%`} length={140} ticks={2} />
    {:else}
      <Legend items={[{ label: 'Logged', color: 'var(--cat-1)' }, { label: 'Absent', color: 'var(--surface-2)' }]} />
    {/if}
  </div>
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
  {/if}
</Card>

<style>
  .scroll-x {
    overflow-x: auto;
    overflow-y: hidden;
  }
  .matrixkey {
    display: flex;
    justify-content: flex-end;
  }
  .gaps {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: 340px;
    overflow-y: auto;
  }
  .gaps li {
    display: grid;
    grid-template-columns: 76px minmax(120px, 1fr) minmax(0, 1.2fr);
    align-items: center;
    gap: 12px;
    height: 26px;
  }
  .c {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 500;
  }
  .bar {
    display: flex;
    gap: 2px;
    height: 10px;
  }
  .bar i {
    min-width: 3px;
    border-radius: 2px;
  }
  i.full {
    background: color-mix(in srgb, var(--accent) 26%, var(--surface));
  }
  i.part {
    background: color-mix(in srgb, var(--status-warning) 45%, var(--surface));
  }
  i.miss {
    background: var(--status-warning);
  }
  .who {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .key {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    margin-top: 10px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .key span,
  .none {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .key i {
    width: 12px;
    height: 8px;
    border-radius: 2px;
  }
  .none {
    margin: 6px 0;
    color: var(--ink-2);
  }
  .none :global(svg) {
    color: var(--status-good);
  }
</style>
