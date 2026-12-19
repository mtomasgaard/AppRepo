/**
 * The dashboard document and its editing operations.
 *
 * A dashboard is pages of widgets on a 24-column grid (x, y, w, h in grid cells). Widgets:
 * plot (any library plot bound to a dataset), text, kpi, table, crosstab, filter, app (an
 * embedded LogAtlas / SimAtlas view). Calculated columns and the filter state are part of the
 * document, so a saved dashboard opens exactly as it was left.
 */
import { call } from '$lib/api/client';
import { data, type Filter } from '$lib/data/store.svelte';
import type { CalcDef } from '$lib/data/types';
import { PLOTS } from '$lib/plots/registry';
import type { Binding } from '$lib/plots/types';

export const COLS = 24;

export type WidgetKind = 'plot' | 'text' | 'kpi' | 'table' | 'crosstab' | 'filter' | 'app';

export interface Widget {
  id: string;
  kind: WidgetKind;
  x: number;
  y: number;
  w: number;
  h: number;
  title?: string;
  plot?: string;
  dataset?: string;
  bind?: Binding;
  opts?: Record<string, unknown>;
  dataset2?: string;
  bind2?: Binding;
  /** show only the marked rows (details-on-demand) */
  limit?: boolean;
  text?: string;
  app?: { id: 'simatlas' | 'logatlas'; sample?: string; path?: string; view?: string };
}

export interface Page {
  id: string;
  name: string;
  widgets: Widget[];
}

export interface DashDoc {
  format?: string;
  id?: string;
  name: string;
  description?: string;
  pages: Page[];
  calc?: CalcDef[];
  filters?: Filter[];
}

export interface DashEntry {
  id: string;
  name: string;
  source: 'example' | 'user';
  description: string;
  pages: number;
  modified: number;
}

const uid = (p = 'w') => `${p}${Math.random().toString(36).slice(2, 8)}`;

export function blankDoc(name = 'Untitled dashboard'): DashDoc {
  return { name, pages: [{ id: uid('p'), name: 'Page 1', widgets: [] }], calc: [], filters: [] };
}

const overlap = (a: Widget, b: Widget) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** default sizes by kind (grid cells) */
const SIZE: Record<WidgetKind, [number, number]> = {
  plot: [8, 9], text: [8, 3], kpi: [4, 3], table: [12, 8], crosstab: [8, 7], filter: [5, 9], app: [12, 12],
};

class Dash {
  doc = $state<DashDoc>(blankDoc());
  page = $state(0);
  selected = $state<string | null>(null);
  edit = $state(true);
  dirty = $state(false);
  maxed = $state<string | null>(null);
  list = $state.raw<DashEntry[]>([]);
  busy = $state(false);
  private past: string[] = [];
  private future: string[] = [];

  get cur(): Page {
    return this.doc.pages[Math.min(this.page, this.doc.pages.length - 1)];
  }

  widget(id: string | null): Widget | undefined {
    return id ? this.cur.widgets.find((w) => w.id === id) : undefined;
  }

  // -------------------------------------------------------------- history
  private snap() {
    this.past.push(JSON.stringify({ doc: this.doc, page: this.page }));
    if (this.past.length > 60) this.past.shift();
    this.future = [];
    this.dirty = true;
  }
  get canUndo() {
    return this.past.length > 0;
  }
  undo() {
    const s = this.past.pop();
    if (!s) return;
    this.future.push(JSON.stringify({ doc: this.doc, page: this.page }));
    const v = JSON.parse(s);
    this.doc = v.doc;
    this.page = v.page;
    data.setCalc(this.doc.calc ?? []);
  }
  redo() {
    const s = this.future.pop();
    if (!s) return;
    this.past.push(JSON.stringify({ doc: this.doc, page: this.page }));
    const v = JSON.parse(s);
    this.doc = v.doc;
    this.page = v.page;
    data.setCalc(this.doc.calc ?? []);
  }

  // -------------------------------------------------------------- layout
  /** first free spot for a w x h box, scanning rows top-down */
  freeSpot(w: number, h: number): [number, number] {
    const ws = this.cur.widgets;
    for (let y = 0; y < 400; y++)
      for (let x = 0; x <= COLS - w; x++) {
        const box = { x, y, w, h } as Widget;
        if (!ws.some((o) => overlap(box, o))) return [x, y];
      }
    return [0, Math.max(0, ...ws.map((o) => o.y + o.h))];
  }

  /** resolve overlaps after `fixed` moved or grew: the others move down, then everything floats up */
  settle(fixedId?: string) {
    const ws = this.cur.widgets;
    const fixed = ws.find((w) => w.id === fixedId);
    const others = ws.filter((w) => w !== fixed).sort((a, b) => a.y - b.y || a.x - b.x);
    const placed: Widget[] = fixed ? [fixed] : [];
    for (const w of others) {
      w.y = 0;
      while (placed.some((p) => overlap(w, p))) w.y++;
      placed.push(w);
    }
    if (fixed) {
      // float the fixed widget up too, as far as it goes
      while (fixed.y > 0) {
        fixed.y--;
        if (placed.some((p) => p !== fixed && overlap(fixed, p))) {
          fixed.y++;
          break;
        }
      }
    }
  }

  place(id: string, x: number, y: number, w?: number, h?: number) {
    const wd = this.widget(id);
    if (!wd) return;
    const nw = Math.max(2, Math.min(COLS, w ?? wd.w));
    const nh = Math.max(2, h ?? wd.h);
    const nx = Math.max(0, Math.min(COLS - nw, x));
    const ny = Math.max(0, y);
    if (nx === wd.x && ny === wd.y && nw === wd.w && nh === wd.h) return;
    this.snap();
    Object.assign(wd, { x: nx, y: ny, w: nw, h: nh });
    this.settle(id);
  }

