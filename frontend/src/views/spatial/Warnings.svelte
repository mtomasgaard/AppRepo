<!-- Backend warnings shown inline under a chart: quiet, one line each. -->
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
  <ul class="warn {tone}">
    {#each items as w, i (i)}
      <li><span class="ic"><Icon name={tone === 'warning' ? 'warning' : 'info'} size={13} /></span><span>{w}</span></li>
    {/each}
  </ul>
{/if}

<style>
  .warn {
    list-style: none;
    margin: 8px 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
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
    margin-top: 2px;
    color: var(--ink-2);
  }
  .warning .ic {
    color: var(--status-warning);
  }
</style>
