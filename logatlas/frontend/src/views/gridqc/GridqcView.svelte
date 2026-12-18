<!--
  Grid QC view: does the 3D grid's property honour the well data?
  Raw logs -> upscaled (blocked) wells -> grid property, per zone.
  No grid loaded: explanation + load actions. Grid loaded: the QC dashboard.
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import { project } from '$lib/state/project.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import GridLoadPanel from './GridLoadPanel.svelte';
  import GridQc from './GridQc.svelte';
  import { loader, syncGridSummary } from './qc.svelte';

  const grid = $derived(project.summary?.grid ?? null);
  onMount(() => {
    syncGridSummary();
  });
</script>

{#if grid}
  {#if loader.error && loader.busy === null}
    <div class="err"><ErrorNotice error={loader.error} title="The grid could not be unloaded" /></div>
  {/if}
  {#key grid.name + grid.files.geometry}
    <GridQc {grid} />
  {/key}
{:else}
  <GridLoadPanel />
{/if}

<style>
  .err {
    padding: var(--space-4) var(--space-5) 0;
  }
</style>
