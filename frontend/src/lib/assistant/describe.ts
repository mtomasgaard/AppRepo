/** Few words for the panel's activity rows (tool names and view actions). */
import type { UiAction } from '$lib/api/types.assistant';
import { viewById } from '$views/index';

export function actionText(a: UiAction): string {
  switch (a.kind) {
    case 'navigate':
      return viewById(a.view)?.label ?? a.view;
    case 'set_filter': {
      const p = a.patch;
      const bits: string[] = [];
      if (p.reset) bits.push('reset');
      if ('zones' in p) bits.push(p.zones?.length ? p.zones.join(', ') : 'all zones');
      if ('wells' in p) bits.push(p.wells?.length ? (p.wells.length > 2 ? `${p.wells.length} wells` : p.wells.join(', ')) : 'all wells');
      if (p.cutoffs) bits.push(p.cutoffs.length ? `${p.cutoffs.length} cutoff${p.cutoffs.length > 1 ? 's' : ''}` : 'no cutoffs');
      if ('maxInclination' in p) bits.push(p.maxInclination == null ? 'any inclination' : `incl ≤ ${p.maxInclination}°`);
      if ('maxTvdUncertainty' in p) bits.push(p.maxTvdUncertainty == null ? 'any TVD unc.' : `TVD unc ≤ ${p.maxTvdUncertainty} m`);
      if (p.weighting) bits.push(`${p.weighting} weight`);
      if (typeof p.applyExclusions === 'boolean') bits.push(p.applyExclusions ? 'exclusions on' : 'exclusions off');
      return 'filter ' + bits.join(' · ');
    }
    case 'set_marking':
      return a.marking ? 'marking' : 'marking cleared';
    case 'view_state':
      return `${viewById(a.view)?.label ?? a.view}: ${Object.entries(a.patch).map(([k, v]) => `${k} ${v}`).join(', ')}`;
    case 'dock':
      return 'plot dock' + (a.patch.open === false ? ' closed' : '');
    case 'highlight_well':
      return a.well ? `highlight ${a.well}` : 'highlight off';
  }
}

export function seconds(ms: number | null | undefined): string {
  if (ms == null) return '';
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function clock(t: number): string {
  const d = new Date(t * 1000);
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export const DECISION: Record<string, string> = {
  once: 'allowed once',
  session: 'allowed for this conversation',
  granted: 'allowed (this conversation)',
  deny: 'denied',
  timeout: 'no answer - denied',
  cancelled: 'cancelled',
};
