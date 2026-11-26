/**
 * Working state of the Simulation model view (module level, so it survives navigation).
 *
 * The view keeps a DRAFT set-up - contacts, saturation-height fit settings, manual parameter
 * overrides, grid inputs - and sends it with every analysis call (`contacts` / `model`
 * overrides of the pure saturation endpoints). Nothing is stored until the user saves
 * (sat_set_contacts / sat_set_model) or applies (sat_grid_apply, simready_derive).
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type {
  ContactsSpec,
  FluidSystem,
  RegionSpec,
  SatFitSpecParams,
  SatFunctionId,
  SatGridApplyResult,
  SatGridInputs,
  SatParams,
  SatRegression,
  SatSetup,
  SaturationModelSpec,
} from '$lib/api/types.saturation';
import type { SimRole, SimRoles, SimreadyDefaults } from '$lib/api/types.simready';
import type { ModelingProperties } from '$lib/api/types.modeling';
import { project } from '$lib/state/project.svelte';
import { chain } from '$lib/workflow/chain.svelte';

export type StepId = 1 | 2 | 3 | 4 | 5 | 6;
export const STEPS: { id: StepId; label: string; needsGrid: boolean }[] = [
  { id: 1, label: 'Contacts & fluids', needsGrid: false },
  { id: 2, label: 'Saturation height', needsGrid: false },
  { id: 3, label: 'Grid saturation', needsGrid: true },
  { id: 4, label: 'Derived properties', needsGrid: true },
  { id: 5, label: 'Volumes', needsGrid: true },
  { id: 6, label: 'Checks & export', needsGrid: true },
];

export type RockBy = 'all' | 'zone' | 'curve' | 'permClass';
export type VolumeUnit = 'metric' | 'field';

/** A region being edited: name, membership and the fluid keys it overrides (null = inherited). */
export interface DraftRegion {
  name: string;
  zones: string[];
  codes: number[];
  wells: string[];
  fwl: number | null;
  owc: number | null;
  goc: number | null;
  bo: number | null;
  rs: number | null;
}

/** What a stored Sw property was computed from (to tell whether it is still current). */
export interface AppliedSw {
  name: string;
  outputs: Record<string, string>;
  swlHeight: number | null;
  key: string;
  /** contacts FWL of the default system when applied (for the summary) */
  fwl: number | null;
}

export const FLUID_KEYS = ['rhoWater', 'rhoOil', 'rhoGas', 'sigmaCosOw', 'sigmaCosGw', 'bo', 'bg', 'rs', 'rv'] as const;

function emptyDefault(): FluidSystem {
  return {
    fwl: null, owc: null, goc: null, hydrocarbon: 'oil',
    rhoWater: 1030, rhoOil: 750, rhoGas: 200, sigmaCosOw: 26, sigmaCosGw: 50,
    bo: 1.3, bg: 0.005, rs: null, rv: null,
  };
}

class SimStore {
  step = $state<StepId>(1);
  /** project generation the state below belongs to */
  generation = $state(-1);

  setup = $state.raw<SatSetup | null>(null);
  setupError = $state.raw<ApiCallError | null>(null);
  defaults = $state.raw<SimreadyDefaults | null>(null);
  modeling = $state.raw<ModelingProperties | null>(null);

  // ---------------------------------------------------------------- contacts (draft)
  regionBy = $state<'all' | 'zone' | 'property'>('all');
  regionProperty = $state<string | null>(null);
  gasCapSw = $state<'gasWater' | 'oilWater'>('gasWater');
  fluid = $state<FluidSystem>(emptyDefault());
  regions = $state<DraftRegion[]>([]);
  /** JSON of the contacts as last saved / loaded (dirty check) */
  savedContactsKey = $state('');
  /** a contact line is being dragged (expensive queries wait for the drop) */
  dragging = $state(false);
  scanBy = $state<'well' | 'region'>('well');
  scanFixed = $state(false);
  /** trial FWL range, m TVDSS; null = centred on the FWL when the step opens */
  scanRange = $state<[number, number] | null>(null);

  // ---------------------------------------------------------------- saturation-height fit
  fn = $state<SatFunctionId>('leverett_j');
  rockBy = $state<RockBy>('all');
  rockCurve = $state<string | null>(null);
  permEdges = $state<number[]>([1, 10, 100]);
  splitByFluid = $state(false);
  regression = $state<SatRegression>('nonlinear');
  swirrFit = $state(false);
  swirr = $state(0);
  weightBy = $state<'thickness' | 'poreVolume'>('thickness');
  hMin = $state(0);
  swCurve = $state<string | null>(null);
  porosityCurve = $state<string | null>(null);
  permeabilityCurve = $state<string | null>(null);
  /** manual parameters per group key (`code:fluid`); `origin` tells saved from typed-in */
  overrides = $state<Record<string, { params: SatParams; origin: 'saved' | 'manual' }>>({});
  /** JSON of the model as last saved (dirty check) */
  savedModelKey = $state('');

