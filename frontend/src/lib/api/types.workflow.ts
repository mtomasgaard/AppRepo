/**
 * Wire types of the model-chain endpoints (logatlas/api/endpoints_workflow.py, logic in
 * logatlas/workflow/). Every computed grid property of the chain keeps the recipe it was made
 * with (the exact parameters of the endpoint that made it) and what it depends on, so an
 * upstream change can be pushed through to the volumes.
 *
 * Steps are recorded automatically by modeling_run, modeling_realizations, modeling_net_to_gross,
 * sat_grid_apply and simready_derive; the volumes step is defined by workflow_set_volumes.
 */
import type { Filter } from './types';
import type { SimreadyVolumetrics, SimreadyVolumetricsParams } from './types.simready';

/** Chain order; within the dependency order ties are broken by stage. */
export type WorkflowStage = 'facies' | 'porosity' | 'permeability' | 'ntg' | 'property' | 'sw' | 'derived' | 'volumes';

/**
 * 'current': recipe, inputs and outputs unchanged since it ran and everything upstream current;
 * 'stale': something changed (see reasons) - its numbers are those of the last run, NOT current;
 * 'failed': the last re-run raised (reasons[0] is the message); 'never': a recipe that has not run.
 */
export type WorkflowState = 'current' | 'stale' | 'failed' | 'never';

/** Headline numbers of a property step after a run. */
export interface PropertyHeadline {
  kind: 'continuous' | 'discrete';
  /** the property summarised: the step's output, or `<set>_mean` / `<set>_mode` for a realisation set */
  property: string;
  /** defined active cells */
  n: number;
  /** continuous: mean over defined cells (cell-count based, not volume weighted) */
  mean?: number;
  /** continuous: mean per grid zone that holds defined cells */
  zones?: { zone: string; mean: number; n: number }[];
  /** discrete: fraction of defined cells per code */
  fractions?: { code: number; name: string; fraction: number }[];
  /** realisation set: stored members, and the number simulated for the summaries */
  nRealisations?: number | null;
  nSimulated?: number | null;
}

/** Headline numbers of the volumes step (units: m3 rock, rm3 pore, Sm3 surface; see SimreadyVolumetrics). */
export interface VolumesHeadline {
  kind: 'volumes';
  grv: number; nrv: number; pv: number; hcpv: number; hcpvOil: number; hcpvGas: number;
  stoiip: number; giipFree: number; giip: number; nCells: number;
  properties: SimreadyVolumetrics['properties'];
  swKind: SimreadyVolumetrics['swKind'];
  /** with a realisation set: the spread over its stored members */
  realisations?: {
    set: string;
    /** number of cases (stored members) */
    n: number;
    /** what each case replaces: 'porosity' | 'ntg' | 'sw', plus 'permeability' and 'sw' when Sw was recomputed */
    varied: string[];
    statistics: Partial<Record<'pv' | 'hcpv' | 'stoiip' | 'giipFree' | 'giip',
      { n: number; mean: number; std: number; p10: number; p50: number; p90: number }>>;
  };
}

export type WorkflowHeadline = PropertyHeadline | VolumesHeadline;

export interface WorkflowCall {
  /** interval label for modelling steps (zone name or 'K1-20'); '' otherwise */
  key: string;
  /** endpoint the recipe is for ('volumes' = workflow_set_volumes) */
  method: string;
  /** the exact parameters of that endpoint: the recipe. Modelling: {params: ModelingParams, name, realization | n, keep} */
  params: Record<string, unknown>;
  ranAt: string | null;
  ms: number | null;
  /** message of the last failed re-run */
  error: string | null;
}

export interface WorkflowNode {
  /** step id = its main output property (or the set name; 'volumes') */
  id: string;
  stage: WorkflowStage;
  stageLabel: string;
  method: string;
  label: string;
  /** intervals of a modelling step, in K order */
  intervals: string[];
  /** grid properties it writes */
  outputs: string[];
  /** realisation set name (modeling_realizations) */
  set: string | null;
  /** outputs not in the grid (after reopening a project: rebuild) */
  missing: string[];
  state: WorkflowState;
  /** why it is not current, in the user's words; [] when current */
  reasons: string[];
  /** ids of the steps it reads from / that read from it */
  upstream: string[];
  downstream: string[];
  calls: WorkflowCall[];
  /** after the last successful run (of the step, or of one of its intervals) */
  headline: WorkflowHeadline | null;
  /** the run before that one */
  previous: WorkflowHeadline | null;
  /** engine notes and warnings of the last run, verbatim, plus how the recipe refers to the set-up */
  notes: string[];
  /** ISO time the last run finished, and how long it took (ms, all intervals of a re-run) */
  updated: string | null;
  ms: number | null;
  /** Sw and volumes steps: the properties the step reads, per role; [] for other steps */
  reads: WorkflowRead[];
}

