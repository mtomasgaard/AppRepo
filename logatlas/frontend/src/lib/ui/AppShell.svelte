<!--
  Application frame: sidebar (brand, view navigation, project + attribution, theme),
  the global filter bar (for views with usesFilter), the scrolling content area and - for
  views that take part in linked selection - the marking bar with the plot dock under it.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import { VIEWS, type ViewId } from '$views/index';
  import { project } from '$lib/state/project.svelte';
  import { ui, type ThemePref } from '$lib/state/ui.svelte';
  import Icon from './Icon.svelte';
  import Segmented from './Segmented.svelte';
  import FilterBar from './FilterBar.svelte';
  import PlotDock from '$lib/link/PlotDock.svelte';
  import PlotPanels from '$lib/link/PlotPanels.svelte';
  import { dock } from '$lib/link/dock.svelte';
  import IconButton from './IconButton.svelte';
  import AssistantPanel from '$lib/assistant/AssistantPanel.svelte';
  import { assistant, MIN_W } from '$lib/assistant/store.svelte';

  interface Props {
    showFilter: boolean;
    /** the active view takes part in linked selection: with the plot dock (under or beside it), or the bar only */
    linked?: 'dock' | 'dock-right' | 'bar';
    children: Snippet;
  }
  let { showFilter, linked, children }: Props = $props();

  const themeOptions: { value: ThemePref; label: string; icon: 'monitor' | 'sun' | 'moon'; iconOnly: boolean }[] = [
    { value: 'system', label: 'Follow system theme', icon: 'monitor', iconOnly: true },
    { value: 'light', label: 'Light theme', icon: 'sun', iconOnly: true },
    { value: 'dark', label: 'Dark theme', icon: 'moon', iconOnly: true },
  ];

  function go(id: ViewId) {
    ui.view = id;
  }

  /** width of the view area: plots beside a view lie over it when the window is too narrow to share */
  let workW = $state(0);

  // ---------------------------------------------------------------- the assistant panel
  // Beside the view when the window leaves the view at least MIN_VIEW_W px (the views re-measure:
  // they size themselves with ResizeObserver); on a narrower window it lies over the view's right
  // part instead, so the analysis keeps its full size and the panel is closed again in one click.
  const MIN_VIEW_W = 760;
  const SIDEBAR_W = 208;
  let winW = $state(typeof window === 'undefined' ? 1480 : window.innerWidth);
  const panelBeside = $derived(winW - SIDEBAR_W - assistant.width >= MIN_VIEW_W);
  const panelW = $derived(panelBeside ? assistant.width : Math.max(MIN_W, Math.min(assistant.width, winW - 56)));
  const showPanel = $derived(assistant.open && assistant.available);
  /** while the edge is dragged: a guide line only; the width (and the views' re-measure) on release */
  let dragW = $state<number | null>(null);
  function startResize(startW: number, e: PointerEvent) {
    e.preventDefault();
    const x0 = e.clientX;
    const el = e.currentTarget as HTMLElement;
    el.setPointerCapture(e.pointerId);
    const maxW = Math.max(MIN_W, winW - SIDEBAR_W - 480);
    const move = (ev: PointerEvent) => (dragW = Math.max(MIN_W, Math.min(maxW, startW + (x0 - ev.clientX))));
    const up = () => {
      el.removeEventListener('pointermove', move);
      el.removeEventListener('pointerup', up);
      el.removeEventListener('pointercancel', up);
      if (dragW !== null) assistant.setWidth(dragW);
      dragW = null;
    };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', up);
  }
  function shortcut(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'i' && assistant.available) {
      e.preventDefault();
      assistant.toggle();
    }
  }

  // each view starts at its top: the content pane is shared, and a scroll position left by a
  // long page (the overview's tables) showed the next view cut off
  let contentEl = $state<HTMLElement>();
  $effect(() => {
    void ui.view;
    if (contentEl) contentEl.scrollTop = 0;
  });
</script>

<svelte:window bind:innerWidth={winW} onkeydown={shortcut} />

