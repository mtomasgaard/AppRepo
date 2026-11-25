/**
 * Colours of the view, all through the kit (colors.ts): facies codes follow the facies LOG's
 * code order (the same colour as in the log viewer and Grid QC), populations own fixed slots.
 */
import type { GridCode } from '$lib/api/types.grid';
import { categorical, codeColor } from '$lib/charts/colors';
import { project } from '$lib/state/project.svelte';

/** Colour of a facies code: by the linked log curve's codes when known, else by position in `codes`. */
export function faciesColor(curve: string | null | undefined, codes: GridCode[], code: number): string {
  if (curve && project.curve(curve)?.codes.some((c) => c.code === code)) return codeColor(curve, code);
  return categorical(codes.findIndex((c) => c.code === code));
}

/** Populations of the distribution QC: same slots and names as Grid QC (logs, blocked, model). */
export type Pop = 'logs' | 'blocked' | 'result';
export const POPS: Pop[] = ['logs', 'blocked', 'result'];
export const POP_LABEL: Record<Pop, string> = { logs: 'Logs', blocked: 'Blocked', result: 'Model' };
export function popColor(p: Pop): string {
  return categorical(POPS.indexOf(p));
}
