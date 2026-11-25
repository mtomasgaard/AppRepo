<!--
  Lateral trend surface statistics: fit quality and significance, gradient direction and
  magnitude, Moran's I of values and residuals ("is there structure left after the trend?"),
  and the per-well residual table.
-->
<script lang="ts">
  import type { CurveInfo } from '$lib/api/types';
  import type { ApiCallError } from '$lib/api/client';
  import type { LateralTrendResult, MoranResult } from '$lib/api/types.spatial';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Warnings from './Warnings.svelte';
  import { formatValue, variableTitle } from './variables';

  interface Props {
    data: LateralTrendResult | undefined;
    loading: boolean;
    stale: boolean;
    error: ApiCallError | null;
    onretry: () => void;
    curve: CurveInfo | undefined;
  }
  let { data, loading, stale, error, onretry, curve }: Props = $props();

  const fv = (v: number | null | undefined) => (data ? formatValue(v, data.variable, curve) : fmt.num(v));
  const fr = (v: number | null | undefined) => (data?.variable === 'ntg' ? fmt.num(v) : fv(v));
  const pv = (p: number | null | undefined) => (p == null ? '–' : p < 0.001 ? '< 0.001' : fmt.fixed(p, 3));
  const moran = (m: MoranResult | null) => (m ? `I = ${fmt.fixed(m.i, 2)} (E ${fmt.fixed(m.expected, 2)}), p ${pv(m.pValue)}` : 'not computed (fewer than 4 wells)');
  const perKmUnit = $derived(data?.variable === 'ntg' ? ' /km' : ` ${curve && data?.curve ? curve.unit : 'm'}/km`);

  const columns = [
    { key: 'well', label: 'Well' },
    { key: 'value', label: 'Value', format: (v: unknown) => fv(v as number) },
    { key: 'fitted', label: 'Trend', format: (v: unknown) => fv(v as number) },
    { key: 'residual', label: 'Residual', title: 'value − trend', format: (v: unknown) => fr(v as number) },
  ];
</script>

<Card
  title="Lateral trend"
  subtitle={data ? `${variableTitle(data.variable, data.curve ?? undefined)} · ${data.zone} · order ${data.order} · n = ${fmt.plural(data.n, 'well')}` : 'Polynomial trend surface'}
  {stale}
>
  {#snippet table()}
    <DataTable rows={data?.wells ?? []} {columns} rowKey="well" dense maxHeight="320px" exportName="map-trend-residuals"
      selectedKey={ui.highlightedWell} onrowclick={(r) => (ui.highlightedWell = r.well)} />
  {/snippet}
  {#if error}
    <ErrorNotice {error} {onretry} compact />
  {:else if data}
    <div class="stack">
      <Warnings items={data.warnings} />
      <dl class="kv">
        <dt>R²</dt><dd>{fmt.fixed(data.r2, 2)} (adjusted {fmt.fixed(data.r2Adjusted, 2)})</dd>
        <dt>Significance</dt>
        <dd>
          F = {fmt.num(data.fStatistic)}, p {pv(data.pValue)}{data.pValueIndicative ? ' (indicative)' : ''}{data.pValue != null && data.pValue > 0.05 ? ' – not significant at 5 %' : ''}
          <span class="note block">p {data.pValueNote}</span>
        </dd>
        {#if data.gradient}
          <dt>Gradient</dt>
          <dd>increases towards {fmt.deg(data.gradient.azimuth)} at {fmt.num(data.gradient.perKm)}{perKmUnit}</dd>
        {/if}
        <dt>Residual std</dt><dd>{fr(data.residualStd)}</dd>
        <dt>Moran's I, values</dt><dd>{moran(data.moranValues)}</dd>
        <dt>…of residuals</dt>
        <dd>
          {moran(data.moranResiduals)}
          {#if data.moranResiduals && data.moranResiduals.pValue > 0.05 && data.n < 20}
            <span class="note block">not significant – but with {data.n} wells this test detects little: no evidence either way</span>
          {/if}
        </dd>
      </dl>
      <p class="note">Markers can show residuals (value − trend) on the diverging scale: red above the trend, blue below.</p>
    </div>
  {:else}
    <div class="ph"><LoadingVeil show={loading} label="Fitting trend" /></div>
  {/if}
</Card>

<style>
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
    min-width: 0;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .note.block {
    display: block;
    margin-top: 2px;
  }
  .ph {
    position: relative;
    height: 80px;
  }
</style>
