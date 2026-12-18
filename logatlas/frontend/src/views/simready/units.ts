/** Number formatting for the Simulation model view: volumes with a unit switch, saturations, depths. */
import { fmt } from '$lib/charts/fmt';
import type { SatFunctionId, SatParams } from '$lib/api/types.saturation';
import type { VolumeQuantity } from '$lib/api/types.simready';
import type { VolumeUnit } from './store.svelte';

const STB = 6.289810770432105;
const SCF = 35.314666721488585;

/** Display scale of a volume quantity: unit label and factor from the wire unit. */
export function volUnit(q: VolumeQuantity, unit: VolumeUnit): { label: string; factor: number } {
  const gas = q === 'giip' || q === 'giipFree' || q === 'giipSolution';
  if (unit === 'field') {
    if (gas) return { label: 'Bscf', factor: SCF / 1e9 };
    if (q === 'stoiip' || q === 'condensate') return { label: 'MMstb', factor: STB / 1e6 };
    return { label: 'MMrb', factor: STB / 1e6 };
  }
  if (gas) return { label: 'GSm³', factor: 1e-9 };
  if (q === 'stoiip' || q === 'condensate') return { label: 'MSm³', factor: 1e-6 };
  if (q === 'pv' || q === 'hcpv' || q === 'hcpvOil' || q === 'hcpvGas') return { label: 'Mrm³', factor: 1e-6 };
  return { label: 'Mm³', factor: 1e-6 };
}

export function volText(v: number | null | undefined, q: VolumeQuantity, unit: VolumeUnit): string {
  if (v == null || !Number.isFinite(v)) return fmt.num(null);
  const u = volUnit(q, unit);
  return `${fmt.num(v * u.factor)} ${u.label}`;
}

/** Saturation in saturation units (fraction), 3 decimals. */
export function su(v: number | null | undefined, digits = 3): string {
  return v == null || !Number.isFinite(v) ? fmt.num(null) : v.toFixed(digits);
}

/** Signed saturation difference. */
export function sdiff(v: number | null | undefined, digits = 3): string {
  if (v == null || !Number.isFinite(v)) return fmt.num(null);
  return (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(digits);
}

/** m TVDSS depth */
export function tvd(v: number | null | undefined, digits = 1): string {
  return v == null || !Number.isFinite(v) ? fmt.num(null) : `${v.toFixed(digits)} m`;
}

/** A parameter value with ~4 significant digits. */
export function pnum(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return fmt.num(null);
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 1e4 || a < 1e-3) return v.toExponential(3).replace('e', 'e');
  return Number(v.toPrecision(4)).toString();
}

/** The function with its parameters as an equation (text). */
export function equation(fn: SatFunctionId, p: SatParams | null, jMetric = 3.1415): string {
  if (!p) return '';
  const sw = (core: string) =>
    p.swirr ? `Sw = ${pnum(p.swirr)} + ${pnum(1 - p.swirr)} · min(1, ${core})` : `Sw = min(1, ${core})`;
  switch (fn) {
    case 'leverett_j':
      return `${sw(`${pnum(p.a)} · J^${pnum(p.b)}`)};  J = ${pnum(jMetric)} · Pc[bar] · √(k/φ) / σcosθ`;
    case 'brooks_corey':
      return sw(`${pnum(p.a)} · Pc[bar]^${pnum(p.b)}`);
    case 'sw_height':
      return sw(`${pnum(p.a)} · h[m]^${pnum(p.b)}`);
    case 'cuddy':
      return `Sw = min(1, ${pnum(p.a)} · h[m]^${pnum(p.b)} / φ)`;
    case 'skelt_harrison':
      return `Sw = 1 − ${pnum(p.A)} · exp(−(${pnum(p.B)} / (h + ${pnum(p.D)}))^${pnum(p.C)})`;
    case 'thomeer':
      return `Sw = 1 − ${pnum(1 - (p.swirr ?? 0))} · exp(−${pnum(p.g)} / log10(Pc / ${pnum(p.pd)}))  (Pc > ${pnum(p.pd)} bar)`;
  }
  return '';
}

export const FUNCTION_SHORT: Record<SatFunctionId, string> = {
  leverett_j: 'Leverett J',
  brooks_corey: 'Brooks-Corey',
  sw_height: 'Sw-height power law',
  cuddy: 'Cuddy FOIL',
  skelt_harrison: 'Skelt-Harrison',
  thomeer: 'Thomeer',
};

export const PREDICTOR_LABEL: Record<'J' | 'PC' | 'H', string> = {
  J: 'Leverett J (dimensionless)',
  PC: 'Capillary pressure (bar)',
  H: 'Height above FWL (m)',
};
