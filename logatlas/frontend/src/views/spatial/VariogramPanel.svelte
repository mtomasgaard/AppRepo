<!--
  One variogram card (vertical or horizontal): experimental variogram + model chart, the model
  editor (type / nugget / sill / range with sliders, Auto-fit, fitted-vs-manual indicator) and
  the experimental settings (lag, number of lags, layers, azimuth). Backend warnings inline.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type {
    HorizontalVariogramResult,
    ModelType,
    VariogramModelSpec,
    VariogramParams,
    VariogramResult,
    VerticalVariogramResult,
  } from '$lib/api/types.spatial';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import VariogramChart from './VariogramChart.svelte';
  import ParamSlider from './ParamSlider.svelte';
  import Warnings from './Warnings.svelte';
  import { sv } from './state.svelte';
  import { sig } from './numfmt';
  import { MODEL_TYPES, gammaAt, niceStep, roundTo } from './model';

  interface Props {
    direction: 'vertical' | 'horizontal';
    curve: string;
    zone: string | null;
  }
  let { direction, curve, zone }: Props = $props();

  const ed = $derived(direction === 'vertical' ? sv.vertical : sv.horizontal);
  const vertical = $derived(direction === 'vertical');
  const minPairs = $derived(vertical ? 30 : 10);

  // A manual model belongs to its curve/zone/transform: drop it when those change.
  const ctx = $derived(`${curve}|${zone}|${sv.transform}|${sv.standardize}`);
  let lastCtx = untrack(() => ctx);
  $effect(() => {
    if (ctx !== lastCtx) {
      lastCtx = ctx;
      untrack(() => {
        ed.manual = false;
        ed.model = null;
      });
    }
  });

  const baseParams = $derived.by<VariogramParams>(() => {
    const p: VariogramParams = {
      curve,
      zone,
      filter: filter.value,
      direction,
      transform: sv.transform,
      standardize: sv.standardize,
    };
    if (ed.nLags != null) p.nLags = ed.nLags;
    if (ed.lag != null) p.lag = ed.lag;
    if (vertical) {
      p.coordinate = sv.coordinate;
    } else {
      p.nLayers = sv.nLayers;
      if (sv.azimuth != null) {
        p.azimuth = sv.azimuth;
        p.azimuthTolerance = sv.azimuthTolerance;
      }
    }
    return p;
  });

  const q = createQuery<VariogramResult>(() => ({
    method: 'variogram',
    params: { ...baseParams, perWell: vertical },
  }));
  // fit quality of a manual model (same experimental variogram, model given)
  const mq = createQuery<VariogramResult>(
    () => (ed.manual && ed.model ? { method: 'variogram', params: { ...baseParams, model: ed.model } } : null),
    { debounceMs: 300 },
  );

  const res = $derived(q.data);
  $effect(() => {
    const r = res ?? null;
    untrack(() => {
      if (direction === 'vertical') sv.vResult = (r as VerticalVariogramResult) ?? null;
      else sv.hResult = (r as HorizontalVariogramResult) ?? null;
    });
  });

  const model = $derived(ed.effective(res));
  const quality = $derived.by(() => {
    if (!res) return null;
    if (ed.manual) return mq.data && !mq.loading ? mq.data.fitQuality : null;
    if (ed.fitType !== 'best') return res.candidates.find((c) => c.type === ed.fitType) ?? null;
    return res.fitQuality;
  });

  /** extend the lag axis to show the FITTED range when it lies a little beyond the last lag
   *  (from the fit, not the edited model, so the axis does not jump while dragging) */
  const xHint = $derived.by(() => {
    const a = res?.model?.range;
    const e = res ? res.edges[res.edges.length - 1] : 0;
    return a && a > e && a < 2.5 * e ? a * 1.08 : undefined;
  });
  const lastEdge = $derived(res ? res.edges[res.edges.length - 1] : 1);
  const sillRef = $derived(res?.theoreticalSill ?? 1);
  const limits = $derived({
    range: Math.max(lastEdge * 1.5, model?.range ?? 0),
    sill: Math.max(sillRef * 2, model?.sill ?? 0),
  });

  function edit(key: 'nugget' | 'sill' | 'range', v: number | null) {
    if (v == null || !model) return;
    const m: VariogramModelSpec = { ...model, [key]: v };
    if (key === 'nugget' && m.nugget > m.sill) m.sill = m.nugget;
    if (key === 'sill' && m.sill < m.nugget) m.nugget = m.sill;
    ed.model = m;
    ed.manual = true;
  }
  function setType(t: ModelType | 'best') {
    if (ed.manual && model && t !== 'best') {
      ed.model = { ...model, type: t };
    } else {
      ed.fitType = t;
      ed.manual = false;
    }
  }
  /** start a hand-entered model when the fit failed: spherical, no nugget, sill = variance, range = half the lag span */
  function startManual() {
    ed.model = { type: 'spherical', nugget: 0, sill: roundTo(sillRef, niceStep(sillRef * 2)), range: roundTo(lastEdge / 2, niceStep(lastEdge)) };
    ed.manual = true;
  }
  function autofit() {
    ed.manual = false;
    ed.model = null;
  }

  const typeOptions = $derived([
    ...(ed.manual ? [] : [{ value: 'best' as const, label: `Best${res?.model ? `: ${res.model.type}` : ' fit'}` }]),
    ...MODEL_TYPES,
  ]);
  const typeValue = $derived<ModelType | 'best'>(ed.manual ? (model?.type ?? 'spherical') : ed.fitType);

  const azimuthOptions = [
    { value: -1, label: 'Omnidirectional' },
    ...[0, 22.5, 45, 67.5, 90, 112.5, 135, 157.5].map((a) => ({ value: a, label: `${a}°` })),
  ];

  const subtitle = $derived.by(() => {
    if (!res) return vertical ? 'Within-well pairs' : 'Between-well pairs, same zone layer';
    const lag = `lag ${fmt.num(res.lag)} m${res.autoLag ? ' (auto)' : ''}`;
    if (vertical) {
      return `n = ${fmt.int(res.n)} nodes from ${fmt.int(res.nSamples)} samples · ${fmt.plural(res.nWells, 'well')} · ${lag}`;
    }
    const h = res as HorizontalVariogramResult;
    return `n = ${fmt.int(res.n)} pseudo-blocks · ${fmt.plural(res.nWells, 'well')} · ${lag} · ${h.azimuth == null ? 'omnidirectional' : `azimuth ${h.azimuth}° ± ${h.azimuthTolerance}°`}`;
  });

  const tableRows = $derived.by(() => {
    if (!res) return [];
    return res.lags.h.map((h, i) => ({
      k: i + 1,
      from: res.edges[i],
      to: res.edges[i + 1],
      h,
      gamma: res.lags.gamma[i],
      nPairs: res.lags.nPairs[i],
      model: model && h != null ? gammaAt(model, h) : null,
    }));
  });
  const sillText = $derived(sv.standardize ? 'sill 1 (standardised)' : `sill = variance ${sig(sillRef)}`);
  const lowPairs = $derived(res ? res.lags.nPairs.filter((n) => n > 0 && n < minPairs).length : 0);
