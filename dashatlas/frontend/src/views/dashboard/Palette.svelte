<!--
  Left palette in edit mode: widget kinds and the plot library (searchable). Click adds to the
  first free spot; drag drops where you let go.
-->
<script lang="ts">
  import { dash, type WidgetKind } from '$lib/dash/model.svelte';
  import { byGroup } from '$lib/plots/registry';
  import Glyph from '$lib/plots/Glyph.svelte';
  import Icon, { type IconName } from '$lib/ui/Icon.svelte';

  const KINDS: { kind: WidgetKind; label: string; icon: IconName }[] = [
    { kind: 'text', label: 'Text', icon: 'text' },
    { kind: 'kpi', label: 'KPI', icon: 'kpi' },
    { kind: 'table', label: 'Table', icon: 'table' },
    { kind: 'crosstab', label: 'Cross table', icon: 'gridqc' },
    { kind: 'filter', label: 'Filters', icon: 'filter' },
    { kind: 'app', label: 'App view', icon: 'external' },
  ];
  let q = $state('');
  const groups = $derived(
    byGroup()
      .map(([g, name, l]) => [g, name, l.filter((p) => !q || `${p.name} ${p.blurb} ${p.id}`.toLowerCase().includes(q.toLowerCase()))] as const)
      .filter(([, , l]) => l.length),
  );
  function drag(e: DragEvent, payload: object) {
    e.dataTransfer?.setData('application/x-dashatlas', JSON.stringify(payload));
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
  }
</script>

<aside class="pal" aria-label="Add to the page">
  <div class="kinds">
    {#each KINDS as k (k.kind)}
      <button draggable="true" ondragstart={(e) => drag(e, { kind: k.kind })} onclick={() => dash.addKind(k.kind)} data-add-kind={k.kind}>
        <Icon name={k.icon} size={16} />
        <span>{k.label}</span>
      </button>
    {/each}
  </div>
  <input type="search" placeholder="Find a plot" aria-label="Find a plot" bind:value={q} />
  <div class="list">
    {#each groups as [g, name, list] (g)}
      <h3>{name}</h3>
      {#each list as p (p.id)}
        <button class="plot" draggable="true" ondragstart={(e) => drag(e, { plot: p.id })} onclick={() => dash.addPlot(p.id)} title={p.blurb} data-add-plot={p.id}>
          <Glyph name={p.glyph} size={18} />
          <span>{p.name}</span>
        </button>
      {/each}
    {/each}
  </div>
</aside>

<style>
  .pal {
    display: flex;
    flex-direction: column;
    min-height: 0;
    border-right: 1px solid var(--border);
    background: var(--surface);
  }
  .kinds {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 4px;
    padding: 8px;
  }
  .kinds button {
    all: unset;
    -webkit-user-drag: element; /* all: unset turns off HTML drag in Chromium / WebView2 */
    cursor: grab;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    padding: 6px 2px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    font-size: 11px;
    color: var(--ink-2);
  }
  .kinds button:hover,
  .plot:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  button:focus-visible {
    box-shadow: var(--focus-ring);
  }
  input {
    margin: 0 8px 6px;
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 0 8px;
  }
  .list {
    flex: 1;
    min-height: 0;
    overflow: auto;
    padding: 0 6px 12px;
  }
  h3 {
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--ink-3);
    margin: 10px 4px 3px;
    font-weight: 600;
  }
  .plot {
    all: unset;
    -webkit-user-drag: element;
    cursor: grab;
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    box-sizing: border-box;
    padding: 4px 6px;
    border-radius: var(--radius-sm);
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .plot span {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
