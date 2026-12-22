<!--
  The dashboard: top bar (name, pages, marking and filter chips, open / new / save, undo / redo,
  edit and assistant toggles), then the canvas. Edit mode adds the palette on the left and the
  properties panel on the right; view mode gives the whole width to the visuals.
-->
<script lang="ts">
  import { tick, untrack } from 'svelte';
  import { dash } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Canvas from './Canvas.svelte';
  import GroupProps from './GroupProps.svelte';
  import Tile from './Tile.svelte';
  import Palette from './Palette.svelte';
  import WidgetProps from './WidgetProps.svelte';
  import DashProps from './DashProps.svelte';
  import AiPanel from './AiPanel.svelte';
  import { app } from '$lib/state/app.svelte';
  import { call } from '$lib/api/client';
  import { applyTint } from '$lib/charts/colors';

  // the dashboard's palette brings its neutral tint (page, ink, grid) before tiles draw
  $effect.pre(() => applyTint(dash.doc.palette));

  /** the Assistant button: not there when the host has none or it is off (DASHATLAS_AI=off); where only its runtime is missing, the panel says how to set it up */
  let assistant = $state(false);
  call<{ mode: string }>('ai_status', {}, { track: false }).then((s) => (assistant = s.mode !== 'off'), () => {});
  let ai = $state(false);
  let renaming = $state<number | null>(null);
  let openMenu = $state(false);
  let saving = $state(false);
  let note = $state<string | null>(null);

  const sel = $derived(dash.widget(dash.selected));
  const many = $derived(dash.selection.length > 1);
  let scrollH = $state(800);
  const maxed = $derived(dash.widget(dash.maxed));

  async function save() {
    saving = true;
    try {
      await dash.save();
      note = 'Saved';
    } catch (e) {
      note = (e as Error).message;
    } finally {
      saving = false;
      setTimeout(() => (note = null), 2000);
    }
  }

  function key(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (t.closest('input, textarea, select, [contenteditable]')) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 'z' && !e.shiftKey) {
      e.preventDefault();
      dash.undo();
    } else if (mod && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey))) {
      e.preventDefault();
      dash.redo();
    } else if (mod && e.key.toLowerCase() === 's') {
      e.preventDefault();
      void save();
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && dash.edit && dash.selection.length) {
      e.preventDefault();
      dash.removeMany([...dash.selection]);
    } else if (dash.edit && mod && e.key.toLowerCase() === 'c' && dash.selection.length) {
      const ts = window.getSelection();
      if (ts && !ts.isCollapsed && ts.toString().trim()) return; // copying text from a tile
      e.preventDefault();
      dash.copy();
    } else if (dash.edit && mod && e.key.toLowerCase() === 'v' && dash.canPaste) {
      e.preventDefault();
      dash.paste();
    } else if (dash.edit && mod && e.key.toLowerCase() === 'd' && dash.selected) {
      e.preventDefault();
      dash.duplicate(dash.selected);
    } else if (dash.edit && mod && e.key.toLowerCase() === 'a') {
      e.preventDefault();
      dash.selection = dash.cur.widgets.map((w) => w.id);
    } else if (dash.edit && dash.selection.length && e.key.startsWith('Arrow') && !dash.maxed) {
      e.preventDefault();
      const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key] ?? [0, 0];
      dash.nudge(d[0], d[1], e.shiftKey);
    } else if (e.key === 'Escape') {
      if (leaving) leaving = null;
      else if (openMenu) openMenu = false;
      else if (dash.maxed) dash.maxed = null;
      else if (data.marking) data.clearMarking();
      else dash.selected = null;
    }
  }
  // opening another dashboard replaces this one: ask first when there are unsaved changes
  let leaving = $state<(() => unknown) | null>(null);
  function leave(go: () => unknown) {
    openMenu = false;
    if (dash.dirty) leaving = go;
    else void go();
  }
  async function saveAndLeave() {
    const go = leaving;
    await save();
    leaving = null;
    if (!dash.dirty) void go?.(); // a failed save keeps the changes and says why
  }

  // a narrow window: the properties open with a selection, and the canvas keeps its width (it
  // scrolls sideways) instead of squeezing every tile
  let bodyW = $state(0);
  const narrow = $derived(bodyW > 0 && bodyW < 1240);
  let propsPref = $state<boolean | null>(null);
  const propsShown = $derived(propsPref ?? (!narrow || dash.selection.length > 0));
  const canvasMin = $derived(dash.edit && !dash.cur.fit ? (narrow ? Math.max(640, bodyW - 210 - 28) : 780) : 0);
  $effect(() => {
    const id = dash.selected;
    if (!id || !untrack(() => narrow && dash.edit)) return;
    void tick().then(() => document.querySelector(`[data-widget="${id}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
  });

  function focusFirst(node: HTMLElement) {
    node.querySelector('button')?.focus();
  }
  function focus(node: HTMLInputElement) {
    node.focus();
    node.select();
  }
</script>

<svelte:window onkeydown={key} />

<div class="dv" class:edit={dash.edit} class:ai>
  <header class="top">
    <div class="name" title={dash.doc.description}>
      <b>{dash.doc.name}</b>{#if dash.dirty}<i class="dot" title="Unsaved changes"></i>{/if}
    </div>
    <nav class="pages" aria-label="Pages">
      {#each dash.doc.pages as p, i (p.id)}
        {#if renaming === i}
          <input class="ren" value={p.name} use:focus onblur={(e) => ((renaming = null), e.currentTarget.value.trim() && e.currentTarget.value !== p.name && dash.renamePage(i, e.currentTarget.value.trim()))} onkeydown={(e) => (e.key === 'Enter' || e.key === 'Escape') && e.currentTarget.blur()} aria-label="Page name" />
        {:else}
          <button class="tab" class:on={dash.page === i} aria-current={dash.page === i ? 'page' : undefined} onclick={() => ((dash.page = i), (dash.selected = null), (dash.maxed = null))} ondblclick={() => dash.edit && (renaming = i)} data-page={i}>
            {p.name}
            {#if dash.edit && dash.page === i && dash.doc.pages.length > 1}
              <span class="x" role="button" tabindex="-1" aria-label="Remove page" onclick={(e) => (e.stopPropagation(), dash.removePage(i))} onkeydown={() => {}}>×</span>
            {/if}
          </button>
        {/if}
      {/each}
      {#if dash.edit}<IconButton icon="plus" size="sm" label="Add page" onclick={() => dash.addPage()} />{/if}
    </nav>
    <div class="grow"></div>
    {#if data.marking}
      <button class="chip mark" onclick={() => data.clearMarking()} title="Clear marking (Esc)" data-marking-chip>
        <i></i>{fmt.int(data.marking.count)} marked<Icon name="x" size={12} />
      </button>
    {/if}
    {#if data.filters.length}
      <button class="chip" onclick={() => data.clearFilters()} title="Clear all filters">
        <Icon name="filter" size={12} />{fmt.plural(data.filters.length, 'filter')}<Icon name="x" size={12} />
      </button>
    {/if}
    {#if note}<span class="note">{note}</span>{/if}
    <div class="acts">
      {#if dash.edit}
        <IconButton icon="panel" label={propsShown ? 'Hide properties' : 'Show properties'} pressed={propsShown} onclick={() => (propsPref = !propsShown)} />
        <IconButton icon="undo" label="Undo (Ctrl+Z)" disabled={!dash.canUndo} onclick={() => dash.undo()} />
        <IconButton icon="redo" label="Redo (Ctrl+Y)" disabled={!dash.canRedo} onclick={() => dash.redo()} />
      {/if}
      <div class="menu">
        <IconButton icon="folder" label="Open a dashboard" pressed={openMenu} onclick={() => (openMenu = !openMenu)} />
        {#if openMenu}
          <div class="pop" role="menu">
            <button role="menuitem" onclick={() => leave(() => dash.newBlank())}><Icon name="plus" size={14} /> New blank dashboard</button>
            <hr />
            {#each dash.list as d (d.id)}
              <button role="menuitem" class:on={d.id === dash.doc.id} onclick={() => leave(() => dash.load(d.id))}>
                <span>{d.name}</span><small>{d.source === 'example' ? 'example' : fmt.plural(d.pages, 'page')}</small>
              </button>
            {/each}
          </div>
        {/if}
      </div>
      <IconButton icon="save" label="Save (Ctrl+S)" disabled={saving} onclick={save} />
      <button class="mode" class:on={dash.edit} onclick={() => ((dash.edit = !dash.edit), (dash.selected = null))} data-edit-toggle>
        <Icon name={dash.edit ? 'eye' : 'pencil'} size={14} />{dash.edit ? 'View' : 'Edit'}
      </button>
      {#if assistant}
        <button class="mode ai" class:on={ai} onclick={() => (ai = !ai)} data-ai-toggle>
          <Icon name="sparkle" size={14} />Assistant
        </button>
      {/if}
    </div>
  </header>

  {#if leaving}
    <div class="veil">
      <div class="ask" role="alertdialog" aria-modal="true" aria-label="Unsaved changes" data-leaving>
        <b>Save changes to “{dash.doc.name}”?</b>
        <div class="row">
          <Button onclick={() => (leaving = null)}>Cancel</Button>
          <Button onclick={() => { const go = leaving; leaving = null; void go?.(); }}>Discard</Button>
          <span use:focusFirst><Button variant="primary" onclick={saveAndLeave} disabled={saving}>Save</Button></span>
        </div>
      </div>
    </div>
  {/if}

  {#if dash.doc.missingSources?.length}
    <div class="missing" role="status" data-missing>
      <Icon name="warning" size={15} />
      <span>Not found: {dash.doc.missingSources.map((s) => (s.app === 'file' ? s.path : (s.sample ?? s.path ?? s.app))).join(', ')}. Tiles that use it stay empty.</span>
      <Button size="sm" onclick={() => (app.view = 'data')}>Open Data</Button>
      <IconButton icon="x" size="sm" label="Hide" onclick={() => (dash.doc.missingSources = undefined)} />
    </div>
  {/if}

  <div class="body" class:noprops={!propsShown} bind:clientWidth={bodyW}>
    {#if dash.edit}<Palette />{/if}
    <div class="stage">
      {#if maxed}
        <div class="max">
          <Tile w={maxed} />
        </div>
      {:else}
        <div class="scroll" bind:clientHeight={scrollH}>
          <div class="hold" style:min-width="{canvasMin}px"><Canvas viewH={scrollH - 24} /></div>
        </div>
      {/if}
    </div>
    {#if dash.edit && propsShown}
      <aside class="props" aria-label="Properties">
        <div class="ph">
          {#if many}
            <b>{dash.selection.length} tiles</b>
            <IconButton icon="x" size="sm" label="Done" onclick={() => (dash.selected = null)} />
          {:else if sel}
            <b>{sel.kind === 'plot' ? 'Plot' : sel.kind[0].toUpperCase() + sel.kind.slice(1)}</b>
            <IconButton icon="x" size="sm" label="Done" onclick={() => (dash.selected = null)} />
          {:else}
            <b>Dashboard</b>
          {/if}
        </div>
        <div class="pb">
          {#if many}
            <GroupProps />
          {:else if sel}
            {#key sel.id}<WidgetProps w={sel} />{/key}
          {:else}
            <DashProps />
          {/if}
        </div>
      </aside>
    {/if}
    {#if ai}<AiPanel onclose={() => (ai = false)} />{/if}
  </div>
</div>

<svelte:document onpointerdown={(e) => openMenu && !(e.target as HTMLElement).closest('.menu') && (openMenu = false)} />

<style>
  .dv {
    display: flex;
    flex-direction: column;
    height: 100%;
  }
  .top {
    display: flex;
    align-items: center;
    gap: 12px;
    height: 46px;
    flex: none;
    padding: 0 10px 0 16px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
  .name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-md);
    max-width: 280px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ink-3);
    flex: none;
  }
  .pages {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
    overflow-x: auto;
  }
  .tab {
    all: unset;
    cursor: pointer;
    padding: 5px 10px;
    border-radius: var(--radius-sm);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    white-space: nowrap;
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .tab:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .tab.on {
    background: var(--accent-wash);
    color: var(--accent-ink);
    font-weight: 600;
  }
  .tab:focus-visible {
    box-shadow: var(--focus-ring);
  }
  .x {
    display: grid;
    place-items: center;
    width: 18px;
    height: 18px;
    margin: 0 -6px 0 -2px;
    border-radius: 4px;
    opacity: 0.85;
  }
  .x:hover {
    background: var(--surface-hover);
    opacity: 1;
  }
  .ren {
    height: 26px;
    width: 120px;
    border: 1px solid var(--accent);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 0 6px;
  }
  .grow {
    flex: 1;
  }
  .chip {
    all: unset;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 26px;
    padding: 0 10px;
    border-radius: 13px;
    border: 1px solid var(--border-strong);
    font-size: var(--fs-sm);
    color: var(--ink);
    white-space: nowrap;
  }
  .chip.mark i {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--mark);
  }
  .chip:hover {
    background: var(--surface-hover);
  }
  .note {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .acts {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .mode {
    all: unset;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 30px;
    padding: 0 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-strong);
    font-size: var(--fs-sm);
    color: var(--ink);
    margin-left: 4px;
  }
  .mode:hover {
    background: var(--surface-hover);
  }
  .mode.on {
    background: var(--accent-wash);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .mode:focus-visible {
    box-shadow: var(--focus-ring);
  }
  .menu {
    position: relative;
  }
  .pop {
    position: absolute;
    right: 0;
    top: 36px;
    z-index: 30;
    width: 280px;
    max-height: 60vh;
    overflow: auto;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 4px;
  }
  .pop button {
    all: unset;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    box-sizing: border-box;
    padding: 7px 10px;
    border-radius: var(--radius-sm);
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .pop button span {
    flex: 1;
  }
  .pop button small {
    color: var(--ink-3);
  }
  .pop button:hover,
  .pop button.on {
    background: var(--surface-hover);
  }
  .pop hr {
    border: 0;
    border-top: 1px solid var(--grid);
    margin: 4px 0;
  }
  .body {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 1fr;
  }
  .edit .body {
    grid-template-columns: 210px 1fr 290px;
  }
  .ai .body {
    grid-template-columns: 1fr 360px;
  }
  .edit.ai .body {
    grid-template-columns: 210px 1fr 290px 360px;
  }
  .edit .body.noprops {
    grid-template-columns: 210px 1fr;
  }
  .edit.ai .body.noprops {
    grid-template-columns: 210px 1fr 360px;
  }
  .hold {
    min-height: 100%;
  }
  .veil {
    position: fixed;
    inset: 0;
    z-index: 60;
    display: grid;
    place-items: center;
    background: color-mix(in srgb, var(--ink) 28%, transparent);
  }
  .ask {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 18px 20px;
    min-width: 320px;
  }
  .ask .row {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 18px;
  }
  .missing {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 12px 6px 16px;
    border-bottom: 1px solid var(--border);
    background: color-mix(in srgb, var(--status-warning) 14%, var(--surface));
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .missing span {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .stage {
    min-width: 0;
    min-height: 0;
    position: relative;
  }
  .scroll {
    position: absolute;
    inset: 0;
    overflow: auto;
    padding: 12px 14px;
  }
  .max {
    position: absolute;
    inset: 10px;
  }
  .props {
    display: flex;
    flex-direction: column;
    min-height: 0;
    border-left: 1px solid var(--border);
    background: var(--surface);
  }
  .ph {
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 38px;
    padding: 0 8px 0 14px;
    border-bottom: 1px solid var(--grid);
    font-size: var(--fs-sm);
    flex: none;
  }
  .pb {
    flex: 1;
    min-height: 0;
    overflow: auto;
    padding: 10px 14px 20px;
  }
</style>
