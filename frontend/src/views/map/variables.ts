/**
 * The zone-value vocabulary of the backend (logatlas.analysis.zones.zone_values) and how
 * each per-well value is read from a `zone_table` row, with the reason when a well that
 * penetrates the zone has no value. The rules mirror zone_values exactly, so the markers
 * show the same values the interpolation uses.
 */
import type { CurveInfo } from '$lib/api/types';
import type { ZoneTableRow } from '$lib/api/types.stats';
import type { ZoneVariable } from '$lib/api/types.spatial';
import { fmt } from '$lib/charts/fmt';

export interface VariableDef {
  value: ZoneVariable;
  label: string;
  /** needs a curve */
  curve: boolean;
  /** needs a net definition (cutoffs) */
  net: boolean;
}

export const VARIABLES: VariableDef[] = [
  { value: 'mean', label: 'Mean', curve: true, net: false },
  { value: 'mean_net', label: 'Net mean', curve: true, net: true },
  { value: 'std', label: 'Standard deviation', curve: true, net: false },
  { value: 'min', label: 'Minimum', curve: true, net: false },
  { value: 'max', label: 'Maximum', curve: true, net: false },
  { value: 'thickness', label: 'Thickness (TVD)', curve: false, net: false },
  { value: 'md_thickness', label: 'Thickness (MD)', curve: false, net: false },
  { value: 'net_thickness', label: 'Net thickness (TVD)', curve: false, net: true },
  { value: 'ntg', label: 'Net-to-gross', curve: false, net: true },
  { value: 'top_depth', label: 'Top depth (TVDSS)', curve: false, net: false },
  { value: 'base_depth', label: 'Base depth (TVDSS)', curve: false, net: false },
];

export function variableDef(v: ZoneVariable): VariableDef {
  return VARIABLES.find((d) => d.value === v) ?? VARIABLES[0];
}

/** Unit of the mapped value. */
export function variableUnit(v: ZoneVariable, curve?: CurveInfo): string {
  if (variableDef(v).curve) return curve?.unit ?? '';
  if (v === 'ntg') return 'fraction';
  return 'm';
}

/** "Mean PHIT", "Thickness (TVD)" ... */
export function variableTitle(v: ZoneVariable, curve?: string): string {
  const d = variableDef(v);
  return d.curve && curve ? `${d.label} ${curve}` : d.label;
}

/** Format a value of the mapped variable for tooltips and tables. */
export function formatValue(v: number | null | undefined, variable: ZoneVariable, curve?: CurveInfo): string {
  if (v == null || !Number.isFinite(v)) return fmt.num(null);
  if (variable === 'ntg') return fmt.pct(v);
  if (variableDef(variable).curve) return fmt.value(v, curve);
  if (variable === 'top_depth' || variable === 'base_depth') return fmt.depth(v);
  return `${fmt.num(v)} m`;
}

export interface WellValue {
  well: string;
  /** zone midpoint in the well (map coordinates) */
  x: number;
  y: number;
  value: number | null;
  /** samples behind a curve statistic; 1 for geometric values */
  n: number;
  complete: boolean;
  /** why there is no value (or a caveat when there is one) */
  reason: string | null;
  row: ZoneTableRow;
}

function partialReason(r: ZoneTableRow): string {
  if (r.openTop && r.openBase) return 'partial penetration: data start and end inside the zone';
  if (r.openTop) return 'partial penetration: data start inside the zone (no top)';
  return 'partial penetration: data end inside the zone (no base)';
}

/** Value of `variable` for one (well, zone) row, following zone_values' rules. */
export function rowValue(r: ZoneTableRow, variable: ZoneVariable, curve: string, cutoffsInFilter: boolean): WellValue {
  const base = { well: r.well, x: r.x, y: r.y, complete: r.complete, row: r };
  const fin = (v: number | null | undefined) => (v != null && Number.isFinite(v) ? v : null);
  if (variableDef(variable).curve) {
    const cs = r.curves[curve];
    const n = cs?.n ?? 0;
    const value = fin(variable === 'mean_net' ? cs?.meanNet : cs?.[variable as 'mean' | 'std' | 'min' | 'max']);
    let reason: string | null = null;
    if (value == null) {
      if (!n) reason = `no ${curve} samples in the zone${cutoffsInFilter ? ' passing the cutoffs' : ''}`;
      else if (variable === 'mean_net') reason = 'no net samples in the zone';
      else reason = 'no value';
    } else if (!r.complete) {
      reason = partialReason(r) + ' (value from the logged part)';
    }
    return { ...base, value, n, reason };
  }
  const raw = {
    thickness: r.tvdThickness,
    md_thickness: r.mdThickness,
    net_thickness: r.netTvdThickness,
    ntg: r.ntg,
    top_depth: r.topTvdss,
    base_depth: r.baseTvdss,
  }[variable as 'thickness'];
  const needs =
    variable === 'top_depth' ? !r.openTop : variable === 'base_depth' ? !r.openBase : r.complete;
  if (!needs) return { ...base, value: null, n: 1, reason: partialReason(r) };
  const value = fin(raw);
  return { ...base, value, n: 1, reason: value == null ? 'no evaluated samples in the zone' : null };
}
