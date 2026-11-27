<!--
  An assistant answer as elements (markdown.ts). Text interpolation only - never {@html}:
  whatever the model wrote stays text (docs/assistant.md section 9).
-->
<script lang="ts">
  import { parse, type Inline } from './markdown';

  let { text }: { text: string } = $props();
  const blocks = $derived(parse(text));
</script>

{#snippet inl(parts: Inline[])}
  {#each parts as p, k (k)}
    {#if p.t === 'b'}<strong>{p.s}</strong>{:else if p.t === 'i'}<em>{p.s}</em>{:else if p.t === 'code'}<code>{p.s}</code>{:else}{p.s}{/if}
  {/each}
{/snippet}

<div class="md">
  {#each blocks as b, i (i)}
    {#if b.t === 'p'}
      <p>
        {#each b.lines as line, j (j)}{#if j}<br />{/if}{@render inl(line)}{/each}
      </p>
    {:else if b.t === 'h'}
      <p class="h">{@render inl(b.inl)}</p>
    {:else if b.t === 'ul'}
      <ul>
        {#each b.items as it, j (j)}<li>{@render inl(it)}</li>{/each}
      </ul>
    {:else if b.t === 'ol'}
      <ol>
        {#each b.items as it, j (j)}<li>{@render inl(it)}</li>{/each}
      </ol>
    {:else if b.t === 'code'}
      <pre>{b.text}</pre>
    {:else if b.t === 'table'}
      <div class="tw">
        <table>
          <thead><tr>{#each b.head as c, j (j)}<th>{@render inl(c)}</th>{/each}</tr></thead>
          <tbody>
            {#each b.rows as r, j (j)}<tr>{#each r as c, k (k)}<td>{@render inl(c)}</td>{/each}</tr>{/each}
          </tbody>
        </table>
      </div>
    {/if}
  {/each}
</div>

<style>
  .md {
    overflow-wrap: anywhere;
  }
  .md > :first-child {
    margin-top: 0;
  }
  .md > :last-child {
    margin-bottom: 0;
  }
  p,
  ul,
  ol,
  pre,
  .tw {
    margin: 0 0 6px;
  }
  .h {
    font-weight: 600;
  }
  ul,
  ol {
    padding-left: 18px;
  }
  li + li {
    margin-top: 2px;
  }
  code,
  pre {
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    background: var(--surface-2);
    border-radius: var(--radius-xs);
  }
  code {
    padding: 0 3px;
  }
  pre {
    padding: 6px 8px;
    overflow-x: auto;
    white-space: pre-wrap;
  }
  .tw {
    overflow-x: auto;
  }
  table {
    border-collapse: collapse;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
  th,
  td {
    padding: 2px 8px 2px 0;
    text-align: left;
    border-bottom: 1px solid var(--border);
  }
  th {
    color: var(--ink-2);
    font-weight: 500;
  }
</style>
