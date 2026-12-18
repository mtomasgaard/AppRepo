<!--
  Grid QC, no grid loaded: what the view does, the project's declared grid, and a small
  form to load any ROFF / EGRID / GRDECL grid with its properties. Loading takes seconds:
  a progress panel with elapsed time replaces the actions meanwhile.
-->
<script lang="ts">
  import { call } from '$lib/api/client';
  import type { GridPropertySpec } from '$lib/api/types.grid';
  import { project } from '$lib/state/project.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { loader, loadGrid, popColor, POPS, POP_LABEL, POP_NOTE } from './qc.svelte';

  const s = $derived(project.summary!);
  const canGrid = $derived(project.info?.capabilities.grid ?? false);
  const dialogs = $derived(project.info?.capabilities.dialogs ?? false);
  const busy = $derived(loader.busy === 'load' || project.gridBusy);

  // ---- custom grid form
  interface PropRow {
    id: number;
    name: string;
    file: string;
    curve: string;
    discrete: boolean;
  }
  let nextId = 1;
  let geometry = $state('');
  let gridName = $state('');
  let rows = $state<PropRow[]>([{ id: 0, name: '', file: '', curve: '', discrete: false }]);

  const curveOptions = $derived([
    { value: '', label: 'Same name / none' },
    ...s.curves.map((c) => ({ value: c.name, label: c.name })),
  ]);
  const GRID_TYPES = ['Grid files (*.roff;*.ROFF;*.egrid;*.EGRID;*.grdecl;*.GRDECL;*.bgrdecl)', 'All files (*.*)'];
  const PROP_TYPES = ['Property files (*.roff;*.ROFF;*.grdecl;*.GRDECL;*.init;*.INIT)', 'All files (*.*)'];

  async function browse(kind: 'geometry' | number) {
    const r = await call<{ paths: string[] }>('pick_path', {
      kind: 'files',
      title: kind === 'geometry' ? 'Grid geometry file' : 'Grid property file',
      fileTypes: kind === 'geometry' ? GRID_TYPES : PROP_TYPES,
    });
    const p = r?.paths?.[0];
    if (!p) return;
    if (kind === 'geometry') geometry = p;
    else {
      const row = rows.find((x) => x.id === kind);
      if (row) {
        row.file = p;
        if (!row.name) row.name = guessName(p);
      }
    }
  }
  /** "geogrid--phit.roff" -> "PHIT": a reasonable default property name from a file name */
  function guessName(path: string) {
    const base = path.split(/[\\/]/).pop() ?? '';
    const stem = base.replace(/\.[^.]+$/, '');
    return (stem.split('--').pop() ?? stem).toUpperCase();
  }
  function addRow() {
    rows.push({ id: nextId++, name: '', file: '', curve: '', discrete: false });
  }
  function removeRow(id: number) {
    rows = rows.filter((r) => r.id !== id);
  }

  const formValid = $derived(geometry.trim().length > 0 && rows.every((r) => r.name.trim() || !r.file.trim()));

  function submit(e: SubmitEvent) {
    e.preventDefault();
    if (!formValid || busy) return;
    const properties: GridPropertySpec[] = rows
      .filter((r) => r.name.trim())
      .map((r) => {
        const p: GridPropertySpec = { name: r.name.trim() };
        if (r.file.trim()) p.file = r.file.trim();
        if (r.curve) p.curve = r.curve;
        if (r.discrete) p.discrete = true;
        return p;
      });
    const name = gridName.trim();
    loadGrid(
      { geometry: geometry.trim(), properties, ...(name ? { name } : {}) },
      `${geometry.trim().split(/[\\/]/).pop()} with ${fmt.plural(properties.length, 'property', 'properties')}`,
    );
  }

  // ---- progress clock
  let now = $state(performance.now());
  $effect(() => {
    if (!busy) return;
    const t = setInterval(() => (now = performance.now()), 200);
    return () => clearInterval(t);
  });
</script>

