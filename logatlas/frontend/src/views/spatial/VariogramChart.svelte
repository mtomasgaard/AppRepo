<!--
  Experimental variogram + model, hand-drawn SVG (d3-scale).

  - points only (never joined): marker AREA ~ number of pairs, with a visible minimum radius;
    lags with fewer than `minPairs` pairs are drawn hollow (they are not used by the fit)
  - model curve 2px, evaluated client-side (model.ts) so edits redraw immediately
  - sill reference line labelled directly; nugget marked on the y axis; range marked on the x axis
  - optional per-well experimental variograms as thin low-contrast lines (highlighted well in ink)
  - crosshair snaps to the nearest lag: tooltip with lag, gamma, pairs and the model value
-->
<script lang="ts">
  import { scaleLinear, scaleSqrt } from 'd3-scale';
  import { line } from 'd3-shape';
  import type { LagValues, VariogramModelSpec, VariogramPerWell } from '$lib/api/types.spatial';
  import { chartTheme, withAlpha } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { gammaAt, modelCurve } from './model';
  import { sig } from './numfmt';

  interface Props {
    lags: LagValues;
    edges: number[];
    model: VariogramModelSpec | null;
    /** level of the sill reference line (data variance, or 1 when standardised) */
    sillRef: number;
    sillLabel: string;
    minPairs: number;
    perWell?: VariogramPerWell[] | null;
    xLabel?: string;
    height?: number;
    stale?: boolean;
    /** extra x extent (e.g. so a long range stays visible); the axis still starts at 0 */
    xMaxHint?: number;
  }
  let {
    lags,
    edges,
    model,
    sillRef,
    sillLabel,
    minPairs,
    perWell = null,
    xLabel = 'Lag distance (m)',
    height = 280,
    stale = false,
    xMaxHint,
  }: Props = $props();

  const M = { top: 16, right: 18, bottom: 40, left: 58 };
  let width = $state(0);
  const clipId = `vg-clip-${Math.random().toString(36).slice(2, 9)}`;
  let hover = $state<{ i: number; x: number; y: number } | null>(null);

  const t = $derived(chartTheme());
  const iw = $derived(Math.max(40, width - M.left - M.right));
  const ih = $derived(height - M.top - M.bottom);

  interface Pt {
    i: number;
    h: number;
    g: number;
    n: number;
  }
  const pts = $derived.by<Pt[]>(() => {
    const out: Pt[] = [];
    lags.h.forEach((h, i) => {
      const g = lags.gamma[i];
      if (h != null && g != null && Number.isFinite(h) && Number.isFinite(g)) out.push({ i, h, g, n: lags.nPairs[i] });
    });
    return out;
  });
  const xMax = $derived(Math.max(edges[edges.length - 1] ?? 1, xMaxHint ?? 0) || 1);
  const yMax = $derived.by(() => {
    let m = sillRef;
    for (const p of pts) m = Math.max(m, p.g);
    if (model) m = Math.max(m, model.sill);
    return m * 1.08 || 1;
  });
  const x = $derived(scaleLinear().domain([0, xMax]).range([0, iw]).nice());
  const y = $derived(scaleLinear().domain([0, yMax]).range([ih, 0]).nice());
  const maxPairs = $derived(Math.max(1, ...pts.map((p) => p.n)));
  // marker AREA proportional to pairs: sqrt scale on radius, floor at 3.5 px so thin lags stay visible
  const r = $derived(scaleSqrt().domain([0, maxPairs]).range([3.5, 9]).clamp(true));

  /** the sill label sits above the line at the right end unless a point is there: then below it,
   *  else at the left end (UX-36) */
  const sillLabelPos = $derived.by(() => {
    const ys = y(sillRef);
    const w = sillLabel.length * 6.2 + 8;
    const hit = (x0: number, x1: number, y0: number, y1: number) =>
      pts.some((p) => x(p.h) + r(p.n) >= x0 && x(p.h) - r(p.n) <= x1 && y(p.g) + r(p.n) >= y0 && y(p.g) - r(p.n) <= y1);
    if (!hit(iw - w, iw, ys - 18, ys)) return { x: iw - 4, y: ys - 5, anchor: 'end' as const };
    if (!hit(iw - w, iw, ys, ys + 18)) return { x: iw - 4, y: ys + 13, anchor: 'end' as const };
    return { x: 4, y: ys - 5, anchor: 'start' as const };
  });
  const xFmt = $derived(tickFormat(x.domain()[1]));
  const yTicks = $derived(y.ticks(5));
  const yFmt = $derived(y.tickFormat(5));
  const xTicks = $derived(x.ticks(Math.max(3, Math.min(8, Math.floor(iw / 80)))));

  const modelPath = $derived.by(() => {
    if (!model) return '';
    const p = modelCurve(model, x.domain()[1]);
    return line<[number, number]>()
      .x((d) => x(d[0]))
      .y((d) => y(Math.min(d[1], y.domain()[1] * 1.2)))(p) ?? '';
  });
  const wellPaths = $derived.by(() => {
    if (!perWell) return [];
    return perWell.map((w) => {
      const p: [number, number][] = [];
      w.h.forEach((h, i) => {
        const g = w.gamma[i];
        if (h != null && g != null && w.nPairs[i] >= Math.max(5, minPairs / 3)) p.push([h, g]);
      });
      const d = line<[number, number]>()
        .defined((d) => d[1] <= y.domain()[1])
        .x((d) => x(d[0]))
        .y((d) => y(d[1]))(p);
      return { well: w.well, d: d ?? '' };
    });
  });
  const hl = $derived(ui.highlightedWell);

  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left - M.left;
    if (!pts.length) return;
    let best = pts[0];
    for (const p of pts) if (Math.abs(x(p.h) - px) < Math.abs(x(best.h) - px)) best = p;
    hover = { i: best.i, x: e.clientX - box.left, y: e.clientY - box.top };
  }
  const hp = $derived(hover ? pts.find((p) => p.i === hover!.i) : undefined);
  const tipRows = $derived.by<TipRow[]>(() => {
    if (!hp) return [];
    const rows: TipRow[] = [
      { label: 'gamma', value: sig(hp.g), color: t.cat[0], key: 'dot' as const },
      { label: 'pairs', value: fmt.int(hp.n) + (hp.n < minPairs ? ` (< ${minPairs}, not fitted)` : '') },
      { label: 'lag class', value: `${fmt.num(edges[hp.i])} – ${fmt.num(edges[hp.i + 1])} m` },
    ];
    if (model) rows.splice(1, 0, { label: 'model', value: sig(gammaAt(model, hp.h)), color: t.cat[1], key: 'line' as const });
    const w = hl && perWell?.find((pw) => pw.well === hl);
    if (w && w.gamma[hp.i] != null) rows.push({ label: hl!, value: sig(w.gamma[hp.i]), color: t.highlight, key: 'line' as const });
    return rows;
  });
