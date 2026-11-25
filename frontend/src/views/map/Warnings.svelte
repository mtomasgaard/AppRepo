<!-- Backend warnings / caveats, shown prominently (few wells make auto-fits weak). -->
<script lang="ts">
  import Icon from '$lib/ui/Icon.svelte';

  interface Props {
    items: string[];
    /** neutral explanation instead of a warning */
    tone?: 'warning' | 'info';
  }
  let { items, tone = 'warning' }: Props = $props();
</script>

{#if items.length}
  <ul class="warn {tone}" role={tone === 'warning' ? 'alert' : undefined}>
    {#each items as w, i (i)}
      <li><span class="ic"><Icon name={tone === 'warning' ? 'warning' : 'info'} size={14} /></span><span>{w}</span></li>
    {/each}
  </ul>
{/if}

<style>
  .warn {
    list-style: none;
    margin: 0;
    padding: 8px 10px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    border-radius: var(--radius-sm);
    font-size: var(--fs-sm);
    line-height: 1.4;
    color: var(--ink);
  }
  .warning {
    background: color-mix(in srgb, var(--status-warning) 14%, transparent);
    border: 1px solid color-mix(in srgb, var(--status-warning) 45%, transparent);
  }
  .info {
    background: var(--surface-2);
    border: 1px solid var(--border);
  }
  li {
    display: flex;
    gap: 6px;
    align-items: flex-start;
  }
  .ic {
    flex: none;
    margin-top: 1px;
    color: var(--ink-2);
  }
</style>
