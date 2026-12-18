/**
 * Wire types for markings (logatlas/marking.py, logatlas/api/endpoints_marking.py).
 * The concept and the interaction rules are in docs/linked-views.md.
 *
 * A marking is a transient selection of log samples, expressed as a QUERY (not a list of
 * rows) so the engine can evaluate it for any well, at any resolution, under any filter:
 *
 *   marked = filter AND [NOT] AND over groups ( (include_1 OR include_2 ...) AND NOT (exclude_1 OR ...) )
 *
 * One group per place a brush was made. A marking without groups marks nothing.
 */
import type { Filter } from './types';

/** Columns every sample has besides its curves; usable wherever a clause names a curve. */
export type PositionColumn = 'MD' | 'TVDSS' | 'X' | 'Y';

/** One predicate on samples. False where its value is missing. */
export type MarkClause =
  /** closed interval on a curve or position column (histogram / raincloud brush) */
  | { kind: 'range'; curve: string; min?: number | null; max?: number | null }
  /**
   * inside a polygon in a two-variable space (crossplot lasso or box; a map lasso is x: 'X', y: 'Y').
   * `points` are in data units; the edges are straight in the plot's own space, i.e. after log10
   * on an axis flagged log (values <= 0 are outside on a log axis). At least 3 points, at most 2000.
   */
  | { kind: 'polygon'; x: string; y: string; logX?: boolean; logY?: boolean; points: [number, number][] }
  | { kind: 'wells'; wells: string[] }
  | { kind: 'zones'; zones: string[] }
  /** codes of a discrete curve */
  | { kind: 'codes'; curve: string; codes: number[] }
  /** closed measured-depth intervals of single wells (log viewer depth selection) */
  | { kind: 'intervals'; intervals: { well: string; mdMin: number; mdMax: number }[] };

/** Every brush made in one place: union of `include` (everything when empty) minus union of `exclude`. */
export interface MarkGroup {
  /** identifies the place, e.g. 'range:PHIT', 'xy:PHIT|KLOGH', 'wells', 'map', 'depth' */
  key: string;
  include: MarkClause[];
  exclude: MarkClause[];
}

export interface Marking {
  groups: MarkGroup[];
  /** flip the selection inside the filter (samples without a value then belong to it) */
  invert?: boolean;
}

/**
 * A marking made part of the filter (`Filter.selections`): 'keep' keeps only the samples it
 * selects, 'exclude' drops them. Adding `{mode: 'keep', marking}` to the filter of ANY analysis
 * endpoint gives that analysis for the marked subset.
 */
export interface SelectionRule {
  mode: 'keep' | 'exclude';
  marking: Marking;
  /** what the rule says, for the filter bar (ignored by the engine) */
  label?: string;
}

/** `marking_intervals` params. */
export interface MarkingIntervalsParams {
  marking?: Marking;
  filter?: Filter;
  /** restrict the answer to these wells (default: every well of the project) */
  wells?: string[];
  /** metres; merge runs separated by less than this (default 0 = exact). Counts stay exact */
  resolution?: number;
}

export interface MarkedWell {
  name: string;
  /**
   * measured-depth runs of marked samples: shape [nRuns, 2], flat [start0, end0, start1, ...].
   * A run ends halfway to the neighbouring sample, so a sample's own MD is always strictly
   * inside its run and never inside another (safe to test float32 depths against it).
   */
  runs: Float64Array;
  nRuns: number;
  /** samples that pass the filter and are marked */
  nMarked: number;
  /** samples that pass the filter */
  nPass: number;
  /** samples of the well */
  nTotal: number;
  /** along-hole length of the marked / passing samples, m */
  mdMarked: number;
  mdPass: number;
}

/** `marking_intervals` result; totals are over the listed wells. */
export interface MarkingIntervals {
  wells: MarkedWell[];
  nMarked: number;
  nPass: number;
  nTotal: number;
  mdMarked: number;
  mdPass: number;
  nRuns: number;
  /** wells with at least one marked sample */
  nWells: number;
  resolution: number;
}
