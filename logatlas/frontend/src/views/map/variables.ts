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
  { value: 'md_thickness', label: 'Along-hole length (MD)', curve: false, net: false },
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
  /** where the value is posted (map coordinates): the zone midpoint in the well; the crossing
   *  for thickness; the top / base crossing for top / base depth */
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

/** Why a well has no zone thickness (from `thicknessStatus`), with the entry-exit offset. */
export function thicknessReason(r: ZoneTableRow): string {
  const off = Number.isFinite(r.offset) ? `, entry and exit ${fmt.num(r.offset)} m apart` : '';
  switch (r.thicknessStatus) {
    case 'ok':
      return '';
    case 'open_top':
      return 'partial penetration (no top)';
    case 'open_base':
      return 'partial penetration (no base)';
    case 'partial':
      return `lateral: enters and leaves through the same boundary${off}`;
    case 'high_angle':
      if (!Number.isFinite(r.apparentIncl)) return 'no location: crossing angle unknown';
      return `high-angle crossing (${fmt.num(r.apparentIncl)}° apparent inclination${off})`;
    case 'multiple_crossings':
      return 'several crossings of the zone (repeated section): no single thickness';
  }
  return 'no valid crossing';
}

/**
 * Value of `variable` for one (well, zone) row, following zone_values' rules. `rules`: the filter
 * rules that can remove samples, in a few words ("incl. ≤ 60°, PHIT ≥ 0.1"), named when they left
 * a well without samples (UX-16); null when none is active.
 */
export function rowValue(r: ZoneTableRow, variable: ZoneVariable, curve: string, rules: string | null): WellValue {
  const base = { well: r.well, x: r.x, y: r.y, complete: r.complete, row: r };
  const fin = (v: number | null | undefined) => (v != null && Number.isFinite(v) ? v : null);
  if (variableDef(variable).curve) {
    const cs = r.curves[curve];
    const n = cs?.n ?? 0;
    const value = fin(variable === 'mean_net' ? cs?.meanNet : cs?.[variable as 'mean' | 'std' | 'min' | 'max']);
    let reason: string | null = null;
    if (value == null) {
      if (!n) reason = rules ? `${rules} removes every ${curve} sample here` : `no ${curve} samples in the zone`;
      else if (variable === 'mean_net') reason = 'no net samples in the zone';
      else reason = 'no value';
    } else if (!r.complete) {
      reason = thicknessReason(r) + '; value of the logged part';
    }
    return { ...base, value, n, reason };
  }
  // geometric values are posted where they were measured: the valid crossing (thickness) or the
  // boundary crossing (top / base depth), not the zone midpoint
  if (variable === 'top_depth' || variable === 'base_depth') {
    const top = variable === 'top_depth';
    const value = fin(top ? r.topTvdss : r.baseTvdss);
    const x = fin(top ? r.topX : r.baseX);
    const y = fin(top ? r.topY : r.baseY);
    if (value == null || x == null || y == null)
      return { ...base, value: null, n: 1, reason: `the well does not cross the zone ${top ? 'top' : 'base'}` };
    return { ...base, x, y, value, n: 1, reason: null };
  }
  if (variable === 'thickness' || variable === 'net_thickness') {
    const value = fin(variable === 'thickness' ? r.tvdThickness : r.netTvdThickness);
    const x = fin(r.thicknessX);
    const y = fin(r.thicknessY);
    if (!r.complete || x == null || y == null) return { ...base, value: null, n: 1, reason: thicknessReason(r) };
    return { ...base, x, y, value, n: 1, reason: value == null ? 'no evaluated samples in the zone' : null };
  }
  if (!r.complete) return { ...base, value: null, n: 1, reason: thicknessReason(r) };
  const value = fin(variable === 'ntg' ? r.ntg : r.mdThickness);
  return { ...base, value, n: 1, reason: value == null ? 'no evaluated samples in the zone' : null };
}
