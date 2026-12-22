<!--
  Left palette in edit mode: widget kinds and the plot library (searchable). Click adds to the
  first free spot; drag drops where you let go.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { dash, type Source, type Visual, type WidgetKind } from '$lib/dash/model.svelte';
  import { byGroup, PLOTS } from '$lib/plots/registry';
  import { call } from '$lib/api/client';
  import { data } from '$lib/data/store.svelte';
  import { app, type SourceApp } from '$lib/state/app.svelte';
  import Glyph from '$lib/plots/Glyph.svelte';
  import Icon, { type IconName } from '$lib/ui/Icon.svelte';

  const KINDS: { kind?: WidgetKind; preset?: 'heading' | 'dyntext'; label: string; icon: IconName; tip: string }[] = [
    { preset: 'heading', label: 'Heading', icon: 'heading', tip: 'A page title without a card' },
    { kind: 'text', label: 'Text', icon: 'text', tip: 'Markdown notes' },
    { preset: 'dyntext', label: 'Live text', icon: 'dyntext', tip: 'A sentence with values from the data, e.g. {{sum(cum_oil)}}' },
    { kind: 'kpi', label: 'KPI', icon: 'kpi', tip: 'A headline number' },
    { kind: 'table', label: 'Table', icon: 'table', tip: 'Rows of a dataset' },
    { kind: 'crosstab', label: 'Cross table', icon: 'gridqc', tip: 'A value across two categories' },
    { kind: 'filter', label: 'Filters', icon: 'filter', tip: 'Checklists and range sliders' },
    { kind: 'image', label: 'Image', icon: 'image', tip: 'A logo, schematic or photo' },
    { kind: 'section', label: 'Section', icon: 'panel', tip: 'A background panel to group tiles' },
  ];
  function addOne(k: (typeof KINDS)[number]) {
    if (k.preset === 'heading') return dash.addHeading();
    if (k.preset === 'dyntext') return dash.addDynamicText();
    if (k.kind) return dash.addKind(k.kind);
  }
  let q = $state('');
  const groups = $derived(
    byGroup()
      .map(([g, name, l]) => [g, name, l.filter((p) => !q || `${p.name} ${p.blurb} ${p.id}`.toLowerCase().includes(q.toLowerCase()))] as const)
      .filter(([, , l]) => l.length),
  );
  // visuals from LogAtlas / SimAtlas projects: plots of their data, drawn here
  const apps = $derived((app.info?.apps ?? []).filter((a) => a.available));
  // the projects of the chosen app, asked when it is chosen: a sub-app may have to start first
  let listed = $state.raw<Record<string, SourceApp>>({});
  function list(id: string) {
    if (listed[id] && !listed[id].error) return;
    const put = (a: Partial<SourceApp>) => (listed = { ...listed, [id]: { ...apps.find((x) => x.id === id)!, samples: [], ...a } });
    call<SourceApp[]>('source_apps', { app: id }).then((l) => put(l[0]), (e) => put({ error: (e as Error).message }));
  }
  let srcApp = $state('');
  let srcSample = $state('');
  let visuals = $state.raw<{ source: Source; list: Visual[] } | null>(null); // raw: tiles copy the specs
  let srcBusy = $state(false);
  let srcError = $state<string | null>(null);
  $effect(() => {
    if (!srcApp && apps.length) srcApp = apps[0].id;
  });
  $effect(() => {
    if (srcApp) untrack(() => list(srcApp));
  });
  const srcDown = $derived(listed[srcApp]?.error); // the app is there but cannot answer: say why
  const samples = $derived(listed[srcApp]?.samples ?? []);
  $effect(() => {
    if (samples.length && !samples.some((s) => s.id === srcSample)) srcSample = samples[0].id;
  });
  async function connect() {
    srcBusy = true;
    srcError = null;
    try {
      const r = await call<{ source: Source; visuals: Visual[] }>('source_visuals', { app: srcApp, sample: srcSample });
      await data.refresh();
      visuals = { source: r.source, list: r.visuals };
    } catch (e) {
      srcError = (e as Error).message;
    } finally {
      srcBusy = false;
    }
  }

  function drag(e: DragEvent, payload: object) {
    e.dataTransfer?.setData('application/x-dashatlas', JSON.stringify(payload));
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'copy';
  }
</script>

<aside class="pal" aria-label="Add to the page">
  <div class="kinds">
    {#each KINDS as k (k.label)}
      <button draggable="true" ondragstart={(e) => drag(e, k.preset ? { preset: k.preset } : { kind: k.kind })} onclick={() => addOne(k)} title={k.tip} data-add-kind={k.preset ?? k.kind}>
        <Icon name={k.icon} size={16} />
        <span>{k.label}</span>
      </button>
    {/each}
  </div>
  {#if apps.length}
    <section class="apps" aria-label="Visuals from apps">
      <h3>From apps</h3>
      <div class="row">
        <select aria-label="App" bind:value={srcApp} onchange={() => (visuals = null)}>
          {#each apps as a (a.id)}<option value={a.id}>{a.name}</option>{/each}
        </select>
        {#if !listed[srcApp]}
          <select aria-label="Project" disabled><option>Reading…</option></select>
        {:else if !srcDown}
          <select aria-label="Project" bind:value={srcSample} onchange={() => (visuals = null)}>
            {#each samples as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
          </select>
        {/if}
      </div>
      {#if srcDown}
        <p class="err" data-app-down>{srcDown}</p>
        <button class="connect" onclick={() => list(srcApp)}>Try again</button>
      {:else if !visuals || visuals.source.app !== srcApp || visuals.source.sample !== srcSample}
        <button class="connect" onclick={connect} disabled={srcBusy || !srcSample} data-connect>{srcBusy ? 'Reading…' : 'Show visuals'}</button>
      {:else}
        <div class="vis">
          {#each visuals.list as v (v.id)}
            <button class="plot" draggable="true" ondragstart={(e) => drag(e, { visual: v, source: visuals!.source })} onclick={() => dash.addVisual(v, visuals!.source)} title={v.name} data-add-visual={v.id}>
              <Glyph name={PLOTS[v.plot]?.glyph ?? 'scatter'} size={18} />
              <span>{v.name}</span>
            </button>
          {/each}
        </div>
      {/if}
      {#if srcError && !srcDown}<p class="err">{srcError}</p>{/if}
    </section>
  {/if}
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
    letter-spacing: -0.01em;
    white-space: nowrap;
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
  .apps {
    padding: 0 8px 8px;
    border-bottom: 1px solid var(--grid);
    margin-bottom: 6px;
  }
  .apps h3 {
    margin: 4px 0 4px;
  }
  .row {
    display: flex;
    gap: 4px;
  }
  select {
    flex: 1;
    min-width: 0;
  }
  .connect {
    margin-top: 6px;
    width: 100%;
    height: 28px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
    font-size: var(--fs-sm);
  }
  .vis {
    margin-top: 4px;
    max-height: 220px;
    overflow: auto;
  }
  .err {
    color: var(--status-critical);
    font-size: var(--fs-xs);
    margin: 4px 0 0;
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
