<!--
  Simulation model: from a populated grid to a simulator-ready model.
  A stepper on the left (contacts -> saturation height -> grid Sw -> derived properties ->
  volumes -> checks & export), the working area on the right and a summary strip on top that
  states the current set-up in a modeller's words wherever the user is.
  The set-up is a draft sent with every call (pure endpoints take contacts / model overrides),
  so dragging a contact or editing a parameter shows its effect without saving.
-->
<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { call } from '$lib/api/client';
  import type { WorkflowNode, WorkflowSetVolumes, WorkflowVolumesParams } from '$lib/api/types.workflow';
  import { project } from '$lib/state/project.svelte';
  import ModelStrip from '$lib/workflow/ModelStrip.svelte';
  import { chain } from '$lib/workflow/chain.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import { sr, STEPS, applyKey, CHAIN_KEY } from './store.svelte';
  import { createSimQueries } from './queries.svelte';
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
    if (a.key === CHAIN_KEY) {
      // restored from the model chain: the set-up as it is now is the baseline; later edits re-apply
      untrack(() => (sr.applied = { ...a, key }));
      return;
    }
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

  // ---------------------------------------------------------------- the model chain
  // the volumes shown here (from stored properties) are the model's volumes: the chain's last step
  const chainVolumes = $derived.by<WorkflowVolumesParams | null>(() => {
    const p = q.volParams;
    if (!p || p.swModel || !p.sw) return null;
    const { realisations: _r, swModel: _s, ...rest } = p;
    return { ...rest, ...(sr.realSet ? { realisationSet: sr.realSet } : {}) };
  });
  const chainVolumesKey = $derived(chainVolumes ? JSON.stringify(chainVolumes) : null);
  $effect(() => {
    const key = chainVolumesKey;
    if (!key || sr.dragging || !project.has('workflow_set_volumes')) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      // after a chain update in flight (it may be re-running these very volumes)
      while (chain.busy && !cancelled) await new Promise((r) => setTimeout(r, 300));
      if (cancelled) return;
      try {
        const r = await call<WorkflowSetVolumes>('workflow_set_volumes', { params: JSON.parse(key) });
        if (r.changed) await chain.refresh();
      } catch {
        /* the volumes step shows its own errors */
      }
    }, 900);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  });
  // after reopening: the Sw and volume inputs as the stored chain made them
  let restoredFor = -1;
  $effect(() => {
    const st = chain.status;
    if (!st || !sr.setup || restoredFor === project.generation) return;
    restoredFor = project.generation;
    untrack(() => restoreFromChain(st.nodes));
  });
  function restoreFromChain(nodes: WorkflowNode[]) {
    const sw = nodes.find((n) => n.stage === 'sw');
    const c = sw?.calls[0];
    if (sw && c && !sr.applied) {
      const p = c.params as Record<string, unknown>;
      if (typeof p.porosity === 'string') sr.gridPorosity = p.porosity;
      if (typeof p.permeability === 'string') sr.gridPermeability = p.permeability;
      if (typeof p.rockTypeProperty === 'string') sr.gridRockType = p.rockTypeProperty;
      if (p.integration === 'cell' || p.integration === 'centre') sr.integration = p.integration;
      const outputs = (p.outputs as Record<string, string>) ?? {};
      sr.applied = { name: sw.id, outputs, swlHeight: (p.swlHeight as number) ?? null, key: CHAIN_KEY, fwl: sr.fluid.fwl };
      sr.roles.SWATINIT ??= sw.id;
    }
    const v = nodes.find((n) => n.stage === 'volumes')?.calls[0]?.params as WorkflowVolumesParams | undefined;
    if (v) {
      sr.volPorosity = v.porosity;
      sr.volNtg = v.ntg ?? null;
      if (v.sw) sr.volSw = v.sw;
      if (v.groupBy?.[0]) sr.volGroupBy = v.groupBy[0];
      if (v.contactRule) sr.contactRule = v.contactRule;
      sr.realSet = v.realisationSet ?? null;
    }
  }
  // the chain re-ran steps: everything shown here refetches
  let seenRevision = chain.revision;
  $effect(() => {
    const r = chain.revision;
    if (r === seenRevision) return;
    seenRevision = r;
    untrack(() => {
      sr.rev++;
      void sr.loadGridSide();
    });
  });
  const STEP_OF = { sw: 3, derived: 4, volumes: 5 } as const;
  $effect(() => {
    const f = chain.focus;
    if (!f || !(f.stage in STEP_OF)) return;
    untrack(() => {
      chain.focus = null;
      sr.step = STEP_OF[f.stage as keyof typeof STEP_OF];
    });
  });
  function openNode(n: WorkflowNode) {
    if (n.stage in STEP_OF) sr.step = STEP_OF[n.stage as keyof typeof STEP_OF];
    else chain.open(n);
  }

  let scroller = $state<HTMLElement>();
  $effect(() => {
    void sr.step;
    scroller?.scrollTo({ top: 0 });
  });
</script>

<div class="sim">
  <!-- one header row (UX-22): the model strip; the set-up per step (FWL, function and RMSE, grid Sw,
       volumes) is in the stepper beside the content, so the second summary strip is gone -->
  <ModelStrip onopen={openNode} />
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
