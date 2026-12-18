<!--
  Results of `interpolate_map`: which model / method was actually used (and the backend's
  warnings, prominently), then leave-one-out cross-validation: observed vs predicted with the
  1:1 line, error statistics and the per-well table. Click a point / row -> highlighted well.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import type { CurveInfo } from '$lib/api/types';
  import type { CrossValidationPoint, InterpolateMapResult } from '$lib/api/types.spatial';
  import type { ApiCallError } from '$lib/api/client';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Warnings from './Warnings.svelte';
  import { formatValue, variableTitle } from './variables';

  interface Props {
    data: InterpolateMapResult | undefined;
    loading: boolean;
    stale: boolean;
    error: ApiCallError | null;
    onretry: () => void;
    curve: CurveInfo | undefined;
  }
  let { data, loading, stale, error, onretry, curve }: Props = $props();

  const ALGO: Record<string, string> = { kriging: 'Kriging', idw: 'Inverse distance', trend: 'Polynomial trend', nearest: 'Nearest well' };
  const SOURCE: Record<string, string> = { fitted: 'auto-fitted', given: 'manual', fallback: 'assumed (not fitted)' };
  /** how far off the kriging std is, from MSSE (std ratio = sqrt(MSSE)) */
  const stdOff = (r: number | null | undefined) =>
    r == null ? '' : r > 1.41 ? `std ~${fmt.fixed(r, 1)}× too small` : r < 0.71 ? `std ~${fmt.fixed(1 / r, 1)}× too large` : 'std consistent';

  const fv = (v: number | null | undefined) => (data ? formatValue(v, data.variable, curve) : fmt.num(v));
  /** errors / std in value units: no percent formatting for N/G differences */
  const fe = (v: number | null | undefined) => (data?.variable === 'ntg' ? fmt.num(v) : fv(v));

  const method = $derived.by(() => {
    if (!data) return '';
    const a = ALGO[data.algorithm] ?? data.algorithm;
    if (data.algorithm === 'kriging') return data.trendOrder ? `Universal kriging (${data.trendOrder === 1 ? 'linear' : 'quadratic'} drift)` : 'Ordinary kriging';
    if (data.algorithm === 'idw') return `${a}, power ${fmt.num(data.power)}${data.neighbours ? `, ${data.neighbours} nearest` : ''}`;
    if (data.algorithm === 'trend') return `${a}, order ${data.trendOrder || 1}`;
    return a;
  });

  /** axis ticks: plain numbers (percent for N/G); the unit goes in the axis label */
  const tickF = (v: number) => (data?.variable === 'ntg' ? fmt.pct(v) : fmt.num(v));
  const axisUnit = $derived.by(() => {
    if (!data || data.variable === 'ntg') return '';
    const u = data.curve ? curve?.unit : 'm';
    return u ? ` (${u})` : '';
  });

  const cv = $derived(data?.crossValidation ?? null);
  const cvRows = $derived(cv?.points ?? []);
  const sum = $derived(cv?.summary);

  /** the well a CV point belongs to (merged locations are "A + B") */
  const firstWell = (p: CrossValidationPoint) => p.well.split(' + ')[0];
  let hovered = $state<CrossValidationPoint | null>(null);

  const cvColumns = [
    { key: 'well', label: 'Well' },
    { key: 'observed', label: 'Observed', format: (v: unknown) => fv(v as number) },
    { key: 'predicted', label: 'Predicted', format: (v: unknown) => fv(v as number) },
    { key: 'error', label: 'Error', title: 'predicted − observed', format: (v: unknown) => fe(v as number) },
    { key: 'std', label: 'Kriging std', format: (v: unknown) => fe(v as number) },
  ];
</script>

<Card
  title="Surface"
  subtitle={data ? `${variableTitle(data.variable, data.curve ?? undefined)} · ${data.zone} · n = ${fmt.plural(data.n, 'well')}` : 'Interpolated map'}
  {stale}
