<!--
  Log Sw against TVDSS for all wells (canvas), the function's Sw on the same samples, and the
  fluid contacts as horizontal lines (SVG overlay). Contact lines marked editable can be dragged:
  `onchange(key, depth)` fires while dragging (rounded to 0.5 m), `ondrag(active)` at start / end.
  Sw on x from 0 to 1, depth positive down. Wells are told apart by the highlight, not by hue.
-->
<script lang="ts" module>
  export interface ContactLine {
    key: string;
    kind: 'fwl' | 'owc' | 'goc';
    region: string;
    depth: number;
    editable: boolean;
    /** drawn thinner: a region other than the default */
    secondary?: boolean;
  }
</script>

<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { SatFitResult } from '$lib/api/types.saturation';
  import { chartTheme, curveColor, withAlpha } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { su } from './units';

  interface Props {
    points: SatFitResult['points'] | undefined;
    lines: ContactLine[];
    domain: [number, number];
    height?: number;
    stale?: boolean;
    showPredicted?: boolean;
    onchange?: (key: string, depth: number) => void;
    ondrag?: (active: boolean) => void;
  }
  let { points, lines, domain, height = 460, stale = false, showPredicted = true, onchange, ondrag }: Props = $props();

  const M = { top: 12, right: 92, bottom: 38, left: 64 };
  let width = $state(0);
  let canvas = $state<HTMLCanvasElement>();
  let svg = $state<SVGSVGElement>();
  let hover = $state<{ i: number; x: number; y: number } | null>(null);
  let drag = $state<string | null>(null);

  const t = $derived(chartTheme());
  const iw = $derived(Math.max(40, width - M.left - M.right));
  const ih = $derived(Math.max(40, height - M.top - M.bottom));
  const x = $derived(scaleLinear().domain([0, 1]).range([0, iw]));
  const y = $derived(scaleLinear().domain(domain).range([0, ih]));
  const yTicks = $derived(y.ticks(8));
  const swColor = $derived(curveColor('SW'));

  $effect(() => {
    if (!canvas || width <= 0) return;
    const ctx = setupCanvas(canvas, iw, ih);
    const p = points;
    if (!p) return;
    const hl = ui.highlightedWell;
    const hlIdx = hl ? p.wells.indexOf(hl) : -1;
    const n = p.sw.length;
    const base = withAlpha(t.ink3, 0.45);
    // log Sw: all wells muted, highlighted well on top in ink
    for (const pass of [0, 1]) {
      for (let i = 0; i < n; i++) {
        const on = p.well[i] === hlIdx;
        if ((pass === 1) !== on) continue;
        const sw = p.sw[i], d = p.tvdss[i];
        if (!Number.isFinite(sw) || !Number.isFinite(d)) continue;
        const px = x(sw), py = y(d);
        if (py < -2 || py > ih + 2) continue;
        ctx.fillStyle = on ? t.highlight : base;
        ctx.fillRect(px - (on ? 1.5 : 1.2), py - (on ? 1.5 : 1.2), on ? 3 : 2.4, on ? 3 : 2.4);
      }
    }
    if (showPredicted) {
      ctx.fillStyle = withAlpha(swColor, 0.85);
      for (let i = 0; i < n; i++) {
        const sw = p.swPredicted[i], d = p.tvdss[i];
        if (!Number.isFinite(sw) || !Number.isFinite(d)) continue;
        const py = y(d);
        if (py < -2 || py > ih + 2) continue;
        ctx.fillRect(x(sw) - 1, py - 1, 2, 2);
      }
    }
  });

  function lineColor(kind: ContactLine['kind']) {
    return kind === 'fwl' ? t.ink : kind === 'owc' ? t.fluid.water : t.fluid.gas;
  }
  const LABEL = { fwl: 'FWL', owc: 'OWC', goc: 'GOC' } as const;

  function localY(e: PointerEvent) {
    const box = svg!.getBoundingClientRect();
    return e.clientY - box.top - M.top;
  }
  function down(e: PointerEvent, l: ContactLine) {
    if (!l.editable) return;
    e.preventDefault();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    drag = l.key;
    hover = null;
    ondrag?.(true);
  }
  function moveLine(e: PointerEvent) {
    if (!drag) return;
    const d = Math.round(y.invert(Math.max(0, Math.min(ih, localY(e)))) * 2) / 2;
    onchange?.(drag, d);
  }
  function up() {
    if (!drag) return;
    drag = null;
    ondrag?.(false);
  }
  function key(e: KeyboardEvent, l: ContactLine) {
    if (!l.editable) return;
    const step = e.shiftKey ? 5 : 0.5;
    if (e.key === 'ArrowUp') onchange?.(l.key, l.depth - step);
    else if (e.key === 'ArrowDown') onchange?.(l.key, l.depth + step);
    else return;
    e.preventDefault();
  }

  function pmove(e: PointerEvent) {
    if (drag) return moveLine(e);
    const p = points;
    if (!p) return;
    const box = svg!.getBoundingClientRect();
    const mx = e.clientX - box.left - M.left, my = e.clientY - box.top - M.top;
    let best = -1, bd = 14 * 14;
    for (let i = 0; i < p.sw.length; i++) {
      const sw = p.sw[i];
      if (!Number.isFinite(sw)) continue;
      const dx = x(sw) - mx, dy = y(p.tvdss[i]) - my;
      const dd = dx * dx + dy * dy;
      if (dd < bd) { bd = dd; best = i; }
    }
    hover = best >= 0 ? { i: best, x: e.clientX - box.left, y: e.clientY - box.top } : null;
  }
  function click() {
    if (hover && points) {
      const w = points.wells[points.well[hover.i]];
      ui.highlightedWell = ui.highlightedWell === w ? null : w;
    }
  }
  const tip = $derived.by(() => {
    if (!hover || !points) return null;
    const p = points, i = hover.i;
    return {
      title: p.wells[p.well[i]],
      rows: [
        { label: 'log Sw', value: su(p.sw[i]), color: t.ink3, key: 'dot' as const },
        { label: 'function Sw', value: su(p.swPredicted[i]), color: swColor, key: 'dot' as const },
        { label: 'TVDSS', value: fmt.depth(p.tvdss[i]) },
        { label: 'height above FWL', value: fmt.depth(p.height[i]) },
        { label: 'calibrates the fit', value: p.used[i] ? 'yes' : 'no' },
      ],
    };
  });
