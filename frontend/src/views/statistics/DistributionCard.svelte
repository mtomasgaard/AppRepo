<!--
  Distribution of the primary curve.
  Continuous: histogram (single, small multiples per group, or overlaid outlines for <= 4
  groups) or empirical CDF; mean and P10/P50/P90 marked. Discrete: one 100% bar per group
  showing the code proportions.
-->
<script lang="ts">
  import type { Query } from '$lib/api/query.svelte';
  import type { HistogramBlock, HistogramContinuousResult, HistogramDiscreteResult, HistogramResult } from '$lib/api/types.stats';
  import { chartTheme, codeColor, curveColor, labelInk, withAlpha } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { st, barPath, groupColor, makeScale, scopeText, val, weightText, axisLabel, MIN_N } from './shared.svelte';

  interface Props {
    query: Query<HistogramResult>;
    curve: string;
    groupBy: string;
    log: boolean;
  }
  let { query, curve, groupBy, log }: Props = $props();

  const h = $derived(query.data);
  const hc = $derived(h?.kind === 'continuous' ? (h as HistogramContinuousResult) : null);
  const hd = $derived(h?.kind === 'discrete' ? (h as HistogramDiscreteResult) : null);

  type Facet = HistogramBlock & { key: string; label: string; well?: string; zone?: string; code?: number; color: string };
  const facets = $derived.by<Facet[]>(() => {
    if (!hc) return [];
    const list = hc.groupBy === 'none' ? [hc.overall] : hc.groups.filter((g) => g.stats.n > 0);
    return list.map((g) => ({ ...g, color: hc.groupBy === 'none' ? curveColor(hc.curve) : groupColor(g, hc.groupBy, hc.curve) }));
  });
  const canOverlay = $derived(!!hc && hc.groupBy !== 'none' && hc.groupBy !== 'well' && facets.length >= 2 && facets.length <= 4);
  const layout = $derived(canOverlay && st.distLayout === 'overlay' ? 'overlay' : facets.length > 1 ? 'multiples' : 'single');
  const mode = $derived(st.distMode);

  const subtitle = $derived.by(() => {
    const parts = [scopeText()];
    if (h) parts.push(weightText(h.weighted));
    if (hc?.log) parts.push('log bins');
    return parts.join(' · ');
  });

  // ------------------------------------------------------------------ geometry
  let width = $state(0);
  const theme = $derived(chartTheme());
  const multi = $derived(layout === 'multiples' && mode === 'hist');
  const GUTTER = $derived(multi ? 132 : 48);
  const RIGHT = 14;
  const TOP = $derived(mode === 'hist' && layout === 'single' ? 34 : 12);
  const BOTTOM = 38;
  const facetH = $derived(facets.length <= 3 ? 84 : facets.length <= 6 ? 62 : 50);
  const FGAP = 10;
  const plotH = $derived(multi ? facets.length * facetH + (facets.length - 1) * FGAP : 220);
  const height = $derived(TOP + plotH + BOTTOM);

  const x = $derived(
    hc && hc.edges.length > 1
      ? makeScale([hc.edges[0], hc.edges[hc.edges.length - 1]], [GUTTER, Math.max(GUTTER + 40, width - RIGHT)], hc.log)
      : null,
  );
  const yMax = $derived(Math.max(1e-6, ...facets.flatMap((f) => f.fraction)));
  /** y pixel for a fraction inside facet i (multiples) or the single plot */
  function yFrac(v: number, i: number): number {
    if (multi) {
      const top = TOP + i * (facetH + FGAP);
      return top + facetH - (v / yMax) * (facetH - 4);
    }
    return TOP + plotH - (v / (mode === 'cdf' ? 1 : yMax * 1.05)) * plotH;
  }
  const yTicks = $derived.by(() => {
    if (mode === 'cdf') return [0, 0.25, 0.5, 0.75, 1];
    const m = yMax * 1.05;
    const step = m > 0.4 ? 0.1 : m > 0.2 ? 0.05 : m > 0.08 ? 0.02 : m > 0.04 ? 0.01 : m > 0.02 ? 0.005 : 0.002;
    const out: number[] = [];
    for (let v = 0; v <= m + 1e-9; v += step) out.push(+v.toFixed(4));
    return out;
  });

  // ---------------------------------------------------------- reference labels
  interface Ref { k: string; v: number; px: number; lane: number; strong: boolean }
  function refs(f: Facet): Ref[] {
    if (!x) return [];
    const s = f.stats;
    const items = [
      { k: 'P10', v: s.p10, strong: false },
      { k: 'P50', v: s.p50, strong: false },
      { k: 'P90', v: s.p90, strong: false },
      { k: 'mean', v: s.mean, strong: true },
    ].filter((r) => r.v != null && Number.isFinite(x(r.v as number))) as { k: string; v: number; strong: boolean }[];
    const placed = items.map((r) => ({ ...r, px: x(r.v), lane: 0 })).sort((a, b) => a.px - b.px);
    const lastInLane = [-1e9, -1e9];
    for (const r of placed) {
      if (r.px - lastInLane[0] >= 70) r.lane = 0;
      else if (r.px - lastInLane[1] >= 70) r.lane = 1;
      else r.lane = -1;
      if (r.lane >= 0) lastInLane[r.lane] = r.px;
    }
    return placed;
  }

  function cdfPath(f: Facet): string {
    if (!x) return '';
    let d = '';
    const n = f.cdf.x.length;
    for (let i = 0; i < n; i++) {
      const px = x(f.cdf.x[i]);
      const py = yFrac(f.cdf.f[i], 0);
      if (!Number.isFinite(px)) continue;
      d += (d ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1);
    }
    return d;
  }
  function stepPath(f: Facet, close: boolean): string {
    if (!x || !hc) return '';
    const e = hc.edges;
    const base = yFrac(0, 0);
    let d = `M${x(e[0])},${base}`;
    for (let i = 0; i < f.fraction.length; i++) {
      const y = yFrac(f.fraction[i], 0);
      d += `V${y}H${x(e[i + 1])}`;
    }
    d += `V${base}`;
    return close ? d + 'Z' : d;
  }

  // ----------------------------------------------------------------- hover
  let hover = $state<{ px: number; py: number; bin: number; v: number } | null>(null);
  function onMove(e: PointerEvent) {
    if (!x || !hc) return;
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    if (px < GUTTER || px > width - RIGHT || py < TOP - 4 || py > TOP + plotH + 4) {
      hover = null;
      return;
    }
    const v = x.invert(px);
    const e2 = hc.edges;
    let bin = -1;
    for (let i = 0; i < e2.length - 1; i++) if (v >= e2[i] && v <= e2[i + 1]) bin = i;
    hover = { px, py, bin, v };
  }
  function cdfAt(f: Facet, v: number): number | null {
    const xs = f.cdf.x;
    const n = xs.length;
    if (!n) return null;
    if (v <= xs[0]) return 0;
    if (v >= xs[n - 1]) return 1;
    let lo = 0;
    let hi = n - 1;
    while (hi - lo > 1) {
      const m = (lo + hi) >> 1;
      if (xs[m] <= v) lo = m;
      else hi = m;
    }
    const t = (v - xs[lo]) / (xs[hi] - xs[lo] || 1);
    return f.cdf.f[lo] + t * (f.cdf.f[hi] - f.cdf.f[lo]);
  }
  const tip = $derived.by(() => {
    if (!hover || !hc) return null;
    const unit = hc.unit && hc.unit !== 'v/v' ? ` ${hc.unit}` : '';
    if (mode === 'cdf') {
      const rows: TipRow[] = facets.slice(0, 12).map((f) => ({
        label: `${f.label} at or below`,
        value: fmt.pct(cdfAt(f, hover!.v)),
        color: f.color,
      }));
      return { title: `${hc.curve} ≤ ${fmt.num(hover.v)}${unit}`, rows };
    }
    if (hover.bin < 0) return null;
    const i = hover.bin;
    const rows: TipRow[] = facets.slice(0, 12).map((f) => ({
      label: `${facets.length > 1 ? f.label + ' · ' : ''}${fmt.plural(f.counts[i], 'sample')}${hc.weighted ? ` · ${fmt.num(f.weights[i])} m` : ''}`,
      value: fmt.pct(f.fraction[i]),
      color: f.color,
      key: 'rect',
    }));
    return { title: `${fmt.num(hc.edges[i])} – ${fmt.num(hc.edges[i + 1])}${unit}`, rows };
  });

  // --------------------------------------------------------------- discrete
  const DROW = 24;
  const DGAP = 12;
  const dRows = $derived.by(() => {
    if (!hd) return [];
    const list = hd.groupBy === 'none' ? [hd.overall] : [hd.overall, ...hd.groups.filter((g) => g.nTotal > 0)];
    return list;
  });
  const usedCodes = $derived(hd ? hd.codes.filter((_, j) => dRows.some((r) => r.fraction[j] > 0)) : []);
  const dHeight = $derived(dRows.length * (DROW + DGAP) + 30);
  let dHover = $state<{ x: number; y: number; row: number; j: number } | null>(null);
  function dTip() {
    if (!dHover || !hd) return null;
    const r = dRows[dHover.row];
    const j = dHover.j;
    return {
      title: `${r.label}: ${hd.codes[j].name}`,
      rows: [
        { label: 'of the group', value: fmt.pct(r.fraction[j]), color: codeColor(hd.curve, hd.codes[j].code), key: 'rect' as const },
        { label: hd.weighted ? 'thickness' : 'samples', value: hd.weighted ? fmt.metres(r.weights[j]) : fmt.int(r.n[j]) },
        { label: 'samples', value: fmt.int(r.n[j]) },
      ],
    };
  }
  function segX(r: { fraction: number[] }, j: number, w: number): [number, number] {
    let acc = 0;
    for (let k = 0; k < j; k++) acc += r.fraction[k];
    return [GUTTER_D + acc * w, r.fraction[j] * w];
  }
  const GUTTER_D = 132;

  // ----------------------------------------------------------------- table
  const tableRows = $derived.by(() => {
    if (hc) {
      return hc.edges.slice(0, -1).map((e0, i) => {
        const row: Record<string, number> = { lo: e0, hi: hc.edges[i + 1] };
        facets.forEach((f, k) => {
          row[`f${k}`] = f.fraction[i];
          row[`n${k}`] = f.counts[i];
        });
        return row;
      });
    }
    if (hd) {
      return dRows.flatMap((r) =>
        hd.codes.map((c, j) => ({ key: `${r.key}|${c.code}`, group: r.label, code: c.name, fraction: r.fraction[j], weight: r.weights[j], n: r.n[j] })),
      );
    }
    return [];
  });
  const tableCols = $derived.by(() => {
    if (hc) {
      const u = hc.unit;
      return [
        { key: 'lo', label: 'Bin from', unit: u },
        { key: 'hi', label: 'Bin to', unit: u },
        ...facets.flatMap((f, k) => [
          { key: `f${k}`, label: facets.length > 1 ? f.label : 'Fraction', unit: '%', format: (v: unknown) => fmt.pct(v as number) },
          { key: `n${k}`, label: 'n', format: (v: unknown) => fmt.int(v as number) },
        ]),
      ];
    }
    return [
      { key: 'group', label: 'Group' },
      { key: 'code', label: hd?.curve ?? 'Code', swatch: (r: Record<string, unknown>) => (hd ? codeColor(hd.curve, hd.codes.find((c) => c.name === r.code)?.code ?? -1) : null) },
      { key: 'fraction', label: 'Proportion', unit: '%', format: (v: unknown) => fmt.pct(v as number) },
      { key: 'weight', label: hd?.weighted ? 'Thickness' : 'Samples', unit: hd?.weighted ? 'm' : '' },
      { key: 'n', label: 'n', format: (v: unknown) => fmt.int(v as number) },
    ];
  });

  /** groups the backend returned without any value of the curve (e.g. wells without logs) */
  const nEmptyGroups = $derived(hc ? hc.groups.filter((g) => g.stats.n === 0).length : hd ? hd.groups.filter((g) => g.nTotal === 0).length : 0);
  const notes = $derived.by(() => {
    const out: string[] = [];
    if (nEmptyGroups) out.push(`${fmt.plural(nEmptyGroups, h?.groupBy === 'well' ? 'well' : 'group')} without ${h?.curve} values not shown`);
    if (hc) {
      const o = hc.overall;
      const outside = o.fractionBelow + o.fractionAbove;
      if (outside > 0.0005) out.push(`${fmt.pct(outside)} of the ${hc.weighted ? 'thickness' : 'samples'} lies beyond the axis range (extreme tails trimmed)`);
      if (o.nNonPositive) out.push(`${fmt.plural(o.nNonPositive, 'sample')} ≤ 0 not shown on the log axis`);
      const thin = facets.filter((f) => f.stats.n < MIN_N).map((f) => f.label);
      if (thin.length) out.push(`fewer than ${MIN_N} samples: ${thin.join(', ')}`);
    }
    if (h && h.groupBy !== 'none' && h.nUngrouped) out.push(`${fmt.plural(h.nUngrouped, 'sample')} outside every group (in “All” only)`);
    if (hd && hd.overall.nMissing) out.push(`${fmt.plural(hd.overall.nMissing, 'sample')} without a ${hd.curve} code`);
    return out;
  });

  const empty = $derived(!!h && (hc ? hc.overall.stats.n === 0 : hd ? hd.overall.nTotal === 0 : false));
  function facetTop(i: number) {
    return TOP + i * (facetH + FGAP);
  }
