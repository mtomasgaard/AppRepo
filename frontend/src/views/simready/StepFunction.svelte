<!--
  Step 2 - saturation height. Function, rock typing, regression and Swirr; the fit runs live on
  the draft contacts and the global filter. QC plots, the per-well profile, the fit table with
  manual parameters, and what the data-quality filter changes.
-->
<script lang="ts">
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import type { SatFunctionId, SatRegression } from '$lib/api/types.saturation';
  import { sr, type RockBy } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import FitPlots from './FitPlots.svelte';
  import FitTable from './FitTable.svelte';
  import FilterEffect from './FilterEffect.svelte';
  import WellProfile from './WellProfile.svelte';
  import { su } from './units';

  let { q }: { q: SimQueries } = $props();
  const setup = $derived(sr.setup!);
  const curves = $derived(setup.defaults.curves);
  const fit = $derived(q.qc);
  const fq = $derived(q.qcQuery);
  const modelSaved = $derived(!!q.model && sr.savedModelKey === JSON.stringify(q.model));

  const fnOptions = $derived(
    setup.functions.map((f) => ({
      value: f.id,
      label: f.label + (f.needsPermeability && !curves.permeability ? ' (needs a permeability log)' : ''),
      disabled: f.needsPermeability && !curves.permeability,
    })),
  );
  const REG_LABEL: Record<SatRegression, string> = {
    nonlinear: 'Non-linear least squares on Sw (robust)',
    sw_on_x: 'Log-log, Sw on predictor',
    x_on_sw: 'Log-log, predictor on Sw (core style)',
    rma: 'Log-log, reduced major axis',
  };
  const regOptions = $derived(
    (sr.functionInfo?.regressions ?? ['nonlinear']).map((r) => ({ value: r, label: REG_LABEL[r] })),
  );
  $effect(() => {
    if (sr.functionInfo && !sr.functionInfo.regressions.includes(sr.regression)) sr.regression = 'nonlinear';
  });
  const hasSwirr = $derived(sr.functionInfo?.params.some((p) => p.name === 'swirr') ?? false);
  const rockOptions = $derived([
    { value: 'all', label: 'All' },
    { value: 'zone', label: 'Zone' },
    ...(curves.discreteCurves.length ? [{ value: 'curve', label: 'Discrete log' }] : []),
    ...(curves.permeability ? [{ value: 'permClass', label: 'Perm. class' }] : []),
  ]);
  let edgesText = $state(sr.permEdges.join(', '));
  function commitEdges() {
    const v = edgesText.split(/[,\s;]+/).map(Number).filter((x) => Number.isFinite(x) && x > 0).sort((a, b) => a - b);
    if (v.length) sr.permEdges = v;
    edgesText = sr.permEdges.join(', ');
    sr.clearOverrides();
  }
  function setFn(v: SatFunctionId) {
    sr.fn = v;
    sr.clearOverrides();
  }
  function setRock(v: RockBy) {
    sr.rockBy = v;
    sr.clearOverrides();
  }
  const noLogs = $derived(!curves.sw);
</script>