</script>

<Card title={vertical ? 'Vertical variogram' : 'Horizontal variogram'} {subtitle} stale={q.stale}>
  {#snippet actions()}
    {#if vertical && res?.perWell?.length}
      <Toggle label="Per well" checked={sv.showPerWell} onchange={(c) => (sv.showPerWell = c)} />
    {/if}
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="k"
      dense
      maxHeight="360px"
      exportName="variogram-{direction}-{curve}"
      columns={[
        { key: 'k', label: 'Lag #' },
        { key: 'from', label: 'From', unit: 'm' },
        { key: 'to', label: 'To', unit: 'm' },
        { key: 'h', label: 'Mean h', unit: 'm' },
        { key: 'gamma', label: 'γ experimental' },
        { key: 'nPairs', label: 'Pairs', format: (v) => fmt.int(v as number) },
        { key: 'model', label: 'γ model' },
      ]}
    />
  {/snippet}

  {#if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res}
    {#if q.error}<ErrorNotice error={q.error} compact onretry={q.refetch} />{/if}
    {#if res.n === 0 || res.lags.nPairs.every((n) => n === 0)}
      <EmptyState compact icon="info" title="No pairs" message="No data pairs for this curve and zone with the current filter." />
    {:else}
      <VariogramChart
        lags={res.lags}
        edges={res.edges}
        {model}
        {sillRef}
        sillLabel={sillText}
        {minPairs}
        perWell={vertical && sv.showPerWell ? (res as VerticalVariogramResult).perWell : null}
        xLabel={vertical ? `Vertical lag (m, ${sv.coordinate === 'tvdss' ? 'TVDSS' : 'stratigraphic'})` : 'Horizontal lag (m)'}
        stale={q.stale}
        xMaxHint={xHint}
      />
      <div class="legend">
        <span><i class="dot"></i>experimental (area ∝ pairs)</span>
        <span><i class="dot hollow"></i>&lt; {minPairs} pairs, not fitted{lowPairs ? ` (${lowPairs})` : ''}</span>
        <span><i class="ln"></i>model (▲ range, ▸ nugget on the axes)</span>
        {#if vertical && sv.showPerWell && (res as VerticalVariogramResult).perWell?.length}
          <span><i class="ln thin"></i>per well{ui.highlightedWell ? ` · ${ui.highlightedWell} in ink` : ''}</span>
        {/if}
      </div>
    {/if}
    <Warnings items={res.warnings} />

    <!-- model editor -->
    <div class="editor" aria-label="Variogram model">
      <div class="ed-head">
        <Select label="Model" options={typeOptions} value={typeValue} onchange={setType} width="184px" />
        <span class="badge" class:manual={ed.manual} title={ed.manual ? 'Parameters edited by hand' : 'Least-squares fit weighted by the pairs per lag'}>
          {ed.manual ? 'Manual' : 'Fitted'}
        </span>
        <span class="quality num">
          {#if quality}<span title="pair-weighted R²; in brackets every lag counted equally">R² {fmt.fixed(quality.r2, 2)} ({fmt.fixed(quality.r2Unweighted, 2)} unweighted)</span> · RMSE {sig(quality.rmse)} · {quality.nLagsUsed} lags{:else if ed.manual && mq.loading}evaluating…{:else if !model}no model could be fitted{/if}
        </span>
        <span class="grow"></span>
        <Button size="sm" icon="refresh" disabled={!ed.manual} onclick={autofit}>Auto-fit</Button>
      </div>
      {#if !model}
        <div class="nomodel">
          <span>No model could be fitted to these lags. You can still enter one from geological knowledge or analogues.</span>
          <Button size="sm" onclick={startManual}>Enter a model</Button>
        </div>
      {:else}
        <div class="params">
          <ParamSlider label="Nugget" value={model.nugget} max={limits.sill} step={niceStep(limits.sill)} onchange={(v) => edit('nugget', v)}
            detail={model.sill > 0 ? `${fmt.pct(model.nugget / model.sill)} of sill` : ''} />
          <ParamSlider label="Sill" value={model.sill} max={limits.sill} step={niceStep(limits.sill)} onchange={(v) => edit('sill', v)}
            detail={sv.standardize ? 'standardised' : sillRef > 0 ? `${fmt.pct(model.sill / sillRef)} of variance` : ''} />
          <ParamSlider label="Range" value={model.range} max={limits.range} step={niceStep(limits.range)} unit="m" onchange={(v) => edit('range', v)}
            detail={model.type === 'spherical' ? 'reaches sill' : 'practical (95 %)'} />
        </div>
      {/if}
      <div class="exp">
        <NumberField label="Lag" unit="m" placeholder={fmt.num(res.lag)} value={ed.lag} min={0} width="96px"
          onchange={(v) => (ed.lag = v && v > 0 ? roundTo(v, niceStep(v * 50)) : null)} />
        <NumberField label="Lags" placeholder={String(res.nLags)} value={ed.nLags} min={3} max={60} step={1} width="64px"
          onchange={(v) => (ed.nLags = v == null ? null : Math.round(v))} />
        {#if vertical}
          <Segmented label="Vertical coordinate" size="sm" bind:value={sv.coordinate}
            options={[{ value: 'tvdss', label: 'TVDSS' }, { value: 'stratigraphic', label: 'Stratigraphic' }]} />
        {:else}
          <NumberField label="Layers" value={sv.nLayers} min={1} max={50} step={1} width="56px"
            onchange={(v) => (sv.nLayers = v == null ? 10 : Math.round(v))} />
          <Select label="Azimuth" options={azimuthOptions} value={sv.azimuth ?? -1} width="150px"
            onchange={(v) => (sv.azimuth = v < 0 ? null : v)} />
          {#if sv.azimuth != null}
            <NumberField label="±" unit="°" value={sv.azimuthTolerance} min={5} max={90} width="64px"
              onchange={(v) => (sv.azimuthTolerance = v ?? 22.5)} />
          {/if}
        {/if}
        {#if ed.lag != null || ed.nLags != null}
          <Button size="sm" variant="ghost" onclick={() => { ed.lag = null; ed.nLags = null; }}>Auto lag</Button>
        {/if}
      </div>
    </div>
  {/if}
  <LoadingVeil show={q.loading && !res} />
</Card>

<style>
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin: 4px 0 0 58px;
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--cat-1);
  }
  .dot.hollow {
    background: transparent;
    border: 1.5px solid var(--cat-1);
  }
  .ln {
    width: 14px;
    height: 2px;
    background: var(--cat-2);
    border-radius: 1px;
  }
  .ln.thin {
    height: 1px;
    background: var(--ink-2);
    opacity: 0.6;
  }
  .editor {
    margin-top: 12px;
    border-top: 1px solid var(--border);
    padding-top: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .ed-head,
  .exp {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px 14px;
  }
  .grow {
    flex: 1;
  }
  .badge {
    font-size: var(--fs-xs);
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 10px;
    background: var(--surface-2);
    color: var(--ink-2);
    border: 1px solid var(--border);
  }
  .badge.manual {
    background: var(--accent-wash);
    color: var(--accent-ink);
    border-color: transparent;
  }
  .quality {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .params {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px;
  }
  .exp {
    padding-top: 2px;
  }
  .nomodel {
    display: flex;
    align-items: center;
    gap: 12px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
</style>
