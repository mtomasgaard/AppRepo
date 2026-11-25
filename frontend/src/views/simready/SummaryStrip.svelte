<!--
  The current set-up in a modeller's words, always visible:
  "FWL 1677 m TVDSS - Leverett J per FACIES - Sw RMSE 0.018 (n 1,343) - SW_SHF current - STOIIP 41.5 MSm3".
  Unsaved parts are marked; each part jumps to its step.
-->
<script lang="ts">
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import { sr, type StepId } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { contactsText, functionText, gridSwState, inPlaceText } from './summary.svelte';
  import { su } from './units';

  let { q }: { q: SimQueries } = $props();

  const regionsN = $derived(sr.regions.length);
  const fit = $derived(q.qc);
  const modelSaved = $derived(!!q.model && sr.savedModelKey === JSON.stringify(q.model));
  const swState = $derived(gridSwState(q));
  const inPlace = $derived(inPlaceText(q));
  const grid = $derived(project.summary?.grid ?? null);

  function go(s: StepId) {
    sr.step = s;
  }
</script>

<div class="strip" aria-label="Current set-up">
  <button class="part" onclick={() => go(1)} title="Contacts & fluids">
    <span class="v">{contactsText()}</span>
    {#if regionsN}<span class="m">+{fmt.plural(regionsN, 'region')}</span>{/if}
    {#if sr.contactsDirty}<span class="flag">unsaved</span>{/if}
  </button>
  <span class="sep" aria-hidden="true"></span>
  <button class="part" onclick={() => go(2)} title="Saturation height">
    <span class="v">{functionText()}</span>
    {#if q.model && !modelSaved}<span class="flag">unsaved</span>{/if}
  </button>
  <span class="sep" aria-hidden="true"></span>
  <button class="part" onclick={() => go(2)} title="Fit quality over the calibrating samples">
    <span class="m">Sw RMSE</span>
    <span class="v" class:fade={q.qcQuery.loading}>{su(fit?.overall.rmse)}</span>
    <span class="m">n {fmt.int(fit?.overall.n)}</span>
  </button>
  <span class="sep" aria-hidden="true"></span>
  <button class="part" onclick={() => go(3)} title="Grid saturation">
    {#if !grid}
      <span class="m">no grid loaded</span>
    {:else if swState === 'none'}
      <span class="m">grid Sw not applied</span>
    {:else}
      <span class="m">grid Sw</span><span class="v">{sr.applied?.name}</span>
      <span class="flag" class:ok={swState === 'current'}>{swState}</span>
    {/if}
  </button>
  {#if inPlace}
    <span class="sep" aria-hidden="true"></span>
    <button class="part" onclick={() => go(5)} title="In-place volume">
      <span class="m">{inPlace.label}</span>
      <span class="v strong" class:fade={q.vol.loading}>{inPlace.value}</span>
    </button>
  {/if}
</div>

<style>
  .strip {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 2px var(--space-2);
    padding: 6px var(--space-4);
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    min-height: 40px;
    font-size: var(--fs-sm);
  }
  .part {
    display: inline-flex;
    align-items: baseline;
    gap: 6px;
    border: 0;
    background: transparent;
    padding: 3px 6px;
    border-radius: var(--radius-sm);
    color: var(--ink);
    cursor: pointer;
    font: inherit;
    white-space: nowrap;
  }
  .part:hover {
    background: var(--surface-hover);
  }
  .v {
    font-variant-numeric: tabular-nums;
    transition: opacity 0.15s;
  }
  .v.strong {
    font-weight: 600;
  }
  .fade {
    opacity: 0.5;
  }
  .m {
    color: var(--ink-2);
  }
  .flag {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    padding: 0 6px;
    line-height: 16px;
  }
  .flag.ok {
    color: var(--success-ink);
    border-color: currentColor;
  }
  .sep {
    width: 1px;
    height: 16px;
    background: var(--border);
  }
</style>
