/**
 * `window.__logatlas`: a tiny automation surface for the e2e harness (tests/e2e) so
 * tests navigate and wait on app state instead of brittle selectors.
 */
import { failedCallCount, pendingCalls, whenIdle } from './api/client';
import { project } from './state/project.svelte';
import { filter } from './state/filter.svelte';
import { ui, type ThemePref } from './state/ui.svelte';
import { VIEWS, type ViewId } from '../views/index';

declare global {
  interface Window {
    __logatlas?: Record<string, unknown>;
  }
}

export function installTestHook() {
  window.__logatlas = {
    ready: false, // set true by App once startup (app_info / auto-open) finished
    views: VIEWS.map((v) => v.id),
    pending: pendingCalls,
    failedCalls: failedCallCount,
    idle: () => whenIdle(),
    setView: (id: ViewId) => {
      if (!VIEWS.some((v) => v.id === id)) throw new Error(`unknown view ${id}`);
      ui.view = id;
    },
    setTheme: (t: ThemePref) => ui.setTheme(t),
    openSample: (id: string) => project.openSample(id),
    openProject: (path: string) => project.openProject(path),
    highlight: (well: string | null) => (ui.highlightedWell = well),
    setFilter: (f: { wells?: string[] | null; zones?: string[] | null }) => {
      if ('wells' in f) filter.wells = f.wells ?? null;
      if ('zones' in f) filter.zones = f.zones ?? null;
    },
    state: () => ({
      bridge: project.bridge,
      view: ui.view,
      theme: ui.theme,
      project: project.summary?.name ?? null,
      wells: project.summary?.wells.length ?? 0,
      openError: project.openError?.message ?? null,
      startupError: project.startupError?.message ?? null,
      filter: filter.value,
      samples: project.info?.samples ?? [],
    }),
  };
}
