<!--
  Application frame: an icon rail (brand, view navigation with hover labels, the assistant when it
  is on, project card and theme at the foot - the views get the width; see SimAtlas),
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
  /** the rail's foot: project card and theme choice open as small pop-overs beside the rail */
  let footPop = $state<'project' | 'theme' | null>(null);
  const themeNow = $derived(themeOptions.find((t) => t.value === ui.themePref) ?? themeOptions[0]);
  function closePop(e: PointerEvent) {
    if (footPop && !(e.target as HTMLElement).closest?.('.foot')) footPop = null;
  }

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
  const SIDEBAR_W = 52;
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

<svelte:window bind:innerWidth={winW} onkeydown={shortcut} onpointerdown={closePop} />

<div class="shell" class:with-panel={showPanel && panelBeside} style:--panel-w="{panelW}px">
  <nav class="side" aria-label="Views">
    <div class="brand" title="LogAtlas">
      <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="10" fill="none" stroke="var(--accent)" stroke-width="1.6" />
        <path d="M8 4.5v15M12 2.2v19.6M16 4.5v15" stroke="var(--ink-2)" stroke-width="1.2" fill="none" />
        <path d="M5 9.5h14M3.5 14.5h17" stroke="var(--accent)" stroke-width="1.6" fill="none" />
      </svg>
    </div>

    <ul>
      {#each VIEWS as v (v.id)}
        {@const disabled = v.needsProject && !project.summary}
        <li>
          <button
            type="button"
            class:active={ui.view === v.id}
            aria-current={ui.view === v.id ? 'page' : undefined}
            aria-label={v.label}
            class:dim={disabled}
            onclick={() => go(v.id)}
          >
            <Icon name={v.icon} size={18} />
            <span class="tip" role="tooltip"><b>{v.label}</b>{disabled ? `${v.description} Open a project first.` : v.description}</span>
          </button>
        </li>
      {/each}
      {#if assistant.available}
        <li class="ask" class:waiting={assistant.pending.length > 0} class:busy={assistant.busy && !assistant.pending.length}>
          <IconButton icon="assistant" label="Assistant (Ctrl+I)" pressed={assistant.open} onclick={() => assistant.toggle()} data-assistant-toggle />
        </li>
      {/if}
    </ul>

    <div class="foot">
      {#if project.summary}
        <div class="pop-anchor">
          <button type="button" class="rail-btn" class:on={footPop === 'project'} aria-label="Project: {project.summary.name}"
            aria-expanded={footPop === 'project'} onclick={() => (footPop = footPop === 'project' ? null : 'project')}>
            <Icon name="folder" size={17} />
          </button>
          {#if footPop === 'project'}
            <div class="pop proj" role="dialog" aria-label="Project">
              <span class="lbl">Project</span>
              <span class="name">{project.summary.name}</span>
              {#if project.summary.attribution}<span class="attr">{project.summary.attribution}</span>{/if}
              {#if project.summary.path}<span class="path" title={project.summary.path}>{project.summary.path}</span>{/if}
            </div>
          {/if}
        </div>
      {/if}
      <div class="pop-anchor">
        <button type="button" class="rail-btn" class:on={footPop === 'theme'} aria-label="Theme: {themeNow.label}"
          aria-expanded={footPop === 'theme'} onclick={() => (footPop = footPop === 'theme' ? null : 'theme')}>
          <Icon name={themeNow.icon} size={17} />
        </button>
        {#if footPop === 'theme'}
          <div class="pop theme" role="dialog" aria-label="Theme">
            <span class="lbl">Theme</span>
            <Segmented label="Theme" size="sm" value={ui.themePref} options={themeOptions} onchange={(v) => ui.setTheme(v)} />
          </div>
        {/if}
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
    display: flex;
    justify-content: center;
    margin-top: 6px;
  }
  .ask.waiting::after,
  .ask.busy::after {
    content: '';
    position: absolute;
    top: 3px;
    right: 7px;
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
    align-items: center;
    min-height: 0;
    background: var(--surface);
    border-right: 1px solid var(--border);
    padding: 10px 0 10px;
    position: relative;
    z-index: 30; /* the hover labels and pop-overs lie over the view */
  }
  .brand {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    margin-bottom: 10px;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  li button {
    position: relative;
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    padding: 0;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
  }
  li button:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  li button.active {
    background: var(--accent-wash);
    color: var(--accent-ink);
  }
  li button.dim:not(.active) {
    color: var(--ink-3);
  }
  /* hover / focus label beside the rail: the name, then the one-line description */
  .tip {
    position: absolute;
    left: calc(100% + 10px);
    top: 50%;
    transform: translateY(-50%);
    width: max-content;
    max-width: 260px;
    padding: 6px 9px;
    border-radius: var(--radius-sm);
    background: var(--surface-2);
    border: 1px solid var(--border);
    box-shadow: 0 4px 14px rgb(0 0 0 / 0.18);
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.4;
    text-align: left;
    white-space: normal;
    pointer-events: none;
    opacity: 0;
    visibility: hidden;
    transition: opacity 0.08s;
  }
  .tip b {
    display: block;
    color: var(--ink);
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  li button:hover .tip,
  li button:focus-visible .tip {
    opacity: 1;
    visibility: visible;
    transition-delay: 0.25s;
  }
  .foot {
    margin-top: auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    padding-top: 8px;
  }
  .pop-anchor {
    position: relative;
  }
  .rail-btn {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
  }
  .rail-btn:hover,
  .rail-btn.on {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .pop {
    position: absolute;
    left: calc(100% + 10px);
    bottom: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 10px 12px;
    border-radius: var(--radius);
    background: var(--surface-2);
    border: 1px solid var(--border);
    box-shadow: 0 6px 20px rgb(0 0 0 / 0.22);
  }
  .pop.proj {
    width: 240px;
  }
  .pop.theme {
    width: max-content;
  }
  .lbl {
    display: block;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    margin-bottom: 2px;
  }
  .name {
    display: block;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .attr {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.4;
    margin-top: 4px;
  }
  .path {
    color: var(--ink-3);
    font-size: var(--fs-xs);
    font-family: var(--font-mono, ui-monospace, monospace);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    margin-top: 4px;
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
