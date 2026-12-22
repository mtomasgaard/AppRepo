<!--
  Crossplot of two continuous curves (or a curve against depth), with BRUSHING built in.

  <Crossplot data={xp} cloud="points" tool="lasso" />      // `data` is a `crossplot` result

  Points on canvas (the engine returns a stratified subsample), binned density shading of ALL
  samples when the cloud is decimated (or density only), quiet marginal histograms, colour by
  zone / discrete curve / continuous curve, straight-line fits per group and overall.
  Nearest-point hover; click a point to focus its well.

  Linked views: drag to lasso (or box) points - they are marked in every view (Shift adds an
  area, Alt subtracts, a click on empty space clears this plot's brush). While a marking exists
  the marked points keep their colour and the others recede. Points know their well and
  measured depth, so the marked ones are found from `marking.runsOf(well)` - a brush made in
  any other view shows up here without a request.
-->
<script lang="ts">
  import { color as d3color } from 'd3-color';
  import type { MarkClause } from '$lib/api/types.marking';
  import type { CrossplotResult } from '$lib/api/types.stats';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme, codeColor, colorLUT, propertyScale, sequential, withAlpha, zoneColorByCode } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { inRuns } from '$lib/link/runs';
  import { brushMode, marking, xyKey, type BrushMode, type LiveBrush } from '$lib/state/marking.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { axisLabel, val } from './curves';
  import { simplify } from './lasso';
  import { makeScale, type Scale } from './scale';

  export interface FitLine {
    key: string;
    color: string;
    line: { x: [number, number]; y: [number, number] } | null;
  }

  interface Props {
    data: CrossplotResult;
    cloud?: 'points' | 'density';
    tool?: 'lasso' | 'box';
    /** total height incl. axes, px */
    height?: number;
    /** tight chrome for small hosts (the plot dock): no marginal histograms */
    compact?: boolean;
    /** y increases downward (depth on the y axis) */
    reverseY?: boolean;
    fits?: FitLine[];
    /** key of the fit to emphasise (hovered in a table) */
    hoverFit?: string | null;
    brushable?: boolean;
    /** domain of a continuous colour, and the palette in use (for the host's legend) */
    oncolors?: (c: { domain: [number, number] | null; legend: { label: string; color: string }[] }) => void;
  }
  let {
    data: d, cloud = 'points', tool = 'lasso', height: H = 430, compact = false, reverseY = false, fits = [], hoverFit = null,
    brushable = true, oncolors,
  }: Props = $props();

  const theme = $derived(chartTheme());

  // ------------------------------------------------------------------ layout
  let width = $state(0);
  const L = $derived(compact ? 54 : 60);
  const B = $derived(compact ? 36 : 42);
  const MT = $derived(compact ? 4 : 30); // marginal band (top)
  const MR = $derived(compact ? 4 : 30); // marginal band (right)
  const rect = $derived({ x0: L, x1: Math.max(L + 60, width - MR - 6), y0: MT + 6, y1: H - B });

  const sx = $derived<Scale | null>(
    d.density.xEdges.length > 1 ? makeScale([d.density.xEdges[0], d.density.xEdges[d.density.xEdges.length - 1]], [rect.x0, rect.x1], d.x.log, compact ? 4 : 5) : null,
  );
  const sy = $derived<Scale | null>(
    d.density.yEdges.length > 1
      ? makeScale([d.density.yEdges[0], d.density.yEdges[d.density.yEdges.length - 1]], reverseY ? [rect.y0, rect.y1] : [rect.y1, rect.y0], d.y.log, compact ? 4 : 5)
      : null,
  );

  // ------------------------------------------------------------------ colours
  const NBIN = 32;
  const contDomain = $derived.by<[number, number] | null>(() => {
    if (!d.color || d.color.kind !== 'continuous' || !d.points.color) return null;
    const v = Array.from(d.points.color).filter((a) => Number.isFinite(a) && (!d.color!.log || a > 0));
    if (!v.length) return null;
    v.sort((a, b) => a - b);
    const lo = v[Math.floor(v.length * 0.02)];
    const hi = v[Math.min(v.length - 1, Math.floor(v.length * 0.98))];
    return hi > lo ? [lo, hi] : [v[0], v[v.length - 1] + 1e-9];
  });
  /** colour per point: index into `palette` */
  const coloring = $derived.by(() => {
    const n = d.nShown;
    const idx = new Uint8Array(n);
    const palette: string[] = [];
    const c = d.color;
    const vals = d.points.color;
    if (!c || !vals) {
      palette.push(theme.cat[0]);
      return { idx, palette };
    }
    if (c.kind === 'discrete') {
      const codes = c.codes ?? [];
      const map = new Map<number, number>();
      codes.forEach((cc) => {
        map.set(cc.code, palette.length);
        palette.push(c.name === 'zone' ? zoneColorByCode(cc.code) : codeColor(c.name, cc.code));
      });
      const missing = palette.length;
      palette.push(theme.other);
      for (let i = 0; i < n; i++) idx[i] = map.get(vals[i]) ?? missing;
      return { idx, palette };
    }
    const interp = propertyScale(c.name);
    for (let k = 0; k < NBIN; k++) palette.push(interp(k / (NBIN - 1)));
    palette.push(theme.other);
    const [lo, hi] = contDomain ?? [0, 1];
    const lg = !!c.log;
    const t0 = lg ? Math.log10(lo) : lo;
    const t1 = lg ? Math.log10(hi) : hi;
    for (let i = 0; i < n; i++) {
      const v = vals[i];
      if (!Number.isFinite(v) || (lg && v <= 0)) {
        idx[i] = NBIN;
        continue;
      }
      const t = ((lg ? Math.log10(v) : v) - t0) / (t1 - t0 || 1);
      idx[i] = Math.max(0, Math.min(NBIN - 1, Math.round(t * (NBIN - 1))));
    }
    return { idx, palette };
  });
  $effect(() => {
    if (!oncolors) return;
    const legend =
      d.color?.kind === 'discrete'
        ? (() => {
            const present = new Set(coloring.idx);
            return (d.color.codes ?? []).map((c, k) => ({ label: c.name, color: coloring.palette[k], k })).filter((it) => present.has(it.k));
          })()
        : [];
    oncolors({ domain: contDomain, legend });
  });

  // ------------------------------------------------------------------ marked points
  /** per shown point: 1 when its sample is marked; null when nothing is marked */
  const flags = $derived.by<Uint8Array | null>(() => {
    if (!marking.active) return null;
    const out = new Uint8Array(d.nShown);
    const runs = d.wells.map((w) => marking.runsOf(w));
    for (let i = 0; i < d.nShown; i++) {
      const r = runs[d.points.well[i]];
      if (r && inRuns(r, d.points.md[i])) out[i] = 1;
    }
    return out;
  });
  const nFlagged = $derived(flags ? flags.reduce((a, b) => a + b, 0) : 0);

  // ------------------------------------------------------------------ drawing
  let canvas = $state<HTMLCanvasElement>();
  let pxs: Float32Array = new Float32Array(0);
  let pys: Float32Array = new Float32Array(0);
  let cells = new Map<number, number[]>();
  const CELL = 14;
  const showDensity = $derived(cloud === 'density' || d.decimated);
  const densityMax = $derived(Math.max(1, ...Array.from(d.density.counts)));

  $effect(() => {
    if (!canvas || !sx || !sy || width < 80) return;
    const w = rect.x1 - rect.x0;
    const h = rect.y1 - rect.y0;
    const ctx = setupCanvas(canvas, w, h);
    const hl = ui.highlightedWell;
    const hlIdx = hl ? d.wells.indexOf(hl) : -1;
    const mk = flags;
    // density shading (all samples), behind the points
    if (showDensity) {
      const lut = colorLUT(sequential());
      const only = cloud === 'density';
      const gray = d3color(theme.ink2)?.rgb();
      const xe = d.density.xEdges;
      const ye = d.density.yEdges;
      const nx = xe.length - 1;
      const ny = ye.length - 1;
      const lmax = Math.log1p(densityMax);
      if (only && mk) ctx.globalAlpha = 0.45;
      for (let iy = 0; iy < ny; iy++) {
        const ya = sy(ye[iy]) - rect.y0;
        const yb = sy(ye[iy + 1]) - rect.y0;
        for (let ix = 0; ix < nx; ix++) {
          const c = d.density.counts[iy * nx + ix];
          if (!(c > 0)) continue;
          const t = 0.15 + 0.85 * (Math.log1p(c) / lmax);
          const k = Math.round(t * 255) * 4;
          // density only: one-hue ramp; behind points: a quiet gray wash so it never competes with point colours
          ctx.fillStyle = only || !gray
            ? `rgba(${lut[k]},${lut[k + 1]},${lut[k + 2]},1)`
            : `rgba(${gray.r},${gray.g},${gray.b},${(0.05 + 0.25 * t).toFixed(3)})`;
          const xa = sx(xe[ix]) - rect.x0;
          const xb = sx(xe[ix + 1]) - rect.x0;
          ctx.fillRect(Math.min(xa, xb), Math.min(ya, yb), Math.abs(xb - xa) + 0.5, Math.abs(yb - ya) + 0.5);
        }
      }
      ctx.globalAlpha = 1;
    }
    const n = d.nShown;
    pxs = new Float32Array(n);
    pys = new Float32Array(n);
    cells = new Map();
    for (let i = 0; i < n; i++) {
      const a = sx(d.points.x[i]) - rect.x0;
      const b = sy(d.points.y[i]) - rect.y0;
      pxs[i] = a;
      pys[i] = b;
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
      const key = Math.floor(a / CELL) * 10000 + Math.floor(b / CELL);
      const arr = cells.get(key);
      if (arr) arr.push(i);
      else cells.set(key, [i]);
    }
    const r = n > 3000 ? 1.8 : n > 800 ? 2.4 : 3;
    const { idx, palette } = coloring;
    /** one pass per colour over the points for which `pick` holds */
    const dots = (pick: (i: number) => boolean, radius: number) => {
      for (let p = 0; p < palette.length; p++) {
        ctx.fillStyle = palette[p];
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          if (idx[i] !== p || !pick(i)) continue;
          const a = pxs[i];
          const b = pys[i];
          if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
          ctx.moveTo(a + radius, b);
          ctx.arc(a, b, radius, 0, Math.PI * 2);
        }
        ctx.fill();
      }
    };
    if (cloud === 'points') {
      if (mk) {
        // the whole recedes, the marked points keep their colour at full strength
        ctx.globalAlpha = n > 3000 ? 0.16 : 0.22;
        dots((i) => !mk[i] && d.points.well[i] !== hlIdx, r);
        ctx.globalAlpha = 1;
        dots((i) => mk[i] === 1 && d.points.well[i] !== hlIdx, r + 0.7);
      } else {
        ctx.globalAlpha = n > 3000 ? 0.7 : 0.85;
        dots((i) => d.points.well[i] !== hlIdx, r);
      }
      ctx.globalAlpha = 1;
    } else if (mk) {
      dots((i) => mk[i] === 1 && d.points.well[i] !== hlIdx, r + 0.7);
    }
    if (hlIdx >= 0) {
      // the focus well on top, in ink, with a surface ring (its unmarked points lighter while a marking exists)
      for (const pass of mk ? [0, 1] : [1]) {
        const sel = (i: number) => d.points.well[i] === hlIdx && (!mk || mk[i] === pass);
        ctx.globalAlpha = mk && pass === 0 ? 0.35 : 1;
        ctx.fillStyle = theme.surface;
        ctx.beginPath();
        for (let i = 0; i < n; i++) if (sel(i)) {
          ctx.moveTo(pxs[i] + 3.8, pys[i]);
          ctx.arc(pxs[i], pys[i], 3.8, 0, Math.PI * 2);
        }
        ctx.fill();
        ctx.fillStyle = theme.highlight;
        ctx.beginPath();
        for (let i = 0; i < n; i++) if (sel(i)) {
          ctx.moveTo(pxs[i] + 2.2, pys[i]);
          ctx.arc(pxs[i], pys[i], 2.2, 0, Math.PI * 2);
        }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
  });

  // ------------------------------------------------------------------ marginals
  const marg = $derived.by(() => {
    if (compact || !sx || !sy) return null;
    const nx = d.density.xEdges.length - 1;
    const ny = d.density.yEdges.length - 1;
    const mx = new Float64Array(nx);
    const my = new Float64Array(ny);
    for (let iy = 0; iy < ny; iy++)
      for (let ix = 0; ix < nx; ix++) {
        const c = d.density.counts[iy * nx + ix] || 0;
        mx[ix] += c;
        my[iy] += c;
      }
    return { mx, my, mxMax: Math.max(1, ...mx), myMax: Math.max(1, ...my) };
  });

  // ------------------------------------------------------------------ brush (lasso / box)
  const key = $derived(xyKey(d.x.curve, d.y.curve));
  const group = $derived(marking.group(key));
  let drag = $state.raw<{ pts: [number, number][]; mode: BrushMode; moved: boolean } | null>(null);
  let live: LiveBrush | null = null;
  const clampX = (v: number) => Math.max(rect.x0, Math.min(rect.x1, v));
  const clampY = (v: number) => Math.max(rect.y0, Math.min(rect.y1, v));
  /** screen outline of the gesture: the freehand path, or the box between its first and last point */
  function outline(pts: [number, number][]): [number, number][] {
    if (tool === 'box') {
      const [a, b] = [pts[0], pts[pts.length - 1]];
      return [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]];
    }
    return pts;
  }
  function clauseOf(pts: [number, number][]): MarkClause | null {
    if (!sx || !sy) return null;
    const o = tool === 'box' ? outline(pts) : simplify(pts, 1.5, 240);
    if (o.length < 3) return null;
    const xs = o.map((p) => p[0]);
    const ys = o.map((p) => p[1]);
    if (Math.max(...xs) - Math.min(...xs) < 2 || Math.max(...ys) - Math.min(...ys) < 2) return null;
    const points = o.map(([px, py]) => [+sx.invert(px).toPrecision(6), +sy.invert(py).toPrecision(6)] as [number, number]);
    if (points.some((p) => !Number.isFinite(p[0]) || !Number.isFinite(p[1]) || (d.x.log && p[0] <= 0) || (d.y.log && p[1] <= 0))) return null;
    return { kind: 'polygon', x: d.x.curve, y: d.y.curve, logX: d.x.log, logY: d.y.log, points };
  }
  function local(e: MouseEvent): [number, number] {
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return [e.clientX - box.left, e.clientY - box.top];
  }
  function onDown(e: PointerEvent) {
    if (e.button !== 0) return;
    const [px, py] = local(e);
    if (px < rect.x0 - 4 || px > rect.x1 + 4 || py < rect.y0 - 4 || py > rect.y1 + 4) return;
    drag = { pts: [[clampX(px), clampY(py)]], mode: brushMode(e), moved: false };
    live = null;
    try {
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    } catch {
      /* synthetic pointer: dragging still works while it stays over the plot */
    }
  }
  function onUp(e: PointerEvent) {
    const g = drag;
    drag = null;
    if (!g) return;
    if (live) {
      live.end(clauseOf(g.pts));
      live = null;
      return;
    }
    // a click: on a point it focuses that well, on empty space it clears this plot's brush
    const i = nearest(e);
    if (i >= 0) {
      const w = d.wells[d.points.well[i]];
      ui.highlightedWell = ui.highlightedWell === w ? null : w;
    } else marking.clearGroup(key);
  }
  /** svg path of a polygon given in data units */
  function polyPath(points: [number, number][]): string {
    if (!sx || !sy) return '';
    let s = '';
    for (const [vx, vy] of points) {
      const a = sx(vx);
      const b = sy(vy);
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
      s += `${s ? 'L' : 'M'}${a.toFixed(1)},${b.toFixed(1)}`;
    }
    return s ? s + 'Z' : '';
  }
  const brushShapes = $derived.by(() => {
    if (!group) return [];
    const shape = (c: MarkClause, kind: 'in' | 'out') => (c.kind === 'polygon' ? [{ d: polyPath(c.points), kind }] : []);
    return [...group.include.flatMap((c) => shape(c, 'in')), ...group.exclude.flatMap((c) => shape(c, 'out'))].filter((s) => s.d);
  });
  const dragPath = $derived.by(() => {
    if (!drag || !drag.moved) return '';
    const o = outline(drag.pts);
    return o.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)},${b.toFixed(1)}`).join('') + 'Z';
  });

  // ------------------------------------------------------------------ hover
  let hover = $state<{ i: number; x: number; y: number } | null>(null);
  function nearest(e: MouseEvent): number {
    const [px, py] = local(e);
    const a = px - rect.x0;
    const b = py - rect.y0;
    const cx = Math.floor(a / CELL);
    const cy = Math.floor(b / CELL);
    let best = -1;
    let bd = 20 * 20;
    const hlIdx = ui.highlightedWell ? d.wells.indexOf(ui.highlightedWell) : -1;
    const mk = flags;
    for (let i = -1; i <= 1; i++)
      for (let j = -1; j <= 1; j++) {
        const arr = cells.get((cx + i) * 10000 + (cy + j));
        if (!arr) continue;
        for (const k of arr) {
          if (cloud === 'density' && d.points.well[k] !== hlIdx && !(mk && mk[k])) continue;
          const dd = (pxs[k] - a) ** 2 + (pys[k] - b) ** 2;
          if (dd < bd) {
            bd = dd;
            best = k;
          }
        }
      }
    return best;
  }
  function onMove(e: PointerEvent) {
    if (drag) {
      const [px, py] = local(e);
      const p: [number, number] = [clampX(px), clampY(py)];
      const last = drag.pts[drag.pts.length - 1];
      const first = drag.pts[0];
      const moved = brushable && (drag.moved || Math.hypot(p[0] - first[0], p[1] - first[1]) > 4);
      if (Math.hypot(p[0] - last[0], p[1] - last[1]) >= 2.5) drag = { ...drag, pts: [...drag.pts, p], moved };
      else if (moved !== drag.moved) drag = { ...drag, moved };
      if (moved) {
        live ??= marking.beginBrush(key, drag.mode);
        const c = clauseOf(drag.pts);
        if (c) live.update(c);
      }
      hover = null;
      return;
    }
    const i = nearest(e);
    hover = i >= 0 ? { i, x: pxs[i] + rect.x0, y: pys[i] + rect.y0 } : null;
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const i = hover.i;
    const zc = d.points.zone[i];
    const zone = project.summary?.zones.find((z) => z.code === zc)?.name ?? 'no zone';
    const rows = [
      { label: d.x.curve, value: val(d.points.x[i], d.x.curve) },
      { label: d.y.curve, value: val(d.points.y[i], d.y.curve) },
      { label: 'MD', value: fmt.depth(d.points.md[i]) },
      { label: 'zone', value: zone, color: zoneColorByCode(zc), key: 'rect' as const },
    ];
    if (d.color && d.points.color && d.color.name !== 'zone') {
      const v = d.points.color[i];
      const label = d.color.kind === 'discrete' ? (d.color.codes?.find((c) => c.code === v)?.name ?? '–') : val(v, d.color.name);
      rows.push({ label: d.color.name, value: label, color: coloring.palette[coloring.idx[i]], key: 'rect' as const });
    }
    if (flags) rows.push({ label: '', value: flags[i] ? 'marked' : 'not marked' });
    return { title: d.wells[d.points.well[i]], rows };
  });
  const clipId = `xp-clip-${Math.random().toString(36).slice(2, 8)}`;
</script>

{#if sx && sy}
  <div
    class="plot"
    class:brushable
    bind:clientWidth={width}
    style:height="{H}px"
    role="presentation"
    onpointermove={onMove}
    onpointerdown={onDown}
    onpointerup={onUp}
    onpointercancel={() => { live?.end(null); live = null; drag = null; }}
    onpointerleave={() => !drag && (hover = null)}
  >
    {#if width > 0}
      <svg {width} height={H} class="under" aria-hidden="true">
        {#each sx.ticks as t (t)}<line class="grid" x1={sx(t)} x2={sx(t)} y1={rect.y0} y2={rect.y1} />{/each}
        {#each sy.ticks as t (t)}<line class="grid" x1={rect.x0} x2={rect.x1} y1={sy(t)} y2={sy(t)} />{/each}
      </svg>
      <canvas bind:this={canvas} style:left="{rect.x0}px" style:top="{rect.y0}px"></canvas>
      <svg {width} height={H} class="over" role="img"
        aria-label="Crossplot of {d.y.curve} against {d.x.curve}{brushable ? `; drag to ${tool} points and mark them` : ''}">
        <defs>
          <clipPath id={clipId}><rect x={rect.x0} y={rect.y0} width={rect.x1 - rect.x0} height={rect.y1 - rect.y0} /></clipPath>
        </defs>
        <line class="axis" x1={rect.x0} x2={rect.x1} y1={rect.y1} y2={rect.y1} />
        <line class="axis" x1={rect.x0} x2={rect.x0} y1={rect.y0} y2={rect.y1} />
        {#each sx.ticks as t (t)}<text class="tick" x={sx(t)} y={rect.y1 + 15} text-anchor="middle">{sx.format(t)}</text>{/each}
        {#each sy.ticks as t (t)}<text class="tick" x={rect.x0 - 6} y={sy(t)} dy="0.32em" text-anchor="end">{sy.format(t)}</text>{/each}
        <text class="axis-label" x={(rect.x0 + rect.x1) / 2} y={H - 4} text-anchor="middle">{axisLabel(d.x.curve)}{d.x.log ? ' · log' : ''}</text>
        <text class="axis-label" transform="translate(12,{(rect.y0 + rect.y1) / 2}) rotate(-90)" text-anchor="middle">{axisLabel(d.y.curve)}{d.y.log ? ' · log' : ''}</text>
        {#if marg}
          {@const xe = d.density.xEdges}
          {@const ye = d.density.yEdges}
          {#each marg.mx as c, i (i)}
            {#if c > 0}
              {@const a = sx(xe[i])}
              {@const b = sx(xe[i + 1])}
              {@const hh = (c / marg.mxMax) * (MT - 4)}
              <rect x={a + 0.5} y={rect.y0 - 3 - hh} width={Math.max(0.5, b - a - 1)} height={hh} fill={withAlpha(theme.ink2, 0.3)} />
            {/if}
          {/each}
          {#each marg.my as c, i (i)}
            {#if c > 0}
              {@const a = Math.min(sy(ye[i + 1]), sy(ye[i]))}
              {@const b = Math.max(sy(ye[i + 1]), sy(ye[i]))}
              {@const ww = (c / marg.myMax) * (MR - 4)}
              <rect x={rect.x1 + 3} y={a + 0.5} width={ww} height={Math.max(0.5, b - a - 1)} fill={withAlpha(theme.ink2, 0.3)} />
            {/if}
          {/each}
        {/if}
        <g clip-path="url(#{clipId})">
          {#each fits as f (f.key)}
            {#if f.line}
              <line
                x1={sx(f.line.x[0])}
                x2={sx(f.line.x[1])}
                y1={sy(f.line.y[0])}
                y2={sy(f.line.y[1])}
                stroke={theme.surface}
                stroke-width="5"
                stroke-linecap="round"
                opacity={hoverFit && hoverFit !== f.key ? 0.2 : 0.9}
              />
              <line
                x1={sx(f.line.x[0])}
                x2={sx(f.line.x[1])}
                y1={sy(f.line.y[0])}
                y2={sy(f.line.y[1])}
                stroke={f.color}
                stroke-width={f.key === 'all' ? 2.5 : 2}
                stroke-linecap="round"
                opacity={hoverFit && hoverFit !== f.key ? 0.25 : 1}
              />
            {/if}
          {/each}
          <!-- this plot's brush: marked areas (subtracted ones dashed) -->
          {#each brushShapes as s, k (k)}
            <path class="brush" class:out={s.kind === 'out'} d={s.d} />
          {/each}
          {#if dragPath}<path class="brush live" class:out={drag?.mode === 'subtract'} d={dragPath} />{/if}
        </g>
        {#if hover}
          <circle cx={hover.x} cy={hover.y} r="6" fill="none" stroke={theme.ink} stroke-width="2" />
        {/if}
      </svg>
      <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
    {/if}
  </div>
  {#if flags}
    <p class="marked num" title={d.decimated ? 'The plot shows a sample of the data; the marking bar counts every marked sample' : undefined}>
      <span class="sw"></span>{#if compact}{fmt.int(nFlagged)} of {fmt.int(d.nShown)} points shown are marked{:else}{fmt.int(nFlagged)} of the {fmt.int(d.nShown)} points shown are marked{d.decimated ? ' (the plot shows a sample of the data)' : ''}{/if}
    </p>
  {/if}
{/if}

<style>
  .plot {
    position: relative;
    cursor: crosshair;
    user-select: none;
  }
  .plot.brushable {
    touch-action: none;
  }
  .plot svg,
  .plot canvas {
    position: absolute;
    left: 0;
    top: 0;
    overflow: visible;
  }
  .plot .over {
    pointer-events: none;
  }
  .grid {
    stroke: var(--grid);
  }
  .axis {
    stroke: var(--axis);
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axis-label {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .brush {
    fill: var(--mark-wash);
    stroke: var(--mark);
    stroke-width: 1.5;
    stroke-linejoin: round;
  }
  .brush.out {
    fill: color-mix(in srgb, var(--surface) 55%, transparent);
    stroke-dasharray: 4 3;
  }
  .brush.live {
    stroke-width: 1;
  }
  .marked {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-top: 2px;
    font-size: var(--fs-xs);
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
  }
  .sw {
    width: 3px;
    height: 12px;
    border-radius: 1px;
    background: var(--mark);
    flex: none;
  }
</style>
