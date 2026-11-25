<!--
  The bottom strip of every linked view: the marking bar, and - in views that show wells in
  space or depth - the collapsible PLOT DOCK under it: the same brushable plots as in
  Statistics, beside the map / 3D scene / log tracks, so a selection made in a plot can be
  watched where it sits in the field (docs/linked-views.md).

  The dock belongs to the shell, not to a view: its plots, their curves and brushes stay as
  they are when the user goes from the Map to the 3D view to the Log viewer.
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import CrossplotPanel from './CrossplotPanel.svelte';
  import DistributionPanel from './DistributionPanel.svelte';
  import { dock, MAX_DOCK_H, MIN_DOCK_H, MIN_PANEL_W } from './dock.svelte';
  import MarkingBar from './MarkingBar.svelte';

  /** 'dock' = bar and plots; 'bar' = the marking bar only (the view has the plots itself) */
  let { mode }: { mode: 'dock' | 'bar' } = $props();

  $effect.pre(() => {
    void project.generation;
    dock.ensureDefaults();
  });

  let width = $state(0);
  const dockable = $derived(mode === 'dock');
  const fit = $derived(Math.max(1, Math.floor(width / MIN_PANEL_W)));
  const open = $derived(dockable && dock.open);
  const shown = $derived(open ? dock.visible(fit) : []);
  /** about a third of the window by default, never more than about half of it */
  let windowH = $state(window.innerHeight);
  const maxH = $derived(Math.min(MAX_DOCK_H, Math.round(windowH * 0.55)));
  const height = $derived(dock.heightFor(windowH));

  // drag the top edge to resize
  let resizing = $state<{ y: number; h: number } | null>(null);
  function onGripDown(e: PointerEvent) {
    resizing = { y: e.clientY, h: height };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }
  function onGripMove(e: PointerEvent) {
    if (resizing) dock.setHeight(resizing.h + (resizing.y - e.clientY), maxH);
  }
  function onGripKey(e: KeyboardEvent) {
    const step = e.key === 'ArrowUp' ? 24 : e.key === 'ArrowDown' ? -24 : 0;
    if (!step) return;
    e.preventDefault();
    dock.setHeight(height + step, maxH);
  }
</script>

<svelte:window bind:innerHeight={windowH} />

<section class="dock" class:open bind:clientWidth={width} aria-label="Marking and plots">
  {#if open}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <div
      class="grip"
      class:on={!!resizing}
      role="separator"
      aria-orientation="horizontal"
      aria-label="Resize the plots (arrow up / down)"
      aria-valuenow={height}
      aria-valuemin={MIN_DOCK_H}
      aria-valuemax={maxH}
      tabindex="0"
      onpointerdown={onGripDown}
      onpointermove={onGripMove}
      onpointerup={() => (resizing = null)}
      onpointercancel={() => (resizing = null)}
      onkeydown={onGripKey}
    ></div>
  {/if}
  <MarkingBar {dockable} {fit} narrow={width < 1000} />
  {#if open}
    <div class="panels" style:height="{height}px">
      {#each shown as id (id)}
        {#if id === 'dist'}
          <DistributionPanel {height} />
        {:else}
          <CrossplotPanel {height} kind={id === 'depth' ? 'depth' : 'xy'} />
        {/if}
      {/each}
    </div>
  {/if}
</section>

<style>
  .dock {
    flex: none;
    position: relative;
    background: var(--surface);
    min-width: 0;
    z-index: 15;
  }
  .grip {
    position: absolute;
    left: 0;
    right: 0;
    top: -3px;
    height: 7px;
    cursor: ns-resize;
    z-index: 2;
    touch-action: none;
  }
  .grip::after {
    content: '';
    position: absolute;
    left: 50%;
    top: 2px;
    width: 36px;
    height: 3px;
    margin-left: -18px;
    border-radius: 2px;
    background: var(--axis);
    opacity: 0;
    transition: opacity 0.12s;
  }
  .grip:hover::after,
  .grip.on::after,
  .grip:focus-visible::after {
    opacity: 1;
  }
  .panels {
    display: flex;
    border-top: 1px solid var(--border);
    min-width: 0;
    overflow: hidden;
  }
  .panels > :global(.panel + .panel) {
    border-left: 1px solid var(--border);
  }
</style>
