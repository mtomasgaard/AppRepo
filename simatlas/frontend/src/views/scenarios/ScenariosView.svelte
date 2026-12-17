<!-- Quick scenarios: decline-curve forecasts, injection what-ifs (CRM). -->
<script lang="ts">
  import Segmented from '$lib/ui/Segmented.svelte';
  import Decline from './Decline.svelte';
  import Injection from './Injection.svelte';

  let tab = $state<'dca' | 'crm'>('dca');
</script>

<div class="sc">
  <div class="bar">
    <Segmented label="Scenario" bind:value={tab} options={[{ value: 'dca', label: 'Decline curves' }, { value: 'crm', label: 'Injection what-if' }]} size="sm" />
  </div>
  <div class="body">
    {#if tab === 'dca'}<Decline />{:else}<Injection />{/if}
  </div>
</div>

<style>
  .sc { display: flex; flex-direction: column; height: 100%; }
  .bar { padding: 8px 12px; border-bottom: 1px solid var(--border); }
  .body { flex: 1; min-height: 0; }
</style>
