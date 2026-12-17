<!--
  3D view: the grid's visible faces (an I/J/K box, optionally only cells within a value range)
  coloured by the property at the time bar's step, wells as lines. Rendered on the CPU
  (raster.ts), so it does not need a GPU. Drag to orbit, right-drag or Shift-drag to pan,
  wheel to zoom, double-click to fit; click a cell for its history.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { MapRange, WellsResponse } from '$lib/api/types';
  import { chartTheme, colormap, defaultColormap, categoricalRgb } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import ColorBar from '$lib/charts/ColorBar.svelte';
  import RangeSlider from '$lib/ui/RangeSlider.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import Inspector from '../map/Inspector.svelte';
  import { Raster, frame, project, worldQuads, type Camera } from './raster';
  import { v3 } from './view3dState.svelte';

  interface Geo {
    n: number;
    quads: Int16Array; // quantised: value = (q + 32767) * qs + qo per axis
    qo: [number, number, number];
    qs: [number, number, number];
    cell: Int32Array;
    kind: Uint8Array;
    box: number[];
    nx: number;
    ny: number;
    nz: number;
    bbox: { xmin: number; xmax: number; ymin: number; ymax: number; zmin: number; zmax: number };
  }
  interface Vals { values: Float32Array; step: number; unit: string; integer: boolean; stats: { min: number | null; max: number | null } }

  const s = $derived(app.summary!);
  const box = $derived({
    i0: v3.i[0] - 1, i1: v3.i[1] - 1, j0: v3.j[0] - 1, j1: v3.j[1] - 1, k0: app.k0, k1: app.k1,
  });
  const step = $derived(app.isDynamic ? app.step : 0);
  const thr = $derived(v3.filter && v3.range ? { prop: app.prop, run: app.runA, lo: v3.range[0], hi: v3.range[1], ...app.diffParams } : null);
  const geoQ = createQuery<Geo>(() => ({ method: 'grid3d_geometry', params: thr ? { ...box, ...thr, step } : box }));
  const valParams = $derived({ ...box, prop: app.prop, run: app.runA, ...app.diffParams, ...(thr ? { lo: thr.lo, hi: thr.hi, thrStep: step } : {}) });
  const valQ = createQuery<Vals>(() => ({ method: 'grid3d_values', params: { ...valParams, step } }), { debounceMs: 0 });
  const rangeQ = createQuery<MapRange>(() => ({ method: 'grid3d_range', params: { prop: app.prop, k0: app.k0, k1: app.k1, run: app.runA, ...app.diffParams } }));
  const wellsQ = createQuery<WellsResponse>(() => (app.runA ? { method: 'wells', params: { run: app.runA } } : null));
  $effect(() => {
    if (!app.playing || !app.isDynamic || thr) return;
    const next = Math.min(app.nsteps - 1, app.step + 1);
    void import('$lib/api/client').then(({ call }) => call('grid3d_values', { ...valParams, step: next }).catch(() => {}));
  });

  const diff = $derived(!!app.diffParams.diff);
  const cmapName = $derived(app.colormap ?? defaultColormap(app.prop, diff));
  const integer = $derived(valQ.data?.integer ?? false);
  const dom = $derived.by((): [number, number] => {
    if (app.lockedRange) return app.lockedRange;
    const r = rangeQ.data;
    if (r && r.min !== null && r.max !== null) return [r.min, r.max];
    const st = valQ.data?.stats;
    return [st?.min ?? 0, st?.max ?? 1];
  });
  // the threshold slider spans the colour range; reset it when the property changes
  let thrFor = '';
  $effect(() => {
    const key = `${app.prop}|${diff}`;
    if (key !== thrFor && rangeQ.data && rangeQ.data.min !== null) {
      thrFor = key;
      if (!v3.range || v3.rangeFor !== key) {
        v3.range = [dom[0], dom[1]];
        v3.rangeFor = key;
      }
    }
  });

  // reset I/J ranges for a new grid
  $effect(() => {
    if (v3.gridKey !== `${s.name}|${s.grid.nx}|${s.grid.ny}`) {
      v3.gridKey = `${s.name}|${s.grid.nx}|${s.grid.ny}`;
      v3.i = [1, s.grid.nx];
      v3.j = [1, s.grid.ny];
      v3.cam = null;
      v3.names = (s.runs[0]?.wells ?? 0) <= 40;
    }
  });

  // ---- geometry in the world frame -------------------------------------------------------------
  // the grid's mid depth: z = (zc - depth) * vex
  const zc = $derived((s.grid.bbox.zmin + s.grid.bbox.zmax) / 2);
  const world = $derived.by(() => {
    const g = geoQ.data;
    if (!g || !g.n) return null;
    const f = new Float32Array(g.quads.length);
    const [ox, oy, oz] = g.qo;
    const [sx, sy, sz] = g.qs;
    for (let i = 0; i < f.length; i += 3) {
      f[i] = (g.quads[i] + 32767) * sx + ox;
      f[i + 1] = (g.quads[i + 1] + 32767) * sy + oy;
      f[i + 2] = (g.quads[i + 2] + 32767) * sz + oz;
    }
    return worldQuads(f, zc, v3.vex);
  });
  const colors = $derived.by(() => {
    const g = geoQ.data;
    const v = valQ.data;
    if (!g || !v || v.values.length !== g.n) return null;
    const out = new Uint32Array(g.n);
    const lut = colormap(cmapName);
    const [lo, hi] = dom;
    const span = hi - lo || 1;
    for (let q = 0; q < g.n; q++) {
      const x = v.values[q];
      if (!Number.isFinite(x)) {
        out[q] = 0xff808080;
        continue;
      }
      let r: number, gg: number, b: number;
      if (integer) [r, gg, b] = categoricalRgb(x);
      else {
        const i = Math.max(0, Math.min(255, Math.round(((x - lo) / span) * 255))) * 3;
        r = lut[i];
        gg = lut[i + 1];
        b = lut[i + 2];
      }
      out[q] = (0xff000000 | (b << 16) | (gg << 8) | r) >>> 0;
    }
    return out;
  });

  // ---- camera --------------------------------------------------------------------------------
  function fitCam(): Camera {
    const b = s.grid.bbox;
    const o = s.grid.origin;
    const xs = b.xmax - b.xmin;
    const ys = b.ymax - b.ymin;
    const zs = (b.zmax - b.zmin) * v3.vex;
    const R = 0.5 * Math.hypot(xs, ys, zs);
    const fov = (30 * Math.PI) / 180;
    return {
      az: (-30 * Math.PI) / 180, el: (32 * Math.PI) / 180, dist: (R / Math.sin(fov / 2)) * 0.72,
      tx: (b.xmin + b.xmax) / 2 - o[0], ty: (b.ymin + b.ymax) / 2 - o[1], tz: 0, fov,
    };
  }
  $effect(() => {
    if (!v3.cam) v3.cam = fitCam();
  });

  // ---- rendering -------------------------------------------------------------------------------
  let canvas = $state<HTMLCanvasElement>();
  let W = $state(900);
  let H = $state(600);
  let interacting = $state(false);
  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  let renderMs = $state(0);
  const raster = new Raster();
  let lastQ = 1;

  function poke() {
    interacting = true;
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => (interacting = false), 160);
  }

  $effect(() => {
    const c = canvas;
    const cam = v3.cam;
    const wq = world;
    const col = colors;
    if (!c || !cam) return;
    const th = chartTheme();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    const q = interacting ? 0.5 : Math.min(dpr, 1.5);
    lastQ = q;
    const rw = Math.max(1, Math.round(W * q));
    const rh = Math.max(1, Math.round(H * q));
    if (c.width !== rw) c.width = rw;
    if (c.height !== rh) c.height = rh;
    c.style.width = `${W}px`;
    c.style.height = `${H}px`;
    const ctx = c.getContext('2d')!;
    const t0 = performance.now();
    raster.resize(rw, rh);
    const Fr = frame(cam, rw, rh);
    if (wq && col) raster.render(Fr, wq.pos, wq.nrm, col, wq.n, v3.edges && !interacting);
    else raster.px.fill(0);
    ctx.putImageData(raster.img!, 0, 0);
    renderMs = performance.now() - t0;
    // overlay in CSS pixels
    ctx.setTransform(q, 0, 0, q, 0, 0);
    const F = frame(cam, W, H);
    const b = s.grid.bbox;
    const ztop = (zc - (b.zmin - (b.zmax - b.zmin) * 0.25)) * v3.vex;
    if (v3.wells) {
      const ws = wellsQ.data?.wells ?? [];
      ctx.font = `600 11px ${th.fontFamily}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      const placed: number[][] = [];
      for (const w of ws) {
        const n = w.path.length / 3;
        if (!n) continue;
        const color = w.type === 'prod' ? th.cat[5] : w.type === 'winj' ? th.cat[0] : w.type === 'ginj' ? th.cat[7] : th.other;
        const pts: [number, number, number][] = [];
        for (let i = 0; i < n; i++) pts.push(project(F, w.path[i * 3], w.path[i * 3 + 1], (zc - w.path[i * 3 + 2]) * v3.vex));
        const head = project(F, w.path[0], w.path[1], ztop);
        if (head[2] <= 0 || pts.some((p) => p[2] <= 0)) continue;
        const hidden = (p: [number, number, number]) => {
          const x = Math.round(p[0] * q);
          const y = Math.round(p[1] * q);
          if (x < 0 || y < 0 || x >= rw || y >= rh) return false;
          return raster.zb[y * rw + x] > (1 / p[2]) * 1.0005;
        };
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.2;
        ctx.globalAlpha = 0.7;
        ctx.beginPath();
        ctx.moveTo(head[0], head[1]);
        ctx.lineTo(pts[0][0], pts[0][1]);
        ctx.stroke();
        for (let i = 0; i < n; i++) {
          const p = pts[i];
          const prev = i ? pts[i - 1] : null;
          const hid = hidden(p) && (!prev || hidden(prev));
          ctx.globalAlpha = hid ? 0.45 : 1;
          if (prev) {
            ctx.lineWidth = 3;
            ctx.setLineDash(hid ? [3, 3] : []);
            ctx.beginPath();
            ctx.moveTo(prev[0], prev[1]);
            ctx.lineTo(p[0], p[1]);
            ctx.stroke();
          }
          ctx.setLineDash([]);
          if (n === 1) {
            ctx.fillStyle = color;
            ctx.beginPath();
            ctx.arc(p[0], p[1], 3, 0, Math.PI * 2);
            ctx.fill();
          }
        }
        ctx.globalAlpha = 1;
        ctx.fillStyle = th.page;
        ctx.beginPath();
        ctx.arc(head[0], head[1], 3.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(head[0], head[1], 2.5, 0, Math.PI * 2);
        ctx.fill();
        if (v3.names) {
          const tw = ctx.measureText(w.name).width;
          const rect = [head[0] - tw / 2 - 2, head[1] - 18, head[0] + tw / 2 + 2, head[1] - 4];
          if (!placed.some((r) => rect[0] < r[2] && rect[2] > r[0] && rect[1] < r[3] && rect[3] > r[1])) {
            placed.push(rect);
            ctx.strokeStyle = th.page;
            ctx.lineWidth = 3;
            ctx.lineJoin = 'round';
            ctx.strokeText(w.name, head[0], head[1] - 5);
            ctx.fillStyle = th.ink;
            ctx.fillText(w.name, head[0], head[1] - 5);
          }
        }
      }
    }
    // north arrow
    const cx = W - 44;
    const cy = H - 64;
    const p0 = project(F, cam.tx, cam.ty, cam.tz);
    const p1 = project(F, cam.tx, cam.ty + cam.dist * 0.05, cam.tz);
    let dx = p1[0] - p0[0];
    let dy = p1[1] - p0[1];
    const l = Math.hypot(dx, dy) || 1;
    dx /= l;
    dy /= l;
    ctx.strokeStyle = th.ink2;
    ctx.fillStyle = th.ink2;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(cx, cy, 16, 0, Math.PI * 2);
    ctx.globalAlpha = 0.35;
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.beginPath();
    ctx.moveTo(cx - dx * 12, cy - dy * 12);
    ctx.lineTo(cx + dx * 12, cy + dy * 12);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(cx + dx * 14, cy + dy * 14);
    ctx.lineTo(cx + dx * 7 - dy * 4, cy + dy * 7 + dx * 4);
    ctx.lineTo(cx + dx * 7 + dy * 4, cy + dy * 7 - dx * 4);
    ctx.closePath();
    ctx.fill();
    ctx.font = `700 10px ${th.fontFamily}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('N', cx + dx * 25, cy + dy * 25);
  });

  // ---- interaction -------------------------------------------------------------------------------
  let drag: { x: number; y: number; cam: Camera; pan: boolean; moved: boolean } | null = null;
  let dragging = $state(false); // template-facing mirror of drag?.moved
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);

  function pos(e: MouseEvent) {
    const r = canvas!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as const;
  }
  function down(e: PointerEvent) {
    if (!v3.cam) return;
    const [x, y] = pos(e);
    drag = { x, y, cam: { ...v3.cam }, pan: e.button === 2 || e.button === 1 || e.shiftKey, moved: false };
    canvas!.setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent) {
    const [x, y] = pos(e);
    if (drag) {
      const dx = x - drag.x;
      const dy = y - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = dragging = true;
      if (!drag.moved) return;
      tip = null;
      poke();
      const c = drag.cam;
      if (drag.pan) {
        const F = frame(c, W, H);
        const k = c.dist / F.focal;
        v3.cam = { ...c, tx: c.tx - (F.r[0] * dx - F.u[0] * dy) * k, ty: c.ty - (F.r[1] * dx - F.u[1] * dy) * k, tz: c.tz - (F.r[2] * dx - F.u[2] * dy) * k };
      } else {
        v3.cam = { ...c, az: c.az + dx * 0.008, el: Math.max(-0.2, Math.min(1.55, c.el + dy * 0.008)) };
      }
      return;
    }
    hover(x, y);
  }
  function up(e: PointerEvent) {
    const d = drag;
    drag = null;
    dragging = false;
    if (!d || d.moved) return;
    const [x, y] = pos(e);
    const hit = pickCell(x, y);
    if (hit) {
      app.cell = { i: hit.i, j: hit.j, k: hit.k };
      app.well = null;
    }
  }
  function pickCell(x: number, y: number) {
    const g = geoQ.data;
    if (!g) return null;
    const px = Math.round(x * lastQ);
    const py = Math.round(y * lastQ);
    if (px < 0 || py < 0 || px >= raster.w || py >= raster.h) return null;
    const id = raster.id[py * raster.w + px];
    if (!id) return null;
    const q = id - 1;
    const gi = g.cell[q];
    const nxy = g.nx * g.ny;
    const k = Math.floor(gi / nxy);
    const r = gi - k * nxy;
    const j = Math.floor(r / g.nx);
    return { q, i: r - j * g.nx, j, k };
  }
  let hoverRaf = 0;
  function hover(x: number, y: number) {
    cancelAnimationFrame(hoverRaf);
    hoverRaf = requestAnimationFrame(() => {
      const h = pickCell(x, y);
      const v = valQ.data;
      if (!h || !v) return void (tip = null);
      tip = {
        x, y, title: `Cell ${h.i + 1}, ${h.j + 1}, ${h.k + 1}`,
        rows: [
          { label: app.propInfo?.label ?? app.prop, value: `${fmt.num(v.values[h.q])} ${v.unit ?? ''}` },
          ...(s.zones.length ? [{ label: 'Zone', value: s.zones.find((z) => h.k >= z.k0 && h.k <= z.k1)?.name ?? '–' }] : []),
        ],
      };
    });
  }
  function wheel(e: WheelEvent) {
    if (!v3.cam) return;
    e.preventDefault();
    poke();
    v3.cam = { ...v3.cam, dist: v3.cam.dist * Math.exp(e.deltaY * 0.0012) };
  }
  function fit() {
    poke();
    v3.cam = fitCam();
  }
  const VEX = [1, 2, 3, 5, 10, 20];
  const showInspector = $derived(!!app.cell || !!app.well);
  const thrStep = $derived((dom[1] - dom[0]) / 200 || 0.001);
