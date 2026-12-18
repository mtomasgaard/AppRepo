<!--
  Pairwise correlation matrix (lower triangle) for a selectable set of curves; diverging
  blue-gray-red scale centred at 0; r printed in cells large enough; pairwise n on hover;
  Pearson / Spearman. Clicking a cell sends that pair to the crossplot.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { CorrelationMatrixResult } from '$lib/api/types.stats';
  import { chartTheme, curveColor, diverging, labelInk } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import Card from '$lib/ui/Card.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import FilterRules from '$lib/ui/FilterRules.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { st, continuousCurves, isLogCurve, scopeText } from './shared.svelte';

  interface Props {
    onpick: (x: string, y: string) => void;
  }
  let { onpick }: Props = $props();

  const items = $derived(continuousCurves().map((c) => ({ value: c.name, color: curveColor(c), hint: c.family })));
  // keep the project's curve order
  const curves = $derived(continuousCurves().map((c) => c.name).filter((c) => st.corrCurves.includes(c)));
  const logCurves = $derived(curves.filter(isLogCurve));

  const q = createQuery<CorrelationMatrixResult>(() =>
    curves.length >= 2
      ? { method: 'correlation_matrix', params: { curves, coefficient: st.coefficient, log: logCurves, weighted: true, filter: filter.value } }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());
  const div = $derived(diverging());

  let width = $state(0);
  const LABEL = 64;
  const TOPPAD = 4;
  const n = $derived(d?.curves.length ?? 0);
  const cell = $derived(n ? Math.max(18, Math.min(64, Math.floor((width - LABEL - 4) / n))) : 0);
  const size = $derived(LABEL + n * cell);

  let hover = $state<{ i: number; j: number; x: number; y: number } | null>(null);
  function fill(r: number | null) {
    return r == null ? theme.surface2 : div((r + 1) / 2);
  }
  const tip = $derived.by(() => {
    if (!hover || !d) return null;
    const { i, j } = hover;
    const r = d.matrix[i][j];
    return {
      title: i === j ? d.curves[i] : `${d.curves[i]} × ${d.curves[j]}`,
      rows: [
        { label: d.coefficient === 'pearson' ? 'Pearson r' : 'Spearman ρ', value: r == null ? 'undefined' : fmt.fixed(r, 3), color: fill(r), key: 'rect' as const },
        { label: 'sample pairs', value: fmt.int(d.n[i][j]) },
        ...(i !== j ? [{ label: '', value: 'click to crossplot' }] : []),
      ],
    };
  });
  const subtitle = $derived(
    [
      scopeText(),
      st.coefficient === 'pearson' ? (d?.weighted ? 'Pearson, thickness-weighted' : 'Pearson') : 'Spearman (rank, unweighted)',
      logCurves.length && st.coefficient === 'pearson' ? `log10 of ${logCurves.join(', ')}` : '',
    ]
      .filter(Boolean)
      .join(' · '),
  );
  const tableRows = $derived.by(() => {
    if (!d) return [];
    const out = [];
    for (let i = 0; i < d.curves.length; i++)
      for (let j = 0; j < i; j++) out.push({ key: `${i}|${j}`, a: d.curves[i], b: d.curves[j], r: d.matrix[i][j], n: d.n[i][j] });
    return out;
  });
</script>

