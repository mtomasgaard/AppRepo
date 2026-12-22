<!--
  Crossplot of two continuous curves: the kit's brushable Crossplot with this view's pickers,
  statistics line, legends, fit table and data table. Fits (OLS or reduced major axis) per
  group and overall are computed by the backend on all samples in transformed (log10) space
  where an axis is log. Drag to lasso (or box) points: they are marked in every view.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { CrossplotResult } from '$lib/api/types.stats';
  import { chartTheme, codeColor, propertyScale, sequential, withAlpha, zoneColorByCode } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Crossplot from '$lib/plots/Crossplot.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import FilterRules from '$lib/ui/FilterRules.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import { st, continuousCurves, discreteCurves, isLogCurve, scopeText, weightText } from './shared.svelte';

  const curveOpts = $derived(continuousCurves().map((c) => c.name));
  const colorOpts = $derived([
    { value: 'none', label: 'No colour' },
    ...(project.summary?.zones.length ? [{ value: 'zone', label: 'Zone' }] : []),
    ...discreteCurves().map((c) => ({ value: c.name, label: c.name })),
    ...continuousCurves().map((c) => ({ value: c.name, label: c.name })),
  ]);
  const colorKind = $derived(
    st.colorBy === 'none' ? 'none' : st.colorBy === 'zone' || project.curve(st.colorBy)?.kind === 'discrete' ? 'discrete' : 'continuous',
  );
  const groupBy = $derived(colorKind === 'discrete' ? st.colorBy : 'none');

  function setX(v: string) {
    st.logX = isLogCurve(v);
  }
  function setY(v: string) {
    st.logY = isLogCurve(v);
  }

  const q = createQuery<CrossplotResult>(() =>
    st.xCurve && st.yCurve
      ? {
          method: 'crossplot',
          params: {
            x: st.xCurve,
            y: st.yCurve,
            ...(st.colorBy !== 'none' ? { color: st.colorBy } : {}),
            groupBy,
            logX: st.logX,
            logY: st.logY,
            fit: st.fit,
            weighted: true,
            filter: filter.value,
          },
        }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());
  const showDensity = $derived(!!d && (st.cloud === 'density' || d.decimated));

  /** legend content reported by the chart (it owns the point colours) */
  let colors = $state.raw<{ domain: [number, number] | null; legend: { label: string; color: string }[] }>({ domain: null, legend: [] });

  // ------------------------------------------------------------------ fits
  interface FitRow {
    key: string;
    label: string;
    color: string;
    n: number;
    equation: string;
    r2: number | null;
    r: number | null;
    line: { x: [number, number]; y: [number, number] } | null;
  }
  const fits = $derived.by<FitRow[]>(() => {
    if (!d || !d.fit) return [];
    const out: FitRow[] = d.groups
      .filter((g) => g.fit)
      .map((g) => ({
        key: g.key,
        label: g.label,
        color: g.zone ? zoneColorByCode(project.zone(g.zone)?.code ?? -1) : g.code != null ? codeColor(d.groupBy, g.code) : theme.other,
        n: g.fit!.n,
        equation: g.fit!.equation,
        r2: g.fit!.r2,
        r: g.fit!.r,
        line: g.fit!.line,
      }));
    out.push({ key: 'all', label: 'All samples', color: theme.ink, n: d.fit.n, equation: d.fit.equation, r2: d.fit.r2, r: d.fit.r, line: d.fit.line });
    return out;
  });
  let hoverFit = $state<string | null>(null);

  const subtitle = $derived([scopeText(), d ? weightText(d.weighted) + ' fits' : ''].filter(Boolean).join(' · '));
  const tableRows = $derived.by(() => {
    if (!d) return [];
    const out = [];
    const n = Math.min(d.nShown, 5000);
    for (let i = 0; i < n; i++)
      out.push({ i, well: d.wells[d.points.well[i]], md: d.points.md[i], x: d.points.x[i], y: d.points.y[i], zone: project.summary?.zones.find((z) => z.code === d.points.zone[i])?.name ?? '' });
    return out;
  });
</script>

