/**
 * Changes to what the user looks at, applied the same way from anywhere: the e2e test hook
 * (`window.__logatlas`, lib/testHook.ts) and the assistant's `ui_action` events
 * (lib/assistant). Each setter does exactly what the matching control does; `snapshot` /
 * `restore` take and put back the part of the state an action replaces (the assistant's Undo).
 *
 *   setView('map'); setFilter({ zones: ['Valysar'] }); setMarking(m); viewState('logs', { well: 'A-1' });
 *   setDock({ open: true, panels: ['dist'] }); highlight('A-1');
 */
import type { Marking } from '$lib/api/types.marking';
import type { UiAction } from '$lib/api/types.assistant';
import { dock, type PanelId } from '$lib/link/dock.svelte';
import { filter } from './filter.svelte';
import { marking } from './marking.svelte';
import { ui } from './ui.svelte';
import { VIEWS, type ViewId } from '$views/index';
import { st as statsUi } from '$views/statistics/shared.svelte';
import { logs as logsUi } from '$views/logs/store.svelte';
import { settings as mapUi } from '$views/map/mapState.svelte';
import { sv as spatialUi } from '$views/spatial/state.svelte';

/** view-local settings that can be read and changed like a control would (benchmark, assistant) */
export const VIEW_STATE: Record<string, object> = { statistics: statsUi, logs: logsUi, map: mapUi, spatial: spatialUi };
const VIEW_STATE_READ = ['well', 'mode', 'curve', 'zone', 'section', 'background', 'groupBy'];

export interface FilterPatch {
  reset?: boolean;
  wells?: string[] | null;
  zones?: string[] | null;
  cutoffs?: { curve: string; min?: number | null; max?: number | null }[];
  maxInclination?: number | null;
  maxTvdUncertainty?: number | null;
  weighting?: 'md' | 'tvd' | 'equal';
  applyExclusions?: boolean;
}

export type DockPatch = { open?: boolean; panels?: PanelId[]; height?: number } & Partial<
  Pick<typeof dock, 'curve' | 'distKind' | 'distGroup' | 'x' | 'y' | 'logX' | 'logY' | 'colorBy' | 'tool' | 'depthCurve' | 'depthAxis'>
>;

const clone = <T>(v: T): T => (v === undefined ? v : JSON.parse(JSON.stringify(v)));

export function setView(id: ViewId | string) {
  if (!VIEWS.some((v) => v.id === id)) throw new Error(`unknown view ${id}`);
  ui.view = id as ViewId;
}

export function setFilter(f: FilterPatch) {
  if (f.reset) filter.reset();
  if ('wells' in f) filter.wells = f.wells ?? null;
  if ('zones' in f) filter.zones = f.zones ?? null;
  if (f.cutoffs) filter.cutoffs = f.cutoffs.map((c) => ({ curve: c.curve, min: c.min ?? null, max: c.max ?? null }));
  if ('maxInclination' in f) filter.maxInclination = f.maxInclination ?? null;
  if ('maxTvdUncertainty' in f) filter.maxTvdUncertainty = f.maxTvdUncertainty ?? null;
  if (f.weighting) filter.weighting = f.weighting;
  if (typeof f.applyExclusions === 'boolean') filter.applyExclusions = f.applyExclusions;
}

export function setMarking(m: Marking | null) {
  marking.set(m);
}

/** read (no patch) or change view-local settings: viewState('logs', { well: 'A-1' }) */
export function viewState(name: string, patch?: Record<string, unknown>): Record<string, unknown> {
  const s = VIEW_STATE[name] as Record<string, unknown> | undefined;
  if (!s) throw new Error(`no view state ${name}`);
  if (patch) Object.assign(s, patch);
  const out: Record<string, unknown> = {};
  for (const k of VIEW_STATE_READ) if (k in s) out[k] = clone(s[k] ?? null);
  return out;
}

export function setDock(d: DockPatch) {
  const { open, panels, height, ...settings } = d;
  if (panels) dock.order = panels;
  if (typeof height === 'number') dock.setHeight(height, window.innerHeight);
  if (typeof open === 'boolean') dock.open = open;
  Object.assign(dock, settings);
}

export function highlight(well: string | null) {
  ui.highlightedWell = well;
}

// ------------------------------------------------------------------ the assistant's actions
/** Apply one `ui_action` of the assistant. */
export function applyAction(a: UiAction) {
  switch (a.kind) {
    case 'navigate':
      return setView(a.view);
    case 'set_filter':
      return setFilter(a.patch);
    case 'set_marking':
      return setMarking(a.marking);
    case 'view_state':
      return void viewState(a.view, a.patch);
    case 'dock':
      return setDock(a.patch);
    case 'highlight_well':
      return highlight(a.well);
  }
}

/** What an action replaces, keyed by the piece of state, so several actions undo as one. */
export type Snapshot = Record<string, () => void>;

/** Take the state `a` is about to replace (keys already in `into` are kept: the oldest wins). */
export function snapshot(a: UiAction, into: Snapshot = {}): Snapshot {
  const put = (key: string, restore: () => void) => {
    if (!(key in into)) into[key] = restore;
  };
  switch (a.kind) {
    case 'navigate': {
      const v = ui.view;
      put('view', () => (ui.view = v));
      break;
    }
    case 'set_filter': {
      const f = {
        wells: clone(filter.wells), zones: clone(filter.zones), cutoffs: clone(filter.cutoffs),
        wellTypes: clone(filter.wellTypes), maxInclination: filter.maxInclination,
        maxTvdUncertainty: filter.maxTvdUncertainty, weighting: filter.weighting,
        applyExclusions: filter.applyExclusions, selections: filter.selections,
      };
      put('filter', () => Object.assign(filter, f));
      break;
    }
    case 'set_marking': {
      const m = clone(marking.value);
      put('marking', () => marking.set(m));
      break;
    }
    case 'view_state': {
      const s = VIEW_STATE[a.view] as Record<string, unknown> | undefined;
      if (!s) break;
      for (const k of Object.keys(a.patch)) {
        const v = clone(s[k]);
        put(`viewState:${a.view}:${k}`, () => (s[k] = v));
      }
      break;
    }
    case 'dock': {
      const d = dock as unknown as Record<string, unknown>;
      for (const k of Object.keys(a.patch)) {
        const key = k === 'panels' ? 'order' : k;
        const v = clone(d[key]);
        put(`dock:${key}`, () => (d[key] = v));
      }
      break;
    }
    case 'highlight_well': {
      const w = ui.highlightedWell;
      put('highlight', () => (ui.highlightedWell = w));
      break;
    }
  }
  return into;
}

/** Put back what a snapshot took. */
export function restore(s: Snapshot) {
  for (const fn of Object.values(s)) fn();
}
