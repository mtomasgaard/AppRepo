<!--
  Box plots of the primary curve, one horizontal box per zone (stratigraphic order, zone
  colours), per well (project order, one colour, highlighted well in ink) or per code of a
  discrete curve. Whiskers P10-P90, box P25-P75, median as a surface gap, mean dot.
  Click a well row to highlight that well everywhere.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { StatisticsResult, SummaryStats } from '$lib/api/types.stats';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { st, discreteCurves, groupColor, makeScale, scopeText, weightText, axisLabel, val, MIN_N } from './shared.svelte';

  interface Props {
    curve: string;
    discrete: boolean;
    log: boolean;
  }
  let { curve, discrete, log }: Props = $props();

  const options = $derived([
    ...(project.summary?.zones.length ? [{ value: 'zone', label: 'Zones' }] : []),
    { value: 'well', label: 'Wells' },
    ...discreteCurves().map((c) => ({ value: c.name, label: c.name })),
  ]);
  // follow the view's group-by when it names a grouping
  $effect(() => {
    const g = st.groupBy;
    untrack(() => {
      if (g !== 'none' && options.some((o) => o.value === g)) st.boxBy = g;
    });
  });

  const q = createQuery<StatisticsResult>(() =>
    curve && !discrete
      ? { method: 'statistics', params: { curves: [curve], groupBy: st.boxBy, weighted: st.weighted, filter: filter.value } }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());

  interface Row {
    key: string;
    label: string;
    well?: string;
    color: string;
    s: SummaryStats;
    all: boolean;
  }
  const rows = $derived.by<Row[]>(() => {
    if (!d) return [];
    const c = d.curves[0]?.name ?? curve;
    const all: Row = { key: 'all', label: 'All', color: theme.ink2, s: d.overall.stats[c], all: true };
    return [all, ...d.groups.filter((g) => g.stats[c]?.n > 0).map((g) => ({ key: g.key, label: g.label, well: g.well, color: groupColor(g, d.groupBy, c), s: g.stats[c], all: false }))];
  });
  const dc = $derived(d?.curves[0]?.name ?? curve);
  const nEmpty = $derived(d ? d.groups.filter((g) => !(g.stats[dc]?.n > 0)).length : 0);

  let width = $state(0);
  const ROW = 28;
  const GUTTER = 136;
  const NCOL = 60;
  const TOP = 6;
  const BOTTOM = 40;
  const plotH = $derived(rows.length * ROW);
  const height = $derived(TOP + plotH + BOTTOM);

  const x = $derived.by(() => {
    const lo: number[] = [];
    const hi: number[] = [];
    for (const r of rows) {
      if (!r.s || r.s.n === 0) continue;
      for (const v of [r.s.p10, r.s.mean]) if (v != null && (!log || v > 0)) lo.push(v);
      for (const v of [r.s.p90, r.s.mean]) if (v != null) hi.push(v);
    }
    if (!lo.length) return null;
    const d0 = Math.min(...lo);
    const d1 = Math.max(...hi);
    const r: [number, number] = [GUTTER, Math.max(GUTTER + 40, width - NCOL)];
    if (log) return makeScale([d0 / 1.25, d1 * 1.25], r, true);
    const pad = (d1 - d0) * 0.05 || Math.abs(d1) * 0.05 || 0.5;
    return makeScale([d0 - pad, d1 + pad], r, false);
  });
  function px(v: number | null | undefined): number | null {
    if (!x || v == null) return null;
    const p = x(v);
    if (!Number.isFinite(p)) return null;
    return Math.max(x.range[0], Math.min(x.range[1], p));
  }

  let hover = $state<{ r: Row; x: number; y: number } | null>(null);
  function point(e: PointerEvent, r: Row) {
    const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
    hover = { r, x: e.clientX - b.left, y: e.clientY - b.top };
  }
  function tipRows(r: Row) {
    const s = r.s;
    const v = (n: number | null | undefined) => val(n, dc);
    return [
      { label: 'P90', value: v(s.p90) },
      { label: 'P75', value: v(s.p75) },
      { label: 'median (P50)', value: v(s.p50), color: r.color, key: 'rect' as const },
      { label: 'mean', value: v(s.mean), color: theme.ink, key: 'dot' as const },
      ...(s.geomean != null ? [{ label: 'geometric mean', value: v(s.geomean) }] : []),
      { label: 'P25', value: v(s.p25) },
      { label: 'P10', value: v(s.p10) },
      { label: 'min – max', value: fmt.range(s.min, s.max) },
      { label: 'std dev', value: v(s.std) },
      { label: 'samples', value: fmt.int(s.n) + (d?.weighted ? ` · ${fmt.metres(s.weight)}` : '') },
    ];
  }
  function click(r: Row) {
    if (r.well) ui.highlightedWell = ui.highlightedWell === r.well ? null : r.well;
  }

  const subtitle = $derived(
    [scopeText(), d ? weightText(d.weighted) : '', 'whiskers P10–P90 · box P25–P75'].filter(Boolean).join(' · '),
  );
  const tableRows = $derived(
    rows.map((r) => ({ key: r.key, group: r.label, n: r.s.n, mean: r.s.mean, p10: r.s.p10, p25: r.s.p25, p50: r.s.p50, p75: r.s.p75, p90: r.s.p90, color: r.color })),
  );