<Card title="Correlation matrix" {subtitle} stale={q.stale}>
  {#snippet actions()}
    <MultiSelect label="Curves" noun="curves" {items} value={st.corrCurves} onchange={(v) => (st.corrCurves = v)} width="130px" />
    <Segmented label="Coefficient" size="sm" bind:value={st.coefficient} options={[{ value: 'pearson', label: 'Pearson' }, { value: 'spearman', label: 'Spearman' }]} />
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="key"
      dense
      maxHeight="420px"
      exportName="correlation-{st.coefficient}"
      initialSort={{ key: 'r', dir: 'desc' }}
      columns={[
        { key: 'a', label: 'Curve A' },
        { key: 'b', label: 'Curve B' },
        { key: 'r', label: st.coefficient === 'pearson' ? 'r' : 'ρ', format: (v) => fmt.fixed(v as number, 3) },
        { key: 'n', label: 'Pairs', format: (v) => fmt.int(v as number) },
      ]}
    />
  {/snippet}

  {#if curves.length < 2}
    <EmptyState compact title="Pick at least two curves" message="Choose the curves to correlate in the Curves menu." />
  {:else if q.error && !d}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if d && d.n.every((row, i) => row[i] < 3)}
    <EmptyState compact title="The filter leaves no values of these curves" icon="filter"><FilterRules /></EmptyState>
  {:else if d}
    <div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
      {#if width > 0 && cell > 0}
        <svg width={size} height={size + TOPPAD} role="grid" aria-label="Correlation matrix">
          {#each d.curves as c, i (c)}
            <text class="lbl" x={LABEL - 8} y={TOPPAD + i * cell + cell / 2} dy="0.32em" text-anchor="end">{c}</text>
            <text class="lbl" x={LABEL + i * cell + cell / 2} y={TOPPAD + n * cell + 14} text-anchor="middle">{cell >= 44 || c.length <= 4 ? c : c.slice(0, 3)}</text>
            {#each d.curves.slice(0, i + 1) as c2, j (c2)}
              {@const r = d.matrix[i][j]}
              {@const f = i === j ? theme.surface2 : fill(r)}
              {@const on = hover && hover.i === i && hover.j === j}
              <!-- svelte-ignore a11y_click_events_have_key_events -->
              <g
                role="gridcell"
                tabindex={i === j ? -1 : 0}
                aria-label="{c} with {c2}: {r == null ? 'undefined' : fmt.fixed(r, 2)}"
                class:pick={i !== j}
                onpointermove={(e) => {
                  const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                  hover = { i, j, x: e.clientX - b.left, y: e.clientY - b.top };
                }}
                onfocus={() => (hover = { i, j, x: LABEL + j * cell + cell, y: TOPPAD + i * cell + cell / 2 })}
                onblur={() => (hover = null)}
                onclick={() => i !== j && onpick(c2, c)}
                onkeydown={(e) => i !== j && (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onpick(c2, c))}
              >
                <rect
                  x={LABEL + j * cell + 1}
                  y={TOPPAD + i * cell + 1}
                  width={cell - 2}
                  height={cell - 2}
                  rx="3"
                  fill={f}
                  stroke={on ? theme.ink : 'none'}
                  stroke-width="2"
                />
                {#if cell >= 30}
                  <text class="val" x={LABEL + j * cell + cell / 2} y={TOPPAD + i * cell + cell / 2} dy="0.32em" text-anchor="middle" fill={i === j ? theme.ink2 : labelInk(f)}>
                    {r == null ? '–' : i === j ? '1' : r.toFixed(2).replace('-', '−')}
                  </text>
                {/if}
              </g>
            {/each}
          {/each}
        </svg>
        <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
      {/if}
    </div>
    <div class="foot">
      <Colorbar domain={[-1, 1]} interpolator={div} label={d.coefficient === 'pearson' ? 'r' : 'ρ'} length={180} ticks={5} format={(v) => (v === 0 ? '0' : v.toFixed(1).replace('-', '−'))} />
      <span class="hint">n = {fmt.int(d.nSamples)} samples, pairwise complete · click a cell to crossplot the pair</span>
    </div>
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
  g.pick {
    cursor: pointer;
  }
  g:focus-visible rect {
    stroke: var(--accent);
  }
  .lbl {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .val {
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
    pointer-events: none;
  }
  .foot {
    margin-top: 10px;
    display: flex;
    flex-wrap: wrap;
    gap: 8px 16px;
    align-items: center;
  }
  .hint {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
