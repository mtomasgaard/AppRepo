<!--
  One tool call on demand: its arguments and `sent` - exactly what went to the model (the user's
  record of what left the machine). Text only.
-->
<script lang="ts">
  import type { Call } from './store.svelte';
  import { seconds } from './describe';

  let { call }: { call: Call } = $props();
  const args = $derived(JSON.stringify(call.args ?? {}, null, 1));
</script>

<div class="cd" data-call={call.tool}>
  <div class="hd">
    <span class="mono tool">{call.tool}</span>
    {#if call.status && call.status !== 'ok'}<span class="st {call.status}">{call.status}</span>{/if}
    <span class="dim">{seconds(call.ms)}{call.bytes != null ? ` · ${call.bytes.toLocaleString()} B sent${call.truncated ? ' (cut)' : ''}` : ''}</span>
  </div>
  {#if call.summary}<div class="sum">{call.summary}</div>{/if}
  {#if args !== '{}'}
    <details>
      <summary>Arguments</summary>
      <pre data-args>{args}</pre>
    </details>
  {/if}
  {#if call.sent != null}
    <details>
      <summary>Sent to the model</summary>
      <pre data-sent>{call.sent}</pre>
    </details>
  {/if}
</div>

<style>
  .cd {
    padding: 6px 0 4px;
    border-top: 1px solid var(--border);
    font-size: var(--fs-sm);
  }
  .cd:first-child {
    border-top: 0;
  }
  .hd {
    display: flex;
    gap: 8px;
    align-items: baseline;
  }
  .tool {
    color: var(--ink);
  }
  .dim {
    color: var(--ink-2);
    margin-left: auto;
    font-size: var(--fs-xs);
  }
  .st {
    font-size: var(--fs-xs);
    color: var(--status-critical);
  }
  .st.denied {
    color: var(--ink-2);
  }
  .sum {
    color: var(--ink-2);
    margin: 2px 0;
    overflow-wrap: anywhere;
  }
  details summary {
    cursor: pointer;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    padding: 2px 0;
  }
  pre {
    margin: 2px 0 4px;
    max-height: 220px;
    overflow: auto;
    padding: 6px 8px;
    background: var(--surface-2);
    border-radius: var(--radius-xs);
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