<div class="view-page">
  <Card title="Saturation-height function" subtitle={sr.functionInfo?.formula}>
    {#snippet actions()}
      {#if Object.keys(sr.overrides).length}
        <Button size="sm" variant="ghost" onclick={() => sr.clearOverrides()}>Use fitted parameters</Button>
      {/if}
      <Button size="sm" variant="primary" icon="check" disabled={!q.model || modelSaved || !!sr.busy} onclick={() => sr.saveModel(q.model)}>
        {modelSaved ? 'Model saved' : 'Save model'}
      </Button>
    {/snippet}
    <div class="controls">
      <Select label="Function" value={sr.fn} options={fnOptions} onchange={setFn} width="340px" />
      <Segmented label="Rock typing" hideLabel={false} value={sr.rockBy} options={rockOptions} onchange={(v) => setRock(v as RockBy)} />
      {#if sr.rockBy === 'curve'}
        <Select label="Rock-type log" value={sr.rockCurve ?? ''} options={curves.discreteCurves} onchange={(v) => { sr.rockCurve = v; sr.clearOverrides(); }} />
      {:else if sr.rockBy === 'permClass'}
        <label class="edges">
          <span>Class edges (mD)</span>
          <input bind:value={edgesText} onblur={commitEdges} onkeydown={(e) => e.key === 'Enter' && commitEdges()} />
        </label>
      {/if}
      <Select label="Regression" bind:value={sr.regression} options={regOptions} width="380px" />
      {#if hasSwirr}
        <div class="swirr">
          <Toggle label="Fit Swirr" bind:checked={sr.swirrFit} />
          {#if !sr.swirrFit}<NumberField label="Swirr" bind:value={sr.swirr} min={0} max={0.9} unit="v/v" width="80px" />{/if}
        </div>
      {/if}
    </div>
    <div class="controls second">
      <Select label="Sw log" value={sr.swCurve ?? ''} options={curves.swCurves} onchange={(v) => (sr.swCurve = v)} />
      <Select label="Porosity log" value={sr.porosityCurve ?? ''} options={curves.porosityCurves} onchange={(v) => (sr.porosityCurve = v)} />
      {#if sr.needsPermeability}
        <Select label="Permeability log" value={sr.permeabilityCurve ?? ''} options={curves.permeabilityCurves} onchange={(v) => (sr.permeabilityCurve = v)} />
      {/if}
      <Segmented label="Weights" hideLabel={false} bind:value={sr.weightBy} options={[{ value: 'thickness', label: 'Thickness' }, { value: 'poreVolume', label: 'Pore volume' }]} />
      <NumberField label="Ignore samples within" bind:value={sr.hMin} min={0} unit="m above contact" width="150px" />
      <Toggle label="Separate gas and oil legs" checked={sr.splitByFluid} onchange={(v) => { sr.splitByFluid = v; sr.clearOverrides(); }} />
      <span class="grow"></span>
      <ZoneChips compact />
    </div>
    {#if sr.actionError}<ErrorNotice error={sr.actionError} compact />{/if}
  </Card>

  {#if noLogs}
    <Card title="No Sw log"><p class="muted">The project has no water-saturation log, so there is nothing to fit. Enter parameters by hand once a model exists, or load Sw logs.</p></Card>
  {:else if fq.error && !fit}
    <ErrorNotice error={fq.error} onretry={fq.refetch} />
  {:else if !fit}
    <div class="veil"><LoadingVeil show={true} /></div>
  {:else}
    {#if fq.error}<ErrorNotice error={fq.error} compact onretry={fq.refetch} />{/if}
    <div class="tiles">
      <div class="tile"><span class="l">Sw RMSE</span><span class="v">{su(fit.overall.rmse)}</span><span class="d">v/v over {fmt.int(fit.overall.n)} calibrating samples</span></div>
      <div class="tile"><span class="l">Bias</span><span class="v">{su(fit.overall.bias)}</span><span class="d">predicted − log</span></div>
      <div class="tile"><span class="l">HC pore thickness</span><span class="v">{fit.overall.hcpvRatio != null ? fit.overall.hcpvRatio.toFixed(3) : '–'}</span><span class="d">predicted / log: what carries into volumes</span></div>
      <div class="tile"><span class="l">Calibrating samples</span><span class="v">{fmt.int(fit.counts.used)}</span><span class="d">of {fmt.int(fit.counts.valid)} valid · {fmt.plural(fit.counts.wells, 'well')}</span></div>
      <div class="tile"><span class="l">Height uncertainty</span><span class="v">±{su(fit.position.swSigmaMean)}</span><span class="d">Sw from TVDUNC P50 {fmt.num(fit.position.tvdUncP50)} m</span></div>
    </div>
    {#if project.summary?.name?.toLowerCase().includes('volve')}
      <p class="caveat">
        Volve's Sw logs are a quick-look Archie calculation for six wells, and well paths are approximated between picks:
        the fit shows what the logs support, not a calibrated saturation model.
      </p>
    {/if}
    <FilterEffect {q} />
    <FitPlots {fit} stale={fq.loading} />
    <div class="view-grid">
      <div class="span-4"><WellProfile {q} /></div>
      <div class="span-8"><FitTable {q} /></div>
    </div>
  {/if}
</div>

<style>
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: flex-end;
  }
  .controls.second {
    margin-top: var(--space-3);
    padding-top: var(--space-3);
    border-top: 1px solid var(--border);
  }
  .grow {
    flex: 1;
  }
  .swirr {
    display: flex;
    gap: var(--space-2);
    align-items: flex-end;
  }
  .edges {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .edges input {
    height: var(--control-h);
    width: 130px;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    padding: 0 8px;
  }
  .veil {
    position: relative;
    min-height: 300px;
  }
  .muted {
    color: var(--ink-2);
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: var(--space-3);
  }
  .tile {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: var(--space-3) var(--space-4);
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .tile .l {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .tile .v {
    font-size: var(--fs-xl);
    font-weight: 600;
  }
  .tile .d {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .caveat {
    margin: 0;
    font-size: var(--fs-sm);
    border-left: 3px solid var(--status-warning);
    padding: 2px 10px;
  }
  @container view (max-width: 1072px) {
    .tiles {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }
</style>
