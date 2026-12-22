<!--
  The page grid: 24 columns, rows of ROW px (or rows scaled to fit the window). Tiles move by
  their title bar and resize from the right, left or bottom edge or the corner; while dragging,
  the others make room by the page's layout mode (free / packed / layered) and the drop snaps to
  the grid. Several tiles move together when selected (shift / ctrl-click, or drag a rectangle
  on the empty page); a section drags the tiles that sit on it. Right-click a tile for its menu.
-->
<script lang="ts">
  import { COLS, GAP, ROW, dash, type Box, type Source, type TileFrame, type Visual, type Widget } from '$lib/dash/model.svelte';
  import Tile from './Tile.svelte';

  let { viewH = 800 }: { viewH?: number } = $props();

  let el = $state<HTMLDivElement>();
  let width = $state(1200);
  const cw = $derived((width - GAP * (COLS - 1)) / COLS);
  const page = $derived(dash.cur);
  const layered = $derived(dash.layout === 'layered');
  const rowsUsed = $derived(Math.max(1, ...page.widgets.map((w) => w.y + w.h)));
  /** row height: fixed, or scaled so the page fills the window */
  const rh = $derived(page.fit ? Math.max(6, (viewH - GAP * (rowsUsed - 1)) / rowsUsed) : ROW);

  type Mode = 'move' | 'e' | 's' | 'se' | 'w';
  let drag = $state<{ lead: string; ids: string[]; mode: Mode; x0: number; y0: number; boxes: Box[]; dx: number; dy: number } | null>(null);
  let drop = $state<{ x: number; y: number; w: number; h: number } | null>(null);
  let marq = $state<{ x0: number; y0: number; x1: number; y1: number; add: boolean } | null>(null);
  let menu = $state<{ x: number; y: number; id: string } | null>(null);

  const px = (b: { x: number; y: number; w: number; h: number }) => ({ left: b.x * (cw + GAP), top: b.y * (rh + GAP), width: b.w * cw + (b.w - 1) * GAP, height: b.h * rh + (b.h - 1) * GAP });

  /** the snapped target boxes of the drag */
  const targets = $derived.by((): Box[] | null => {
    if (!drag) return null;
    let cx = Math.round(drag.dx / (cw + GAP)), cy = Math.round(drag.dy / (rh + GAP));
    if (drag.mode === 'move') {
      const l = Math.min(...drag.boxes.map((b) => b.x)), r = Math.max(...drag.boxes.map((b) => b.x + b.w)), t = Math.min(...drag.boxes.map((b) => b.y));
      cx = Math.max(-l, Math.min(COLS - r, cx));
      cy = Math.max(-t, cy);
      return drag.boxes.map((b) => ({ ...b, x: b.x + cx, y: b.y + cy }));
    }
    const b = drag.boxes[0];
    let { x, w, h } = b;
    if (drag.mode === 'e' || drag.mode === 'se') w = Math.max(1, Math.min(COLS - b.x, b.w + cx));
    if (drag.mode === 's' || drag.mode === 'se') h = Math.max(1, b.h + cy);
    if (drag.mode === 'w') {
      const nx = Math.max(0, Math.min(b.x + b.w - 1, b.x + cx));
      w = b.w + (b.x - nx);
      x = nx;
    }
    return [{ ...b, x, w, h }];
  });

  const layout = $derived(targets ? dash.preview(targets) : null);

  /** tiles fully on a section move with it */
  function riders(s: Widget): Widget[] {
    return page.widgets.filter((o) => o.id !== s.id && o.kind !== 'section' && !o.locked && o.x >= s.x && o.x + o.w <= s.x + s.w && o.y >= s.y && o.y + o.h <= s.y + s.h);
  }

  function start(e: PointerEvent, w: Widget, mode: Mode) {
    if (e.button !== 0 || !dash.edit || w.locked) return;
    if (e.shiftKey || e.ctrlKey || e.metaKey) return; // a selection click, not a drag
    e.preventDefault();
    e.stopPropagation();
    menu = null;
    if (!dash.isSelected(w.id)) dash.selected = w.id;
    let group = mode === 'move' ? dash.selection.map((id) => dash.widget(id)).filter((o): o is Widget => !!o && !o.locked) : [w];
    if (mode === 'move') for (const s of group.filter((o) => o.kind === 'section')) group = [...group, ...riders(s).filter((r) => !group.includes(r))];
    drag = { lead: w.id, ids: group.map((o) => o.id), mode, x0: e.clientX, y0: e.clientY, boxes: group.map((o) => ({ id: o.id, x: o.x, y: o.y, w: o.w, h: o.h })), dx: 0, dy: 0 };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, { once: true });
  }
  function onMove(e: PointerEvent) {
    if (drag) drag = { ...drag, dx: e.clientX - drag.x0, dy: e.clientY - drag.y0 };
  }
  function onUp() {
    window.removeEventListener('pointermove', onMove);
    const t = targets;
    drag = null;
    if (t) dash.placeMany(t);
  }

  // rectangle selection on the empty page
  function local(e: PointerEvent) {
    const r = el!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }
  function bgDown(e: PointerEvent) {
    if (e.button !== 0 || (e.target !== el && !(e.target as HTMLElement).classList.contains('grid'))) return;
    menu = null;
    if (!dash.edit) {
      dash.selected = null;
      return;
    }
    e.preventDefault(); // no text selection while dragging the rectangle
    window.getSelection()?.removeAllRanges();
    const [x, y] = local(e);
    marq = { x0: x, y0: y, x1: x, y1: y, add: e.shiftKey || e.ctrlKey || e.metaKey };
    window.addEventListener('pointermove', marqMove);
    window.addEventListener('pointerup', marqUp, { once: true });
  }
  function marqMove(e: PointerEvent) {
    if (!marq) return;
    const [x, y] = local(e);
    marq = { ...marq, x1: x, y1: y };
  }
  function marqUp() {
    window.removeEventListener('pointermove', marqMove);
    const m = marq;
    marq = null;
    if (!m) return;
    const l = Math.min(m.x0, m.x1), r = Math.max(m.x0, m.x1), t = Math.min(m.y0, m.y1), b = Math.max(m.y0, m.y1);
    if (r - l < 4 && b - t < 4) {
      if (!m.add) dash.selected = null;
      return;
    }
    const hit = page.widgets.filter((w) => {
      const p = px(w);
      return p.left < r && p.left + p.width > l && p.top < b && p.top + p.height > t && (w.kind !== 'section' || (p.left >= l && p.left + p.width <= r && p.top >= t && p.top + p.height <= b));
    }).map((w) => w.id);
    dash.selection = m.add ? [...new Set([...dash.selection, ...hit])] : hit;
  }

  // drops from the palette (a plot id, a widget kind or a visual of an app)
  function cellAt(e: DragEvent): [number, number] {
    const r = el!.getBoundingClientRect();
    return [Math.max(0, Math.floor((e.clientX - r.left) / (cw + GAP))), Math.max(0, Math.floor((e.clientY - r.top) / (rh + GAP)))];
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
    const { plot, kind, preset, visual, source } = JSON.parse(raw) as { plot?: string; kind?: Widget['kind']; preset?: string; visual?: Visual; source?: Source };
    // adding and placing is one step to undo
    dash.asOne(() => {
      const w = visual && source ? dash.addVisual(visual, source) : plot ? dash.addPlot(plot) : preset === 'heading' ? dash.addHeading() : preset === 'dyntext' ? dash.addDynamicText() : kind ? dash.addKind(kind) : undefined;
      if (w) dash.place(w.id, d.x, d.y);
    });
  }

  // front-to-back: sections behind, then by z (layered) and page order; the dragged tiles on top
  const zOf = $derived.by(() => {
    const order = page.widgets.map((w, i) => ({ w, i })).sort((a, b) => (a.w.kind === 'section' ? 0 : 1) - (b.w.kind === 'section' ? 0 : 1) || (layered ? (a.w.z ?? 0) - (b.w.z ?? 0) : 0) || a.i - b.i);
    return new Map(order.map((o, k) => [o.w.id, k + 1]));
  });

  const height = $derived(page.fit ? viewH : Math.max(...page.widgets.map((w) => (layout?.get(w.id) ?? w).y + (layout?.get(w.id) ?? w).h), 8) * (rh + GAP) + 200);

  // context menu actions
  const menuW = $derived(menu ? dash.widget(menu.id) : undefined);
  function act(f: () => void) {
    f();
    menu = null;
  }
  function openMenu(e: MouseEvent, w: Widget) {
    if (!dash.edit) return;
    e.preventDefault();
    if (!dash.isSelected(w.id)) dash.selected = w.id;
    menu = { x: Math.min(e.clientX, window.innerWidth - 230), y: Math.min(e.clientY, window.innerHeight - 380), id: w.id };
  }
  const FRAMES: [TileFrame, string][] = [['card', 'Card'], ['flat', 'Flat'], ['none', 'None']];
  const many = $derived(dash.selection.length > 1);
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && (menu = null)} />
<svelte:document onpointerdown={(e) => menu && !(e.target as HTMLElement).closest('.cmenu') && (menu = null)} />

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
  class="canvas"
  class:dragging={!!drag}
  class:fit={page.fit}
  bind:this={el}
  bind:clientWidth={width}
  style:height="{height}px"
  ondragover={over}
  ondragleave={() => (drop = null)}
  ondrop={dropped}
  onpointerdown={bgDown}
  data-canvas
  data-layout={dash.layout}
