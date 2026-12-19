<!--
  Shows an ApiCallError (or any error). User errors show the message as written by
  the backend; internal / protocol errors add an expandable trace.
  <ErrorNotice error={q.error} onretry={q.refetch} />
-->
<script lang="ts">
  import { toApiError } from '$lib/api/client';
  import Icon from './Icon.svelte';
  import Button from './Button.svelte';

  interface Props {
    error: unknown;
    title?: string;
    onretry?: () => void;
    compact?: boolean;
  }
  let { error, title, onretry, compact = false }: Props = $props();
  const e = $derived(error ? toApiError(error) : null);
  const isUser = $derived(e?.kind === 'user');
</script>

{#if e}
  <div class="err" class:user={isUser} class:compact role="alert">
    <span class="ic"><Icon name={isUser ? 'info' : 'error'} size={16} /></span>
    <div class="body">
      <div class="t">{title ?? (isUser ? 'Nothing to show' : 'Something went wrong')}</div>
      <p class="m">{e.message}</p>
      {#if !isUser && e.trace}
        <details>
          <summary>Technical details{e.method ? ` (${e.method})` : ''}</summary>
          <pre>{e.trace}</pre>
        </details>
      {/if}
      {#if onretry}
        <div class="act"><Button size="sm" icon="refresh" onclick={onretry}>Retry</Button></div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .err {
    display: flex;
    gap: 10px;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-left: 3px solid var(--status-critical);
    border-radius: var(--radius-sm);
    background: var(--surface);
    min-width: 0;
  }
  .err.user {
    border-left-color: var(--axis);
  }
  .err.compact {
    padding: 8px 10px;
  }
  .ic {
    color: var(--status-critical);
    padding-top: 1px;
  }
  .user .ic {
    color: var(--ink-2);
  }
  .body {
    min-width: 0;
    flex: 1;
  }
  .t {
    font-weight: 600;
  }
  .m {
    color: var(--ink-2);
    margin-top: 2px;
    overflow-wrap: anywhere;
  }
  details {
    margin-top: 6px;
  }
  summary {
    cursor: pointer;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  pre {
    margin: 6px 0 0;
    padding: 8px;
    max-height: 240px;
    overflow: auto;
    background: var(--surface-2);
    border-radius: 4px;
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    white-space: pre;
  }
  .act {
    margin-top: 8px;
  }
</style>
