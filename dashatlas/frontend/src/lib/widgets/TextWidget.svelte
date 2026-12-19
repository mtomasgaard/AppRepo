<!--
  Text box with light markdown (#, ##, ### headings, **bold**, *italic*, `code`, - bullets,
  1. numbered lists) and live values from its dataset that follow the filters:
  {{sum(cum_oil)}}, {{mean(phi)}}, {{max(date)}}, {{count()}}, {{distinct(well)}}, {{marked()}}.
  Size (s, m, l, xl), alignment and vertical placement are options. Double-click to edit in
  place while the dashboard is in edit mode.
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { ensureFor, fillLive, liveColumns, md } from './common';

  let { w }: { w: Widget } = $props();
  const src = $derived(w.text ?? '');
  const cols = $derived(liveColumns(src));
  $effect(() => {
    if (src.includes('{{')) ensureFor(w.dataset, cols, w.where);
  });
  const html = $derived.by(() => {
    void data.version;
    void data.filters;
    void data.marking;
    return md(fillLive(src, w.dataset, !!w.limit, w.where));
  });
  const size = $derived((w.opts?.size as string) ?? 'm');
  const align = $derived((w.opts?.align as string) ?? 'left');
  const valign = $derived((w.opts?.valign as string) ?? 'top');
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
  <div class="md s-{size} v-{valign}" style:text-align={align} ondblclick={start} class:hint={dash.edit} data-text>
    <div class="in">{@html html}</div>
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
  .md.v-middle,
  .md.v-bottom {
    display: flex;
    flex-direction: column;
  }
  .md.v-middle {
    justify-content: center;
  }
  .md.v-bottom {
    justify-content: flex-end;
  }
  .md.s-s {
    font-size: var(--fs-sm);
  }
  .md.s-l {
    font-size: var(--fs-md);
  }
  .md.s-l :global(h1) {
    font-size: 26px;
    letter-spacing: -0.015em;
  }
  .md.s-l :global(h2) {
    font-size: 19px;
  }
  .md.s-xl {
    font-size: 17px;
  }
  .md.s-xl :global(h1) {
    font-size: 34px;
    letter-spacing: -0.02em;
  }
  .md.s-xl :global(h2) {
    font-size: 24px;
  }
  .md :global(b) {
    color: var(--ink);
    font-weight: 650;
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
