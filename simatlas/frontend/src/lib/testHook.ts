/** window.__simatlas: lets the e2e harness drive the app and wait for it to settle. */
import { pendingCalls, whenIdle, failedCallCount } from '$lib/api/client';
import { app, type ViewId } from '$lib/state/app.svelte';

declare global {
  interface Window {
    __simatlas?: Record<string, unknown> & { ready?: boolean };
  }
}

export function installTestHook(): void {
  window.__simatlas = {
    ready: false,
    setView: (v: ViewId) => (app.view = v),
    setTheme: (t: 'light' | 'dark') => (app.theme = t),
    openSample: (id: string) => app.open('open_sample', { id }),
    openProject: (path: string) => app.open('open_project', { path }),
    set: (patch: Record<string, unknown>) => Object.assign(app, patch),
    state: () => ({ view: app.view, runA: app.runA, runB: app.runB, step: app.step, prop: app.prop, k0: app.k0, k1: app.k1, compare: app.compare, well: app.well, ens: app.ens, ensStat: app.ensStat,
      summary: app.summary ? { name: app.summary.name, runs: app.summary.runs.map((r) => ({ id: r.id, name: r.name, nsteps: r.nsteps })), ensembles: app.summary.ensembles ?? [] } : null }),
    pending: () => pendingCalls(),
    failed: () => failedCallCount(),
    idle: (ms?: number) => whenIdle(ms),
  };
}
