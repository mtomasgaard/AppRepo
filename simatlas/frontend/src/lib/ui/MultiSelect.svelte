<!--
  Multi-select popover with search and All / None.
  <MultiSelect label="Wells" noun="wells" items={wells.map((w) => ({ value: w }))} bind:value={selected} />
  Items may carry `label`, `color` (a swatch chip) and `hint` (right-aligned muted text).
  `value` is the selected values (in any order); `onchange` fires after each user change.
-->
<script lang="ts" module>
  export interface MultiItem {
    value: string;
    label?: string;
    color?: string;
    hint?: string;
  }
</script>

<script lang="ts">
  import Icon from './Icon.svelte';
  import { keepInViewport } from './popover';
  interface Props {
    label: string;
    items: MultiItem[];
    value: string[];
    /** plural noun for the button summary: "3 of 12 wells" */
    noun?: string;
    /** show the search box (default: when more than 8 items) */
    searchable?: boolean;
    hideLabel?: boolean;
    width?: string;
    onchange?: (value: string[]) => void;
  }
  let {
    label,
    items,
    value = $bindable(),
    noun = 'items',
    searchable,
    hideLabel = true,
    width = '180px',
    onchange,
  }: Props = $props();

  let open = $state(false);
  let query = $state('');
  let root: HTMLDivElement;
  let searchEl = $state<HTMLInputElement>();
  const id = `ms-${Math.random().toString(36).slice(2, 9)}`;

  const selected = $derived(new Set(value));
  const showSearch = $derived(searchable ?? items.length > 8);
  const shown = $derived(
    query.trim()
      ? items.filter((i) => (i.label ?? i.value).toLowerCase().includes(query.trim().toLowerCase()))
      : items,
  );
  const summary = $derived(
    value.length === 0
      ? `No ${noun}`
      : value.length === items.length
        ? `All ${noun}`
        : value.length === 1
          ? (items.find((i) => i.value === value[0])?.label ?? value[0])
          : `${value.length} of ${items.length}`,
  );

  function set(next: string[]) {
    // keep item order so the API sees a stable list
    const keep = new Set(next);
    value = items.filter((i) => keep.has(i.value)).map((i) => i.value);
    onchange?.(value);
  }
  function toggle(v: string) {
    set(selected.has(v) ? value.filter((x) => x !== v) : [...value, v]);
  }
  function only(v: string) {
    set([v]);
  }
  function selectShown(on: boolean) {
    const s = new Set(value);
    for (const i of shown) on ? s.add(i.value) : s.delete(i.value);
    set([...s]);
  }
  function onWindowPointer(e: PointerEvent) {
    if (open && root && !root.contains(e.target as Node)) open = false;
  }
  $effect(() => {
    if (open) queueMicrotask(() => searchEl?.focus());
    else query = '';
  });
</script>

<svelte:window onpointerdown={onWindowPointer} />

<div class="ms" bind:this={root} style:width>
  <span class="lbl" class:sr-only={hideLabel} id="{id}-l">{label}</span>
  <button
    type="button"
    class="trigger"
    aria-haspopup="listbox"
    aria-expanded={open}
    aria-labelledby="{id}-l {id}-v"
    onclick={() => (open = !open)}
    onkeydown={(e) => e.key === 'Escape' && (open = false)}
  >
    <span class="pre">{label}</span>
    <span class="val" id="{id}-v">{summary}</span>
    <Icon name="chevronDown" size={14} />
  </button>

  {#if open}
    <div class="pop" use:keepInViewport role="dialog" aria-label={label} tabindex="-1" onkeydown={(e) => e.key === 'Escape' && (open = false)}>
      {#if showSearch}
        <div class="search">
          <Icon name="search" size={14} />
          <input bind:this={searchEl} bind:value={query} placeholder="Search {noun}" aria-label="Search {noun}" />
        </div>
      {/if}
      <div class="bulk">
        <button type="button" class="link" onclick={() => selectShown(true)}>All</button>
        <button type="button" class="link" onclick={() => selectShown(false)}>None</button>
        <span class="count num">{value.length}/{items.length}</span>
      </div>
      <ul role="listbox" aria-multiselectable="true" aria-label={label}>
        {#each shown as it (it.value)}
          <li role="option" aria-selected={selected.has(it.value)}>
            <label class="row">
              <input type="checkbox" checked={selected.has(it.value)} onchange={() => toggle(it.value)} />
              <span class="box" aria-hidden="true">
                {#if selected.has(it.value)}<Icon name="check" size={12} stroke={2.4} />{/if}
              </span>
              {#if it.color}<span class="chip" style:background={it.color}></span>{/if}
              <span class="name">{it.label ?? it.value}</span>
              {#if it.hint}<span class="hint num">{it.hint}</span>{/if}
            </label>
            <button type="button" class="only" onclick={() => only(it.value)} title="Select only {it.label ?? it.value}">only</button>
          </li>
        {:else}
          <li class="empty">No match</li>
        {/each}
      </ul>
    </div>
  {/if}
</div>

<style>
  .ms {
    position: relative;
    min-width: 0;
  }
  .trigger {
    display: flex;
    align-items: center;
    gap: 6px;
    width: 100%;
    height: var(--control-h);
    padding: 0 8px 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    cursor: pointer;
    text-align: left;
  }
  .trigger:hover {
    border-color: var(--axis);
  }
  .trigger :global(svg) {
    color: var(--ink-2);
  }
  .pre {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .val {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .pop {
    position: absolute;
    z-index: 50;
    top: calc(100% + 4px);
    left: 0;
    min-width: 100%;
    width: max-content;
    max-width: 320px;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 6px;
  }
  .search {
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--ink-2);
    margin-bottom: 4px;
  }
  .search input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    color: var(--ink);
  }
  .search input:focus-visible {
    box-shadow: none;
  }
  .bulk {
    display: flex;
    align-items: center;
    gap: 2px;
    padding: 2px 2px 4px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 4px;
  }
  .link {
    border: 0;
    background: none;
    color: var(--accent-ink);
    font-size: var(--fs-sm);
    padding: 2px 6px;
    border-radius: 4px;
    cursor: pointer;
  }
  .link:hover {
    background: var(--surface-hover);
  }
  .count {
    margin-left: auto;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    padding-right: 4px;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: 300px;
    overflow: auto;
  }
  li {
    display: flex;
    align-items: center;
    border-radius: 4px;
  }
  li:hover {
    background: var(--surface-hover);
  }
  .row {
    flex: 1;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 6px;
    min-width: 0;
    cursor: pointer;
  }
  .row input {
    position: absolute;
    opacity: 0;
    width: 1px;
    height: 1px;
  }
  .box {
    width: 14px;
    height: 14px;
    flex: none;
    display: grid;
    place-items: center;
    border: 1px solid var(--axis);
    border-radius: 3px;
    color: var(--on-accent);
  }
  li[aria-selected='true'] .box {
    background: var(--accent);
    border-color: var(--accent);
  }
  .row input:focus-visible + .box {
    box-shadow: var(--focus-ring);
  }
  .chip {
    width: 10px;
    height: 10px;
    border-radius: 2px;
    flex: none;
  }
  .name {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .hint {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    margin-left: 8px;
  }
  .only {
    visibility: hidden;
    border: 0;
    background: none;
    color: var(--accent-ink);
    font-size: var(--fs-xs);
    padding: 2px 6px;
    cursor: pointer;
  }
  li:hover .only,
  .only:focus-visible {
    visibility: visible;
  }
  .empty {
    padding: 8px;
    color: var(--ink-2);
  }
</style>
