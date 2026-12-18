<!--
  One variogram panel (normal-score units, sill 1): experimental points (area ~ number of pairs,
  never joined) and model curves (2px lines). The crosshair snaps to the nearest lag and reads
  every series there.
-->
<script lang="ts" module>
  export interface VgSeries {
    label: string;
    color: string;
    kind: 'points' | 'line';
    h: ArrayLike<number>;
    gamma: ArrayLike<number>;
    nPairs?: ArrayLike<number>;
  }
</script>

<script lang="ts">
  import { scaleLinear, scaleSqrt } from 'd3-scale';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  interface Props {
    title: string;
    xLabel?: string;
    series: VgSeries[];
    height?: number;
    /** shown instead of the plot when there is nothing to draw */
    empty?: string;
  }
  let { title, xLabel = 'Lag (m)', series, height = 180, empty = 'No pairs' }: Props = $props();

  const M = { top: 8, right: 10, bottom: 30, left: 34 };
  let width = $state(0);
  let hover = $state<{ x: number; y: number; h: number } | null>(null);
  const t = $derived((void ui.theme, chartTheme()));

  const pts = $derived(
    series.map((s) => {
      const out: { h: number; g: number; n: number }[] = [];
      for (let i = 0; i < s.h.length; i++) {
        const h = s.h[i];
        const g = s.gamma[i];
        if (Number.isFinite(h) && Number.isFinite(g)) out.push({ h, g, n: s.nPairs ? s.nPairs[i] : 0 });
      }
      return out;
    }),
  );
  const hasData = $derived(pts.some((p) => p.length > 0));
  const xMax = $derived(Math.max(1, ...pts.flatMap((p) => p.map((d) => d.h))));
  const yMax = $derived(Math.max(1.15, ...pts.flatMap((p) => p.map((d) => d.g))) * 1.02);
  const x = $derived(scaleLinear().domain([0, xMax]).range([M.left, Math.max(M.left + 20, width - M.right)]).nice());
  const y = $derived(scaleLinear().domain([0, yMax]).range([height - M.bottom, M.top]));
  const maxPairs = $derived(Math.max(1, ...pts.flatMap((p, i) => (series[i].kind === 'points' ? p.map((d) => d.n) : []))));
  const r = $derived(scaleSqrt().domain([0, maxPairs]).range([3, 7]));
  const xf = $derived(tickFormat(xMax));

  function path(p: { h: number; g: number }[]) {
    return p.map((d, i) => `${i ? 'L' : 'M'}${x(d.h)},${y(d.g)}`).join('');
  }
  function at(p: { h: number; g: number }[], h: number): number | null {
    if (!p.length) return null;
    for (let i = 1; i < p.length; i++) {
      if (p[i].h >= h) {
        const a = p[i - 1];
        const b = p[i];
        return a.g + ((b.g - a.g) * (h - a.h)) / Math.max(1e-9, b.h - a.h);
      }
    }
    return null;
  }
  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    // snap to the nearest experimental lag, else follow the pointer along the model
    let best: number | null = null;
    let bd = Infinity;
    pts.forEach((p, i) => {
      if (series[i].kind !== 'points') return;
      for (const d of p) {
        const dd = Math.abs(x(d.h) - px);
        if (dd < bd) {
          bd = dd;
          best = d.h;
        }
      }
    });
    const h = best !== null && bd < 30 ? best : x.invert(px);
    hover = h >= 0 && h <= x.domain()[1] ? { x: px, y: py, h } : null;
  }
  const tip = $derived.by<TipRow[]>(() => {
    if (!hover) return [];
    const rows: TipRow[] = [];
    pts.forEach((p, i) => {
      const s = series[i];
      if (s.kind === 'points') {
        const d = p.find((q) => Math.abs(q.h - hover!.h) < 1e-6);
        if (d) rows.push({ label: `${s.label} (${fmt.int(d.n)} pairs)`, value: fmt.fixed(d.g, 2), color: s.color, key: 'dot' });
      } else {
        const g = at(p, hover!.h);
        if (g !== null) rows.push({ label: s.label, value: fmt.fixed(g, 2), color: s.color, key: 'line' });
      }
    });
    return rows;
  });
</script>

<div class="vg" bind:clientWidth={width}>
  <div class="head"><span class="t">{title}</span></div>
  {#if !hasData}
    <div class="empty" style:height="{height}px">{empty}</div>
  {:else if width > 0}
    <svg {width} {height} role="img" aria-label="{title}: variogram" onpointermove={move} onpointerleave={() => (hover = null)}>
      {#each y.ticks(3) as v (v)}
        <line class="grid" x1={M.left} x2={width - M.right} y1={y(v)} y2={y(v)} />
        <text class="tick" x={M.left - 5} y={y(v)} dy="0.32em" text-anchor="end">{fmt.num(v)}</text>
      {/each}
      <line class="sill" x1={M.left} x2={width - M.right} y1={y(1)} y2={y(1)} />
      {#each x.ticks(Math.max(2, Math.floor(width / 80))) as v (v)}
        <text class="tick" x={x(v)} y={height - M.bottom + 13} text-anchor="middle">{xf(v)}</text>
      {/each}
      <line class="axis" x1={M.left} x2={width - M.right} y1={height - M.bottom} y2={height - M.bottom} />
      <text class="axlabel" x={(M.left + width - M.right) / 2} y={height - 3} text-anchor="middle">{xLabel}</text>
      {#each series as s, i (s.label)}
        {#if s.kind === 'line'}
          <path d={path(pts[i])} fill="none" stroke={s.color} stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
        {/if}
      {/each}
      {#each series as s, i (s.label)}
        {#if s.kind === 'points'}
          {#each pts[i] as d, k (k)}
            <circle cx={x(d.h)} cy={y(d.g)} r={r(d.n)} fill={s.color} stroke={t.surface} stroke-width="2" />
          {/each}
        {/if}
      {/each}
      {#if hover}<line class="cross" x1={x(hover.h)} x2={x(hover.h)} y1={M.top} y2={height - M.bottom} />{/if}
    </svg>
    <Tooltip open={!!hover && tip.length > 0} x={hover?.x} y={hover?.y} title="lag {fmt.metres(hover?.h)}" rows={tip} />
  {/if}
  <div class="legend">
    {#each series as s (s.label)}
      <span class="li"><span class="key {s.kind}" style:background={s.color}></span>{s.label}</span>
    {/each}
  </div>
</div>

<style>
  .vg {
    position: relative;
    min-width: 0;
  }
  .head {
    font-size: var(--fs-sm);
    font-weight: 600;
    margin-bottom: 2px;
  }
  svg {
    display: block;
  }
  .grid {
    stroke: var(--grid);
  }
  .axis {
    stroke: var(--axis);
  }
  .sill {
    stroke: var(--axis);
  }
  .tick {
    fill: var(--ink-2);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
  }
  .axlabel {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .cross {
    stroke: var(--ink-2);
  }
  .empty {
    display: grid;
    place-items: center;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    background: var(--surface-2);
    border-radius: var(--radius-sm);
    text-align: center;
    padding: 0 12px;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 10px;
    font-size: var(--fs-xs);
    color: var(--ink);
  }
  .li {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .key.line {
    width: 12px;
    height: 2px;
    border-radius: 1px;
  }
  .key.points {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
</style>
