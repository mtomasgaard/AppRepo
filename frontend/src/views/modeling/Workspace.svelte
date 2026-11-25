<!--
  The modelling workspace: stepper + parameters on the left, the live slice canvas with its QC
  strip in the middle, the results drawer on the right.

  The loop: every parameter change re-sends a debounced `modeling_preview` (the query helper
  keeps the last frame while the next is computed); "Run zone" writes the zone with
  `modeling_run`; "Realisations" writes a set with `modeling_realizations`.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { GridLayer } from '$lib/api/types.grid';
  import type {
    ModelingData,
    ModelingDefaults,
    ModelingDefaultsParams,
    ModelingDescription,
    ModelingNetToGross,
    ModelingPreview,
    ModelingProperties,
    ModelingRealizations,
    ModelingRun,
  } from '$lib/api/types.modeling';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Select from '$lib/ui/Select.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import {
    buildJob,
    candidateCurves,
    candidateProperties,
    defaultOutName,
    defaultsKey,
    defaultsRequest,
    faciesFor,
    guessNetCodes,
    modelsHere,
    propertyCodes,
    stepOutput,
  } from './job';
  import {
    cleanName,
    hasQualityCutoffs,
    modeling,
    plain,
    STEPS,
    withoutQualityCutoffs,
    type StepId,
    type StepState,
  } from './store.svelte';
  import Stepper from './Stepper.svelte';
  import StepSetup from './StepSetup.svelte';
  import ParamGroups from './ParamGroups.svelte';
  import SliceCanvas from './SliceCanvas.svelte';
  import QcStrip from './QcStrip.svelte';
  import ResultsDrawer from './ResultsDrawer.svelte';
  import RunMenu from './RunMenu.svelte';

  // ------------------------------------------------------------ describe + results listing
  let desc = $state.raw<ModelingDescription | undefined>(undefined);
  let descError = $state.raw<ApiCallError | null>(null);
  let descSeq = 0;
  async function loadDescription() {
    const id = ++descSeq;
    try {
      const [d, p] = await Promise.all([
        call<ModelingDescription>('modeling_describe'),
        call<ModelingProperties>('modeling_properties'),
      ]);
      if (id !== descSeq) return;
      desc = d;
      modeling.properties = p;
      descError = null;
    } catch (e) {
      if (id === descSeq) descError = toApiError(e, 'modeling_describe');
    }
  }
  $effect(() => {
    void modeling.revision;
    untrack(loadDescription);
  });

  /** after anything that adds / removes / renames properties */
  async function changed() {
    modeling.revision++;
    await project.refreshSummary();
  }

  // ------------------------------------------------------------ zone
  const intervals = $derived(desc?.intervals ?? []);
  const gridZones = $derived(intervals.map((i) => i.zone));
  const zoned = $derived(gridZones.some((z) => z !== null));
  const interval = $derived(intervals.find((i) => i.zone === modeling.zone) ?? null);
  const projectZones = $derived((project.summary?.zones ?? []).map((z) => z.name));
  const zoneOptions = $derived([
    ...gridZones.filter((z): z is string => z !== null).map((z) => ({ value: z, label: z })),
    ...projectZones
      .filter((z) => !gridZones.includes(z))
      .map((z) => ({ value: z, label: `${z} - not a grid zone`, disabled: true })),
  ]);

  // follow the global zone filter / the project's primary zone
  $effect(() => {
    if (!desc) return;
    const active = filter.activeZones;
    untrack(() => {
      if (!zoned) {
        modeling.zone = null;
        return;
      }
      const inGrid = (z: string | null) => !!z && gridZones.includes(z);
      const cur = modeling.zone;
      if (inGrid(cur) && (active.includes(cur!) || !active.some(inGrid))) return;
      const primary = project.primaryZone;
      const pick =
        (inGrid(primary) && active.includes(primary!) ? primary : null) ??
        active.find(inGrid) ??
        (inGrid(primary) ? primary : null) ??
        gridZones.find((z) => z !== null) ??
        null;
      if (pick !== cur) {
        modeling.zone = pick;
        modeling.index = { i: null, j: null, k: null };
      }
    });
  });
  const zoneOutsideFilter = $derived(
    !!modeling.zone && filter.zones !== null && !filter.activeZones.includes(modeling.zone),
  );
  /** project zones in the filter that the grid does not have (explained, not hidden) */
  const missingZones = $derived(filter.activeZones.filter((z) => zoned && !gridZones.includes(z)));

  // ------------------------------------------------------------ step initialisation
  $effect(() => {
    if (!desc) return;
    const d = desc;
    untrack(() => {
      for (const st of STEPS) {
        const s = modeling.steps[st.id];
        const curves = candidateCurves(d, st.id);
        if (!s.curve || !d.curves.some((c) => c.name === s.curve)) s.curve = curves[0]?.name ?? null;
        const props = candidateProperties(d, st.id);
        if (!s.existing || !props.some((p) => p.name === s.existing)) s.existing = props[0]?.name ?? null;
        if (!s.outName) s.outName = defaultOutName(st.id, s.curve);
        if (st.id === 'facies' && !s.curve && s.existing) s.source = 'existing';
      }
      // no facies log but a net flag: N/G from the flag is the natural route
      const ntg = modeling.steps.ntg;
      if (!ntg.initialised && !d.curves.some((c) => c.family === 'facies') && d.curves.some((c) => c.family === 'netflag'))
        ntg.ntgRoute = 'flag';
      for (const st of STEPS) modeling.steps[st.id].initialised = true;
    });
  });

  const stepId = $derived(modeling.step);
  const step = $derived<StepState>(modeling.steps[stepId]);

  // N/G from facies: default net codes once the facies output is known
  const faciesOut = $derived(stepOutput('facies', desc));
  $effect(() => {
    const codes = propertyCodes(desc, faciesOut);
    const s = modeling.steps.ntg;
    if (codes.length && s.netCodes === null) untrack(() => (s.netCodes = guessNetCodes(codes)));
  });

  // ------------------------------------------------------------ defaults (proposal from the data)
  const defaultsReq = $derived(defaultsRequest(stepId, desc, filter.value));
  $effect(() => {
    const req = defaultsReq;
    const key = defaultsKey(req);
    const s = step;
    if (!req || !key || key === untrack(() => s.defaultsKey)) return;
    untrack(() => fetchDefaults(s, stepId, req, key));
  });

  async function fetchDefaults(s: StepState, id: StepId, req: ModelingDefaultsParams, key: string) {
    s.defaultsKey = key;
    s.defaultsFilter = JSON.stringify(req.filter ?? {});
    s.defaultsLoading = true;
    s.defaultsError = null;
    try {
      const d = await call<ModelingDefaults>('modeling_defaults', plain(req));
      if (s.defaultsKey !== key) return;
      applyDefaults(s, id, d);
    } catch (e) {
      if (s.defaultsKey === key) s.defaultsError = toApiError(e, 'modeling_defaults');
    } finally {
      if (s.defaultsKey === key) s.defaultsLoading = false;
    }
  }

  function applyDefaults(s: StepState, id: StepId, d: ModelingDefaults) {
    const p = plain(d.params);
    delete p.filter;
    delete p.zone;
    delete p.kRange;
    p.scaleUp ??= {};
    if (d.kind === 'continuous') p.transform ??= {};
    s.defaults = d;
    s.params = p;
    s.edited = {};
    if (id === 'permeability') {
      const sec = d.suggestions.secondary.find((x) => x.property === stepOutput('porosity', desc));
      if (sec) s.correlation = Math.round(sec.dataCorrelation * 20) / 20;
      s.faciesCorrelation = {};
    }
  }

  /** the proposal again with the current filter (a filter edit alone keeps the user's parameters) */
  function repropose() {
    const req = defaultsReq;
    const key = defaultsKey(req);
    if (req && key) fetchDefaults(step, stepId, req, key);
  }

  // ------------------------------------------------------------ the job and its queries
  const job = $derived(buildJob(stepId, desc, filter.value));
  const facProp = $derived(faciesFor(stepId, desc));
  const dataQ = createQuery<ModelingData>(() => (job ? { method: 'modeling_data', params: { params: job } } : null), { debounceMs: 150 });
  /** the same data without the INCL / TVDUNC limits: what the data-quality filter removed */
  const baseQ = createQuery<ModelingData>(
    () =>
      job && job.filter && hasQualityCutoffs(job.filter)
        ? { method: 'modeling_data', params: { params: { ...job, filter: withoutQualityCutoffs(job.filter) } } }
        : null,
    { debounceMs: 250 },
  );

  const simbox = $derived(dataQ.data?.simbox ?? step.defaults?.simbox ?? interval?.simbox ?? null);
  const sliceIndex = $derived.by<number | null>(() => {
    const sb = interval?.simbox ?? simbox;
    if (!sb) return null;
    const ax = modeling.axis;
    const r = ax === 'i' ? sb.iRange : ax === 'j' ? sb.jRange : sb.kRange;
    const v = modeling.index[ax];
    return v !== null && v >= r[0] && v <= r[1] ? v : Math.round((r[0] + r[1]) / 2);
  });

  const previewQ = createQuery<ModelingPreview>(
    () =>
      job && sliceIndex !== null
        ? { method: 'modeling_preview', params: { params: job, axis: modeling.axis, index: sliceIndex, realization: modeling.realization } }
        : null,
    { debounceMs: 150 },
  );
  const pinQ = createQuery<ModelingPreview>(
    () => {
      const pin = modeling.pin;
      if (!pin || pin.step !== stepId || sliceIndex === null || !job) return null;
      return {
        method: 'modeling_preview',
        params: { params: { ...pin.params, zone: modeling.zone }, axis: modeling.axis, index: sliceIndex, realization: modeling.realization },
      };
    },
    { debounceMs: 150 },
  );

  // existing property / N/G-from-facies: show the property's layer
  const shownProperty = $derived.by<string | null>(() => {
    if (step.source === 'existing') return step.existing;
    if (stepId === 'ntg' && step.ntgRoute === 'facies') return faciesOut;
    return null;
  });
  const layerQ = createQuery<GridLayer>(() =>
    shownProperty && modeling.axis === 'k' && sliceIndex !== null
      ? { method: 'grid_layer', params: { property: shownProperty, k: sliceIndex } }
      : null,
  );
  const geomQ = createQuery<GridLayer>(
    () => (modeling.axis === 'k' && sliceIndex !== null ? { method: 'grid_layer', params: { stat: 'top', k: sliceIndex } } : null),
    { debounceMs: 60 },
  );

  // QC of the last run of this step in this zone; or from the session store (modeling_qc)
  const zoneKey = $derived(modeling.zone ?? '(grid)');
  const lastRun = $derived<ModelingRun | null>(step.runs[zoneKey] ?? null);
  const lastSet = $derived<ModelingRealizations | null>(step.sets[zoneKey] ?? null);

  // ------------------------------------------------------------ actions
  type Busy = null | 'run' | 'ntg' | 'realizations';
  let busy = $state<Busy>(null);
  let busyStarted = $state(0);
  let actionError = $state.raw<ApiCallError | null>(null);
  let actionSeq = 0;
  let runNotice = $state<string | null>(null);

  const outName = $derived(cleanName(step.outName));
  const outExists = $derived(!!desc?.properties.some((p) => p.name === outName));
  const outIsFile = $derived(!!desc?.properties.some((p) => p.name === outName && p.origin === 'file'));
  const canRun = $derived(
    busy === null &&
      !!outName &&
      !outIsFile &&
      (job !== null || (stepId === 'ntg' && step.source === 'model' && step.ntgRoute === 'facies' && !!faciesOut && (step.netCodes?.length ?? 0) > 0)),
  );

  async function runZone() {
    if (!canRun) return;
    const id = ++actionSeq;
    const s = step;
    const zk = zoneKey;
    actionError = null;
    runNotice = null;
    busyStarted = performance.now();
    try {
      if (stepId === 'ntg' && s.ntgRoute === 'facies') {
        busy = 'ntg';
        const r = await call<ModelingNetToGross>('modeling_net_to_gross', { facies: faciesOut, netCodes: s.netCodes, name: outName });
        const zq = r.qc.zones
          .filter((z) => z.model !== null)
          .map((z) => `${z.zone} ${fmt.pct(z.model)}${z.log !== null ? ` (facies log ${fmt.pct(z.log)}, model at the wells ${fmt.pct(z.modelAtWells)})` : ''}`)
          .join('; ');
        runNotice = `${r.property}: net fraction ${fmt.pct(r.netFraction)} of ${fmt.int(r.nDefined)} cells (whole grid, from ${faciesOut})${zq ? ` - by zone: ${zq}` : ''}`;
      } else {
        busy = 'run';
        const r = await call<ModelingRun>('modeling_run', { params: job, name: outName, realization: modeling.realization });
        if (id !== actionSeq) return;
        s.runs = { ...s.runs, [zk]: r };
        modeling.qcTab = modeling.qcTab === 'realizations' ? 'distribution' : modeling.qcTab;
      }
      await changed();
    } catch (e) {
      if (id === actionSeq) actionError = toApiError(e);
    } finally {
      if (id === actionSeq) busy = null;
    }
  }

  async function runRealizations(opts: { name: string; n: number; keep: number }) {
    if (!job) return;
    const id = ++actionSeq;
    const s = step;
    const zk = zoneKey;
    busy = 'realizations';
    busyStarted = performance.now();
    actionError = null;
    try {
      const r = await call<ModelingRealizations>('modeling_realizations', { params: job, name: opts.name, n: opts.n, keep: opts.keep });
      s.sets = { ...s.sets, [zk]: r };
      if (id === actionSeq) modeling.qcTab = 'realizations';
      await changed();
    } catch (e) {
      if (id === actionSeq) actionError = toApiError(e);
    } finally {
      if (id === actionSeq) busy = null;
    }
  }
  /** a newer request supersedes the one shown (the engine finishes it; its result is still stored) */
  function supersede() {
    actionSeq++;
    busy = null;
  }

  let now = $state(0);
  $effect(() => {
    if (!busy) return;
    now = performance.now();
    const t = setInterval(() => (now = performance.now()), 200);
    return () => clearInterval(t);
  });

  function pinCurrent() {
    if (modeling.pin && modeling.pin.step === stepId) {
      modeling.pin = null;
      return;
    }
    if (!job) return;
    const v = job.variogram;
    modeling.pin = {
      params: plain(job),
      step: stepId,
      label: `${job.algorithm ?? 'grfs'} · ${fmt.metres(v.majorRange)} / ${fmt.metres(v.minorRange ?? v.majorRange)} / ${fmt.num(v.verticalRange)} m · seed ${job.seed ?? 1}`,
    };
  }

  const busyLabel = $derived(
    busy === 'run' ? `Running ${modeling.zone ?? 'the grid'}…` : busy === 'ntg' ? 'Writing N/G…' : busy === 'realizations' ? 'Simulating realisations…' : '',
  );
  const stepMeta = $derived(STEPS.find((s) => s.id === stepId)!);
