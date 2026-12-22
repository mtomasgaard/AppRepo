<!--
  Step 3 - grid saturation. Choose the grid properties, preview Sw on a layer or section live
  (draft contacts and the working function, nothing stored), then Apply to write the Sw property.
  QC: log vs function-on-logs vs model Sw in the cells the wells penetrate.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SatGridOutput, SatGridPreview, SatGridWells } from '$lib/api/types.saturation';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import GridPreviewCanvas from './GridPreviewCanvas.svelte';
  import { chain } from '$lib/workflow/chain.svelte';
  import { sr } from './store.svelte';
  import { refetchOnRev, type SimQueries } from './queries.svelte';
  import { gridSwState } from './summary.svelte';
  import { sdiff, su } from './units';

  let { q }: { q: SimQueries } = $props();
  const grid = $derived(project.summary!.grid!);
  const gridProps = $derived(grid.properties);
  const setNames = $derived(new Map((sr.modeling?.properties ?? []).filter((p) => p.set).map((p) => [p.name, p.set!])));
  function propLabel(name: string) {
    const s = setNames.get(name);
    const p = gridProps.find((x) => x.name === name);
    return `${name}${s ? ` (set ${s})` : ''}${p?.origin === 'computed' ? ' (computed)' : ''}`;
  }
  const contOpts = $derived(gridProps.filter((p) => p.kind === 'continuous').map((p) => ({ value: p.name, label: propLabel(p.name) })));
  const discOpts = $derived(gridProps.filter((p) => p.kind === 'discrete').map((p) => ({ value: p.name, label: propLabel(p.name) })));
  const needsK = $derived(sr.needsPermeability);
  const missingPerm = $derived(needsK && !sr.gridPermeability);

  // ---------------------------------------------------------------- preview
  let mode = $state<'layer' | 'I' | 'J'>('layer');
  let output = $state<SatGridOutput>('sw');
  const [ni, nj, nk] = $derived(grid.dimensions);
  let kIdx = $state(0);
  let iIdx = $state(0);
  let jIdx = $state(0);
  $effect(() => {
    if (!kIdx) {
      const z = grid.zones.find((x) => x.name === project.primaryZone) ?? grid.zones[0];
      kIdx = z ? z.k0 : 1;
      iIdx = Math.round(ni / 2);
      jIdx = Math.round(nj / 2);
    }
  });
  const max = $derived(mode === 'layer' ? nk : mode === 'I' ? ni : nj);
  const index = $derived(mode === 'layer' ? kIdx : mode === 'I' ? iIdx : jIdx);
  function setIndex(v: number) {
    if (mode === 'layer') kIdx = v;
    else if (mode === 'I') iIdx = v;
    else jIdx = v;
  }
  const ready = $derived(!!q.model && !!sr.gridPorosity && !missingPerm);
  const preview = createQuery<SatGridPreview>(
    () =>
      ready && kIdx
        ? {
            method: 'sat_grid_preview',
            params: {
              ...sr.gridInputs,
              model: q.model,
              contacts: sr.contacts,
              output,
              ...(mode === 'layer' ? { k: kIdx } : { section: { axis: mode, index: mode === 'I' ? iIdx : jIdx } }),
            },
          }
        : null,
    { debounceMs: 60 },
  );
  const OUT: Record<SatGridOutput, { label: string; unit: string }> = {
    sw: { label: 'Water saturation', unit: 'v/v' },
    shc: { label: 'Hydrocarbon saturation 1 − Sw', unit: 'v/v' },
    so: { label: 'Oil saturation', unit: 'v/v' },
    sg: { label: 'Gas saturation', unit: 'v/v' },
    height: { label: 'Height above FWL', unit: 'm' },
    pc: { label: 'Capillary pressure', unit: 'bar' },
  };
  const domain = $derived.by<[number, number]>(() => {
    if (output === 'sw' || output === 'shc' || output === 'so' || output === 'sg') return [0, 1];
    const r = preview.data?.valueRange;
    return [r?.[0] ?? 0, r?.[1] ?? 1];
  });
  const contactLines = $derived(
    (['goc', 'owc', 'fwl'] as const)
      .filter((k) => sr.fluid[k] != null)
      .map((k) => ({ kind: k, depth: sr.fluid[k] as number, label: `${k.toUpperCase()} ${fmt.num(sr.fluid[k])}` })),
  );
  const sum = $derived(preview.data?.summary);

  // ---------------------------------------------------------------- apply
  let swName = $state(sr.applied?.name ?? 'SW_SHF');
  let withHeight = $state(true);
  let withShc = $state(false);
  let withSwl = $state(false);
  let swlHeight = $state<number | null>(300);
  const swState = $derived(gridSwState(q));
  async function apply() {
    if (!q.model) return;
    const outputs: Record<string, string> = {};
    if (withHeight) outputs.height = 'HFWL';
    if (withShc) outputs.shc = 'SHC';
    if (withSwl) outputs.swl = 'SWL_SHF';
    await sr.applySw(q.model, swName.trim() || 'SW_SHF', outputs, withSwl ? swlHeight : null);
  }

  // ---------------------------------------------------------------- QC in blocked cells
  const wq = createQuery<SatGridWells>(() =>
    ready
      ? {
          method: 'sat_grid_wells',
          params: {
            ...sr.gridInputs,
            model: q.model,
            contacts: sr.contacts,
            filter: filter.value,
            ...(sr.swCurve ? { swCurve: sr.swCurve } : {}),
            ...(sr.porosityCurve ? { porosityCurve: sr.porosityCurve } : {}),
            ...(sr.permeabilityCurve && needsK ? { permeabilityCurve: sr.permeabilityCurve } : {}),
          },
        }
      : null,
    { debounceMs: 300 },
  );
  refetchOnRev(wq);
  interface Cell { well: string; log: number; v: number; series: string; d: number }
  const cells = $derived.by<Cell[]>(() => {
    const w = wq.data;
    if (!w) return [];
    const out: Cell[] = [];
    const c = w.cells;
    for (let i = 0; i < c.swLog.length; i++) {
      if (!Number.isFinite(c.swLog[i])) continue;
      const well = w.wells[c.well[i]];
      if (Number.isFinite(c.swFunction[i])) out.push({ well, log: c.swLog[i], v: c.swFunction[i], series: 'Function on the logs', d: c.tvdss[i] });
      if (Number.isFinite(c.swGrid[i])) out.push({ well, log: c.swLog[i], v: c.swGrid[i], series: 'Model (grid properties)', d: c.tvdss[i] });
    }
    return out;
  });
  const SERIES = ['Function on the logs', 'Model (grid properties)'];
  const wellRows = $derived(
    (wq.data?.byWell ?? []).map((w) => ({
      well: w.well,
      nCells: w.nCells,
      fRmse: w.function.rmse,
      gRmse: w.grid.rmse,
      gBias: w.grid.bias,
      gfRmse: w.gridVsFunction.rmse,
      hc: w.grid.hcpvRatio,
    })),
  );
  // why the model chain says the applied Sw is out of date (an upstream property changed ...)
  const chainReason = $derived.by(() => {
    const n = chain.producing(sr.applied?.name);
    return n && n.state !== 'current' ? n.reasons.join('; ') : null;
  });
  const o = $derived(wq.data?.overall);
  const same = $derived(wq.data?.sameRockType);
