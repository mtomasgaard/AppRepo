/**
 * Grid QC shared pieces: the three populations, view-local state that survives navigation,
 * grid load / unload actions and small numeric helpers.
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type { Filter, ProjectSummary } from '$lib/api/types';
import type { GridLoadParams, GridSummary } from '$lib/api/types.grid';
import { chartTheme, diverging, withAlpha } from '$lib/charts/colors';
import { fmt } from '$lib/charts/fmt';
import { project } from '$lib/state/project.svelte';

// ------------------------------------------------------------ populations
export type Pop = 'logs' | 'blocked' | 'grid';
export const POPS: Pop[] = ['logs', 'blocked', 'grid'];
export const POP_LABEL: Record<Pop, string> = { logs: 'Logs', blocked: 'Blocked wells', grid: 'Grid' };
export const POP_SHORT: Record<Pop, string> = { logs: 'Logs', blocked: 'Blocked', grid: 'Grid' };
export const POP_NOTE: Record<Pop, string> = {
  logs: 'raw log samples, weighted by along-hole length',
  blocked: 'logs upscaled to the cells the wells penetrate, one count per cell',
  grid: 'every active cell of the selected zones, one count per cell',
};
/**
 * The three populations are one quantity at three stages, not three identities: they are drawn
 * in inks - logs light and dashed, blocked mid gray, grid in full ink - so the hues stay free for
 * the zones and facies on the same screen (one colour, one meaning; UX-03).
 */
export function popColor(p: Pop): string {
  const t = chartTheme();
  return p === 'logs' ? t.ink3 : p === 'blocked' ? t.ink2 : t.ink;
}
/** stroke dash of a population's lines ('' = solid) */
export function popDash(p: Pop): string {
  return p === 'logs' ? '5 3' : '';
}

// ------------------------------------------------------------ view state
class QcState {
  /** selected grid property and the log curve it is compared with */
  property = $state<string | null>(null);
  curve = $state<string | null>(null);
  /** populations drawn in the distribution chart */
  show = $state<Record<Pop, boolean>>({ logs: true, blocked: true, grid: true });
  /** distribution chart: histogram or cumulative */
  mode = $state<'hist' | 'cdf'>('hist');
  /** layer preview: one K layer or the zone's thickness-weighted mean */
  layerMode = $state<'layer' | 'zone'>('layer');
  layerK = $state<number | null>(null);
  /** grid name the selections above belong to */
  gridKey = $state<string | null>(null);
}
export const qc = new QcState();

// ------------------------------------------------------------ load / unload
class LoadState {
  busy = $state<null | 'load' | 'unload'>(null);
  /** what is being loaded, for the progress panel */
  label = $state('');
  startedAt = $state(0);
  error = $state.raw<ApiCallError | null>(null);
}
export const loader = new LoadState();

/**
 * Re-read the project summary after the grid changed. Loading a grid mutates backend state
 * shared by every view (map / 3D layers), so the summary all views read must follow.
 * The kit has no public refresh, so the summary is replaced in place (no filter reset).
 */
export async function refreshSummary() {
  project.summary = await call<ProjectSummary>('project_summary');
}

export async function loadGrid(params: GridLoadParams, label: string) {
  loader.busy = 'load';
  loader.label = label;
  loader.startedAt = performance.now();
  loader.error = null;
  try {
    if (!params.geometry && !params.properties && !params.zones && !params.name) {
      // the project's declared grid: the project's own loader (it may already be reading it)
      if (!(await project.loadGrid())) loader.error = project.gridError;
    } else {
      await call<GridSummary>('grid_load', params);
      await refreshSummary();
    }
  } catch (e) {
    loader.error = toApiError(e, 'grid_load');
  } finally {
    loader.busy = null;
  }
}

export async function unloadGrid() {
  loader.busy = 'unload';
  loader.error = null;
  try {
    await call('grid_unload');
    await refreshSummary();
  } catch (e) {
    loader.error = toApiError(e, 'grid_unload');
  } finally {
    loader.busy = null;
  }
}

/** If another view (or the backend) changed the grid without the summary knowing, catch up. */
export async function syncGridSummary() {
  if (!project.info?.capabilities.grid || !project.has('grid_summary')) return;
  try {
    const g = await call<GridSummary | null>('grid_summary');
    const cur = project.summary?.grid ?? null;
    if ((g === null) !== (cur === null) || (g && cur && (g.name !== cur.name || g.files.geometry !== cur.files.geometry)))
      await refreshSummary();
  } catch {
    /* the summary we have is the best we know */
  }
}

// ------------------------------------------------------------ helpers
export function withoutZones(f: Filter): Filter {
  const { zones: _z, ...rest } = f;
  return rest;
}

export function finite(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Pearson r and mean(y - x) of paired arrays (indices given). */
export function pairStats(x: ArrayLike<number>, y: ArrayLike<number>, idx: number[]) {
  const n = idx.length;
  if (n === 0) return { n, r: null, bias: null, rmse: null };
  let sx = 0, sy = 0;
  for (const i of idx) {
    sx += x[i];
    sy += y[i];
  }
  const mx = sx / n, my = sy / n;
  let sxx = 0, syy = 0, sxy = 0, sd = 0;
  for (const i of idx) {
    const dx = x[i] - mx, dy = y[i] - my;
    sxx += dx * dx;
    syy += dy * dy;
    sxy += dx * dy;
    sd += (y[i] - x[i]) ** 2;
  }
  const r = n > 2 && sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : null;
  return { n, r, bias: my - mx, rmse: Math.sqrt(sd / n) };
}

/**
 * Subtle diverging background for a difference: `d / scale` mapped to the blue-gray-red
 * scale, saturating at |d| = scale, painted at low alpha so the text stays ink.
 */
export function deltaFill(d: number | null | undefined, scale: number | null | undefined): string {
  if (!finite(d) || !finite(scale) || scale <= 0) return 'transparent';
  const t = Math.max(-1, Math.min(1, d / scale));
  return withAlpha(diverging()(0.5 + t / 2), 0.18 + 0.32 * Math.abs(t));
}

/** Signed number with a leading + / − (proper minus). */
export function signed(v: number | null | undefined, f: (v: number) => string): string {
  if (!finite(v)) return '–';
  if (v === 0) return f(0);
  return (v > 0 ? '+' : '−') + f(Math.abs(v));
}

/** One blocked cell as plotted in the crossplot. */
export interface XPoint {
  x: number;
  y: number;
  well: string;
  i: number;
  j: number;
  k: number;
  zone: number;
  zoneName: string;
  md: number;
}

/** Like fmt.num, but small values stay decimal (0.0035, not 3.5e-3): differences, P10s. */
export function fmtDelta(v: number): string {
  if (!Number.isFinite(v)) return fmt.num(v);
  const a = Math.abs(v);
  if (a === 0 || a >= 0.01) return fmt.num(v);
  if (a >= 0.0001) return v.toFixed(Math.min(6, 1 - Math.floor(Math.log10(a))));
  return fmt.num(v);
}
