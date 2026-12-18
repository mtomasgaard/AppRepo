<!--
  Log viewer: a single-well multi-track log plot, or several wells side by side for
  correlating the zonation (flattened on a datum or in TVDSS).
-->
<script lang="ts">
  import Segmented from '$lib/ui/Segmented.svelte';
  import SingleWell from './SingleWell.svelte';
  import Correlation from './Correlation.svelte';
  import { logs } from './store.svelte';
</script>

{#snippet modeSwitch()}
  <Segmented
    label="Log viewer mode"
    bind:value={logs.mode}
    options={[
      { value: 'single', label: 'Single well' },
      { value: 'correlation', label: 'Correlation' },
    ]}
  />
{/snippet}

<div class="logs-view">
  {#if logs.mode === 'single'}
    <SingleWell {modeSwitch} />
  {:else}
    <Correlation {modeSwitch} />
  {/if}
</div>

<style>
  .logs-view {
    height: 100%;
    min-height: 0;
  }
</style>
