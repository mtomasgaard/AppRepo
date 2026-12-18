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
 * Data-quality controls (see quality.svelte.ts) are part of the same filter, so they
 * reach every analysis without the views doing anything:
 *   wellTypes          keep only wells of these path types (vertical / deviated / ...)
 *   maxInclination     drop samples steeper than this (degrees from vertical)
 *   maxTvdUncertainty  drop samples whose vertical position is less certain than this (m)
 *   weighting          'md' | 'tvd' | 'equal' - how samples are weighted in statistics
 *   applyExclusions    honour the manual exclude-intervals
 * The two limits travel as ordinary cutoffs on the derived INCL / TVDUNC curves.
 *
 * `selections` are markings the user made part of the filter ("Keep only" / "Exclude" in the
 * marking bar, see marking.svelte.ts): rules that keep or drop the samples a marking selects.
 *
 * Reset on every project load: all wells, zones = project's `focusZones` (or all
 * samples when there are none), no cutoffs, default data-quality settings.
 */
import type { Cutoff, Filter } from '$lib/api/types';
import type { WellType } from '$lib/api/types.quality';
import type { SelectionRule } from '$lib/api/types.marking';
import { project } from './project.svelte';
import { quality } from './quality.svelte';

class FilterState {
  /** selected wells; null = all wells */
  wells = $state<string[] | null>(null);
  /** selected zones; null = all samples (zoned or not) */
  zones = $state<string[] | null>(null);
  /** cutoff rows as edited (may be incomplete; `value` keeps only valid ones) */
  cutoffs = $state<Cutoff[]>([]);

  /** well path types to keep; null = all types */
  wellTypes = $state<WellType[] | null>(null);
  /** drop samples steeper than this, degrees from vertical; null = no limit */
  maxInclination = $state<number | null>(null);
  /** drop samples whose 1-sigma vertical position uncertainty exceeds this, m; null = no limit */
  maxTvdUncertainty = $state<number | null>(null);
  /** statistical weight of a sample */
  weighting = $state<'md' | 'tvd' | 'equal'>('md');
  /** honour the manual exclude-intervals */
  applyExclusions = $state(true);
  /** markings made part of the filter: keep only / drop the samples they select */
  selections = $state.raw<SelectionRule[]>([]);

  /** wells currently in scope (names, project order): the well selection narrowed by path type */
  activeWells = $derived.by<string[]>(() => {
    let names = (project.summary?.wells ?? []).map((w) => w.name);
    if (this.wells) {
      const keep = new Set(this.wells);
      names = names.filter((w) => keep.has(w));
    }
    if (this.wellTypes && quality.geometry) {
      const types = new Set<string>(this.wellTypes);
      names = names.filter((w) => types.has(quality.wellType(w)));
    }
    return names;
  });

  /** the Filter to send to the API */
  value = $derived.by<Filter>(() => {
    const f: Filter & { rev?: number } = {};
    if (this.wells || (this.wellTypes && quality.geometry)) f.wells = [...this.activeWells];
    if (this.zones) f.zones = [...this.zones];
    const cuts = this.cutoffs
      .filter((c) => c.curve && (isNum(c.min) || isNum(c.max)))
      .map((c) => {
        const out: Cutoff = { curve: c.curve };
        if (isNum(c.min)) out.min = c.min;
        if (isNum(c.max)) out.max = c.max;
        return out;
      });
    if (isNum(this.maxInclination)) cuts.push({ curve: 'INCL', max: this.maxInclination });
    if (isNum(this.maxTvdUncertainty)) cuts.push({ curve: 'TVDUNC', max: this.maxTvdUncertainty });
    if (cuts.length) f.cutoffs = cuts;
    if (this.weighting !== 'md') f.weighting = this.weighting;
    if (!this.applyExclusions) f.applyExclusions = false;
    if (this.selections.length) f.selections = this.selections.map(({ mode, marking }) => ({ mode, marking }));
    // not a filter rule: it only makes every query refetch after a data-quality edit
    if (quality.revision > 0) f.rev = quality.revision;
    return f;
  });

  /** number of data-quality rules in force (for the filter bar badge) */
  qualityRuleCount = $derived(
    (this.wellTypes ? 1 : 0) +
      (isNum(this.maxInclination) ? 1 : 0) +
      (isNum(this.maxTvdUncertainty) ? 1 : 0) +
      (this.weighting !== 'md' ? 1 : 0) +
      (this.applyExclusions ? quality.exclusions.length : 0),
  );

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
    this.wellTypes = null;
    this.maxInclination = null;
    this.maxTvdUncertainty = null;
    this.weighting = 'md';
    this.applyExclusions = true;
    this.selections = [];
  }
}

function isNum(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

export const filter = new FilterState();
project.onLoad(() => filter.reset());
