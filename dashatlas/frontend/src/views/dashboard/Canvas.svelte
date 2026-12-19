<!--
  The page grid: 24 columns, rows of ROW px. Tiles move by their title bar and resize from the
  right edge, the bottom edge or the corner; while dragging, the other tiles make room (live
  preview) and the drop snaps to the grid. Plots from the palette can be dropped anywhere.
-->
<script lang="ts">
  import { COLS, GAP, ROW, dash, type Box, type Source, type Visual, type Widget } from '$lib/dash/model.svelte';
  import Tile from './Tile.svelte';

  let el = $state<HTMLDivElement>();
  let width = $state(1200);
  const cw = $derived((width - GAP * (COLS - 1)) / COLS);

  // drag state: move or resize one tile
  let drag = $state<{ id: string; mode: 'move' | 'e' | 's' | 'se' | 'w'; x0: number; y0: number; box: Box; dx: number; dy: number } | null>(null);
  let drop = $state<{ x: number; y: number; w: number; h: number } | null>(null);

  const px = (b: Box) => ({ left: b.x * (cw + GAP), top: b.y * (ROW + GAP), width: b.w * cw + (b.w - 1) * GAP, height: b.h * ROW + (b.h - 1) * GAP });

  /** the snapped target box of the drag */
  const target = $derived.by((): Box | null => {
    if (!drag) return null;
    const b = drag.box;
    const cx = Math.round(drag.dx / (cw + GAP)), cy = Math.round(drag.dy / (ROW + GAP));
    if (drag.mode === 'move') return { ...b, x: Math.max(0, Math.min(COLS - b.w, b.x + cx)), y: Math.max(0, b.y + cy) };
    let { x, w, h } = b;
    if (drag.mode === 'e' || drag.mode === 'se') w = Math.max(2, Math.min(COLS - b.x, b.w + cx));
    if (drag.mode === 's' || drag.mode === 'se') h = Math.max(2, b.h + cy);
    if (drag.mode === 'w') {
      const nx = Math.max(0, Math.min(b.x + b.w - 2, b.x + cx));
      w = b.w + (b.x - nx);
      x = nx;
    }
    return { ...b, x, w, h };
  });

  const layout = $derived.by((): Map<string, Box> | null => {
    const t = target;
    return t ? dash.preview(t.id, t.x, t.y, t.w, t.h) : null;
  });

  function start(e: PointerEvent, w: Widget, mode: 'move' | 'e' | 's' | 'se' | 'w') {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    dash.selected = w.id;
    drag = { id: w.id, mode, x0: e.clientX, y0: e.clientY, box: { id: w.id, x: w.x, y: w.y, w: w.w, h: w.h }, dx: 0, dy: 0 };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, { once: true });
  }
  function onMove(e: PointerEvent) {
    if (drag) drag = { ...drag, dx: e.clientX - drag.x0, dy: e.clientY - drag.y0 };
  }
  function onUp() {
    window.removeEventListener('pointermove', onMove);
    const t = target;
    const id = drag?.id;
    drag = null;
    if (t && id) dash.place(id, t.x, t.y, t.w, t.h);
  }

  // drops from the palette (a plot id or a widget kind)
  function cellAt(e: DragEvent): [number, number] {
    const r = el!.getBoundingClientRect();
    return [Math.max(0, Math.floor((e.clientX - r.left) / (cw + GAP))), Math.max(0, Math.floor((e.clientY - r.top) / (ROW + GAP)))];
  }
  function over(e: DragEvent) {
    if (!e.dataTransfer?.types.includes('application/x-dashatlas')) return;
    e.preventDefault();
    const [x, y] = cellAt(e);
    drop = { x: Math.min(x, COLS - 8), y, w: 8, h: 10 };
  }
  function dropped(e: DragEvent) {
    const raw = e.dataTransfer?.getData('application/x-dashatlas');
    const d = drop;
    drop = null;
    if (!raw || !d) return;
    e.preventDefault();
    const { plot, kind, visual, source } = JSON.parse(raw) as { plot?: string; kind?: Widget['kind']; visual?: Visual; source?: Source };
    const w = visual && source ? dash.addVisual(visual, source) : plot ? dash.addPlot(plot) : kind ? dash.addKind(kind) : undefined;
    if (w) dash.place(w.id, d.x, d.y);
  }

  const height = $derived(Math.max(...dash.cur.widgets.map((w) => (layout?.get(w.id) ?? w).y + (layout?.get(w.id) ?? w).h), 8) * (ROW + GAP) + 200);
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
  class="canvas"
  class:dragging={!!drag}
  bind:this={el}
  bind:clientWidth={width}
  style:height="{height}px"
  ondragover={over}
  ondragleave={() => (drop = null)}
  ondrop={dropped}
  onpointerdown={(e) => e.target === el && (dash.selected = null)}
  data-canvas
