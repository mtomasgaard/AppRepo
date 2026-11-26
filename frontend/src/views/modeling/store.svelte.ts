/**
 * Modelling view state. Module-level so it survives navigating away and back (the user tunes a
 * job, opens the Map to look at the result, returns). Reset when another project or grid is
 * loaded.
 *
 * The chain: 1 Facies -> 2 Porosity -> 3 Permeability -> 4 N/G. Each step is ONE job: one curve
 * in one grid zone (`modeling.zone`), either modelled here or taken from an existing grid
 * property. A step's output (the property it produced or points at) feeds the next steps:
 * porosity / permeability "per facies of <step 1>", permeability "co-simulated with <step 2>",
 * N/G "from the facies of <step 1>".
 */
import type { Cutoff, Filter } from '$lib/api/types';
import type {
  ModelingDefaults,
  ModelingParams,
  ModelingProperties,
  ModelingRealizations,
  ModelingRun,
  VariogramParams,
} from '$lib/api/types.modeling';
import { project } from '$lib/state/project.svelte';

export type StepId = 'facies' | 'porosity' | 'permeability' | 'ntg';
export type Axis = 'i' | 'j' | 'k';
export type QcTab = 'distribution' | 'variograms' | 'profile' | 'conditioning' | 'realizations';
export type NtgRoute = 'facies' | 'cutoffs' | 'flag';

export const STEPS: { id: StepId; n: number; label: string; noun: string }[] = [
  { id: 'facies', n: 1, label: 'Facies', noun: 'facies' },
  { id: 'porosity', n: 2, label: 'Porosity', noun: 'porosity' },
  { id: 'permeability', n: 3, label: 'Permeability', noun: 'permeability' },
  { id: 'ntg', n: 4, label: 'N/G', noun: 'net-to-gross' },
];

/** Variogram fields that carry a data / default badge. */
export type SourcedField = 'majorRange' | 'minorRange' | 'verticalRange' | 'nugget';

export class StepState {
  /** first-time defaults (source, route) applied */
  initialised = false;
  /** model the property here, or take an existing grid property */
  source = $state<'model' | 'existing'>('model');
  existing = $state<string | null>(null);
  /** the log curve modelled (facies: a discrete curve; porosity / permeability / flag-N/G: continuous) */
  curve = $state<string | null>(null);
  /** porosity / permeability: model each facies of step 1 separately */
  perFacies = $state(true);
  /** permeability: collocated co-simulation with step 2 */
  cosim = $state(true);
  correlation = $state(0.7);
  /** permeability per facies: correlation per facies code (overrides the global one) */
  faciesCorrelation = $state<Record<string, number>>({});
  /** N/G route */
  ntgRoute = $state<NtgRoute>('facies');
  netCodes = $state<number[] | null>(null);
  /** the facies codes that were on offer when the net codes were last decided (null: a stored run decides) */
  netCodesSeen = $state<number[] | null>(null);
  netCutoffs = $state<Cutoff[]>([]);
  /** the editable job (zone and filter are added when it is sent) */
  params = $state<ModelingParams | null>(null);
  defaults = $state.raw<ModelingDefaults | null>(null);
  /** identity of the request the current defaults answer */
  defaultsKey = $state<string | null>(null);
  defaultsLoading = $state(false);
  /** the data filter the current proposal was computed with */
  defaultsFilter = $state<string | null>(null);
  defaultsError = $state.raw<unknown>(null);
  /** variogram fields the user changed since the defaults */
  edited = $state<Partial<Record<SourcedField, boolean>>>({});
  /** name of the property a run writes */
  outName = $state('');
  /** QC of the last run of this step, per zone */
  runs = $state.raw<Record<string, ModelingRun>>({});
  /** realisation set made from this step, per zone */
  sets = $state.raw<Record<string, ModelingRealizations>>({});
}

class ModelingStore {
  step = $state<StepId>('facies');
  /** grid zone modelled (one simbox); null for an un-zoned grid */
  zone = $state<string | null>(null);
  axis = $state<Axis>('k');
  /** slice index per axis (1-based grid index); null = middle of the box */
  index = $state<Record<Axis, number | null>>({ i: null, j: null, k: null });
  realization = $state(0);
  /** A/B comparison: parameters pinned as "A"; the canvas shows A beside the current (B) */
  pin = $state.raw<{ params: ModelingParams; step: StepId; label: string } | null>(null);
  qcTab = $state<QcTab>('distribution');
  qcOpen = $state(true);
  drawerOpen = $state(false);
  /** distribution QC: histogram or CDF */
  distMode = $state<'hist' | 'cdf'>('hist');
  /** canvas colours kriging std instead of the estimate */
  showKstd = $state(false);
  /** open parameter groups */
  open = $state<Record<string, boolean>>({ data: false, analysis: true, variogram: true, algorithm: false, facies: true });

  steps: Record<StepId, StepState> = {
    facies: new StepState(),
    porosity: new StepState(),
    permeability: new StepState(),
    ntg: new StepState(),
  };

  /** results listing (modeling_properties), refreshed after every mutation */
  properties = $state.raw<ModelingProperties | null>(null);
  /** bumps after anything that adds / removes / renames properties */
  revision = $state(0);
  /** grid identity the state belongs to */
  gridKey = $state<string | null>(null);

  reset() {
    this.step = 'facies';
    this.zone = null;
    this.axis = 'k';
    this.index = { i: null, j: null, k: null };
    this.realization = 0;
    this.pin = null;
    this.properties = null;
    for (const id of Object.keys(this.steps) as StepId[]) this.steps[id] = new StepState();
  }
}