>
  {#if error}
    <ErrorNotice {error} {onretry} compact />
  {:else if data}
    <div class="stack">
      <!-- the map is the result; how it was made is one click away -->
      <details class="notes" data-map-details>
      <summary>{method}{data.model ? ` · ${data.model.type}, range ${fmt.metres(data.model.range)}` : ''}</summary>
      <dl class="kv">
        <dt>Method</dt><dd>{method}</dd>
        {#if data.model}
          <dt>Variogram</dt>
          <dd>
            {data.model.type} · nugget {fmt.num(data.model.nugget)} · sill {fmt.num(data.model.sill)} · range {fmt.metres(data.model.range)}
            {#if data.model.ratio < 1}· anisotropy {fmt.deg(data.model.azimuth)}, ratio {fmt.fixed(data.model.ratio, 2)}{/if}
          </dd>
          <dt>Model source</dt><dd class:warn={data.modelSource === 'fallback'}>{SOURCE[data.modelSource ?? ''] ?? '–'}</dd>
          {#if data.stdNote}<dt>Kriging std</dt><dd class:warn={data.stdCalibrated === false} title={data.stdNote}>{data.stdCalibrated === false ? 'not calibrated' : data.stdCalibrated ? 'consistent with cross-validation' : data.stdNote}</dd>{/if}
        {/if}
        <dt>Locations</dt>
        <dd>{fmt.int(data.nLocations)}{data.merged.length ? ` (${data.merged.length} merged: ${data.merged.map((m) => m.wells.join(' + ')).join('; ')})` : ''}</dd>
        <dt>Grid</dt>
        <dd>{data.grid.nx} × {data.grid.ny} cells of {fmt.metres(data.grid.dx)}{data.mask.nMasked ? ` · ${fmt.int(data.mask.nMasked)} masked` : ''}</dd>
        <dt>Estimate</dt>
        <dd>
          {fv(data.range.min)} – {fv(data.range.max)}, mean {fv(data.range.mean)}{data.bounds?.clipped ? ' (clipped to physical limits)' : ''}
        </dd>
      </dl>
      </details>
      {#if data.warnings.length || (data.modelNote && data.modelSource !== 'fallback')}
        <!-- the notes in full, on demand: the map carries a one-line chip for them -->
        <details class="notes" data-map-notes>
          <summary>Notes ({data.warnings.length + (data.modelNote && data.modelSource !== 'fallback' ? 1 : 0)})</summary>
          <Warnings items={data.warnings} />
          {#if data.modelNote && data.modelSource !== 'fallback'}<Warnings tone="info" items={[data.modelNote]} />{/if}
        </details>
      {/if}
    </div>
  {:else}
    <div class="ph"><LoadingVeil show={loading} label="Interpolating" /></div>
  {/if}
</Card>

{#if data && cv}
  <Card title="Cross-validation" subtitle="Leave-one-out · n = {fmt.int(sum?.n)}" {stale}>
    {#snippet table()}
      <DataTable rows={cvRows} columns={cvColumns} rowKey="well" dense maxHeight="320px" exportName="map-cross-validation"
        selectedKey={cvRows.find((p) => p.well.split(' + ').includes(ui.highlightedWell ?? ''))?.well ?? null}
        onrowclick={(r) => (ui.highlightedWell = firstWell(r))} />
    {/snippet}
    <div class="tiles">
      <div class="t"><span class="l">ME (bias)</span><span class="v">{fe(sum?.me != null && Math.abs(sum.me) < 1e-9 * (sum.rmse || 1) ? 0 : sum?.me)}</span></div>
      <div class="t"><span class="l">RMSE</span><span class="v">{fe(sum?.rmse)}</span></div>
      <div class="t"><span class="l">MAE</span><span class="v">{fe(sum?.mae)}</span></div>
      <div class="t"><span class="l">r</span><span class="v">{fmt.fixed(sum?.r, 2)}</span></div>
      {#if sum?.msse != null}
        <div class="t" title="Mean squared standardised error: about 1 when the kriging variance is honest; the std is off by about √MSSE">
          <span class="l">MSSE</span><span class="v">{fmt.fixed(sum.msse, 2)}</span>
          <span class="s" class:bad={sum.msse < 0.5 || sum.msse > 2}>{stdOff(sum.stdRatio)}</span>
        </div>
      {/if}
    </div>
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div class="scatter" onclick={() => hovered && (ui.highlightedWell = firstWell(hovered))}>
      <PlotFigure
        height={230}
        label="Observed against leave-one-out predicted values"
        onvalue={(v) => (hovered = (v as CrossValidationPoint | null) ?? null)}
        plot={(ctx) => {
          const vals = cvRows.flatMap((p) => [p.observed, p.predicted]);
          let lo = Math.min(...vals);
          let hi = Math.max(...vals);
          const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
          lo -= pad;
          hi += pad;
          const hiWell = ui.highlightedWell;
          const isHi = (p: CrossValidationPoint) => !!hiWell && p.well.split(' + ').includes(hiWell);
          return {
            marginLeft: 48,
            marginTop: 20,
            x: { domain: [lo, hi], label: `Observed${axisUnit}`, grid: true, ticks: 4, tickFormat: tickF },
            y: { domain: [lo, hi], label: `Predicted${axisUnit}`, grid: true, ticks: 4, tickFormat: tickF },
            marks: [
              Plot.line([[lo, lo], [hi, hi]], { stroke: ctx.theme.axis, strokeWidth: 1 }),
              Plot.dot(cvRows, { x: 'observed', y: 'predicted', r: 4.5, fill: ctx.theme.cat[0], stroke: ctx.theme.surface, strokeWidth: 2 }),
              Plot.dot(cvRows.filter(isHi), { x: 'observed', y: 'predicted', r: 7, stroke: ctx.theme.highlight, strokeWidth: 2 }),
              Plot.tip(cvRows, Plot.pointer({
                x: 'observed', y: 'predicted', maxRadius: 24,
                title: (p: CrossValidationPoint) => `${p.well}\nobserved ${fv(p.observed)}\npredicted ${fv(p.predicted)}\nerror ${fe(p.error)}${p.std != null ? `\nkriging std ${fe(p.std)}` : ''}`,
              })),
            ],
          };
        }}
      />
    </div>
  </Card>
{/if}

<style>
  .notes summary {
    cursor: pointer;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    margin-bottom: 6px;
  }
  .stack {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .kv {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 4px 12px;
    margin: 0;
    font-size: var(--fs-sm);
  }
  dt {
    color: var(--ink-2);
  }
  dd {
    margin: 0;
    color: var(--ink);
    min-width: 0;
    overflow-wrap: anywhere;
  }
  dd.warn {
    font-weight: 600;
  }
  .ph {
    position: relative;
    height: 80px;
  }
  .tiles {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    margin-bottom: 8px;
  }
  .t {
    display: flex;
    flex-direction: column;
  }
  .l {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .v {
    font-size: var(--fs-md);
    font-weight: 600;
  }
  .s {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .s.bad {
    color: var(--ink);
    font-weight: 600;
  }
  .scatter {
    cursor: pointer;
  }
</style>
