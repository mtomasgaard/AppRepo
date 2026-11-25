<!--
  Modelling view: populate the loaded 3D grid with facies, porosity, permeability and N/G from
  the wells, with a live preview of every parameter change (docs/modeling.md for the methods).
  No grid: what the view does and how to load one. Grid: the modelling workspace.
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import NoGrid from './NoGrid.svelte';
  import Workspace from './Workspace.svelte';
  import { modeling } from './store.svelte';

  const grid = $derived(project.summary?.grid ?? null);
  const gridKey = $derived(grid ? `${project.generation}:${grid.name}:${grid.files.geometry}` : null);

  // another grid (or project) -> the jobs no longer apply
  $effect(() => {
    if (gridKey && modeling.gridKey !== gridKey) {
      if (modeling.gridKey !== null) modeling.reset();
      modeling.gridKey = gridKey;
    }
  });
</script>

{#if grid && project.has('modeling_describe')}
  {#key gridKey}
    <Workspace />
  {/key}
{:else}
  <NoGrid />
{/if}
