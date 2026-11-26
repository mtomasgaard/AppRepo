/**
 * Queries behind the kit's plots: the analysis itself, plus - while something is marked - the
 * same analysis for the marked subset (the filter with a "keep the marking" rule, same bins),
 * so a plot can draw the marked samples against the whole without the whole ever refetching.
 * Call during component initialisation (each owns effects).
 */
import type { Filter } from '$lib/api/types';
import type { HistogramContinuousResult, HistogramResult } from '$lib/api/types.stats';
import { createQuery, type Query } from '$lib/api/query.svelte';
import { PERF } from '$lib/perf';
import { marking } from '$lib/state/marking.svelte';

export interface HistogramSpec {
  curve: string;
  groupBy: string;
  weighted: boolean;
  /** log10 bins; omit for the curve's default (and always for discrete curves) */
  log?: boolean;
  filter: Filter;
}

export interface HistogramQueries {
  /** the histogram of everything in the filter */
  base: Query<HistogramResult>;
  /** the marked subset on the same bins; null when nothing is marked or it is not known yet */
  readonly marked: HistogramContinuousResult | null;
}

export function histogramQueries(spec: () => HistogramSpec | null | undefined | false): HistogramQueries {
  const base = createQuery<HistogramResult>(() => {
    const s = spec();
    if (!s || !s.curve) return null;
    return {
      method: 'histogram',
      params: { curve: s.curve, groupBy: s.groupBy, weighted: s.weighted, ...(s.log === undefined ? {} : { log: s.log }), filter: s.filter },
    };
  });
  const marked = createQuery<HistogramResult>(
    () => {
      const s = spec();
      const b = base.data;
      if (!s || !marking.value || !b || b.kind !== 'continuous' || b.curve !== s.curve || b.groupBy !== s.groupBy || b.edges.length < 2) return null;
      return {
        method: 'histogram',
        params: {
          curve: s.curve,
          groupBy: s.groupBy,
          weighted: s.weighted,
          log: b.log,
          bins: b.edges.length - 1,
          range: [b.edges[0], b.edges[b.edges.length - 1]],
          filter: marking.keepFilter(s.filter),
        },
      };
    },
    { debounceMs: PERF.markingDebounceMs },
  );
  return {
    base,
    get marked() {
      const m = marked.data;
      return marking.active && m?.kind === 'continuous' ? m : null;
    },
  };
}
