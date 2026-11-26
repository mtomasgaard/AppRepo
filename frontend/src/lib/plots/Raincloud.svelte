<!--
  Raincloud plot of a continuous curve, with BRUSHING built in.

  <Raincloud bind:this={chart} data={rc} mode="raincloud" rain scaling="height" />   // `data`: a `raincloud` result

  One row per group (zones in stratigraphic order with zone colours, wells in project order
  in one colour with the focus well in ink, discrete codes by code colour), or one row for
  all samples when ungrouped. Cloud = kernel density, box = P10/P25/P50/P75/P90 + mean,
  rain = a well-stratified subsample of raw values. `mode="box"` is the compact alternative.
  Hover a cloud / box for the group statistics, a rain dot for its well / MD / value; click a
  dot (or a well row) to focus the well.

  Linked views: drag along the value axis to mark that range in every view (Shift adds, Alt
  subtracts, a click on empty space clears this plot's brush) - the same brush as the
  histogram of that curve. While a marking exists the marked rain keeps its colour and the
  rest recedes (rain dots know their well and MD, so any view's marking shows up here).

  `measure(width)` / `render(ctx, width)` draw the same picture elsewhere (PNG export).
-->
<script lang="ts">
  import type { RaincloudBlock, RaincloudResult } from '$lib/api/types.stats';
  import { setupCanvas } from '$lib/charts/canvas';
  import { chartTheme, curveColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { inRuns } from '$lib/link/runs';
  import { brushMode, marking, rangeKey, type BrushMode, type LiveBrush } from '$lib/state/marking.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { axisLabel, groupColor, val } from './curves';
  import { drawRaincloud, layoutRows, type RainHits, type RcModel, type RcRow } from './raincloudDraw';
  import { makeScale, tidy } from './scale';

  /** Statistics from fewer samples than this are flagged. */
  const MIN_N = 3;

  interface Props {
    data: RaincloudResult;
    mode?: 'raincloud' | 'box';
    rain?: boolean;
    scaling?: 'height' | 'area';
    /** tight chrome for small hosts (the plot dock) */
    compact?: boolean;
    brushable?: boolean;
  }
  let { data: d, mode = 'raincloud', rain = true, scaling = 'height', compact = false, brushable = true }: Props = $props();

  const theme = $derived(chartTheme());

  /** per rain point of a block: 1 when its sample is marked; null when nothing is marked */
  function flagsOf(block: RaincloudBlock): Uint8Array | null {
    if (!marking.active) return null;
    const p = block.points;
    const out = new Uint8Array(p.value.length);
    const runs = d.wells.map((w) => marking.runsOf(w));
    for (let k = 0; k < out.length; k++) {
      const r = runs[p.well[k]];
      if (r && inRuns(r, p.md[k])) out[k] = 1;
    }
    return out;
  }

  const rows = $derived.by<RcRow[]>(() => {
    const grouped = d.groupBy !== 'none';
    const out: RcRow[] = d.groups.map((g) => ({
      key: g.key,
      label: g.label,
      color: groupColor(g, d.groupBy, d.curve),
      strong: !!g.well && g.well === ui.highlightedWell,
      well: g.well,
      block: g,
      flags: flagsOf(g),
    }));
    const all: RcRow = {
      key: 'all',
      label: grouped ? 'All groups' : 'All samples',
      color: grouped ? theme.ink2 : curveColor(d.curve),
      strong: true,
      block: d.overall,
      flags: flagsOf(d.overall),
    };
    if (!grouped) return [all];
    return mode === 'box' ? [all, ...out] : out;
  });
  const hlWell = $derived(ui.highlightedWell ? d.wells.indexOf(ui.highlightedWell) : -1);
  const model = $derived<RcModel>({
    rows,
    grid: d.grid,
    log: d.log,
    axisLabel: `${axisLabel(d.curve)}${d.log ? ' · log scale' : ''}`,
    mode,
    rain,
    scaling,
    hlWell,
  });

  let width = $state(0);
  const lay = $derived(width > 0 ? layoutRows(model, width, 6, compact) : null);
  function scaleFor(w: number, right: number, gutter: number) {
    return makeScale([d.range[0], d.range[1]], [gutter, Math.max(gutter + 60, w - right)], d.log, compact ? 4 : 6);
  }
  const x = $derived(lay ? scaleFor(width, lay.right, lay.gutter) : null);

  let canvas = $state<HTMLCanvasElement>();
  let hits: RainHits = { x: [], y: [] };
  $effect(() => {
    if (!canvas || !lay || !x) return;
    const ctx = setupCanvas(canvas, lay.width, lay.height);
    hits = drawRaincloud(ctx, model, lay, x, theme);
  });

  /** Height of the picture at `w` px wide (for an export canvas). */
  export function measure(w: number): number {
    return layoutRows(model, w, 6, false).height;
  }
  /** Draw the picture `w` px wide at the context's origin. */
  export function render(ctx: CanvasRenderingContext2D, w: number) {
    const L = layoutRows(model, w, 6, false);
    drawRaincloud(ctx, model, L, scaleFor(w, L.right, L.gutter), theme);
  }
  /** rows as drawn (for the host's table / notes) */
  export function shownRows(): RcRow[] {
    return rows;
  }

  // ------------------------------------------------------------------ brush
  const key = $derived(rangeKey(d.curve));
  const group = $derived(marking.group(key));
  let drag = $state<{ x0: number; x1: number; mode: BrushMode } | null>(null);
  let live: LiveBrush | null = null;
  function clauseOf(a: number, b: number) {
    if (!x || !lay) return null;
    const [r0, r1] = x.range;
    const lo = Math.max(r0, Math.min(a, b));
    const hi = Math.min(r1, Math.max(a, b));
    if (hi - lo < 1) return null;
    const open0 = lo <= r0 + 0.5;
    const open1 = hi >= r1 - 0.5;
    if (open0 && open1) return { kind: 'range' as const, curve: d.curve, min: tidy(x.invert(lo)), max: tidy(x.invert(hi)) };
    return { kind: 'range' as const, curve: d.curve, ...(open0 ? {} : { min: tidy(x.invert(lo)) }), ...(open1 ? {} : { max: tidy(x.invert(hi)) }) };
  }
  const spans = $derived.by(() => {
    if (!x || !group) return [];
    const [r0, r1] = x.range;
    const span = (c: (typeof group.include)[number], kind: 'in' | 'out') => {
      if (c.kind !== 'range') return [];
      const a = c.min == null ? r0 : x(c.min);
      const b = c.max == null ? r1 : x(c.max);
      if (!Number.isFinite(a) || !Number.isFinite(b)) return [];
      const lo = Math.max(r0, Math.min(a, b));
      const hi = Math.min(r1, Math.max(a, b));
      return hi > lo ? [{ lo, hi, kind }] : [];
    };
    return [...group.include.flatMap((c) => span(c, 'in')), ...group.exclude.flatMap((c) => span(c, 'out'))];
  });

  // ------------------------------------------------------------------ hover / click
  type Hover =
    | { kind: 'row'; i: number; x: number; y: number }
    | { kind: 'dot'; i: number; k: number; x: number; y: number };
  let hover = $state<Hover | null>(null);
  function point(e: MouseEvent) {
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { px: e.clientX - box.left, py: e.clientY - box.top };
  }
  function locate(px: number, py: number): Hover | null {
    if (!lay) return null;
    const i = lay.rows.findIndex((g) => py >= g.top && py < g.top + g.height);
    if (i < 0) return null;
    const g = lay.rows[i];
    if (mode === 'raincloud' && rain && py >= g.rainTop - 6) {
      const hx = hits.x[i];
      const hy = hits.y[i];
      let best = -1;
      let bd = 14 * 14;
      for (let k = 0; k < (hx?.length ?? 0); k++) {
        const dd = (hx[k] - px) ** 2 + (hy[k] - py) ** 2;
        if (dd < bd) {
          bd = dd;
          best = k;
        }
      }
      if (best >= 0) return { kind: 'dot', i, k: best, x: hx[best], y: hy[best] };
      return null;
    }
    return { kind: 'row', i, x: px, y: py };
  }
  function onMove(e: PointerEvent) {
    const { px, py } = point(e);
    if (drag) {
      drag.x1 = px;
      if (!live && brushable && Math.abs(px - drag.x0) > 3) live = marking.beginBrush(key, drag.mode);
      const c = live ? clauseOf(drag.x0, px) : null;
      if (c) live!.update(c);
      hover = null;
      return;
    }
    hover = locate(px, py);
  }
  function onDown(e: PointerEvent) {
    if (e.button !== 0 || !x || !lay) return;
    const { px, py } = point(e);
    if (py > lay.plotBottom + 4) return;
    drag = { x0: px, x1: px, mode: brushMode(e) };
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
      live.end(clauseOf(g.x0, g.x1));
      live = null;
      return;
    }
    // a click: a dot or a well row focuses that well, anything else clears this plot's brush
    const { px, py } = point(e);
    const h = locate(px, py);
    let w: string | undefined;
    if (h?.kind === 'dot') w = d.wells[rows[h.i].block.points.well[h.k]];
    else if (h) w = rows[h.i].well;
    if (w) ui.highlightedWell = ui.highlightedWell === w ? null : w;
    else marking.clearGroup(key);
  }
  function statRows(r: RcRow) {
    const s = r.block.stats;
    const v = (n: number | null | undefined) => val(n, d.curve);
    return [
      { label: 'P90', value: v(s.p90) },
      { label: 'P75', value: v(s.p75) },
      { label: 'median (P50)', value: v(s.p50), color: r.color, key: 'rect' as const },
      { label: 'mean', value: v(s.mean), color: theme.ink, key: 'dot' as const },
      ...(s.geomean != null ? [{ label: 'geometric mean', value: v(s.geomean) }] : []),
      { label: 'P25', value: v(s.p25) },
      { label: 'P10', value: v(s.p10) },
      { label: 'min – max', value: fmt.range(s.min, s.max) },
      { label: 'std dev', value: v(s.std) },
      { label: 'samples', value: fmt.int(s.n) + (d.weighted ? ` · ${fmt.metres(s.weight)}` : '') },
    ];
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const r = rows[hover.i];
    if (!r) return null;
    if (hover.kind === 'row') {
      return { title: `${r.label}${r.block.stats.n < MIN_N ? ` (only ${r.block.stats.n} samples)` : ''}`, rows: statRows(r) };
    }
    const p = r.block.points;
    const k = hover.k;
    return {
      title: d.wells[p.well[k]],
      rows: [
        { label: d.curve, value: val(p.value[k], d.curve), color: r.color, key: 'dot' as const },
        { label: 'MD', value: fmt.depth(p.md[k]) },
        ...(d.groupBy !== 'none' ? [{ label: d.groupBy === 'zone' || d.groupBy === 'well' ? d.groupBy : d.groupBy, value: r.label }] : []),
        ...(r.flags ? [{ label: '', value: r.flags[k] ? 'marked' : 'not marked' }] : []),
        { label: '', value: 'click to focus the well' },
      ],
    };
  });
</script>

<div
  class="plot"
  class:pointer={hover?.kind === 'dot' || (hover?.kind === 'row' && !!rows[hover.i]?.well)}
  class:brushable
  bind:clientWidth={width}
  style:height="{lay?.height ?? 200}px"
  role="presentation"
  onpointermove={onMove}
  onpointerdown={onDown}
  onpointerup={onUp}
  onpointercancel={() => { live?.end(null); live = null; drag = null; }}
  onpointerleave={() => !drag && (hover = null)}
>
  <canvas bind:this={canvas} aria-label="{mode === 'box' ? 'Box plots' : 'Raincloud'} of {d.curve}: {rows.length} rows{brushable ? '; drag along the axis to mark a value range' : ''}"></canvas>
  {#if lay}
    <svg class="over" {width} height={lay.height} aria-hidden="true">
      {#each spans as s, k (k)}
        <rect class="brush" class:out={s.kind === 'out'} x={s.lo} y={lay.plotTop} width={s.hi - s.lo} height={lay.plotBottom - lay.plotTop} />
        <line class="brush-edge" class:out={s.kind === 'out'} x1={s.lo} x2={s.lo} y1={lay.plotTop} y2={lay.plotBottom + 3} />
        <line class="brush-edge" class:out={s.kind === 'out'} x1={s.hi} x2={s.hi} y1={lay.plotTop} y2={lay.plotBottom + 3} />
      {/each}
      {#if drag && x && Math.abs(drag.x1 - drag.x0) > 3}
        {@const lo = Math.max(x.range[0], Math.min(drag.x0, drag.x1))}
        {@const hi = Math.min(x.range[1], Math.max(drag.x0, drag.x1))}
        <rect class="brush live" class:out={drag.mode === 'subtract'} x={lo} y={lay.plotTop} width={Math.max(0, hi - lo)} height={lay.plotBottom - lay.plotTop} />
      {/if}
      {#if hover?.kind === 'dot'}
        <circle cx={hover.x} cy={hover.y} r="5" fill="none" stroke={theme.ink} stroke-width="1.5" />
      {/if}
    </svg>
    {#if hover?.kind === 'row'}
      {@const g = lay.rows[hover.i]}
      <div class="rowband" style:top="{g.top}px" style:height="{g.height}px"></div>
    {/if}
  {/if}
  <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
</div>

<style>
  .plot {
    position: relative;
    user-select: none;
  }
  .plot.brushable {
    cursor: crosshair;
    touch-action: none;
  }
  .plot.pointer {
    cursor: pointer;
  }
  canvas,
  .over {
    position: absolute;
    left: 0;
    top: 0;
    z-index: 1;
  }
  .over {
    pointer-events: none;
    overflow: visible;
  }
  .rowband {
    position: absolute;
    left: 0;
    right: 0;
    background: var(--surface-hover);
    border-radius: 4px;
    pointer-events: none;
  }
  .brush {
    fill: var(--mark-wash);
  }
  .brush.out {
    fill: color-mix(in srgb, var(--surface) 55%, transparent);
  }
  .brush.live {
    stroke: var(--mark);
    stroke-width: 1;
  }
  .brush-edge {
    stroke: var(--mark);
    stroke-width: 1.5;
  }
  .brush-edge.out {
    stroke-dasharray: 4 3;
  }
</style>
