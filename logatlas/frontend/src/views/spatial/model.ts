/**
 * Variogram model maths, evaluated client-side so the model editor responds instantly.
 *
 * Same convention as the backend (types.spatial.ts header):
 *   - `sill` is the TOTAL sill (nugget + partial sill)
 *   - `range` is the PRACTICAL range: spherical reaches the sill at `range`; exponential
 *     (1 - exp(-3h/a)) and gaussian (1 - exp(-3h²/a²)) reach 95 % of the partial sill there
 *   - gamma(0) = 0; the nugget is the jump just after the origin
 */
import type { ModelType, VariogramModelSpec } from '$lib/api/types.spatial';

export const MODEL_TYPES: { value: ModelType; label: string }[] = [
  { value: 'spherical', label: 'Spherical' },
  { value: 'exponential', label: 'Exponential' },
  { value: 'gaussian', label: 'Gaussian' },
];

/** Normalised structure function f(h; a) in [0, 1]. */
export function structure(type: ModelType, h: number, a: number): number {
  if (h <= 0) return 0;
  if (!(a > 0)) return 1;
  const r = h / a;
  switch (type) {
    case 'spherical':
      return r >= 1 ? 1 : 1.5 * r - 0.5 * r * r * r;
    case 'exponential':
      return 1 - Math.exp(-3 * r);
    case 'gaussian':
      return 1 - Math.exp(-3 * r * r);
  }
}

/** gamma(h) of a model; 0 at h = 0, nugget + partial sill * f(h) beyond. */
export function gammaAt(m: VariogramModelSpec, h: number): number {
  if (h <= 0) return 0;
  return m.nugget + (m.sill - m.nugget) * structure(m.type, h, m.range);
}

/**
 * Model curve sampled for drawing: (0, 0), then the nugget jump, then `n` points to hMax.
 * The gaussian shoulder and the spherical kink are fine at n = 160.
 */
export function modelCurve(m: VariogramModelSpec, hMax: number, n = 160): [number, number][] {
  const pts: [number, number][] = [[0, 0]];
  const eps = hMax * 1e-6;
  pts.push([eps, gammaAt(m, eps)]);
  for (let i = 1; i <= n; i++) {
    const h = (hMax * i) / n;
    pts.push([h, gammaAt(m, h)]);
  }
  // keep the spherical kink exact
  if (m.type === 'spherical' && m.range > 0 && m.range < hMax) {
    pts.push([m.range, m.sill]);
    pts.sort((a, b) => a[0] - b[0]);
  }
  return pts;
}

/** "nice" rounding of a model parameter for display / slider snapping */
export function niceStep(max: number): number {
  if (!(max > 0)) return 1;
  const raw = max / 200;
  const p = 10 ** Math.floor(Math.log10(raw));
  const m = raw / p;
  return (m < 2 ? 1 : m < 5 ? 2 : 5) * p;
}

export function roundTo(v: number, step: number): number {
  if (!(step > 0)) return v;
  const digits = Math.max(0, -Math.floor(Math.log10(step)) + 1);
  return Number((Math.round(v / step) * step).toFixed(Math.min(digits, 12)));
}

/** Compass name for an azimuth (0..360, clockwise from north). 16 points. */
export function compass(az: number): string {
  const names = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
  const a = ((az % 360) + 360) % 360;
  return names[Math.round(a / 22.5) % 16];
}

/** Undirected axis name for an azimuth in [0,180): "N–S", "NE–SW", ... (8 points). */
export function axisName(az: number): string {
  const a = ((az % 180) + 180) % 180;
  const names = ['N–S', 'NNE–SSW', 'NE–SW', 'ENE–WSW', 'E–W', 'ESE–WNW', 'SE–NW', 'SSE–NNW'];
  return names[Math.round(a / 22.5) % 8];
}
