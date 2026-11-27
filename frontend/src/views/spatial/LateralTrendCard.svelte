<!--
  Lateral trend: per-well zone values against easting and northing (two aligned panels, shared
  y) with first-order (least-squares) lines, and the plane-fit summary from `lateral_trend`:
  gradient bearing with an arrow glyph, magnitude per km, r², p-value, Moran's I of values and
  residuals with a plain-language reading. Click a well point to highlight it everywhere.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import { createQuery } from '$lib/api/query.svelte';
  import type { LateralTrendResult, MoranResult, ZoneVariable } from '$lib/api/types.spatial';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import Warnings from './Warnings.svelte';
  import { sv } from './state.svelte';
  import { compass } from './model';
  import { sig } from './numfmt';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  const info = $derived(project.curve(curve));
  const continuous = $derived(info?.kind === 'continuous');
  const cutoffs = $derived(filter.value.cutoffs ?? []);
  const hasNet = $derived(cutoffs.length > 0);

  const VARS: { value: ZoneVariable; label: string; needsCurve?: boolean; needsNet?: boolean }[] = [
    { value: 'mean', label: 'Zone mean', needsCurve: true },
    { value: 'mean_net', label: 'Net mean', needsCurve: true, needsNet: true },
    { value: 'std', label: 'Zone std. dev.', needsCurve: true },
    { value: 'thickness', label: 'Thickness (TVD)' },
    { value: 'net_thickness', label: 'Net thickness', needsNet: true },
    { value: 'ntg', label: 'Net-to-gross', needsNet: true },
    { value: 'top_depth', label: 'Top depth (TVDSS)' },
    { value: 'base_depth', label: 'Base depth (TVDSS)' },
  ];
  const options = $derived(
    VARS.map((v) => ({
      value: v.value,
      label: `${v.needsCurve ? `${v.label} ${curve}` : v.label}${v.needsNet && !hasNet ? ' – set cutoffs' : ''}`,
      disabled: (v.needsCurve && !continuous) || (v.needsNet && !hasNet),
    })),
  );
  const variable = $derived.by<ZoneVariable>(() => {
    const v = VARS.find((x) => x.value === sv.lateralVariable);
    if (v && !(v.needsCurve && !continuous) && !(v.needsNet && !hasNet)) return v.value;
    return continuous ? 'mean' : 'thickness';
  });
  const varDef = $derived(VARS.find((v) => v.value === variable)!);
  const unit = $derived(
    variable === 'ntg' ? 'fraction' : ['thickness', 'net_thickness', 'top_depth', 'base_depth'].includes(variable) ? 'm' : (info?.unit ?? ''),
  );
  const varLabel = $derived(varDef.needsCurve ? `${varDef.label.replace('Zone ', '')} ${curve}` : varDef.label);

  const q = createQuery<LateralTrendResult>(() => {
    if (!zone) return null;
    const isNet = !!varDef.needsNet;
    // net variables: the global cutoffs define "net" and are not applied as a sample filter
    const f = isNet ? { ...filter.value, cutoffs: undefined } : filter.value;
    return {
      method: 'lateral_trend',
      params: {
        variable,
        zone,
        curve: varDef.needsCurve ? curve : null,
        filter: f,
        ...(isNet ? { net: cutoffs } : {}),
        grid: { nx: 20 },
      },
    };
  });
  const res = $derived(q.data);
  const t = $derived(chartTheme());
  const hl = $derived(ui.highlightedWell);

  // ---------------------------------------------------------------- panels
  const H = 300;
  const M = { top: 12, right: 16, bottom: 40, left: 60 };
  const GAP = 56;
  let width = $state(0);
  const clipId = `lt-clip-${Math.random().toString(36).slice(2, 9)}`;
  const panelW = $derived(Math.max(80, (width - M.left - M.right - GAP) / 2));
  const ih = H - M.top - M.bottom;
  const wells = $derived(res?.wells ?? []);
  const y = $derived.by(() => {
    const vs = wells.map((w) => w.value);
    const lo = Math.min(...vs);
    const hi = Math.max(...vs);
    const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1;
    return scaleLinear().domain([lo - pad, hi + pad]).range([ih, 0]).nice();
  });
  const yFmt = $derived(tickFormat(y.domain()[1]));
  function xScale(vals: number[]) {
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const pad = (hi - lo) * 0.06 || 100;
    return scaleLinear().domain([lo - pad, hi + pad]).range([0, panelW]).nice(4);
  }
  /** OLS line of value on one coordinate (the first-order trend shown in each panel) */
  function ols(xs: number[], ys: number[]) {
    const n = xs.length;
    if (n < 2) return null;
    const mx = xs.reduce((a, b) => a + b, 0) / n;
    const my = ys.reduce((a, b) => a + b, 0) / n;
    let sxy = 0;
    let sxx = 0;
    let syy = 0;
    for (let i = 0; i < n; i++) {
      sxy += (xs[i] - mx) * (ys[i] - my);
      sxx += (xs[i] - mx) ** 2;
      syy += (ys[i] - my) ** 2;
    }
    if (sxx === 0) return null;
    const b = sxy / sxx;
    return { b, a: my - b * mx, r2: syy > 0 ? (sxy * sxy) / (sxx * syy) : null };
  }
  const panels = $derived.by(() => {
    if (!wells.length) return [];
    return (['x', 'y'] as const).map((k) => {
      const xs = wells.map((w) => w[k]);
      const sx = xScale(xs);
      return { key: k, label: k === 'x' ? 'Easting (km)' : 'Northing (km)', sx, step: Math.abs((sx.ticks(4)[1] ?? 1000) - (sx.ticks(4)[0] ?? 0)), fit: ols(xs, wells.map((w) => w.value)) };
    });
  });

  let hover = $state<{ well: string; px: number; py: number; panel: string } | null>(null);
  const hw = $derived(hover ? wells.find((w) => w.well === hover!.well) : null);
  const tipRows = $derived.by<TipRow[]>(() =>
    hw
      ? [
          { label: varLabel, value: fmt.unit(hw.value, unit === 'fraction' ? '' : unit), color: t.cat[0], key: 'dot' },
          { label: 'plane fit', value: sig(hw.fitted) },
          { label: 'residual', value: sig(hw.residual) },
          { label: 'E / N', value: `${fmt.coord(hw.x)} / ${fmt.coord(hw.y)}` },
        ]
      : [],
  );

  // ---------------------------------------------------------------- reading
  const p = $derived(res?.pValue ?? null);
  const grad = $derived(res?.gradient ?? null);
  const trendReading = $derived.by(() => {
    if (!res) return '';
    if (res.n < 4) return `Only ${res.n} wells: too few to test a lateral trend.`;
    if (p == null || !grad) return 'No trend could be fitted (constant values?).';
    const dir = compass(grad.azimuth);
    if (res.pValueIndicative) {
      // the F-test assumes independent residuals: with few, spatially correlated wells it is optimistic
      if (p < 0.05) return `Indicative lateral trend: ${varLabel} increases towards ${dir} (p = ${fmt.fixed(p, 3)}, optimistic with ${res.n} wells).`;
      return `No clear lateral trend (p = ${fmt.fixed(p, 2)}, indicative): treat ${varLabel} as stationary unless geology says otherwise.`;
    }
    if (p < 0.05) return `Significant lateral trend: ${varLabel} increases towards ${dir}.`;
    if (p < 0.1) return `Weak indication of a trend towards ${dir} (p = ${fmt.fixed(p, 2)}); not significant at 5 %.`;
    return `No significant lateral trend (p = ${fmt.fixed(p, 2)}): treat ${varLabel} as stationary.`;
  });
  function moranReading(m: MoranResult | null, residual: boolean) {
    if (!m) return 'needs at least 4 wells with varying values';
    if (m.pValue < 0.05) return residual ? 'spatial structure remains in the residuals – model it with a variogram' : 'neighbouring wells are alike: spatially structured';
    // with few wells the test has little power: "not significant" is not evidence of no structure
    if (m.n < 20) return residual ? `no structure detected in the residuals – with ${m.n} wells the test detects little` : `no autocorrelation detected – with ${m.n} wells the test detects little`;
    return residual ? 'no spatial structure left in residuals' : 'no significant spatial autocorrelation';
  }

  const tableRows = $derived(wells.map((w) => ({ ...w })));
