/** One-line descriptions of the current set-up, shared by the summary strip and the stepper. */
import { project } from '$lib/state/project.svelte';
import type { SimreadyCheck } from '$lib/api/types.simready';
import { chain } from '$lib/workflow/chain.svelte';
import { applyKey, CHAIN_KEY, sr } from './store.svelte';
import type { SimQueries } from './queries.svelte';
import { FUNCTION_SHORT, volUnit } from './units';
import { fmt } from '$lib/charts/fmt';

export const lastCheck = $state<{ value: SimreadyCheck | null }>({ value: null });

export function rockTypingText(): string {
  switch (sr.rockBy) {
    case 'all':
      return 'one function';
    case 'zone':
      return 'per zone';
    case 'curve':
      return `per ${sr.rockCurve ?? 'class'}`;
    case 'permClass':
      return 'per permeability class';
  }
}

export function contactsText(): string {
  const f = sr.fluid;
  const parts: string[] = [];
  if (f.goc != null) parts.push(`GOC ${fmt.int(f.goc)}`);
  if (f.owc != null) parts.push(`OWC ${fmt.int(f.owc)}`);
  parts.push(f.fwl != null ? `FWL ${fmt.int(f.fwl)} m TVDSS` : 'no FWL');
  return parts.join(' · ');
}

export function functionText(): string {
  const manual = Object.values(sr.overrides).some((o) => o.origin === 'manual');
  return `${FUNCTION_SHORT[sr.fn]} ${rockTypingText()}${manual ? ' (edited)' : ''}`;
}

export type SwState = 'none' | 'current' | 'outdated' | 'updating';

export function gridSwState(q: SimQueries): SwState {
  const a = sr.applied;
  if (!a || !project.summary?.grid?.properties.some((p) => p.name === a.name)) return 'none';
  if (sr.busy === 'Applying saturation') return 'updating';
  // the model chain: an input (porosity, permeability, saved contacts ...) changed since it was made
  const node = chain.producing(a.name);
  if (node && (chain.running === node.id || chain.queue.includes(node.id))) return 'updating';
  if (node && node.state !== 'current') return 'outdated';
  const m = q.model;
  if (!m || a.key === CHAIN_KEY) return 'current';
  return applyKey(sr.contacts, m, sr.gridInputs) === a.key ? 'current' : sr.autoApply ? 'updating' : 'outdated';
}

/** STOIIP or GIIP (whichever matters), formatted. */
export function inPlaceText(q: SimQueries): { label: string; value: string } | null {
  const v = q.vol.data;
  if (!v || !v.properties.sw) return null;
  const t = v.totals;
  const gas = t.giipFree > 0 && t.stoiip <= 0;
  const quantity = gas ? 'giipFree' : 'stoiip';
  const u = volUnit(quantity, sr.unit);
  return { label: gas ? 'free GIIP' : 'STOIIP', value: `${fmt.num(t[quantity] * u.factor)} ${u.label}` };
}
