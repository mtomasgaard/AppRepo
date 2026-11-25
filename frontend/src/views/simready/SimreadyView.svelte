<!--
  Simulation model: from a populated grid to a simulator-ready model.
  A stepper on the left (contacts -> saturation height -> grid Sw -> derived properties ->
  volumes -> checks & export), the working area on the right and a summary strip on top that
  states the current set-up in a modeller's words wherever the user is.
  The set-up is a draft sent with every call (pure endpoints take contacts / model overrides),
  so dragging a contact or editing a parameter shows its effect without saving.
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import { project } from '$lib/state/project.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import { sr, STEPS, applyKey } from './store.svelte';
  import { createSimQueries } from './queries.svelte';
  import SummaryStrip from './SummaryStrip.svelte';
  import Stepper from './Stepper.svelte';
  import GridGate from './GridGate.svelte';
  import StepContacts from './StepContacts.svelte';
  import StepFunction from './StepFunction.svelte';
  import StepGrid from './StepGrid.svelte';
  import StepDerive from './StepDerive.svelte';
  import StepVolumes from './StepVolumes.svelte';
  import StepChecks from './StepChecks.svelte';

  const q = createSimQueries();
  const grid = $derived(project.summary?.grid ?? null);
  const step = $derived(STEPS.find((s) => s.id === sr.step)!);

  onMount(() => {
    void sr.ensure();
  });
  // a new project (or one re-opened) re-reads the set-up
  $effect(() => {
    if (project.generation !== sr.generation) void sr.ensure();
  });
  // grid loaded / unloaded elsewhere: re-read the grid-side defaults
  let gridName = $state<string | null>(null);
  $effect(() => {
    const n = grid ? grid.name + (grid.files.geometry ?? '') : null;
    if (n !== gridName) {
      gridName = n;
      if (sr.setup) void sr.loadGridSide();
    }
  });

  // Keep the applied Sw property in step with the working set-up (contact -> Sw -> volume loop).
  let applying = false;
  $effect(() => {
    const a = sr.applied;
    const m = q.model;
    if (!a || !sr.autoApply || !m || q.fit.loading || !grid) return;
    const key = applyKey(sr.contacts, m, sr.gridInputs);
    if (key === a.key) return;
    const t = setTimeout(async () => {
      if (applying) return;
      applying = true;
      try {
        await sr.applySw(m, a.name, a.outputs, a.swlHeight, true);
      } finally {
        applying = false;
      }
    }, 450);
    return () => clearTimeout(t);
  });

  let scroller = $state<HTMLElement>();
  $effect(() => {
    void sr.step;
    scroller?.scrollTo({ top: 0 });
  });
</script>

<div class="sim">
  <SummaryStrip {q} />
  <div class="body">
    <Stepper {q} />
    <main bind:this={scroller}>
      {#if sr.setupError}
        <div class="pad"><ErrorNotice error={sr.setupError} title="The saturation set-up could not be read" onretry={() => sr.ensure()} /></div>
      {:else if !sr.setup}
        <div class="pad veil"><LoadingVeil show={true} /></div>
      {:else if step.needsGrid && !grid}
        <GridGate step={step.label} />
      {:else if sr.step === 1}
        <StepContacts {q} />
      {:else if sr.step === 2}
        <StepFunction {q} />
      {:else if sr.step === 3}
        <StepGrid {q} />
      {:else if sr.step === 4}
        <StepDerive />
      {:else if sr.step === 5}
        <StepVolumes {q} />
      {:else}
        <StepChecks />
      {/if}
    </main>
  </div>
</div>

<style>
  .sim {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .body {
    flex: 1;
    display: flex;
    min-height: 0;
  }
  main {
    flex: 1;
    min-width: 0;
    overflow: auto;
    position: relative;
  }
  .pad {
    padding: var(--space-5);
  }
  .veil {
    position: relative;
    min-height: 240px;
  }
</style>
