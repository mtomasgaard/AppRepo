<!--
  Compact map of the selected grid property: one K layer (slider) or a zone's
  thickness-weighted mean (mode of thickness for discrete), drawn on canvas with equal x/y
  scale. Wells sit at the mean position of their blocked cells; the highlighted well is ink.
  The full map lives in the Map view.
-->
<script lang="ts">
  import type { GridLayer, GridPropertyInfo, GridSummary } from '$lib/api/types.grid';
  import { chartTheme, codeColor, codeColorIn, colorLUT, propertyScale } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Legend from '$lib/ui/Legend.svelte';

  interface Props {
    layer: GridLayer;
    grid: GridSummary;
    prop: GridPropertyInfo;
    /** wells: name and absolute map position */
    wells: { name: string; x: number; y: number }[];
    height?: number;
  }
  let { layer, grid, prop, wells, height = 300 }: Props = $props();

  let width = $state(0);
  let canvas = $state<HTMLCanvasElement>();
  let hover = $state<{ q: number; px: number; py: number } | null>(null);

  const discrete = $derived(layer.kind === 'discrete');
  // stable colour domain: the property's range over the whole grid
  const domain = $derived<[number, number]>([prop.min ?? 0, prop.max ?? 1]);
  const interp = $derived(propertyScale(prop.curve ?? layer.property));
  const lut = $derived(colorLUT(interp));
  function codeFill(code: number): string {
    if (prop.curve) return codeColor(prop.curve, code);
    return codeColorIn(prop.codes, code);
  }

  // equal-scale fit of the grid bounds (offsets from origin)
  const fit = $derived.by(() => {
    const b = grid.bounds;
    const [ox, oy] = grid.origin;
    const x0 = b.xmin - ox, x1 = b.xmax - ox, y0 = b.ymin - oy, y1 = b.ymax - oy;
    const pad = 8;
    const s = Math.min((width - 2 * pad) / (x1 - x0 || 1), (height - 2 * pad) / (y1 - y0 || 1));
    const offX = pad + (width - 2 * pad - s * (x1 - x0)) / 2;
    const offY = pad + (height - 2 * pad - s * (y1 - y0)) / 2;
    return {
      px: (x: number) => offX + (x - x0) * s,
      py: (y: number) => height - (offY + (y - y0) * s),
      s,
    };
  });
  const centres = $derived.by(() => {
    const q = layer.quads;
    const c = new Float32Array(layer.n * 2);
    for (let i = 0; i < layer.n; i++) {
      c[2 * i] = (q[8 * i] + q[8 * i + 2] + q[8 * i + 4] + q[8 * i + 6]) / 4;
      c[2 * i + 1] = (q[8 * i + 1] + q[8 * i + 3] + q[8 * i + 5] + q[8 * i + 7]) / 4;
    }
    return c;
  });

  $effect(() => {
    if (!canvas || width <= 0) return;
    const ctx = setupCanvas(canvas, width, height);
    const t = chartTheme();
    ctx.clearRect(0, 0, width, height);
    const { px, py } = fit;
    const q = layer.quads, v = layer.values;
    const [lo, hi] = domain;
    const span = hi - lo || 1;
    for (let i = 0; i < layer.n; i++) {
      const val = v[i];
      if (!Number.isFinite(val)) continue;
      if (discrete) ctx.fillStyle = codeFill(Math.round(val));
      else {
        const k = 4 * Math.max(0, Math.min(255, Math.round(((val - lo) / span) * 255)));
        ctx.fillStyle = `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`;
      }
      ctx.beginPath();
      ctx.moveTo(px(q[8 * i]), py(q[8 * i + 1]));
      for (let c = 1; c < 4; c++) ctx.lineTo(px(q[8 * i + 2 * c]), py(q[8 * i + 2 * c + 1]));
      ctx.closePath();
      ctx.fill();
      // hairline in the fill colour closes sub-pixel seams between quads
      ctx.strokeStyle = ctx.fillStyle;
      ctx.lineWidth = 0.6;
      ctx.stroke();
    }
    // wells
    const [ox, oy] = grid.origin;
    ctx.font = `11px ${t.fontFamily}`;
    ctx.textBaseline = 'middle';
    const hl = ui.highlightedWell;
    // labels: the highlighted well first, then others only where they do not collide
    const placed: [number, number, number, number][] = [];
    const order = [...wells].sort((a, b) => (a.name === hl ? -1 : b.name === hl ? 1 : 0));
    // markers: highlighted well last (on top)
    for (const w of [...order].reverse()) {
      const on = w.name === hl;
      ctx.beginPath();
      ctx.arc(px(w.x - ox), py(w.y - oy), on ? 5 : 4, 0, Math.PI * 2);
      ctx.fillStyle = on ? t.highlight : t.surface;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = on ? t.surface : t.ink;
      ctx.stroke();
    }
    for (const w of order) {
      const x = px(w.x - ox), y = py(w.y - oy);
      const on = w.name === hl;
      const label = w.name;
      const tw = ctx.measureText(label).width;
      const box: [number, number, number, number] = [x + 6, y - 7, x + 10 + tw, y + 7];
      const free = !placed.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1]);
      if (on || free) {
        placed.push(box);
        ctx.lineWidth = 3;
        ctx.strokeStyle = t.surface;
        ctx.strokeText(label, x + 8, y);
        ctx.fillStyle = on ? t.ink : t.ink2;
        ctx.fillText(label, x + 8, y);
      }
    }
  });

  function move(e: PointerEvent) {
    const box = canvas!.getBoundingClientRect();
    const mx = e.clientX - box.left, my = e.clientY - box.top;
    const { px, py, s } = fit;
    let best = -1;
    let bd = Math.max(12, s * 80) ** 2;
    for (let i = 0; i < layer.n; i++) {
      const dx = px(centres[2 * i]) - mx, dy = py(centres[2 * i + 1]) - my;
      const d = dx * dx + dy * dy;
      if (d < bd) {
        bd = d;
        best = i;
      }
    }
    hover = best >= 0 ? { q: best, px: mx, py: my } : null;
  }
  const tipValue = $derived.by(() => {
    if (!hover) return '';
    const v = layer.values[hover.q];
    if (discrete) return layer.codes.find((c) => c.code === Math.round(v))?.name ?? String(v);
    return fmt.num(v);
  });
  const legendItems = $derived(
    discrete
      ? layer.codes
          .filter((c) => prop.codes.some((pc) => pc.code === c.code))
          .map((c) => ({ label: c.name, color: codeFill(c.code) }))
      : [],
  );
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  <canvas bind:this={canvas} onpointermove={move} aria-label="Map of {layer.property} for K {layer.kRange[0]}–{layer.kRange[1]}"></canvas>
  <Tooltip
    open={!!hover}
    x={hover?.px}
    y={hover?.py}
    title={hover ? `I ${layer.ij[2 * hover.q]}, J ${layer.ij[2 * hover.q + 1]}` : ''}
    rows={hover ? [{ label: layer.property ?? '', value: tipValue }] : []}
  />
</div>
<div class="foot">
  {#if discrete}
    <Legend items={legendItems} />
  {:else}
    <Colorbar domain={domain} interpolator={interp} label={layer.property ?? ''} length={160} />
  {/if}
</div>

<style>
  .wrap {
    position: relative;
  }
  canvas {
    display: block;
    cursor: crosshair;
  }
  .foot {
    margin-top: 8px;
  }
</style>