</script>

<div class="ws">
  <header class="bar">
    <div class="zone">
      {#if zoned}
        <Select label="Zone" bind:value={modeling.zone as string} options={zoneOptions} width="168px" />
      {:else}
        <span class="lbl">Interval</span><span class="strong">whole grid</span>
      {/if}
    </div>
    <div class="title">
      <span class="sn">{stepMeta.n}</span>
      <span class="strong">{stepMeta.label}</span>
      {#if modelsHere(stepId) && job}
        <span class="muted">
          {job.curve ?? 'net indicator'} in {modeling.zone ?? 'the grid'}{#if facProp}&nbsp;· per facies of {facProp}{/if}
        </span>
      {:else if step.source === 'existing'}
        <span class="muted">existing property {step.existing ?? '–'}</span>
      {:else if stepId === 'ntg'}
        <span class="muted">from the facies of {faciesOut ?? 'step 1'}</span>
      {/if}
      {#if dataQ.data && job}
        <span class="chip" title="conditioning cells (blocked well cells) and wells in this zone">
          n = {fmt.int(dataQ.data.blocked.counts.nCells)} cells · {fmt.plural(dataQ.data.blocked.counts.nWells, 'well')}
        </span>
      {/if}
    </div>
    <div class="actions">
      {#if busy}
        <span class="busy" role="status"><span class="spinner"></span>{busyLabel} {fmt.duration(now - busyStarted)}</span>
        {#if busy === 'realizations'}<Button size="sm" variant="ghost" onclick={supersede}>Stop waiting</Button>{/if}
      {/if}
      <Button
        size="md"
        variant={modeling.pin?.step === stepId ? 'primary' : 'default'}
        disabled={!job && modeling.pin?.step !== stepId}
        title={modeling.pin?.step === stepId ? 'Stop comparing' : 'Pin these parameters as A and compare them with your next changes (B)'}
        aria-pressed={modeling.pin?.step === stepId}
        onclick={pinCurrent}
      >
        {modeling.pin?.step === stepId ? 'Unpin A' : 'Pin as A'}
      </Button>
      <RunMenu
        disabled={!job || busy !== null}
        defaultName={`${outName || 'SET'}_set`}
        kind={job?.curve && desc?.curves.find((c) => c.name === job.curve)?.kind === 'discrete' ? 'facies' : 'continuous'}
        onrun={runRealizations}
      />
      <Button variant="primary" icon="layers" disabled={!canRun} onclick={runZone} data-modeling-run>
        {stepId === 'ntg' && step.ntgRoute === 'facies' && step.source === 'model' ? 'Write N/G' : `Run ${modeling.zone ?? 'grid'}`}
      </Button>
      <IconButton icon="table" label="Results: properties and realisation sets" pressed={modeling.drawerOpen} onclick={() => (modeling.drawerOpen = !modeling.drawerOpen)} />
    </div>
  </header>

  {#if descError}
    <div class="pad"><ErrorNotice error={descError} onretry={loadDescription} /></div>
  {/if}

  <div class="body">
    <aside class="side" aria-label="Modelling steps and parameters">
      <Stepper {desc} />
      <div class="side-scroll">
        {#if desc}
          <StepSetup {desc} defaults={step.defaults} data={job ? dataQ.data : undefined} onrepropose={repropose} />
          {#if step.source === 'model' && modelsHere(stepId)}
            {#if step.defaultsError}
              <ErrorNotice compact error={step.defaultsError} onretry={repropose} />
            {:else if step.params}
              <ParamGroups
                {desc}
                data={dataQ.data}
                base={baseQ.data}
                dataStale={dataQ.stale}
                onrepropose={repropose}
              />
            {:else if step.defaultsLoading}
              <p class="muted pad-s">Proposing parameters from the data…</p>
            {/if}
          {/if}
        {/if}
      </div>
    </aside>

    <main class="main">
      {#if actionError}
        <div class="pad-s"><ErrorNotice compact error={actionError} title="The run failed" /></div>
      {/if}
      {#if runNotice}<p class="notice-line">{runNotice}</p>{/if}
      {#if zoneOutsideFilter || missingZones.length}
        <p class="notice-line">
          {#if zoneOutsideFilter}{modeling.zone} is outside the global zone filter; it is modelled because it is the zone chosen here.{/if}
          {#if missingZones.length}
            {missingZones.slice(0, 4).join(', ')}{missingZones.length > 4 ? ` and ${missingZones.length - 4} more` : ''}
            {missingZones.length === 1 ? 'has' : 'have'} no layers in the grid ({project.summary?.grid?.zoneSource === 'none' ? 'un-zoned grid' : `grid zones: ${gridZones.join(', ')}`}) and cannot be modelled.
          {/if}
        </p>
      {/if}
      <div class="canvas-area">
        {#if !desc}
          <EmptyState title="Reading the grid's zones and curves…" icon="layers" />
        {:else}
          <SliceCanvas
            {desc}
            {simbox}
            {sliceIndex}
            preview={previewQ.data && modelsHere(stepId) ? previewQ.data : null}
            previewLoading={previewQ.loading}
            previewError={previewQ.error}
            pinned={modeling.pin?.step === stepId ? (pinQ.data ?? null) : null}
            geometry={geomQ.data ?? null}
            layer={shownProperty ? (layerQ.data ?? null) : null}
            {shownProperty}
            data={job ? (dataQ.data ?? null) : null}
            curve={job?.curve ?? step.curve}
            {job}
          />
        {/if}
      </div>
      {#if !modeling.qcOpen}
        <div class="qc-closed"><Button size="sm" variant="ghost" icon="chart" onclick={() => (modeling.qcOpen = true)}>Show QC</Button></div>
      {:else if desc}
        <QcStrip
          {desc}
          {job}
          preview={previewQ.data && modelsHere(stepId) ? previewQ.data : null}
          pinned={modeling.pin?.step === stepId ? (pinQ.data ?? null) : null}
          data={job ? (dataQ.data ?? null) : null}
          run={lastRun}
          set={lastSet}
          {sliceIndex}
          geometry={geomQ.data ?? null}
        />
      {/if}
    </main>

    {#if modeling.drawerOpen}
      <ResultsDrawer {desc} onchanged={changed} />
    {/if}
  </div>
</div>

<style>
  .ws {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--page);
  }
  .bar {
    display: flex;
    align-items: center;
    gap: 16px;
    padding: 8px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    flex-wrap: wrap;
    row-gap: 6px;
  }
  .zone {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .title {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    flex: 1 1 0;
    overflow: hidden;
    white-space: nowrap;
  }
  .title .muted {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .sn {
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: var(--accent);
    color: var(--on-fill);
    display: grid;
    place-items: center;
    font-size: var(--fs-xs);
    font-weight: 600;
    flex: none;
  }
  .strong {
    font-weight: 600;
  }
  .muted,
  .lbl {
    color: var(--ink-2);
  }
  .chip {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    background: var(--surface-2);
    border-radius: 10px;
    padding: 1px 8px;
    font-variant-numeric: tabular-nums;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-left: auto;
  }
  .busy {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .spinner {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .body {
    flex: 1;
    min-height: 0;
    display: flex;
  }
  .side {
    width: 318px;
    flex: none;
    border-right: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .side-scroll {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 0 0 16px;
  }
  .main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow-y: auto;
  }
  .canvas-area {
    flex: 1 0 auto;
    min-height: 420px;
    display: flex;
    position: relative;
  }
  @media (max-width: 1240px) {
    .side {
      width: 286px;
    }
  }
  .pad {
    padding: 12px 16px 0;
  }
  .pad-s {
    padding: 8px 12px;
  }
  .qc-closed {
    border-top: 1px solid var(--border);
    background: var(--surface);
    padding: 4px 12px;
  }
  .notice-line {
    margin: 0;
    padding: 6px 16px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
</style>
