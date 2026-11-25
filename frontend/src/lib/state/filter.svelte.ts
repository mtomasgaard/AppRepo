/**
 * The GLOBAL FILTER shared by every analysis view (edited in the top filter bar).
 *
 *   import { filter } from '$lib/state/filter.svelte';
 *   createQuery(() => ({ method: 'zone_stats', params: { filter: filter.value } }));
 *
 * `filter.value` is the API-ready `Filter` object (types.ts): keys are omitted when
 * they mean "everything", incomplete cutoff rows are dropped. Views that need extra
 * keys spread it: `{ ...filter.value, tvdssRange: [2500, 3000] }`.
 *
 * Reset on every project load: all wells, zones = project's `focusZones` (or all
 * samples when there are none), no cutoffs.
 */
import type { Cutoff, Filter } from '$lib/api/types';
import { project } from './project.svelte';

class FilterState {
  /** selected wells; null = all wells */
  wells = $state<string[] | null>(null);
  /** selected zones; null = all samples (zoned or not) */
  zones = $state<string[] | null>(null);
  /** cutoff rows as edited (may be incomplete; `value` keeps only valid ones) */
  cutoffs = $state<Cutoff[]>([]);

  /** the Filter to send to the API */
  value = $derived.by<Filter>(() => {
    const f: Filter = {};
    if (this.wells) f.wells = [...this.wells];
    if (this.zones) f.zones = [...this.zones];
    const cuts = this.cutoffs
      .filter((c) => c.curve && (isNum(c.min) || isNum(c.max)))
      .map((c) => {
        const out: Cutoff = { curve: c.curve };
        if (isNum(c.min)) out.min = c.min;
        if (isNum(c.max)) out.max = c.max;
        return out;
      });
    if (cuts.length) f.cutoffs = cuts;
    return f;
  });

  /** wells currently in scope (names, project order) */
  activeWells = $derived.by<string[]>(() => {
    const all = (project.summary?.wells ?? []).map((w) => w.name);
    if (!this.wells) return all;
    const keep = new Set(this.wells);
    return all.filter((w) => keep.has(w));
  });

  /** zones currently in scope (names, stratigraphic order) */
  activeZones = $derived.by<string[]>(() => {
    const all = (project.summary?.zones ?? []).map((z) => z.name);
    if (!this.zones) return all;
    const keep = new Set(this.zones);
    return all.filter((z) => keep.has(z));
  });

  /** default zone selection for the open project */
  defaultZones(): string[] | null {
    const focus = project.summary?.focusZones ?? [];
    return focus.length ? [...focus] : null;
  }

  /** Back to the project defaults. */
  reset() {
    this.wells = null;
    this.zones = this.defaultZones();
    this.cutoffs = [];
  }
}

function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

export const filter = new FilterState();
project.onLoad(() => filter.reset());
