/**
 * The queries every step and the summary strip share: the saturation-height fit (always live),
 * the score of the working model when parameters were typed in, and the volumes.
 * Created once by SimreadyView and handed to the steps.
 */
import { untrack } from 'svelte';
import { createQuery, type Query } from '$lib/api/query.svelte';
import type { SatFitResult, SaturationModelSpec } from '$lib/api/types.saturation';
import type { SimreadyVolumetrics, SimreadyVolumetricsParams } from '$lib/api/types.simready';
import { filter } from '$lib/state/filter.svelte';
import { project } from '$lib/state/project.svelte';
import { applyKey, sr, withOverrides } from './store.svelte';

export interface SimQueries {
  fit: Query<SatFitResult>;
  score: Query<SatFitResult>;
  vol: Query<SimreadyVolumetrics>;
  /** fitted model with the manual parameters applied */
  readonly model: SaturationModelSpec | null;
  /** what the QC plots show: the score of the working model when overridden, else the fit */
  readonly qc: SatFitResult | undefined;
  readonly qcQuery: Query<SatFitResult>;
  readonly volParams: SimreadyVolumetricsParams | null;
}

export const MAX_POINTS = 6000;

/** Must run during component initialisation. */
export function createSimQueries(): SimQueries {
  const fit = createQuery<SatFitResult>(() =>
    sr.setup
      ? { method: 'sat_fit', params: { ...sr.fitSpec, filter: filter.value, contacts: sr.contacts, maxPoints: MAX_POINTS } }
      : null,
  );
  const model = $derived(withOverrides(fit.data?.model, sr.overrides));
  const overridden = $derived(Object.keys(sr.overrides).length > 0);
  const score = createQuery<SatFitResult>(() =>
    sr.setup && overridden && model
      ? { method: 'sat_fit', params: { model, filter: filter.value, contacts: sr.contacts, maxPoints: MAX_POINTS } }
      : null,
  );
  const volParams = $derived.by<SimreadyVolumetricsParams | null>(() => {
    const grid = project.summary?.grid;
    if (!grid || !sr.volPorosity || !grid.properties.some((p) => p.name === sr.volPorosity)) return null;
    const p: SimreadyVolumetricsParams = {
      porosity: sr.volPorosity,
      contactRule: sr.contactRule,
      contacts: sr.contacts,
      groupBy: [sr.volGroupBy],
    };
    if (sr.volNtg != null) p.ntg = sr.volNtg;
    if (sr.volSw && grid.properties.some((q) => q.name === sr.volSw)) p.sw = sr.volSw;
    const set = sr.realSet ? sr.modeling?.sets.find((s) => s.name === sr.realSet) : null;
    // Live loop: while the applied Sw property lags behind the working contacts / function (a contact is being
    // dragged), compute the volumes straight from the model instead of waiting for sat_grid_apply.
    const a = sr.applied;
    if (!set && model && a && p.sw === a.name && applyKey(sr.contacts, model, sr.gridInputs) !== a.key) {
      delete p.sw;
      p.swModel = { ...sr.gridInputs, model };
    }
    if (set) {
      const role = realisationRole(set.name);
      p.realisations = set.realizations.map((name, i) => ({ label: `#${i + 1}`, [role]: name }));
    }
    return p;
  });
  const vol = createQuery<SimreadyVolumetrics>(() => (volParams ? { method: 'simready_volumetrics', params: volParams } : null));

  refetchOnRev(vol);

  return {
    fit,
    score,
    vol,
    get model() {
      return model;
    },
    get qc() {
      return overridden ? (score.data ?? fit.data) : fit.data;
    },
    get qcQuery() {
      return overridden ? score : fit;
    },
    get volParams() {
      return volParams;
    },
  };
}

/** Which volumetrics input a realisation set replaces, from the curve its members model. */
export function realisationRole(setName: string): 'porosity' | 'ntg' | 'sw' {
  const members = sr.modeling?.properties.filter((p) => p.set === setName) ?? [];
  const m = members.find((p) => p.curve || p.derivedFrom);
  if (m?.derivedFrom) return 'ntg';
  const family = m?.curve ? project.curve(m.curve)?.family : undefined;
  if (family === 'netflag' || /ntg|net/i.test(m?.curve ?? setName)) return 'ntg';
  if (family === 'sw') return 'sw';
  return 'porosity';
}

/** Re-send a query after any state-changing call of this view (its params may be unchanged). */
export function refetchOnRev(q: Query<unknown>) {
  let seen = sr.rev;
  $effect(() => {
    const r = sr.rev;
    if (r === seen) return;
    seen = r;
    untrack(() => q.refetch());
  });
}
