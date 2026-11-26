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

  // each view starts at its top: the content pane is shared, and a scroll position left by a
  // long page (the overview's tables) showed the next view cut off
  let contentEl = $state<HTMLElement>();
  $effect(() => {
    void ui.view;
    if (contentEl) contentEl.scrollTop = 0;
  });
</script>

<div class="shell">
  <nav class="side" aria-label="Views">
    <div class="brand">
      <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="10" fill="none" stroke="var(--accent)" stroke-width="1.6" />
        <path d="M8 4.5v15M12 2.2v19.6M16 4.5v15" stroke="var(--ink-2)" stroke-width="1.2" fill="none" />
        <path d="M5 9.5h14M3.5 14.5h17" stroke="var(--accent)" stroke-width="1.6" fill="none" />
      </svg>
      <span>LogAtlas</span>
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
</div>

<style>
  .shell {
    display: grid;
    grid-template-columns: var(--sidebar-w) minmax(0, 1fr);
    height: 100%;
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
  }
</style>
