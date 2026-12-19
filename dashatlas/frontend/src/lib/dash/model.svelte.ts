/**
 * The dashboard document and its editing operations.
 *
 * A dashboard is pages of widgets on a 24-column grid (x, y, w, h in grid cells). Widgets:
 * plot (any library plot bound to a dataset), text, kpi, table, crosstab, filter. Visuals from
 * LogAtlas / SimAtlas are plot widgets on their data; the document lists those `sources` so they
 * reopen with it. Calculated columns and the filter state are part of the document, so a saved
 * dashboard opens exactly as it was left.
 */
import { call } from '$lib/api/client';
import { data, type Filter } from '$lib/data/store.svelte';
import type { CalcDef } from '$lib/data/types';
import { PLOTS } from '$lib/plots/registry';
import type { Binding, RoleDef, RoleKind } from '$lib/plots/types';

export const COLS = 24;
/** grid row height and gap in pixels (tiles are w x h cells) */
export const ROW = 30;
export const GAP = 8;

export type WidgetKind = 'plot' | 'text' | 'kpi' | 'table' | 'crosstab' | 'filter';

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
}

/** a LogAtlas / SimAtlas project whose data the dashboard uses */
export interface Source {
  app: 'simatlas' | 'logatlas';
  sample?: string;
  path?: string;
}

/** a ready-made visual of a source: a plot spec on its datasets */
export interface Visual {
  id: string;
  name: string;
  plot: string;
  dataset: string;
  bind: Binding;
  opts?: Record<string, unknown>;
  dataset2?: string;
  bind2?: Binding;
  w: number;
  h: number;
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
  /** palette theme (one per dashboard; see PALETTES) */
  palette?: string;
  /** fixed colours of categories, dashboard-wide: column -> label -> hue name or #hex */
  colors?: Record<string, Record<string, string>>;
  /** app projects the dashboard's data comes from (opened on load) */
  sources?: Source[];
  /** set by the engine on load: sources that could not be opened */
  missingSources?: (Source & { error: string })[];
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

export interface Box {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

const overlap = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** gravity layout: `fixed` keeps its column and size, the others are pushed down out of its way, everything floats up */
export function settleList(ws: Box[], fixedId?: string) {
  const fixed = ws.find((w) => w.id === fixedId);
  const others = ws.filter((w) => w !== fixed).sort((a, b) => a.y - b.y || a.x - b.x);
  const placed: Box[] = [];
  if (fixed) {
    // float the fixed widget up as far as the widgets above it allow
    const above = others.filter((o) => o.y + o.h <= fixed.y);
    while (fixed.y > 0 && !above.some((p) => overlap({ ...fixed, y: fixed.y - 1 }, p))) fixed.y--;
    placed.push(fixed);
  }
  for (const w of others) {
    w.y = 0;
    while (placed.some((p) => overlap(w, p))) w.y++;
    placed.push(w);
  }
}

/** can a column of kind `k` fill a role of kind `role`? */
export function roleFits(role: RoleKind, k: 'num' | 'cat' | 'date' | undefined): boolean {
  if (!k) return false;
  if (role === 'any') return true;
  if (role === 'numdate') return k === 'num' || k === 'date';
  return role === k;
}

/** the part of `b` that still fits `roles` on dataset `ds` */
function keepFitting(b: Binding | undefined, roles: RoleDef[], ds: string | undefined): Binding {
  const out: Binding = {};
  for (const r of roles) {
    const v = b?.[r.key];
    const ok = (n: string) => roleFits(r.kind, data.columnMeta(ds ?? '', n)?.kind);
    if (Array.isArray(v)) {
      const kept = v.filter(ok);
      if (kept.length) out[r.key] = r.multi ? kept : kept[0];
    } else if (v && ok(v)) out[r.key] = r.multi ? [v] : v;
  }
  return out;
}

/** default sizes by kind (grid cells) */
const SIZE: Record<WidgetKind, [number, number]> = {
  plot: [8, 10], text: [8, 3], kpi: [4, 4], table: [12, 9], crosstab: [8, 8], filter: [5, 10],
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
    settleList(this.cur.widgets, fixedId);
  }

  /** where every widget would sit if `id` were dropped at x, y with size w x h (live preview while dragging) */
  preview(id: string, x: number, y: number, w: number, h: number): Map<string, Box> {
    const boxes: Box[] = this.cur.widgets.map((o) => ({ id: o.id, x: o.x, y: o.y, w: o.w, h: o.h }));
    const me = boxes.find((b) => b.id === id);
    if (me) Object.assign(me, { x: Math.max(0, Math.min(COLS - w, x)), y: Math.max(0, y), w, h });
    settleList(boxes, id);
    return new Map(boxes.map((b) => [b.id, b]));
  }

  place(id: string, x: number, y: number, w?: number, h?: number) {
    const wd = this.widget(id);
    if (!wd) return;
    const nw = Math.max(2, Math.min(COLS, w ?? wd.w));
    const nh = Math.max(2, Math.min(80, h ?? wd.h));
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
    return this.add({ kind });
  }

