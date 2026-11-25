<!--
  Vertical trend within one zone. y = position in the zone (top at the top): proportional 0..1,
  metres below the top, or metres above the base. Continuous curves: field mean (2px), P10-P90
  envelope (10 % wash), per-well layer means as thin low-contrast lines (highlighted well in ink,
  click a line to highlight). Discrete curves: the vertical proportion curve as 100 % stacked
  horizontal bars per layer in code colours. A slim strip on the right shows contributing wells
  per layer.
-->
<script lang="ts">
  import { scaleLinear, scaleLog } from 'd3-scale';
  import { line, area } from 'd3-shape';
  import { createQuery } from '$lib/api/query.svelte';
  import { shapeOf } from '$lib/api/client';
  import type { VerticalTrendResult, VerticalTrendContinuousResult, VerticalTrendDiscreteResult } from '$lib/api/types.stats';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { chartTheme, codeColor, curveColor, withAlpha } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { sv } from './state.svelte';
  import { sig } from './numfmt';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  const q = createQuery<VerticalTrendResult>(() =>
    zone
      ? {
          method: 'vertical_trend',
          params: { curve, zone, filter: filter.value, nLayers: sv.vtLayers, reference: sv.vtReference },
        }
      : null,
  );
  const res = $derived(q.data);
  const info = $derived(project.curve(curve));
  const t = $derived(chartTheme());
  const color = $derived(curveColor(curve));
  const hl = $derived(ui.highlightedWell);

  const H = 380;
  const M = { top: 10, right: 56, bottom: 40, left: 56 };
  const STRIP = 36;
  let width = $state(0);
  const iw = $derived(Math.max(60, width - M.left - M.right));
  const ih = H - M.top - M.bottom;

  const prop = $derived(res?.reference === 'proportional');
  const nL = $derived(res?.layerCentre.length ?? 0);
  const yMax = $derived(res ? (prop ? 1 : Math.max(...res.layerBase)) : 1);
  /** 'base' = metres ABOVE the base: base at the bottom, so larger values go up */
  const y = $derived(
    res?.reference === 'base' ? scaleLinear().domain([0, yMax]).range([ih, 0]) : scaleLinear().domain([0, yMax]).range([0, ih]),
  );
  const yLabel = $derived(
    res?.reference === 'top' ? 'Metres below zone top (TVD)' : res?.reference === 'base' ? 'Metres above zone base (TVD)' : 'Proportional position (0 = top, 1 = base)',
  );

  const cont = $derived(res?.kind === 'continuous' ? (res as VerticalTrendContinuousResult) : null);
  const disc = $derived(res?.kind === 'discrete' ? (res as VerticalTrendDiscreteResult) : null);
  const logX = $derived(!!info && info.scale === 'log');

  const perWellRows = $derived.by(() => {
    if (!cont) return [];
    const [nw, nl] = shapeOf(cont.perWell);
    return Array.from({ length: nw }, (_, w) => ({
      well: cont.wells[w],
      v: Array.from({ length: nl }, (_, k) => cont.perWell[w * nl + k]),
    }));
  });
  const x = $derived.by(() => {
    let lo = Infinity;
    let hi = -Infinity;
    if (cont) {
      for (const arr of [cont.p10, cont.p90, cont.mean]) for (const v of arr) if (v != null && (!logX || v > 0)) ((lo = Math.min(lo, v)), (hi = Math.max(hi, v)));
      for (const r of perWellRows) for (const v of r.v) if (Number.isFinite(v) && (!logX || v > 0)) ((lo = Math.min(lo, v)), (hi = Math.max(hi, v)));
    }
    if (!Number.isFinite(lo)) ((lo = 0), (hi = 1));
    if (logX) return scaleLog().domain([lo, hi]).range([0, iw - STRIP - 12]).nice();
    const pad = (hi - lo) * 0.04 || 0.01;
    return scaleLinear().domain([Math.max(lo >= 0 ? 0 : -Infinity, lo - pad), hi + pad]).range([0, iw - STRIP - 12]).nice();
  });
  const pw = $derived(iw - STRIP - 12);
  const xFmt = $derived(logX ? (v: number) => fmt.num(v) : tickFormat(x.domain()[1]));
  const xTicks = $derived(logX ? x.ticks(4).filter((_, i, a) => a.length <= 6 || i % 2 === 0) : x.ticks(Math.max(3, Math.floor(pw / 80))));

  const meanPath = $derived.by(() => {
    if (!cont) return '';
    return (
      line<number>()
        .defined((k) => cont.mean[k] != null)
        .x((k) => x(cont.mean[k]!))
        .y((k) => y(cont.layerCentre[k]))(Array.from({ length: nL }, (_, k) => k)) ?? ''
    );
  });
  const bandPath = $derived.by(() => {
    if (!cont) return '';
    const ok = (v: number | null) => v != null && (!logX || v > 0);
    return (
      area<number>()
        .defined((k) => ok(cont.p10[k]) && ok(cont.p90[k]))
        .y((k) => y(cont.layerCentre[k]))
        .x0((k) => x(cont.p10[k]!))
        .x1((k) => x(cont.p90[k]!))(Array.from({ length: nL }, (_, k) => k)) ?? ''
    );
  });
  function wellPath(v: number[]) {
    return (
      line<number>()
        .defined((k) => Number.isFinite(v[k]) && (!logX || v[k] > 0))
        .x((k) => x(v[k]))
        .y((k) => y(res!.layerCentre[k]))(Array.from({ length: nL }, (_, k) => k)) ?? ''
    );
  }

  // discrete: codes that occur, max 8 coloured (rest gray via codeColor)
  const codes = $derived.by(() => {
    if (!disc) return [];
    return disc.codes.map((c, i) => ({ ...c, i, global: disc.globalProportions[i] ?? 0 })).filter((c) => c.global > 0);
  });
  function prop01(ci: number, k: number) {
    if (!disc) return 0;
    const v = disc.proportions[ci * nL + k];
    return Number.isFinite(v) ? v : 0;
  }

  const maxWells = $derived(Math.max(1, ...(res?.nWells ?? [1])));
  const layerH = $derived(nL ? Math.abs(y(res!.layerBase[0]) - y(res!.layerTop[0])) : 0);

  let hover = $state<{ k: number; x: number; y: number } | null>(null);
  function move(e: PointerEvent) {
    if (!res) return;
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const py = e.clientY - box.top - M.top;
    let best = 0;
    for (let k = 0; k < nL; k++) if (Math.abs(y(res.layerCentre[k]) - py) < Math.abs(y(res.layerCentre[best]) - py)) best = k;
    hover = { k: best, x: e.clientX - box.left, y: e.clientY - box.top };
  }
  const posFmt = (v: number) => (prop ? fmt.fixed(v, 2) : `${fmt.num(v)} m`);
  const tipRows = $derived.by<TipRow[]>(() => {
    if (!hover || !res) return [];
    const k = hover.k;
    const rows: TipRow[] = [];
    if (cont) {
      rows.push({ label: 'mean', value: fmt.value(cont.mean[k], info), color, key: 'line' });
      rows.push({ label: 'P10 – P90', value: `${sig(cont.p10[k])} – ${sig(cont.p90[k])}` });
      const w = hl ? perWellRows.find((r) => r.well === hl) : null;
      if (w) rows.push({ label: hl!, value: fmt.value(w.v[k], info), color: t.highlight, key: 'line' });
    } else if (disc) {
      for (const c of codes) {
        const p = prop01(c.i, k);
        if (p > 0) rows.push({ label: c.name, value: fmt.pct(p), color: codeColor(curve, c.code), key: 'rect' });
      }
    }
    rows.push({ label: 'samples · wells', value: `${fmt.int(res.n[k])} · ${res.nWells[k]}` });
    return rows;
  });

  const tableRows = $derived.by(() => {
    if (!res) return [];
    return res.layerCentre.map((c, k) => {
      const r: Record<string, number | string | null> = { k: k + 1, top: res.layerTop[k], base: res.layerBase[k], n: res.n[k], nWells: res.nWells[k] };
      if (cont) Object.assign(r, { mean: cont.mean[k], p10: cont.p10[k], p50: cont.p50[k], p90: cont.p90[k] });
      if (disc) for (const c of codes) r[c.name] = prop01(c.i, k);
      return r;
    });
  });
  const tableCols = $derived([
    { key: 'k', label: 'Layer' },
    { key: 'top', label: 'From', unit: prop ? '' : 'm' },
    { key: 'base', label: 'To', unit: prop ? '' : 'm' },
    ...(cont
      ? [
          { key: 'mean', label: 'Mean', unit: info?.unit },
          { key: 'p10', label: 'P10' },
          { key: 'p50', label: 'P50' },
          { key: 'p90', label: 'P90' },
        ]
      : codes.map((c) => ({ key: c.name, label: c.name, format: (v: unknown) => fmt.pct(v as number) }))),
    { key: 'n', label: 'Samples', format: (v: unknown) => fmt.int(v as number) },
    { key: 'nWells', label: 'Wells' },
  ]);

  const subtitle = $derived(
    res
      ? `${zone} · n = ${fmt.int(res.nSamples)} positioned samples · ${fmt.plural(res.wells.length, 'well')}${res.nWellsExcluded ? ` · ${res.nWellsExcluded} excluded` : ''}`
      : `${zone ?? ''}`,
  );
