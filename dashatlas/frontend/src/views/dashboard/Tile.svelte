<!--
  One widget on the canvas: a slim title bar (drag handle, title, limit-to-marked, maximise,
  duplicate, delete) over the widget body. Frames: card (surface and border), flat (surface),
  none (transparent). Tiles without a title bar show it on hover only, over the content.
  Sections are background panels with a heading; tiles sit on top of them.
  Click selects; shift- or ctrl-click adds to the selection.
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { PLOTS } from '$lib/plots/registry';
  import PlotView from '$lib/plots/PlotView.svelte';
  import { fnum } from '$lib/plots/kit';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import TextWidget from '$lib/widgets/TextWidget.svelte';
  import KpiWidget from '$lib/widgets/KpiWidget.svelte';
  import TableWidget from '$lib/widgets/TableWidget.svelte';
  import CrosstabWidget from '$lib/widgets/CrosstabWidget.svelte';
  import FilterWidget from '$lib/widgets/FilterWidget.svelte';
  import ImageWidget from '$lib/widgets/ImageWidget.svelte';

  interface Props {
    w: Widget;
    /** pointerdown on the title bar (moves the tile); absent when maximised or locked */
    onmovestart?: (e: PointerEvent) => void;
  }
  let { w, onmovestart }: Props = $props();

  const def = $derived(w.kind === 'plot' && w.plot ? PLOTS[w.plot] : undefined);
  const canLimit = $derived(w.kind === 'plot' || w.kind === 'table' || w.kind === 'kpi' || w.kind === 'crosstab');
  const section = $derived(w.kind === 'section');
  /** maps and 3D views: a drag moves the view, so marking needs its own mode (or Shift) */
  const views = $derived(def?.interaction === 'map' || def?.interaction === 'orbit');
  let markDrag = $state(false);
  /** a marked-only tile with nothing marked yet says how to mark */
  const waiting = $derived(!!w.limit && !data.marking);
  /** the one run a tile shows when it does not tell runs apart; a table without chosen columns lists them all */
  const one = $derived(
    w.kind === 'filter' || (w.kind === 'table' && !(w.bind?.columns as string[] | undefined)?.length) ? null : data.oneCase(w.dataset, [w.bind, w.opts], w.where),
  );
  /** the tile as drawn: with that run as one of its own filters */
  const shown = $derived<Widget>(one ? { ...w, where: [...(w.where ?? []), one] } : w);
  /** the tile's own filters as short text: run = base, PHIE 0.1–0.3 */
  const whereText = $derived(
    (w.where ?? [])
      .map((f) =>
        f.kind === 'set'
          ? `${data.title(f.col, w.dataset)} = ${f.values.length > 3 ? `${f.values.length} values` : f.values.join(', ')}`
          : f.max >= 1e299 ? `${data.title(f.col, w.dataset)} ≥ ${fnum(f.min)}` : f.min <= -1e299 ? `${data.title(f.col, w.dataset)} ≤ ${fnum(f.max)}` : `${data.title(f.col, w.dataset)} ${fnum(f.min)}–${fnum(f.max)}`,
      )
      .join('; '),
  );
  const frame = $derived(w.frame ?? (section ? 'flat' : 'card'));
  const floating = $derived(!section && (w.hideTitle || (w.kind === 'text' && !w.title)));

  function down(e: PointerEvent) {
    if ((e.target as HTMLElement).closest('button, input, textarea, select')) return;
    onmovestart?.(e);
  }
  function pick(e: PointerEvent) {
    if (dash.edit && (e.shiftKey || e.ctrlKey || e.metaKey)) dash.toggleSelect(w.id);
    else if (!dash.isSelected(w.id)) dash.selected = w.id;
    else if (dash.selected !== w.id) dash.selection = [...dash.selection.filter((s) => s !== w.id), w.id];
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="tile f-{frame}" class:floating class:section class:limited={w.limit} class:locked={w.locked} onpointerdowncapture={pick}>
  <div class="bar" onpointerdown={down} class:movable={!!onmovestart && dash.edit}>
    <span class="title" title={w.subtitle ? `${w.title ?? ''} · ${w.subtitle}` : w.title}>{w.title ?? ''}{#if w.subtitle}<span class="sub">{w.subtitle}</span>{/if}{#if one?.kind === 'set'}<span class="sub" title="{data.title(one.col, w.dataset)} {one.values[0]} only. Filter on it, or give it a role, to see others" data-case>{one.values[0]}</span>{/if}{#if w.limit}<em> · marked rows</em>{/if}{#if w.where?.length}<span class="own" title={'This tile only: ' + whereText} data-where-chip><Icon name="filter" size={11} /></span>{/if}</span>
    <span class="acts">
      {#if w.locked && dash.edit}<span class="lock" title="Locked in place"><Icon name="lock" size={13} /></span>{/if}
      {#if views}
        <IconButton icon="lasso" size="sm" label={markDrag ? 'Drag moves the view' : 'Mark by dragging (or Shift + drag)'} pressed={markDrag} onclick={() => (markDrag = !markDrag)} />
      {/if}
      {#if canLimit}
        <IconButton icon="filter" size="sm" label={w.limit ? 'Show all rows' : 'Show only marked rows'} pressed={!!w.limit} onclick={() => dash.update(w.id, { limit: !w.limit })} />
      {/if}
      {#if !section}
        <IconButton icon={dash.maxed === w.id ? 'shrink' : 'expand'} size="sm" label={dash.maxed === w.id ? 'Restore' : 'Maximise'} onclick={() => (dash.maxed = dash.maxed === w.id ? null : w.id)} />
      {/if}
      {#if dash.edit}
        <IconButton icon="copy" size="sm" label="Duplicate" onclick={() => dash.duplicate(w.id)} />
        <IconButton icon="trash" size="sm" label="Remove" onclick={() => dash.remove(w.id)} />
      {/if}
    </span>
  </div>
  <div class="body">
    {#if w.kind === 'plot'}
      {#if def && w.dataset}
        <PlotView {def} dataset={w.dataset} bind={w.bind ?? {}} opts={w.opts ?? {}} dataset2={w.dataset2} bind2={w.bind2 ?? {}} limit={!!w.limit} {markDrag} palette={dash.doc.palette} colors={dash.doc.colors} semantic={dash.doc.semantic !== false} where={shown.where} />
      {:else}
        {@const m = !w.plot ? 'Choose a plot type' : !def ? `Unknown plot “${w.plot}”` : 'No dataset'}
        <div class="msg" data-msg={m}>{m}</div>
      {/if}
    {:else if w.kind === 'text'}
      <TextWidget w={shown} />
    {:else if w.kind === 'kpi'}
      <KpiWidget w={shown} />
    {:else if w.kind === 'table'}
      <TableWidget w={shown} />
    {:else if w.kind === 'crosstab'}
      <CrosstabWidget w={shown} />
    {:else if w.kind === 'filter'}
      <FilterWidget {w} />
    {:else if w.kind === 'image'}
      <ImageWidget {w} />
    {:else if section && w.text}
      <div class="note">{w.text}</div>
    {/if}
    {#if waiting}
      <div class="wait" data-waiting>Mark points in another tile to see them here. On a map, use Shift + drag.</div>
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
    border-radius: var(--radius);
    overflow: hidden;
  }
  .f-card {
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: var(--shadow-card);
  }
  .f-flat {
    background: var(--surface);
  }
  .f-none {
    background: transparent;
  }
  .section.f-flat {
    background: color-mix(in srgb, var(--ink) 3.5%, var(--page));
  }
  .section.f-card {
    background: color-mix(in srgb, var(--ink) 2%, var(--page));
  }
  .section.f-none {
    border: 1.5px dashed var(--border);
  }
  .tile.limited {
    border: 1px solid color-mix(in srgb, var(--mark) 55%, var(--border));
  }
  .bar {
    position: relative;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    flex: none;
    padding: 0 4px 0 12px;
  }
  .section .bar {
    height: 34px;
    padding-left: 12px;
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
    font-size: var(--fs-title);
    font-weight: 600;
    letter-spacing: -0.003em;
    color: var(--ink);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .section .title {
    font-size: var(--fs-md);
    font-weight: 650;
    letter-spacing: -0.005em;
  }
  .own {
    display: inline-flex;
    vertical-align: -1px;
    color: var(--ink-3);
    margin-left: 5px;
  }
  .sub {
    margin-left: 8px;
    font-size: var(--fs-sm);
    font-weight: 400;
    letter-spacing: 0;
    color: var(--ink-2);
  }
  .title em {
    font-style: normal;
    font-weight: 400;
    color: var(--ink-2);
  }
  .acts {
    display: flex;
    align-items: center;
    gap: 2px;
    opacity: 0;
    transition: opacity 0.12s;
    /* over the end of the title, so a name keeps the whole width until the tile is hovered */
    position: absolute;
    right: 4px;
    top: 0;
    bottom: 0;
    padding-left: 18px;
    background: linear-gradient(to right, transparent, var(--surface) 16px);
  }
  .section .acts {
    background: none;
  }
  .limited .acts {
    position: static;
    background: none;
    padding-left: 0;
  }
  .tile:hover .acts,
  .tile:focus-within .acts,
  .limited .acts {
    opacity: 1;
  }
  .lock {
    display: inline-flex;
    color: var(--ink-2);
    padding: 0 4px;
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
  .floating.f-none .bar {
    background: linear-gradient(color-mix(in srgb, var(--surface) 92%, transparent) 60%, transparent);
  }
  .floating:hover .bar {
    opacity: 1;
  }
  .floating .bar .title {
    visibility: hidden;
  }
  .body {
    flex: 1;
    min-height: 0;
    position: relative;
    font-variant-numeric: tabular-nums;
  }
  .note {
    padding: 0 12px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .wait {
    position: absolute;
    inset: 34px 0 0;
    display: grid;
    place-content: center;
    padding: 0 16px;
    text-align: center;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    background: var(--surface);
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
