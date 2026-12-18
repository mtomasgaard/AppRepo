<!-- Steps 3-6 without a loaded grid: what is needed and a one-click load of the project's grid. -->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Button from '$lib/ui/Button.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { sr } from './store.svelte';

  let { step }: { step: string } = $props();
  const declared = $derived(project.summary?.gridDeclared ?? false);
  const canGrid = $derived(project.info?.capabilities.grid ?? false);
</script>

<div class="gate">
  <EmptyState icon="layers" title="{step} needs the 3D grid">
    {#snippet children()}
      <p>
        Contacts and the saturation-height function (steps 1 and 2) work on the logs alone. Applying them to
        cells, deriving simulator properties, volumes, checks and export need a loaded grid with at least a
        porosity property.
      </p>
      {#if !canGrid}
        <p class="note">This installation cannot read 3D grids (xtgeo is not available).</p>
      {:else if declared}
        <div class="acts">
          <Button variant="primary" icon="layers" disabled={!!sr.busy} onclick={() => sr.loadGrid()}>
            {sr.busy === 'Loading the grid' ? 'Loading the grid…' : "Load the project's grid"}
          </Button>
          <Button variant="ghost" onclick={() => (ui.view = 'gridqc')}>Load another grid in Grid QC</Button>
        </div>
      {:else}
        <p class="note">The project declares no grid. Load one (ROFF, EGRID or GRDECL) in the Grid QC view.</p>
        <div class="acts"><Button onclick={() => (ui.view = 'gridqc')}>Open Grid QC</Button></div>
      {/if}
      {#if sr.actionError}<ErrorNotice error={sr.actionError} compact />{/if}
    {/snippet}
  </EmptyState>
</div>

<style>
  .gate {
    padding: var(--space-6) var(--space-5);
    max-width: 640px;
    margin: 0 auto;
  }
  p {
    margin: 0 0 var(--space-3);
    color: var(--ink-2);
    line-height: 1.5;
  }
  .note {
    font-size: var(--fs-sm);
  }
  .acts {
    display: flex;
    gap: var(--space-2);
    justify-content: center;
    margin-bottom: var(--space-3);
  }
</style>
