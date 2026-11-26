<!--
  Backend warnings under a chart, folded to ONE line (the first, shortened, and how many more);
  a click unfolds them in full. The chart keeps the space; the warning stays in sight.
-->
<script lang="ts">
  import Icon from '$lib/ui/Icon.svelte';

  interface Props {
    items: string[] | null | undefined;
    /** 'warning' (amber icon) or 'info' (neutral) */
    tone?: 'warning' | 'info';
  }
  let { items, tone = 'warning' }: Props = $props();
</script>

{#if items?.length}
  <details class="warn {tone}" data-spatial-notes>
    <summary title="Show {items.length === 1 ? 'the note' : `all ${items.length} notes`} in full">
      <span class="ic"><Icon name={tone === 'warning' ? 'warning' : 'info'} size={13} /></span>
      <span class="first">{items[0]}</span>
      {#if items.length > 1}<span class="more">+{items.length - 1}</span>{/if}
      <span class="hide">hide</span>
    </summary>
    <ul>
      {#each items as w, i (i)}
        <li><span class="ic"><Icon name={tone === 'warning' ? 'warning' : 'info'} size={13} /></span><span>{w}</span></li>
      {/each}
    </ul>
  </details>
{/if}

<style>
  .warn {
    margin: 8px 0 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  summary {
    display: flex;
    gap: 6px;
    align-items: center;
    cursor: pointer;
    list-style: none;
    min-width: 0;
  }
  summary::-webkit-details-marker {
    display: none;
  }
  .hide,
  .warn[open] .first,
  .warn[open] .more {
    display: none;
  }
  .warn[open] .hide {
    display: inline;
    font-size: var(--fs-xs);
    text-decoration: underline;
  }
  .first {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .more {
    flex: none;
    padding: 0 6px;
    border-radius: 999px;
    border: 1px solid var(--border-strong);
    font-size: var(--fs-xs);
    color: var(--ink);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  li {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    line-height: 1.35;
  }
  .ic {
    flex: none;
    display: grid;
    color: var(--ink-2);
  }
  li .ic {
    margin-top: 2px;
  }
  .warning .ic {
    color: var(--status-warning);
  }
</style>