<div class="view-page">
  <section class="intro" aria-labelledby="gq-title">
    <div class="lead">
      <span class="badge"><Icon name="gridqc" size={22} /></span>
      <div>
        <h1 id="gq-title">Grid QC</h1>
        <p class="sub">Does the 3D grid property honour the well data? Load a grid to compare, zone by zone:</p>
      </div>
    </div>
    <ol class="chain" aria-label="Populations compared">
      {#each POPS as p, i (p)}
        <li>
          <span class="key" style:background={popColor(p)}></span>
          <span class="pname">{POP_LABEL[p]}</span>
          <span class="pnote">{POP_NOTE[p]}</span>
        </li>
        {#if i < POPS.length - 1}
          <li class="arrow" aria-hidden="true">
            <span>{i === 0 ? 'upscaling' : 'modelling'}</span>
            <svg width="44" height="10" viewBox="0 0 44 10"><path d="M1 5h40M36 1l5 4-5 4" /></svg>
          </li>
        {/if}
      {/each}
    </ol>
    <p class="explain">
      Blocked − Logs shows what upscaling did to the data; Grid − Blocked shows what the property
      model did between and away from the wells. A conditioned model puts the blocked cells on the 1:1 line.
    </p>
  </section>

  {#if !canGrid}
    <div class="notice" role="alert">
      <span class="n-ic"><Icon name="warning" size={16} /></span>
      <div>
        <div class="n-title">3D grid support is not installed</div>
        <p>
          Grids are read with the optional <span class="mono">xtgeo</span> package. Install it in the
          app's Python environment (<span class="mono">pip install xtgeo</span>) and restart LogAtlas.
        </p>
      </div>
    </div>
  {/if}

  {#if busy}
    <section class="progress" role="status" aria-live="polite">
      <span class="spinner" aria-hidden="true"></span>
      <div>
        <div class="p-title">Loading {loader.label || `the ${s.name} grid`}…</div>
        <p class="p-sub">
          Reading the geometry, properties and zone layers · {fmt.duration(now - (loader.busy ? loader.startedAt : project.gridStartedAt))}
        </p>
      </div>
    </section>
  {/if}

  {#if loader.error}
    <ErrorNotice error={loader.error} title="The grid could not be loaded" />
  {/if}

  <div class="cols" class:disabled={!canGrid || busy}>
    <section class="panel" aria-labelledby="gq-proj">
      <h2 id="gq-proj">Project grid</h2>
      {#if s.gridDeclared}
        <p class="muted">
          <span class="strong">{s.name}</span> declares a 3D grid in its manifest, with its properties,
          linked log curves and zone layers.
        </p>
        <div class="act">
          <Button
            variant="primary"
            icon="layers"
            disabled={!canGrid || busy}
            data-gridqc-load
            onclick={() => loadGrid({}, `the ${s.name} grid`)}
          >
            Load grid
          </Button>
        </div>
      {:else}
        <p class="muted">
          This project does not declare a grid. Load one with the form: a geometry file and the
          properties to compare with the logs.
        </p>
      {/if}
    </section>

    <form class="panel form" aria-labelledby="gq-any" onsubmit={submit}>
      <h2 id="gq-any">Load a grid file</h2>
      <label class="field">
        <span class="lbl">Geometry <span class="hint">ROFF, EGRID or GRDECL; relative paths resolve against the project folder</span></span>
        <span class="path-row">
          <input class="text mono" bind:value={geometry} placeholder="grid/geogrid.roff" spellcheck="false" disabled={!canGrid || busy} />
          {#if dialogs}<Button size="sm" icon="folder" disabled={!canGrid || busy} onclick={() => browse('geometry')}>Browse</Button>{/if}
        </span>
      </label>

      <div class="props" role="group" aria-label="Properties">
        <div class="ph">
          <span>Property</span><span>File <span class="hint">(empty = geometry file)</span></span><span>Linked log curve</span><span></span><span></span>
        </div>
        {#each rows as r (r.id)}
          <div class="pr">
            <input class="text" bind:value={r.name} placeholder="PHIT" aria-label="Property name" spellcheck="false" disabled={!canGrid || busy} />
            <span class="path-row">
              <input class="text mono" bind:value={r.file} placeholder="grid/geogrid--phit.roff" aria-label="Property file" spellcheck="false" disabled={!canGrid || busy} />
              {#if dialogs}<IconButton icon="folder" label="Browse for the property file" size="sm" disabled={!canGrid || busy} onclick={() => browse(r.id)} />{/if}
            </span>
            <Select label="Linked log curve" hideLabel bind:value={r.curve} options={curveOptions} disabled={!canGrid || busy} />
            <Toggle label="Discrete" bind:checked={r.discrete} disabled={!canGrid || busy} />
            <IconButton icon="x" label="Remove this property" size="sm" disabled={rows.length === 1 || busy} onclick={() => removeRow(r.id)} />
          </div>
        {/each}
        <div class="row-actions">
          <Button size="sm" variant="ghost" icon="plus" disabled={!canGrid || busy} onclick={addRow}>Add property</Button>
        </div>
      </div>

      <div class="submit">
        <label class="field inline">
          <span class="lbl">Name</span>
          <input class="text" bind:value={gridName} placeholder="optional" disabled={!canGrid || busy} />
        </label>
        <Button type="submit" variant={s.gridDeclared ? 'default' : 'primary'} icon="layers" disabled={!canGrid || busy || !formValid}>
          Load grid
        </Button>
      </div>
    </form>
  </div>
</div>

<style>
  .intro {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px 24px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .lead {
    display: flex;
    gap: 14px;
    align-items: center;
  }
  .badge {
    width: 44px;
    height: 44px;
    border-radius: 10px;
    background: var(--accent-wash);
    color: var(--accent-ink);
    display: grid;
    place-items: center;
    flex: none;
  }
  h1 {
    font-size: var(--fs-xl);
    font-weight: 600;
  }
  .sub {
    color: var(--ink-2);
    margin-top: 2px;
  }
  .chain {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    align-items: stretch;
    gap: 10px;
    flex-wrap: wrap;
  }
  .chain li:not(.arrow) {
    flex: 1 1 200px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 10px 12px;
    display: grid;
    grid-template-columns: auto 1fr;
    column-gap: 8px;
    row-gap: 2px;
    align-items: center;
  }
  .key {
    width: 14px;
    height: 3px;
    border-radius: 2px;
  }
  .pname {
    font-weight: 600;
  }
  .pnote {
    grid-column: 2;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .arrow {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    gap: 2px;
  }
  .arrow path {
    fill: none;
    stroke: var(--axis);
    stroke-width: 1.5;
  }
  .explain {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    max-width: 860px;
  }
  .notice {
    display: flex;
    gap: 10px;
    border: 1px solid var(--border);
    border-left: 3px solid var(--status-warning);
    background: var(--surface);
    border-radius: var(--radius-sm);
    padding: 12px 14px;
  }
  .n-ic {
    color: var(--status-warning);
    padding-top: 1px;
  }
  .n-title,
  .p-title {
    font-weight: 600;
  }
  .notice p,
  .p-sub {
    color: var(--ink-2);
    margin-top: 2px;
  }
  .progress {
    display: flex;
    gap: 12px;
    align-items: center;
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 3px solid var(--accent);
    border-radius: var(--radius-sm);
    padding: 12px 16px;
  }
  .spinner {
    width: 18px;
    height: 18px;
    border-radius: 50%;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
    flex: none;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .cols {
    display: grid;
    grid-template-columns: minmax(240px, 1fr) minmax(0, 2.2fr);
    gap: 16px;
    align-items: start;
  }
  @container view (max-width: 972px) {
    .cols {
      grid-template-columns: 1fr;
    }
  }
  .cols.disabled .panel {
    opacity: 0.6;
  }
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
  }
  h2 {
    font-size: var(--fs-md);
    font-weight: 600;
  }
  .strong {
    color: var(--ink);
    font-weight: 600;
  }
  .act {
    display: flex;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .field.inline {
    flex-direction: row;
    align-items: center;
    gap: 8px;
  }
  .lbl {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .hint {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    font-weight: 400;
  }
  .path-row {
    display: flex;
    gap: 6px;
    align-items: center;
    min-width: 0;
  }
  .text {
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-xs);
    background: var(--surface);
    color: var(--ink);
    padding: 0 8px;
    font-size: var(--fs);
    min-width: 0;
    flex: 1;
    width: 100%;
  }
  .text.mono {
    font-size: var(--fs-sm);
  }
  .text:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .text::placeholder {
    color: var(--ink-3);
  }
  .props {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .ph,
  .pr {
    display: grid;
    grid-template-columns: minmax(80px, 0.8fr) minmax(160px, 2fr) minmax(120px, 1fr) 92px 28px;
    gap: 8px;
    align-items: center;
  }
  .ph {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .row-actions {
    display: flex;
  }
  .submit {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    border-top: 1px solid var(--border);
    padding-top: 12px;
  }
  .submit .text {
    width: 200px;
    flex: none;
  }
</style>