</script>

<div class="v3">
  <div class="stage" bind:clientWidth={W} bind:clientHeight={H}>
    <canvas bind:this={canvas} onpointerdown={down} onpointermove={move} onpointerup={up} onwheel={wheel}
      onpointerleave={() => (tip = null)} ondblclick={fit} oncontextmenu={(e) => e.preventDefault()}></canvas>
    {#if tip && !dragging}<Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />{/if}
    {#if app.isDynamic && app.date}<div class="stamp">{app.date}</div>{/if}

    <div class="panel">
      <div class="prow"><span class="pl">I</span>
        <RangeSlider label="I" hideLabel width="100%" min={1} max={s.grid.nx} step={1} bind:value={v3.i} />
      </div>
      <div class="prow"><span class="pl">J</span>
        <RangeSlider label="J" hideLabel width="100%" min={1} max={s.grid.ny} step={1} bind:value={v3.j} />
      </div>
      <div class="note">K from the layer range above</div>
      <div class="sep"></div>
      <Toggle label="Only cells in a value range" bind:checked={v3.filter} />
      {#if v3.filter && v3.range && !integer}
        <RangeSlider label="Range" hideLabel width="100%" min={dom[0]} max={dom[1]} step={thrStep} bind:value={v3.range} format={(v) => fmt.num(v)} />
      {/if}
      <div class="sep"></div>
      <label class="ve">Vertical exaggeration
        <select bind:value={v3.vex} onchange={() => (v3.cam = fitCam())}>
          {#each VEX as x (x)}<option value={x}>{x}×</option>{/each}
        </select>
      </label>
      <Toggle label="Cell edges" bind:checked={v3.edges} />
      <Toggle label="Wells" bind:checked={v3.wells} />
      <Toggle label="Well names" bind:checked={v3.names} />
    </div>

    <div class="tools">
      <button class="tbtn" title="Fit (double-click)" aria-label="Fit" onclick={fit}><Icon name="expand" size={16} /></button>
    </div>
    <div class="meta">{fmt.int(geoQ.data?.n ?? 0)} faces · {renderMs.toFixed(0)} ms · CPU</div>
    {#if geoQ.error}<div class="err">{geoQ.error}</div>{/if}
    <ColorBar title={(app.propInfo?.label ?? app.prop) + (diff ? (app.compare === 'run' ? ' · A − B' : ' · Δt') : '')}
      stale={valQ.stale || geoQ.stale} {integer} cmap={cmapName} {dom} unit={valQ.data?.unit ?? ''} />
  </div>
  {#if showInspector}
    <Inspector />
  {/if}
</div>

<style>
  .v3 { display: flex; height: 100%; }
  .stage { position: relative; flex: 1; min-width: 0; overflow: hidden; background: var(--page); }
  canvas { display: block; touch-action: none; cursor: grab; }
  canvas:active { cursor: grabbing; }
  .stamp {
    position: absolute;
    top: 10px;
    left: 14px;
    font-size: 20px;
    font-weight: 600;
    opacity: 0.85;
    pointer-events: none;
    font-variant-numeric: tabular-nums;
    text-shadow: 0 0 6px var(--page);
  }
  .panel {
    position: absolute;
    top: 48px;
    left: 12px;
    width: 236px;
    padding: 10px;
    display: flex;
    flex-direction: column;
    gap: 7px;
    background: color-mix(in srgb, var(--surface) 90%, transparent);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-size: 12px;
  }
  .prow { display: flex; align-items: center; gap: 8px; }
  .prow :global(> :last-child) { flex: 1; }
  .pl { width: 10px; color: var(--ink-2); font-weight: 600; }
  .note { font-size: 11px; color: var(--ink-3); }
  .sep { height: 1px; background: var(--border); margin: 2px 0; }
  .ve { display: flex; justify-content: space-between; align-items: center; color: var(--ink-2); }
  .ve select { font: inherit; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: 4px; padding: 2px 4px; }
  .tools { position: absolute; top: 10px; right: 10px; display: flex; gap: 4px; }
  .tbtn {
    width: 30px;
    height: 30px;
    display: grid;
    place-items: center;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink-2);
    cursor: pointer;
  }
  .meta { position: absolute; right: 14px; bottom: 10px; font-size: 11px; color: var(--ink-3); pointer-events: none; }
  .err { position: absolute; top: 48px; left: 270px; color: var(--danger, #e66); font-size: 12px; }
</style>