</script>

<Card title="Box plots · {curve} by {st.boxBy === 'zone' ? 'zone' : st.boxBy === 'well' ? 'well' : st.boxBy}" {subtitle} stale={q.stale}>
  {#snippet actions()}
    {#if !discrete}<Select label="Rows" hideLabel bind:value={st.boxBy} options={options} width="110px" />{/if}
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="key"
      dense
      maxHeight="420px"
      exportName="boxplots-{curve}-by-{st.boxBy}"
      columns={[
        { key: 'group', label: 'Group', swatch: (r) => (r.key === 'all' ? null : r.color) },
        { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
        { key: 'p10', label: 'P10' },
        { key: 'p25', label: 'P25' },
        { key: 'p50', label: 'P50' },
        { key: 'mean', label: 'Mean' },
        { key: 'p75', label: 'P75' },
        { key: 'p90', label: 'P90' },
      ]}
    />
  {/snippet}

  {#if discrete}
    <EmptyState compact title="Box plots need a continuous curve" message="{curve} is discrete: its proportions per group are in the distribution and summary cards." />
  {:else if q.error && !d}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if d && rows.length <= 1}
    <EmptyState compact title="No groups with {curve} values" message="Nothing in the current selection falls into a {st.boxBy === 'zone' ? 'zone' : 'group'}." icon="filter" />
  {:else if d && !x}
    <EmptyState compact title="No {curve} values in the current selection" icon="filter" />
  {:else if d && x}
    <div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
      {#if width > 0}
        <svg {width} {height} role="group" aria-label="Box plots of {dc}">
          {#each x.ticks as t (t)}
            <line class="grid" x1={x(t)} x2={x(t)} y1={TOP} y2={TOP + plotH} />
            <text class="tick" x={x(t)} y={TOP + plotH + 16} text-anchor="middle">{x.format(t)}</text>
          {/each}
          <text class="axis-label" x={(x.range[0] + x.range[1]) / 2} y={height - 4} text-anchor="middle">{axisLabel(dc)}{log ? ' · log scale' : ''}</text>
          <text class="ncol-h" x={width - 2} y={TOP + plotH + 16} text-anchor="end">n</text>
          <line class="axis" x1={x.range[0]} x2={x.range[1]} y1={TOP + plotH} y2={TOP + plotH} />
          {#each rows as r, i (r.key)}
            {@const y = TOP + i * ROW + ROW / 2}
            {@const s = r.s}
            {@const dim = d.groupBy === 'well' && ui.highlightedWell != null && !r.all && r.well !== ui.highlightedWell}
            {@const a = px(s.p10)}
            {@const b = px(s.p90)}
            {@const q1 = px(s.p25)}
            {@const q3 = px(s.p75)}
            {@const m = px(s.p50)}
            {@const mu = px(s.mean)}
            <g
              role="button"
              tabindex="0"
              aria-label="{r.label}: median {fmt.num(s.p50)}, n {s.n}"
              class:clickable={!!r.well}
              onpointermove={(e) => point(e, r)}
              onfocus={() => (hover = { r, x: mu ?? GUTTER, y })}
              onblur={() => (hover = null)}
              onclick={() => click(r)}
              onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), click(r))}
            >
              <rect class="hit" class:on={hover?.r.key === r.key} class:sel={!!r.well && r.well === ui.highlightedWell} x="0" y={y - ROW / 2} {width} height={ROW} rx="4" />
              {#if r.all}<line class="sep" x1="0" x2={width} y1={y + ROW / 2} y2={y + ROW / 2} />{/if}
              <text class="name" class:strong={r.all || (!!r.well && r.well === ui.highlightedWell)} x="8" {y} dy="0.32em">{r.label.length > 18 ? r.label.slice(0, 17) + '…' : r.label}</text>
              <text class="n" class:thin={s.n < MIN_N} x={width - 2} {y} dy="0.32em" text-anchor="end">{fmt.compact(s.n)}</text>
              <g opacity={dim ? 0.3 : 1}>
                {#if s.n === 0}
                  <text class="n" x={GUTTER} {y} dy="0.32em">no values</text>
                {:else}
                  {#if a != null && b != null}
                    <line x1={a} x2={b} y1={y} y2={y} stroke={r.color} stroke-width="2" />
                    <line x1={a} x2={a} y1={y - 5} y2={y + 5} stroke={r.color} stroke-width="2" />
                    <line x1={b} x2={b} y1={y - 5} y2={y + 5} stroke={r.color} stroke-width="2" />
                  {/if}
                  {#if q1 != null && q3 != null}
                    <rect x={q1} y={y - 7} width={Math.max(2, q3 - q1)} height="14" rx="3" fill={r.color} />
                  {/if}
                  {#if m != null}<line x1={m} x2={m} y1={y - 8} y2={y + 8} stroke={theme.surface} stroke-width="2" />{/if}
                  {#if mu != null}
                    <circle cx={mu} cy={y} r="6" fill={theme.surface} />
                    <circle cx={mu} cy={y} r="4" fill={theme.ink} />
                  {/if}
                {/if}
              </g>
            </g>
          {/each}
        </svg>
        <Tooltip
          open={!!hover}
          x={hover?.x}
          y={hover?.y}
          title={hover ? `${hover.r.label}${hover.r.s.n < MIN_N ? ` (only ${hover.r.s.n} samples)` : ''}` : ''}
          rows={hover ? tipRows(hover.r) : []}
        />
      {/if}
    </div>
    <p class="foot">
      Whisker P10–P90 · box P25–P75 · gap = median · dot = mean{d.groupBy === 'well' ? ' · click a well to highlight it' : ''}{d.nUngrouped ? ` · ${fmt.plural(d.nUngrouped, 'sample')} in no group (in “All” only)` : ''}{nEmpty ? ` · ${fmt.plural(nEmpty, d.groupBy === 'well' ? 'well' : 'group')} without ${dc} values not shown` : ''}
    </p>
  {/if}
  <LoadingVeil show={q.loading && !d} />
</Card>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
  }
  g {
    outline: none;
  }
  .clickable {
    cursor: pointer;
  }
  .hit {
    fill: transparent;
  }
  .hit.on {
    fill: var(--surface-hover);
  }
  .hit.sel {
    fill: var(--accent-wash);
  }
  g:focus-visible .hit {
    stroke: var(--accent);
    stroke-width: 1.5;
  }
  .sep {
    stroke: var(--border);
  }
  .grid {
    stroke: var(--grid);
  }
  .axis {
    stroke: var(--axis);
  }
  .tick,
  .ncol-h {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axis-label {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .name.strong {
    font-weight: 600;
  }
  .n {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .n.thin {
    font-style: italic;
  }
  .foot {
    margin-top: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
