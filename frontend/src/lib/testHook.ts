/**
 * `window.__logatlas`: a tiny automation surface for the e2e harness (tests/e2e) so
 * tests navigate and wait on app state instead of brittle selectors.
 */
import { failedCallCount, pendingCalls, whenIdle } from './api/client';
import { queryStats } from './api/query.svelte';
import { PERF } from './perf';
import type { Marking } from './api/types.marking';
import { dock, type PanelId } from './link/dock.svelte';
import { project } from './state/project.svelte';
import { filter } from './state/filter.svelte';
import { marking } from './state/marking.svelte';
import { quality } from './state/quality.svelte';
import { ui, type ThemePref } from './state/ui.svelte';
import { chain } from './workflow/chain.svelte';
import { VIEWS, type ViewId } from '../views/index';
import { st as statsUi } from '../views/statistics/shared.svelte';
import { logs as logsUi } from '../views/logs/store.svelte';
import { settings as mapUi } from '../views/map/mapState.svelte';
import { sv as spatialUi } from '../views/spatial/state.svelte';

/** view-local settings the benchmark (tests/e2e/perf.mjs) reads and changes, like a control would */
const VIEW_STATE: Record<string, object> = { statistics: statsUi, logs: logsUi, map: mapUi, spatial: spatialUi };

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
    setView: (id: ViewId) => {
      if (!VIEWS.some((v) => v.id === id)) throw new Error(`unknown view ${id}`);
      ui.view = id;
    },
    setTheme: (t: ThemePref) => ui.setTheme(t),
    openSample: (id: string) => project.openSample(id),
    openProject: (path: string) => project.openProject(path),
    highlight: (well: string | null) => (ui.highlightedWell = well),
    /** read (no patch) or change view-local settings: viewState('logs', { well: 'A-1' }) */
    viewState: (name: string, patch?: Record<string, unknown>) => {
      const s = VIEW_STATE[name] as Record<string, unknown> | undefined;
      if (!s) throw new Error(`no view state ${name}`);
      if (patch) Object.assign(s, patch);
      const out: Record<string, unknown> = {};
      for (const k of ['well', 'mode', 'curve', 'zone', 'section', 'background', 'groupBy']) if (k in s) out[k] = JSON.parse(JSON.stringify(s[k] ?? null));
      return out;
    },
    setFilter: (f: {
      wells?: string[] | null;
      zones?: string[] | null;
      cutoffs?: { curve: string; min?: number | null; max?: number | null }[];
      maxInclination?: number | null;
      maxTvdUncertainty?: number | null;
      weighting?: 'md' | 'tvd' | 'equal';
      applyExclusions?: boolean;
    }) => {
      if ('wells' in f) filter.wells = f.wells ?? null;
      if ('zones' in f) filter.zones = f.zones ?? null;
      if (f.cutoffs) filter.cutoffs = f.cutoffs.map((c) => ({ curve: c.curve, min: c.min ?? null, max: c.max ?? null }));
      if ('maxInclination' in f) filter.maxInclination = f.maxInclination ?? null;
      if ('maxTvdUncertainty' in f) filter.maxTvdUncertainty = f.maxTvdUncertainty ?? null;
      if (f.weighting) filter.weighting = f.weighting;
      if (typeof f.applyExclusions === 'boolean') filter.applyExclusions = f.applyExclusions;
    },
    /** linked views: replace the marking (null clears it) - see lib/api/types.marking.ts */
    setMarking: (m: Marking | null) => marking.set(m),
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
    setDock: (d: { open?: boolean; panels?: PanelId[]; height?: number } & Partial<Pick<typeof dock, 'curve' | 'distKind' | 'distGroup' | 'x' | 'y' | 'logX' | 'logY' | 'colorBy' | 'tool' | 'depthCurve' | 'depthAxis'>>) => {
      const { open, panels, height, ...settings } = d;
      if (panels) dock.order = panels;
      if (typeof height === 'number') dock.setHeight(height, window.innerHeight);
      if (typeof open === 'boolean') dock.open = open;
      Object.assign(dock, settings);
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
    /** the model chain: refresh its status, or run an update / rebuild (resolves when done) */
    chain: (action: 'refresh' | 'update' | 'rebuild' = 'refresh') =>
      action === 'rebuild' ? chain.rebuild() : action === 'update' ? chain.update() : chain.refresh(),
  };
}
