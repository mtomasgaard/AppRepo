<!--
  Vertical profile of a continuous property: one value per layer, K down the y axis (top of the
  zone at the top). Points = blocked cells' declustered layer mean (marker area ~ cells), lines
  = the vertical trend and the model's layer mean. Crosshair snaps to a layer.
-->
<script lang="ts">
  import { scaleLinear, scaleSqrt } from 'd3-scale';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  interface Series {
    label: string;
    color: string;
    kind: 'points' | 'line';
    k: ArrayLike<number>;
    v: ArrayLike<number>;
    n?: ArrayLike<number>;
  }
  interface Props {
    series: Series[];
    kRange: [number, number];
    xLabel: string;
    unit?: string;
    height?: number;
    /** highlighted layer (current K slice) */
    current?: number | null;
  }
  let { series, kRange, xLabel, unit, height = 200, current = null }: Props = $props();

  const M = { top: 6, right: 12, bottom: 30, left: 40 };
  let width = $state(0);
  let hover = $state<{ x: number; y: number; k: number } | null>(null);
  const t = $derived((void ui.theme, chartTheme()));

  const vals = $derived(series.flatMap((s) => Array.from(s.v).filter(Number.isFinite)));
  const x = $derived.by(() => {
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.1 || 1;
    return scaleLinear().domain([lo - pad, hi + pad]).range([M.left, Math.max(M.left + 20, width - M.right)]).nice();
  });
  const y = $derived(scaleLinear().domain([kRange[0] - 0.5, kRange[1] + 0.5]).range([M.top, height - M.bottom]));
  const maxN = $derived(Math.max(1, ...series.flatMap((s) => (s.kind === 'points' && s.n ? Array.from(s.n) : []))));
  const r = $derived(scaleSqrt().domain([0, maxN]).range([2.5, 6]));
  const xf = $derived(tickFormat(Math.max(...vals.map(Math.abs), 1)));
  const kTicks = $derived.by(() => {
    const n = kRange[1] - kRange[0] + 1;
    const step = Math.max(1, Math.ceil(n / Math.max(2, Math.floor((height - M.top - M.bottom) / 22))));
    const out: number[] = [];
    for (let k = kRange[0]; k <= kRange[1]; k += step) out.push(k);
    return out;
  });

  function path(s: Series) {
    let d = '';
    let pen = false;
    for (let i = 0; i < s.k.length; i++) {
      const v = s.v[i];
      if (!Number.isFinite(v)) {
        pen = false;
        continue;
      }
      d += `${pen ? 'L' : 'M'}${x(v)},${y(s.k[i])}`;
      pen = true;
    }
    return d;
  }
  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const py = e.clientY - box.top;
    const k = Math.round(y.invert(py));
    hover = k >= kRange[0] && k <= kRange[1] ? { x: e.clientX - box.left, y: py, k } : null;
  }
  const tip = $derived.by<TipRow[]>(() => {
    if (!hover) return [];
    const out: TipRow[] = [];
    for (const s of series) {
      for (let i = 0; i < s.k.length; i++) {
        if (s.k[i] === hover.k && Number.isFinite(s.v[i])) {
          out.push({
            label: s.n ? `${s.label} (${fmt.int(s.n[i])})` : s.label,
            value: fmt.unit(s.v[i], unit),
            color: s.color,
            key: s.kind === 'points' ? 'dot' : 'line',
          });
          break;
        }
      }
    }
    return out;
  });
</script>

<div class="pc" bind:clientWidth={width}>
  {#if width > 0 && vals.length}
    <svg {width} {height} role="img" aria-label="Vertical profile by layer" onpointermove={move} onpointerleave={() => (hover = null)}>
      {#each x.ticks(Math.max(2, Math.floor(width / 80))) as v (v)}
        <line class="grid" x1={x(v)} x2={x(v)} y1={M.top} y2={height - M.bottom} />
        <text class="tick" x={x(v)} y={height - M.bottom + 13} text-anchor="middle">{xf(v)}</text>
      {/each}
      {#each kTicks as k (k)}
        <text class="tick" x={M.left - 5} y={y(k)} dy="0.32em" text-anchor="end">{k}</text>
      {/each}
      {#if current !== null && current >= kRange[0] && current <= kRange[1]}
        <rect class="cur" x={M.left} width={Math.max(0, width - M.left - M.right)} y={y(current - 0.5)} height={y(current + 0.5) - y(current - 0.5)} />
      {/if}
      <line class="axis" x1={M.left} x2={M.left} y1={M.top} y2={height - M.bottom} />
      <text class="axlabel" x={(M.left + width - M.right) / 2} y={height - 3} text-anchor="middle">{xLabel}</text>
      <text class="axlabel" transform="translate(10,{(M.top + height - M.bottom) / 2}) rotate(-90)" text-anchor="middle">Layer K</text>
      {#each series as s (s.label)}
        {#if s.kind === 'line'}<path d={path(s)} fill="none" stroke={s.color} stroke-width="2" stroke-linejoin="round" />{/if}
      {/each}
      {#each series as s (s.label)}
        {#if s.kind === 'points'}
          {#each Array.from(s.k) as k, i (i)}
            {#if Number.isFinite(s.v[i])}
              <circle cx={x(s.v[i])} cy={y(k)} r={s.n ? r(s.n[i]) : 3} fill={s.color} stroke={t.surface} stroke-width="2" />
            {/if}
          {/each}
        {/if}
      {/each}
      {#if hover}<line class="cross" x1={M.left} x2={width - M.right} y1={y(hover.k)} y2={y(hover.k)} />{/if}
    </svg>
    <Tooltip open={!!hover && tip.length > 0} x={hover?.x} y={hover?.y} title="Layer K {hover?.k}" rows={tip} />
  {/if}
  <div class="legend">
    {#each series as s (s.label)}
      <span class="li"><span class="key {s.kind}" style:background={s.color}></span>{s.label}</span>
    {/each}
  </div>
</div>

<style>
  .pc {
    position: relative;
    min-width: 0;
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
  .cur {
    fill: var(--accent-wash);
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
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 10px;
    font-size: var(--fs-xs);
  }
  .li {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .key.line {
    width: 12px;
    height: 2px;
  }
  .key.points {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
</style>
