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
  import Info from '$lib/ui/Info.svelte';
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
  import ModelStrip from '$lib/workflow/ModelStrip.svelte';
  import { chain, downstreamOf } from '$lib/workflow/chain.svelte';
  import type { PropertyHeadline, WorkflowCall, WorkflowNode, WorkflowWhatIf } from '$lib/api/types.workflow';
  import type { ModelingParams } from '$lib/api/types.modeling';
  import { paramDiff } from './store.svelte';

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
        chain.refresh(),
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
    void chain.refresh(); // a removed or renamed result leaves (or renames) its step of the chain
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
        // a step of the stored model chain (a reopened project): open it as it was run
        if (!s.initialised && s.params === null) {
          const n = chainNode(st.id);
          const c = n ? callFor(n) : null;
          if (n && c) restoreFlags(s, st.id, n, c);
        }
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
  // (a facies property gains codes as more zones are modelled: a code that was not on offer before
  // gets its default too, otherwise a zone modelled later would silently end up with N/G = 0)
  $effect(() => {
    const codes = propertyCodes(desc, faciesOut);
    const s = modeling.steps.ntg;
    if (!codes.length) return;
    untrack(() => {
      const all = codes.map((c) => c.code);
      if (s.netCodes === null) {
        s.netCodes = guessNetCodes(codes);
        s.netCodesSeen = all;
        return;
      }
      if (s.netCodesSeen === null) return;
      const seen = new Set(s.netCodesSeen);
      const fresh = codes.filter((c) => !seen.has(c.code));
      if (!fresh.length) return;
      s.netCodesSeen = all;
      const net = new Set([...s.netCodes, ...guessNetCodes(fresh)]);
      if (net.size !== s.netCodes.length) s.netCodes = all.filter((c) => net.has(c));
    });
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

  async function fetchDefaults(s: StepState, id: StepId, req: ModelingDefaultsParams, key: string, fresh = false) {
    s.defaultsKey = key;
    s.defaultsFilter = JSON.stringify(req.filter ?? {});
    s.defaultsLoading = true;
    s.defaultsError = null;
    try {
      const d = await call<ModelingDefaults>('modeling_defaults', plain(req));
      if (s.defaultsKey !== key) return;
      applyDefaults(s, id, d, fresh);
    } catch (e) {
      if (s.defaultsKey === key) s.defaultsError = toApiError(e, 'modeling_defaults');
    } finally {
      if (s.defaultsKey === key) s.defaultsLoading = false;
    }
  }

  function applyDefaults(s: StepState, id: StepId, d: ModelingDefaults, fresh = false) {
    // going back to a step that was run: its stored recipe, not a new proposal (unless asked for)
    const stored = fresh ? null : storedJob(id, d.interval);
    const useStored = !!stored && stored.curve === d.params.curve;
    const p = editable(useStored ? stored! : d.params);
    if (d.kind === 'continuous') p.transform ??= {};
    s.defaults = d;
    s.params = p;
    s.edited = {};
    if (useStored) return;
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
    if (req && key) fetchDefaults(step, stepId, req, key, true);
  }

  // ------------------------------------------------------------ the stored recipe (model chain)
  /** The chain step a modelling step stands for: the one that writes its output property. */
  function chainNode(id: StepId): WorkflowNode | null {
    const s = modeling.steps[id];
    const own = chain.node(cleanName(s.outName));
    if (own && own.stage === id) return own;
    return chain.nodes.find((n) => n.stage === id && n.method.startsWith('modeling_')) ?? null;
  }
  /** The call of a chain step for the current interval (zone). */
  function callFor(n: WorkflowNode, label = intervalLabel()): WorkflowCall | null {
    return n.calls.find((c) => c.key === label) ?? (n.method === 'modeling_net_to_gross' ? n.calls[0] : null) ?? null;
  }
  function intervalLabel(): string {
    if (modeling.zone) return modeling.zone;
    const iv = desc?.intervals[0];
    return iv ? `K${iv.kRange[0]}-${iv.kRange[1]}` : '';
  }
  function jobOf(c: WorkflowCall | null): ModelingParams | null {
    return c && (c.method === 'modeling_run' || c.method === 'modeling_realizations') ? (c.params.params as ModelingParams) : null;
  }
  /** The stored job of step `id` for interval `label`, when the step writes the property the chain knows. */
  function storedJob(id: StepId, label: string): ModelingParams | null {
    const n = chain.node(cleanName(modeling.steps[id].outName));
    return n && n.stage === id ? jobOf(callFor(n, label)) : null;
  }
  /** A job as the parameter panel edits it (zone and filter are added when it is sent). */
  function editable(job: ModelingParams): ModelingParams {
    const p = plain(job);
    delete p.filter;
    delete p.zone;
    delete p.kRange;
    p.scaleUp ??= {};
    return p;
  }
  /** Set a step's choices (curve, per facies, co-simulation, N/G route) as its stored run had them. */
  function restoreFlags(s: StepState, id: StepId, n: WorkflowNode, c: WorkflowCall) {
    s.source = 'model';
    s.outName = n.id;
    if (c.method === 'modeling_net_to_gross') {
      s.ntgRoute = 'facies';
      s.netCodes = (c.params.netCodes as number[]) ?? s.netCodes;
      // codes the facies property has now were on offer for that run; without the property (a
      // reopened project before its rebuild) the stored run decides and nothing is added
      const known = propertyCodes(desc, String(c.params.facies ?? '')).map((k) => k.code);
      s.netCodesSeen = known.length ? known : null;
      return;
    }
    const job = jobOf(c);
    if (!job) return;
    if (job.curve) s.curve = job.curve;
    if (id === 'ntg') {
      s.ntgRoute = job.netCutoffs?.length ? 'cutoffs' : 'flag';
      if (job.netCutoffs?.length) s.netCutoffs = plain(job.netCutoffs);
    }
    if (id === 'porosity' || id === 'permeability') s.perFacies = !!job.perFacies?.property;
    if (id === 'permeability') {
      s.cosim = !!job.secondary?.property;
      if (job.secondary) s.correlation = job.secondary.correlation;
      const fc: Record<string, number> = {};
      for (const [code, o] of Object.entries(job.perFacies?.overrides ?? {})) if (o.secondary) fc[code] = o.secondary.correlation;
      s.faciesCorrelation = fc;
    }
  }
  /** Back to exactly the parameters the stored run used. */
  function revertToStored() {
    const n = stepNode;
    const c = recipeCall;
    const j = recipeJob;
    if (!n || !c) return;
    restoreFlags(step, stepId, n, c);
    if (j) {
      step.params = editable(j);
      step.edited = {};
    }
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

  const stepNode = $derived(chain.status && desc ? chainNode(stepId) : null);
  /** every step downstream of this one (not only the direct dependants): what a run re-runs */
  const dependents = $derived(stepNode ? [...downstreamOf(chain.nodes, stepNode.id)].filter((id) => id !== stepNode.id) : []);
  const recipeCall = $derived(stepNode && stepNode.id === cleanName(step.outName) ? callFor(stepNode) : null);
  const recipeJob = $derived(jobOf(recipeCall));
  const recipeDiff = $derived(recipeJob && job ? paramDiff(recipeJob, job) : []);

  // ------------------------------------------------------------ what-if: the edit's effect downstream, not stored
  let whatIf = $state.raw<{ key: string; r: WorkflowWhatIf } | null>(null);
  let whatIfBusy = $state(false);
  let whatIfError = $state.raw<ApiCallError | null>(null);
  const whatIfKey = $derived(job ? JSON.stringify([stepNode?.id, recipeCall?.key, job, filter.value]) : '');
  /** shown only while the parameters are exactly those it was computed for */
  const whatIfShown = $derived(whatIf && whatIf.key === whatIfKey ? whatIf.r : null);
  async function runWhatIf() {
    if (!stepNode || !recipeCall || !job) return;
    const key = whatIfKey;
    whatIfBusy = true;
    whatIfError = null;
    try {
      const r = await call<WorkflowWhatIf>('workflow_whatif', {
        id: stepNode.id, key: recipeCall.key, params: { ...recipeCall.params, params: job, name: stepNode.id }, filter: filter.value,
      });
      whatIf = { key, r };
    } catch (e) {
      whatIfError = toApiError(e, 'workflow_whatif');
    } finally {
      whatIfBusy = false;
    }
  }
  function zoneMean(h: PropertyHeadline | null | undefined): number | null {
    if (!h || h.kind !== 'continuous') return null;
    return h.zones?.find((z) => z.zone === modeling.zone)?.mean ?? h.mean ?? null;
  }
  const whatIfText = $derived.by(() => {
    const r = whatIfShown;
    if (!r) return null;
    const parts: string[] = [];
    for (const n of r.nodes) {
      const a = zoneMean(n.stored as PropertyHeadline);
      const b = zoneMean(n.whatIf);
      if (a != null && b != null && (n.stage === 'porosity' || n.stage === 'permeability' || n.stage === 'ntg' || n.stage === 'sw'))
        parts.push(`${n.id} ${fmt.num(a)} → ${fmt.num(b)}`);
    }
    const v = r.volumes;
    if (v?.stored && v.whatIf) {
      const gas = v.whatIf.giipFree > 0 && v.whatIf.stoiip <= 0;
      const q = gas ? 'giipFree' : 'stoiip';
      const f = gas ? 1e-9 : 1e-6;
      const rel = v.stored[q] ? v.whatIf[q] / v.stored[q] - 1 : null;
      parts.push(`${gas ? 'free GIIP' : 'STOIIP'} ${fmt.num(v.stored[q] * f)} → ${fmt.num(v.whatIf[q] * f)} ${gas ? 'GSm³' : 'MSm³'}${rel != null ? ` (${rel >= 0 ? '+' : '−'}${Math.abs(rel * 100).toFixed(1)} %)` : ''}`);
    }
    return parts.join(' · ');
  });

  // the chain re-ran steps: refresh what this view shows
  let seenRevision = chain.revision;
  $effect(() => {
    const r = chain.revision;
    if (r === seenRevision) return;
    seenRevision = r;
    untrack(() => {
      modeling.revision++;
      dataQ.refetch();
      previewQ.refetch();
      layerQ.refetch();
    });
  });
  // the strip asked to open one of our steps
  $effect(() => {
    const f = chain.focus;
    if (!f || !STEPS.some((s) => s.id === f.stage)) return;
    untrack(() => openStep(f.stage as StepId, f.id));
  });
  function openStep(id: StepId, nodeId?: string) {
    chain.focus = null;
    modeling.step = id;
    const n = nodeId ? chain.node(nodeId) : null;
    if (n && cleanName(modeling.steps[id].outName) !== n.id) {
      const c = n.calls.find((x) => x.key === intervalLabel()) ?? n.calls[0];
      if (c && modeling.zone !== c.key && gridZones.includes(c.key)) modeling.zone = c.key;
      if (c) restoreFlags(modeling.steps[id], id, n, c);
    }
  }
  function openNode(n: WorkflowNode) {
    if (STEPS.some((s) => s.id === n.stage)) openStep(n.stage as StepId, n.id);
    else chain.open(n);
  }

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
  /** the long form of the run notice (per zone against the facies log), on hover */
  let runNoticeDetail = $state<string | null>(null);

  const outName = $derived(cleanName(step.outName));
  const outExists = $derived(!!desc?.properties.some((p) => p.name === outName));
  const outIsFile = $derived(!!desc?.properties.some((p) => p.name === outName && p.origin === 'file'));
  const canRun = $derived(
    busy === null &&
      !!outName &&
      !outIsFile &&
      (job !== null || (stepId === 'ntg' && step.source === 'model' && step.ntgRoute === 'facies' && !!faciesOut && (step.netCodes?.length ?? 0) > 0)),
  );

  async function runZone(opts: { quiet?: boolean } = {}) {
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
        const short = r.qc.zones.filter((z) => z.model !== null).map((z) => `${z.zone} ${fmt.pct(z.model)}`).join(' · ');
        runNotice = `${r.property} · net ${fmt.pct(r.netFraction)}${short ? ` · ${short}` : ''}`;
        runNoticeDetail = `Net fraction of ${fmt.int(r.nDefined)} cells (whole grid, from ${faciesOut})${zq ? `\nBy zone: ${zq}` : ''}`;
        await changed();
        void chain.ran(r.property, `${stepMeta.label} was written`);
        return;
      } else {
        busy = 'run';
        const r = await call<ModelingRun>('modeling_run', { params: job, name: outName, realization: modeling.realization });
        if (id !== actionSeq) return;
        s.runs = { ...s.runs, [zk]: r };
        modeling.qcTab = modeling.qcTab === 'realizations' ? 'distribution' : modeling.qcTab;
        await changed();
        if (!opts.quiet) void chain.ran(r.property, `${stepMeta.label.toLowerCase()} was run in ${zk}`);
        lastRanProperty = r.property;
      }
    } catch (e) {
      if (id === actionSeq) actionError = toApiError(e);
    } finally {
      if (id === actionSeq) busy = null;
    }
  }

  /**
   * "Run all zones" (UX-13): the zone shown first, with its parameters as edited, then every other
   * grid zone as it opens when picked (its stored recipe, else the proposal from its data) - the
   * per-zone run done for the user, one stored run per zone. The model chain updates once, at the end.
   */
  let lastRanProperty: string | null = null;
  let allZones = $state<{ i: number; n: number; zone: string } | null>(null);
  async function until(cond: () => boolean, ms = 60_000) {
    const t0 = performance.now();
    while (!cond()) {
      if (performance.now() - t0 > ms) throw new Error('timed out waiting for the zone parameters');
      await new Promise((r) => setTimeout(r, 40));
    }
  }
  async function runAllZones() {
    const zones = gridZones.filter((z): z is string => z !== null);
    if (!zones.length || !canRun) return;
    const start = modeling.zone;
    const order = [...(start && zones.includes(start) ? [start] : []), ...zones.filter((z) => z !== start)];
    lastRanProperty = null;
    try {
      for (const [i, z] of order.entries()) {
        allZones = { i: i + 1, n: order.length, zone: z };
        if (modeling.zone !== z) {
          modeling.zone = z;
          // the zone's parameters arrive (stored recipe or proposal) and its job is built
          await until(() => step.defaultsKey === defaultsKey(defaultsReq) && !step.defaultsLoading && !!job && job.zone === z && busy === null);
        }
        await runZone({ quiet: true });
        if (actionError) break;
      }
    } catch (e) {
      actionError = toApiError(e);
    } finally {
      allZones = null;
      if (start && modeling.zone !== start) modeling.zone = start;
    }
    if (lastRanProperty) void chain.ran(lastRanProperty, `${stepMeta.label.toLowerCase()} was run in ${fmt.plural(order.length, 'zone')}`);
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
      void chain.ran(r.set, `${r.n} ${stepMeta.label.toLowerCase()} realisations were run in ${zk}`);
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
  <ModelStrip zone={modeling.zone} onopen={openNode} />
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
      {#if zoned && gridZones.filter((z) => z !== null).length > 1 && !(stepId === 'ntg' && step.ntgRoute === 'facies' && step.source === 'model')}
        <Button disabled={!canRun || allZones !== null} onclick={runAllZones} data-modeling-run-all
          title="Run {modeling.zone ?? 'this zone'} with these parameters, then every other zone as it opens (its stored run, else the proposal from its data); one stored run per zone">
          {allZones ? `Zone ${allZones.i} of ${allZones.n}…` : 'Run all zones'}
        </Button>
      {/if}
      <Button variant="primary" icon="layers" disabled={!canRun} onclick={() => runZone()} data-modeling-run>
        {stepId === 'ntg' && step.ntgRoute === 'facies' && step.source === 'model' ? 'Write N/G' : `Run ${modeling.zone ?? 'grid'}`}
      </Button>
      <IconButton icon="table" label="Results: properties and realisation sets" pressed={modeling.drawerOpen} onclick={() => (modeling.drawerOpen = !modeling.drawerOpen)} />
    </div>
  </header>

  {#if descError}
    <div class="pad"><ErrorNotice error={descError} onretry={loadDescription} /></div>
  {/if}
  {#if recipeCall && stepNode && modelsHere(stepId)}
    <div class="recipe" class:changed={recipeDiff.length > 0} data-recipe-line>
      {#if recipeDiff.length}
        <span class="rl">Changed since the stored run of {stepNode.id} in {recipeCall.key}:</span>
        <span class="rd" title={recipeDiff.join('\n')}>{recipeDiff.slice(0, 4).join(' · ')}{recipeDiff.length > 4 ? ` · and ${recipeDiff.length - 4} more` : ''}</span>
        <span class="rh" data-dependents={dependents.length} title={dependents.length ? `${chain.autoUpdate ? 'Re-run after this run' : 'Marked out of date by this run'}: ${dependents.join(', ')}` : undefined}>Run {modeling.zone ?? 'grid'} to apply{dependents.length ? ` · ${dependents.length} downstream ${chain.autoUpdate ? 'will update' : 'go out of date'}` : ''}</span>
        <Button size="sm" variant="ghost" onclick={revertToStored}>Revert to stored</Button>
        {#if stepNode.downstream.length}
          <Button size="sm" variant="ghost" icon="chart" disabled={whatIfBusy || !job} onclick={runWhatIf} title="Run this edit and everything after it on temporary copies, show the effect, store nothing" data-whatif>
            {whatIfBusy ? 'Computing what-if…' : 'What-if downstream'}
          </Button>
        {/if}
      {:else}
        <span class="rl">{stepNode.id} · {recipeCall.key} as run</span>
        <span class="rh" title={stepNode.state === 'current' ? undefined : stepNode.reasons.join('\n')}>
          seed {recipeJob?.seed ?? 1}{recipeCall.ranAt ? ` · ${new Date(recipeCall.ranAt).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}` : ''}
          {#if stepNode.state === 'current'}· current{:else}· <b>{stepNode.state === 'failed' ? 'failed' : 'out of date'}</b> <Info text={stepNode.reasons.join(' ') || 'Run the step again.'} />{/if}
        </span>
      {/if}
    </div>
    {#if whatIfShown && recipeDiff.length}
      <div class="whatif" role="status" data-whatif-line>
        <span class="wbadge">what-if · not stored</span>
        <span>{whatIfText}</span>
        <span class="rh">
          (this edit run with {whatIfShown.ran.slice(1).join(', ')} on temporary copies in {fmt.duration(whatIfShown.ms)}{whatIfShown.volumes && whatIfShown.volumes.storedState !== 'current' ? '; the stored volumes are out of date, so compare with care' : ''}. Run {modeling.zone ?? 'grid'} to store it.)
          {#each whatIfShown.notes as n, i (i)}{n} {/each}
        </span>
      </div>
    {:else if whatIfError}
      <div class="pad-s"><ErrorNotice compact error={whatIfError} title="The what-if failed" /></div>
    {/if}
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
      {#if runNotice}<p class="notice-line" title={runNoticeDetail}>{runNotice}</p>{/if}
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
  @container view (max-width: 1032px) {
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
  .recipe {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 2px 8px;
    padding: 4px 16px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    border-bottom: 1px solid var(--border);
    background: var(--surface);
  }
  .recipe.changed {
    background: var(--accent-wash);
    color: var(--ink);
  }
  .recipe .rl {
    font-weight: 500;
  }
  .recipe .rd {
    font-variant-numeric: tabular-nums;
    min-width: 0;
  }
  .recipe .rh {
    color: var(--ink-2);
  }
  .whatif {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 2px 8px;
    padding: 4px 16px 5px;
    font-size: var(--fs-sm);
    border-bottom: 1px dashed var(--accent);
    background: var(--surface);
    font-variant-numeric: tabular-nums;
  }
  .wbadge {
    font-size: var(--fs-xs);
    color: var(--accent-ink);
    border: 1px dashed var(--accent);
    border-radius: 999px;
    padding: 0 7px;
    white-space: nowrap;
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