</script>

<div class="wrap" class:stale bind:clientWidth={width} style:height="{height}px">
  {#if width > 0}
    <svg
      {width}
      {height}
      role="img"
      aria-label="Experimental variogram with model"
      onpointermove={move}
      onpointerleave={() => (hover = null)}
    >
      <defs>
        <clipPath id={clipId}><rect x="0" y="-2" width={iw} height={ih + 2} /></clipPath>
      </defs>
      <g transform="translate({M.left},{M.top})">
        <!-- grid -->
        {#each yTicks as v (v)}
          <line class="grid" x1="0" x2={iw} y1={y(v)} y2={y(v)} />
          <text class="tick" x="-8" y={y(v)} dy="0.32em" text-anchor="end">{yFmt(v)}</text>
        {/each}
        {#each xTicks as v (v)}
          <line class="grid" x1={x(v)} x2={x(v)} y1="0" y2={ih} />
          <text class="tick" x={x(v)} y={ih + 16} text-anchor="middle">{xFmt(v)}</text>
        {/each}
        <line class="axis" x1="0" x2={iw} y1={ih} y2={ih} />
        <line class="axis" x1="0" x2="0" y1="0" y2={ih} />
        <text class="label" x={iw / 2} y={ih + 34} text-anchor="middle">{xLabel}</text>
        <text class="label" transform="translate({-46},{ih / 2}) rotate(-90)" text-anchor="middle">Semivariance γ</text>

        <!-- sill reference -->
        {#if sillRef > 0 && sillRef <= y.domain()[1]}
          <line class="sill" x1="0" x2={iw} y1={y(sillRef)} y2={y(sillRef)} />
          <text class="direct" x={sillLabelPos.x} y={sillLabelPos.y} text-anchor={sillLabelPos.anchor}>{sillLabel}</text>
        {/if}

        <!-- per-well background series -->
        <g clip-path="url(#{clipId})">
        {#each wellPaths as w (w.well)}
          {#if w.well !== hl}
            <path d={w.d} fill="none" stroke={withAlpha(t.ink2, t.mode === 'dark' ? 0.28 : 0.22)} stroke-width="1" />
          {/if}
        {/each}

        </g>
        <!-- model -->
        {#if model}
          {#if model.range > 0 && model.range <= x.domain()[1]}
            <line class="guide" x1={x(model.range)} x2={x(model.range)} y1={ih} y2={y(gammaAt(model, model.range))} />
            <path d="M{x(model.range)},{ih} l-5,7 h10 z" fill={t.cat[1]} />
            <text class="direct strong" x={x(model.range)} y={ih - 6} text-anchor={x(model.range) > iw - 60 ? 'end' : 'start'} dx={x(model.range) > iw - 60 ? -4 : 4}
              >a = {fmt.num(model.range)} m</text
            >
          {:else if model.range > x.domain()[1]}
            <text class="direct" x={iw - 4} y={ih - 6} text-anchor="end">range {fmt.num(model.range)} m → beyond axis</text>
          {/if}
          {#if model.nugget > 0}
            <line x1="-6" x2="0" y1={y(model.nugget)} y2={y(model.nugget)} stroke={t.cat[1]} stroke-width="2" />
          {/if}
          <path clip-path="url(#{clipId})" d={modelPath} fill="none" stroke={t.cat[1]} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        {/if}

        <!-- experimental points -->
        {#each pts as p (p.i)}
          {@const hollow = p.n < minPairs}
          <circle
            cx={x(p.h)}
            cy={y(p.g)}
            r={r(p.n)}
            fill={hollow ? t.surface : t.cat[0]}
            stroke={hollow ? t.cat[0] : t.surface}
            stroke-width={hollow ? 1.5 : 2}
            fill-opacity={hollow ? 1 : 0.9}
          />
        {/each}

        <!-- highlighted well on top of the points -->
        <g clip-path="url(#{clipId})">
          {#each wellPaths as w (w.well)}
            {#if w.well === hl}
              <path d={w.d} fill="none" stroke={t.highlight} stroke-width="1.5" />
            {/if}
          {/each}
        </g>
        {#if hp}
          <line class="cross" x1={x(hp.h)} x2={x(hp.h)} y1="0" y2={ih} />
          <circle cx={x(hp.h)} cy={y(hp.g)} r={r(hp.n) + 3} fill="none" stroke={t.ink} stroke-width="1.5" />
        {/if}
      </g>
    </svg>
    <Tooltip open={!!hp} x={hover?.x} y={hover?.y} title={hp ? `Lag ${fmt.num(hp.h)} m` : ''} rows={tipRows} />
  {/if}
</div>

<style>
  .wrap {
    position: relative;
    width: 100%;
    transition: opacity 0.2s;
  }
  .wrap.stale {
    opacity: 0.55;
  }
  svg {
    display: block;
    overflow: visible;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .axis {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .label {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .sill {
    stroke: var(--ink-2);
    stroke-width: 1;
  }
  .guide {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .cross {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .direct {
    fill: var(--ink-2);
    paint-order: stroke;
    stroke: var(--surface);
    stroke-width: 3px;
    stroke-linejoin: round;
    font-size: var(--fs-xs);
  }
  .direct.strong {
    fill: var(--ink);
    font-weight: 600;
  }
</style>
