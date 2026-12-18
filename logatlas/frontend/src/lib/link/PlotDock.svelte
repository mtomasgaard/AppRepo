<!--
  The bottom strip of every linked view: the MARKING BAR, and - in views that show wells in
  space or depth - the collapsible PLOT DOCK: the same brushable plots as in Statistics,
  beside the map / 3D scene / log tracks, so a selection made in a plot can be watched where
  it sits in the field (docs/linked-views.md).

  The dock belongs to the shell, not to a view: its plots, their curves and brushes stay as
  they are when the user goes from the Map to the 3D view to the Log viewer. Its plots sit
  under the bar ('dock'), or the shell places them beside the view ('dock-right').
-->
<script lang="ts">
  import { dock, MIN_DOCK_H } from './dock.svelte';
  import MarkingBar from './MarkingBar.svelte';
  import PlotPanels from './PlotPanels.svelte';

  /** 'dock' / 'dock-right' = bar and plots (under / beside the view); 'bar' = the marking bar only */
  let { mode }: { mode: 'dock' | 'dock-right' | 'bar' } = $props();

  let width = $state(0);
  let windowH = $state(window.innerHeight);
  const dockable = $derived(mode !== 'bar');
  const below = $derived(mode === 'dock' && dock.open);

  // plots under the bar: drag the dock's top edge to resize them
  const maxH = $derived(dock.maxFor(windowH));
  const height = $derived(dock.heightFor(windowH));
  let resizing = $state<{ y: number; h: number } | null>(null);
  function onGripDown(e: PointerEvent) {
    resizing = { y: e.clientY, h: height };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }
  function onGripMove(e: PointerEvent) {
    if (resizing) dock.setHeight(resizing.h + (resizing.y - e.clientY), windowH);
  }
  /** arrows 8 px, Page up / down 48 px, Home / End the smallest / tallest; (UX-31) */
  function onGripKey(e: KeyboardEvent) {
    const steps: Record<string, number> = { ArrowUp: 8, ArrowDown: -8, PageUp: 48, PageDown: -48 };
    let h: number | null = null;
    if (e.key in steps) h = height + steps[e.key];
    else if (e.key === 'Home') h = MIN_DOCK_H;
    else if (e.key === 'End') h = maxH;
    if (h == null) return;
    e.preventDefault();
    dock.setHeight(h, windowH);
  }
</script>

<svelte:window bind:innerHeight={windowH} />

<section class="dock" bind:clientWidth={width} aria-label="Marking and plots">
  {#if below}
    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <div
      class="grip"
      class:on={!!resizing}
      role="separator"
      aria-orientation="horizontal"
      aria-label="Resize the plots (arrows, Home / End; double-click resets)"
      aria-valuenow={height}
      aria-valuemin={MIN_DOCK_H}
      aria-valuemax={maxH}
      tabindex="0"
      onpointerdown={onGripDown}
      onpointermove={onGripMove}
      onpointerup={() => (resizing = null)}
      onpointercancel={() => (resizing = null)}
      onkeydown={onGripKey}
      ondblclick={() => (dock.frac = null)}
      title="Drag to resize · double-click: default height"
    ></div>
  {/if}
  <MarkingBar {dockable} fit={dock.fit} narrow={width < 1000} />
  {#if below}
    <PlotPanels placement="bottom" />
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
</style>
