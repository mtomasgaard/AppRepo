/**
 * Wire types for the data-quality endpoints (logatlas/api/endpoints_quality.py).
 *
 * How horizontal / high-angle sections are handled: every well carries two derived
 * "geometry curves" that behave like logs (plot them, colour by them, cut off on them):
 *   INCL    inclination from vertical, degrees (0 = vertical, 90 = horizontal)
 *   TVDUNC  indicative 1-sigma vertical position uncertainty, metres, relative to a perfect
 *           reference (survey ellipses are usually quoted at 2 or 2.79 sigma); larger for wells
 *           whose path is only approximated from picks. Compare it with zone / layer thickness.
 * A geometry filter is therefore an ordinary cutoff in the global Filter, e.g.
 *   { curve: 'INCL', max: 60 }   or   { curve: 'TVDUNC', max: 3 }.
 * On top of that the user can exclude stretches of a well by hand (below) and choose how
 * samples are weighted in statistics (`Filter.weighting`).
 */
import type { Filter } from './types';

/** A stretch of a well the user has marked as not to be used. */
export interface Exclusion {
  well: string;
  mdMin: number;
  mdMax: number;
  /** free text shown wherever the exclusion is drawn or listed */
  reason: string;
  /** empty = every sample in the interval is dropped; otherwise only these curves are blanked */
  curves: string[];
}

/** `data_edits`, `set_exclusions`, `set_position_uncertainty` all return this. */
export interface DataEdits {
  exclusions: Exclusion[];
  positionUncertainty: {
    /**
     * 1-sigma inclination error, degrees (default 0.22): an indicative basic-MWD figure including
     * BHA sag - the root-sum-square of the ISCWSA MWD (OWSG A001Mc) sag 0.2, misalignment 0.1 and
     * accelerometer-bias ~0.02 deg terms that act on inclination at high angle
     */
    inclinationDeg: number;
    /** 1-sigma along-hole depth error as a fraction of depth (default 0.00056, the MWD depth scale factor) */
    depthFraction: number;
    /**
     * extra 1-sigma error of a well path that is only approximated (straight between pick
     * coordinates, or assumed vertical), as a fraction of the along-hole distance to the nearest
     * known point (default 0.1, calibrated on Volve F-12 survey vs picks). Not saved in the edits
     * file yet: reset to the default when the project is reopened.
     */
    approxFraction: number;
  };
  /** sidecar file holding the edits (`<project>/logatlas.edits.json`), null when nothing was saved */
  savedTo: string | null;
}

/** `set_exclusions` params: the complete new list (it replaces the old one). */
export interface SetExclusionsParams {
  exclusions: (Omit<Exclusion, 'reason' | 'curves'> & { reason?: string; curves?: string[] })[];
}

/** `set_position_uncertainty` params: recomputes TVDUNC for every well. */
export interface SetPositionUncertaintyParams {
  inclinationDeg?: number;
  depthFraction?: number;
  /** 0..1 */
  approxFraction?: number;
}

/** `filter_intervals` params. */
export interface FilterIntervalsParams {
  filter?: Filter;
  /** restrict the answer to these wells (default: all wells of the project) */
  wells?: string[];
  /** also require a valid value of this curve (honours curve-specific exclusions) */
  curve?: string;
}

/** `filter_intervals` result: draw `pass` solid and the rest of each well dimmed. */
export interface FilterIntervals {
  wells: {
    name: string;
    /** [mdStart, mdEnd] of each run of consecutive samples that pass the filter */
    pass: [number, number][];
    nPass: number;
    nTotal: number;
    /** manual exclusions on this well (empty when the filter says applyExclusions: false) */
    excluded: Exclusion[];
  }[];
  nPass: number;
  nTotal: number;
}

export type WellType = 'vertical' | 'deviated' | 'highAngle' | 'horizontal';

/** `well_geometry_summary` result (no params). */
export interface WellGeometrySummary {
  wells: {
    name: string;
    /** steepest class making up at least 50 m (or 10 %) of the path; 'unknown' without a path */
    type: WellType | 'unknown';
    /** along-hole metres per inclination class */
    metres: Partial<Record<WellType, number>>;
    maxInclination: number | null;
    /** TVDUNC at its largest (normally at TD), metres */
    maxTvdUncertainty: number | null;
  }[];
  counts: Record<WellType, number>;
  /** class boundaries in degrees from vertical: [minIncl, maxIncl) */
  classes: { type: WellType; minIncl: number; maxIncl: number }[];
}