  // ------------------------------------------------------------- widgets
  add(w: Omit<Widget, 'id' | 'x' | 'y' | 'w' | 'h'> & Partial<Pick<Widget, 'w' | 'h'>>): Widget {
    this.snap();
    const [dw, dh] = SIZE[w.kind];
    const ww = w.w ?? dw, hh = w.h ?? dh;
    const [x, y] = this.freeSpot(ww, hh);
    const wd: Widget = { ...w, id: uid(), x, y, w: ww, h: hh };
    this.cur.widgets.push(wd);
    this.selected = wd.id;
    return wd;
  }

  addPlot(plotId: string): Widget | undefined {
    const p = PLOTS[plotId];
    if (!p) return;
    const ds = data.meta(p.sample.dataset) ? p.sample.dataset : data.metas[0]?.id;
    return this.add({
      kind: 'plot', plot: p.id, title: p.name, dataset: ds, bind: ds === p.sample.dataset ? structuredClone(p.sample.bind) : {},
      opts: structuredClone(p.sample.opts ?? {}), dataset2: p.sample.dataset2, bind2: structuredClone(p.sample.bind2 ?? {}),
    });
  }

  addKind(kind: WidgetKind) {
    const ds = data.metas.find((m) => m.id === 'production')?.id ?? data.metas[0]?.id;
    if (kind === 'text') return this.add({ kind, text: '## Heading\nNotes about this page.' });
    if (kind === 'kpi') return this.add({ kind, title: 'Oil rate', dataset: ds, bind: { value: 'oil_rate', x: 'date' }, opts: { agg: 'sum', at: 'last' } });
    if (kind === 'table') return this.add({ kind, title: 'Table', dataset: data.metas.find((m) => m.id === 'wells')?.id ?? ds, bind: {} });
    if (kind === 'crosstab') return this.add({ kind, title: 'Cross table', dataset: ds, bind: { rows: 'well', cols: 'platform', value: 'oil_cum' }, opts: { agg: 'max' } });
    if (kind === 'filter') return this.add({ kind, title: 'Filters', dataset: data.metas.find((m) => m.id === 'wells')?.id ?? ds, bind: { columns: ['platform', 'type', 'segment'] } });
    if (kind === 'app') return this.add({ kind, title: 'SimAtlas', app: { id: 'simatlas', sample: 'synthetic', view: 'map' } });
    return this.add({ kind });
  }

  update(id: string, patch: Partial<Widget>) {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    Object.assign(wd, patch);
    if (patch.w !== undefined || patch.h !== undefined) this.settle(id);
  }

  /** change a binding role */
  bindRole(id: string, role: string, value: string | string[] | null, second = false) {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    const key = second ? 'bind2' : 'bind';
    const b = { ...(wd[key] ?? {}) };
    if (value === null || (Array.isArray(value) && !value.length) || value === '') delete b[role];
    else b[role] = value;
    wd[key] = b;
  }

  setOpt(id: string, key: string, value: unknown) {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    wd.opts = { ...(wd.opts ?? {}), [key]: value };
  }

  remove(id: string) {
    this.snap();
    this.cur.widgets = this.cur.widgets.filter((w) => w.id !== id);
    if (this.selected === id) this.selected = null;
    if (this.maxed === id) this.maxed = null;
    this.settle();
  }

  duplicate(id: string) {
    const wd = this.widget(id);
    if (!wd) return;
    const { id: _id, x: _x, y: _y, ...rest } = structuredClone($state.snapshot(wd));
    void _id;
    void _x;
    void _y;
    this.add(rest);
  }

  // ---------------------------------------------------------------- pages
  addPage() {
    this.snap();
    this.doc.pages.push({ id: uid('p'), name: `Page ${this.doc.pages.length + 1}`, widgets: [] });
    this.page = this.doc.pages.length - 1;
  }
  renamePage(i: number, name: string) {
    this.snap();
    this.doc.pages[i].name = name;
  }
  removePage(i: number) {
    if (this.doc.pages.length < 2) return;
    this.snap();
    this.doc.pages.splice(i, 1);
    this.page = Math.max(0, Math.min(this.page, this.doc.pages.length - 1));
  }

  // ---------------------------------------------------------- calc columns
  setCalc(defs: CalcDef[]) {
    this.snap();
    this.doc.calc = defs;
    data.setCalc(defs);
  }

  // ---------------------------------------------------------------- files
  async refreshList() {
    this.list = await call<DashEntry[]>('dashboards_list');
  }

  open(doc: DashDoc) {
    this.doc = { ...blankDoc(), ...doc, pages: doc.pages?.length ? doc.pages : blankDoc().pages };
    this.page = 0;
    this.selected = null;
    this.maxed = null;
    this.past = [];
    this.future = [];
    this.dirty = false;
    data.setCalc(this.doc.calc ?? []);
    data.filters = this.doc.filters ?? [];
    data.clearMarking();
  }

  async load(id: string) {
    this.busy = true;
    try {
      this.open(await call<DashDoc>('dashboard_load', { id }));
      this.edit = false;
    } finally {
      this.busy = false;
    }
  }

  newBlank() {
    this.open(blankDoc());
    this.edit = true;
  }

  async save(name?: string) {
    const doc = $state.snapshot(this.doc) as DashDoc;
    if (name) doc.name = name;
    doc.filters = data.filters;
    const id = name && name !== this.doc.name ? undefined : doc.id;
    const r = await call<{ id: string }>('dashboard_save', { doc, id });
    this.doc.id = r.id;
    if (name) this.doc.name = name;
    this.dirty = false;
    await this.refreshList();
    return r.id;
  }
}

export const dash = new Dash();
