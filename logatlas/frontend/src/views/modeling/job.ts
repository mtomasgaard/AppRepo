/**
 * From view state to engine requests: which curve a step models, what it produced, and the
 * complete `ModelingParams` sent to modeling_data / _preview / _run / _realizations.
 */
import type { Filter } from '$lib/api/types';
import type { GridCode } from '$lib/api/types.grid';
import type { ModelingDefaultsParams, ModelingDescription, ModelingParams } from '$lib/api/types.modeling';
import { jobFilter, modeling, plain, type StepId, type StepState } from './store.svelte';

export type Curve = ModelingDescription['curves'][number];
export type Prop = ModelingDescription['properties'][number];

/** Curves a step can model, best candidate first. */
export function candidateCurves(desc: ModelingDescription, step: StepId): Curve[] {
  const c = desc.curves;
  switch (step) {
    case 'facies':
      return c.filter((x) => x.kind === 'discrete');
    case 'porosity':
      return rank(c.filter((x) => x.kind === 'continuous'), (x) => (x.family === 'porosity' ? (/^PHIE/i.test(x.name) ? 0 : 1) : 2));
    case 'permeability':
      return rank(c.filter((x) => x.kind === 'continuous'), (x) => (x.family === 'perm' ? 0 : x.log ? 1 : 2));
    case 'ntg':
      return rank(c.filter((x) => x.kind === 'continuous' || x.family === 'netflag'), (x) => (x.family === 'netflag' ? 0 : 1));
  }
}

function rank<T>(xs: T[], score: (x: T) => number): T[] {
  return xs.map((x, i) => ({ x, s: score(x) * 1000 + i })).sort((a, b) => a.s - b.s).map((d) => d.x);
}

/** Whether a curve belongs to the family a step expects (for the "unusual curve" hint). */
export function expectedFamily(step: StepId): string | null {
  return step === 'porosity' ? 'porosity' : step === 'permeability' ? 'perm' : step === 'ntg' ? 'netflag' : null;
}

/** Existing grid properties a step may use instead of modelling. */
export function candidateProperties(desc: ModelingDescription, step: StepId): Prop[] {
  return step === 'facies'
    ? desc.properties.filter((p) => p.kind === 'discrete')
    : desc.properties.filter((p) => p.kind === 'continuous' && p.role !== 'krigingStd');
}

export function defaultOutName(step: StepId, curve: string | null): string {
  if (step === 'ntg') return 'NTG_model';
  return `${curve ?? step.toUpperCase()}_model`;
}

/** The property a step stands for: the existing one chosen, or the one its runs wrote. */
export function stepOutput(id: StepId, desc: ModelingDescription | undefined): string | null {
  const s = modeling.steps[id];
  if (!desc) return null;
  const names = new Set(desc.properties.map((p) => p.name));
  if (s.source === 'existing') return s.existing && names.has(s.existing) ? s.existing : null;
  return s.outName && names.has(s.outName) ? s.outName : null;
}

/** Codes of a discrete property (facies), from the describe listing. */
export function propertyCodes(desc: ModelingDescription | undefined, name: string | null): GridCode[] {
  if (!desc || !name) return [];
  return desc.properties.find((p) => p.name === name)?.codes ?? [];
}

/** The facies property porosity / permeability are conditioned to, when per facies is on. */
export function faciesFor(id: StepId, desc: ModelingDescription | undefined): string | null {
  if (id !== 'porosity' && id !== 'permeability') return null;
  return modeling.steps[id].perFacies ? stepOutput('facies', desc) : null;
}

/** The facies LOG behind step 1 (for scale-up bias), if step 1 modelled one. */
export function faciesLog(desc: ModelingDescription | undefined): string | null {
  const f = modeling.steps.facies;
  if (f.source === 'model') return f.curve;
  const p = desc?.properties.find((x) => x.name === f.existing);
  return p?.curve ?? null;
}

/** Does this step model something here (as opposed to using an existing property / the N/G-from-facies shortcut)? */
export function modelsHere(id: StepId): boolean {
  const s = modeling.steps[id];
  if (s.source !== 'model') return false;
  if (id === 'ntg' && s.ntgRoute === 'facies') return false;
  return true;
}

/** The modeling_defaults request of a step (null when the step does not model anything here). */
export function defaultsRequest(id: StepId, desc: ModelingDescription | undefined, filter: Filter): ModelingDefaultsParams | null {
  const s = modeling.steps[id];
  if (!desc || !modelsHere(id)) return null;
  const req: ModelingDefaultsParams = { zone: modeling.zone, filter: jobFilter(filter) };
  if (id === 'ntg' && s.ntgRoute === 'cutoffs') {
    const cuts = s.netCutoffs.filter((c) => c.curve && (isNum(c.min) || isNum(c.max)));
    if (!cuts.length) return null;
    req.netCutoffs = cuts;
  } else {
    if (!s.curve) return null;
    req.curve = s.curve;
    if (id === 'ntg') req.kind = 'continuous';
    if (id === 'facies') req.kind = 'facies';
  }
  const fac = faciesFor(id, desc);
  if (fac) {
    req.perFacies = { property: fac };
    const log = faciesLog(desc);
    if (log) req.scaleUp = { biasCurve: log };
  }
  return req;
}

/** Identity of a defaults request, without the filter (a filter edit keeps the user's parameters). */
export function defaultsKey(req: ModelingDefaultsParams | null): string | null {
  if (!req) return null;
  const { filter: _f, ...rest } = req;
  return JSON.stringify(rest);
}

/** The complete job for the engine, or null when the step has nothing to model yet. */
export function buildJob(id: StepId, desc: ModelingDescription | undefined, filter: Filter, s: StepState = modeling.steps[id]): ModelingParams | null {
  if (!desc || !s.params || !modelsHere(id)) return null;
  const p = plain(s.params);
  p.zone = modeling.zone;
  p.filter = jobFilter(filter);
  delete p.kRange;
  const fac = faciesFor(id, desc);
  if (id === 'porosity' || id === 'permeability') {
    if (fac) {
      const overrides: Record<string, { secondary?: { property: string; correlation: number } }> = {};
      const sec = id === 'permeability' ? cosimProperty(desc) : null;
      if (sec) {
        for (const [code, r] of Object.entries(s.faciesCorrelation)) overrides[code] = { secondary: { property: sec, correlation: r } };
      }
      p.perFacies = Object.keys(overrides).length ? { property: fac, overrides } : { property: fac };
    } else p.perFacies = null;
  }
  if (id === 'permeability') {
    const sec = cosimProperty(desc);
    p.secondary = sec ? { property: sec, correlation: s.correlation } : null;
  }
  return p;
}

/** The porosity property permeability is co-simulated with (null when off / unavailable). */
export function cosimProperty(desc: ModelingDescription | undefined): string | null {
  const s = modeling.steps.permeability;
  if (!s.cosim) return null;
  return stepOutput('porosity', desc);
}

/** A sensible default for "net" facies codes: sand-like names. */
export function guessNetCodes(codes: GridCode[]): number[] {
  const net = codes.filter((c) => /channel|sand|crevasse|shoreface|bar|net|reservoir/i.test(c.name) && !/lower\s*shoreface|offshore/i.test(c.name));
  return net.map((c) => c.code);
}

export function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}
