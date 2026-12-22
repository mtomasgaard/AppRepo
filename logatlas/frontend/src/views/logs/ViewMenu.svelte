<!--
  "Show" menu of the log viewer: what is drawn, in one popover instead of a row of switches above
  the tracks. The page passes the controls.
    <ViewMenu><Toggle label="Picks" … /></ViewMenu>
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { keepInViewport } from '$lib/ui/popover';

  let { children }: { children: Snippet } = $props();
  let open = $state(false);
  let root = $state<HTMLElement>();
</script>

<svelte:window onpointerdown={(e) => open && root && !root.contains(e.target as Node) && (open = false)}
  onkeydowncapture={(e) => { if (open && e.key === 'Escape') { open = false; e.preventDefault(); } }} />

<div class="menu" bind:this={root}>
  <button type="button" class="btn" class:on={open} aria-expanded={open} aria-haspopup="dialog" title="What the log plot shows"
    aria-label="Show" onclick={() => (open = !open)} data-logs-show>
    <Icon name="eye" size={15} /><span class="t">Show</span><Icon name="chevronDown" size={14} />
  </button>
  {#if open}
    <div class="pop" use:keepInViewport role="dialog" aria-label="Show in the log plot">{@render children()}</div>
  {/if}
</div>

<style>
  .menu {
    position: relative;
  }
  .btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
  }
  .btn :global(svg) {
    color: var(--ink-2);
  }
  .btn:hover {
    border-color: var(--axis);
  }
  .btn.on {
    border-color: var(--accent);
  }
  .pop {
    position: absolute;
    top: calc(100% + 4px);
    left: 0;
    z-index: 50;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 10px;
    width: max-content;
    max-width: 340px;
    overflow-y: auto;
    padding: 12px 14px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
  }
  @container view (max-width: 1240px) {
    .t {
      display: none;
    }
  }
</style>