</script>

<Card title="Distribution · {curve}" {subtitle} stale={query.stale}>
  {#snippet actions()}
    {#if hc}
      {#if canOverlay && mode === 'hist'}
        <Segmented label="Group layout" size="sm" bind:value={st.distLayout} options={[{ value: 'multiples', label: 'Panels' }, { value: 'overlay', label: 'Overlay' }]} />
      {/if}
      <Segmented label="Chart" size="sm" bind:value={st.distMode} options={[{ value: 'hist', label: 'Histogram' }, { value: 'cdf', label: 'CDF' }]} />
    {/if}
  {/snippet}
  {#snippet table()}
    <DataTable rows={tableRows} columns={tableCols} maxHeight="420px" dense exportName="distribution-{curve}" />
  {/snippet}

  {#if query.error && !h}
    <ErrorNotice error={query.error} onretry={query.refetch} />
  {:else if empty}
    <EmptyState title="No {curve} values in the current selection" message="Widen the global filter (wells, zones, cutoffs) or pick another curve." icon="filter" />
  {:else if hc && x}
    <div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
      {#if width > 0}
        <svg {width} {height} role="img" aria-label="Distribution of {hc.curve}" onpointermove={onMove}>
          <!-- vertical grid + x axis -->
          {#each x.ticks as t (t)}
            <line class="grid" x1={x(t)} x2={x(t)} y1={TOP} y2={TOP + plotH} />
            <text class="tick" x={x(t)} y={TOP + plotH + 16} text-anchor="middle">{x.format(t)}</text>
          {/each}
          <text class="axis-label" x={(GUTTER + width - RIGHT) / 2} y={height - 4} text-anchor="middle">{axisLabel(hc.curve)}{hc.log ? ' · log scale' : ''}</text>

          {#if mode === 'cdf'}
            {#each yTicks as t (t)}
              <line class="grid" x1={GUTTER} x2={width - RIGHT} y1={yFrac(t, 0)} y2={yFrac(t, 0)} />
              <text class="tick" x={GUTTER - 6} y={yFrac(t, 0)} dy="0.32em" text-anchor="end">{t * 100}%</text>
            {/each}
            {#each [0.1, 0.5, 0.9] as p (p)}
              <line class="pline" x1={GUTTER} x2={width - RIGHT} y1={yFrac(p, 0)} y2={yFrac(p, 0)} />
              <text class="ref-label" x={width - RIGHT - 2} y={yFrac(p, 0) - 4} text-anchor="end">P{p * 100}</text>
            {/each}
            {#each facets as f (f.key)}
              <path
                d={cdfPath(f)}
                fill="none"
                stroke={f.color}
                stroke-width="2"
                stroke-linejoin="round"
                opacity={hc.groupBy === 'well' && ui.highlightedWell && ui.highlightedWell !== f.well ? 0.35 : 1}
              />
            {/each}
            {#if hover}<line class="cross" x1={hover.px} x2={hover.px} y1={TOP} y2={TOP + plotH} />{/if}
          {:else if layout === 'overlay'}
            {#each yTicks as t (t)}
              <line class="grid" x1={GUTTER} x2={width - RIGHT} y1={yFrac(t, 0)} y2={yFrac(t, 0)} />
              <text class="tick" x={GUTTER - 6} y={yFrac(t, 0)} dy="0.32em" text-anchor="end">{fmt.pct(t).replace('.0%', '%')}</text>
            {/each}
            {#if hover && hover.bin >= 0}
              <rect class="hband" x={x(hc.edges[hover.bin])} y={TOP} width={Math.max(1, x(hc.edges[hover.bin + 1]) - x(hc.edges[hover.bin]))} height={plotH} />
            {/if}
            {#each facets as f (f.key)}
              <path d={stepPath(f, true)} fill={withAlpha(f.color, 0.1)} stroke="none" />
            {/each}
            {#each facets as f (f.key)}
              <path d={stepPath(f, false)} fill="none" stroke={f.color} stroke-width="2" stroke-linejoin="round" />
              {#if f.stats.p50 != null}
                <line x1={x(f.stats.p50)} x2={x(f.stats.p50)} y1={TOP} y2={TOP + plotH} stroke={f.color} stroke-width="1.5" />
              {/if}
            {/each}
          {:else}
            {#each facets as f, i (f.key)}
              {@const top = multi ? facetTop(i) : TOP}
              {@const fh = multi ? facetH : plotH}
              {@const dimmed = hc.groupBy === 'well' && ui.highlightedWell != null && ui.highlightedWell !== f.well}
              {#if multi}
                <line class="base" x1={GUTTER} x2={width - RIGHT} y1={top + fh} y2={top + fh} />
                <!-- svelte-ignore a11y_click_events_have_key_events -->
                <g
                  class="flabel"
                  class:clickable={!!f.well}
                  role={f.well ? 'button' : undefined}
                  onclick={f.well ? () => (ui.highlightedWell = ui.highlightedWell === f.well ? null : f.well!) : undefined}
                >
                  <rect x="0" y={top + fh / 2 - 15} width="10" height="10" rx="2" fill={f.color} />
                  <text class="fname" x="16" y={top + fh / 2 - 6}>{f.label.length > 17 ? f.label.slice(0, 16) + '…' : f.label}</text>
                  <text class="fn" x="16" y={top + fh / 2 + 10}>n = {fmt.int(f.stats.n)}</text>
                </g>
              {:else}
                {#each yTicks as t (t)}
                  <line class="grid" x1={GUTTER} x2={width - RIGHT} y1={yFrac(t, 0)} y2={yFrac(t, 0)} />
                  <text class="tick" x={GUTTER - 6} y={yFrac(t, 0)} dy="0.32em" text-anchor="end">{fmt.pct(t).replace('.0%', '%')}</text>
                {/each}
              {/if}
              {#if hover && hover.bin >= 0}
                <rect class="hband" x={x(hc.edges[hover.bin])} y={top} width={Math.max(1, x(hc.edges[hover.bin + 1]) - x(hc.edges[hover.bin]))} height={fh} />
              {/if}
              <g opacity={dimmed ? 0.35 : 1}>
                {#each f.fraction as fr, b (b)}
                  {#if fr > 0}
                    {@const x0 = x(hc.edges[b])}
                    {@const x1 = x(hc.edges[b + 1])}
                    {@const y0 = yFrac(fr, multi ? i : 0)}
                    {@const w = x1 - x0}
                    <path d={barPath(w > 3 ? x0 + 1 : x0, y0, w > 3 ? w - 2 : Math.max(0.8, w), top + fh - y0, 'up', 3)} fill={f.color} />
                  {/if}
                {/each}
              </g>
              <!-- reference lines -->
              {#each refs(f) as r (r.k)}
                <line
                  class="ref"
                  class:mean={r.strong}
                  class:p50={r.k === 'P50'}
                  x1={r.px}
                  x2={r.px}
                  y1={multi ? top : r.lane === 0 ? TOP - 16 : r.lane === 1 ? TOP - 2 : TOP}
                  y2={top + fh}
                />
                {#if !multi && r.lane >= 0}
                  <text class="ref-label" class:strong={r.strong} x={r.px + 3} y={r.lane === 0 ? TOP - 20 : TOP - 6}>
                    {r.k} {fmt.num(r.v)}
                  </text>
                {/if}
              {/each}
              {#if multi && f.stats.mean != null}
                <circle cx={x(f.stats.mean)} cy={top + 3} r="5" fill={theme.surface} />
                <circle cx={x(f.stats.mean)} cy={top + 3} r="3" fill={theme.ink} />
              {/if}
            {/each}
          {/if}
          <line class="axis" x1={GUTTER} x2={width - RIGHT} y1={TOP + plotH} y2={TOP + plotH} />
        </svg>
        <Tooltip open={!!tip} x={hover?.px} y={hover?.py} title={tip?.title} rows={tip?.rows ?? []} />
      {/if}
    </div>
    <div class="foot">
      {#if mode === 'cdf' || layout === 'overlay'}
        {#if hc.groupBy === 'well'}<span class="key">One line per well{ui.highlightedWell ? `, ${ui.highlightedWell} in ink` : ''} · hover for values</span>
        {:else if facets.length > 1}<Legend shape="line" items={facets.map((f) => ({ label: `${f.label} (n ${fmt.compact(f.stats.n)})`, color: f.color }))} />{/if}
        {#if layout === 'overlay' && mode === 'hist'}<span class="key">Vertical lines: P50 of each group</span>{/if}
      {:else}
        <span class="key">
          <svg width="14" height="12" aria-hidden="true"><line x1="7" x2="7" y1="0" y2="12" class="ref" /></svg>P10 · P50 · P90
          <svg width="14" height="12" aria-hidden="true"><line x1="7" x2="7" y1="0" y2="12" class="ref mean" /></svg>mean
          <span class="muted">· y = share of {facets.length > 1 ? 'each group’s' : 'the'} {hc.weighted ? 'thickness' : 'samples'} per bin{multi ? ' (shared scale)' : ''}</span>
        </span>
      {/if}
      {#each notes as n (n)}<span class="note">{n}</span>{/each}
    </div>
  {:else if hd}
    <div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (dHover = null)}>
      {#if width > 0}
        {@const w = Math.max(40, width - GUTTER_D - RIGHT)}
        <svg {width} height={dHeight} role="img" aria-label="Proportions of {hd.curve}">
          {#each [0, 0.25, 0.5, 0.75, 1] as t (t)}
            <line class="grid" x1={GUTTER_D + t * w} x2={GUTTER_D + t * w} y1="0" y2={dRows.length * (DROW + DGAP)} />
            <text class="tick" x={GUTTER_D + t * w} y={dRows.length * (DROW + DGAP) + 14} text-anchor="middle">{t * 100}%</text>
          {/each}
          {#each dRows as r, ri (r.key)}
            {@const y = ri * (DROW + DGAP) + DGAP / 2}
            <text class="fname" x="0" y={y + DROW / 2 - 4} class:strong={r.key === 'all'}>{r.label.length > 17 ? r.label.slice(0, 16) + '…' : r.label}</text>
            <text class="fn" x="0" y={y + DROW / 2 + 10}>n = {fmt.int(r.nTotal)}</text>
            {#if r.nTotal === 0}
              <text class="fn" x={GUTTER_D} y={y + DROW / 2} dy="0.32em">no {hd.curve} values</text>
            {/if}
            {#each hd.codes as c, j (c.code)}
              {#if r.fraction[j] > 0}
                {@const [sx, sw] = segX(r, j, w)}
                {@const fill = codeColor(hd.curve, c.code)}
                {@const label = fmt.pct(r.fraction[j]).replace('.0%', '%')}
                <!-- svelte-ignore a11y_no_static_element_interactions -->
                <g
                  onpointermove={(e) => {
                    const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                    dHover = { x: e.clientX - b.left, y: e.clientY - b.top, row: ri, j };
                  }}
                >
                  <rect x={sx + 1} {y} width={Math.max(0.5, sw - 2)} height={DROW} rx={Math.min(3, sw / 2)} {fill} opacity={dHover && (dHover.row !== ri || dHover.j !== j) ? 0.75 : 1} />
                  {#if sw - 2 > label.length * 6.5 + 10}
                    <text class="inbar" x={sx + 6} y={y + DROW / 2} dy="0.32em" fill={labelInk(fill)}>{label}</text>
                  {/if}
                </g>
              {/if}
            {/each}
          {/each}
        </svg>
        {@const t = dTip()}
        <Tooltip open={!!t} x={dHover?.x} y={dHover?.y} title={t?.title} rows={t?.rows ?? []} />
      {/if}
    </div>
    <div class="foot">
      <Legend items={usedCodes.map((c) => ({ label: c.name, color: codeColor(hd.curve, c.code) }))} />
      <span class="key muted">Share of each group’s {hd.weighted ? 'thickness' : 'samples'} per {hd.curve} code</span>
      {#each notes as n (n)}<span class="note">{n}</span>{/each}
    </div>
  {/if}
  <LoadingVeil show={query.loading && !h} />
</Card>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .axis,
  .base {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axis-label {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .ref {
    stroke: var(--ink-2);
    stroke-width: 1;
  }
  .ref.p50 {
    stroke: var(--ink);
  }
  .ref.mean {
    stroke: var(--ink);
    stroke-width: 2;
  }
  .pline {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .ref-label {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .ref-label.strong {
    fill: var(--ink);
    font-weight: 600;
  }
  .cross {
    stroke: var(--ink-2);
    stroke-width: 1;
  }
  .hband {
    fill: var(--surface-hover);
  }
  .fname {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .fname.strong {
    font-weight: 600;
  }
  .fn {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .flabel.clickable {
    cursor: pointer;
  }
  .inbar {
    font-size: var(--fs-xs);
    font-weight: 600;
    pointer-events: none;
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    align-items: center;
    margin-top: 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .key svg {
    display: inline-block;
  }
  .muted {
    color: var(--ink-2);
  }
  .note {
    color: var(--ink-2);
  }
  .note::before {
    content: '· ';
  }
</style>
