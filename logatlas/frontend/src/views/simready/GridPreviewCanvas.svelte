<!--
  Grid preview on canvas: a K layer in map view (equal x / y scale, like the Map view's grid
  layers) or an I / J section as a depth section (distance along the slice vs TVDSS) with the
  contacts drawn as lines. Values coloured by the property's own colour map, with a colour bar.
-->
<script lang="ts">
  import type { SatGridPreview } from '$lib/api/types.saturation';
  import { chartTheme, colorLUT, propertyScale } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';

  interface Props {
    data: SatGridPreview;
    domain: [number, number];
    label: string;
    /** key of the property (sw, so, height ...): picks the colour map */
    property: string;
    unit: string;
    contacts: { kind: 'fwl' | 'owc' | 'goc'; depth: number; label: string }[];
    height?: number;
    stale?: boolean;
  }
  let { data, domain, label, property, unit, contacts, height = 420, stale = false }: Props = $props();

  let width = $state(0);
  let canvas = $state<HTMLCanvasElement>();
  let hover = $state<{ i: number; x: number; y: number } | null>(null);
  const M = $derived(data.kind === 'section' ? { l: 58, r: 96, t: 10, b: 34 } : { l: 8, r: 8, t: 8, b: 8 });
  const interp = $derived(propertyScale(property));
  const lut = $derived(colorLUT(interp));

  const geo = $derived.by(() => {
    const q = data.quads;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let i = 0; i < data.n * 4; i++) {
      const a = q[2 * i], b = q[2 * i + 1];
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
      if (a < x0) x0 = a; if (a > x1) x1 = a; if (b < y0) y0 = b; if (b > y1) y1 = b;
    }
    if (!Number.isFinite(x0)) { x0 = 0; x1 = 1; y0 = 0; y1 = 1; }
    const iw = Math.max(10, width - M.l - M.r), ih = Math.max(10, height - M.t - M.b);
    if (data.kind === 'layer') {
      const s = Math.min(iw / (x1 - x0 || 1), ih / (y1 - y0 || 1));
      const ox = M.l + (iw - s * (x1 - x0)) / 2, oy = M.t + (ih - s * (y1 - y0)) / 2;
      return { px: (x: number) => ox + (x - x0) * s, py: (y: number) => height - (oy + (y - y0) * s), x0, x1, y0, y1, iw, ih };
    }
    // section: depth down, stretched to fill
    const pad = (y1 - y0) * 0.04;
    y0 -= pad; y1 += pad;
    return {
      px: (x: number) => M.l + ((x - x0) / (x1 - x0 || 1)) * iw,
      py: (y: number) => M.t + ((y - y0) / (y1 - y0 || 1)) * ih,
      x0, x1, y0, y1, iw, ih,
    };
  });

  $effect(() => {
    if (!canvas || width <= 0) return;
    const ctx = setupCanvas(canvas, width, height);
    const t = chartTheme();
    const { px, py } = geo;
    const q = data.quads, v = data.values;
    const [lo, hi] = domain;
    const span = hi - lo || 1;
    for (let i = 0; i < data.n; i++) {
      const val = v[i];
      if (Number.isFinite(val)) {
        const k = 4 * Math.max(0, Math.min(255, Math.round(((val - lo) / span) * 255)));
        ctx.fillStyle = `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`;
      } else ctx.fillStyle = t.surface2;
      ctx.beginPath();
      ctx.moveTo(px(q[8 * i]), py(q[8 * i + 1]));
      for (let c = 1; c < 4; c++) ctx.lineTo(px(q[8 * i + 2 * c]), py(q[8 * i + 2 * c + 1]));
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = ctx.fillStyle;
      ctx.lineWidth = 0.6;
      ctx.stroke();
    }
    if (data.kind === 'section') {
      ctx.font = `11px ${t.fontFamily}`;
      ctx.fillStyle = t.ink2;
      ctx.strokeStyle = t.axis;
      ctx.lineWidth = 1;
      ctx.strokeRect(M.l + 0.5, M.t + 0.5, geo.iw, geo.ih);
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      const step = niceStep((geo.y1 - geo.y0) / 6);
      for (let d = Math.ceil(geo.y0 / step) * step; d <= geo.y1; d += step) ctx.fillText(fmt.int(d), M.l - 6, py(d));
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      const xs = niceStep((geo.x1 - geo.x0) / 6);
      for (let d = Math.ceil(geo.x0 / xs) * xs; d <= geo.x1; d += xs) ctx.fillText(fmt.int(d), px(d), M.t + geo.ih + 6);
      ctx.fillText(`Distance along ${data.axis} ${data.index} (m) · TVDSS (m) on the left, vertically exaggerated`, M.l + geo.iw / 2, M.t + geo.ih + 20);
      for (const c of contacts) {
        const y = py(c.depth);
        if (y < M.t || y > M.t + geo.ih) continue;
        ctx.strokeStyle = c.kind === 'fwl' ? t.ink : c.kind === 'owc' ? t.fluid.water : t.fluid.gas;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(M.l, Math.round(y) + 0.5);
        ctx.lineTo(M.l + geo.iw, Math.round(y) + 0.5);
        ctx.stroke();
        ctx.fillStyle = t.ink;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(c.label, M.l + geo.iw + 6, y);
      }
    }
  });

  function niceStep(raw: number) {
    const p = 10 ** Math.floor(Math.log10(raw || 1));
    const m = raw / p;
    return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
  }

  function move(e: PointerEvent) {
    const box = canvas!.getBoundingClientRect();
    const mx = e.clientX - box.left, my = e.clientY - box.top;
    const { px, py } = geo;
    const q = data.quads;
    // point in quad (convex) test, nearest centre as fallback
    let best = -1;
    let bd = 20 * 20;
    for (let i = 0; i < data.n; i++) {
      const cx = (px(q[8 * i]) + px(q[8 * i + 2]) + px(q[8 * i + 4]) + px(q[8 * i + 6])) / 4;
      const cy = (py(q[8 * i + 1]) + py(q[8 * i + 3]) + py(q[8 * i + 5]) + py(q[8 * i + 7])) / 4;
      const d = (cx - mx) ** 2 + (cy - my) ** 2;
      if (d < bd) { bd = d; best = i; }
    }
    hover = best >= 0 ? { i: best, x: mx, y: my } : null;
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const i = hover.i;
    const v = data.values[i];
    const val = Number.isFinite(v) ? `${unit === 'v/v' ? v.toFixed(3) : fmt.num(v)} ${unit}` : 'undefined';
    if (data.kind === 'layer') return { title: `I ${data.ij[2 * i]}, J ${data.ij[2 * i + 1]}, K ${data.k}`, rows: [{ label, value: val }] };
    return {
      title: `${data.axis === 'I' ? `I ${data.index}, J ${data.along[i]}` : `I ${data.along[i]}, J ${data.index}`}, K ${data.k[i]}`,
      rows: [{ label, value: val }],
    };
  });
</script>

<div class="wrap" class:stale bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  <canvas bind:this={canvas} onpointermove={move} aria-label="{label} preview"></canvas>
  <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
</div>
<div class="foot">
  <Colorbar {domain} interpolator={interp} label={label} {unit} length={200} />
</div>

<style>
  .wrap {
    position: relative;
    transition: opacity 0.15s;
  }
  .wrap.stale {
    opacity: 0.6;
  }
  canvas {
    display: block;
    cursor: crosshair;
  }
  .foot {
    margin-top: 6px;
  }
</style>
