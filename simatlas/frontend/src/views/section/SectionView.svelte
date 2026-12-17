<!--
  Cross section: depth against distance along a grid row / column, a line drawn on the map or a
  chain of wells. Cells are drawn as they are in the grid (faults, pinch-outs), coloured by the
  property at the time bar's step. Wells near the section are projected onto it.
  Wheel zooms, drag pans, double-click fits; click a cell for its history.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { MapRange, SectionGeometry, SectionValues } from '$lib/api/types';
  import { chartTheme, colormap, defaultColormap, categoricalRgb } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import ColorBar from '$lib/charts/ColorBar.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import Inspector from '../map/Inspector.svelte';
  import MiniMap from './MiniMap.svelte';
  import { sec } from './sectionState.svelte';

  const s = $derived(app.summary!);
  const pathP = $derived(sec.params);
  const geoQ = createQuery<SectionGeometry>(() => (pathP ? { method: 'section_geometry', params: pathP } : null));
  const valP = $derived(pathP ? { ...pathP, prop: app.prop, ...app.diffParams } : null);
  const valQ = createQuery<SectionValues>(() => (valP ? { method: 'section_values', params: { ...valP, step: app.isDynamic ? app.step : 0 } } : null), {
    debounceMs: 0,
  });
  const rangeQ = createQuery<MapRange>(() => (valP ? { method: 'section_range', params: valP } : null));
  $effect(() => {
    if (!app.playing || !app.isDynamic || !valP) return;
    const next = Math.min(app.nsteps - 1, app.step + 1);
    void import('$lib/api/client').then(({ call }) => call('section_values', { ...valP, step: next }).catch(() => {}));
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

  // ---- plot frame and view ------------------------------------------------------------------
  let canvas = $state<HTMLCanvasElement>();
  let W = $state(900);
  let H = $state(600);
  const M = { l: 58, t: 50, r: 14, b: 30 };
  const pw = $derived(Math.max(10, W - M.l - M.r));
  const ph = $derived(Math.max(10, H - M.t - M.b));
  interface SView { d0: number; z0: number; sx: number; sz: number }
  let view = $state<SView | null>(null);

  function fitView(): SView | null {
    const g = geoQ.data;
    if (!g || !g.S) return null;
    const pad = (g.zmax - g.zmin) * 0.05 || 5;
    const z0 = g.zmin - pad;
    const dz = g.zmax - g.zmin + 2 * pad;
    let sx = pw / (g.length || 1);
    let sz = sec.vex ? sx * sec.vex : ph / dz;
    if (dz * sz > ph) {
      const f = ph / (dz * sz);
      sx *= f;
      sz *= f;
    }
    if (pw / sx < g.length * 1.03) sx = pw / (g.length * 1.03); // a little room for wells at the ends
    if (!sec.vex) sz = Math.min(sz, ph / dz);
    const d0 = -(pw / sx - g.length) / 2;
    return { d0, z0, sx, sz };
  }
  $effect(() => {
    void geoQ.data;
    void sec.vex;
    void pw;
    void ph;
    view = fitView();
  });

  const X = (v: SView, d: number) => M.l + (d - v.d0) * v.sx;
  const Y = (v: SView, z: number) => M.t + (z - v.z0) * v.sz;

  // ---- cell paths (data coordinates), per colour bin, inside / outside the layer range ------------
  const cells = $derived.by(() => {
    const g = geoQ.data;
    const vv = valQ.data;
    if (!g || !vv || vv.values.length !== g.nz * g.S) return null;
    const lut = colormap(cmapName);
    const [lo, hi] = dom;
    const bins = new Map<string, { inside: Path2D; outside: Path2D }>();
    const S = g.S;
    for (let k = 0; k < g.nz; k++) {
      const inRange = k >= app.k0 && k <= app.k1;
      for (let si = 0; si < S; si++) {
        const v = vv.values[k * S + si];
        if (!Number.isFinite(v)) continue;
        let key: string;
        if (integer) {
          const [r, gg, b] = categoricalRgb(v);
          key = `rgb(${r},${gg},${b})`;
        } else {
          const t = Math.max(0, Math.min(63, Math.floor(((v - lo) / (hi - lo || 1)) * 64)));
          const i = Math.min(255, Math.round((t / 63) * 255)) * 3;
          key = `rgb(${lut[i]},${lut[i + 1]},${lut[i + 2]})`;
        }
        let b = bins.get(key);
        if (!b) bins.set(key, (b = { inside: new Path2D(), outside: new Path2D() }));
        const p = inRange ? b.inside : b.outside;
        const o = k * S + si;
        p.moveTo(g.d0[si], g.zt0[o]);
        p.lineTo(g.d1[si], g.zt1[o]);
        p.lineTo(g.d1[si], g.zb1[o]);
        p.lineTo(g.d0[si], g.zb0[o]);
        p.closePath();
      }
    }
    return bins;
  });
  const edges = $derived.by(() => {
    const g = geoQ.data;
    if (!g) return null;
    const layer = new Path2D();
    const zoneTops = new Path2D();
    const tops = new Set(g.zones.filter((z) => z.k0 > 0).map((z) => z.k0));
    const S = g.S;
    for (let k = 0; k < g.nz; k++)
      for (let si = 0; si < S; si++) {
        const o = k * S + si;
        if (!g.active[o]) continue;
        const p = tops.has(k) ? zoneTops : layer;
        p.moveTo(g.d0[si], g.zt0[o]);
        p.lineTo(g.d1[si], g.zt1[o]);
      }
    return { layer, zoneTops };
  });

  // ---- drawing ----------------------------------------------------------------------------
  function wellColor(type: string, th: ReturnType<typeof chartTheme>) {
    return type === 'prod' ? th.cat[5] : type === 'winj' ? th.cat[0] : type === 'ginj' ? th.cat[7] : th.other;
  }

  $effect(() => {
    const c = canvas;
    const v = view;
    const g = geoQ.data;
    if (!c || !v || !g) return;
    const th = chartTheme();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    const cw = Math.round(W * dpr);
    const chh = Math.round(H * dpr);
    if (c.width !== cw) c.width = cw;
    if (c.height !== chh) c.height = chh;
    c.style.width = `${W}px`;
    c.style.height = `${H}px`;
    const ctx = c.getContext('2d')!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const m = new DOMMatrix([v.sx, 0, 0, v.sz, M.l - v.d0 * v.sx, M.t - v.z0 * v.sz]);
    const xform = (p: Path2D) => {
      const q = new Path2D();
      q.addPath(p, m);
      return q;
    };
    // axes grid
    const xs = scaleLinear().domain([v.d0, v.d0 + pw / v.sx]).range([M.l, M.l + pw]);
    const ys = scaleLinear().domain([v.z0, v.z0 + ph / v.sz]).range([M.t, M.t + ph]);
    ctx.strokeStyle = th.grid;
    ctx.lineWidth = 1;
    ctx.font = `10.5px ${th.fontFamily}`;
    ctx.fillStyle = th.ink3;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (const z of ys.ticks(Math.max(3, Math.round(ph / 60)))) {
      const y = Math.round(ys(z)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(M.l, y);
      ctx.lineTo(M.l + pw, y);
      ctx.stroke();
      ctx.fillText(fmt.int(z), M.l - 6, y);
    }
    const km = g.length > 3000;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const d of xs.ticks(Math.max(3, Math.round(pw / 110)))) {
      const x = Math.round(xs(d)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, M.t);
      ctx.lineTo(x, M.t + ph);
      ctx.stroke();
      ctx.fillText(km ? `${fmt.num(d / 1000)} km` : `${fmt.int(d)} m`, x, M.t + ph + 6);
    }
    ctx.save();
    ctx.translate(14, M.t + ph / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('Depth (m)', 0, 0);
    ctx.restore();

    ctx.save();
    ctx.beginPath();
    ctx.rect(M.l, M.t, pw, ph);
    ctx.clip();
    // cells
    if (cells) {
      for (const pass of ['outside', 'inside'] as const) {
        ctx.globalAlpha = pass === 'outside' ? 0.28 : 1;
        for (const [color, b] of cells) {
          const q = xform(b[pass]);
          ctx.fillStyle = color;
          ctx.strokeStyle = color;
          ctx.lineWidth = 0.6;
          ctx.fill(q);
          ctx.stroke(q); // closes anti-aliasing seams between neighbouring bins
        }
      }
      ctx.globalAlpha = 1;
    }
    // layer and zone boundaries
    if (edges) {
      const cellPx = ((g.zmax - g.zmin) / Math.max(1, g.nz)) * v.sz;
      if (sec.layers && cellPx > 4) {
        ctx.strokeStyle = th.page;
        ctx.globalAlpha = Math.min(0.35, (cellPx - 4) / 20 + 0.12);
        ctx.lineWidth = 0.6;
        ctx.stroke(xform(edges.layer));
        ctx.globalAlpha = 1;
      }
      ctx.strokeStyle = th.ink;
      ctx.globalAlpha = 0.55;
      ctx.lineWidth = 1.2;
      ctx.stroke(xform(edges.zoneTops));
      ctx.globalAlpha = 1;
    }
    // bends of the section line
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = th.ink3;
    ctx.lineWidth = 1;
    for (let i = 1; i < g.vertices.length - 1; i++) {
      const x = Math.round(X(v, g.vertices[i])) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, M.t);
      ctx.lineTo(x, M.t + ph);
      ctx.stroke();
    }
    ctx.setLineDash([]);
    // wells
    if (sec.showWells) {
      for (const w of g.wells) {
        const col = wellColor(w.type, th);
        const n = w.d.length;
        if (!n) continue;
        const x0 = X(v, w.d[0]);
        const y0 = Y(v, w.z[0]);
        ctx.strokeStyle = col;
        ctx.globalAlpha = 0.45;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x0, M.t);
        ctx.lineTo(x0, y0);
        ctx.stroke();
        ctx.globalAlpha = 1;
        for (let i = 1; i < n; i++) {
          const near = w.near[i] && w.near[i - 1];
          ctx.globalAlpha = near ? 1 : 0.4;
          ctx.setLineDash(near ? [] : [4, 3]);
          ctx.strokeStyle = th.page;
          ctx.lineWidth = 5;
          ctx.beginPath();
          ctx.moveTo(X(v, w.d[i - 1]), Y(v, w.z[i - 1]));
          ctx.lineTo(X(v, w.d[i]), Y(v, w.z[i]));
          ctx.stroke();
          ctx.strokeStyle = col;
          ctx.lineWidth = 2.5;
          ctx.stroke();
        }
        ctx.setLineDash([]);
        for (let i = 0; i < n; i++) {
          ctx.globalAlpha = w.near[i] ? 1 : 0.4;
          ctx.fillStyle = col;
          ctx.strokeStyle = th.page;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(X(v, w.d[i]), Y(v, w.z[i]), 2.8, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }
    }
    ctx.restore();
    // well names above the plot
    if (sec.showWells) {
      ctx.font = `600 10.5px ${th.fontFamily}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      let lastX = -Infinity;
      for (const w of [...g.wells].sort((a, b) => a.d[0] - b.d[0])) {
        const x = X(v, w.d[0]);
        if (x < M.l - 2 || x > M.l + pw + 2) continue;
        const hw = ctx.measureText(w.name).width / 2;
        const lx = Math.min(W - hw - 2, Math.max(M.l + hw, x));
        if (lx - hw < lastX + 6) continue;
        ctx.fillStyle = wellColor(w.type, th);
        ctx.fillText(w.name, lx, M.t - 4);
        lastX = lx + hw;
      }
    }
    // zone names at the left of the visible cells
    ctx.font = `10.5px ${th.fontFamily}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    const sAt = Math.max(0, lowerBound(g.d1, v.d0 + 6 / v.sx));
    for (const z of g.zones) {
      for (let si = sAt; si < g.S; si++) {
        const a = z.k0 * g.S + si;
        const b = z.k1 * g.S + si;
        if (!g.active[a] && !g.active[b]) continue;
        const y = (Y(v, g.zt0[a]) + Y(v, g.zb0[b])) / 2;
        const x = Math.max(M.l + 4, X(v, g.d0[si]) + 4);
        if (y > M.t + 8 && y < M.t + ph - 8 && Y(v, g.zb0[b]) - Y(v, g.zt0[a]) > 14) {
          ctx.fillStyle = th.page;
          ctx.globalAlpha = 0.6;
          const tw = ctx.measureText(z.name).width;
          ctx.fillRect(x - 3, y - 7, tw + 6, 14);
          ctx.globalAlpha = 1;
          ctx.fillStyle = th.ink;
          ctx.fillText(z.name, x, y);
        }
        break;
      }
    }
    // A / B ends
    ctx.font = `700 11px ${th.fontFamily}`;
    ctx.fillStyle = th.accent;
    ctx.textBaseline = 'top';
    ctx.textAlign = 'left';
    ctx.fillText('A', M.l + 2, M.t + ph + 18);
    ctx.textAlign = 'right';
    ctx.fillText('B', M.l + pw - 2, M.t + ph + 18);
  });

  function lowerBound(a: ArrayLike<number>, x: number) {
    let lo = 0;
    let hi = a.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (a[mid] < x) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  // ---- interaction --------------------------------------------------------------------------
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);
  let drag: { x: number; y: number; v: SView; moved: boolean } | null = null;

  function pick(px: number, py: number): { si: number; k: number; z: number; d: number } | null {
    const g = geoQ.data;
    const v = view;
    if (!g || !v || px < M.l || px > M.l + pw || py < M.t || py > M.t + ph) return null;
    const d = v.d0 + (px - M.l) / v.sx;
    const z = v.z0 + (py - M.t) / v.sz;
    const si = lowerBound(g.d1, d);
    if (si >= g.S || g.d0[si] > d) return null;
    const f = (d - g.d0[si]) / (g.d1[si] - g.d0[si] || 1);
    for (let k = 0; k < g.nz; k++) {
      const o = k * g.S + si;
      if (!g.active[o]) continue;
      const zt = g.zt0[o] + f * (g.zt1[o] - g.zt0[o]);
      const zb = g.zb0[o] + f * (g.zb1[o] - g.zb0[o]);
      if (z >= zt && z <= zb) return { si, k, z, d };
    }
    return null;
  }
  function nearWell(px: number, py: number) {
    const g = geoQ.data;
    const v = view;
    if (!g || !v || !sec.showWells) return null;
    for (const w of g.wells)
      for (let i = 0; i < w.d.length; i++) if (Math.hypot(X(v, w.d[i]) - px, Y(v, w.z[i]) - py) < 6) return w;
    return null;
  }
  function pos(e: PointerEvent | WheelEvent | MouseEvent) {
    const r = canvas!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top] as const;
  }
  function move(e: PointerEvent) {
    const [px, py] = pos(e);
    if (drag && view) {
      const dx = px - drag.x;
      const dy = py - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      view = { ...drag.v, d0: drag.v.d0 - dx / drag.v.sx, z0: drag.v.z0 - dy / drag.v.sz };
      tip = null;
      return;
    }
    const g = geoQ.data;
    const vv = valQ.data;
    const w = nearWell(px, py);
    if (w) {
      tip = { x: px, y: py, title: w.name, rows: [{ label: 'Type', value: w.type }, { label: 'Off section', value: fmt.metres(w.minOff) }] };
      return;
    }
    const h = pick(px, py);
    if (!h || !g || !vv) return void (tip = null);
    const val = vv.values[h.k * g.S + h.si];
    tip = {
      x: px,
      y: py,
      title: `Cell ${g.I[h.si] + 1}, ${g.J[h.si] + 1}, ${h.k + 1}`,
      rows: [
        { label: app.propInfo?.label ?? app.prop, value: `${fmt.num(val)} ${vv.unit ?? ''}` },
        { label: 'Depth', value: fmt.metres(h.z) },
        { label: 'Distance', value: fmt.metres(h.d) },
        ...(s.zones.length ? [{ label: 'Zone', value: s.zones.find((z) => h.k >= z.k0 && h.k <= z.k1)?.name ?? '–' }] : []),
      ],
    };
  }
  function down(e: PointerEvent) {
    if (!view) return;
    const [px, py] = pos(e);
    drag = { x: px, y: py, v: view, moved: false };
    canvas!.setPointerCapture(e.pointerId);
  }
  function up(e: PointerEvent) {
    const d = drag;
    drag = null;
    if (!d || d.moved) return;
    const [px, py] = pos(e);
    const w = nearWell(px, py);
    if (w) {
      app.well = w.name;
      app.cell = null;
      return;
    }
    const h = pick(px, py);
    const g = geoQ.data;
    if (h && g) {
      app.cell = { i: g.I[h.si], j: g.J[h.si], k: h.k };
      app.well = null;
    }
  }
  function wheel(e: WheelEvent) {
    if (!view) return;
    e.preventDefault();
    const [px, py] = pos(e);
    const f = Math.exp(-e.deltaY * 0.0015);
    const d = view.d0 + (px - M.l) / view.sx;
    const z = view.z0 + (py - M.t) / view.sz;
    const sx = view.sx * f;
    const sz = view.sz * f;
    view = { sx, sz, d0: d - (px - M.l) / sx, z0: z - (py - M.t) / sz };
  }

  const ve = $derived(view ? view.sz / view.sx : null);
  const showInspector = $derived(!!app.cell || !!app.well);
  const VEX = [0, 1, 2, 5, 10, 20, 50];
</script>

<div class="secview">
  <aside class="side">
    <Segmented label="Section" bind:value={sec.mode} options={[
      { value: 'index', label: 'Row / column' },
      { value: 'line', label: 'Draw line' },
      { value: 'wells', label: 'Through wells' },
    ]} size="sm" />
    {#if sec.mode === 'index'}
      <div class="row">
        <Segmented label="Along" bind:value={sec.axis} options={[{ value: 'i', label: 'Along I' }, { value: 'j', label: 'Along J' }]} size="sm" />
        <span class="idx">{sec.axis === 'i' ? 'J' : 'I'} {(pathP?.index as number ?? 0) + 1}</span>
      </div>
      <input class="slider" type="range" min="0" max={(sec.axis === 'i' ? s.grid.ny : s.grid.nx) - 1}
        value={pathP?.index as number ?? 0} oninput={(e) => (sec.index = +e.currentTarget.value)} aria-label="Row or column" />
      <p class="hint">Click the map to pick the {sec.axis === 'i' ? 'row' : 'column'}.</p>
    {:else if sec.mode === 'line'}
      <p class="hint">Click points on the map; double-click or Enter to finish, Esc to cancel.</p>
      <div class="row">
        <Button size="sm" variant="ghost" disabled={!sec.points.length && !sec.draft.length} onclick={() => ((sec.points = []), (sec.draft = []))}>Clear</Button>
        {#if sec.draft.length >= 2}<Button size="sm" onclick={() => ((sec.points = [...sec.draft]), (sec.draft = []))}>Finish</Button>{/if}
      </div>
    {:else}
      <p class="hint">Click wells on the map in order (click again to remove).</p>
      <div class="chain">
        {#each sec.wells as w, i (w)}
          <button class="chip" onclick={() => (sec.wells = sec.wells.filter((x) => x !== w))} title="Remove">{i + 1}. {w} ×</button>
        {/each}
        {#if sec.wells.length}<button class="chip clear" onclick={() => (sec.wells = [])}>Clear</button>{/if}
      </div>
    {/if}
    <MiniMap path={geoQ.data?.path ?? null} {dom} />
    <div class="opts">
      <label class="ve">Vertical exaggeration
        <select bind:value={sec.vex}>
          {#each VEX as x (x)}<option value={x}>{x ? `${x}×` : 'Fit'}</option>{/each}
        </select>
      </label>
      <Toggle label="Layer lines" bind:checked={sec.layers} />
      <Toggle label="Wells" bind:checked={sec.showWells} />
    </div>
  </aside>

  <div class="stage" bind:clientWidth={W} bind:clientHeight={H}>
    {#if !pathP}
      <EmptyState title={sec.mode === 'line' ? 'Draw a line on the map' : 'Pick two or more wells'}
        message={sec.mode === 'line' ? 'Click points on the small map, then double-click.' : 'Click wells on the small map in the order to connect them.'} />
    {:else}
      <canvas bind:this={canvas} onwheel={wheel} onpointerdown={down} onpointermove={move} onpointerup={up}
        onpointerleave={() => (tip = null)} ondblclick={() => (view = fitView())}></canvas>
      {#if tip}<Tooltip open x={tip.x} y={tip.y} title={tip.title} rows={tip.rows} />{/if}
      <div class="meta">
        {#if app.isDynamic && app.date}<span class="stamp">{app.date}</span>{/if}
        {#if geoQ.data}<span>{fmt.metres(geoQ.data.length)}{ve ? ` · VE ${ve < 10 ? ve.toFixed(1) : Math.round(ve)}×` : ''}</span>{/if}
      </div>
      {#if geoQ.error}<div class="err">{geoQ.error}</div>{/if}
      <ColorBar title={(app.propInfo?.label ?? app.prop) + (diff ? (app.compare === 'run' ? ' · A − B' : ' · Δt') : '')}
        stale={valQ.stale} {integer} cmap={cmapName} {dom} unit={valQ.data?.unit ?? ''} place="top-right" />
    {/if}
  </div>
  {#if showInspector}
    <Inspector />
  {/if}
</div>

<style>
  .secview { display: flex; height: 100%; }
  .side {
    width: 300px;
    flex: none;
    border-right: 1px solid var(--border);
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    overflow-y: auto;
    background: var(--surface);
  }
  .row { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
  .idx { font-size: 12px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .slider { width: 100%; accent-color: var(--accent); }
  .hint { margin: 0; font-size: 11.5px; color: var(--ink-3); }
  .chain { display: flex; flex-wrap: wrap; gap: 4px; }
  .chip {
    font: inherit;
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--ink);
    cursor: pointer;
  }
  .chip.clear { color: var(--ink-2); background: transparent; }
  .opts { display: flex; flex-direction: column; gap: 8px; font-size: 12px; }
  .ve { display: flex; justify-content: space-between; align-items: center; color: var(--ink-2); }
  .ve select { font: inherit; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: 4px; padding: 2px 4px; }
  .stage { position: relative; flex: 1; min-width: 0; overflow: hidden; background: var(--page); }
  canvas { display: block; touch-action: none; cursor: grab; }
  canvas:active { cursor: grabbing; }
  .meta {
    position: absolute;
    top: 8px;
    left: 58px;
    display: flex;
    align-items: baseline;
    gap: 10px;
    font-size: 11px;
    color: var(--ink-2);
    pointer-events: none;
  }
  .stamp { font-size: 15px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
  .err { position: absolute; top: 40px; left: 70px; color: var(--danger, #e66); font-size: 12px; }
</style>