>
  {#if dash.edit || drag}
    <div class="grid" style:--cw="{cw + GAP}px" style:--rh="{ROW + GAP}px"></div>
  {/if}
  {#if target}
    {@const p = px(target)}
    <div class="ghost" style:left="{p.left}px" style:top="{p.top}px" style:width="{p.width}px" style:height="{p.height}px"></div>
  {/if}
  {#if drop}
    {@const p = px({ id: '', ...drop })}
    <div class="ghost" style:left="{p.left}px" style:top="{p.top}px" style:width="{p.width}px" style:height="{p.height}px"></div>
  {/if}
  {#each dash.cur.widgets as w (w.id)}
    {@const isDrag = drag?.id === w.id}
    {@const b = isDrag ? drag!.box : (layout?.get(w.id) ?? w)}
    {@const p = px(b)}
    {@const live = isDrag && drag ? (drag.mode === 'move' ? { l: p.left + drag.dx, t: p.top + drag.dy, w: p.width, h: p.height } : { l: drag.mode === 'w' ? p.left + Math.min(drag.dx, p.width - cw) : p.left, t: p.top, w: Math.max(cw * 2, p.width + (drag.mode === 'e' || drag.mode === 'se' ? drag.dx : drag.mode === 'w' ? -Math.min(drag.dx, p.width - cw) : 0)), h: Math.max(ROW * 2, p.height + (drag.mode === 's' || drag.mode === 'se' ? drag.dy : 0)) }) : { l: p.left, t: p.top, w: p.width, h: p.height }}
    <div
      class="slot"
      class:lift={isDrag}
      class:sel={dash.selected === w.id}
      style:left="{live.l}px"
      style:top="{live.t}px"
      style:width="{live.w}px"
      style:height="{live.h}px"
      data-widget={w.id}
      data-kind={w.kind}
    >
      <Tile {w} onmovestart={(e) => start(e, w, 'move')} />
      <div class="rz e" role="separator" aria-label="Resize width" onpointerdown={(e) => start(e, w, 'e')}></div>
      <div class="rz w" role="separator" aria-label="Resize from left" onpointerdown={(e) => start(e, w, 'w')}></div>
      <div class="rz s" role="separator" aria-label="Resize height" onpointerdown={(e) => start(e, w, 's')}></div>
      <div class="rz se" role="separator" aria-label="Resize" onpointerdown={(e) => start(e, w, 'se')}></div>
    </div>
  {/each}
  {#if !dash.cur.widgets.length}
    <div class="empty">
      <div class="hint">Drag a plot from the left, or ask the assistant</div>
    </div>
  {/if}
</div>

<style>
  .canvas {
    position: relative;
    min-height: 100%;
    touch-action: none;
  }
  .grid {
    position: absolute;
    inset: 0;
    pointer-events: none;
    background-image:
      linear-gradient(to right, var(--grid-dot, rgba(127, 127, 127, 0.1)) 1px, transparent 1px),
      linear-gradient(to bottom, var(--grid-dot, rgba(127, 127, 127, 0.1)) 1px, transparent 1px);
    background-size: var(--cw) var(--rh);
  }
  .slot {
    position: absolute;
    transition: left 0.14s ease, top 0.14s ease, width 0.14s ease, height 0.14s ease;
    border-radius: var(--radius);
  }
  .dragging .slot {
    user-select: none;
  }
  .slot.lift {
    transition: none;
    z-index: 5;
    opacity: 0.92;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.18);
  }
  .slot.sel {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .ghost {
    position: absolute;
    border-radius: var(--radius);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    border: 1.5px dashed var(--accent);
    pointer-events: none;
    transition: all 0.1s ease;
  }
  .rz {
    position: absolute;
    z-index: 3;
  }
  .rz.e {
    top: 8px;
    bottom: 8px;
    right: -5px;
    width: 10px;
    cursor: ew-resize;
  }
  .rz.w {
    top: 8px;
    bottom: 8px;
    left: -5px;
    width: 10px;
    cursor: ew-resize;
  }
  .rz.s {
    left: 8px;
    right: 8px;
    bottom: -5px;
    height: 10px;
    cursor: ns-resize;
  }
  .rz.se {
    right: -4px;
    bottom: -4px;
    width: 16px;
    height: 16px;
    cursor: nwse-resize;
  }
  .rz.se::after {
    content: '';
    position: absolute;
    right: 6px;
    bottom: 6px;
    width: 7px;
    height: 7px;
    border-right: 2px solid var(--ink-3);
    border-bottom: 2px solid var(--ink-3);
    opacity: 0;
    transition: opacity 0.12s;
  }
  .slot:hover .rz.se::after,
  .slot.sel .rz.se::after {
    opacity: 0.8;
  }
  .empty {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    pointer-events: none;
  }
  .hint {
    color: var(--ink-3);
    font-size: var(--fs-md);
    border: 1.5px dashed var(--border);
    border-radius: var(--radius);
    padding: 28px 40px;
  }
</style>
