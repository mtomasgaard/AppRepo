<!--
  Hosts any plot of the library: loads the bound columns, applies filters / marking, sizes the
  canvas, shows the hover tooltip and turns drags into marking (rectangle; lasso with Shift on
  maps), pans / zooms maps and orbits 3D views. Double-click resets the view.

  <PlotView def={PLOTS.scatter} dataset="logs" bind={{ x: 'PHIE', y: 'SW' }} />
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme, themed } from '$lib/charts/colors';
  import { data, markMode, type Filter } from '$lib/data/store.svelte';
  import { app } from '$lib/state/app.svelte';
  import type { Binding, Hit, Model, PlotCtx, PlotDef, Selection, Side, View } from './types';
  import { lookOf } from './registry';
  import { trellis } from './trellis';
  import { drawModel } from './kit';

  interface Props {
    def: PlotDef;
    dataset: string;
    bind: Binding;
    opts?: Record<string, unknown>;
    dataset2?: string;
    bind2?: Binding;
    /** show only the marked rows (details-on-demand) */
    limit?: boolean;
    /** a drag on a map or 3D view marks instead of moving the view (else Shift + drag) */
    markDrag?: boolean;
    /** no interaction (thumbnails) */
    still?: boolean;
    /** the dashboard's palette theme and fixed category colours */
    palette?: string | null;
    /** domain colours (fluids, lithology, well type) on */
    semantic?: boolean;
    colors?: Record<string, Record<string, string>> | null;
    /** the tile's own filters, on top of the shared ones */
    where?: Filter[];
  }
  let { def, dataset, bind, opts = {}, dataset2, bind2 = {}, limit = false, markDrag = false, still = false, palette = null, colors = null, semantic = true, where = undefined }: Props = $props();

  let canvas = $state<HTMLCanvasElement>();
  let w = $state(0);
  let h = $state(0);
  let view = $state<View>({ zoom: 1, px: 0, py: 0, yaw: -0.6, pitch: 0.55 });
  let tip = $state<Hit | null>(null);
  let sel = $state<Selection | null>(null);

  const names = (b: Binding) => Object.values(b).flatMap((v) => (Array.isArray(v) ? v : [v])).filter(Boolean) as string[];

  // load what the plot reads, what the filters read and what links the marking
  $effect(() => {
    const own = (ds: string) => data.whereFor(ds, where).map((f) => f.col);
    const tr = typeof opts.trellis === 'string' && opts.trellis ? [opts.trellis] : [];
    const jobs: [string, string[]][] = [[dataset, [...names(bind), ...tr, ...data.filterColumns(dataset), ...own(dataset)]]];
    for (const [ds, c] of data.markingNeeds(dataset)) jobs.push([ds, [c]]);
    if (dataset2) {
      jobs.push([dataset2, [...names(bind2), ...data.filterColumns(dataset2), ...own(dataset2)]]);
      for (const [ds, c] of data.markingNeeds(dataset2)) jobs.push([ds, [c]]);
    }
    untrack(() => jobs.forEach(([ds, n]) => data.ensure(ds, n)));
  });

  function side(ds: string, b: Binding, lim: boolean): Side {
    const marked = data.markedMask(ds);
    let rows = data.rowsWhere(ds, where);
    if (lim) rows = marked ? rows.filter((r) => marked[r] === 1) : new Int32Array(0);
    return {
      ds,
      rows,
      marked,
      col: (role) => {
        const v = b[role];
        return data.col(ds, Array.isArray(v) ? v[0] : v);
      },
      cols: (role) => {
        const v = b[role];
        return (Array.isArray(v) ? v : v ? [v] : []).map((n) => data.col(ds, n)).filter((c) => !!c);
      },
    };
  }

  const built = $derived.by((): { model: Model | null; failure: string | null } => {
    try {
      return { model: buildModel(), failure: null };
    } catch (e) {
      console.error(e);
      return { model: null, failure: (e as Error).message };
    }
  });
  const model = $derived(built.model);
  let drawFailure = $state<string | null>(null);
  const failure = $derived(built.failure ?? drawFailure);

  function buildModel(): Model | null {
    void data.version;
    void data.filters;
    void data.marking;
    void app.theme;
    if (!data.meta(dataset)) return { draw() {}, empty: `No dataset "${dataset}"` };
    const missing = def.roles.filter((r) => r.required && !names({ [r.key]: bind[r.key] ?? [] }).length);
    if (missing.length) return { draw() {}, empty: `Bind ${missing.map((r) => r.label.toLowerCase()).join(', ')}` };
    if (names(bind).some((n) => !data.col(dataset, n))) return null; // loading
    if (dataset2 && names(bind2).some((n) => !data.col(dataset2!, n))) return null;
    const tname = typeof opts.trellis === 'string' ? opts.trellis : '';
    if (tname && !data.meta(dataset)!.columns.some((c) => c.name === tname)) return { draw() {}, empty: `No column "${tname}" to trellis by` };
    if (tname && !data.col(dataset, tname)) return null; // loading
    const base = themed(chartTheme(), palette, colors, semantic);
    const look = lookOf(opts);
    const sd = side(dataset, bind, limit);
    // stat references (mean, P50) take the bound column an axis is titled by, over the rows in view
    const theme = look ? { ...base, look, ...(look.refs ? { refData: { cols: names(bind).map((n) => data.col(dataset, n)!).filter(Boolean), rows: sd.rows } } : {}) } : base;
    const defaults = Object.fromEntries((def.options ?? []).map((o) => [o.key, o.default]));
    const ctx: PlotCtx = {
      ...sd,
      opt: <T,>(k: string) => (k in opts ? opts[k] : defaults[k]) as T,
      second: dataset2 && data.meta(dataset2) ? side(dataset2, bind2, false) : null,
      theme,
    };
    const tcol = tname ? data.col(dataset, tname) : undefined;
    return tcol?.kind === 'cat' ? trellis(def, ctx, tcol) : def.build(ctx);
  }

  // draw
  let raf = 0;
  $effect(() => () => cancelAnimationFrame(raf));
  $effect(() => {
    const m = model;
    const v = view;
    const W = w, H = h;
    if (!canvas || W < 4 || H < 4) return;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      if (!canvas) return; // the tile went away before the frame
      const g = setupCanvas(canvas, W, H);
      if (!m) return;
      drawFailure = null;
      try {
        if (m.empty) {
          g.font = '12px system-ui, sans-serif';
          g.fillStyle = chartTheme().ink3;
          g.textAlign = 'center';
          g.textBaseline = 'middle';
          g.fillText(m.empty, W / 2, H / 2);
        }
        // an empty state is named on the canvas (render lists such tiles for agents)
        const msg = m.empty ?? drawModel(m, g, W, H, v);
        if (msg) canvas.dataset.msg = msg;
        else delete canvas.dataset.msg;
      } catch (e) {
        drawFailure = (e as Error).message;
        console.error(e);
      }
    });
  });

  // ------------------------------------------------------------- interaction
  let drag: { x0: number; y0: number; x: number; y: number; mode: 'select' | 'lasso' | 'pan' | 'orbit'; pts: [number, number][]; v0: View; moved: boolean; ev: PointerEvent } | null = null;

  function pos(e: PointerEvent | WheelEvent | MouseEvent): [number, number] {
    const r = canvas!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  function down(e: PointerEvent) {
    if (still || e.button !== 0 || !model || model.empty) return;
    const [x, y] = pos(e);
    const mode = def.interaction === 'map' ? (e.shiftKey || markDrag ? 'lasso' : 'pan') : def.interaction === 'orbit' ? (e.shiftKey || markDrag ? 'select' : 'orbit') : 'select';
    drag = { x0: x, y0: y, x, y, mode, pts: [[x, y]], v0: { ...view }, moved: false, ev: e };
    canvas!.setPointerCapture(e.pointerId);
  }

  function move(e: PointerEvent) {
    if (still) return;
    const [x, y] = pos(e);
    if (!drag) {
      tip = model?.hit?.(x, y) ?? null;
      return;
    }
    drag.x = x;
    drag.y = y;
    if (Math.abs(x - drag.x0) + Math.abs(y - drag.y0) > 4) drag.moved = true;
    if (!drag.moved) return;
    tip = null;
    if (drag.mode === 'pan') view = { ...drag.v0, px: drag.v0.px + (x - drag.x0), py: drag.v0.py + (y - drag.y0) };
    else if (drag.mode === 'orbit') view = { ...drag.v0, yaw: drag.v0.yaw + (x - drag.x0) * 0.01, pitch: Math.max(0.05, Math.min(1.55, drag.v0.pitch + (y - drag.y0) * 0.01)) };
    else if (drag.mode === 'lasso') {
      drag.pts.push([x, y]);
      sel = { kind: 'poly', pts: [...drag.pts] };
    } else sel = { kind: 'rect', x0: drag.x0, y0: drag.y0, x1: x, y1: y };
  }

  function up(e: PointerEvent) {
    if (!drag) return;
    const d = drag;
    drag = null;
    const s = sel;
    sel = null;
    const mode = markMode(e);
    if (d.moved) {
      if ((d.mode === 'select' || d.mode === 'lasso') && s && model?.pick) {
        const rows = model.pick(s);
        if (rows && rows.length) data.mark(dataset, rows, mode);
        else if (mode === 'replace') data.clearMarking();
      }
      return;
    }
    const [x, y] = pos(e);
    const hit = model?.hit?.(x, y);
    if (hit?.rows && hit.rows.length) data.mark(dataset, hit.rows, mode);
    else if (mode === 'replace' && data.marking) data.clearMarking();
  }

  function wheel(e: WheelEvent) {
    if (still || (def.interaction !== 'map' && def.interaction !== 'orbit')) return;
    e.preventDefault();
    const [x, y] = pos(e);
    const k = Math.exp(-e.deltaY * 0.0015);
    const z = Math.max(0.3, Math.min(60, view.zoom * k));
    const f = z / view.zoom;
    if (def.interaction === 'map') {
      // zoom about the cursor: the map origin sits at the canvas centre + pan
      const cx = w / 2 + view.px, cy = h / 2 + view.py;
      view = { ...view, zoom: z, px: view.px + (x - cx) * (1 - f), py: view.py + (y - cy) * (1 - f) };
    } else view = { ...view, zoom: z };
  }

  const reset = () => (view = { zoom: 1, px: 0, py: 0, yaw: -0.6, pitch: 0.55 });

  const tipStyle = $derived.by(() => {
    if (!tip) return '';
    const left = tip.x + 14 + 200 > w ? Math.max(4, tip.x - 214) : tip.x + 14;
    const top = Math.max(4, Math.min(h - 120, tip.y - 10));
    return `left:${left}px;top:${top}px`;
  });
</script>

<div class="pv" class:still bind:clientWidth={w} bind:clientHeight={h} data-plot={def.id}>
  <canvas
    bind:this={canvas}
    class:grab={def.interaction === 'map' || def.interaction === 'orbit'}
    onpointerdown={down}
    onpointermove={move}
    onpointerup={up}
    onpointerleave={() => (tip = drag ? tip : null)}
    onwheel={wheel}
    ondblclick={reset}
  ></canvas>
  {#if sel}
    <svg class="sel" width={w} height={h} aria-hidden="true">
      {#if sel.kind === 'rect'}
        <rect x={Math.min(sel.x0, sel.x1)} y={Math.min(sel.y0, sel.y1)} width={Math.abs(sel.x1 - sel.x0)} height={Math.abs(sel.y1 - sel.y0)} />
      {:else}
        <polygon points={sel.pts.map((p) => p.join(',')).join(' ')} />
      {/if}
    </svg>
  {/if}
  {#if tip && !still}
    <div class="tip" style={tipStyle} role="tooltip">
      {#if tip.title}<div class="tt">{#if tip.color}<i style="background:{tip.color}"></i>{/if}{tip.title}</div>{/if}
      {#each tip.lines as [k, v] (k)}
        <div class="row"><span>{k}</span><b>{v}</b></div>
      {/each}
    </div>
  {/if}
  {#if failure}
    <div class="fail" role="alert">{failure}</div>
  {/if}
</div>

<style>
  .pv { position: relative; width: 100%; height: 100%; min-height: 0; overflow: hidden; }
  canvas { position: absolute; inset: 0; display: block; touch-action: none; cursor: crosshair; }
  canvas.grab { cursor: grab; }
  .still canvas { cursor: default; pointer-events: none; }
  .sel { position: absolute; inset: 0; pointer-events: none; }
  .sel rect, .sel polygon { fill: var(--mark-wash); stroke: var(--mark); stroke-width: 1.5; stroke-dasharray: 4 3; }
  .tip {
    position: absolute; z-index: 5; pointer-events: none; min-width: 140px; max-width: 260px;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop); padding: 6px 8px; font-size: 11.5px; color: var(--ink);
  }
  .tt { font-weight: 600; margin-bottom: 3px; display: flex; align-items: center; gap: 6px; }
  .tt i { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .row { display: flex; justify-content: space-between; gap: 12px; color: var(--ink-2); }
  .row b { color: var(--ink); font-weight: 500; font-variant-numeric: tabular-nums; }
  .fail { position: absolute; left: 8px; bottom: 8px; right: 8px; font-size: 11px; color: var(--status-critical); background: var(--surface); }
</style>
