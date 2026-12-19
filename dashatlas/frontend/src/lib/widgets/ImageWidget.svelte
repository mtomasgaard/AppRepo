<!--
  Image tile: a logo, schematic or photo, kept in the dashboard as a data URI (no server, no
  port). Choose a file or drop one on the tile in edit mode; fit: contain (whole image) or cover.
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { readImage } from './common';

  let { w }: { w: Widget } = $props();
  let over = $state(false);
  let err = $state<string | null>(null);
  let input = $state<HTMLInputElement>();
  const fit = $derived((w.opts?.fit as string) ?? 'contain');

  function take(f: File | undefined) {
    if (!f) return;
    err = null;
    readImage(f, (uri) => dash.update(w.id, { image: uri }), (m) => (err = m));
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
  class="img"
  class:over
  ondragover={(e) => {
    if (!dash.edit || !e.dataTransfer?.types.includes('Files')) return;
    e.preventDefault();
    e.stopPropagation();
    over = true;
  }}
  ondragleave={() => (over = false)}
  ondrop={(e) => {
    if (!dash.edit || !e.dataTransfer?.files.length) return;
    e.preventDefault();
    e.stopPropagation();
    over = false;
    take(e.dataTransfer.files[0]);
  }}
>
  {#if w.image}
    <img src={w.image} alt={w.title ?? ''} style:object-fit={fit} draggable="false" />
  {:else if dash.edit}
    <button class="pick" onclick={() => input?.click()}>Choose an image<small>or drop one here</small></button>
  {:else}
    <span class="none">No image</span>
  {/if}
  {#if err}<span class="err">{err}</span>{/if}
  <input bind:this={input} type="file" accept="image/*" hidden onchange={(e) => take(e.currentTarget.files?.[0])} />
</div>

<style>
  .img {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    border-radius: inherit;
  }
  .img.over {
    outline: 2px dashed var(--accent);
    outline-offset: -4px;
  }
  img {
    width: 100%;
    height: 100%;
    display: block;
  }
  .pick {
    all: unset;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    padding: 10px 14px;
    border: 1.5px dashed var(--border-strong);
    border-radius: var(--radius-sm);
    color: var(--ink-2);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .pick small {
    color: var(--ink-3);
    font-size: var(--fs-xs);
  }
  .pick:hover {
    color: var(--ink);
    border-color: var(--accent);
  }
  .none {
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
  .err {
    position: absolute;
    bottom: 6px;
    left: 8px;
    font-size: var(--fs-xs);
    color: var(--status-critical);
  }
</style>