</script>

<div class="wrap" class:stale bind:clientWidth={width} style:height="{height}px">
  {#if width > 0}
    <canvas bind:this={canvas} style:left="{M.left}px" style:top="{M.top}px"></canvas>
    <!-- svelte-ignore a11y_click_events_have_key_events (clicking a sample only highlights its well) -->
    <svg
      bind:this={svg}
      {width}
      {height}
      role="presentation"
      aria-label="Log water saturation against depth with fluid contacts"
      onpointermove={pmove}
      onpointerup={up}
      onpointerleave={() => (hover = null)}
      onclick={click}
    >
      <g transform="translate({M.left},{M.top})">
        {#each yTicks as d (d)}
          <line class="grid" x1={0} x2={iw} y1={y(d)} y2={y(d)} />
          <text class="tick" x={-8} y={y(d)} dy="0.32em" text-anchor="end">{fmt.int(d)}</text>
        {/each}
        {#each [0, 0.2, 0.4, 0.6, 0.8, 1] as s (s)}
          <line class="grid" x1={x(s)} x2={x(s)} y1={0} y2={ih} />
          <text class="tick" x={x(s)} y={ih + 16} text-anchor="middle">{s}</text>
        {/each}
        <rect class="frame" x={0} y={0} width={iw} height={ih} />
        <text class="axl" x={iw / 2} y={ih + 32} text-anchor="middle">Water saturation (v/v)</text>
        <text class="axl" transform="translate({-50},{ih / 2}) rotate(-90)" text-anchor="middle">TVDSS (m)</text>
        {#each lines as l (l.key)}
          {@const yy = y(l.depth)}
          {#if yy >= -1 && yy <= ih + 1}
            {@const c = lineColor(l.kind)}
            <g class="contact" class:editable={l.editable} class:active={drag === l.key}>
              <line x1={0} x2={iw} y1={yy} y2={yy} stroke={c} stroke-width={l.secondary ? 1.25 : 2} />
              <text x={iw + 6} y={yy} dy="-0.15em" class="cl">{LABEL[l.kind]} {fmt.num(l.depth)}</text>
              <text x={iw + 6} y={yy} dy="1.05em" class="cr">{l.region}</text>
              {#if l.editable}
                <!-- generous drag target -->
                <rect
                  class="hit"
                  x={0}
                  y={yy - 7}
                  width={iw + M.right - 4}
                  height={14}
                  role="slider"
                  tabindex="0"
                  aria-label="{LABEL[l.kind]} of {l.region}, m TVDSS"
                  aria-valuenow={l.depth}
                  onpointerdown={(e) => down(e, l)}
                  onkeydown={(e) => key(e, l)}
                />
              {/if}
            </g>
          {/if}
        {/each}
      </g>
    </svg>
    <Tooltip open={!!tip && !drag} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
  {/if}
</div>

<style>
  .wrap {
    position: relative;
    transition: opacity 0.15s;
  }
  .wrap.stale canvas {
    opacity: 0.55;
  }
  canvas {
    position: absolute;
    pointer-events: none;
  }
  svg {
    position: absolute;
    inset: 0;
    overflow: visible;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .frame {
    fill: none;
    stroke: var(--axis);
    stroke-width: 1;
  }
  .tick {
    font-size: var(--fs-xs);
    fill: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .axl {
    font-size: var(--fs-xs);
    fill: var(--ink-2);
  }
  .cl {
    font-size: var(--fs-xs);
    fill: var(--ink);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .cr {
    font-size: var(--fs-xs);
    fill: var(--ink-2);
  }
  .hit {
    fill: transparent;
    cursor: ns-resize;
  }
  .hit:focus-visible {
    outline: none;
    fill: var(--accent-wash);
  }
  .contact.active line,
  .contact.editable:hover line {
    stroke-width: 3;
  }
</style>
