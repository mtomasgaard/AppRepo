/**
 * Data-quality helpers for the log viewer: which shown samples the analyses use (from the
 * backend's `filter_intervals`), and turning an inclination limit into explicit exclusions.
 */
import { call } from '$lib/api/client';
import type { FilterIntervals } from '$lib/api/types.quality';
import { filter } from '$lib/state/filter.svelte';
import { quality } from '$lib/state/quality.svelte';

/** Derived well-path curves every well carries (inclination, deg; 1-sigma vertical uncertainty, m). */
export const GEOMETRY_CURVES = ['INCL', 'TVDUNC'];

/** MD tolerance when matching shown rows (float32) to the passing runs (float64). */
const TOL = 0.01;

/**
 * Per row of `md` (ascending): 1 when the sample lies in one of the passing MD runs.
 * Runs are bounded by actual samples and decimated rows are actual samples, so this is
 * exact at every zoom level.
 */
export function mdPassMask(md: Float32Array, runs: [number, number][]): Uint8Array {
  const out = new Uint8Array(md.length);
  let k = 0;
  for (let i = 0; i < md.length; i++) {
    const d = md[i];
    while (k < runs.length && runs[k][1] < d - TOL) k++;
    if (k < runs.length && d >= runs[k][0] - TOL && d <= runs[k][1] + TOL) out[i] = 1;
  }
  return out;
}

/**
 * Is any rule active that removes samples from the analyses (a cutoff, an inclination /
 * uncertainty limit, a well-type selection or applied exclusions)? Zones are not counted:
 * the default zone selection is always set.
 */
export function filterIsActive(): boolean {
  return (
    (filter.value.cutoffs?.length ?? 0) > 0 ||
    !!filter.wellTypes ||
    (filter.applyExclusions && quality.exclusions.length > 0)
  );
}

/**
 * MD intervals of a well steeper than `maxIncl` degrees: the complement of the runs passing
 * an INCL cutoff, within the well's sampled MD range. Pieces shorter than `minLength` are
 * dropped (single noisy stations).
 */
export async function steepIntervals(well: string, maxIncl: number, mdMin: number, mdMax: number, minLength = 1): Promise<[number, number][]> {
  const r = await call<FilterIntervals>('filter_intervals', {
    filter: { wells: [well], cutoffs: [{ curve: 'INCL', max: maxIncl }], applyExclusions: false },
    wells: [well],
  });
  const runs = (r.wells.find((w) => w.name === well)?.pass ?? []).slice().sort((a, b) => a[0] - b[0]);
  const out: [number, number][] = [];
  let cur = mdMin;
  for (const [a, b] of runs) {
    if (a > cur) out.push([cur, a]);
    cur = Math.max(cur, b);
  }
  if (mdMax > cur) out.push([cur, mdMax]);
  return out.filter(([a, b]) => b - a >= minLength);
}
