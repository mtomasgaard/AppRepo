<!--
  Explains why there is nothing to show and what to do.
  <EmptyState title="No samples match the filter" message="Widen the zones or relax the cutoffs." icon="filter" />
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon, { type IconName } from './Icon.svelte';

  interface Props {
    title: string;
    message?: string;
    icon?: IconName;
    compact?: boolean;
    children?: Snippet;
  }
  let { title, message, icon = 'info', compact = false, children }: Props = $props();
</script>

<div class="empty" class:compact>
  <span class="ic"><Icon name={icon} size={compact ? 18 : 22} /></span>
  <div class="t">{title}</div>
  {#if message}<p class="m">{message}</p>{/if}
  {#if children}<div class="extra">{@render children()}</div>{/if}
</div>

<style>
  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    gap: 6px;
    padding: 48px 24px;
    color: var(--ink-2);
    flex: 1;
  }
  .empty.compact {
    padding: 20px 12px;
  }
  .ic {
    color: var(--ink-3);
    margin-bottom: 2px;
  }
  .t {
    color: var(--ink);
    font-weight: 600;
  }
  .m {
    max-width: 420px;
  }
  .extra {
    margin-top: 8px;
  }
</style>
