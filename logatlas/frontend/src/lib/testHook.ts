/**
 * `window.__logatlas`: a tiny automation surface for the e2e harness (tests/e2e) so
 * tests navigate and wait on app state instead of brittle selectors.
 */
import { failedCallCount, pendingCalls, whenIdle } from './api/client';
import { queryStats } from './api/query.svelte';
import { PERF } from './perf';
import type { Marking } from './api/types.marking';
import { dock } from './link/dock.svelte';
import { highlight, setDock, setFilter, setMarking, setView, viewState, type DockPatch, type FilterPatch } from './state/apply';
import { project } from './state/project.svelte';
import { filter } from './state/filter.svelte';
import { marking } from './state/marking.svelte';
import { quality } from './state/quality.svelte';
import { ui, type ThemePref } from './state/ui.svelte';
import { chain } from './workflow/chain.svelte';
import { VIEWS, type ViewId } from '../views/index';
import { assistant } from './assistant/store.svelte';
import { refreshAfter } from './assistant/refresh';
import type { RefreshScope } from './api/types.assistant';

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
    /** createQuery counters (requests sent, answers dropped as superseded) - tests/e2e/perf.mjs */
    queryStats: () => ({ ...queryStats }),
    /** the performance settings in force (lib/perf.ts) */
    perfSettings: () => ({ ...PERF }),
    setView: (id: ViewId) => setView(id),
    setTheme: (t: ThemePref) => ui.setTheme(t),
    openSample: (id: string) => project.openSample(id),
    openProject: (path: string) => project.openProject(path),
    highlight: (well: string | null) => highlight(well),
    /** read (no patch) or change view-local settings: viewState('logs', { well: 'A-1' }) */
    viewState: (name: string, patch?: Record<string, unknown>) => viewState(name, patch),
    setFilter: (f: Omit<FilterPatch, 'reset'>) => setFilter(f),
    /** linked views: replace the marking (null clears it) - see lib/api/types.marking.ts */
    setMarking: (m: Marking | null) => setMarking(m),
    /** one of the marking bar's actions */
    markAction: (action: 'keepOnly' | 'exclude' | 'excludeAsIntervals' | 'undo' | 'clear' | 'invert', reason = 'e2e') => {
      if (action === 'keepOnly') return marking.keepOnly();
      if (action === 'exclude') return marking.exclude();
      if (action === 'excludeAsIntervals') return marking.excludeAsIntervals(reason);
      if (action === 'undo') return marking.undo();
      if (action === 'invert') return marking.toggleInvert();
      return marking.clear();
    },
    /** the plot dock: open / close it, choose its panels, height and plot settings */
    setDock: (d: DockPatch) => setDock(d),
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
      marking: {
        active: marking.active,
        label: marking.label,
        stale: marking.stale,
        totals: marking.totals,
        error: marking.error?.message ?? null,
        notice: marking.notice,
        lastAction: marking.lastAction?.text ?? null,
      },
      exclusions: quality.exclusions.length,
      grid: { name: project.summary?.grid?.name ?? null, declared: !!project.summary?.gridDeclared, busy: project.gridBusy, error: project.gridError?.message ?? null },
      dock: { open: dock.open, panels: dock.order },
      chain: {
        busy: chain.busy,
        autoUpdate: chain.autoUpdate,
        nodes: chain.nodes.map((n) => ({ id: n.id, stage: n.stage, state: n.state, reasons: n.reasons, missing: n.missing, headline: n.headline, previous: n.previous, reads: n.reads })),
        round: chain.round && { trigger: chain.round.trigger, planned: chain.round.planned, ran: chain.round.ran.map((r) => ({ id: r.id, ok: r.ok, ms: r.ms, error: r.error })), skipped: chain.round.skipped, done: chain.round.finishedAt !== null },
      },
    }),
    /** the assistant panel (lib/assistant): open / state / label, polls made, conversation size */
    assistant: () => ({
      open: assistant.open,
      state: assistant.state,
      label: assistant.label,
      polls: assistant.polls,
      items: assistant.items.length,
      pending: assistant.pending.map((p) => p.id),
      width: assistant.width,
    }),
    /** re-read app state as after a change the assistant made (lib/assistant/refresh.ts) */
    refresh: (scopes: RefreshScope[], method = '') => refreshAfter(scopes, method),
    /** the model chain: refresh its status, or run an update / rebuild (resolves when done) */
    chain: (action: 'refresh' | 'update' | 'rebuild' = 'refresh') =>
      action === 'rebuild' ? chain.rebuild() : action === 'update' ? chain.update() : chain.refresh(),
  };
}