</script>

<Card
  title="Lateral trend"
  subtitle={res ? `${zone} · ${varLabel} per well · n = ${fmt.plural(res.n, 'well')} · first-order plane` : (zone ?? '')}
  stale={q.stale}
>
  {#snippet actions()}
    <Select label="Variable" hideLabel options={options} value={variable} onchange={(v) => (sv.lateralVariable = v)} width="230px" />
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="well"
      dense
      maxHeight="360px"
      selectedKey={hl}
      onrowclick={(r) => (ui.highlightedWell = hl === r.well ? null : r.well)}
      exportName="lateral-trend-{variable}-{zone}"
      columns={[
        { key: 'well', label: 'Well' },
        { key: 'x', label: 'Easting', unit: 'm', format: (v) => fmt.coord(v as number) },
        { key: 'y', label: 'Northing', unit: 'm', format: (v) => fmt.coord(v as number) },
        { key: 'value', label: varLabel, unit },
        { key: 'fitted', label: 'Plane fit' },
        { key: 'residual', label: 'Residual' },
      ]}
    />
  {/snippet}

  {#if !zone}
    <EmptyState compact title="Pick a zone" message="Lateral trends are computed per zone, one value per well." />
  {:else if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res && res.n === 0}
    <EmptyState compact title="No wells with a value" message="No well has a {varLabel} value in {zone} with the current filter (thickness needs a single low-angle crossing top to base; top / base depth a crossing of that boundary)." />
  {:else if res}
    <div class="layout">
      <div class="chart" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
        {#if width > 0}
          <svg {width} height={H} role="img" aria-label="Zone values against easting and northing">
            <defs><clipPath id={clipId}><rect x="0" y="0" width={panelW} height={ih} /></clipPath></defs>
            <g transform="translate({M.left},{M.top})">
              {#each y.ticks(5) as v (v)}
                <text class="tick" x="-8" y={y(v)} dy="0.32em" text-anchor="end">{yFmt(v)}</text>
              {/each}
              <text class="label" transform="translate({-46},{ih / 2}) rotate(-90)" text-anchor="middle">{varLabel}{unit && unit !== 'fraction' ? ` (${unit})` : ''}</text>
              {#each panels as pn, pi (pn.key)}
                <g transform="translate({pi * (panelW + GAP)},0)">
                  {#each y.ticks(5) as v (v)}
                    <line class="grid" x1="0" x2={panelW} y1={y(v)} y2={y(v)} />
                  {/each}
                  {#each pn.sx.ticks(Math.max(2, Math.floor(panelW / 110))) as v (v)}
                    <line class="grid" x1={pn.sx(v)} x2={pn.sx(v)} y1="0" y2={ih} />
                    <text class="tick" x={pn.sx(v)} y={ih + 16} text-anchor="middle">{fmt.fixed(v / 1000, pn.step < 1000 ? 1 : 0)}</text>
                  {/each}
                  <line class="axis" x1="0" x2={panelW} y1={ih} y2={ih} />
                  <text class="label" x={panelW / 2} y={ih + 34} text-anchor="middle">{pn.label}</text>
                  {#if pn.fit}
                    {@const [d0, d1] = pn.sx.domain()}
                    <line x1={pn.sx(d0)} x2={pn.sx(d1)} y1={y(pn.fit.a + pn.fit.b * d0)} y2={y(pn.fit.a + pn.fit.b * d1)} stroke={t.cat[1]} stroke-width="2" clip-path="url(#{clipId})" />
                    <text class="direct" x={panelW - 4} y="12" text-anchor="end">r² {fmt.fixed(pn.fit.r2, 2)} · {sig(pn.fit.b * 1000)} {unit === 'fraction' ? '' : unit}/km</text>
                  {/if}
                  {#each wells as w (w.well)}
                    {@const on = w.well === hl}
                    <g
                      role="button"
                      tabindex="0"
                      aria-label="{w.well}: {fmt.num(w.value)}"
                      class="pt"
                      onclick={() => (ui.highlightedWell = on ? null : w.well)}
                      onkeydown={(e) => e.key === 'Enter' && (ui.highlightedWell = on ? null : w.well)}
                      onpointermove={(e) => {
                        const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                        hover = { well: w.well, px: e.clientX - b.left, py: e.clientY - b.top, panel: pn.key };
                      }}
                    >
                      <circle cx={pn.sx(w[pn.key])} cy={y(w.value)} r="12" fill="transparent" />
                      <circle cx={pn.sx(w[pn.key])} cy={y(w.value)} r={on ? 6 : 4.5} fill={on ? t.highlight : t.cat[0]} stroke={t.surface} stroke-width="2" />
                      {#if on || hover?.well === w.well}
                        <text class="wl" x={pn.sx(w[pn.key]) + 8} y={y(w.value) - 8}>{w.well}</text>
                      {/if}
                    </g>
                  {/each}
                </g>
              {/each}
            </g>
          </svg>
          <Tooltip open={!!hw} x={hover?.px} y={hover?.py} title={hw?.well} rows={tipRows} />
        {/if}
      </div>

      <div class="summary">
        <div class="grad">
          <svg width="56" height="56" viewBox="-28 -28 56 56" aria-hidden="true">
            <circle r="25" fill="none" stroke="var(--border-strong)" />
            <text y="-15" text-anchor="middle" class="nlbl">N</text>
            {#if grad}
              <g transform="rotate({grad.azimuth})">
                <line y1="14" y2="-12" stroke="var(--ink)" stroke-width="2" stroke-linecap="round" />
                <path d="M0,-17 l-5,7 h10 z" fill="var(--ink)" />
              </g>
            {/if}
          </svg>
          <div>
            <div class="lbl">Gradient (increasing towards)</div>
            <div class="val">{grad ? `${compass(grad.azimuth)} · ${fmt.deg(grad.azimuth)}` : '–'}</div>
            <div class="note">{grad ? `${sig(grad.perKm)} ${unit === 'fraction' ? '' : unit} per km` : 'order-1 trend only'}</div>
          </div>
        </div>
        <div class="stats">
          <div><span class="lbl">r²</span><span class="v">{fmt.fixed(res.r2, 2)}</span></div>
          <div><span class="lbl">adj. r²</span><span class="v">{fmt.fixed(res.r2Adjusted, 2)}</span></div>
          <div title={`F-test p-value: ${res.pValueNote}`}>
            <span class="lbl">p-value{res.pValueIndicative ? ' (indicative)' : ''}</span><span class="v">{p == null ? '–' : p < 0.001 ? '< 0.001' : fmt.fixed(p, 3)}</span>
          </div>
          <div><span class="lbl">residual σ</span><span class="v">{sig(res.residualStd)}</span></div>
        </div>
        <p class="reading" class:sig={p != null && p < 0.05 && !res.pValueIndicative}>{trendReading}</p>
        <p class="note">p-value: {res.pValueNote}</p>
        <div class="moran">
          <div class="mrow">
            <span class="lbl">Moran's I, values</span>
            <span class="v">{res.moranValues ? `${fmt.fixed(res.moranValues.i, 2)} (E ${fmt.fixed(res.moranValues.expected, 2)}, p ${fmt.fixed(res.moranValues.pValue, 3)})` : '–'}</span>
            <span class="r">{moranReading(res.moranValues, false)}</span>
          </div>
          <div class="mrow">
            <span class="lbl">Moran's I, residuals</span>
            <span class="v">{res.moranResiduals ? `${fmt.fixed(res.moranResiduals.i, 2)} (E ${fmt.fixed(res.moranResiduals.expected, 2)}, p ${fmt.fixed(res.moranResiduals.pValue, 3)})` : '–'}</span>
            <span class="r">{moranReading(res.moranResiduals, true)}</span>
          </div>
        </div>
        {#if varDef.needsNet}
          <p class="note">Net = {cutoffs.map((c) => `${c.curve}${c.min != null ? ` ≥ ${c.min}` : ''}${c.max != null ? ` ≤ ${c.max}` : ''}`).join(', ')} (global cutoffs)</p>
        {/if}
        <Warnings items={res.warnings} />
      </div>
    </div>
  {/if}
  <LoadingVeil show={q.loading && !res} />
</Card>

<style>
  .layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 320px;
    gap: 24px;
    align-items: start;
  }
  @container view (max-width: 1072px) {
    .layout {
      grid-template-columns: minmax(0, 1fr);
    }
  }
  .chart {
    position: relative;
    min-width: 0;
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
  .direct {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    paint-order: stroke;
    stroke: var(--surface);
    stroke-width: 3px;
  }
  .wl {
    fill: var(--ink);
    font-size: var(--fs-xs);
    font-weight: 600;
    paint-order: stroke;
    stroke: var(--surface);
    stroke-width: 3px;
    pointer-events: none;
  }
  .pt {
    cursor: pointer;
    outline: none;
  }
  .pt:focus-visible circle:nth-child(2) {
    stroke: var(--accent);
  }
  .summary {
    display: flex;
    flex-direction: column;
    gap: 12px;
    font-size: var(--fs-sm);
  }
  .grad {
    display: flex;
    gap: 12px;
    align-items: center;
  }
  .nlbl {
    fill: var(--ink-2);
    font-size: 9px;
  }
  .lbl,
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .val {
    font-size: var(--fs-lg);
    font-weight: 600;
  }
  .stats {
    display: grid;
    grid-template-columns: repeat(4, auto);
    gap: 4px 16px;
    justify-content: start;
  }
  .stats > div {
    display: flex;
    flex-direction: column;
  }
  .v {
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .reading {
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-2);
    color: var(--ink);
  }
  .reading.sig {
    background: var(--accent-wash);
  }
  .moran {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .mrow {
    display: grid;
    grid-template-columns: 130px 1fr;
    gap: 0 8px;
  }
  .mrow .r {
    grid-column: 2;
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
</style>
