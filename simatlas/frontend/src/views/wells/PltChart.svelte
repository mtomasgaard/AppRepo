<!--
  Production / injection log of one well: flow per connection (along hole, top first) at the time-bar
  step - oil and water stacked, or gas - with run B's total as a tick, then each zone's share of the
  well's flow over time (click to move the time bar).
-->
<script lang="ts">
  import { scaleLinear, scaleUtc } from 'd3-scale';
  import { app } from '$lib/state/app.svelte';
  import type { WellProfile, ZoneFlow } from '$lib/api/types';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { pickStep } from '$lib/state/time';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  let { profile, flow, phase }: { profile: WellProfile; flow: ZoneFlow | undefined; phase: 'liquid' | 'gas' } = $props();

  let W = $state(320);
  let box = $state<HTMLDivElement>();
  let barCanvas = $state<HTMLCanvasElement>();
  let shareCanvas = $state<HTMLCanvasElement>();
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[]; which: 'bar' | 'share' } | null>(null);
  const field = $derived(profile.unit === 'psia');
  const rateUnit = $derived(phase === 'gas' ? (field ? 'mscf/d' : 'sm3/d') : field ? 'stb/d' : 'sm3/d');
  const A = $derived(profile.runs[0]);
  const B = $derived(profile.runs[1]);
  const n = $derived(A?.plt ? A.depth.length : 0);
  const inj = $derived.by(() => {
    if (!A?.plt) return false;
    let w = 0;
    for (const v of A.plt.wrat) w += v;
    return w < 0;
  });
  const M = { l: 40, r: 10, t: 6, b: 22 };
  const barH = $derived(Math.min(300, Math.max(110, n * 12 + M.t + M.b)));
  const rowH = $derived(n ? (barH - M.t - M.b) / n : 0);

  function parts(r: typeof A, i: number): { v: number; color: string; label: string }[] {
    const th = chartTheme();
    const p = r?.plt;
    if (!p) return [];
    if (phase === 'gas') return [{ v: Math.max(0, p.grat[i]), color: th.fluid.gas, label: 'gas' }];
    if (inj) return [{ v: Math.max(0, -p.wrat[i]), color: th.fluid.inj, label: 'water injected' }];
    return [
      { v: Math.max(0, p.orat[i]), color: th.fluid.oil, label: 'oil' },
      { v: Math.max(0, p.wrat[i]), color: th.fluid.water, label: 'water' },
    ];
  }
  const total = (r: typeof A, i: number) => parts(r, i).reduce((a, b) => a + b.v, 0);
  const xs = $derived.by(() => {
    let mx = 0;
    for (let i = 0; i < n; i++) mx = Math.max(mx, total(A, i), B?.plt && B.depth.length === n ? total(B, i) : 0);
    return scaleLinear().domain([0, mx > 0 ? mx : 1]).range([M.l, W - M.r]).nice();
  });

  $effect(() => {
    const c = barCanvas;
    if (!c || !A?.plt) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, W, barH);
    const x = xs;
    ctx.font = `10px ${th.fontFamily}`;
    ctx.strokeStyle = th.grid;
    ctx.fillStyle = th.ink2;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const v of x.ticks(Math.max(2, Math.floor((W - M.l - M.r) / 70)))) {
      const px = Math.round(x(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(px, M.t); ctx.lineTo(px, barH - M.b); ctx.stroke();
      ctx.fillText(fmt.compact(v), px, barH - M.b + 4);
    }
    ctx.fillStyle = th.ink3;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    ctx.fillText(rateUnit, W - M.r, barH - 1);
    const labelEvery = Math.max(1, Math.ceil(11 / Math.max(rowH, 1)));
    const bh = Math.max(1, rowH - (rowH > 5 ? 1.5 : 0.5));
    for (let i = 0; i < n; i++) {
      const y = M.t + i * rowH;
      const z = A.zone[i];
      if (z >= 0) {
        ctx.fillStyle = th.cat[z % 8];
        ctx.globalAlpha = 0.85;
        ctx.fillRect(M.l - 6, y, 4, bh);
        ctx.globalAlpha = 1;
      }
      if (i % labelEvery === 0) {
        ctx.fillStyle = th.ink3;
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(`K${A.k[i] + 1}`, M.l - 9, y + rowH / 2);
      }
      const shut = A.open && !A.open[i];
      let x0 = x(0);
      for (const p of parts(A, i)) {
        const w = x(p.v) - x(0);
        ctx.fillStyle = p.color;
        ctx.globalAlpha = shut ? 0.3 : 0.9;
        ctx.fillRect(x0, y, w, bh);
        x0 += w;
      }
      ctx.globalAlpha = 1;
      if (B?.plt && B.depth.length === n) {
        const bx = Math.round(x(total(B, i))) + 0.5;
        ctx.strokeStyle = th.ink;
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(bx, y - 1); ctx.lineTo(bx, y + bh + 1); ctx.stroke();
      }
    }
  });

  // ---- share by zone over time ----
  const SH = 120;
  const share = $derived.by(() => {
    const f = flow;
    if (!f?.available || !f.orat || !f.wrat || !f.grat) return null;
    const ns = f.t.length;
    const ng = f.names.length;
    const v = new Float64Array(ns * ng);
    for (let s = 0; s < ns; s++)
      for (let g = 0; g < ng; g++) {
        const i = s * ng + g;
        v[i] = phase === 'gas' ? Math.max(0, f.grat[i]) : inj ? Math.max(0, -f.wrat[i]) : Math.max(0, f.orat[i]) + Math.max(0, f.wrat[i]);
      }
    const used = Array.from({ length: ng }, (_, g) => {
      for (let s = 0; s < ns; s++) if (v[s * ng + g] > 0) return true;
      return false;
    });
    return { ns, ng, v, used, t: f.t, names: f.names };
  });
  const sx = $derived(share ? scaleUtc().domain([share.t[0], share.t[share.ns - 1]]).range([M.l, W - M.r]) : null);

  $effect(() => {
    const c = shareCanvas;
    const d = share;
    const x = sx;
    if (!c || !d || !x) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, W, SH);
    const y = (f: number) => 4 + (1 - f) * (SH - 4 - 18);
    const sums = new Float64Array(d.ns);
    for (let s = 0; s < d.ns; s++) for (let g = 0; g < d.ng; g++) sums[s] += d.v[s * d.ng + g];
    // stacked shares over each stretch of steps where the well flows (no ramps across shut periods)
    const spans: [number, number][] = [];
    for (let s = 0; s < d.ns; s++) {
      if (!(sums[s] > 0)) continue;
      const last = spans[spans.length - 1];
      if (last && last[1] === s - 1) last[1] = s;
      else spans.push([s, s]);
    }
    for (const [a, b] of spans) {
      const acc = new Float64Array(d.ns);
      const xa = (s: number) => (a === b ? x(d.t[s]) + (s === a ? -2 : 2) : x(d.t[s]));
      for (let g = 0; g < d.ng; g++) {
        if (!d.used[g]) continue;
        ctx.beginPath();
        for (let s = a; s <= b; s++) {
          const f = acc[s] / sums[s];
          s > a ? ctx.lineTo(xa(s), y(f)) : ctx.moveTo(xa(s), y(f));
        }
        if (a === b) ctx.lineTo(xa(a) + 4, y(acc[a] / sums[a]));
        for (let s = b; s >= a; s--) acc[s] += d.v[s * d.ng + g];
        if (a === b) ctx.lineTo(xa(a) + 4, y(acc[a] / sums[a]));
        for (let s = b; s >= a; s--) ctx.lineTo(xa(s), y(acc[s] / sums[s]));
        ctx.closePath();
        ctx.fillStyle = th.cat[g % 8];
        ctx.globalAlpha = 0.75;
        ctx.fill();
        ctx.globalAlpha = 1;
      }
    }
    ctx.font = `10px ${th.fontFamily}`;
    ctx.fillStyle = th.ink2;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const v of x.ticks(Math.max(2, Math.floor((W - M.l - M.r) / 80)))) ctx.fillText(String(v.getUTCFullYear()), x(v), SH - 14);
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    ctx.fillText('100%', M.l - 4, y(1) + 4);
    ctx.fillText('0', M.l - 4, y(0));
    if (app.dateMs != null) {
      const cx = x(app.dateMs);
      ctx.fillStyle = th.ink2;
      ctx.globalAlpha = 0.55;
      ctx.fillRect(Math.round(cx), 4, 1, SH - 22);
      ctx.globalAlpha = 1;
    }
  });

  function barMove(e: PointerEvent) {
    if (!A?.plt) return;
    const r = barCanvas!.getBoundingClientRect();
    const i = Math.floor((e.clientY - r.top - M.t) / rowH);
    if (i < 0 || i >= n) return void (tip = null);
    const p = A.plt;
    const rows: TipRow[] = [
      { label: 'oil', value: fmt.num(p.orat[i]), color: chartTheme().fluid.oil },
      { label: 'water', value: fmt.num(p.wrat[i]), color: chartTheme().fluid.water },
      { label: 'gas', value: fmt.num(p.grat[i]), color: chartTheme().fluid.gas },
    ];
    const z = A.zone[i];
    if (A.open && !A.open[i]) rows.push({ label: 'status', value: 'shut' });
    tip = { x: e.clientX - r.left, y: e.clientY - r.top, title: `K${A.k[i] + 1}${z >= 0 ? ' · ' + profile.zoneNames[z] : ''}`, rows, which: 'bar' };
  }
  function shareMove(e: PointerEvent) {
    const d = share;
    const x = sx;
    if (!d || !x) return;
    const r = shareCanvas!.getBoundingClientRect();
    const ms = x.invert(e.clientX - r.left).getTime();
    let s = 0;
    for (let k = 0; k < d.ns; k++) if (d.t[k] <= ms) s = k;
    let sum = 0;
    for (let g = 0; g < d.ng; g++) sum += d.v[s * d.ng + g];
    const rows: TipRow[] = [];
    for (let g = 0; g < d.ng; g++)
      if (d.used[g]) rows.push({ label: d.names[g], value: sum > 0 ? fmt.pct(d.v[s * d.ng + g] / sum) : '–', color: chartTheme().cat[g % 8], key: 'rect' });
    const b = box!.getBoundingClientRect();
    tip = { x: e.clientX - b.left, y: e.clientY - b.top, title: new Date(d.t[s]).toISOString().slice(0, 10), rows, which: 'share' };
  }
</script>

<div class="plt" bind:this={box} bind:clientWidth={W}>
  {#if A?.plt}
    <canvas bind:this={barCanvas} onpointermove={barMove} onpointerleave={() => (tip = null)}></canvas>
  {/if}
  {#if share}
    <div class="sub">Share by {profile.zoneNames.length ? 'zone' : 'layer'}</div>
    <canvas bind:this={shareCanvas} onpointermove={shareMove} onpointerleave={() => (tip = null)}
      onpointerdown={(e) => { const r = shareCanvas!.getBoundingClientRect(); if (sx) pickStep(sx.invert(e.clientX - r.left).getTime()); }}></canvas>
  {/if}
  {#if tip}<Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />{/if}
</div>

<style>
  .plt { position: relative; }
  canvas { display: block; }
  .sub { font-size: 11px; font-weight: 600; color: var(--ink); margin: 8px 0 2px; }
</style>
