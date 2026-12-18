<!--
  Categorical legend (always present for >= 2 series). The swatch mirrors the mark:
  'line' for lines, 'rect' for bars/areas/cells, 'dot' for points. Text stays ink.

  <Legend items={zones.map((z) => ({ label: z, color: zoneColor(z) }))} shape="rect" />
  Optional toggle-to-isolate: pass `hidden` (Set of labels) + `ontoggle`.
-->
<script lang="ts">
  interface Item {
    label: string;
    color: string;
    hint?: string;
  }
  interface Props {
    items: Item[];
    shape?: 'line' | 'rect' | 'dot';
    hidden?: Set<string>;
    ontoggle?: (label: string) => void;
    title?: string;
  }
  let { items, shape = 'rect', hidden, ontoggle, title }: Props = $props();
</script>

<div class="legend" role="list" aria-label={title ?? 'Legend'}>
  {#if title}<span class="ttl">{title}</span>{/if}
  {#each items as it (it.label)}
    {#if ontoggle}
      <span role="listitem">
        <button
          type="button"
          class="item btn"
          class:off={hidden?.has(it.label)}
          aria-pressed={!hidden?.has(it.label)}
          onclick={() => ontoggle(it.label)}
        >
          <span class="sw {shape}" style:background={it.color}></span>{it.label}
          {#if it.hint}<span class="hint num">{it.hint}</span>{/if}
        </button>
      </span>
    {:else}
      <span class="item" role="listitem">
        <span class="sw {shape}" style:background={it.color}></span>{it.label}
        {#if it.hint}<span class="hint num">{it.hint}</span>{/if}
      </span>
    {/if}
  {/each}
</div>

<style>
  .legend {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 14px;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .ttl {
    color: var(--ink-2);
  }
  .item {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    white-space: nowrap;
  }
  .btn {
    border: 0;
    background: none;
    padding: 2px 4px;
    margin: -2px -4px;
    border-radius: 4px;
    cursor: pointer;
    font-size: inherit;
  }
  .btn:hover {
    background: var(--surface-hover);
  }
  .btn.off {
    color: var(--ink-3);
  }
  .btn.off .sw {
    opacity: 0.3;
  }
  .sw {
    flex: none;
  }
  .sw.rect {
    width: 10px;
    height: 10px;
    border-radius: 2px;
  }
  .sw.line {
    width: 14px;
    height: 2px;
    border-radius: 1px;
  }
  .sw.dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .hint {
    color: var(--ink-2);
  }
</style>
