/**
 * Log-track model for the single-well plot: what a track holds, how a curve's value maps
 * to a horizontal position, and the automatic layout built from the project's curve families.
 *
 * A curve scale is stored as the values at the LEFT and RIGHT track edges (the way a log
 * header reads), so a reversed scale (neutron 0.45 -> -0.15, Sw 1 -> 0) is just left > right.
 */
import type { CurveInfo } from '$lib/api/types';

/**
 * Area fill of one curve:
 *  left / right   between the curve and the left / right track edge
 *  auto           by the curve's family, the composite-log convention: GR sand yellow to shale
 *                 grey-green by value, Vsh shale and sand, porosity split into water (φ·Sw) and
 *                 hydrocarbon, Sw hydrocarbon and water
 *  cutLow / cutHigh  between the curve and a cutoff value, where the curve is below / above it
 *                 (e.g. GR below the sand line)
 */
export type FillMode = 'auto' | 'none' | 'left' | 'right' | 'cutLow' | 'cutHigh';

export interface TrackCurve {
  curve: string;
  /** value at the left / right edge of the track */
  left: number;
  right: number;
  log: boolean;
  fill: FillMode;
  /** cutoff value for cutLow / cutHigh fills */
  cut: number | null;
}

export interface Track {
  id: string;
  /** curves: continuous curves on their own scales; discrete: one coded curve as coloured blocks */
  kind: 'curves' | 'discrete';
  curves: TrackCurve[];
  /** density-neutron overlay: shade where the density curve plots left of the neutron curve */
  crossover: boolean;
  /** relative width (1 = a normal curve track) */
  weight: number;
}

/** Fixed tracks drawn before the editable ones. */
export const DEPTH_W = 88;
export const ZONE_W = 92;
export const MIN_TRACK_W = 96;

let seq = 0;
export const trackId = () => `t${Date.now().toString(36)}${(seq++).toString(36)}`;

/** Families with a conventional fill of their own. */
export const AUTO_FILL = new Set(['gr', 'vsh', 'porosity', 'sw']);

/** Default scale of a curve, from the curve's display hints with petrophysical conventions. */
export function defaultCurve(info: CurveInfo): TrackCurve {
  const log = info.scale === 'log';
  let lo = info.displayMin ?? info.min ?? 0;
  let hi = info.displayMax ?? info.max ?? 1;
  if (log) {
    if (!(lo > 0)) lo = info.min && info.min > 0 ? info.min : 0.1;
    if (!(hi > lo)) hi = lo * 1000;
  } else if (!(hi > lo)) {
    hi = lo + 1;
  } else if (info.min != null && info.max != null && info.max > info.min && (info.max < lo || info.min > hi)) {
    // The display hint misses the data entirely (e.g. density in kg/m3 under a g/cm3 hint):
    // fall back to the data range so the curve is visible; the user can still edit it.
    lo = info.min;
    hi = info.max;
  }
  const tc: TrackCurve = { curve: info.name, left: lo, right: hi, log, fill: AUTO_FILL.has(info.family) ? 'auto' : 'none', cut: null };
  // Conventions: porosity and neutron increase to the left; Sw is shown 1 -> 0 so that the
  // area between the left edge and the curve is the hydrocarbon fraction (1 - Sw).
  if (info.family === 'porosity' || info.family === 'neutron' || info.family === 'sw') {
    tc.left = hi;
    tc.right = lo;
  }
  return tc;
}

/** Curve families shown automatically, in conventional track order. */
const AUTO_ORDER: { key: string; families: string[] }[] = [
  { key: 'gr', families: ['gr'] },
  { key: 'vsh', families: ['vsh'] },
  { key: 'porosity', families: ['porosity'] },
  { key: 'sw', families: ['sw'] },
  { key: 'perm', families: ['perm'] },
  { key: 'dn', families: ['density', 'neutron'] },
  { key: 'resistivity', families: ['resistivity'] },
];

/**
 * Automatic layout from the curves a project has. Curves of one family share a track (and
 * a scale); density + neutron share the overlay track; discrete curves (facies, net flags)
 * get a block track each. Sonic, caliper, PEF, elastic and other curves are left for the
 * user to add.
 */
export function autoLayout(curves: CurveInfo[]): Track[] {
  const tracks: Track[] = [];
  for (const g of AUTO_ORDER) {
    const members = curves.filter((c) => c.kind === 'continuous' && g.families.includes(c.family));
    if (!members.length) continue;
    if (g.key === 'dn') {
      const rho = members.find((c) => c.family === 'density');
      const nphi = members.find((c) => c.family === 'neutron');
      const tc = [rho, nphi].filter((c): c is CurveInfo => !!c).map(defaultCurve);
      tracks.push({ id: trackId(), kind: 'curves', curves: tc, crossover: !!(rho && nphi), weight: 1.15 });
      continue;
    }
    // One scale per track: further members borrow the first member's scale.
    const first = defaultCurve(members[0]);
    const tc = members.slice(0, 3).map((c, i) => (i === 0 ? first : { ...first, curve: c.name, fill: 'none' as FillMode }));
    tracks.push({ id: trackId(), kind: 'curves', curves: tc, crossover: false, weight: 1 });
  }
  for (const c of curves.filter((c) => c.kind === 'discrete')) {
    tracks.push({ id: trackId(), kind: 'discrete', curves: [defaultCurve(c)], crossover: false, weight: 0.75 });
  }
  return tracks;
}

/** A new track holding one curve (discrete curves get a block track). */
export function trackFor(info: CurveInfo): Track {
  return {
    id: trackId(),
    kind: info.kind === 'discrete' ? 'discrete' : 'curves',
    curves: [defaultCurve(info)],
    crossover: false,
    weight: info.kind === 'discrete' ? 0.75 : 1,
  };
}

/**
 * Value -> fraction of the track width (0 = left edge, 1 = right edge). NaN for missing
 * values and for non-positive values on a log scale (the line breaks there).
 */
export function valueToFrac(tc: TrackCurve): (v: number) => number {
  if (tc.log) {
    const a = Math.log10(Math.max(tc.left, 1e-12));
    const b = Math.log10(Math.max(tc.right, 1e-12));
    const d = b - a || 1;
    return (v) => (v > 0 ? (Math.log10(v) - a) / d : NaN);
  }
  const d = tc.right - tc.left || 1;
  return (v) => (v - tc.left) / d;
}

/** Grid positions (fractions of the width): decades (+ 2..9 minors) for log, 4 equal divisions for linear. */
export function gridFractions(tc: TrackCurve | undefined): { major: number[]; minor: number[] } {
  if (!tc) return { major: [0.25, 0.5, 0.75], minor: [] };
  if (!tc.log) return { major: [0.25, 0.5, 0.75], minor: [0.125, 0.375, 0.625, 0.875] };
  const f = valueToFrac(tc);
  const lo = Math.min(tc.left, tc.right);
  const hi = Math.max(tc.left, tc.right);
  const major: number[] = [];
  const minor: number[] = [];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) {
    const d = 10 ** e;
    if (d > lo && d < hi) major.push(f(d));
    for (let k = 2; k <= 9; k++) {
      const v = k * d;
      if (v > lo && v < hi) minor.push(f(v));
    }
  }
  return { major, minor };
}

export const FILL_LABEL: Record<FillMode, string> = {
  auto: 'By convention',
  none: 'No fill',
  left: 'To left edge',
  right: 'To right edge',
  cutLow: 'Below cutoff',
  cutHigh: 'Above cutoff',
};

/** Id of the slim geometry (inclination) track the viewer adds for non-vertical wells. */
export const GEOMETRY_ID = 'geometry';
