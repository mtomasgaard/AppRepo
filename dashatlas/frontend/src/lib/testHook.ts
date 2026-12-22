/** window.__dashatlas: lets the e2e harness drive the app and wait for it to settle. */
import { pendingCalls, whenIdle, failedCallCount } from '$lib/api/client';
import { app, type ViewId } from '$lib/state/app.svelte';
import { data } from '$lib/data/store.svelte';
import { COLS, GAP, ROW, dash } from '$lib/dash/model.svelte';
import { PLOT_LIST } from '$lib/plots/registry';

declare global {
  interface Window {
    __dashatlas?: Record<string, unknown> & { ready?: boolean };
  }
}

export function installTestHook(): void {
  window.__dashatlas = {
    ready: false,
    setView: (v: ViewId) => (app.view = v),
    setTheme: (t: 'light' | 'dark') => app.setTheme(t),
    load: (id: string) => dash.load(id),
    newBlank: () => dash.newBlank(),
    addPlot: (id: string) => dash.addPlot(id)?.id,
    addKind: (k: Parameters<typeof dash.addKind>[0]) => dash.addKind(k)?.id,
    setEdit: (on: boolean) => (dash.edit = on),
    page: (i: number) => (dash.page = i),
    mark: (ds: string, rows: number[]) => data.mark(ds, rows),
    /** a column's values, loaded when needed (codes for categories) */
    values: async (ds: string, col: string) => {
      await data.ensure(ds, [col]);
      return Array.from(data.col(ds, col)?.data ?? []);
    },
    clearMarking: () => data.clearMarking(),
    filter: (f: Parameters<typeof data.setFilter>[0], col?: string) => data.setFilter(f, col),
    list: () => dash.list,
    undo: () => dash.undo(),
    redo: () => dash.redo(),
    select: (id: string | null) => (dash.selected = id),
    selectMany: (ids: string[]) => (dash.selection = ids),
    setPage: (patch: Parameters<typeof dash.setPage>[0]) => dash.setPage(patch),
    align: (how: Parameters<typeof dash.align>[0]) => dash.align(how),
    copy: () => dash.copy(),
    paste: () => dash.paste(),
    order: (id: string, where: 'front' | 'back') => dash.order(id, where),
    update: (id: string, patch: Parameters<typeof dash.update>[1]) => dash.update(id, patch),
    addHeading: () => dash.addHeading()?.id,
    addDynamicText: () => dash.addDynamicText()?.id,
    tidy: () => dash.tidy(),
    tile: (n: number) => dash.tile(n),
    resize: (id: string, w: number, h: number) => dash.place(id, dash.widget(id)!.x, dash.widget(id)!.y, w, h),
    move: (id: string, x: number, y: number) => dash.place(id, x, y),
    replace: (doc: Parameters<typeof dash.replace>[0]) => dash.replace(doc),
    doc: () => dash.snapshot(),
    /** one grid step in px (column + gap, row + gap) */
    cell: () => {
      const el = document.querySelector('[data-canvas]') as HTMLElement | null;
      const wpx = el?.clientWidth ?? 1200;
      return { w: (wpx - GAP * (COLS - 1)) / COLS + GAP, h: ROW + GAP };
    },
    plots: () => PLOT_LIST.map((p) => ({ id: p.id, group: p.group, dataset: p.sample.dataset })),
    state: () => ({
      view: app.view, backend: app.info?.backend, dashboard: dash.doc.name, page: dash.page, pages: dash.doc.pages.length,
      widgets: dash.cur.widgets.map((w) => ({ id: w.id, kind: w.kind, plot: w.plot, x: w.x, y: w.y, w: w.w, h: w.h, z: w.z, locked: !!w.locked, frame: w.frame, hideTitle: !!w.hideTitle })),
      selection: [...dash.selection], layout: dash.layout, fit: !!dash.cur.fit,
      marking: data.marking ? { ds: data.marking.ds, count: data.marking.count } : null, filters: data.filters.length,
      datasets: data.metas.length, edit: dash.edit,
    }),
    pending: () => pendingCalls(),
    failed: () => failedCallCount(),
    idle: (ms?: number) => whenIdle(ms),
  };
}
