<!--
  The plots of the plot dock: side by side under the view (`placement="bottom"`, height
  draggable at the top edge) or stacked beside it (`placement="right"`, for views whose own
  content is tall - the log viewer). Which plots are on is the dock's state (dock.svelte.ts);
  how many are shown at once depends on the room: the dock tells the marking bar through
  `dock.fit`. Beside a view in a narrow window the plots lie over its right edge (`overlay`)
  rather than squeezing it - like the Map's results panel.
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import CrossplotPanel from './CrossplotPanel.svelte';
  import DistributionPanel from './DistributionPanel.svelte';
  import LogPanel from './LogPanel.svelte';
  import { dock, MIN_DOCK_H, MIN_PANEL_H, MIN_PANEL_W, ONE_PLOT_H } from './dock.svelte';

  interface Props {
    placement: 'bottom' | 'right';
    /** beside the view but too little room to share: lie over its right edge instead of squeezing it */
    overlay?: boolean;
  }
  let { placement, overlay = false }: Props = $props();

  $effect.pre(() => {
    void project.generation;
    dock.ensureDefaults();
  });

  let width = $state(0);
  let boxH = $state(0);
  let windowH = $state(window.innerHeight);
  const side = $derived(placement === 'right');

  /** bottom: about a third of the window by default, never more than about half of it */
  const rowH = $derived(dock.heightFor(windowH));

  // low plots: one at a time over the full width (the bar's plot buttons act as tabs), not two squashed
  const fit = $derived(
    side ? Math.max(1, Math.floor(boxH / MIN_PANEL_H)) : rowH < ONE_PLOT_H ? 1 : Math.max(1, Math.floor(width / MIN_PANEL_W)),
  );
  $effect(() => {
    dock.fit = fit;
  });
  const shown = $derived(dock.visible(fit));
  /** height of each plot */
  const panelH = $derived(side ? Math.max(MIN_DOCK_H - 20, Math.floor(boxH / Math.max(1, shown.length))) : rowH);

</script>

<svelte:window bind:innerHeight={windowH} />

<section class="panels" class:side class:overlay={side && overlay} style:height={side ? undefined : `${rowH}px`}
  style:top={side && overlay ? `${dock.overlayTop}px` : undefined} bind:clientWidth={width} bind:clientHeight={boxH} aria-label="Plots">
  {#if side ? boxH > 0 : true}
    {#each shown as id (id)}
      {#if id === 'dist'}
        <DistributionPanel height={panelH} />
      {:else if id === 'log'}
        <LogPanel height={panelH} />
      {:else}
        <CrossplotPanel height={panelH} kind={id === 'depth' ? 'depth' : 'xy'} />
      {/if}
    {/each}
  {/if}
</section>

<style>
  .panels {
    display: flex;
    flex: none;
    min-width: 0;
    background: var(--surface);
    border-top: 1px solid var(--border);
  }
  .panels.side {
    flex-direction: column;
    width: clamp(320px, 31%, 400px);
    min-height: 0;
    overflow: hidden;
    border-top: 0;
    border-left: 1px solid var(--border);
  }
  .panels.side.overlay {
    position: absolute;
    right: 0;
    top: 0;
    bottom: 0;
    width: min(360px, 72%);
    z-index: 12;
    box-shadow: var(--shadow-pop);
  }
  .panels:not(.side) > :global(.panel + .panel) {
    border-left: 1px solid var(--border);
  }
  .panels.side > :global(.panel) {
    flex: none;
  }
  .panels.side > :global(.panel + .panel) {
    border-top: 1px solid var(--border);
  }
</style>
