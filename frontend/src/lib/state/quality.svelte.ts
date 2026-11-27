/**
 * Data-quality state: what the user has decided not to use, and well-path geometry.
 *
 *   import { quality } from '$lib/state/quality.svelte';
 *   quality.exclusions            // manual exclude-intervals (reactive)
 *   quality.wellType('A-4')       // 'vertical' | 'deviated' | 'highAngle' | 'horizontal' | 'unknown'
 *   await quality.addExclusion({ well, mdMin, mdMax, reason, curves })
 *   await quality.removeExclusion(index)
 *
 * Edits live in the backend (saved beside the project). Every change bumps
 * `quality.revision`, which the global filter carries, so all analysis queries refetch.
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type { DataEdits, Exclusion, WellGeometrySummary, WellType } from '$lib/api/types.quality';
import { project } from './project.svelte';

export const WELL_TYPES: { type: WellType; label: string; hint: string }[] = [
  { type: 'vertical', label: 'Vertical', hint: 'below 15° from vertical' },
  { type: 'deviated', label: 'Deviated', hint: '15–60°' },
  { type: 'highAngle', label: 'High-angle', hint: '60–80°' },
  { type: 'horizontal', label: 'Horizontal', hint: '80° and above' },
];

class QualityState {
  edits = $state.raw<DataEdits | null>(null);
  geometry = $state.raw<WellGeometrySummary | null>(null);
  /** bumps whenever an edit changes what analyses see */
  revision = $state(0);
  saving = $state(false);
  error = $state.raw<ApiCallError | null>(null);

  #types = $derived(new Map((this.geometry?.wells ?? []).map((w) => [w.name, w.type])));

  get exclusions(): Exclusion[] {
    return this.edits?.exclusions ?? [];
  }
  get available(): boolean {
    return project.has('data_edits');
  }
  wellType(name: string): WellType | 'unknown' {
    return this.#types.get(name) ?? 'unknown';
  }
  /** number of wells of each type in the project */
  get typeCounts(): Record<WellType, number> | null {
    return this.geometry?.counts ?? null;
  }

  /** (Re)load edits and geometry for the open project. */
  async load() {
    this.edits = null;
    this.geometry = null;
    this.error = null;
    if (!this.available) return;
    try {
      const [edits, geometry] = await Promise.all([
        call<DataEdits>('data_edits'),
        call<WellGeometrySummary>('well_geometry_summary'),
      ]);
      this.edits = edits;
      this.geometry = geometry;
    } catch (e) {
      this.error = toApiError(e);
    }
  }

  /**
   * Re-read edits and geometry after something outside this store changed them (the assistant,
   * after the user approved it); every analysis refetches, as after an edit made here.
   */
  async refresh() {
    if (!this.available) return;
    try {
      const [edits, geometry] = await Promise.all([
        call<DataEdits>('data_edits'),
        call<WellGeometrySummary>('well_geometry_summary'),
      ]);
      this.edits = edits;
      this.geometry = geometry;
      this.revision++;
    } catch (e) {
      this.error = toApiError(e);
    }
  }

  async #apply(fn: () => Promise<DataEdits>): Promise<boolean> {
    this.saving = true;
    this.error = null;
    try {
      this.edits = await fn();
      this.revision++;
      return true;
    } catch (e) {
      this.error = toApiError(e);
      return false;
    } finally {
      this.saving = false;
    }
  }

  setExclusions(exclusions: Exclusion[]) {
    return this.#apply(() => call<DataEdits>('set_exclusions', { exclusions }));
  }
  addExclusion(ex: Omit<Exclusion, 'reason' | 'curves'> & { reason?: string; curves?: string[] }) {
    const next = [...this.exclusions, { reason: '', curves: [], ...ex }];
    return this.setExclusions(next);
  }
  removeExclusion(index: number) {
    return this.setExclusions(this.exclusions.filter((_, i) => i !== index));
  }
  async setPositionUncertainty(settings: { inclinationDeg?: number; depthFraction?: number }) {
    const ok = await this.#apply(() => call<DataEdits>('set_position_uncertainty', settings));
    if (ok && this.available) {
      // TVDUNC changed for every well: refresh the per-well maxima shown in the filter
      try {
        this.geometry = await call<WellGeometrySummary>('well_geometry_summary');
      } catch (e) {
        this.error = toApiError(e);
      }
    }
    return ok;
  }
}

export const quality = new QualityState();
project.onLoad(() => void quality.load());
