<!--
  Map view: a layer (or a layer range, aggregated) of a grid property at the time bar's step,
  wells on top. Drag to pan, wheel to zoom, double-click to fit. Click a cell for its history,
  a well for its rates. A − B and Δt from the context bar show differences.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { MapGeometry, MapRange, MapValues, WellsResponse, WellInfo } from '$lib/api/types';
  import { chartTheme, colormap, defaultColormap, gradientCss, COLORMAPS } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { valueImage, quadPaths, setAffine, setLocal, toScreen, toLocal, locate, niceLength, type View } from './mapDraw';
  import Inspector from './Inspector.svelte';

  let wrap = $state<HTMLDivElement>();
  let canvas = $state<HTMLCanvasElement>();
  let W = $state(800);
  let H = $state(600);
  let view = $state<View | null>(null);
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);
  let showWells = $state(true);
  let showLabels = $state(true);
  let bubbles = $state<'none' | 'WOPT' | 'WOPR' | 'WWCT' | 'WWIR' | 'WGOR'>('none');
  let showGrid = $state(false);
  let menu = $state<'none' | 'cmap' | 'opts'>('none');

  const s = $derived(app.summary!);
  const kmid = $derived(Math.round((app.k0 + app.k1) / 2));
  const geo = createQuery<MapGeometry>(() => ({ method: 'map_geometry', params: { k: s.grid.verticalPillars ? null : kmid } }));
  const valParams = $derived({
    prop: app.prop,
    k0: app.k0,
    k1: app.k1,
    run: app.runA,
    agg: app.agg,
    ...app.diffParams,
  });
  const vals = createQuery<MapValues>(() => ({ method: 'map_values', params: { ...valParams, step: app.isDynamic ? app.step : 0 } }), {
    debounceMs: 0,
  });
  const range = createQuery<MapRange>(() => ({ method: 'map_range', params: valParams }));
  const wellsQ = createQuery<WellsResponse>(() => (app.runA ? { method: 'wells', params: { run: app.runA } } : null));
  const bubQ = createQuery<{ wells: string[]; values: Float32Array; max: number | null; unit: string }>(() =>
    bubbles !== 'none' && app.runA ? { method: 'well_values', params: { vector: bubbles, step: app.step, run: app.runA } } : null,
  );

  // prefetch the next step while playing (the engine caches it)
  $effect(() => {
    if (!app.playing || !app.isDynamic) return;
    const next = Math.min(app.nsteps - 1, app.step + 1);
    void import('$lib/api/client').then(({ call }) => call('map_values', { ...valParams, step: next }).catch(() => {}));
  });

  const diff = $derived(!!app.diffParams.diff);
  const cmapName = $derived(app.colormap ?? defaultColormap(app.prop, diff));
  const integer = $derived(vals.data?.integer ?? false);
  const dom = $derived.by((): [number, number] => {
    if (app.lockedRange) return app.lockedRange;
    const r = range.data;
    if (r && r.min !== null && r.max !== null) return [r.min, r.max];
    const st = vals.data?.stats;
    return [st?.min ?? 0, st?.max ?? 1];
  });
  const colorSpec = $derived({ lut: colormap(cmapName), lo: dom[0], hi: dom[1], integer });

  const affLocal = $derived.by(() => {
    const g = geo.data;
    if (!g?.affine) return null;
    const [ox, oy, ax, ay, bx, by] = g.affine;
    return [ox - g.origin[0], oy - g.origin[1], ax, ay, bx, by];
  });

  // fit when geometry first arrives or the window size changes a lot
  function fit() {
    const g = geo.data;
    if (!g) return;
    const p = g.pillars;
    let x0 = Infinity,
      x1 = -Infinity,
      y0 = Infinity,
      y1 = -Infinity;
    for (let i = 0; i < p.length; i += 2) {
      if (p[i] < x0) x0 = p[i];
      if (p[i] > x1) x1 = p[i];
      if (p[i + 1] < y0) y0 = p[i + 1];
      if (p[i + 1] > y1) y1 = p[i + 1];
    }
    const sc = Math.min((W - 60) / (x1 - x0 || 1), (H - 60) / (y1 - y0 || 1));
    view = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, s: sc, w: W, h: H };
  }
  $effect(() => {
    if (geo.data && !view) fit();
  });
  $effect(() => {
    if (view && (view.w !== W || view.h !== H)) view = { ...view, w: W, h: H };
  });

  // cached raster (affine) or paths (general) per data change
  const layer = $derived.by(() => {
    const g = geo.data;
    const v = vals.data;
    if (!g || !v) return null;
    if (affLocal) return { img: valueImage(v.values, g.nx, g.ny, colorSpec), paths: null };
    return { img: null, paths: quadPaths(v.values, g.pillars, g.nx, g.ny, colorSpec) };
  });

  const wells = $derived(wellsQ.data?.wells ?? []);
  const bubbleOf = $derived.by(() => {
    const b = bubQ.data;
    const m = new Map<string, number>();
    if (!b) return m;
    b.wells.forEach((w, i) => m.set(w, b.values[i]));
    return m;
  });

  function wellColor(w: WellInfo, th: ReturnType<typeof chartTheme>) {
    return w.type === 'prod' ? th.cat[5] : w.type === 'winj' ? th.cat[0] : w.type === 'ginj' ? th.cat[7] : th.other;
  }

  $effect(() => {
    const c = canvas;
    const v = view;
    if (!c || !v) return;
    const th = chartTheme();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    const pw = Math.round(W * dpr);
    const ph = Math.round(H * dpr);
    if (c.width !== pw) c.width = pw;
    if (c.height !== ph) c.height = ph;
    c.style.width = `${W}px`;
    c.style.height = `${H}px`;
    const ctx = c.getContext('2d')!;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, pw, ph);
    const L = layer;
    const g = geo.data;
    if (L && g) {
      if (L.img && affLocal) {
        setAffine(ctx, v, affLocal, dpr);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(L.img, 0, 0);
      } else if (L.paths) {
        setLocal(ctx, v, dpr);
        for (const [col, p] of L.paths) {
          ctx.fillStyle = col;
          ctx.fill(p);
          ctx.strokeStyle = col; // close hairline gaps between quads
          ctx.lineWidth = 0.6 / v.s;
          ctx.stroke(p);
        }
      }
      // cell lines when zoomed in
      const cellPx = affLocal ? Math.hypot(affLocal[2], affLocal[3]) * v.s : 0;
      if (showGrid || cellPx > 14) {
        setLocal(ctx, v, dpr);
        ctx.strokeStyle = th.mode === 'dark' ? 'rgba(0,0,0,0.35)' : 'rgba(0,0,0,0.18)';
        ctx.lineWidth = 1 / v.s;
        const p = g.pillars;
        const nx = g.nx;
        const ny = g.ny;
        ctx.beginPath();
        for (let j = 0; j <= ny; j++)
          for (let i = 0; i <= nx; i++) {
            const o = (j * (nx + 1) + i) * 2;
            if (i === 0) ctx.moveTo(p[o], p[o + 1]);
            else ctx.lineTo(p[o], p[o + 1]);
          }
        for (let i = 0; i <= nx; i++)
          for (let j = 0; j <= ny; j++) {
            const o = (j * (nx + 1) + i) * 2;
            if (j === 0) ctx.moveTo(p[o], p[o + 1]);
            else ctx.lineTo(p[o], p[o + 1]);
          }
        ctx.stroke();
      }
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    // selected cell outline
    if (app.cell && g) {
      const { i, j } = app.cell;
      const p = g.pillars;
      const q = [
        [i, j],
        [i + 1, j],
        [i + 1, j + 1],
        [i, j + 1],
      ].map(([a, b]) => toScreen(v, p[(b * (g.nx + 1) + a) * 2], p[(b * (g.nx + 1) + a) * 2 + 1]));
      ctx.beginPath();
      q.forEach(([x, y], n) => (n ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath();
      ctx.strokeStyle = th.ink;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    // wells
    if (showWells) {
      const bmax = bubQ.data?.max ?? 0;
      ctx.font = `11px ${th.fontFamily}`;
      for (const w of wells) {
        const exists = w.exists[app.step] === 1;
        if (!exists && app.step < w.first) continue;
        const open = w.open[app.step] === 1;
        const col = wellColor(w, th);
        const sel = app.well === w.name;
        const path = w.path;
        const n = path.length / 3;
        if (n > 1 && w.kind !== 'vertical') {
          ctx.beginPath();
          for (let a = 0; a < n; a++) {
            const [x, y] = toScreen(v, path[a * 3], path[a * 3 + 1]);
            if (a) ctx.lineTo(x, y);
            else ctx.moveTo(x, y);
          }
          ctx.strokeStyle = th.surface;
          ctx.lineWidth = sel ? 5 : 3.5;
          ctx.stroke();
          ctx.strokeStyle = col;
          ctx.lineWidth = sel ? 3 : 1.6;
          ctx.stroke();
        }
        const [hx, hy] = toScreen(v, w.head[0], w.head[1]);
        const bv = bubbleOf.get(w.name);
        if (bubbles !== 'none' && bv !== undefined && Number.isFinite(bv) && bmax > 0) {
          const rr = bubbles === 'WWCT' ? 4 + 18 * Math.min(1, bv) : 3 + 26 * Math.sqrt(Math.max(0, bv) / bmax);
          ctx.beginPath();
          ctx.arc(hx, hy, rr, 0, Math.PI * 2);
          ctx.fillStyle = col;
          ctx.globalAlpha = 0.35;
          ctx.fill();
          ctx.globalAlpha = 1;
          ctx.strokeStyle = col;
          ctx.lineWidth = 1;
          ctx.stroke();
        }
        const r = sel ? 6 : 4.5;
        ctx.beginPath();
        if (w.type === 'prod') ctx.arc(hx, hy, r, 0, Math.PI * 2);
        else {
          ctx.moveTo(hx, hy - r - 1.5);
          ctx.lineTo(hx + r + 1, hy + r);
          ctx.lineTo(hx - r - 1, hy + r);
          ctx.closePath();
        }
        ctx.lineWidth = 2;
        ctx.strokeStyle = th.surface;
        ctx.stroke();
        if (open) {
          ctx.fillStyle = col;
          ctx.fill();
        } else {
          ctx.fillStyle = th.surface;
          ctx.fill();
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = col;
          ctx.stroke();
        }
        if (showLabels && (v.s * 1000 > 60 || sel)) {
          ctx.fillStyle = th.ink;
          ctx.strokeStyle = th.surface;
          ctx.lineWidth = 3;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.strokeText(w.name, hx + r + 4, hy);
          ctx.fillText(w.name, hx + r + 4, hy);
        }
      }
    }
  });

  // ---- interaction --------------------------------------------------------------------------
  let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null;
  function wheel(e: WheelEvent) {
    if (!view) return;
    e.preventDefault();
    const r = canvas!.getBoundingClientRect();
    const sx = e.clientX - r.left;
    const sy = e.clientY - r.top;
    const [lx, ly] = toLocal(view, sx, sy);
    const f = Math.exp(-e.deltaY * 0.0015);
    const s2 = Math.min(5, Math.max(1e-4, view.s * f));
    // keep the point under the cursor fixed
    view = { ...view, s: s2, cx: lx - (sx - W / 2) / s2, cy: ly + (sy - H / 2) / s2 };
  }
  function down(e: PointerEvent) {
    if (!view) return;
    drag = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, moved: false };
    canvas!.setPointerCapture(e.pointerId);
    menu = 'none';
  }
  function nearWell(sx: number, sy: number): WellInfo | null {
    if (!view || !showWells) return null;
    let best: WellInfo | null = null;
    let bd = 100;
    for (const w of wells) {
      if (app.step < w.first) continue;
      const [hx, hy] = toScreen(view, w.head[0], w.head[1]);
      const d = (hx - sx) ** 2 + (hy - sy) ** 2;
      if (d < bd) (bd = d), (best = w);
    }
    return best;
  }
  function move(e: PointerEvent) {
    if (!view) return;
    const r = canvas!.getBoundingClientRect();
    const sx = e.clientX - r.left;
    const sy = e.clientY - r.top;
    if (drag) {
      const dx = e.clientX - drag.x;
      const dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.moved) {
        view = { ...view, cx: drag.cx - dx / view.s, cy: drag.cy + dy / view.s };
        tip = null;
        return;
      }
    }
    const g = geo.data;
    const v = vals.data;
    if (!g || !v) return;
    const w = nearWell(sx, sy);
    const [lx, ly] = toLocal(view, sx, sy);
    const ij = locate(lx, ly, g.pillars, g.nx, g.ny, affLocal);
    const rows: TipRow[] = [];
    let title = '';
    if (ij) {
      const val = v.values[ij[1] * g.nx + ij[0]];
      if (Number.isFinite(val)) {
        title = `Cell ${ij[0] + 1}, ${ij[1] + 1}`;
        rows.push({ label: (app.propInfo?.label ?? app.prop) + (diff ? ' Δ' : ''), value: `${fmt.num(val)} ${v.unit}` });
      }
    }
    if (w) {
      title = w.name;
      rows.unshift({ label: w.type === 'prod' ? 'Producer' : 'Injector', value: `${w.kind}${w.open[app.step] ? '' : ' · shut'}` });
      const bv = bubbleOf.get(w.name);
      if (bubbles !== 'none' && bv !== undefined) rows.push({ label: bubbles, value: `${fmt.num(bv)} ${bubQ.data?.unit ?? ''}` });
    }
    tip = title ? { x: sx, y: sy, title, rows } : null;
  }
  function up(e: PointerEvent) {
    const was = drag;
    drag = null;
    if (!was || was.moved || !view) return;
    const r = canvas!.getBoundingClientRect();
    const sx = e.clientX - r.left;
    const sy = e.clientY - r.top;
    const w = nearWell(sx, sy);
    if (w) {
      app.well = app.well === w.name ? null : w.name;
      return;
    }
    const g = geo.data;
    if (!g) return;
    const [lx, ly] = toLocal(view, sx, sy);
    const ij = locate(lx, ly, g.pillars, g.nx, g.ny, affLocal);
    const val = ij && vals.data ? vals.data.values[ij[1] * g.nx + ij[0]] : NaN;
    app.cell = ij && Number.isFinite(val) ? { i: ij[0], j: ij[1], k: null } : null;
  }

  const scale = $derived.by(() => {
    if (!view) return null;
    const len = niceLength(120 / view.s);
    return { len, px: len * view.s };
  });
  const showInspector = $derived(!!app.cell || !!app.well);
  const dateLabel = $derived(app.isDynamic ? app.date : null);
</script>

<div class="mapview">
  <div class="stage" bind:this={wrap} bind:clientWidth={W} bind:clientHeight={H}>
    <canvas bind:this={canvas} onwheel={wheel} onpointerdown={down} onpointermove={move} onpointerup={up}
      onpointerleave={() => (tip = null)} ondblclick={fit}></canvas>
    {#if tip}<Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />{/if}

    <!-- colour bar -->
    <div class="cbar">
      <div class="cbtitle">
        <span>{app.propInfo?.label ?? app.prop}{diff ? (app.compare === 'run' ? ' · A − B' : ' · Δt') : ''}</span>
        {#if vals.data?.agg && app.k0 !== app.k1}<span class="agg">{vals.data.agg}</span>{/if}
        {#if vals.stale}<span class="dot" title="updating"></span>{/if}
      </div>
      {#if !integer}
        <button class="grad" style:background={gradientCss(cmapName)} title="Colour map" aria-label="Colour map"
          onclick={() => (menu = menu === 'cmap' ? 'none' : 'cmap')}></button>
        <div class="cblab">
          <span>{fmt.num(dom[0])}</span>
          <button class="lock" class:on={!!app.lockedRange} title={app.lockedRange ? 'Range locked (click to release)' : 'Lock this range'}
            onclick={() => (app.lockedRange = app.lockedRange ? null : [dom[0], dom[1]])}>
            <Icon name={app.lockedRange ? 'lock' : 'unlock'} size={12} />
          </button>
          <span>{fmt.num(dom[1])} {vals.data?.unit ?? ''}</span>
        </div>
      {:else}
        <div class="cblab"><span>regions coloured by value</span></div>
      {/if}
      {#if menu === 'cmap'}
        <div class="pop cmaps">
          {#each COLORMAPS as m (m)}
            <button class:on={m === cmapName} onclick={() => ((app.colormap = m), (menu = 'none'))}>
              <span class="sw" style:background={gradientCss(m, 8)}></span>{m}
            </button>
          {/each}
          <button onclick={() => ((app.colormap = null), (menu = 'none'))}>default</button>
        </div>
      {/if}
    </div>

    {#if dateLabel}<div class="stamp">{dateLabel}</div>{/if}

    {#if scale}
      <div class="scale"><div class="sb" style:width="{scale.px}px"></div><span>{fmt.metres(scale.len)}</span></div>
    {/if}

    <div class="tools">
      <button class="tbtn" title="Map options" aria-label="Map options" onclick={() => (menu = menu === 'opts' ? 'none' : 'opts')}>
        <Icon name="layers" size={16} />
      </button>
      <button class="tbtn" title="Fit (double-click)" aria-label="Fit" onclick={fit}><Icon name="expand" size={16} /></button>
      {#if menu === 'opts'}
        <div class="pop opts">
          <label><input type="checkbox" bind:checked={showWells} /> Wells</label>
          <label><input type="checkbox" bind:checked={showLabels} /> Names</label>
          <label><input type="checkbox" bind:checked={showGrid} /> Cell edges</label>
          <div class="sep"></div>
          <span class="h">Bubbles</span>
          {#each [['none', 'None'], ['WOPT', 'Cum. oil'], ['WOPR', 'Oil rate'], ['WWCT', 'Water cut'], ['WGOR', 'GOR'], ['WWIR', 'Water inj. rate']] as [v, l] (v)}
            <label><input type="radio" name="bub" value={v} bind:group={bubbles} /> {l}</label>
          {/each}
          <div class="sep"></div>
          <span class="h">Layer aggregate</span>
          <select bind:value={app.agg} aria-label="Aggregate">
            <option value={null}>auto</option>
            <option value="mean">pore-volume mean</option>
            <option value="sum">sum</option>
            <option value="max">max</option>
            <option value="min">min</option>
            <option value="top">top cell</option>
            <option value="bottom">bottom cell</option>
          </select>
        </div>
      {/if}
    </div>
  </div>
  {#if showInspector}
    <Inspector />
  {/if}
</div>

<style>
  .mapview { display: flex; height: 100%; }
  .stage { position: relative; flex: 1; min-width: 0; overflow: hidden; background: var(--page); }
  canvas { display: block; touch-action: none; cursor: grab; }
  canvas:active { cursor: grabbing; }
  .cbar {
    position: absolute;
    left: 12px;
    bottom: 12px;
    width: 230px;
    padding: 7px 9px;
    background: color-mix(in srgb, var(--surface) 88%, transparent);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-size: 11px;
  }
  .cbtitle { display: flex; gap: 6px; align-items: center; margin-bottom: 4px; font-weight: 600; }
  .agg { font-weight: 400; color: var(--ink-2); }
  .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
  .grad { display: block; width: 100%; height: 10px; border-radius: 3px; border: 0; padding: 0; cursor: pointer; }
  .cblab { display: flex; justify-content: space-between; align-items: center; color: var(--ink-2); margin-top: 3px; font-variant-numeric: tabular-nums; }
  .lock { border: 0; background: transparent; color: var(--ink-3); cursor: pointer; padding: 0 2px; display: grid; }
  .lock.on { color: var(--accent-ink); }
  .stamp {
    position: absolute;
    top: 10px;
    left: 14px;
    font-size: 20px;
    font-weight: 600;
    color: var(--ink);
    opacity: 0.85;
    pointer-events: none;
    font-variant-numeric: tabular-nums;
    text-shadow: 0 0 6px var(--page);
  }
  .scale { position: absolute; right: 14px; bottom: 14px; display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--ink-2); pointer-events: none; }
  .sb { height: 5px; border: 1.5px solid var(--ink-2); border-top: 0; }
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
  .tbtn:hover { color: var(--ink); }
  .pop {
    position: absolute;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
    padding: 8px;
    z-index: 20;
    font-size: 12px;
  }
  .opts { top: 36px; right: 0; width: 190px; display: flex; flex-direction: column; gap: 4px; }
  .opts label { display: flex; gap: 6px; align-items: center; cursor: pointer; }
  .opts .h { color: var(--ink-2); font-size: 11px; margin-top: 2px; }
  .opts select { font: inherit; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: 4px; }
  .sep { height: 1px; background: var(--border); margin: 4px 0; }
  .cmaps { bottom: 64px; left: 0; display: flex; flex-direction: column; gap: 2px; width: 170px; }
  .cmaps button {
    display: flex;
    align-items: center;
    gap: 8px;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    padding: 3px 4px;
    border-radius: 4px;
    cursor: pointer;
    text-align: left;
  }
  .cmaps button:hover, .cmaps button.on { background: var(--surface-hover); }
  .sw { width: 60px; height: 8px; border-radius: 2px; }
</style>
