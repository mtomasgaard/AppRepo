<!--
  Fast canvas time-series chart. Series: {t (epoch ms), v, color, width?, dash?, dots?, label};
  a series with ``band`` is a filled band between ``band`` (low) and ``v`` (high), drawn under lines;
  ``noTip`` keeps a series out of the hover read-out (ensemble members).
  ``refs`` draws labelled reference lines (a zero line, a limit) and keeps them in the y range.
  A vertical cursor marks the current report date; clicking picks a time (onpick). Hover reads out
  every series at the nearest time. Shared x domain across stacked charts via `xDomain`.
-->
<script lang="ts" module>
  export interface Series {
    t: ArrayLike<number>;
    v: ArrayLike<number>;
    color: string;
    label: string;
    width?: number;
    dash?: number[];
    dots?: boolean;
    alpha?: number;
    band?: ArrayLike<number>;
    noTip?: boolean;
  }
</script>

<script lang="ts">
  import { scaleLinear, scaleUtc, scaleLog } from 'd3-scale';
  import { setupCanvas } from './canvas';
  import { chartTheme } from './colors';
  import { fmt } from './fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  interface Props {
    series: Series[];
    height?: number;
    title?: string;
    unit?: string;
    cursorMs?: number | null;
    xDomain?: [number, number] | null;
    yMin?: number | null;
    log?: boolean;
    compact?: boolean;
    refs?: { v: number; label?: string }[];
    onpick?: (ms: number) => void;
    onzoom?: (d: [number, number] | null) => void;
  }
  let { series, height = 180, title, unit, cursorMs = null, xDomain = null, yMin = null, log = false, compact = false, refs = [], onpick, onzoom }: Props =
    $props();

  let canvas = $state<HTMLCanvasElement>();
  let width = $state(300);
  let hoverX = $state<number | null>(null);
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);
  let brush = $state<[number, number] | null>(null);
  const M = $derived(compact ? { l: 34, r: 6, t: title ? 18 : 6, b: 16 } : { l: 52, r: 10, t: title ? 22 : 8, b: 22 });

  const domains = $derived.by(() => {
    let t0 = Infinity;
    let t1 = -Infinity;
    let lo = Infinity;
    let hi = -Infinity;
    for (const s of series) {
      for (let i = 0; i < s.t.length; i++) {
        const t = s.t[i];
        if (t < t0) t0 = t;
        if (t > t1) t1 = t;
      }
    }
    const [x0, x1] = xDomain ?? [t0, t1];
    for (const s of series) {
      for (const arr of s.band ? [s.v, s.band] : [s.v]) {
        for (let i = 0; i < arr.length; i++) {
          const v = arr[i];
          const t = s.t[i];
          if (!Number.isFinite(v) || t < x0 || t > x1) continue;
          if (log && v <= 0) continue;
          if (v < lo) lo = v;
          if (v > hi) hi = v;
        }
      }
    }
    if (!Number.isFinite(lo)) (lo = 0), (hi = 1);
    for (const r of refs) if (Number.isFinite(r.v) && (!log || r.v > 0)) (lo = Math.min(lo, r.v)), (hi = Math.max(hi, r.v));
    if (yMin !== null && !log) lo = Math.min(lo, yMin);
    if (hi === lo) hi = lo + (Math.abs(lo) || 1);
    return { x: [x0, x1] as [number, number], y: [lo, hi] as [number, number] };
  });

  const xs = $derived(scaleUtc().domain(domains.x).range([M.l, width - M.r]));
  const ys = $derived.by(() => {
    const [lo, hi] = domains.y;
    const r = [height - M.b, M.t];
    return log ? scaleLog().domain([Math.max(lo, 1e-9), hi]).range(r).nice() : scaleLinear().domain([lo, hi]).range(r).nice();
  });

  $effect(() => {
    const c = canvas;
    if (!c) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, width, height);
    ctx.font = `11px ${th.fontFamily}`;
    // grid + axes
    ctx.strokeStyle = th.grid;
    ctx.fillStyle = th.ink2;
    ctx.lineWidth = 1;
    let yt = ys.ticks(compact ? 3 : 5);
    if (log) {
      // log axes: powers of ten (and 2, 5 within them when the span is short)
      const [d0, d1] = ys.domain() as [number, number];
      const decades = Math.log10(d1 / d0);
      const keep = decades > 2.5 ? [1] : decades > 1.2 ? [1, 2, 5] : [1, 2, 3, 5];
      yt = yt.filter((v) => keep.includes(Math.round(v / Math.pow(10, Math.floor(Math.log10(v) + 1e-9)))));
    }
    const span = Math.abs(domains.y[1] - domains.y[0]);
    const yf = (v: number) => (span < 20 || Math.abs(v) < 1000 ? ys.tickFormat(compact ? 3 : 5)(v) : fmt.compact(v));
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (const v of yt) {
      const y = Math.round(ys(v)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(M.l, y);
      ctx.lineTo(width - M.r, y);
      ctx.stroke();
      ctx.fillText(yf(v), M.l - 5, y);
    }
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const xt = xs.ticks(Math.max(2, Math.floor(width / 90)));
    const tf = xs.tickFormat(xt.length);
    for (const t of xt) {
      const lab = tf(t);
      const w = ctx.measureText(lab).width / 2;
      ctx.fillText(lab, Math.min(width - w - 1, Math.max(M.l + w, xs(t))), height - M.b + 4);
    }
    if (title) {
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillStyle = th.ink;
      ctx.font = `600 11px ${th.fontFamily}`;
      ctx.fillText(title, M.l, 3);
      if (unit) {
        const tw = ctx.measureText(title).width;
        ctx.font = `11px ${th.fontFamily}`;
        ctx.fillStyle = th.ink2;
        ctx.fillText(unit, M.l + tw + 6, 3);
      }
      ctx.font = `11px ${th.fontFamily}`;
    }
    // series
    ctx.save();
    ctx.beginPath();
    ctx.rect(M.l, M.t - 2, width - M.l - M.r, height - M.t - M.b + 4);
    ctx.clip();
    const [x0, x1] = domains.x;
    // reference lines: dashed, quiet, named at the left end (the cursor is usually right of it)
    for (const rf of refs) {
      if (!Number.isFinite(rf.v) || (log && rf.v <= 0)) continue;
      const y = Math.round(ys(rf.v)) + 0.5;
      ctx.strokeStyle = th.ink3;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(M.l, y);
      ctx.lineTo(width - M.r, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (rf.label) {
        ctx.fillStyle = th.ink2;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'bottom';
        ctx.fillText(rf.label, M.l + 4, y - 2);
      }
    }
    // report-date cursor: neutral and behind the data, so it never reads as a series
    const cur = cursorMs !== null && cursorMs >= x0 && cursorMs <= x1 ? Math.round(xs(cursorMs)) + 0.5 : null;
    if (cur !== null) {
      ctx.strokeStyle = th.ink2;
      ctx.globalAlpha = 0.55;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cur, M.t);
      ctx.lineTo(cur, height - M.b);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    for (const s of series) {
      if (!s.band) continue;
      // filled band over each finite stretch
      const lo = s.band;
      ctx.fillStyle = s.color;
      ctx.globalAlpha = s.alpha ?? 0.18;
      let a = -1;
      const flush = (b: number) => {
        if (a < 0 || b <= a) return;
        ctx.beginPath();
        for (let i = a; i <= b; i++) (i === a ? ctx.moveTo : ctx.lineTo).call(ctx, xs(s.t[i]), ys(s.v[i]));
        for (let i = b; i >= a; i--) ctx.lineTo(xs(s.t[i]), ys(lo[i]));
        ctx.closePath();
        ctx.fill();
      };
      for (let i = 0; i < s.t.length; i++) {
        const ok = Number.isFinite(s.v[i]) && Number.isFinite(lo[i]) && (!log || (s.v[i] > 0 && lo[i] > 0));
        if (ok && a < 0) a = i;
        if (!ok && a >= 0) (flush(i - 1), (a = -1));
      }
      flush(s.t.length - 1);
    }
    for (const s of series) {
      if (s.band) continue;
      ctx.globalAlpha = s.alpha ?? 1;
      if (s.dots) {
        // observed points: small round dots, lighter than the simulated line
        ctx.fillStyle = s.color;
        ctx.globalAlpha = Math.min(s.alpha ?? 1, 0.7);
        const round = s.t.length < 3000;
        for (let i = 0; i < s.t.length; i++) {
          const v = s.v[i];
          if (!Number.isFinite(v) || s.t[i] < x0 || s.t[i] > x1 || (log && v <= 0)) continue;
          if (round) {
            ctx.beginPath();
            ctx.arc(xs(s.t[i]), ys(v), 1.5, 0, Math.PI * 2);
            ctx.fill();
          } else ctx.fillRect(xs(s.t[i]) - 1.25, ys(v) - 1.25, 2.5, 2.5);
        }
        continue;
      }
      ctx.strokeStyle = s.color;
      ctx.lineWidth = s.width ?? 1.6;
      ctx.setLineDash(s.dash ?? []);
      ctx.beginPath();
      let pen = false;
      // decimate: at most ~2 points per pixel column
      let lastPx = -1;
      for (let i = 0; i < s.t.length; i++) {
        const v = s.v[i];
        if (!Number.isFinite(v) || (log && v <= 0)) {
          pen = false;
          continue;
        }
        const px = xs(s.t[i]);
        if (pen && px - lastPx < 0.5 && i < s.t.length - 1) continue;
        const py = ys(v);
        if (pen) ctx.lineTo(px, py);
        else ctx.moveTo(px, py);
        pen = true;
        lastPx = px;
      }
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.restore();
    // value at the report date: a ringed dot on each (named, solid) line, up to four lines
    if (cur !== null && cursorMs !== null) {
      const lines = series.filter((q) => !q.band && !q.dots && !q.noTip && !q.dash);
      if (lines.length <= 4)
        for (const q of lines) {
          const i = nearest(q.t, cursorMs);
          const v = i < 0 ? NaN : q.v[i];
          if (!Number.isFinite(v) || (log && v <= 0)) continue;
          const y = ys(v);
          if (y < M.t - 1 || y > height - M.b + 1) continue;
          ctx.beginPath();
          ctx.arc(xs(q.t[i]), y, 3.2, 0, Math.PI * 2);
          ctx.fillStyle = q.color;
          ctx.fill();
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = th.surface;
          ctx.stroke();
        }
    }
    if (hoverX !== null) {
      ctx.fillStyle = th.ink3;
      ctx.fillRect(Math.round(hoverX), M.t, 1, height - M.t - M.b);
    }
    if (brush) {
      ctx.fillStyle = th.accent;
      ctx.globalAlpha = 0.12;
      ctx.fillRect(Math.min(brush[0], brush[1]), M.t, Math.abs(brush[1] - brush[0]), height - M.t - M.b);
      ctx.globalAlpha = 1;
    }
  });

  function nearest(t: ArrayLike<number>, ms: number): number {
    let lo = 0;
    let hi = t.length - 1;
    if (hi < 0) return -1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (t[mid] < ms) lo = mid;
      else hi = mid;
    }
    return Math.abs(t[lo] - ms) <= Math.abs(t[hi] - ms) ? lo : hi;
  }

  let downX: number | null = null;
  function move(e: PointerEvent) {
    const r = canvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    if (x < M.l || x > width - M.r) {
      hoverX = null;
      tip = null;
      return;
    }
    hoverX = x;
    if (downX !== null && Math.abs(x - downX) > 4) brush = [downX, x];
    const ms = xs.invert(x).getTime();
    const rows: TipRow[] = [];
    for (const s of series) {
      if (s.noTip) continue;
      const i = nearest(s.t, ms);
      if (i < 0) continue;
      const value = s.band ? `${fmt.num(s.band[i])} – ${fmt.num(s.v[i])}` : fmt.num(s.v[i]);
      rows.push({ label: s.label, value: value + (unit ? ` ${unit}` : ''), color: s.color, key: s.band ? 'rect' : s.dots ? 'dot' : 'line' });
    }
    tip = { x, y: e.clientY - r.top, title: new Date(ms).toISOString().slice(0, 10), rows: rows.slice(0, 10) };
  }
  function down(e: PointerEvent) {
    const r = canvas!.getBoundingClientRect();
    downX = e.clientX - r.left;
    canvas!.setPointerCapture(e.pointerId);
  }
  function up(e: PointerEvent) {
    const r = canvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    if (brush && Math.abs(brush[1] - brush[0]) > 6 && onzoom) {
      const a = xs.invert(Math.min(brush[0], brush[1])).getTime();
      const b = xs.invert(Math.max(brush[0], brush[1])).getTime();
      onzoom([a, b]);
    } else if (downX !== null && Math.abs(x - downX) <= 4 && onpick && x >= M.l) {
      onpick(xs.invert(x).getTime());
    }
    brush = null;
    downX = null;
  }
</script>

<div class="lc" bind:clientWidth={width} style:height="{height}px">
  <canvas bind:this={canvas} onpointermove={move} onpointerdown={down} onpointerup={up}
    onpointerleave={() => ((hoverX = null), (tip = null))} ondblclick={() => onzoom?.(null)}></canvas>
  {#if tip}
    <Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />
  {/if}
</div>

<style>
  .lc { position: relative; width: 100%; }
  canvas { display: block; cursor: crosshair; touch-action: none; }
</style>
