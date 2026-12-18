/**
 * Colours of the view, all through the kit (colors.ts): facies codes follow the facies LOG's
 * code order (the same colour as in the log viewer and Grid QC), populations are drawn in inks.
 */
import type { GridCode } from '$lib/api/types.grid';
import { chartTheme, codeColor, codeColorAt } from '$lib/charts/colors';
import { project } from '$lib/state/project.svelte';

/** Colour of a facies code: by the linked log curve's codes when known, else by position in `codes`. */
export function faciesColor(curve: string | null | undefined, codes: GridCode[], code: number): string {
  if (curve && project.curve(curve)?.codes.some((c) => c.code === code)) return codeColor(curve, code);
  return codeColorAt(codes.findIndex((c) => c.code === code));
}

/** Populations of the distribution QC: same slots and names as Grid QC (logs, blocked, model). */
export type Pop = 'logs' | 'blocked' | 'result';
export const POPS: Pop[] = ['logs', 'blocked', 'result'];
export const POP_LABEL: Record<Pop, string> = { logs: 'Logs', blocked: 'Blocked', result: 'Model' };
/** Inks, not hues (as in Grid QC): wells light and dashed, blocked mid gray, model full ink (UX-03). */
export function popColor(p: Pop): string {
  const t = chartTheme();
  return p === 'logs' ? t.ink3 : p === 'blocked' ? t.ink2 : t.ink;
}
export function popDash(p: Pop): string {
  return p === 'logs' ? '5 3' : '';
}