  // ---------------------------------------------------------------- grid inputs
  gridPorosity = $state<string | null>(null);
  gridPermeability = $state<string | null>(null);
  gridRockType = $state<string | null>(null);
  integration = $state<'cell' | 'centre'>('cell');
  applied = $state.raw<AppliedSw | null>(null);
  /** re-apply the Sw property whenever contacts / function change */
  autoApply = $state(true);

  // ---------------------------------------------------------------- volumes
  volPorosity = $state<string | null>(null);
  /** null = N/G 1, a number = constant, a string = property */
  volNtg = $state<string | number | null>(null);
  volSw = $state<string | null>(null);
  volGroupBy = $state<string>('zone');
  contactRule = $state<'partial' | 'centre'>('partial');
  unit = $state<VolumeUnit>('metric');
  /** realisation set (modelling) whose members replace the porosity / N/G / Sw property */
  realSet = $state<string | null>(null);

  // ---------------------------------------------------------------- hand-over
  roles = $state<SimRoles>({});
  /** bumps after every state-changing call: queries refetch */
  rev = $state(0);
  busy = $state<string | null>(null);
  actionError = $state.raw<ApiCallError | null>(null);

  // ---------------------------------------------------------------- derived
  contacts = $derived.by<ContactsSpec>(() => ({
    regionBy: this.regionBy,
    property: this.regionBy === 'property' ? this.regionProperty : null,
    gasCapSw: this.gasCapSw,
    default: { ...this.fluid },
    regions: this.regions.map(regionSpec),
  }));
  contactsKey = $derived(JSON.stringify(this.contacts));
  contactsDirty = $derived(this.savedContactsKey !== '' && this.contactsKey !== this.savedContactsKey);

  rockType = $derived({
    by: this.rockBy,
    curve: this.rockBy === 'curve' ? this.rockCurve : null,
    edges: this.rockBy === 'permClass' ? [...this.permEdges] : [],
  });

  functionInfo = $derived(this.setup?.functions.find((f) => f.id === this.fn) ?? null);
  needsPermeability = $derived(!!this.functionInfo?.needsPermeability || this.rockBy === 'permClass');

  /** what sat_fit / sat_fwl_scan get (besides filter / contacts) */
  fitSpec = $derived.by<SatFitSpecParams>(() => {
    const s: SatFitSpecParams = {
      function: this.fn,
      rockType: this.rockType,
      splitByFluid: this.splitByFluid,
      fit: { regression: this.regression, swirr: this.swirrFit ? 'fit' : this.swirr },
      weightBy: this.weightBy,
      hMin: this.hMin,
    };
    if (this.swCurve) s.swCurve = this.swCurve;
    if (this.porosityCurve) s.porosityCurve = this.porosityCurve;
    if (this.permeabilityCurve && this.needsPermeability) s.permeabilityCurve = this.permeabilityCurve;
    return s;
  });

  gridInputs = $derived.by<SatGridInputs>(() => {
    const g: SatGridInputs = { integration: this.integration };
    if (this.gridPorosity) g.porosity = this.gridPorosity;
    if (this.gridPermeability) g.permeability = this.gridPermeability;
    if (this.gridRockType && this.rockBy === 'curve') g.rockTypeProperty = this.gridRockType;
    return g;
  });

  /**
   * The value each input was last given automatically (UX-01). An input still holding it follows
   * a newer default - the model chain's property once the chain models that role - while an input
   * the user changed keeps their choice.
   */
  #auto: Record<AutoInput, string | number | null> = blankAuto();
  #autoRoles: SimRoles = {};

  /** Load the set-up for the open project (once per project generation); later calls re-read the
   * grid-side defaults (the model chain may have made a property since). */
  async ensure() {
    if (this.generation === project.generation && (this.setup || this.setupError)) {
      if (this.setup) await this.loadGridSide();
      return;
    }
    this.generation = project.generation;
    this.#auto = blankAuto();
    this.#autoRoles = {};
    this.setup = null;
    this.setupError = null;
    this.defaults = null;
    this.applied = null;
    this.overrides = {};
    this.roles = {};
    this.scanRange = null;
    try {
      const s = await call<SatSetup>('sat_setup');
      this.#adopt(s, true);
      void chain.refresh();
    } catch (e) {
      this.setupError = toApiError(e, 'sat_setup');
    }
    await this.loadGridSide();
  }