<Card title="Crossplot · {st.yCurve} vs {st.xCurve}" {subtitle} stale={q.stale}>
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey={(r) => String(r.i)}
      dense
      maxHeight="420px"
      maxRows={5000}
      exportName="crossplot-{st.xCurve}-{st.yCurve}"
      columns={[
        { key: 'well', label: 'Well' },
        { key: 'md', label: 'MD', unit: 'm', format: (v) => fmt.fixed(v as number, 1) },
        { key: 'zone', label: 'Zone' },
        { key: 'x', label: st.xCurve, unit: d?.x.unit },
        { key: 'y', label: st.yCurve, unit: d?.y.unit },
      ]}
    />
    {#if d}<p class="foot">Displayed points{d.decimated ? ` (decimated: ${fmt.int(d.nShown)} of ${fmt.int(d.nTotal)})` : ''}; the table shows at most 5,000.</p>{/if}
  {/snippet}

  <div class="tools">
    <Select label="X" bind:value={st.xCurve} options={curveOpts} onchange={setX} width="112px" />
    <Select label="Y" bind:value={st.yCurve} options={curveOpts} onchange={setY} width="112px" />
    <Select label="Colour" bind:value={st.colorBy} options={colorOpts} width="130px" />
    <Segmented label="Fit" size="sm" bind:value={st.fit} options={[{ value: 'none', label: 'No fit' }, { value: 'linear', label: 'Linear' }, { value: 'rma', label: 'RMA' }]} />
    <Toggle label="Log X" bind:checked={st.logX} />
    <Toggle label="Log Y" bind:checked={st.logY} />
    <Segmented label="Cloud" size="sm" bind:value={st.cloud} options={[{ value: 'points', label: 'Points' }, { value: 'density', label: 'Density' }]} />
    <Segmented label="Marking tool" size="sm" bind:value={st.brushTool} options={[{ value: 'lasso', label: 'Lasso' }, { value: 'box', label: 'Box' }]} />
  </div>

  {#if q.error && !d}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if d && d.nTotal === 0}
    <EmptyState
      title="No samples with both {st.xCurve} and {st.yCurve}"
      message={d.nNonPositive ? `${fmt.plural(d.nNonPositive, 'sample')} were dropped as ≤ 0 on a log axis.` : undefined}
      icon="filter"
    ><FilterRules /></EmptyState>
  {:else if d}
    <Crossplot data={d} cloud={st.cloud} tool={st.brushTool} {fits} {hoverFit} oncolors={(c) => (colors = c)} />

    <div class="below">
      <p class="stats">
        n = <strong>{fmt.int(d.nTotal)}</strong>
        <span class="sep">·</span>Pearson r <strong>{fmt.fixed(d.pearson, 3)}</strong>{d.x.log || d.y.log ? ' (log space)' : ''}
        <span class="sep">·</span>Spearman ρ <strong>{fmt.fixed(d.spearman, 3)}</strong>
        {#if d.decimated}<span class="sep">·</span>decimated: showing {fmt.int(d.nShown)} of {fmt.int(d.nTotal)} points{showDensity && st.cloud === 'points' ? ', shading = all samples' : ''}{/if}
        {#if d.nNonPositive}<span class="sep">·</span>{fmt.plural(d.nNonPositive, 'sample')} ≤ 0 off the log axis{/if}
      </p>
      <div class="legend-row">
        {#if colors.legend.length && st.cloud === 'points'}<Legend items={colors.legend} shape="dot" />{/if}
        {#if d.color?.kind === 'continuous' && colors.domain}
          <Colorbar domain={colors.domain} interpolator={propertyScale(d.color.name)} label={d.color.name} unit={d.color.unit} scale={d.color.log ? 'log' : 'linear'} length={160} ticks={3} />
        {/if}
        {#if st.cloud === 'density' || d.decimated}
          <span class="dens"><span class="dens-sw" style:background={st.cloud === 'density' ? sequential()(0.7) : withAlpha(theme.ink2, 0.25)}></span>{st.cloud === 'density' ? 'samples per cell (log scale)' : 'gray shading: all samples per cell'}</span>
        {/if}
        {#if ui.highlightedWell && d.wells.includes(ui.highlightedWell)}
          <span class="dens"><span class="dot" style:background={theme.highlight}></span>{ui.highlightedWell} (highlighted)</span>
        {/if}
        <span class="dens hint">drag to {st.brushTool} points and mark them in every view</span>
      </div>
      {#if fits.length}
        <table class="fits">
          <thead><tr><th></th><th class="l" title={d.fit?.method === 'rma' ? 'Reduced major axis describes the relation when both axes carry error; it is not a predictor. Use Linear to predict y from x (e.g. a perm transform).' : 'Ordinary least squares predicts y from x (conditional mean). In log10(y) the back-transform is the conditional median, not the mean.'}>Fit ({d.fit?.method === 'rma' ? 'reduced major axis: describes the relation' : 'least squares: predicts y from x'})</th><th>n</th><th>r²</th><th class="l">Equation</th></tr></thead>
          <tbody>
            {#each fits as f (f.key)}
              <tr onpointerenter={() => (hoverFit = f.key)} onpointerleave={() => (hoverFit = null)}>
                <td><svg width="18" height="8" aria-hidden="true"><line x1="1" x2="17" y1="4" y2="4" stroke={f.color} stroke-width="2.5" stroke-linecap="round" /></svg></td>
                <td class="l" class:strong={f.key === 'all'}>{f.label}</td>
                <td>{fmt.int(f.n)}</td>
                <td>{f.r2 == null ? '–' : fmt.fixed(f.r2, 3)}</td>
                <td class="l mono">{f.equation || 'undefined (too few samples or no spread)'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>
  {/if}
  <LoadingVeil show={q.loading && !d} />
</Card>

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    align-items: center;
    margin-bottom: 8px;
  }
  .below {
    margin-top: 6px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .stats {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .stats strong {
    color: var(--ink);
    font-weight: 600;
  }
  .sep {
    margin: 0 6px;
    color: var(--ink-3);
  }
  .legend-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 20px;
    align-items: center;
  }
  .dens {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .dens-sw {
    width: 12px;
    height: 12px;
    border-radius: 2px;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .fits {
    border-collapse: collapse;
    font-size: var(--fs-sm);
    width: 100%;
  }
  .fits th {
    font-weight: 500;
    color: var(--ink-2);
    text-align: right;
    padding: 4px 8px;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  .fits td {
    padding: 3px 8px;
    text-align: right;
    border-bottom: 1px solid var(--grid);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .fits .l {
    text-align: left;
  }
  .fits td:first-child {
    width: 20px;
    padding-right: 0;
  }
  .fits .strong {
    font-weight: 600;
  }
  .fits tr:hover td {
    background: var(--surface-hover);
  }
  .mono {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
  }
  .foot {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin-top: 6px;
  }
</style>