  /** add a visual of an app source (a plot widget on its data); the source is recorded with the dashboard */
  addVisual(v: Visual, source: Source): Widget {
    const key = (s: Source) => `${s.app}|${s.sample ?? ''}|${s.path ?? ''}`;
    const w = this.add({
      kind: 'plot', plot: v.plot, title: v.name, dataset: v.dataset, bind: structuredClone(v.bind), opts: structuredClone(v.opts ?? {}),
      dataset2: v.dataset2, bind2: structuredClone(v.bind2 ?? {}), w: v.w, h: v.h,
    });
    const srcs = this.doc.sources ?? [];
    if (!srcs.some((s) => key(s) === key(source))) this.doc.sources = [...srcs, source];
    return w;
  }

  /** change a plot widget's type, keeping the bindings that still fit (or the sample's, on its dataset) */
  setPlot(id: string, plotId: string) {
    const wd = this.widget(id);
    const p = PLOTS[plotId];
    if (!wd || !p) return;
    this.snap();
    const old = wd.plot ? PLOTS[wd.plot] : undefined;
    if (!wd.title || wd.title === old?.name) wd.title = p.name;
    wd.plot = p.id;
    if (wd.dataset === p.sample.dataset) {
      wd.bind = structuredClone(p.sample.bind);
      wd.opts = structuredClone(p.sample.opts ?? {});
      wd.dataset2 = p.sample.dataset2;
      wd.bind2 = structuredClone(p.sample.bind2 ?? {});
    } else {
      wd.bind = keepFitting(wd.bind, p.roles, wd.dataset);
      wd.opts = {};
      if (!p.second) {
        wd.dataset2 = undefined;
        wd.bind2 = {};
      } else wd.bind2 = keepFitting(wd.bind2, p.second.roles, wd.dataset2);
    }
  }

  /** point a widget (or its second dataset) at another dataset; bindings whose columns exist there are kept */
  setDataset(id: string, ds: string | undefined, second = false) {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    const p = wd.plot ? PLOTS[wd.plot] : undefined;
    if (second) {
      wd.dataset2 = ds || undefined;
      wd.bind2 = p?.second ? (ds && ds === p.sample.dataset2 ? structuredClone(p.sample.bind2 ?? {}) : keepFitting(wd.bind2, p.second.roles, ds)) : {};
      return;
    }
    wd.dataset = ds;
    if (p) wd.bind = ds === p.sample.dataset ? structuredClone(p.sample.bind) : keepFitting(wd.bind, p.roles, ds);
    else {
      const has = (n: string) => !!data.columnMeta(ds ?? '', n);
      const b: Binding = {};
      for (const [k, v] of Object.entries(wd.bind ?? {})) {
        const kept = Array.isArray(v) ? v.filter(has) : has(v) ? v : null;
        if (kept && kept.length) b[k] = kept;
      }
      wd.bind = b;
    }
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

  /** dashboard-level settings (name, description, palette, fixed colours) */
  setDoc(patch: Partial<Pick<DashDoc, 'name' | 'description' | 'palette' | 'colors'>>) {
    this.snap();
    Object.assign(this.doc, patch);
  }

  /** fix (or clear, with null) the colour of one category label, dashboard-wide */
  setColor(column: string, labelText: string, value: string | null) {
    this.snap();
    const all = { ...(this.doc.colors ?? {}) };
    const m = { ...(all[column] ?? {}) };
    if (value) m[labelText] = value;
    else delete m[labelText];
    if (Object.keys(m).length) all[column] = m;
    else delete all[column];
    this.doc.colors = all;
  }

  /** replace the whole document (an AI edit): one undo step, page and selection kept when they still exist */
  replace(doc: DashDoc) {
    this.snap();
    const page = this.cur?.id;
    this.doc = { ...blankDoc(), ...doc, pages: doc.pages?.length ? doc.pages : blankDoc().pages };
    const i = this.doc.pages.findIndex((p) => p.id === page);
    this.page = i >= 0 ? i : Math.min(this.page, this.doc.pages.length - 1);
    if (this.selected && !this.widget(this.selected)) this.selected = null;
    if (this.maxed && !this.widget(this.maxed)) this.maxed = null;
    data.setCalc(this.doc.calc ?? []);
    if (doc.filters) data.filters = doc.filters;
  }

  /** the document as plain JSON with the live filter state */
  snapshot(): DashDoc {
    const d = $state.snapshot(this.doc) as DashDoc;
    d.filters = data.filters;
    return d;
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
      const doc = await call<DashDoc>('dashboard_load', { id });
      if (doc.sources?.length) await data.refresh(); // the engine opened them: new datasets
      this.open(doc);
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
    const doc = this.snapshot();
    delete doc.missingSources;
    if (name) doc.name = name;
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
