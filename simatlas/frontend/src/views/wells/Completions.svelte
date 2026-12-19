<!-- Completion chart: layers (rows) against report steps (columns); open / shut connections. -->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import { chartTheme } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';

  let { well }: { well: string } = $props();
  const q = createQuery<{ status: Uint8Array; t: Float64Array; nz: number; cellsPerLayer: number[]; zones: { name: string; k0: number; k1: number }[] }>(
    () => ({ method: 'well_completions', params: { well, run: app.runA } }),
  );
  let canvas = $state<HTMLCanvasElement>();
  let W = $state(320);
  const H = $derived(Math.min(220, Math.max(90, (q.data?.nz ?? 10) * 5 + 30)));
  $effect(() => {
    const c = canvas;
    const d = q.data;
    if (!c || !d) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, W, H);
    const ns = d.t.length;
    const L = 28;
    const T = 16;
    const cw = (W - L - 4) / ns;
    const rh = (H - T - 4) / d.nz;
    ctx.font = `600 11px ${th.fontFamily}`;
    ctx.fillStyle = th.ink;
    ctx.textBaseline = 'top';
    ctx.fillText('Completions', L, 1);
    d.zones.forEach((z, i) => {
      ctx.fillStyle = th.cat[i % 8];
      ctx.globalAlpha = 0.5;
      ctx.fillRect(2, T + z.k0 * rh, 5, (z.k1 - z.k0 + 1) * rh);
      ctx.globalAlpha = 1;
    });
    ctx.font = `10px ${th.fontFamily}`;
    ctx.fillStyle = th.ink3;
    ctx.fillText('K1', 10, T);
    ctx.textBaseline = 'bottom';
    ctx.fillText(`K${d.nz}`, 10, H - 2);
    for (let s = 0; s < ns; s++)
      for (let k = 0; k < d.nz; k++) {
        const v = d.status[s * d.nz + k];
        if (!v) continue;
        ctx.fillStyle = v === 1 ? th.cat[5] : th.other;
        ctx.fillRect(L + s * cw, T + k * rh, Math.max(1, cw - 0.5), Math.max(1, rh - 0.5));
      }
    ctx.fillStyle = th.ink2;
    ctx.globalAlpha = 0.55;
    ctx.fillRect(Math.round(L + (app.step + 0.5) * cw), T, 1, H - T - 4);
    ctx.globalAlpha = 1;
  });
</script>

<div bind:clientWidth={W}><canvas bind:this={canvas}></canvas></div>