  /** simready_defaults + modelling sets; needs a grid (silently skipped without one). */
  async loadGridSide() {
    if (!project.summary?.grid) {
      this.defaults = null;
      return;
    }
    try {
      const d = await call<SimreadyDefaults>('simready_defaults');
      this.defaults = d;
      // keep what the user (or this view) assigned; roles still on their automatic value follow
      const roles: SimRoles = { ...this.roles };
      for (const [k, v] of Object.entries(d.properties) as [SimRole, string | null][]) {
        if (v == null) continue;
        if (roles[k] == null || roles[k] === this.#autoRoles[k]) roles[k] = v;
        this.#autoRoles[k] = v;
      }
      this.roles = roles;
    } catch {
      this.defaults = null;
    }
    if (project.has('modeling_properties')) {
      try {
        this.modeling = await call<ModelingProperties>('modeling_properties');
      } catch {
        this.modeling = null;
      }
    }
    const s = this.setup;
    if (s) {
      // sat_setup's grid defaults depend on the loaded grid: re-read them
      try {
        const fresh = await call<SatSetup>('sat_setup');
        this.setup = fresh;
        this.#gridDefaults(fresh);
      } catch {
        /* keep the old set-up */
      }
    }
  }

  #gridDefaults(s: SatSetup) {
    const props = project.summary?.grid?.properties ?? [];
    const has = (n: string | null) => !!n && props.some((p) => p.name === n);
    const g = s.defaults.grid;
    // an input follows its default while it holds the last automatic value (or nothing valid)
    const follow = (k: AutoInput, value: string | number | null) => {
      const cur = this[k];
      if (cur === this.#auto[k] || (typeof cur === 'string' && !has(cur)) || (cur == null && k !== 'volNtg')) {
        (this[k] as string | number | null) = value;
      }
      this.#auto[k] = value;
    };
    const linked = props.find((p) => p.kind === 'discrete' && p.curve && p.curve === this.rockCurve);
    follow('gridPorosity', g.porosity);
    follow('volPorosity', g.porosity ?? this.gridPorosity);
    follow('gridPermeability', g.permeability);
    follow('gridRockType', g.rockType ?? linked?.name ?? g.discrete[0] ?? null);
    follow('volNtg', g.ntg ?? null);
    const swRole = this.roles.SWATINIT;
    if (!has(this.volSw) && typeof swRole === 'string' && has(swRole)) this.volSw = swRole;
  }

  #adopt(s: SatSetup, initial: boolean) {
    this.setup = s;
    const c = s.contacts;
    this.regionBy = c.regionBy;
    this.regionProperty = c.property;
    this.gasCapSw = c.gasCapSw;
    this.fluid = { ...c.default };
    this.regions = c.regions.map(draftRegion);
    this.savedContactsKey = JSON.stringify(this.contacts);
    if (!initial) return;
    const d = s.defaults.curves;
    this.swCurve = d.sw;
    this.porosityCurve = d.porosity;
    this.permeabilityCurve = d.permeability;
    // prefer a facies log as rock type (a net flag is not a rock type)
    const facies = d.discreteCurves.find((c) => project.curve(c)?.family === 'facies');
    this.rockCurve = facies ?? d.discreteCurves[0] ?? null;
    const m = s.model;
    if (m) {
      this.fn = m.function;
      this.rockBy = m.rockType.by;
      if (m.rockType.curve) this.rockCurve = m.rockType.curve;
      if (m.rockType.edges?.length) this.permEdges = [...m.rockType.edges];
      this.splitByFluid = m.splitByFluid;
      const f = m.source.fit;
      if (f) {
        this.regression = f.regression;
        this.swirrFit = f.swirr === 'fit';
        if (typeof f.swirr === 'number') this.swirr = f.swirr;
      }
      if (m.source.weightBy) this.weightBy = m.source.weightBy;
      if (m.source.hMin != null) this.hMin = m.source.hMin;
      if (m.source.swCurve) this.swCurve = m.source.swCurve;
      if (m.source.porosityCurve) this.porosityCurve = m.source.porosityCurve;
      if (m.source.permeabilityCurve) this.permeabilityCurve = m.source.permeabilityCurve;
      const ov: typeof this.overrides = {};
      for (const g of m.groups) if (g.params) ov[groupKey(g)] = { params: { ...g.params }, origin: 'saved' };
      this.overrides = ov;
      this.savedModelKey = JSON.stringify(m);
    } else {
      // Drogon's Sw logs follow a per-facies function: open on rock typing by the discrete log
      this.rockBy = facies && d.permeability ? 'curve' : 'all';
      this.fn = d.permeability ? 'leverett_j' : 'sw_height';
      this.savedModelKey = '';
    }
    this.#gridDefaults(s);
  }

  /** Function / rock typing changed: manual parameters no longer apply. */
  clearOverrides() {
    this.overrides = {};
  }

  /** Discard unsaved contact edits. */
  revertContacts() {
    if (this.setup) this.#adopt(this.setup, false);
  }

  async #run<T>(label: string, fn: () => Promise<T>): Promise<T | null> {
    this.busy = label;
    this.actionError = null;
    try {
      return await fn();
    } catch (e) {
      this.actionError = toApiError(e);
      return null;
    } finally {
      this.busy = null;
    }
  }

  async saveContacts() {
    const s = await this.#run('Saving contacts', () => call<SatSetup>('sat_set_contacts', { contacts: this.contacts }));
    if (s) {
      this.setup = s;
      this.savedContactsKey = this.contactsKey;
      this.rev++;
    }
  }

  async saveModel(model: SaturationModelSpec | null) {
    if (!model) return;
    const s = await this.#run('Saving model', () => call<SatSetup>('sat_set_model', { model }));
    if (s) {
      this.setup = s;
      this.savedModelKey = JSON.stringify(model);
      this.rev++;
    }
  }

  /** Write the Sw property (and companions) from the working set-up. */
  async applySw(model: SaturationModelSpec, name: string, outputs: Record<string, string>, swlHeight: number | null, quiet = false) {
    const params: Record<string, unknown> = { ...this.gridInputs, model, contacts: this.contacts, name };
    if (Object.keys(outputs).length) params.outputs = outputs;
    if (outputs.swl && swlHeight != null) params.swlHeight = swlHeight;
    const key = applyKey(this.contacts, model, this.gridInputs);
    const run = () => call<SatGridApplyResult>('sat_grid_apply', params);
    const r = quiet ? await run().catch((e) => ((this.actionError = toApiError(e)), null)) : await this.#run('Applying saturation', run);
    if (r) {
      this.applied = { name, outputs, swlHeight, key, fwl: this.fluid.fwl };
      this.volSw = name;
      if (!this.volPorosity) this.volPorosity = this.gridPorosity;
      if (!this.roles.SWATINIT || this.roles.SWATINIT === name) this.roles.SWATINIT = name;
      if (outputs.swl) this.roles.SWL = outputs.swl;
      await project.refreshSummary();
      this.rev++;
      void chain.ran(name, 'grid Sw was applied');
    }
    return r;
  }

  /** Run a property recipe (simready_derive), assign its role and refresh. */
  async derive(params: Record<string, unknown>, role?: SimRole) {
    const r = await this.#run('Creating ' + String(params.name), () => call<{ created: string }>('simready_derive', { ...params, contacts: this.contacts }));
    if (r) {
      if (role) this.roles[role] = r.created;
      await project.refreshSummary();
      this.rev++;
      void chain.ran(r.created, `${r.created} was derived`);
    }
    return r;
  }

  async loadGrid() {
    const r = await this.#run('Loading the grid', () => project.loadGrid());
    if (r) {
      await project.refreshSummary();
      await this.loadGridSide();
      this.rev++;
    }
  }
}

