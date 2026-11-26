<!--
  Modelling, no grid loaded: what the view does (the four-step chain), and how to get a grid -
  the project's declared grid in one click, a pointer to Grid QC for any other grid file, or
  why grids are unavailable (no xtgeo).
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { STEPS } from './store.svelte';
  import { chain } from '$lib/workflow/chain.svelte';

  const s = $derived(project.summary!);
  const canGrid = $derived(project.info?.capabilities.grid ?? false);

  const NOTES: Record<string, string> = {
    facies: 'truncated Gaussian simulation following vertical proportion curves',
    porosity: 'Gaussian simulation or kriging, optionally per facies',
    permeability: 'log10 transform, per facies, co-simulated with porosity',
    ntg: 'from net facies, from cutoffs on the logs, or from a net flag',
  };

  const busy = $derived(project.gridBusy);
  const error = $derived(project.gridError);
  let started = $state(project.gridStartedAt || performance.now());
  let now = $state(0);
  $effect(() => {
    if (!busy) return;
    const t = setInterval(() => (now = performance.now()), 200);
    return () => clearInterval(t);
  });

  async function load() {
    started = now = performance.now();
    await project.loadGrid();
  }
</script>

<div class="view-page">
  <section class="intro" aria-labelledby="md-title">
    <div class="lead">
      <span class="badge"><Icon name="modeling" size={22} /></span>
      <div>
        <h1 id="md-title">Property modelling</h1>
        <p class="sub">
          Populate a 3D grid from the wells, one zone at a time, and see the effect of every parameter
          while you drag it. Each preview is exactly a slice of the model a run writes.
        </p>
      </div>
    </div>
    <ol class="chain" aria-label="Modelling steps">
      {#each STEPS as st, i (st.id)}
        <li>
          <span class="n">{st.n}</span>
          <span class="pname">{st.label}</span>
          <span class="pnote">{NOTES[st.id]}</span>
        </li>
        {#if i < STEPS.length - 1}<li class="arrow" aria-hidden="true"><svg width="28" height="10" viewBox="0 0 28 10"><path d="M1 5h24M20 1l5 4-5 4" /></svg></li>{/if}
      {/each}
    </ol>
    <p class="explain">
      Scale-up of the logs to the cells the wells cross, the transformation sequence (log10, trends,
      normal score), a variogram in the zone's simulation box and a seed - the same chain as a
      Petrel or RMS property job. Results are ordinary grid properties, shown in Map, 3D and Grid QC
      and handed to the Simulation model.
    </p>
  </section>

  {#if !canGrid}
    <div class="notice" role="alert">
      <span class="n-ic"><Icon name="warning" size={16} /></span>
      <div>
        <div class="n-title">3D grid support is not installed</div>
        <p>
          Modelling needs a grid, and grids are read with the optional <span class="mono">xtgeo</span> package.
          Install it in the app's Python environment (<span class="mono">pip install xtgeo</span>) and restart LogAtlas.
        </p>
      </div>
    </div>
  {:else}
    {#if busy}
      <section class="progress" role="status" aria-live="polite">
        <span class="spinner" aria-hidden="true"></span>
        <div>
          <div class="p-title">Loading the {s.name} grid…</div>
          <p class="p-sub">Reading the geometry, properties and zone layers · {fmt.duration(now - started)}</p>
        </div>
      </section>
    {/if}
    {#if error}<ErrorNotice {error} title="The grid could not be loaded" />{/if}
    <section class="panel" aria-labelledby="md-grid">
      <h2 id="md-grid">A grid is needed</h2>
      {#if s.gridDeclared}
        <p class="muted">
          <span class="strong">{s.name}</span> declares a 3D grid with its zone layers{busy ? '; it is loading' : ''}.
        </p>
        {#if chain.nodes.length}
          <p class="muted" data-saved-model>A saved model with {fmt.plural(chain.nodes.length, 'step')} is rebuilt after the grid loads.</p>
        {/if}
        <div class="act">
          <Button variant="primary" icon="layers" disabled={busy} onclick={load} data-modeling-load>{busy ? 'Loading grid…' : 'Load grid'}</Button>
          <Button variant="ghost" onclick={() => (ui.view = 'gridqc')}>Load another grid file in Grid QC</Button>
        </div>
      {:else}
        <p class="muted">
          This project does not declare a grid. Load a ROFF, EGRID or GRDECL grid in Grid QC; it is then
          available here.
        </p>
        <div class="act">
          <Button variant="primary" icon="gridqc" onclick={() => (ui.view = 'gridqc')}>Open Grid QC</Button>
        </div>
      {/if}
    </section>
  {/if}
</div>

<style>
  .intro,
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 20px 24px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .panel {
    padding: 16px 20px;
    gap: 10px;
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
  h2 {
    font-size: var(--fs-md);
    font-weight: 600;
  }
  .sub {
    color: var(--ink-2);
    margin-top: 2px;
    max-width: 820px;
  }
  .chain {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .chain li:not(.arrow) {
    flex: 1 1 180px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 10px 12px;
    display: grid;
    grid-template-columns: auto 1fr;
    column-gap: 8px;
    row-gap: 2px;
    align-items: center;
  }
  .n {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: var(--surface-2);
    border: 1px solid var(--border-strong);
    display: grid;
    place-items: center;
    font-size: var(--fs-xs);
    font-weight: 600;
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
    align-items: center;
  }
  .arrow path {
    fill: none;
    stroke: var(--axis);
    stroke-width: 1.5;
  }
  .explain,
  .muted {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    max-width: 860px;
  }
  .strong {
    color: var(--ink);
    font-weight: 600;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .act {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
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
</style>