</script>

<div class="view-page">
  <Card title="Grid inputs" subtitle="Porosity, permeability and rock type from the grid; imported, modelled or derived properties all appear here">
    <div class="row">
      <Select label="Porosity" value={sr.gridPorosity ?? ''} options={contOpts} onchange={(v) => (sr.gridPorosity = v)} width="250px" />
      <Select
        label="Permeability"
        value={sr.gridPermeability ?? ''}
        options={[{ value: '', label: 'none' }, ...contOpts]}
        onchange={(v) => (sr.gridPermeability = v || null)}
        width="300px"
      />
      {#if sr.rockBy === 'curve'}
        <Select label="Rock type" value={sr.gridRockType ?? ''} options={discOpts} onchange={(v) => (sr.gridRockType = v)} width="210px" />
      {/if}
      <Segmented
        label="Sw in a cell"
        hideLabel={false}
        bind:value={sr.integration}
        options={[{ value: 'cell', label: 'Cell average' }, { value: 'centre', label: 'Cell centre' }]}
      />
    </div>
    <p class="hint">
      {sr.integration === 'cell'
        ? 'Cell average (default): pore-volume-weighted Sw integrated along vertical lines through the cell, split exactly at the FWL / OWC / GOC — hydrocarbon volume does not depend on cell thickness.'
        : 'Cell centre: Sw at the cell-centre depth; in thick cells near a contact this misstates the hydrocarbon volume.'}
    </p>
    {#if missingPerm}
      <div class="need">
        <span>{sr.functionInfo?.label} needs a grid permeability and the grid has none selected. Derive one from porosity with a poro-perm transform fitted to the logs.</span>
        <Button size="sm" variant="primary" onclick={() => (sr.step = 4)}>Go to derived properties</Button>
      </div>
    {/if}
  </Card>

  <div class="view-grid">
    <Card title="Preview" subtitle="Computed on the fly from the draft contacts and function — not a stored property" stale={preview.stale} class="span-8">
      {#snippet actions()}
        <Select label="Show" hideLabel value={output} options={Object.entries(OUT).map(([v, x]) => ({ value: v as SatGridOutput, label: x.label }))} onchange={(v) => (output = v)} width="210px" />
        <Segmented label="Slice" bind:value={mode} options={[{ value: 'layer', label: 'K layer' }, { value: 'I', label: 'I section' }, { value: 'J', label: 'J section' }]} />
      {/snippet}
      <div class="slider">
        <span class="lbl">{mode === 'layer' ? 'K' : mode}</span>
        <input type="range" min="1" {max} value={index} oninput={(e) => setIndex(Number((e.currentTarget as HTMLInputElement).value))} aria-label="Slice index" />
        <span class="val">{index} / {max}{mode === 'layer' ? ` · ${grid.zones.find((z) => index >= z.k0 && index <= z.k1)?.name ?? ''}` : ''}</span>
      </div>
      {#if !ready}
        <p class="muted">{missingPerm ? 'Choose or derive a permeability property first.' : !sr.gridPorosity ? 'Choose a porosity property.' : 'Waiting for the function…'}</p>
      {:else if preview.error}
        <ErrorNotice error={preview.error} compact onretry={preview.refetch} />
      {:else if preview.data}
        <GridPreviewCanvas data={preview.data} {domain} label={OUT[output].label} property={output} unit={OUT[output].unit} contacts={contactLines} stale={preview.loading} />
      {:else}
        <div class="ph"><LoadingVeil show={true} /></div>
      {/if}
    </Card>

    <div class="span-4 col">
      <Card title="In this slice" subtitle="Sw statistics, one count per active cell">
        {#if sum}
          <dl>
            <dt>Active cells</dt><dd>{fmt.int(sum.nCells)}</dd>
            <dt>Undefined</dt><dd>{fmt.int(sum.nUndefined)}</dd>
            <dt>Centre above FWL</dt><dd>{fmt.int(sum.nAboveFwl)}</dd>
            <dt>With hydrocarbon (Sw &lt; 0.999)</dt><dd>{fmt.int(sum.nHydrocarbon)}</dd>
            <dt>Mean Sw</dt><dd>{su(sum.swMean)}</dd>
            <dt>Mean Sw above FWL</dt><dd>{su(sum.swMeanAboveFwl)}</dd>
            <dt>Minimum Sw</dt><dd>{su(sum.swMin)}</dd>
          </dl>
        {:else}
          <p class="muted">–</p>
        {/if}
      </Card>
      <Card title="Apply to the grid" subtitle="Writes the Sw property (and companions) from the current set-up">
        <div class="apply">
          <label class="txt"><span>Sw property name</span><input bind:value={swName} /></label>
          <Toggle label="Height above FWL (HFWL)" bind:checked={withHeight} />
          <Toggle label="Hydrocarbon saturation (SHC)" bind:checked={withShc} />
          <div class="swl">
            <Toggle label="Connate Sw for SWL (SWL_SHF)" bind:checked={withSwl} />
            {#if withSwl}<NumberField label="at" hideLabel bind:value={swlHeight} unit="m above FWL" width="140px" />{/if}
          </div>
          <Button variant="primary" icon="layers" disabled={!ready || !!sr.busy} onclick={apply}>
            {sr.busy === 'Applying saturation' ? 'Applying…' : swState === 'none' ? 'Apply' : 'Apply again'}
          </Button>
          {#if swState !== 'none'}
            <p class="state">
              <b>{sr.applied?.name}</b> is {swState === 'current' ? 'current: it matches the set-up' : swState === 'updating' ? 'being updated' : `outdated: ${chainReason ?? 'contacts or function changed since'}`}.
            </p>
            <Toggle label="Keep in step with the set-up" bind:checked={sr.autoApply} />
          {/if}
          {#if sr.actionError}<ErrorNotice error={sr.actionError} compact />{/if}
        </div>
      </Card>
    </div>
  </div>

  <Card
    title="Logs against the grid, in the cells the wells penetrate"
    subtitle={wq.data ? `${fmt.int(wq.data.nCellsWithLog)} cells with log Sw in ${fmt.plural(wq.data.byWell.length, 'well')} · log Sw upscaled pore-volume weighted` : 'Blocked log Sw, the function on the log samples, and the model'}
    stale={wq.stale}
  >
    <p class="explain">
      Three populations separate the two error sources: <b>function on the logs</b> vs log Sw is the function's own misfit;
      <b>model</b> (the function on the grid's porosity / permeability / rock type) vs log Sw is what a logs-vs-grid QC shows —
      the difference between the two is the property model, not the function.
    </p>
    {#if wq.error}
      <ErrorNotice error={wq.error} compact onretry={wq.refetch} />
    {:else if wq.data && o}
      <div class="qc">
        <div>
          <PlotFigure
            height={340}
            plot={(ctx) => ({
              marginTop: 18,
              x: { domain: [0, 1], label: 'Log Sw, blocked (v/v)', grid: true },
              y: { domain: [0, 1], label: 'Sw (v/v)', grid: true },
              color: ctx.color.categorical(SERIES),
              marks: [
                Plot.line([[0, 0], [1, 1]], { stroke: ctx.theme.ink2, strokeWidth: 1 }),
                Plot.dot(cells, { x: 'log', y: 'v', fill: 'series', r: 3, stroke: ctx.theme.surface, strokeWidth: 1, fillOpacity: 0.8 }),
                Plot.dot(cells.filter((c) => c.well === ui.highlightedWell), { x: 'log', y: 'v', r: 3.5, fill: ctx.theme.highlight }),
                Plot.tip(cells, Plot.pointer({ x: 'log', y: 'v', title: (c: Cell) => `${c.well} · ${fmt.num(c.d)} m TVDSS\n${c.series}: ${su(c.v)}\nlog: ${su(c.log)}` })),
              ],
            })}
          />
          <Legend items={SERIES.map((s, i) => ({ label: s, color: `var(--cat-${i + 1})` }))} shape="dot" />
        </div>
        <table class="trip">
          <thead><tr><th></th><th class="n">n cells</th><th class="n">RMSE</th><th class="n">Bias</th><th class="n">HC ratio</th></tr></thead>
          <tbody>
            <tr><td>Function on the logs vs log</td><td class="n">{fmt.int(o.function.n)}</td><td class="n">{su(o.function.rmse)}</td><td class="n">{sdiff(o.function.bias)}</td><td class="n">{o.function.hcpvRatio?.toFixed(3) ?? '–'}</td></tr>
            <tr><td>Model vs log</td><td class="n">{fmt.int(o.grid.n)}</td><td class="n">{su(o.grid.rmse)}</td><td class="n">{sdiff(o.grid.bias)}</td><td class="n">{o.grid.hcpvRatio?.toFixed(3) ?? '–'}</td></tr>
            <tr><td>Model vs function</td><td class="n">{fmt.int(o.gridVsFunction.n)}</td><td class="n">{su(o.gridVsFunction.rmse)}</td><td class="n">{sdiff(o.gridVsFunction.bias)}</td><td class="n">{o.gridVsFunction.hcpvRatio?.toFixed(3) ?? '–'}</td></tr>
            {#if same}
              <tr class="sep"><td colspan="5">Only cells whose grid rock type matches the blocked logs ({fmt.int(same.nCells)} cells):</td></tr>
              <tr><td>Model vs log</td><td class="n">{fmt.int(same.grid.n)}</td><td class="n">{su(same.grid.rmse)}</td><td class="n">{sdiff(same.grid.bias)}</td><td class="n">{same.grid.hcpvRatio?.toFixed(3) ?? '–'}</td></tr>
            {/if}
          </tbody>
        </table>
      </div>
    {:else}
      <div class="ph small"><LoadingVeil show={ready} /></div>
    {/if}
    {#snippet table()}
      <DataTable
        rows={wellRows}
        rowKey="well"
        exportName="grid-sw-qc-by-well"
        onrowclick={(r) => (ui.highlightedWell = r.well)}
        selectedKey={ui.highlightedWell}
        columns={[
          { key: 'well', label: 'Well' },
          { key: 'nCells', label: 'Cells', format: (v) => fmt.int(v as number) },
          { key: 'fRmse', label: 'Function vs log RMSE', format: (v) => su(v as number) },
          { key: 'gRmse', label: 'Model vs log RMSE', format: (v) => su(v as number) },
          { key: 'gBias', label: 'Model bias', format: (v) => sdiff(v as number) },
          { key: 'gfRmse', label: 'Model vs function RMSE', format: (v) => su(v as number) },
          { key: 'hc', label: 'Model HC ratio', format: (v) => (v == null ? '–' : (v as number).toFixed(3)) },
        ]}
      />
    {/snippet}
  </Card>
</div>

<style>
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: flex-end;
  }
  .hint,
  .muted,
  .explain {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.45;
    margin: var(--space-2) 0 0;
  }
  .explain {
    font-size: var(--fs-sm);
    margin: 0 0 var(--space-3);
    color: var(--ink);
  }
  .need {
    margin-top: var(--space-3);
    display: flex;
    gap: var(--space-3);
    align-items: center;
    border-left: 3px solid var(--status-warning);
    padding: 4px 10px;
    font-size: var(--fs-sm);
  }
  .slider {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin-bottom: var(--space-2);
    font-size: var(--fs-sm);
  }
  .slider input {
    flex: 1;
  }
  .slider .lbl {
    font-weight: 600;
  }
  .slider .val {
    min-width: 150px;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .ph {
    position: relative;
    height: 420px;
  }
  .ph.small {
    height: 200px;
  }
  .col {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }
  dl {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 4px var(--space-3);
    margin: 0;
    font-size: var(--fs-sm);
  }
  dt {
    color: var(--ink-2);
  }
  dd {
    margin: 0;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .apply {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    align-items: flex-start;
  }
  .txt {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .txt input {
    height: var(--control-h);
    width: 180px;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    padding: 0 8px;
  }
  .swl {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }
  .state {
    font-size: var(--fs-sm);
    margin: 0;
  }
  .qc {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--space-5);
    align-items: start;
  }
  .trip {
    border-collapse: collapse;
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
    width: 100%;
  }
  .trip th {
    font-weight: 500;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    text-align: left;
    border-bottom: 1px solid var(--border);
    padding: 0 10px 3px 0;
  }
  .trip td {
    padding: 5px 10px 5px 0;
    border-bottom: 1px solid var(--border);
  }
  .trip .n {
    text-align: right;
  }
  .trip tr.sep td {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    padding-top: 10px;
  }
  @container view (max-width: 1072px) {
    .qc {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