export const modeling = new ModelingStore();
project.onLoad(() => {
  modeling.reset();
  modeling.gridKey = null;
});

// ------------------------------------------------------------------ helpers

/** The filter without the zone selection (the interval is chosen by grid layers). */
export function jobFilter(f: Filter): Filter {
  const { zones: _z, ...rest } = f as Filter & { zones?: string[] };
  return rest;
}

/** The filter without the data-quality limits (to show what they removed). */
export function withoutQualityCutoffs(f: Filter): Filter {
  const cuts = (f.cutoffs ?? []).filter((c) => c.curve !== 'INCL' && c.curve !== 'TVDUNC');
  const { cutoffs: _c, ...rest } = f;
  return cuts.length ? { ...rest, cutoffs: cuts } : rest;
}

export function hasQualityCutoffs(f: Filter): boolean {
  return (f.cutoffs ?? []).some((c) => c.curve === 'INCL' || c.curve === 'TVDUNC');
}

/** Deep copy of plain JSON (params are $state proxies). */
export function plain<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

/** Practical-range variogram model value (normal-score units, sill 1). */
export function gammaModel(type: VariogramParams['type'], nugget: number, range: number, h: number): number {
  if (h <= 0) return 0;
  const c = 1 - nugget;
  const r = Math.max(range, 1e-9);
  let g: number;
  if (type === 'spherical') g = h >= r ? 1 : 1.5 * (h / r) - 0.5 * (h / r) ** 3;
  else if (type === 'exponential') g = 1 - Math.exp((-3 * h) / r);
  else g = 1 - Math.exp((-3 * h * h) / (r * r));
  return nugget + c * g;
}

/** Short human text of the parameters that differ between two jobs (for the A/B pin). */
export function paramDiff(a: ModelingParams, b: ModelingParams): string[] {
  const out: string[] = [];
  const flat = (o: unknown, prefix = '', acc: Record<string, unknown> = {}) => {
    if (o && typeof o === 'object' && !Array.isArray(o)) {
      for (const [k, v] of Object.entries(o)) flat(v, prefix ? `${prefix}.${k}` : k, acc);
    } else acc[prefix] = o;
    return acc;
  };
  const fa = flat(plain(a));
  const fb = flat(plain(b));
  const keys = new Set([...Object.keys(fa), ...Object.keys(fb)]);
  const fd = [describeFilter(a.filter), describeFilter(b.filter)];
  if (fd[0] !== fd[1]) out.push(`data filter: ${fd[0]} → ${fd[1]}`);
  for (const k of keys) {
    if (k.startsWith('filter') || k === 'zone') continue;
    const va = JSON.stringify(fa[k] ?? null);
    const vb = JSON.stringify(fb[k] ?? null);
    if (va !== vb) out.push(`${paramLabel(k)}: ${fmtShort(fa[k])} → ${fmtShort(fb[k])}`);
  }
  return out;
}

/** A parameter path in the words of the parameter panel (UX-23): "Target distribution", not
 *  "transform.distribution.source". Unlisted paths: their last words, de-camel-cased. */
const PARAM_LABELS: Record<string, string> = {
  'transform.distribution.source': 'Target distribution',
  'transform.distribution.mean': 'Target mean',
  'transform.distribution.std': 'Target std',
  'transform.distribution.declusterCell': 'Declustering cell',
  'transform.outputRange.min': 'Output min',
  'transform.outputRange.max': 'Output max',
  'transform.truncate.min': 'Input truncation min',
  'transform.truncate.max': 'Input truncation max',
  'transform.log': 'Log10 transform',
  'transform.verticalTrend.mode': 'Vertical trend',
  'transform.verticalTrend.smooth': 'Vertical trend smoothing',
  'transform.lateralTrend.order': 'Lateral trend',
  'variogram.type': 'Variogram type',
  'variogram.majorRange': 'Major range',
  'variogram.minorRange': 'Minor range',
  'variogram.verticalRange': 'Vertical range',
  'variogram.azimuth': 'Azimuth',
  'variogram.nugget': 'Nugget',
  'secondary.property': 'Secondary property',
  'secondary.correlation': 'Correlation with the secondary',
  'perFacies.property': 'Per facies of',
  algorithm: 'Algorithm',
  seed: 'Seed',
  curve: 'Curve',
};
export function paramLabel(path: string): string {
  if (PARAM_LABELS[path]) return PARAM_LABELS[path];
  const parts = path.split('.').filter((p) => p !== 'transform' && p !== 'params');
  const words = parts.slice(-2).join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** "INCL ≤ 60, TVDUNC ≤ 5" - the parts of a filter that change what a model sees. */
export function describeFilter(f: Filter | undefined): string {
  if (!f) return 'none';
  const parts: string[] = [];
  for (const c of f.cutoffs ?? []) {
    if (c.min != null && c.max != null) parts.push(`${c.min} ≤ ${c.curve} ≤ ${c.max}`);
    else if (c.max != null) parts.push(`${c.curve} ≤ ${c.max}`);
    else if (c.min != null) parts.push(`${c.curve} ≥ ${c.min}`);
  }
  if (f.wells) parts.push(`${f.wells.length} wells`);
  if (f.applyExclusions === false) parts.push('exclusions off');
  return parts.length ? parts.join(', ') : 'none';
}

function fmtShort(v: unknown): string {
  if (v == null) return '–';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(+v.toPrecision(3));
  if (Array.isArray(v)) return `[${v.join(', ')}]`;
  return String(v);
}

/** A property name the engine accepts: letters, digits, underscore. */
export function cleanName(s: string): string {
  return s.trim().replace(/[^A-Za-z0-9_]+/g, '_').replace(/^_+|_+$/g, '');
}
