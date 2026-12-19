<!--
  Text box with light markdown (#, ##, ### headings, **bold**, *italic*, `code`, - bullets,
  1. numbered lists). Double-click to edit in place while the dashboard is in edit mode.
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { md } from './common';

  let { w }: { w: Widget } = $props();
  let editing = $state(false);
  let draft = $state('');

  function start() {
    if (!dash.edit) return;
    draft = w.text ?? '';
    editing = true;
  }
  function commit() {
    editing = false;
    if (draft !== (w.text ?? '')) dash.update(w.id, { text: draft });
  }
  function focus(node: HTMLTextAreaElement) {
    node.focus();
  }
</script>

{#if editing}
  <textarea
    class="ed"
    bind:value={draft}
    use:focus
    onblur={commit}
    onkeydown={(e) => {
      if (e.key === 'Escape') editing = false;
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) commit();
    }}
    aria-label="Text"
  ></textarea>
{:else}
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="md" ondblclick={start} class:hint={dash.edit} data-text>
    {@html md(w.text ?? '')}
  </div>
{/if}

<style>
  .md {
    position: absolute;
    inset: 0;
    overflow: auto;
    padding: 6px 14px 10px;
    color: var(--ink);
    font-size: var(--fs);
    line-height: 1.5;
  }
  .md.hint {
    cursor: text;
  }
  .md :global(h1) {
    font-size: var(--fs-xl);
    margin: 4px 0 6px;
    font-weight: 650;
  }
  .md :global(h2) {
    font-size: var(--fs-lg);
    margin: 4px 0 4px;
    font-weight: 600;
  }
  .md :global(h3) {
    font-size: var(--fs-md);
    margin: 4px 0 2px;
    font-weight: 600;
  }
  .md :global(p) {
    margin: 0 0 6px;
    color: var(--ink-2);
  }
  .md :global(ul),
  .md :global(ol) {
    margin: 0 0 6px;
    padding-left: 20px;
    color: var(--ink-2);
  }
  .md :global(code) {
    font-family: var(--font-mono);
    font-size: 0.92em;
    background: var(--surface-2);
    padding: 0 4px;
    border-radius: 3px;
  }
  .ed {
    position: absolute;
    inset: 4px;
    resize: none;
    border: 1px solid var(--accent);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    padding: 8px;
    outline: none;
  }
</style>
