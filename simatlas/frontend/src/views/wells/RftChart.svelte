<!--
  Pressure against depth along one well: measured RFT points (with error bars) at the chosen survey,
  each run's simulated pressure there (the run's own RFT output, or the grid at the report step), the
  initial profile (dashed) and the zones the well crosses. Without a survey: the grid at the time bar.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import { app } from '$lib/state/app.svelte';
  import type { WellProfile } from '$lib/api/types';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme, runColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  let { profile, survey, height = 340 }: { profile: WellProfile; survey: number | null; height?: number } = $props();

  type Pt = { d: number; p: number };
  type Line = { id: string; label: string; color: string; pts: Pt[]; dash?: number[]; markers: boolean };
  const M = { l: 46, r: 10, t: 8, b: 26 };
  let W = $state(320);
  let canvas = $state<HTMLCanvasElement>();
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);
  const depthUnit = $derived(profile.unit === 'psia' ? 'ft' : 'm');
  const runIndex = (id: string) => Math.max(0, app.summary?.runs.findIndex((r) => r.id === id) ?? 0);
  const runName = (id: string) => app.summary?.runs.find((r) => r.id === id)?.name ?? id;

  const obsIdx = $derived.by(() => {
    const o = profile.observed;
    if (!o || survey == null) return [] as number[];
    const out: number[] = [];
    for (let i = 0; i < o.t.length; i++) if (o.t[i] === survey) out.push(i);
    return out.sort((a, b) => o.depth[a] - o.depth[b]);
  });

  const lines = $derived.by(() => {
    const out: Line[] = [];
    const a = profile.runs[0];
    if (a?.initial) {
      const pts = Array.from(a.depth, (d, i) => ({ d, p: a.initial![i] })).sort((x, y) => x.d - y.d);
      out.push({ id: 'initial', label: 'initial', color: chartTheme().ink3, pts, dash: [4, 3], markers: false });
    }
    profile.runs.forEach((r, n) => {
      const color = runColor(runIndex(r.id));
      let pts: Pt[] = [];
      if (survey != null && r.rft) {
        for (let i = 0; i < r.rft.t.length; i++) if (r.rft.t[i] === survey) pts.push({ d: r.rft.depth[i], p: r.rft.pressure[i] });
      }
      if (!pts.length && survey != null && r.atObs && profile.observed)
        pts = obsIdx.map((i) => ({ d: profile.observed!.depth[i], p: r.atObs![i] }));
      if (!pts.length && r.pressure) pts = Array.from(r.depth, (d, i) => ({ d, p: r.pressure![i] }));
      pts = pts.filter((x) => Number.isFinite(x.p)).sort((x, y) => x.d - y.d);
      out.push({ id: r.id, label: runName(r.id), color, pts, dash: n ? [6, 3] : undefined, markers: true });
    });
    return out;
  });

  const scales = $derived.by(() => {
    let d0 = Infinity, d1 = -Infinity, p0 = Infinity, p1 = -Infinity;
    const take = (d: number, p: number, e = 0) => {
      if (!Number.isFinite(d) || !Number.isFinite(p)) return;
      d0 = Math.min(d0, d); d1 = Math.max(d1, d);
      p0 = Math.min(p0, p - e); p1 = Math.max(p1, p + e);
    };
    for (const l of lines) for (const q of l.pts) take(q.d, q.p);
    const o = profile.observed;
    if (o) for (const i of obsIdx) take(o.depth[i], o.pressure[i], o.error[i]);
    for (const z of profile.zones) { d0 = Math.min(d0, z.top); d1 = Math.max(d1, z.base); }
    if (!Number.isFinite(d0)) return null;
    if (d1 - d0 < 10) { const c = (d0 + d1) / 2; d0 = c - 5; d1 = c + 5; }
    if (p1 - p0 < 2) { const c = (p0 + p1) / 2; p0 = c - 1; p1 = c + 1; }
    const pd = (p1 - p0) * 0.06;
    const dd = (d1 - d0) * 0.03;
    return {
      x: scaleLinear().domain([p0 - pd, p1 + pd]).range([M.l, W - M.r]).nice(),
      y: scaleLinear().domain([d0 - dd, d1 + dd]).range([M.t, height - M.b]),
    };
  });

  $effect(() => {
    const c = canvas;
    const sc = scales;
    if (!c) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, W, height);
    if (!sc) return;
    const { x, y } = sc;
    const pw = W - M.l - M.r;
    // zones: bands with the name at the right edge
    profile.zones.forEach((z, i) => {
      const a = Math.max(M.t, y(z.top));
      const b = Math.min(height - M.b, y(z.base));
      if (b <= a) return;
      ctx.fillStyle = th.cat[z.index % 8];
      ctx.globalAlpha = 0.07 + (i % 2) * 0.03;
      ctx.fillRect(M.l, a, pw, b - a);
      ctx.globalAlpha = 0.8;
      ctx.fillRect(M.l - 4, a, 3, b - a);
      ctx.globalAlpha = 1;
      ctx.fillStyle = th.ink3;
      ctx.font = `10px ${th.fontFamily}`;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'top';
      if (b - a > 12) ctx.fillText(z.name, W - M.r - 3, a + 2);
    });
    // axes
    ctx.strokeStyle = th.grid;
    ctx.lineWidth = 1;
    ctx.font = `10px ${th.fontFamily}`;
    ctx.fillStyle = th.ink2;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const v of x.ticks(Math.max(3, Math.floor(pw / 60)))) {
      const px = Math.round(x(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(px, M.t); ctx.lineTo(px, height - M.b); ctx.stroke();
      ctx.fillText(fmt.num(v), px, height - M.b + 4);
    }
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (const v of y.ticks(6)) {
      const py = Math.round(y(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(M.l, py); ctx.lineTo(W - M.r, py); ctx.stroke();
      ctx.fillText(fmt.num(v), M.l - 7, py);
    }
    ctx.fillStyle = th.ink3;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'bottom';
    ctx.fillText(profile.unit, W - M.r - 22, height - 2);
    ctx.textAlign = 'right';
    ctx.fillText(depthUnit, M.l - 7, height - 2);
    // lines
    ctx.save();
    ctx.beginPath();
    ctx.rect(M.l, M.t, pw, height - M.t - M.b);
    ctx.clip();
    for (const l of lines) {
      if (!l.pts.length) continue;
      ctx.beginPath();
      l.pts.forEach((q, i) => (i ? ctx.lineTo(x(q.p), y(q.d)) : ctx.moveTo(x(q.p), y(q.d))));
      ctx.setLineDash(l.dash ?? []);
      ctx.strokeStyle = l.color;
      ctx.lineWidth = l.id === 'initial' ? 1.2 : 1.8;
      ctx.stroke();
      ctx.setLineDash([]);
      if (l.markers && l.pts.length < 80)
        for (const q of l.pts) {
          ctx.beginPath();
          ctx.arc(x(q.p), y(q.d), 2.4, 0, Math.PI * 2);
          ctx.fillStyle = l.color;
          ctx.fill();
        }
    }
    // measured points with error bars
    const o = profile.observed;
    if (o)
      for (const i of obsIdx) {
        const px = x(o.pressure[i]);
        const py = y(o.depth[i]);
        const e = o.error[i];
        if (e > 0) {
          ctx.strokeStyle = th.ink2;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(x(o.pressure[i] - e), py); ctx.lineTo(x(o.pressure[i] + e), py);
          ctx.moveTo(x(o.pressure[i] - e), py - 3); ctx.lineTo(x(o.pressure[i] - e), py + 3);
          ctx.moveTo(x(o.pressure[i] + e), py - 3); ctx.lineTo(x(o.pressure[i] + e), py + 3);
          ctx.stroke();
        }
        ctx.beginPath();
        ctx.arc(px, py, 3.6, 0, Math.PI * 2);
        ctx.fillStyle = th.surface;
        ctx.fill();
        ctx.strokeStyle = th.ink;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    ctx.restore();
  });

  function move(e: PointerEvent) {
    const sc = scales;
    if (!sc) return;
    const r = canvas!.getBoundingClientRect();
    const mx = e.clientX - r.left;
    const my = e.clientY - r.top;
    let best: { dist: number; d: number; p: number; label: string; obs?: number } | null = null;
    const o = profile.observed;
    if (o)
      for (const i of obsIdx) {
        const dist = Math.hypot(sc.x(o.pressure[i]) - mx, sc.y(o.depth[i]) - my);
        if (!best || dist < best.dist) best = { dist, d: o.depth[i], p: o.pressure[i], label: 'measured', obs: i };
      }
    for (const l of lines)
      for (const q of l.pts) {
        const dist = Math.hypot(sc.x(q.p) - mx, sc.y(q.d) - my);
        if (!best || dist < best.dist - 0.5) best = { dist, d: q.d, p: q.p, label: l.label };
      }
    if (!best || best.dist > 14) return void (tip = null);
    const rows: TipRow[] = [{ label: best.label, value: fmt.unit(best.p, profile.unit) }];
    if (best.obs !== undefined && o) {
      if (o.error[best.obs] > 0) rows.push({ label: 'error', value: `± ${fmt.num(o.error[best.obs])}` });
      for (const r of profile.runs) {
        const v = r.atObs?.[best.obs];
        if (v !== undefined && Number.isFinite(v)) rows.push({ label: `${runName(r.id)} − meas.`, value: fmt.unit(v - o.pressure[best.obs], profile.unit), color: runColor(runIndex(r.id)) });
      }
    }
    tip = { x: mx, y: my, title: `${fmt.num(best.d)} ${depthUnit}`, rows };
  }
</script>

<div class="rft" bind:clientWidth={W}>
  <canvas bind:this={canvas} onpointermove={move} onpointerleave={() => (tip = null)}></canvas>
  {#if tip}<Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />{/if}
</div>

<style>
  .rft { position: relative; }
  canvas { display: block; }
</style>
