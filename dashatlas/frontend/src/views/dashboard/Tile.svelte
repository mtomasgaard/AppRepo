<!--
  One widget on the canvas: a slim title bar (drag handle, title, limit-to-marked, maximise,
  duplicate, delete) over the widget body. Text tiles show their bar only on hover.
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { PLOTS } from '$lib/plots/registry';
  import PlotView from '$lib/plots/PlotView.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import TextWidget from '$lib/widgets/TextWidget.svelte';
  import KpiWidget from '$lib/widgets/KpiWidget.svelte';
  import TableWidget from '$lib/widgets/TableWidget.svelte';
  import CrosstabWidget from '$lib/widgets/CrosstabWidget.svelte';
  import FilterWidget from '$lib/widgets/FilterWidget.svelte';
  import AppWidget from '$lib/widgets/AppWidget.svelte';

  interface Props {
    w: Widget;
    /** pointerdown on the title bar (moves the tile); absent when maximised */
    onmovestart?: (e: PointerEvent) => void;
  }
  let { w, onmovestart }: Props = $props();

  const def = $derived(w.kind === 'plot' && w.plot ? PLOTS[w.plot] : undefined);
  const canLimit = $derived(w.kind === 'plot' || w.kind === 'table' || w.kind === 'kpi' || w.kind === 'crosstab');
  const floating = $derived(w.kind === 'text' && !w.title);

  function down(e: PointerEvent) {
    if ((e.target as HTMLElement).closest('button, input, textarea, select')) return;
    onmovestart?.(e);
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="tile" class:floating class:limited={w.limit} onpointerdowncapture={() => (dash.selected = w.id)}>
  <div class="bar" onpointerdown={down} class:movable={!!onmovestart}>
    <span class="title" title={w.title}>{w.title ?? ''}{#if w.limit}<em> · marked rows</em>{/if}</span>
    <span class="acts">
      {#if canLimit}
        <IconButton icon="filter" size="sm" label={w.limit ? 'Show all rows' : 'Show only marked rows'} pressed={!!w.limit} onclick={() => dash.update(w.id, { limit: !w.limit })} />
      {/if}
      <IconButton icon={dash.maxed === w.id ? 'shrink' : 'expand'} size="sm" label={dash.maxed === w.id ? 'Restore' : 'Maximise'} onclick={() => (dash.maxed = dash.maxed === w.id ? null : w.id)} />
      {#if dash.edit}
        <IconButton icon="copy" size="sm" label="Duplicate" onclick={() => dash.duplicate(w.id)} />
        <IconButton icon="trash" size="sm" label="Remove" onclick={() => dash.remove(w.id)} />
      {/if}
    </span>
  </div>
  <div class="body">
    {#if w.kind === 'plot'}
      {#if def && w.dataset}
        <PlotView {def} dataset={w.dataset} bind={w.bind ?? {}} opts={w.opts ?? {}} dataset2={w.dataset2} bind2={w.bind2 ?? {}} limit={!!w.limit} palette={dash.doc.palette} colors={dash.doc.colors} />
      {:else}
        <div class="msg">{w.plot ? `Unknown plot “${w.plot}”` : 'Choose a plot type'}</div>
      {/if}
    {:else if w.kind === 'text'}
      <TextWidget {w} />
    {:else if w.kind === 'kpi'}
      <KpiWidget {w} />
    {:else if w.kind === 'table'}
      <TableWidget {w} />
    {:else if w.kind === 'crosstab'}
      <CrosstabWidget {w} />
    {:else if w.kind === 'filter'}
      <FilterWidget {w} />
    {:else if w.kind === 'app'}
      <AppWidget {w} />
    {/if}
    {#if data.loading && w.kind === 'plot' && !data.metas.length}
      <div class="msg">Loading</div>
    {/if}
  </div>
</div>

<style>
  .tile {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
  }
  .tile.limited {
    border-color: color-mix(in srgb, var(--mark) 55%, var(--border));
  }
  .bar {
    display: flex;
    align-items: center;
    gap: 6px;
    height: 30px;
    flex: none;
    padding: 0 4px 0 10px;
  }
  .bar.movable {
    cursor: grab;
  }
  .bar.movable:active {
    cursor: grabbing;
  }
  .title {
    flex: 1;
    min-width: 0;
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .title em {
    font-style: normal;
    font-weight: 400;
    color: var(--ink-2);
  }
  .acts {
    display: flex;
    gap: 2px;
    opacity: 0;
    transition: opacity 0.12s;
  }
  .tile:hover .acts,
  .tile:focus-within .acts,
  .limited .acts {
    opacity: 1;
  }
  .floating .bar {
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    z-index: 2;
    opacity: 0;
    background: linear-gradient(var(--surface) 60%, transparent);
    transition: opacity 0.12s;
  }
  .floating:hover .bar {
    opacity: 1;
  }
  .body {
    flex: 1;
    min-height: 0;
    position: relative;
  }
  .msg {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
</style>
