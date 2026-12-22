<!--
  Global time bar: play / step, a strip with the report steps over a field sparkline (oil rate and
  average pressure of run A), the date. Space = play/pause, arrow keys = step, Shift-click on the
  strip sets the reference step (compare "vs step").
-->
<script lang="ts">
  import { onDestroy } from 'svelte';
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SeriesResponse } from '$lib/api/types';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { setupCanvas } from '$lib/charts/canvas';
  import IconButton from './IconButton.svelte';

  let strip = $state<HTMLCanvasElement>();
  let width = $state(600);
  const H = 34;
  let hover = $state<number | null>(null);
  let hovW = $state(90);
  let dragging = false;

  const run = $derived(app.run);
  const q = createQuery<SeriesResponse>(() =>
    run ? { method: 'series', params: { vectors: ['FOPR', 'FPR'], runs: [run.id], history: false, maxPoints: 400 } } : null,
  );

  const reportMs = $derived(run ? run.dates.map((d) => Date.parse(d + 'T00:00:00Z')) : []);
  const t0 = $derived(reportMs.length ? reportMs[0] : 0);
  const t1 = $derived(reportMs.length ? reportMs[reportMs.length - 1] : 1);
  const PAD = 8;
  const xOf = (ms: number) => PAD + ((ms - t0) / Math.max(1, t1 - t0)) * (width - 2 * PAD);

  function nearestStep(x: number): number {
    let best = 0;
    let bd = Infinity;
    reportMs.forEach((ms, i) => {
      const d = Math.abs(xOf(ms) - x);
      if (d < bd) {
        bd = d;
        best = i;
      }
    });
    return best;
  }

  $effect(() => {
    const c = strip;
    if (!c || !run) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, width, H);
    const data = q.data?.runs[run.id];
    const drawSeries = (name: string, color: string, fill: boolean) => {
      const s = data?.vectors[name];
      if (!s || !s.t) return;
      const t = s.t;
      const v = s.v;
      let lo = Infinity;
      let hi = -Infinity;
      for (let i = 0; i < v.length; i++) if (Number.isFinite(v[i])) (lo = Math.min(lo, v[i])), (hi = Math.max(hi, v[i]));
      if (!(hi > lo)) return;
      if (fill) lo = Math.min(lo, 0);
      ctx.beginPath();
      for (let i = 0; i < v.length; i++) {
        const x = xOf(t[i]);
        const y = H - 3 - ((v[i] - lo) / (hi - lo)) * (H - 8);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      if (fill) {
        ctx.lineTo(xOf(t[t.length - 1]), H - 3);
        ctx.lineTo(xOf(t[0]), H - 3);
        ctx.closePath();
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.22;
        ctx.fill();
        ctx.globalAlpha = 1;
      } else {
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.2;
        ctx.globalAlpha = 0.8;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    };
    drawSeries('FOPR', th.cat[5], true);
    drawSeries('FPR', th.cat[1], false);
    // report steps
    ctx.fillStyle = th.ink3;
    for (const ms of reportMs) ctx.fillRect(Math.round(xOf(ms)), H - 3, 1, 3);
    if (app.compare === 'step') {
      const xr = xOf(reportMs[app.refStep] ?? t0);
      ctx.fillStyle = th.ink2;
      ctx.fillRect(xr - 1, 0, 2, H);
    }
    if (hover !== null && reportMs[hover] !== undefined) {
      ctx.fillStyle = th.ink3;
      ctx.fillRect(Math.round(xOf(reportMs[hover])), 0, 1, H);
    }
    const x = xOf(reportMs[app.step] ?? t0);
    ctx.fillStyle = th.accent;
    ctx.fillRect(x - 1.5, 0, 3, H);
  });

  function onDown(e: PointerEvent) {
    if (!reportMs.length) return;
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const s = nearestStep(e.clientX - r.left);
    if (e.shiftKey) {
      app.refStep = s;
      if (app.compare !== 'step') app.compare = 'step';
      return;
    }
    app.playing = false;
    app.step = s;
    dragging = true;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }
  function onMove(e: PointerEvent) {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const s = nearestStep(e.clientX - r.left);
    hover = s;
    if (dragging) app.step = s;
  }

  /** field rate and pressure under the pointer: what the two shapes of the strip are */
  const hoverVals = $derived.by(() => {
    const d = run ? q.data?.runs[run.id] : undefined;
    if (hover === null || !d) return '';
    const ms = reportMs[hover];
    const at = (name: string) => {
      const x = d.vectors[name];
      if (!x?.t?.length) return null;
      let best = 0;
      for (let i = 1; i < x.t.length; i++) if (Math.abs(x.t[i] - ms) < Math.abs(x.t[best] - ms)) best = i;
      return `${fmt.compact(x.v[best])} ${q.data?.units[name] ?? ''}`.trim();
    };
    const o = at('FOPR');
    const p = at('FPR');
    return [o && `oil rate ${o}`, p && `pressure ${p}`].filter(Boolean).join(' · ');
  });

  let timer: ReturnType<typeof setTimeout> | null = null;
  $effect(() => {
    if (!app.playing) return;
    const tick = () => {
      if (app.step >= app.nsteps - 1) {
        app.playing = false;
        return;
      }
      app.stepBy(1);
      timer = setTimeout(tick, 1000 / app.speed);
    };
    if (app.step >= app.nsteps - 1) app.step = 0;
    timer = setTimeout(tick, 1000 / app.speed);
    return () => {
      if (timer) clearTimeout(timer);
    };
  });
  onDestroy(() => timer && clearTimeout(timer));

  function key(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
    if (e.key === ' ') {
      e.preventDefault();
      app.playing = !app.playing;
    } else if (e.key === 'ArrowRight') {
      app.playing = false;
      app.stepBy(e.shiftKey ? 5 : 1);
    } else if (e.key === 'ArrowLeft') {
      app.playing = false;
      app.stepBy(e.shiftKey ? -5 : -1);
    }
  }
  const fmtDate = (d: string | null | undefined) => (d ? d : '–');
</script>

<svelte:window onkeydown={key} />

<div class="tb">
  <div class="btns">
    <IconButton icon="stepBack" label="Previous step (←)" size="sm" onclick={() => ((app.playing = false), app.stepBy(-1))} />
    <IconButton icon={app.playing ? 'pause' : 'play'} label={app.playing ? 'Pause (space)' : 'Play (space)'} pressed={app.playing}
      onclick={() => (app.playing = !app.playing)} />
    <IconButton icon="stepFwd" label="Next step (→)" size="sm" onclick={() => ((app.playing = false), app.stepBy(1))} />
  </div>
  <div class="strip" bind:clientWidth={width} role="slider" tabindex="-1" aria-label="Report step"
    aria-valuemin={0} aria-valuemax={app.nsteps - 1} aria-valuenow={app.step}
    onpointerdown={onDown} onpointermove={onMove} onpointerup={() => (dragging = false)} onpointerleave={() => (hover = null)}>
    <canvas bind:this={strip}></canvas>
    {#if hover !== null && run}
      <span class="hov" bind:clientWidth={hovW} style:left="{Math.min(width - hovW, Math.max(0, xOf(reportMs[hover]) - hovW / 2))}px">{run.dates[hover]}{#if hoverVals}{` · ${hoverVals}`}{/if}</span>
    {/if}
  </div>
  <div class="date">
    <strong>{fmtDate(app.date)}</strong>
    <span>{app.step + 1}/{app.nsteps}{#if app.compare === 'step'}{` · ref ${run?.dates[app.refStep] ?? ''}`}{/if}</span>
  </div>
  <select class="speed" aria-label="Playback speed" bind:value={app.speed}>
    <option value={1}>1×</option>
    <option value={3}>3×</option>
    <option value={6}>6×</option>
    <option value={12}>12×</option>
  </select>
</div>

<style>
  .tb {
    display: flex;
    align-items: center;
    gap: 10px;
    height: 48px;
    padding: 0 12px;
    border-top: 1px solid var(--border);
    background: var(--surface);
  }
  .btns { display: flex; align-items: center; gap: 2px; }
  .strip { position: relative; flex: 1; height: 34px; cursor: pointer; touch-action: none; }
  .strip canvas { display: block; }
  .hov {
    position: absolute;
    top: -20px;
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    color: var(--ink);
    pointer-events: none;
    z-index: 6;
    white-space: nowrap;
  }
  .date { display: flex; flex-direction: column; align-items: flex-end; min-width: 108px; line-height: 1.15; }
  .date strong { font-size: 14px; font-variant-numeric: tabular-nums; }
  .date span { font-size: 11px; color: var(--ink-2); white-space: nowrap; }
  .speed {
    font: inherit;
    font-size: 12px;
    background: var(--surface-2);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 2px 4px;
  }
</style>
