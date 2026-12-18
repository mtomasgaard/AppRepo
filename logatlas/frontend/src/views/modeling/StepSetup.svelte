<!--
  What the current step does: model here or use an existing property; which curve; the links
  to earlier steps (per facies of step 1, co-simulated with step 2); the N/G route; the name the
  run writes; and the proposal's notes, verbatim.
-->
<script lang="ts">
  import type { GridCode } from '$lib/api/types.grid';
  import type { ModelingData, ModelingDefaults, ModelingDescription } from '$lib/api/types.modeling';
  import { fmt } from '$lib/charts/fmt';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Info from '$lib/ui/Info.svelte';
  import Button from '$lib/ui/Button.svelte';
  import {
    candidateCurves,
    candidateProperties,
    defaultOutName,
    expectedFamily,
    faciesLog,
    propertyCodes,
    stepOutput,
  } from './job';
  import { cleanName, jobFilter, modeling } from './store.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { faciesColor } from './palette';
  import Slider from './Slider.svelte';

  interface Props {
    desc: ModelingDescription;
    defaults: ModelingDefaults | null;
    data: ModelingData | undefined;
    onrepropose: () => void;
  }
  let { desc, defaults, data, onrepropose }: Props = $props();

  const id = $derived(modeling.step);
  const s = $derived(modeling.steps[id]);
  const filterChanged = $derived(!!s.defaultsFilter && s.defaultsFilter !== JSON.stringify(jobFilter(filter.value)));
  const curves = $derived(candidateCurves(desc, id));
  const propList = $derived(candidateProperties(desc, id));
  const faciesOut = $derived(stepOutput('facies', desc));
  const poroOut = $derived(stepOutput('porosity', desc));
  const faciesCodes = $derived<GridCode[]>(propertyCodes(desc, faciesOut));
  const faciesCurve = $derived(faciesLog(desc));
  const family = $derived(expectedFamily(id));
  const unusual = $derived(
    !!family && id !== 'ntg' && !!s.curve && desc.curves.find((c) => c.name === s.curve)?.family !== family,
  );

  const curveOptions = $derived(curves.map((c) => ({ value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name })));
  const propOptions = $derived(propList.map((p) => ({ value: p.name, label: `${p.name}${p.origin === 'computed' ? ' · computed' : ''}` })));

  function setCurve(v: string) {
    const was = defaultOutName(id, s.curve);
    s.curve = v;
    if (!s.outName || s.outName === was) s.outName = defaultOutName(id, v);
  }

  // co-simulation: the suggestion for step 2's property, and per-facies well correlations
  const secSuggestion = $derived(defaults?.suggestions.secondary.find((x) => x.property === poroOut) ?? null);
  const groupSec = $derived(
    (data?.groups ?? []).filter((g) => g.secondary).map((g) => ({ facies: g.facies, n: g.nData, sec: g.secondary! })),
  );
  function codeName(code: number | null): string {
    if (code === null) return 'all cells';
    return faciesCodes.find((c) => c.code === code)?.name ?? String(code);
  }
  function useWellCorrelations() {
    const next: Record<string, number> = {};
    for (const g of groupSec) {
      if (g.facies !== null && g.sec.dataCorrelation !== null && g.n >= 5) next[String(g.facies)] = Math.round(g.sec.dataCorrelation * 20) / 20;
    }
    s.faciesCorrelation = next;
  }

  // N/G
  const ntgRoutes = [
    { value: 'facies' as const, label: 'Net facies' },
    { value: 'cutoffs' as const, label: 'Cutoffs' },
    { value: 'flag' as const, label: 'Net flag log' },
  ];
  const cutoffCurves = $derived(desc.curves.filter((c) => c.kind === 'continuous').map((c) => ({ value: c.name, label: c.name })));
  function toggleNet(code: number) {
    const cur = new Set(s.netCodes ?? []);
    if (cur.has(code)) cur.delete(code);
    else cur.add(code);
    s.netCodes = faciesCodes.map((c) => c.code).filter((c) => cur.has(c));
    s.netCodesSeen = faciesCodes.map((c) => c.code);
  }
  function addCutoff() {
    const vsh = desc.curves.find((c) => c.family === 'vsh')?.name;
    const phi = desc.curves.find((c) => c.family === 'porosity')?.name;
    const used = new Set(s.netCutoffs.map((c) => c.curve));
    if (vsh && !used.has(vsh)) s.netCutoffs = [...s.netCutoffs, { curve: vsh, max: 0.4 }];
    else if (phi && !used.has(phi)) s.netCutoffs = [...s.netCutoffs, { curve: phi, min: 0.1 }];
    else s.netCutoffs = [...s.netCutoffs, { curve: cutoffCurves[0]?.value ?? '', min: null, max: null }];
  }
  $effect(() => {
    if (id === 'ntg' && s.ntgRoute === 'cutoffs' && s.netCutoffs.length === 0) addCutoff();
  });

  const outClean = $derived(cleanName(s.outName));
  const outIsFile = $derived(desc.properties.some((p) => p.name === outClean && p.origin === 'file'));
  const outExists = $derived(desc.properties.some((p) => p.name === outClean));