>
  {#if dash.edit || drag}
    <div class="grid" style:--cw="{cw + GAP}px" style:--rh="{rh + GAP}px"></div>
  {/if}
  {#if targets && dash.layout !== 'layered'}
    {#each targets as t (t.id)}
      {@const p = px(layout?.get(t.id) ?? t)}
      <div class="ghost" style:left="{p.left}px" style:top="{p.top}px" style:width="{p.width}px" style:height="{p.height}px"></div>
    {/each}
  {/if}
  {#if drop}
    {@const p = px(drop)}
    <div class="ghost" style:left="{p.left}px" style:top="{p.top}px" style:width="{p.width}px" style:height="{p.height}px"></div>
  {/if}
  {#each page.widgets as w (w.id)}
    {@const db = drag?.ids.includes(w.id) ? drag.boxes.find((b) => b.id === w.id) : undefined}
    {@const b = db ?? layout?.get(w.id) ?? w}
    {@const p = px(b)}
    {@const live = db && drag ? (drag.mode === 'move' ? { l: p.left + drag.dx, t: p.top + drag.dy, w: p.width, h: p.height } : { l: drag.mode === 'w' ? p.left + Math.min(drag.dx, p.width - cw) : p.left, t: p.top, w: Math.max(cw, p.width + (drag.mode === 'e' || drag.mode === 'se' ? drag.dx : drag.mode === 'w' ? -Math.min(drag.dx, p.width - cw) : 0)), h: Math.max(rh, p.height + (drag.mode === 's' || drag.mode === 'se' ? drag.dy : 0)) }) : { l: p.left, t: p.top, w: p.width, h: p.height }}
    <div
      class="slot"
      class:lift={!!db}
      class:sel={dash.edit && dash.isSelected(w.id)}
      class:primary={dash.edit && dash.selected === w.id && many}
      class:section={w.kind === 'section'}
      style:left="{live.l}px"
      style:top="{live.t}px"
      style:width="{live.w}px"
      style:height="{live.h}px"
      style:z-index={db ? 900 + (zOf.get(w.id) ?? 0) : (zOf.get(w.id) ?? 0)}
      oncontextmenu={(e) => openMenu(e, w)}
      data-widget={w.id}
      data-kind={w.kind}
    >
      <Tile {w} onmovestart={w.locked ? undefined : (e) => start(e, w, 'move')} />
      {#if dash.edit && !w.locked}
        <div class="rz e" role="separator" aria-label="Resize width" onpointerdown={(e) => start(e, w, 'e')}></div>
        <div class="rz w" role="separator" aria-label="Resize from left" onpointerdown={(e) => start(e, w, 'w')}></div>
        <div class="rz s" role="separator" aria-label="Resize height" onpointerdown={(e) => start(e, w, 's')}></div>
        <div class="rz se" role="separator" aria-label="Resize" onpointerdown={(e) => start(e, w, 'se')}></div>
      {/if}
    </div>
  {/each}
  {#if marq}
    <div class="marq" style:left="{Math.min(marq.x0, marq.x1)}px" style:top="{Math.min(marq.y0, marq.y1)}px" style:width="{Math.abs(marq.x1 - marq.x0)}px" style:height="{Math.abs(marq.y1 - marq.y0)}px"></div>
  {/if}
  {#if !page.widgets.length}
    <div class="empty">
      <div class="hint">Drag plots, text, images and sections from the left</div>
    </div>
  {/if}
</div>

{#if menu && menuW}
  <div class="cmenu" role="menu" style:left="{menu.x}px" style:top="{menu.y}px" data-menu>
    <button role="menuitem" onclick={() => act(() => dash.duplicate(menuW.id))}>Duplicate<kbd>Ctrl D</kbd></button>
    <button role="menuitem" onclick={() => act(() => dash.copy())}>Copy<kbd>Ctrl C</kbd></button>
    <button role="menuitem" disabled={!dash.canPaste} onclick={() => act(() => dash.paste())}>Paste<kbd>Ctrl V</kbd></button>
    <hr />
    {#if layered}
      <button role="menuitem" onclick={() => act(() => dash.order(menuW.id, 'front'))}>Bring to front</button>
      <button role="menuitem" onclick={() => act(() => dash.order(menuW.id, 'back'))}>Send to back</button>
      <hr />
    {/if}
    {#if many}
      <div class="row" role="group" aria-label="Align">
        <button title="Align left" onclick={() => act(() => dash.align('left'))}>Left</button>
        <button title="Align right" onclick={() => act(() => dash.align('right'))}>Right</button>
        <button title="Align top" onclick={() => act(() => dash.align('top'))}>Top</button>
        <button title="Align bottom" onclick={() => act(() => dash.align('bottom'))}>Bottom</button>
      </div>
      <div class="row" role="group" aria-label="Size">
        <button title="Same size as the last selected" onclick={() => act(() => dash.align('size'))}>Same size</button>
        <button title="Side by side, equal widths" onclick={() => act(() => dash.align('hspread'))}>Side by side</button>
      </div>
      <hr />
    {/if}
    <div class="row" role="group" aria-label="Frame">
      {#each FRAMES as [f, l] (f)}
        <button class:on={(menuW.frame ?? (menuW.kind === 'section' ? 'flat' : 'card')) === f} onclick={() => act(() => dash.updateMany([...dash.selection], { frame: f }))}>{l}</button>
      {/each}
    </div>
    <button role="menuitem" onclick={() => act(() => dash.updateMany([...dash.selection], { hideTitle: !menuW.hideTitle || undefined }))}>{menuW.hideTitle ? 'Show title bar' : 'Hide title bar'}</button>
    <button role="menuitem" onclick={() => act(() => dash.updateMany([...dash.selection], { locked: !menuW.locked || undefined }))}>{menuW.locked ? 'Unlock' : 'Lock in place'}</button>
    {#if dash.doc.pages.length > 1}
      <hr />
      <span class="lbl">Move to page</span>
      {#each dash.doc.pages as p, i (p.id)}
        {#if i !== dash.page}
          <button role="menuitem" onclick={() => act(() => dash.moveToPage([...dash.selection], i))}>{p.name}</button>
        {/if}
      {/each}
    {/if}
    <hr />
    <button role="menuitem" class="danger" onclick={() => act(() => dash.removeMany([...dash.selection]))}>Delete{many ? ` ${dash.selection.length} tiles` : ''}<kbd>Del</kbd></button>
  </div>
{/if}

<style>
  .canvas {
    position: relative;
    min-height: 100%;
    touch-action: none;
  }
  .canvas.fit {
    min-height: 0;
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
    opacity: 0.92;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.18);
  }
  .slot.sel {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .slot.sel.primary {
    outline-width: 3px;
  }
  .ghost {
    position: absolute;
    border-radius: var(--radius);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    border: 1.5px dashed var(--accent);
    pointer-events: none;
    transition: all 0.1s ease;
    z-index: 800;
  }
  .marq {
    position: absolute;
    border: 1px solid var(--accent);
    background: color-mix(in srgb, var(--accent) 8%, transparent);
    pointer-events: none;
    z-index: 950;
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
  .cmenu {
    position: fixed;
    z-index: 1000;
    min-width: 210px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 4px;
    display: flex;
    flex-direction: column;
    font-size: var(--fs-sm);
  }
  .cmenu button {
    all: unset;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 5px 8px;
    border-radius: var(--radius-sm);
    color: var(--ink);
    cursor: pointer;
  }
  .cmenu button:hover:not(:disabled) {
    background: var(--surface-hover);
  }
  .cmenu button:disabled {
    color: var(--ink-3);
    cursor: default;
  }
  .cmenu button.danger {
    color: var(--status-critical);
  }
  .cmenu kbd {
    font: inherit;
    font-size: var(--fs-xs);
    color: var(--ink-3);
  }
  .cmenu hr {
    border: 0;
    border-top: 1px solid var(--grid);
    margin: 4px 2px;
  }
  .cmenu .row {
    display: flex;
    gap: 2px;
  }
  .cmenu .row button {
    flex: 1;
    justify-content: center;
    padding: 4px 4px;
    font-size: var(--fs-xs);
    border: 1px solid var(--border);
  }
  .cmenu .row button.on {
    border-color: var(--accent);
    color: var(--accent);
  }
  .cmenu .lbl {
    padding: 2px 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