/** One input property of a Sw (sat_grid_apply) or volumes step. */
export interface WorkflowRead {
  role: 'porosity' | 'permeability' | 'rockType' | 'ntg' | 'sw';
  /** the property read; null for N/G as a constant or none (= 1) */
  property: string | null;
  /** N/G given as a number; null otherwise */
  constant: number | null;
  /** id of the chain step that made `property`; null = imported or made outside the chain */
  producer: string | null;
  /** the chain's own property for this role when the step reads another one (null: it reads the chain's, or the chain has none) */
  alternative: string | null;
}

export interface WorkflowStatus {
  /** in dependency order */
  nodes: WorkflowNode[];
  counts: Record<WorkflowState, number>;
  /** the "Update downstream" setting, kept with the recipes */
  autoUpdate: boolean;
  /** the sidecar file the recipes are kept in (logatlas.workflow.json), null before the first save */
  savedTo: string | null;
  /** 'saved' when the recipes were read from the sidecar (a reopened project) */
  origin: 'saved' | 'empty';
  gridLoaded: boolean;
  /** whether the data filter was compared (a `filter` was passed) */
  filterChecked: boolean;
}

export interface WorkflowStatusParams {
  /** the global data filter; modelling steps made with another one are stale. Omit: not checked. */
  filter?: Filter;
}

export interface WorkflowUpdateParams {
  filter?: Filter;
  /** only steps downstream of this one (inclusive) */
  from?: string;
  /** only steps upstream of this one (inclusive) */
  to?: string;
  /** only these steps */
  ids?: string[];
  /** the whole chain (after reopening a project) */
  rebuild?: boolean;
}

export interface WorkflowRan {
  id: string;
  stage: WorkflowStage;
  ok: boolean;
  ms: number;
  error: string | null;
  before: WorkflowHeadline | null;
  after: WorkflowHeadline | null;
}

export interface WorkflowUpdate extends WorkflowStatus {
  /** re-run steps in order */
  ran: WorkflowRan[];
  /** out-of-date steps not re-run, e.g. "waits for X, which is not up to date" */
  skipped: { id: string; reason: string }[];
  /** steps not re-run because they were current or outside the selection */
  untouched: string[];
  totalMs: number;
}

/** simready_volumetrics parameters (no swModel) plus the chain's realisation options. */
export type WorkflowVolumesParams = Omit<SimreadyVolumetricsParams, 'swModel' | 'realisations'> & {
  /** a modelling realisation set whose stored members replace the property they model */
  realisationSet?: string | null;
  /** porosity set: recompute Sw per member from the saturation-height model (default true) */
  swFromModel?: boolean;
};

/** workflow_set_volumes result. `changed` false (volumes null) when the recipe was already the step's and current. */
export interface WorkflowSetVolumes {
  changed: boolean;
  volumes: WorkflowVolumes | null;
}

/** The volumes the chain computes: a SimreadyVolumetrics whose `realisations` is the chain's spread. */
export type WorkflowVolumes = Omit<SimreadyVolumetrics, 'realisations'> & {
  realisations: {
    set: string;
    cases: { label: string; member: string; properties: Record<string, string | number | null>; totals: SimreadyVolumetrics['totals'] }[];
    statistics: NonNullable<SimreadyVolumetrics['realisations']>['statistics'];
    varied: string[];
    permeabilitySet: string | null;
    swFromModel: boolean;
  } | null;
};

/** workflow_whatif params: the edited endpoint parameters of call `key` of step `id`. */
export interface WorkflowWhatIfParams {
  id: string;
  /** the call's key: the interval of a modelling step, '' otherwise */
  key?: string;
  /** e.g. {params: ModelingParams, name, realization} for a modelling step */
  params: Record<string, unknown>;
  filter?: Filter;
}

/** What the edited parameters would do downstream, computed on temporary properties; nothing is stored. */
export interface WorkflowWhatIf {
  id: string;
  key: string;
  /** per step re-run on temporary copies: its stored headline (and state) and the what-if one */
  nodes: { id: string; stage: WorkflowStage; stored: WorkflowHeadline | null; storedState: WorkflowState; whatIf: PropertyHeadline | null }[];
  /** the model's volumes both ways (null when the chain has no volumes step) */
  volumes: { stored: VolumesHeadline | null; storedState: WorkflowState; whatIf: VolumesHeadline | null } | null;
  /** steps run, in order */
  ran: string[];
  /** e.g. realisation sets left out */
  notes: string[];
  ms: number;
}