type AutoInput = 'gridPorosity' | 'gridPermeability' | 'gridRockType' | 'volPorosity' | 'volNtg';
function blankAuto(): Record<AutoInput, string | number | null> {
  return { gridPorosity: null, gridPermeability: null, gridRockType: null, volPorosity: null, volNtg: null };
}

/** `AppliedSw.key` of an Sw restored from the stored model chain (no draft key known yet). */
export const CHAIN_KEY = 'chain';

export function groupKey(g: { code: number; fluid: string }): string {
  return `${g.code}:${g.fluid}`;
}

export function applyKey(contacts: ContactsSpec, model: SaturationModelSpec | null, inputs: SatGridInputs): string {
  return JSON.stringify([contacts, model, inputs]);
}

function draftRegion(r: RegionSpec): DraftRegion {
  return {
    name: r.name,
    zones: [...(r.zones ?? [])],
    codes: [...(r.codes ?? [])],
    wells: [...(r.wells ?? [])],
    fwl: r.fwl ?? null,
    owc: r.owc ?? null,
    goc: r.goc ?? null,
    bo: r.bo ?? null,
    rs: r.rs ?? null,
  };
}

function regionSpec(r: DraftRegion): RegionSpec {
  const out: RegionSpec = { name: r.name };
  if (r.zones.length) out.zones = [...r.zones];
  if (r.codes.length) out.codes = [...r.codes];
  if (r.wells.length) out.wells = [...r.wells];
  for (const k of ['fwl', 'owc', 'goc', 'bo', 'rs'] as const) if (r[k] != null) out[k] = r[k] as number;
  return out;
}

/** Apply manual parameters to a fitted model. */
export function withOverrides(
  model: SaturationModelSpec | null | undefined,
  overrides: Record<string, { params: SatParams }>,
): SaturationModelSpec | null {
  if (!model) return null;
  if (!Object.keys(overrides).length) return model;
  return {
    ...model,
    groups: model.groups.map((g) => {
      const o = overrides[groupKey(g)];
      return o ? { ...g, params: { ...o.params }, constant: null } : g;
    }),
  };
}

export const sr = new SimStore();