<div class="shell" class:with-panel={showPanel && panelBeside} style:--panel-w="{panelW}px">
  <nav class="side" aria-label="Views">
    <div class="brand">
      <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="10" fill="none" stroke="var(--accent)" stroke-width="1.6" />
        <path d="M8 4.5v15M12 2.2v19.6M16 4.5v15" stroke="var(--ink-2)" stroke-width="1.2" fill="none" />
        <path d="M5 9.5h14M3.5 14.5h17" stroke="var(--accent)" stroke-width="1.6" fill="none" />
      </svg>
      <span>LogAtlas</span>
      {#if assistant.available}
        <span class="ask" class:waiting={assistant.pending.length > 0} class:busy={assistant.busy && !assistant.pending.length}>
          <IconButton icon="assistant" label="Assistant (Ctrl+I)" pressed={assistant.open} onclick={() => assistant.toggle()} data-assistant-toggle />
        </span>
      {/if}
    </div>

    <ul>
      {#each VIEWS as v (v.id)}
        {@const disabled = v.needsProject && !project.summary}
        <li>
          <button
            type="button"
            class:active={ui.view === v.id}
            aria-current={ui.view === v.id ? 'page' : undefined}
            title={disabled ? `${v.description} Open a project first.` : v.description}
            class:dim={disabled}
            onclick={() => go(v.id)}
          >
            <Icon name={v.icon} size={16} />
            <span>{v.label}</span>
          </button>
        </li>
      {/each}
    </ul>

    <div class="foot">
      {#if project.summary}
        <div class="proj" title={project.summary.path ?? project.summary.name}>
          <span class="lbl">Project</span>
          <span class="name">{project.summary.name}</span>
          {#if project.summary.attribution}
            <span class="attr">{project.summary.attribution}</span>
          {/if}
        </div>
      {/if}
      <div class="theme">
        <span class="lbl">Theme</span>
        <Segmented label="Theme" size="sm" value={ui.themePref} options={themeOptions} onchange={(v) => ui.setTheme(v)} />
      </div>
    </div>
  </nav>

  <div class="main">
    {#if showFilter && project.summary}
      <FilterBar />
    {/if}
    <div class="work" bind:clientWidth={workW}>
      <main class="content" id="content" bind:this={contentEl}>
        {@render children()}
      </main>
      {#if linked === 'dock-right' && project.summary && dock.open}
        <PlotPanels placement="right" overlay={workW < 1240} />
      {/if}
    </div>
    {#if linked && project.summary}
      <PlotDock mode={linked} />
    {/if}
  </div>
  {#if showPanel}
    <AssistantPanel overlay={!panelBeside} width={panelW} onresize={startResize} />
    {#if dragW !== null}<div class="guide" style:right="{dragW}px"></div>{/if}
  {/if}
</div>

<style>
  .shell {
    position: relative;
    display: grid;
    grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
    height: 100%;
  }
  .shell.with-panel {
    grid-template-columns: var(--sidebar-w) minmax(0, 1fr) var(--panel-w);
  }
  .ask {
    position: relative;
    margin: -4px -4px -4px auto;
  }
  .ask.waiting::after,
  .ask.busy::after {
    content: '';
    position: absolute;
    top: 3px;
    right: 3px;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--status-warning);
    box-shadow: 0 0 0 2px var(--surface);
    pointer-events: none;
  }
  .ask.busy::after {
    background: var(--accent);
  }
  .guide {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: var(--accent);
    z-index: 50;
    pointer-events: none;
  }
  .side {
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--surface);
    border-right: 1px solid var(--border);
    padding: 14px 10px 12px;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 2px 8px 16px;
    font-weight: 650;
    font-size: var(--fs-md);
    letter-spacing: -0.01em;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  li button {
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    height: 32px;
    padding: 0 10px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    font-size: var(--fs);
    cursor: pointer;
    text-align: left;
  }
  li button:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  li button.active {
    background: var(--accent-wash);
    color: var(--accent-ink);
    font-weight: 500;
  }
  li button.dim:not(.active) {
    color: var(--ink-3);
  }
  .foot {
    margin-top: auto;
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 12px 8px 0;
    border-top: 1px solid var(--border);
  }
  .lbl {
    display: block;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    margin-bottom: 2px;
  }
  .proj {
    min-width: 0;
  }
  .name {
    display: block;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .attr {
    display: -webkit-box;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    -webkit-box-orient: vertical;
    overflow: hidden;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.4;
    margin-top: 4px;
  }
  .theme {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .theme .lbl {
    margin: 0;
  }
  .main {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .work {
    flex: 1;
    min-height: 0;
    min-width: 0;
    display: flex;
    position: relative;
  }
  .content {
    flex: 1;
    min-width: 0;
    min-height: 0;
    overflow: auto;
    position: relative;
    /* the views' breakpoints are container queries on this box (app.css): with the assistant
       panel beside it, a view lays out as in a window narrower by the panel */
    container: view / inline-size;
  }
</style>
