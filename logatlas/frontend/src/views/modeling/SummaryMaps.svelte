<!--
  Small multiples of realisation-set summaries at one K layer (mean, std, P10, P90 - or the
  most probable facies and facies probabilities), each read with grid_layer and drawn as map
  quads. Mean / P10 / P90 share one colour scale so they compare; std has its own (orange).
-->
<script lang="ts">
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { GridCode, GridLayer } from '$lib/api/types.grid';
  import { chartTheme, propertyScale, sequential } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { drawQuads, fitMap } from './sliceDraw';

  interface Item {
    key: string;
    label: string;
    property: string;
    /** 'shared' = the common sequential scale; 'own' = own orange 0..max; 'prob' = 0..1; 'codes' */
    scale: 'shared' | 'own' | 'prob' | 'codes';
  }
  interface Props {
    items: Item[];
    k: number;
    unit?: string;
    /** curve the shared maps show: picks their colour map */
    property?: string | null;
    codeColor?: (codes: GridCode[], code: number) => string;
    height?: number;
  }
  let { items, k, unit = '', property = null, codeColor, height = 150 }: Props = $props();

  let layers = $state.raw<Record<string, GridLayer>>({});
  let error = $state.raw<ApiCallError | null>(null);
  let seq = 0;
  $effect(() => {
    const req = items.map((i) => i.property);
    const kk = k;
    const id = ++seq;
    Promise.all(req.map((p) => call<GridLayer>('grid_layer', { property: p, k: kk })))
      .then((ls) => {
        if (id !== seq) return;
        const out: Record<string, GridLayer> = {};
        ls.forEach((l, i) => (out[items[i].key] = l));
        layers = out;
        error = null;
      })
      .catch((e) => {
        if (id === seq) error = toApiError(e, 'grid_layer');
      });
  });

  const shared = $derived.by<[number, number]>(() => {
    let lo = Infinity;
    let hi = -Infinity;
    for (const it of items) {
      const l = layers[it.key];
      if (it.scale !== 'shared' || !l) continue;
      if (l.valueRange[0] !== null) lo = Math.min(lo, l.valueRange[0]);
      if (l.valueRange[1] !== null) hi = Math.max(hi, l.valueRange[1]);
    }
    return Number.isFinite(lo) && hi > lo ? [lo, hi] : [0, 1];
  });
  const ownMax = $derived(Math.max(1e-9, ...items.filter((i) => i.scale === 'own').map((i) => layers[i.key]?.valueRange[1] ?? 0)));

  let width = $state(0);
  const n = $derived(items.length);
  const cellW = $derived(n ? (width - 10 * (n - 1)) / n : 0);
  let canvases = $state<HTMLCanvasElement[]>([]);

  $effect(() => {
    void ui.theme;
    const t = chartTheme();
    const blue = propertyScale(property);
    const prob = sequential();
    const orange = sequential('orange');
    const NB = 48;
    const pal = (f: (x: number) => string) => Array.from({ length: NB }, (_, b) => f((b + 0.5) / NB));
    items.forEach((it, i) => {
      const cv = canvases[i];
      const l = layers[it.key];
      if (!cv || !l || cellW < 20) return;
      const ctx = setupCanvas(cv, cellW, height);
      ctx.fillStyle = t.surface2;
      ctx.fillRect(0, 0, cellW, height);
      if (!l.n) return;
      const q = l.quads;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let j = 0; j < q.length; j += 2) {
        x0 = Math.min(x0, q[j]); x1 = Math.max(x1, q[j]);
        y0 = Math.min(y0, q[j + 1]); y1 = Math.max(y1, q[j + 1]);
      }
      const v = fitMap([x0, y0, x1, y1], { x: 0, y: 0, w: cellW, h: height });
      const ci = new Uint8Array(l.n);
      let palette: string[];
      if (it.scale === 'codes') {
        palette = l.codes.map((c) => (codeColor ? codeColor(l.codes, c.code) : t.other));
        for (let j = 0; j < l.n; j++) {
          const idx = l.codes.findIndex((c) => c.code === l.values[j]);
          ci[j] = idx < 0 ? 255 : idx;
        }
      } else {
        const [a, b] = it.scale === 'shared' ? shared : it.scale === 'prob' ? [0, 1] : [0, ownMax];
        palette = pal(it.scale === 'own' ? orange : it.scale === 'prob' ? prob : blue);
        for (let j = 0; j < l.n; j++) {
          const x = l.values[j];
          ci[j] = Number.isFinite(x) ? Math.max(0, Math.min(NB - 1, Math.floor(((x - a) / (b - a || 1)) * NB))) : 255;
        }
      }
      drawQuads(ctx, v, q, ci, palette);
    });
  });
  const codeItems = $derived.by(() => {
    const it = items.find((i) => i.scale === 'codes');
    const l = it ? layers[it.key] : null;
    return l ? l.codes.map((c) => ({ label: c.name, color: codeColor ? codeColor(l.codes, c.code) : '' })) : [];
  });
</script>

<div class="sm" bind:clientWidth={width}>
  {#if error}<ErrorNotice compact {error} />{/if}
  <div class="row">
    {#each items as it, i (it.key)}
      <figure style:width="{cellW}px">
        <figcaption><span class="strong">{it.label}</span> <span class="muted">{it.property}</span></figcaption>
        <canvas bind:this={canvases[i]} aria-label="{it.label} at layer K {k}"></canvas>
      </figure>
    {/each}
  </div>
  <div class="bars">
    {#if items.some((i) => i.scale === 'shared')}
      <Colorbar domain={shared} interpolator={propertyScale(property)} label={items.filter((i) => i.scale === 'shared').map((i) => i.label).join(' / ')} {unit} length={150} />
    {/if}
    {#if items.some((i) => i.scale === 'own')}
      <Colorbar domain={[0, ownMax]} interpolator={sequential('orange')} label="Std" {unit} length={120} />
    {/if}
    {#if items.some((i) => i.scale === 'prob')}
      <Colorbar domain={[0, 1]} interpolator={sequential()} label="Probability" length={120} format={(v) => fmt.pct(v)} />
    {/if}
    {#if codeItems.length}<Legend items={codeItems} />{/if}
  </div>
</div>

<style>
  .sm {
    min-width: 0;
  }
  .row {
    display: flex;
    gap: 10px;
  }
  figure {
    margin: 0;
    min-width: 0;
  }
  figcaption {
    font-size: var(--fs-xs);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin-bottom: 2px;
  }
  canvas {
    display: block;
    border-radius: var(--radius-xs);
  }
  .strong {
    font-weight: 600;
  }
  .muted {
    color: var(--ink-2);
  }
  .bars {
    display: flex;
    gap: 20px;
    flex-wrap: wrap;
    margin-top: 4px;
  }
</style>
