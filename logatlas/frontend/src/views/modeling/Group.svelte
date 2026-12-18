<!-- A collapsible parameter group (Petrel-style tab order, stacked). Open state survives navigation. -->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { modeling } from './store.svelte';

  interface Props {
    id: string;
    title: string;
    /** one-line summary shown when collapsed (and beside the title) */
    summary?: string;
    children: Snippet;
  }
  let { id, title, summary, children }: Props = $props();
  const open = $derived(modeling.open[id] ?? false);
</script>

<section class="grp" class:open>
  <button type="button" class="head" aria-expanded={open} onclick={() => (modeling.open[id] = !open)}>
    <Icon name={open ? 'chevronDown' : 'chevronRight'} size={14} />
    <span class="t">{title}</span>
    {#if summary}<span class="sum">{summary}</span>{/if}
  </button>
  {#if open}
    <div class="body">{@render children()}</div>
  {/if}
</section>

<style>
  .grp {
    border-bottom: 1px solid var(--border);
  }
  .head {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 9px 12px;
    border: 0;
    background: transparent;
    color: var(--ink);
    font: inherit;
    cursor: pointer;
    text-align: left;
  }
  .head:hover {
    background: var(--surface-hover);
  }
  .head:focus-visible {
    outline: none;
    box-shadow: inset var(--focus-ring);
  }
  .t {
    font-weight: 600;
    flex: none;
  }
  .sum {
    margin-left: auto;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }
  .body {
    padding: 2px 14px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
</style>
