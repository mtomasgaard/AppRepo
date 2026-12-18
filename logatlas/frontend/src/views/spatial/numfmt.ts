/**
 * Number formatting for geostatistical quantities. Semivariances of fractional logs are small
 * (porosity variance ~0.005): `fmt.num` would print them in exponent form, which reads poorly
 * in a parameter field or a tooltip. These keep 3 significant digits in plain decimals.
 */
import { fmt } from '$lib/charts/fmt';

export function sig(v: number | null | undefined, digits = 3): string {
  if (v == null || !Number.isFinite(v)) return '–';
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 0.01 && a < 1e6) return fmt.num(v);
  if (a < 1e-6) return v.toExponential(2);
  return String(Number(v.toPrecision(digits)));
}
