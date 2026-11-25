<!--
  Searchable well list for the single-well plot: wells with logs first, picks-only wells
  after them (selectable: they show zone and depth tracks). Wells outside the global
  filter are listed but marked.
-->
<script lang="ts">
  import type { WellInfo } from '$lib/api/types';
  import { fmt } from '$lib/charts/fmt';
  import Icon from '$lib/ui/Icon.svelte';

  interface Props {
    wells: WellInfo[];
    selected: string | null;
    inFilter: Set<string>;
    onselect: (name: string) => void;
  }
  let { wells, selected, inFilter, onselect }: Props = $props();

  let query = $state('');
  const q = $derived(query.trim().toLowerCase());
  const shown = $derived(q ? wells.filter((w) => w.name.toLowerCase().includes(q)) : wells);
  const logged = $derived(shown.filter((w) => w.nSamples > 0));
  const bare = $derived(shown.filter((w) => w.nSamples === 0));

  let listEl = $state<HTMLDivElement>();
  // keep the selected well in view when it changes from outside (prev/next, highlight)
  $effect(() => {
    const s = selected;
    if (!s || !listEl) return;
    const el = listEl.querySelector<HTMLElement>(`[data-well="${CSS.escape(s)}"]`);
    el?.scrollIntoView({ block: 'nearest' });
  });
</script>

<div class="picker">
  <div class="search">
    <Icon name="search" size={14} />
    <input type="search" placeholder="Search wells" aria-label="Search wells" bind:value={query} />
  </div>
  <div class="list" bind:this={listEl} role="listbox" aria-label="Wells">
    {#if logged.length}
      <div class="group">With logs · {logged.length}</div>
      {#each logged as w (w.name)}
        {@render row(w)}
      {/each}
    {/if}
    {#if bare.length}
      <div class="group" title="These wells have picks and a trajectory but no log curves">
        Picks only · {bare.length}
      </div>
      {#each bare as w (w.name)}
        {@render row(w)}
      {/each}
    {/if}
    {#if !shown.length}
      <p class="none">No well matches “{query}”.</p>
    {/if}
  </div>
</div>

{#snippet row(w: WellInfo)}
  <button
    type="button"
    role="option"
    aria-selected={w.name === selected}
    class="well"
    class:on={w.name === selected}
    class:out={!inFilter.has(w.name)}
    data-well={w.name}
    title={inFilter.has(w.name) ? undefined : 'Not in the global well filter'}
    onclick={() => onselect(w.name)}
  >
    <span class="name">{w.name}</span>
    <span class="meta num">
      {#if w.nSamples > 0}{fmt.compact(w.nSamples)}{:else}–{/if}
    </span>
  </button>
{/snippet}

<style>
  .picker {
    display: flex;
    flex-direction: column;
    min-height: 0;
    height: 100%;
  }
  .search {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 0 8px 6px;
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink-2);
  }
  .search:focus-within {
    box-shadow: var(--focus-ring);
  }
  input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    color: var(--ink);
  }
  input:focus-visible {
    box-shadow: none;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 0 4px 8px;
  }
  .group {
    padding: 10px 8px 4px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }
  .well {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    width: 100%;
    padding: 4px 8px;
    border: 0;
    border-radius: var(--radius-xs);
    background: transparent;
    text-align: left;
    cursor: pointer;
    color: var(--ink);
  }
  .well:hover {
    background: var(--surface-hover);
  }
  .well.on {
    background: var(--accent-wash);
    color: var(--accent-ink);
    font-weight: 600;
  }
  .well.out .name {
    color: var(--ink-2);
  }
  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    flex: none;
  }
  .none {
    padding: 8px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
</style>
