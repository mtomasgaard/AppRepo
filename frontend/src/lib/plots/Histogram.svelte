<!--
  Histogram / empirical CDF of a continuous curve, with BRUSHING built in.

  <Histogram data={hist} marked={markedHist} mode="hist" layout="multiples" />

  `data` is a `histogram` result; `marked` the same request for the marked subset
  (`filter: marking.keepFilter(filter.value)`, same bins / range) - see `histogramQueries`.
  Single plot, small multiples per group, or overlaid outlines for <= 4 groups; mean and
  P10 / P50 / P90 marked.

  Linked views: drag along the value axis to mark that range in every view (Shift adds a
  range, Alt subtracts, a click clears this plot's brush). While a marking exists the
  histogram shows it against the whole: the whole recedes, the marked share of every bar is
  drawn solid in the same colour. A small marked subset (under 20 % of the weight) is compared
  with the rest instead (`compare`, UX-05): both outlines normalised to 100 %, so "these wells
  against all the others" reads even when the marked bars are slivers.
-->
<script lang="ts">
  import type { HistogramBlock, HistogramContinuousResult } from '$lib/api/types.stats';
  import { chartTheme, curveColor, withAlpha } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { brushMode, marking, rangeKey, type BrushMode, type LiveBrush } from '$lib/state/marking.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { axisLabel, groupColor } from './curves';
  import { barPath, makeScale, tidy } from './scale';

  interface Props {
    data: HistogramContinuousResult;
    marked?: HistogramContinuousResult | null;
    mode?: 'hist' | 'cdf';
    /** preferred layout for grouped data; overlay needs 2-4 groups (not wells) */
    layout?: 'multiples' | 'overlay';
    /** height of the plot area of a single / overlaid / CDF plot, px */
    plotHeight?: number;
    /** tight chrome for small hosts (the plot dock): no reference lines, no key line */
    compact?: boolean;
    brushable?: boolean;
    /** single histogram with a marking: true = marked vs rest (each 100 %), false = marked share of
     *  the whole, null (default) = automatic (vs rest when the marked share is under 20 %) */
    compare?: boolean | null;
  }
  let { data: hc, marked = null, mode = 'hist', layout: layoutPref = 'multiples', plotHeight = 220, compact = false, brushable = true, compare = null }: Props = $props();

  type Facet = HistogramBlock & { key: string; label: string; well?: string; zone?: string; code?: number; color: string };
  const facets = $derived.by<Facet[]>(() => {
    const list = hc.groupBy === 'none' ? [hc.overall] : hc.groups;
    return list.map((g) => ({ ...g, color: hc.groupBy === 'none' ? curveColor(hc.curve) : groupColor(g, hc.groupBy, hc.curve) }));
  });
  const canOverlay = $derived(hc.groupBy !== 'none' && hc.groupBy !== 'well' && facets.length >= 2 && facets.length <= 4);
  const layout = $derived(canOverlay && (layoutPref === 'overlay' || compact) ? 'overlay' : facets.length > 1 && !compact ? 'multiples' : facets.length > 1 ? 'overlay' : 'single');
  const multi = $derived(layout === 'multiples' && mode === 'hist');
  const theme = $derived(chartTheme());

  // ------------------------------------------------------------------ geometry
  let width = $state(0);
  const GUTTER = $derived(multi ? 132 : 48);
  const RIGHT = 14;
  const TOP = $derived(mode === 'hist' && layout === 'single' && !compact ? 34 : 12);
  const BOTTOM = 38;
  const facetH = $derived(facets.length <= 3 ? 84 : facets.length <= 6 ? 62 : 50);
  const FGAP = 10;
  const plotH = $derived(multi ? facets.length * facetH + (facets.length - 1) * FGAP : Math.max(60, plotHeight));
  const height = $derived(TOP + plotH + BOTTOM);

  const x = $derived(
    hc.edges.length > 1 ? makeScale([hc.edges[0], hc.edges[hc.edges.length - 1]], [GUTTER, Math.max(GUTTER + 40, width - RIGHT)], hc.log) : null,
  );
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
    return plotH < 130 ? out.filter((_, k) => k % 2 === 0) : out;
  });
  function facetTop(i: number) {
    return TOP + i * (facetH + FGAP);
  }

  // ------------------------------------------------- marked subset against the whole
  /** the marked request answers this histogram (same curve and bins) */
  const markedOk = $derived(
    marking.active && !!marked && marked.curve === hc.curve && marked.edges.length === hc.edges.length &&
      Math.abs(marked.edges[0] - hc.edges[0]) <= 1e-9 * Math.max(1, Math.abs(hc.edges[0])) && marked.groupBy === hc.groupBy,
  );
  interface MarkedFacet {
    /** marked weight per bin as a fraction of the WHOLE group's weight (comparable with `fraction`) */
    fraction: number[];
    block: HistogramBlock;
  }
  const markedFacets = $derived.by<(MarkedFacet | null)[]>(() => {
    if (!markedOk || !marked) return facets.map(() => null);
    return facets.map((f) => {
      const m = hc.groupBy === 'none' ? marked.overall : marked.groups.find((g) => g.key === f.key);
      if (!m) return null;
      const wsum = f.weights.reduce((a, b) => a + b, 0);
      const fsum = f.fraction.reduce((a, b) => a + b, 0);
      const total = fsum > 0 ? wsum / fsum : 0;
      return { fraction: m.weights.map((w) => (total > 0 ? w / total : 0)), block: m };
    });
  });
  /** the whole recedes as soon as something is marked */
  const recede = $derived(marking.active);
  /** receding bars: lighter in the light theme, less so on the dark surface (UX-05) */
  const RECEDE = $derived(ui.theme === 'dark' ? 0.42 : 0.3);

  /** marked share of the whole (weight) */
  const markedShare = $derived.by(() => {
    if (!markedOk || !marked) return null;
    const w = hc.overall.stats.weight;
    return w > 0 ? marked.overall.stats.weight / w : null;
  });
  /** marked vs rest, each normalised to 100 % (single histogram only) */
  const cmp = $derived.by(() => {
    if (mode !== 'hist' || layout !== 'single' || !markedOk || !marked || markedShare == null) return null;
    const on = compare ?? markedShare < 0.2;
    if (!on || markedShare <= 0 || markedShare >= 1) return null;
    const f = hc.overall;
    const m = marked.overall;
    const msum = m.weights.reduce((a, b) => a + b, 0);
    const rest = f.weights.map((w, i) => Math.max(0, w - (m.weights[i] ?? 0)));
    const rsum = rest.reduce((a, b) => a + b, 0);
    if (!(msum > 0) || !(rsum > 0)) return null;
    return { marked: m.weights.map((w) => w / msum), rest: rest.map((w) => w / rsum), nMarked: m.stats.n, nRest: f.stats.n - m.stats.n };
  });
  const yMax = $derived(Math.max(1e-6, ...(cmp ? [...cmp.marked, ...cmp.rest] : facets.flatMap((f) => f.fraction))));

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

  function cdfPath(c: { x: Float32Array; f: Float32Array }): string {
    if (!x) return '';
    let d = '';
    const n = c.x.length;
    for (let i = 0; i < n; i++) {
      const px = x(c.x[i]);
      const py = yFrac(c.f[i], 0);
      if (!Number.isFinite(px)) continue;
      d += (d ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1);
    }
    return d;
  }
  function stepPath(fraction: number[], close: boolean): string {
    if (!x) return '';
    const e = hc.edges;
    const base = yFrac(0, 0);
    let d = `M${x(e[0])},${base}`;
    for (let i = 0; i < fraction.length; i++) {
      const y = yFrac(fraction[i], 0);
      d += `V${y}H${x(e[i + 1])}`;
    }
    d += `V${base}`;
    return close ? d + 'Z' : d;
  }

  // ------------------------------------------------------------------ brush
  const key = $derived(rangeKey(hc.curve));
  const group = $derived(marking.group(key));
  let drag = $state<{ x0: number; x1: number; mode: BrushMode } | null>(null);
  /** the marking follows the drag through this (null until the pointer has moved) */
  let live: LiveBrush | null = null;
  const inPlot = (px: number, py: number) => px >= GUTTER - 2 && px <= width - RIGHT + 2 && py >= TOP - 4 && py <= TOP + plotH + 4;
  /** px span -> range clause; a brush dragged to the end of the axis is open on that side */
  function clauseOf(a: number, b: number) {
    if (!x) return null;
    const lo = Math.max(GUTTER, Math.min(a, b));
    const hi = Math.min(width - RIGHT, Math.max(a, b));
    if (hi - lo < 1) return null;
    const open0 = lo <= GUTTER + 0.5;
    const open1 = hi >= width - RIGHT - 0.5;
    if (open0 && open1) return { kind: 'range' as const, curve: hc.curve, min: tidy(x.invert(lo)), max: tidy(x.invert(hi)) };
    return {
      kind: 'range' as const,
      curve: hc.curve,
      ...(open0 ? {} : { min: tidy(x.invert(lo)) }),
      ...(open1 ? {} : { max: tidy(x.invert(hi)) }),
    };
  }
  function local(e: PointerEvent) {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    return { px: e.clientX - box.left, py: e.clientY - box.top };
  }
  function onDown(e: PointerEvent) {
    if (!brushable || e.button !== 0 || !x) return;
    const { px, py } = local(e);
    if (!inPlot(px, py)) return;
    drag = { x0: px, x1: px, mode: brushMode(e) };
    live = null;
    try {
      (e.currentTarget as Element).setPointerCapture(e.pointerId);
    } catch {
      /* synthetic pointer: dragging still works while it stays over the plot */
    }
  }
  function onUp() {
    const d = drag;
    drag = null;
    if (!d) return;
    if (live) live.end(clauseOf(d.x0, d.x1));
    else marking.clearGroup(key); // a click: this plot's brush goes
    live = null;
  }
  /** the ranges of this plot's brush as pixel spans */
  const spans = $derived.by(() => {
    if (!x || !group) return [];
    const span = (c: (typeof group.include)[number], kind: 'in' | 'out') => {
      if (c.kind !== 'range') return [];
      const a = c.min == null ? GUTTER : x(c.min);
      const b = c.max == null ? width - RIGHT : x(c.max);
      if (!Number.isFinite(a) || !Number.isFinite(b)) return [];
      const lo = Math.max(GUTTER, Math.min(a, b));
      const hi = Math.min(width - RIGHT, Math.max(a, b));
      return hi > lo ? [{ lo, hi, kind }] : [];
    };
    return [...group.include.flatMap((c) => span(c, 'in')), ...group.exclude.flatMap((c) => span(c, 'out'))];
  });

  // ----------------------------------------------------------------- hover
  let hover = $state<{ px: number; py: number; bin: number; v: number } | null>(null);
  function onMove(e: PointerEvent) {
    if (!x) return;
    const { px, py } = local(e);
    if (drag) {
      drag.x1 = px;
      if (!live && Math.abs(px - drag.x0) > 3) live = marking.beginBrush(key, drag.mode);
      const c = live ? clauseOf(drag.x0, px) : null;
      if (c) live!.update(c);
      hover = null;
      return;
    }
    if (!inPlot(px, py)) {
      hover = null;
      return;
    }
    const v = x.invert(px);
    const e2 = hc.edges;
    let bin = -1;
    for (let i = 0; i < e2.length - 1; i++) if (v >= e2[i] && v <= e2[i + 1]) bin = i;
    hover = { px, py, bin, v };
  }
  function cdfAt(f: HistogramBlock, v: number): number | null {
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
  const unitText = $derived(hc.unit && hc.unit !== 'v/v' ? ` ${hc.unit}` : '');
  const tip = $derived.by(() => {
    if (!hover) return null;
    if (mode === 'cdf') {
      const rows: TipRow[] = facets.slice(0, 12).flatMap((f, k) => {
        const m = markedFacets[k];
        return [
          { label: `${f.label} at or below`, value: fmt.pct(cdfAt(f, hover!.v)), color: f.color },
          ...(m && m.block.stats.n ? [{ label: `${facets.length > 1 ? f.label + ' · ' : ''}marked at or below`, value: fmt.pct(cdfAt(m.block, hover!.v)), color: theme.mark }] : []),
        ];
      });
      return { title: `${hc.curve} ≤ ${fmt.num(hover.v)}${unitText}`, rows };
    }
    if (hover.bin < 0) return null;
    const i = hover.bin;
    if (cmp) {
      return {
        title: `${fmt.num(hc.edges[i])} – ${fmt.num(hc.edges[i + 1])}${unitText}`,
        rows: [
          { label: 'marked (share of the marked)', value: fmt.pct(cmp.marked[i]), color: facets[0].color, key: 'line' as const },
          { label: 'rest (share of the rest)', value: fmt.pct(cmp.rest[i]), color: theme.ink2, key: 'rect' as const },
        ],
      };
    }
    const rows: TipRow[] = facets.slice(0, 12).flatMap((f, k) => {
      const m = markedFacets[k];
      return [
        {
          label: `${facets.length > 1 ? f.label + ' · ' : ''}${fmt.plural(f.counts[i], 'sample')}${hc.weighted ? ` · ${fmt.num(f.weights[i])} m` : ''}`,
          value: fmt.pct(f.fraction[i]),
          color: f.color,
          key: 'rect' as const,
        },
        ...(m ? [{ label: `  of which marked · ${fmt.plural(m.block.counts[i], 'sample')}`, value: fmt.pct(m.fraction[i]), color: theme.mark, key: 'line' as const }] : []),
      ];
    });
    return { title: `${fmt.num(hc.edges[i])} – ${fmt.num(hc.edges[i + 1])}${unitText}`, rows };
  });

  /** "marked: n = 1,240 · 8.7 % of the thickness · mean 0.27 (all 0.21)" */
  const markedLine = $derived.by(() => {
    if (!markedOk || !marked) return null;
    const m = marked.overall;
    const all = hc.overall;
    if (!m.stats.n) return `marked: no ${hc.curve} values`;
    const share = all.stats.weight > 0 ? m.stats.weight / all.stats.weight : null;
    if (compact) return `marked: n = ${fmt.int(m.stats.n)} · ${fmt.pct(share)} · mean ${fmt.num(m.stats.mean)} (all ${fmt.num(all.stats.mean)})`;
    return `marked: n = ${fmt.int(m.stats.n)} · ${fmt.pct(share)} of the ${hc.weighted ? 'thickness' : 'samples'} · mean ${fmt.num(m.stats.mean)} (all ${fmt.num(all.stats.mean)}) · P50 ${fmt.num(m.stats.p50)} (all ${fmt.num(all.stats.p50)})`;
  });
</script>

{#if x}
  <div class="wrap" class:brushable bind:clientWidth={width} role="presentation" onpointerleave={() => !drag && (hover = null)}>
    {#if width > 0}
      <svg {width} {height} role="img" aria-label="Distribution of {hc.curve}{brushable ? '; drag along the axis to mark a value range' : ''}"
        onpointermove={onMove} onpointerdown={onDown} onpointerup={onUp} onpointercancel={onUp}>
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
          {#each facets as f, k (f.key)}
            {@const m = markedFacets[k]}
            <path
              d={cdfPath(f.cdf)}
              fill="none"
              stroke={f.color}
              stroke-width={recede ? 1.5 : 2}
              stroke-linejoin="round"
              opacity={recede ? 0.4 : hc.groupBy === 'well' && ui.highlightedWell && ui.highlightedWell !== f.well ? 0.35 : 1}
            />
            {#if m && m.block.stats.n}
              <path d={cdfPath(m.block.cdf)} fill="none" stroke={f.color} stroke-width="2.5" stroke-linejoin="round" />
            {/if}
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
            <path d={stepPath(f.fraction, true)} fill={withAlpha(f.color, recede ? 0.05 : 0.1)} stroke="none" />
          {/each}
          {#each facets as f, k (f.key)}
            {@const m = markedFacets[k]}
            {#if m}<path d={stepPath(m.fraction, true)} fill={withAlpha(f.color, 0.55)} stroke="none" />{/if}
            <path d={stepPath(f.fraction, false)} fill="none" stroke={f.color} stroke-width={recede ? 1.25 : 2} stroke-linejoin="round" opacity={recede ? 0.55 : 1} />
            {#if f.stats.p50 != null && !recede}
              <line x1={x(f.stats.p50)} x2={x(f.stats.p50)} y1={TOP} y2={TOP + plotH} stroke={f.color} stroke-width="1.5" />
            {/if}
          {/each}
        {:else}
          {#each facets as f, i (f.key)}
            {@const top = multi ? facetTop(i) : TOP}
            {@const fh = multi ? facetH : plotH}
            {@const dimmed = hc.groupBy === 'well' && ui.highlightedWell != null && ui.highlightedWell !== f.well}
            {@const m = markedFacets[i]}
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
                {#if m && fh >= 60}<text class="fn" x="16" y={top + fh / 2 + 24}>{fmt.int(m.block.stats.n)} marked</text>{/if}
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
            {#if cmp}
              <!-- marked vs rest: the rest as receding gray bars, the marked as an outline in the curve's colour -->
              {#each cmp.rest as fr, b (b)}
                {#if fr > 0}
                  {@const x0 = x(hc.edges[b])}
                  {@const w = x(hc.edges[b + 1]) - x0}
                  {@const y0 = yFrac(fr, 0)}
                  <path d={barPath(w > 3 ? x0 + 1 : x0, y0, w > 3 ? w - 2 : Math.max(0.8, w), top + fh - y0, 'up', 3)} fill={theme.ink2} opacity={RECEDE} />
                {/if}
              {/each}
              <path d={stepPath(cmp.marked, true)} fill={withAlpha(f.color, 0.18)} stroke="none" />
              <path d={stepPath(cmp.marked, false)} fill="none" stroke={f.color} stroke-width="2" stroke-linejoin="round" data-compare-marked />
            {:else}
            <g opacity={dimmed ? 0.35 : 1}>
              {#each f.fraction as fr, b (b)}
                {#if fr > 0}
                  {@const x0 = x(hc.edges[b])}
                  {@const x1 = x(hc.edges[b + 1])}
                  {@const y0 = yFrac(fr, multi ? i : 0)}
                  {@const w = x1 - x0}
                  <path d={barPath(w > 3 ? x0 + 1 : x0, y0, w > 3 ? w - 2 : Math.max(0.8, w), top + fh - y0, 'up', 3)} fill={f.color} opacity={recede ? RECEDE : 1} />
                  {#if m && m.fraction[b] > 0}
                    {@const ym = yFrac(Math.min(fr, m.fraction[b]), multi ? i : 0)}
                    <path d={barPath(w > 3 ? x0 + 1 : x0, ym, w > 3 ? w - 2 : Math.max(0.8, w), top + fh - ym, 'up', 3)} fill={f.color} />
                  {/if}
                {/if}
              {/each}
            </g>
            {/if}
            <!-- reference lines -->
            {#if !compact}
              {#each refs(f) as r (r.k)}
                <line
                  class="ref"
                  class:mean={r.strong}
                  class:p50={r.k === 'P50'}
                  x1={r.px}
                  x2={r.px}
                  y1={multi || compact ? top : r.lane === 0 ? TOP - 16 : r.lane === 1 ? TOP - 2 : TOP}
                  y2={top + fh}
                />
                {#if !multi && !compact && r.lane >= 0}
                  <text class="ref-label" class:strong={r.strong} x={r.px + 3} y={r.lane === 0 ? TOP - 20 : TOP - 6}>
                    {r.k} {fmt.num(r.v)}
                  </text>
                {/if}
              {/each}
            {/if}
            {#if multi && f.stats.mean != null}
              <circle cx={x(f.stats.mean)} cy={top + 3} r="5" fill={theme.surface} />
              <circle cx={x(f.stats.mean)} cy={top + 3} r="3" fill={theme.ink} />
            {/if}
          {/each}
        {/if}
        <line class="axis" x1={GUTTER} x2={width - RIGHT} y1={TOP + plotH} y2={TOP + plotH} />

        <!-- this plot's brush: marked value ranges (subtracted ones dashed) -->
        {#each spans as s, k (k)}
          <rect class="brush" class:out={s.kind === 'out'} x={s.lo} y={TOP} width={s.hi - s.lo} height={plotH} />
          <line class="brush-edge" class:out={s.kind === 'out'} x1={s.lo} x2={s.lo} y1={TOP - 3} y2={TOP + plotH + 3} />
          <line class="brush-edge" class:out={s.kind === 'out'} x1={s.hi} x2={s.hi} y1={TOP - 3} y2={TOP + plotH + 3} />
        {/each}
        {#if drag && Math.abs(drag.x1 - drag.x0) > 3}
          {@const lo = Math.max(GUTTER, Math.min(drag.x0, drag.x1))}
          {@const hi = Math.min(width - RIGHT, Math.max(drag.x0, drag.x1))}
          <rect class="brush live" class:out={drag.mode === 'subtract'} x={lo} y={TOP} width={Math.max(0, hi - lo)} height={plotH} />
        {/if}
      </svg>
      <Tooltip open={!!tip} x={hover?.px} y={hover?.py} title={tip?.title} rows={tip?.rows ?? []} />
    {/if}
  </div>
  <div class="foot" class:compact>
    {#if mode === 'cdf' || layout === 'overlay'}
      {#if hc.groupBy === 'well'}<span class="key">One line per well{ui.highlightedWell ? `, ${ui.highlightedWell} in ink` : ''} · hover for values</span>
      {:else if facets.length > 1}<Legend shape="line" items={facets.map((f) => ({ label: `${f.label} (n ${fmt.compact(f.stats.n)})`, color: f.color }))} />{/if}
      {#if layout === 'overlay' && mode === 'hist' && !recede && !compact}<span class="key">Vertical lines: P50 of each group</span>{/if}
      {#if mode === 'cdf' && markedOk}<span class="key">Heavy line: the marked samples</span>{/if}
    {:else if !compact}
      <span class="key">
        <svg width="14" height="12" aria-hidden="true"><line x1="7" x2="7" y1="0" y2="12" class="ref" /></svg>P10 · P50 · P90
        <svg width="14" height="12" aria-hidden="true"><line x1="7" x2="7" y1="0" y2="12" class="ref mean" /></svg>mean
        <span class="muted">· y = share of {facets.length > 1 ? 'each group’s' : 'the'} {hc.weighted ? 'thickness' : 'samples'} per bin{multi ? ' (shared scale)' : ''}</span>
      </span>
    {/if}
    {#if cmp}<span class="key" data-compare-key>marked n {fmt.compact(cmp.nMarked)} vs rest n {fmt.compact(cmp.nRest)} · each = 100 %</span>{/if}
    {#if markedLine}<span class="key marked" title={compact ? 'The marked samples against all samples in the filter: count, share of the thickness, mean' : undefined}><span class="sw"></span>{markedLine}</span>{/if}
  </div>
{/if}

<style>
  .wrap {
    position: relative;
  }
  .wrap.brushable svg {
    cursor: crosshair;
    touch-action: none;
  }
  svg {
    display: block;
    overflow: visible;
    user-select: none;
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
  .fn {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .flabel.clickable {
    cursor: pointer;
  }
  .brush {
    fill: var(--mark-wash);
    pointer-events: none;
  }
  .brush.out {
    fill: color-mix(in srgb, var(--surface) 55%, transparent);
  }
  .brush.live {
    stroke: var(--mark);
    stroke-width: 1;
  }
  .brush-edge {
    stroke: var(--mark);
    stroke-width: 1.5;
    pointer-events: none;
  }
  .brush-edge.out {
    stroke-dasharray: 4 3;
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
  .foot.compact {
    margin-top: 2px;
    gap: 2px 12px;
    flex-wrap: nowrap;
    overflow: hidden;
    white-space: nowrap;
  }
  .foot.compact .key.marked {
    overflow: hidden;
    text-overflow: ellipsis;
    display: block;
  }
  .foot.compact .sw {
    display: inline-block;
    vertical-align: -2px;
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .key svg {
    display: inline-block;
  }
  .key.marked {
    color: var(--ink);
    font-variant-numeric: tabular-nums;
  }
  .sw {
    width: 3px;
    height: 12px;
    border-radius: 1px;
    background: var(--mark);
    margin-right: 3px;
  }
  .muted {
    color: var(--ink-2);
  }
</style>