</script>

<Card title={disc ? 'Vertical proportion curve' : 'Vertical trend'} {subtitle} stale={q.stale}>

  {#snippet table()}
    <DataTable rows={tableRows} columns={tableCols} rowKey="k" dense maxHeight="380px" exportName="vertical-trend-{curve}-{zone}" />
  {/snippet}

  <div class="ctl">
    <Segmented label="Reference" size="sm" bind:value={sv.vtReference}
      options={[{ value: 'proportional', label: 'Proportional' }, { value: 'top', label: 'From top' }, { value: 'base', label: 'From base' }]} />
    <NumberField label="Layers" hideLabel={false} value={sv.vtLayers} min={2} max={100} step={1} width="56px"
      onchange={(v) => (sv.vtLayers = v == null ? 20 : Math.round(v))} />
  </div>
  {#if !zone}
    <EmptyState compact title="Pick a zone" message="The vertical trend is computed within one zone." />
  {:else if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res && res.nSamples === 0}
    <EmptyState compact title="No positioned samples"
      message={res.excludedWells.length ? `Every run was excluded: ${res.excludedWells.map((w) => `${w.well} (${w.reason})`).join('; ')}` : 'No samples of this curve in the zone with the current filter.'} />
  {:else if res}
    <div class="wrap" bind:clientWidth={width} role="presentation">
      {#if width > 0}
        <svg {width} height={H} role="img" aria-label="Vertical trend" onpointermove={move} onpointerleave={() => (hover = null)}>
          <g transform="translate({M.left},{M.top})">
            {#each y.ticks(5) as v (v)}
              <line class="grid" x1="0" x2={pw} y1={y(v)} y2={y(v)} />
              <text class="tick" x="-8" y={y(v)} dy="0.32em" text-anchor="end">{prop ? fmt.fixed(v, 1) : fmt.num(v)}</text>
            {/each}
            {#if cont}
              {#each xTicks as v (v)}
                <line class="grid" x1={x(v)} x2={x(v)} y1="0" y2={ih} />
                <text class="tick" x={x(v)} y={ih + 16} text-anchor="middle">{xFmt(v)}</text>
              {/each}
              <path d={bandPath} fill={withAlpha(color, 0.12)} />
              {#each perWellRows as r (r.well)}
                {#if r.well !== hl}
                  <path d={wellPath(r.v)} fill="none" stroke={withAlpha(t.ink2, t.mode === 'dark' ? 0.32 : 0.28)} stroke-width="1" />
                {/if}
              {/each}
              <path d={meanPath} fill="none" stroke={color} stroke-width="2" stroke-linejoin="round" />
              {#each perWellRows as r (r.well)}
                {#if r.well === hl}
                  <path d={wellPath(r.v)} fill="none" stroke={t.highlight} stroke-width="2" />
                {/if}
                <!-- generous click target per well line -->
                <path
                  role="button"
                  tabindex="-1"
                  aria-label="Highlight {r.well}"
                  d={wellPath(r.v)}
                  fill="none"
                  stroke="transparent"
                  stroke-width="8"
                  style="cursor: pointer"
                  onclick={() => (ui.highlightedWell = hl === r.well ? null : r.well)}
                  onkeydown={() => {}}
                />
              {/each}
              <text class="label" x={pw / 2} y={ih + 34} text-anchor="middle">{curve}{info?.unit ? ` (${info.unit})` : ''}</text>
            {:else if disc}
              {#each [0, 0.25, 0.5, 0.75, 1] as v (v)}
                <text class="tick" x={v * pw} y={ih + 16} text-anchor={v === 1 ? 'end' : v === 0 ? 'start' : 'middle'}>{Math.round(v * 100)}%</text>
              {/each}
              {#each res.layerCentre as _c, k (k)}
                {@const yy = Math.min(y(res.layerTop[k]), y(res.layerBase[k]))}
                {@const hh = Math.max(0, layerH - 1)}
                {#if res.n[k] > 0}
                  {#each codes as c, ci (c.code)}
                    {@const x0 = codes.slice(0, ci).reduce((acc, cc) => acc + prop01(cc.i, k), 0)}
                    {@const w = prop01(c.i, k)}
                    {#if w > 0}
                      <rect x={x0 * pw} y={yy + 0.5} width={Math.max(0, w * pw - 1)} height={hh} fill={codeColor(curve, c.code)} />
                    {/if}
                  {/each}
                {/if}
              {/each}
              <text class="label" x={pw / 2} y={ih + 34} text-anchor="middle">Proportion of {curve} per layer</text>
            {/if}
            <line class="axis" x1="0" x2="0" y1="0" y2={ih} />
            <text class="label" transform="translate({-42},{ih / 2}) rotate(-90)" text-anchor="middle">{yLabel}</text>

            <!-- wells per layer strip -->
            <g transform="translate({pw + 12},0)">
              {#each res.layerCentre as _c, k (k)}
                {@const yy = Math.min(y(res.layerTop[k]), y(res.layerBase[k]))}
                <rect x="0" y={yy + 0.5} width={(res.nWells[k] / maxWells) * STRIP} height={Math.max(0.5, layerH - 1)} fill={withAlpha(t.ink2, 0.35)} />
              {/each}
              <text class="tick" x={STRIP / 2} y={ih + 16} text-anchor="middle">wells</text>
              <text class="tick" x={STRIP / 2} y={ih + 30} text-anchor="middle">0–{maxWells}</text>
            </g>

            {#if hover}
              {@const k = hover.k}
              {@const yy = Math.min(y(res.layerTop[k]), y(res.layerBase[k]))}
              <rect x="0" y={yy} width={pw + 12 + STRIP} height={layerH} fill="none" stroke={t.ink} stroke-width="1" pointer-events="none" />
            {/if}
          </g>
        </svg>
        <Tooltip
          open={!!hover}
          x={hover?.x}
          y={hover?.y}
          title={hover ? `Layer ${hover.k + 1}: ${posFmt(res.layerTop[hover.k])} – ${posFmt(res.layerBase[hover.k])}` : ''}
          rows={tipRows}
        />
      {/if}
    </div>
    <div class="foot">
      {#if disc}
        <Legend items={codes.map((c) => ({ label: `${c.name} ${fmt.pct(c.global)}`, color: codeColor(curve, c.code) }))} />
      {:else}
        <Legend shape="line" items={[{ label: 'Field mean', color }, { label: 'Per well (click to highlight)', color: t.ink2 }, ...(hl ? [{ label: hl, color: t.highlight }] : [])]} />
        <span class="band"><i style:background={withAlpha(color, 0.2)}></i>P10 – P90</span>
      {/if}
    </div>
    {#if res.excludedWells.length}
      <p class="excl">Excluded: {res.excludedWells.map((w) => `${w.well} (${w.reason})`).join('; ')}</p>
    {/if}
  {/if}
  <LoadingVeil show={q.loading && !res} />
</Card>

<style>
  .wrap {
    position: relative;
  }
  .ctl {
    display: flex;
    align-items: center;
    gap: 8px 16px;
    flex-wrap: wrap;
    margin-bottom: 8px;
  }
  svg {
    display: block;
    overflow: visible;
  }
  .grid {
    stroke: var(--grid);
  }
  .axis {
    stroke: var(--axis);
  }
  .tick,
  .label {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 16px;
    margin-top: 6px;
  }
  .band {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .band i {
    width: 12px;
    height: 10px;
    border-radius: 2px;
  }
  .excl {
    margin-top: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