</script>

<section class="setup" aria-label="Step set-up">
  <Segmented
    label="Source"
    bind:value={s.source}
    options={[
      { value: 'model', label: 'Model here' },
      { value: 'existing', label: 'Use existing property' },
    ]}
  />

  {#if s.source === 'existing'}
    {#if propOptions.length}
      <Select label="Property" bind:value={s.existing as string} options={propOptions} />
      <p class="hint">
        The property is used as it is for {id === 'facies' ? 'the facies of later steps' : 'later steps'}; the canvas shows its layers.
      </p>
    {:else}
      <p class="hint">The grid has no {id === 'facies' ? 'discrete' : 'continuous'} property to use.</p>
    {/if}
  {:else if id === 'ntg'}
    <Segmented label="N/G from" bind:value={s.ntgRoute} options={ntgRoutes} size="sm" />
    {#if s.ntgRoute === 'facies'}
      {#if faciesOut}
        <div class="lbl">Net facies of <span class="strong">{faciesOut}</span> <Info text="N/G = 1 in cells of a net facies, 0 elsewhere, over the whole grid (no simulation, no preview of its own)." /></div>
        <div class="codes" role="group" aria-label="Net facies codes">
          {#each faciesCodes as c (c.code)}
            {@const on = (s.netCodes ?? []).includes(c.code)}
            <button type="button" class="code" class:on aria-pressed={on} onclick={() => toggleNet(c.code)}>
              <span class="sw" style:background={faciesColor(faciesCurve, faciesCodes, c.code)}></span>{c.name}
            </button>
          {/each}
        </div>
      {:else}
        <p class="hint warn">Step 1 has no facies property yet: run it, or point it at an existing one.</p>
      {/if}
    {:else if s.ntgRoute === 'cutoffs'}
      <div class="lbl">Net where every cutoff is met on the logs</div>
      {#each s.netCutoffs as c, i (i)}
        <div class="cut">
          <Select label="Cutoff curve" hideLabel bind:value={c.curve} options={cutoffCurves} width="96px" />
          <NumberField label="min" hideLabel placeholder="min" bind:value={c.min} width="64px" />
          <span class="muted">–</span>
          <NumberField label="max" hideLabel placeholder="max" bind:value={c.max} width="64px" />
          <IconButton icon="x" size="sm" label="Remove this cutoff" onclick={() => (s.netCutoffs = s.netCutoffs.filter((_, k) => k !== i))} />
        </div>
      {/each}
      <div><Button size="sm" variant="ghost" icon="plus" onclick={addCutoff}>Add cutoff</Button></div>
      <p class="hint">The 0/1 net indicator is upscaled as the net fraction of each cell and modelled as a continuous property.</p>
    {:else}
      <Select label="Net flag curve" bind:value={s.curve as string} options={curveOptions} />
      <p class="hint">The 0/1 flag is upscaled arithmetically (net fraction per cell) and modelled as a continuous property.</p>
    {/if}
  {:else}
    {#if curveOptions.length}
      <Select label={id === 'facies' ? 'Facies log' : 'Log curve'} value={s.curve ?? ''} options={curveOptions} onchange={setCurve} />
      {#if unusual}<p class="hint">{s.curve} is not a {family === 'perm' ? 'permeability' : family} curve; it is modelled all the same.</p>{/if}
    {:else}
      <p class="hint warn">No {id === 'facies' ? 'discrete (facies) log' : 'continuous log'} in this project.</p>
    {/if}

    {#if id === 'porosity' || id === 'permeability'}
      <div class="link">
        <Toggle label={faciesOut ? `Per facies of ${faciesOut}` : 'Per facies of step 1'} bind:checked={s.perFacies} disabled={!faciesOut} />
        {#if !faciesOut}<p class="hint">Step 1 has no facies property yet: one population for the zone.</p>{/if}
      </div>
    {/if}

    {#if id === 'permeability'}
      <div class="link">
        <Toggle label={poroOut ? `Co-simulate with ${poroOut}` : 'Co-simulate with step 2'} bind:checked={s.cosim} disabled={!poroOut} />
        {#if !poroOut}
          <p class="hint">Run step 2 (or point it at an existing porosity) to co-simulate.</p>
        {:else if s.cosim}
          <Slider label="Correlation ρ" value={s.correlation} min={-1} max={1} step={0.05} onchange={(v) => (s.correlation = v)} />
          {#if secSuggestion}
            <p class="hint">
              Wells: normal-score correlation with {poroOut} {fmt.fixed(secSuggestion.dataCorrelation, 2)} over {fmt.int(secSuggestion.n)} cells.
            </p>
          {/if}
          {#if groupSec.length > 1 || (groupSec.length === 1 && groupSec[0].facies !== null)}
            <table class="mini">
              <thead><tr><th>Facies</th><th>n</th><th title="well correlation of the normal scores">r wells</th><th title="std of the residual data; near 1 when ρ agrees with the wells">resid. std</th><th>ρ used</th></tr></thead>
              <tbody>
                {#each groupSec as g (g.facies)}
                  <tr>
                    <td><span class="sw" style:background={g.facies !== null ? faciesColor(faciesCurve, faciesCodes, g.facies) : 'transparent'}></span>{codeName(g.facies)}</td>
                    <td class="num">{fmt.int(g.n)}</td>
                    <td class="num">{fmt.fixed(g.sec.dataCorrelation, 2)}</td>
                    <td class="num">{fmt.fixed(g.sec.residualStd, 2)}</td>
                    <td class="num">{fmt.fixed(g.sec.correlation, 2)}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
            <div class="row">
              <Button size="sm" variant="ghost" onclick={useWellCorrelations}>Use the well correlation per facies</Button>
              {#if Object.keys(s.faciesCorrelation).length}<Button size="sm" variant="ghost" onclick={() => (s.faciesCorrelation = {})}>One ρ for all</Button>{/if}
            </div>
          {/if}
          {#if defaults && defaults.suggestions.secondary.length > 1}
            <p class="hint">
              Other candidates: {defaults.suggestions.secondary.filter((x) => x.property !== poroOut).slice(0, 3).map((x) => `${x.property} ${fmt.fixed(x.dataCorrelation, 2)}`).join(', ')}
            </p>
          {/if}
        {/if}
      </div>
    {/if}
  {/if}

  {#if s.source === 'model'}
    <label class="out">
      <span class="lbl">Writes property</span>
      <input class="text mono" bind:value={s.outName} spellcheck="false" aria-label="Name of the property the run writes" />
    </label>
    {#if outIsFile}
      <p class="hint warn">{outClean} was read from a file; choose another name (file properties are not overwritten).</p>
    {:else if outExists && id === 'ntg' && s.ntgRoute === 'facies'}
      <p class="hint">Writing replaces {outClean} over the whole grid.</p>
    {:else if outExists}
      <p class="hint">A run replaces {outClean} in {modeling.zone ?? 'the grid'}; other zones of it are kept.</p>
    {/if}
  {/if}

  {#if filterChanged && s.source === 'model' && defaults}
    <div class="stalebox">
      <p class="hint">The data filter changed since these parameters were proposed; they are kept, and the notes below describe the earlier data.</p>
      <Button size="sm" onclick={onrepropose}>Re-propose with the current filter</Button>
    </div>
  {/if}
  {#if s.source === 'model' && (defaults?.notes.length || data?.notes.length)}
    <!-- folded: the parameters keep the panel; the proposal's reasons are one click away -->
    <details class="fold" data-setup-notes>
      <summary>Notes ({(defaults?.notes.length ?? 0) + (data?.notes.length ?? 0)})</summary>
      {#if defaults?.notes.length}
        <ul class="notes" class:dim={filterChanged} aria-label="Notes from the proposal">
          {#each defaults.notes as n, i (i)}<li>{n}</li>{/each}
        </ul>
      {/if}
      {#if data?.notes.length}
        <ul class="notes" aria-label="Notes from the data analysis">
          {#each data.notes as n, i (i)}<li>{n}</li>{/each}
        </ul>
      {/if}
    </details>
  {/if}
</section>

<style>
  .fold summary {
    cursor: pointer;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .setup {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px 14px;
    border-bottom: 1px solid var(--border);
  }
  .setup :global(.seg) {
    align-self: flex-start;
  }
  .lbl {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .strong {
    color: var(--ink);
    font-weight: 600;
  }
  .muted {
    color: var(--ink-2);
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .hint.warn::before {
    content: '';
    display: inline-block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--status-warning);
    margin-right: 5px;
    vertical-align: 1px;
  }
  .link {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding-top: 2px;
  }
  .codes {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .code {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: 12px;
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .code.on {
    color: var(--ink);
    border-color: var(--accent);
    background: var(--accent-wash);
  }
  .sw {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 5px;
    vertical-align: -1px;
  }
  .code .sw {
    margin-right: 0;
  }
  .cut {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .out {
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .text {
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-xs);
    background: var(--surface);
    color: var(--ink);
    padding: 0 8px;
    font-size: var(--fs-sm);
    width: 100%;
  }
  .text:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .mono {
    font-family: var(--font-mono);
  }
  .notes {
    margin: 0;
    padding: 8px 10px 8px 24px;
    background: var(--surface-2);
    border-radius: var(--radius-sm);
    font-size: var(--fs-xs);
    color: var(--ink-2);
    display: flex;
    flex-direction: column;
    gap: 4px;
    line-height: 1.4;
  }
  .stalebox {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
    border-left: 3px solid var(--status-warning);
    padding: 4px 0 4px 10px;
  }
  .notes.dim {
    opacity: 0.6;
  }
  .mini {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-xs);
  }
  .mini th {
    text-align: left;
    font-weight: 500;
    color: var(--ink-2);
    border-bottom: 1px solid var(--border);
    padding: 2px 4px;
  }
  .mini td {
    padding: 2px 4px;
    border-bottom: 1px solid var(--border);
  }
  .num {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .row {
    display: flex;
    gap: 4px;
    flex-wrap: wrap;
  }
</style>
