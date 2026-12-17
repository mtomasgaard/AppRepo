<!--
  Small plan view for picking a cross section: the current property (layer range, time bar step),
  wells, the section line. Click to set a row / column, add line points or chain wells.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { MapGeometry, MapValues, WellsResponse, WellInfo } from '$lib/api/types';
  import { chartTheme, colormap, defaultColormap } from '$lib/charts/colors';
  import { valueImage, quadPaths, setAffine, setLocal, toScreen, toLocal, locate, type View } from '../map/mapDraw';
  import { sec } from './sectionState.svelte';

  let { path = null, dom }: { path?: Float32Array | null; dom: [number, number] } = $props();

  let canvas = $state<HTMLCanvasElement>();
  let W = $state(280);
  const H = $derived(Math.round(W * 0.9));
  let hover = $state<[number, number] | null>(null);

  const s = $derived(app.summary!);
  const geo = createQuery<MapGeometry>(() => ({ method: 'map_geometry', params: { k: s.grid.verticalPillars ? null : Math.round((app.k0 + app.k1) / 2) } }));
  const vals = createQuery<MapValues>(
    () => ({ method: 'map_values', params: { prop: app.prop, k0: app.k0, k1: app.k1, run: app.runA, agg: app.agg, ...app.diffParams, step: app.isDynamic ? app.step : 0 } }),
    { debounceMs: 0 },
  );
  const wellsQ = createQuery<WellsResponse>(() => (app.runA ? { method: 'wells', params: { run: app.runA } } : null));
  const wells = $derived(wellsQ.data?.wells ?? []);

  const affLocal = $derived.by(() => {
    const g = geo.data;
    if (!g?.affine) return null;
    const [ox, oy, ax, ay, bx, by] = g.affine;
    return [ox - g.origin[0], oy - g.origin[1], ax, ay, bx, by];
  });
  const view = $derived.by((): View | null => {
    const g = geo.data;
    if (!g) return null;
    const p = g.pillars;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let i = 0; i < p.length; i += 2) {
      if (p[i] < x0) x0 = p[i];
      if (p[i] > x1) x1 = p[i];
      if (p[i + 1] < y0) y0 = p[i + 1];
      if (p[i + 1] > y1) y1 = p[i + 1];
    }
    const sc = Math.min((W - 16) / (x1 - x0 || 1), (H - 16) / (y1 - y0 || 1));
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, s: sc, w: W, h: H };
  });
  const cspec = $derived({ lut: colormap(app.colormap ?? defaultColormap(app.prop, !!app.diffParams.diff)), lo: dom[0], hi: dom[1], integer: vals.data?.integer ?? false });
  const layer = $derived.by(() => {
    const g = geo.data;
    const v = vals.data;
    if (!g || !v) return null;
    return affLocal ? { img: valueImage(v.values, g.nx, g.ny, cspec), paths: null } : { img: null, paths: quadPaths(v.values, g.pillars, g.nx, g.ny, cspec) };
  });

  function wellXY(w: WellInfo): [number, number] {
    return w.path.length ? [w.path[0], w.path[1]] : [w.head[0], w.head[1]];
  }

  /** Line through the grid row / column under (x, y) for the hover preview. */
  function indexLine(i: number, j: number): [number, number][] {
    const g = geo.data!;
    const P = g.pillars;
    const pt = (jj: number, ii: number): [number, number] => [P[(jj * (g.nx + 1) + ii) * 2], P[(jj * (g.nx + 1) + ii) * 2 + 1]];
    const out: [number, number][] = [];
    if (sec.axis === 'i') for (let ii = 0; ii <= g.nx; ii++) { const a = pt(j, ii), b = pt(j + 1, ii); out.push([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); }
    else for (let jj = 0; jj <= g.ny; jj++) { const a = pt(jj, i), b = pt(jj, i + 1); out.push([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]); }
    return out;
  }

  $effect(() => {
    const c = canvas;
    const v = view;
    const g = geo.data;
    if (!c || !v || !g) return;
    const th = chartTheme();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    c.width = Math.round(W * dpr);
    c.height = Math.round(H * dpr);
    c.style.width = `${W}px`;
    c.style.height = `${H}px`;
    const ctx = c.getContext('2d')!;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, c.width, c.height);
    const L = layer;
    if (L?.img && affLocal) {
      ctx.save();
      setAffine(ctx, v, affLocal, dpr);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(L.img, 0, 0);
      ctx.restore();
    } else if (L?.paths) {
      ctx.save();
      setLocal(ctx, v, dpr);
      for (const [color, p2] of L.paths) {
        ctx.fillStyle = color;
        ctx.fill(p2);
      }
      ctx.restore();
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    // wells
    const chain = new Set(sec.wells);
    for (const w of wells) {
      const [x, y] = toScreen(v, ...wellXY(w));
      const on = chain.has(w.name);
      ctx.fillStyle = w.type === 'prod' ? th.cat[5] : th.cat[0];
      ctx.strokeStyle = th.page;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(x, y, on ? 4.5 : 2.6, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      if (on) {
        ctx.font = `600 10px ${th.fontFamily}`;
        ctx.fillStyle = th.ink;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(`${sec.wells.indexOf(w.name) + 1} ${w.name}`, x + 7, y);
      }
    }
    const line = (pts: ArrayLike<number>, color: string, width: number, dash: number[] = []) => {
      if (pts.length < 4) return;
      ctx.strokeStyle = th.page;
      ctx.lineWidth = width + 2.5;
      ctx.setLineDash([]);
      for (const pass of [0, 1]) {
        if (pass) {
          ctx.strokeStyle = color;
          ctx.lineWidth = width;
          ctx.setLineDash(dash);
        }
        ctx.beginPath();
        for (let i = 0; i < pts.length; i += 2) {
          const [x, y] = toScreen(v, pts[i], pts[i + 1]);
          if (i) ctx.lineTo(x, y);
          else ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
      ctx.setLineDash([]);
    };
    // hover preview of a row / column
    if (sec.mode === 'index' && hover) {
      const cell = locate(hover[0], hover[1], g.pillars, g.nx, g.ny, affLocal);
      if (cell) line(indexLine(cell[0], cell[1]).flat(), th.ink3, 1.2, [4, 3]);
    }
    if (path) line(path, th.accent, 2);
    if (sec.mode === 'line' && sec.draft.length) {
      const pts = [...sec.draft, ...(hover ? [hover] : [])].flat();
      line(pts, th.accent, 1.6, [5, 3]);
      ctx.fillStyle = th.accent;
      for (const [x0, y0] of sec.draft) {
        const [x, y] = toScreen(v, x0, y0);
        ctx.fillRect(x - 2.5, y - 2.5, 5, 5);
      }
    }
    // section start marker (A) and end (B)
    if (path && path.length >= 4) {
      ctx.font = `700 10px ${th.fontFamily}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      for (const [lab, i] of [['A', 0], ['B', path.length - 2]] as const) {
        const [x, y] = toScreen(v, path[i], path[i + 1]);
        ctx.fillStyle = th.accent;
        ctx.beginPath();
        ctx.arc(x, y, 7, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = th.page;
        ctx.fillText(lab, x, y + 0.5);
      }
    }
  });

  function local(e: PointerEvent | MouseEvent): [number, number] | null {
    if (!view || !canvas) return null;
    const r = canvas.getBoundingClientRect();
    return toLocal(view, e.clientX - r.left, e.clientY - r.top);
  }
  function nearestWell(p: [number, number]): WellInfo | null {
    if (!view) return null;
    let best: WellInfo | null = null;
    let bd = 10 / view.s;
    for (const w of wells) {
      const [x, y] = wellXY(w);
      const d = Math.hypot(x - p[0], y - p[1]);
      if (d < bd) {
        bd = d;
        best = w;
      }
    }
    return best;
  }
  function click(e: MouseEvent) {
    const p = local(e);
    const g = geo.data;
    if (!p || !g) return;
    if (sec.mode === 'index') {
      const cell = locate(p[0], p[1], g.pillars, g.nx, g.ny, affLocal);
      if (cell) sec.index = sec.axis === 'i' ? cell[1] : cell[0];
    } else if (sec.mode === 'line') {
      if (e.detail >= 2) return finish();
      sec.draft = [...sec.draft, p];
    } else {
      const w = nearestWell(p);
      if (!w) return;
      sec.wells = sec.wells.includes(w.name) ? sec.wells.filter((n) => n !== w.name) : [...sec.wells, w.name];
    }
  }
  export function finish() {
    if (sec.draft.length >= 2) sec.points = sec.draft.map(([x, y]) => [Math.round(x * 10) / 10, Math.round(y * 10) / 10]);
    sec.draft = [];
  }
  function key(e: KeyboardEvent) {
    if (sec.mode !== 'line') return;
    if (e.key === 'Enter') finish();
    if (e.key === 'Escape') sec.draft = [];
    if (e.key === 'Backspace') sec.draft = sec.draft.slice(0, -1);
  }
</script>

<svelte:window onkeydown={key} />
<div class="mini" bind:clientWidth={W}>
  <canvas bind:this={canvas} class:cross={sec.mode !== 'wells'} onclick={click}
    onpointermove={(e) => (hover = local(e))} onpointerleave={() => (hover = null)}></canvas>
</div>

<style>
  .mini { width: 100%; }
  canvas { display: block; border-radius: var(--radius-sm); background: var(--page); cursor: pointer; }
  canvas.cross { cursor: crosshair; }
</style>
