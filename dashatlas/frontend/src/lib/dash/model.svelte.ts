/**
 * The dashboard document and its editing operations.
 *
 * A dashboard is pages of widgets on a 24-column grid (x, y, w, h in grid cells). Widgets:
 * plot (any library plot bound to a dataset), text, kpi, table, crosstab, filter, image and
 * section (a background panel that tiles sit on). Each page has a layout mode: free (tiles stay
 * where they are put, gaps allowed, only tiles in the way move down), packed (tiles float up) or
 * layered (tiles may overlap; front-to-back order). Visuals from
 * LogAtlas / SimAtlas are plot widgets on their data; the document lists those `sources` so they
 * reopen with it. Calculated columns and the filter state are part of the document, so a saved
 * dashboard opens exactly as it was left.
 */
import { call } from '$lib/api/client';
import { data, type Filter } from '$lib/data/store.svelte';
import type { CalcDef } from '$lib/data/types';
import { PLOTS } from '$lib/plots/registry';
import { specFields, type Spec } from '$lib/plots/custom';
import type { Binding, RoleDef, RoleKind } from '$lib/plots/types';

export const COLS = 24;
/** grid row height and gap in pixels (tiles are w x h cells) */
export const ROW = 30;
export const GAP = 8;

export type WidgetKind = 'plot' | 'text' | 'kpi' | 'table' | 'crosstab' | 'filter' | 'image' | 'section';
/** how a page lays its tiles out */
export type Layout = 'free' | 'packed' | 'layered';
export const LAYOUTS: { value: Layout; label: string }[] = [
  { value: 'free', label: 'Free' },
  { value: 'packed', label: 'Packed' },
  { value: 'layered', label: 'Layered' },
];
/** tile chrome: card (surface and border), flat (surface only) or none (transparent) */
export type TileFrame = 'card' | 'flat' | 'none';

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
  /** image widgets: a data URI or URL */
  image?: string;
  /** chrome of the tile (default card; sections default flat) */
  frame?: TileFrame;
  /** a short line after the title in lighter ink (measure · unit · filter) */
  subtitle?: string;
  /** no title bar (it appears on hover in edit mode, to move the tile) */
  hideTitle?: boolean;
  /** locked tiles do not move or resize, and other tiles flow around them */
  locked?: boolean;
  /** front-to-back order on layered pages (higher is in front) */
  z?: number;
  /** where the tile came from: app:<app>/<visual>, library or custom (set by the agent) */
  origin?: string;
  /** the tile's own filters, on top of the shared ones (e.g. one run of a multi-run source) */
  where?: Filter[];
}

/** a LogAtlas / SimAtlas project whose data the dashboard uses */
/** where a dashboard's data comes from: an app project, or an imported file (then with the
 *  dataset id its tiles use and its name) */
export interface Source {
  app: 'simatlas' | 'logatlas' | 'file';
  sample?: string;
  path?: string;
  id?: string;
  name?: string;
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
  /** the tile's own filters (e.g. one run of a multi-run store) */
  where?: Filter[];
}

export interface Page {
  id: string;
  name: string;
  widgets: Widget[];
  /** layout mode (default free) */
  layout?: Layout;
  /** scale the rows so the page fits the window height (no scrolling) */
  fit?: boolean;
}

export interface DashDoc {
  format?: string;
  id?: string;
  name: string;
  description?: string;
  pages: Page[];
  calc?: CalcDef[];
  filters?: Filter[];
  /** palette theme (one per dashboard; see PALETTES; none = Basin) */
  palette?: string;
  /** domain colours for fluids, lithology and well type (default on; false = palette only) */
  semantic?: boolean;
  /** fixed colours of categories, dashboard-wide: column -> label -> hue name or #hex */
  colors?: Record<string, Record<string, string>>;
  /** app projects the dashboard's data comes from (opened on load) */
  sources?: Source[];
  /** the page an agent works on (the canvas command line); the app opens on the first page */
  page?: number;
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
  /** a background (section): never collides */
  bg?: boolean;
  /** locked: never moves */
  pin?: boolean;
}

const overlap = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

export const boxOf = (w: Widget): Box => ({ id: w.id, x: w.x, y: w.y, w: w.w, h: w.h, bg: w.kind === 'section', pin: !!w.locked });

/**
 * Resolve overlaps after the `moved` boxes were put where the user wants them.
 *   free:    the moved and locked boxes stay; a box in their way moves down just below, and so on
 *            down the page; nothing floats up, so gaps stay where the user left them
 *   packed:  as free, then every box floats up as far as it can (gravity)
 *   layered: overlaps are allowed; nothing else moves
 * Sections are backgrounds: they never push or get pushed.
 */
export function arrangeList(ws: Box[], mode: Layout = 'free', moved: string[] = []) {
  for (const b of ws) b.x = Math.max(0, Math.min(COLS - b.w, b.x));
  if (mode === 'layered') return;
  const solid = ws.filter((b) => !b.bg);
  const pins = solid.filter((b) => b.pin);
  const lead = solid.filter((b) => !b.pin && moved.includes(b.id)).sort((a, b) => a.y - b.y || a.x - b.x);
  const others = solid.filter((b) => !b.pin && !moved.includes(b.id)).sort((a, b) => a.y - b.y || a.x - b.x);
  const placed: Box[] = [...pins];
  const below = (w: Box) => {
    let hit: Box | undefined;
    while ((hit = placed.find((p) => overlap(w, p)))) w.y = hit.y + hit.h;
  };
  for (const f of lead) {
    if (mode === 'packed') {
      // float the moved box up as far as the boxes above it allow
      const above = [...others.filter((o) => o.y + o.h <= f.y), ...placed];
      while (f.y > 0 && !above.some((p) => overlap({ ...f, y: f.y - 1 }, p))) f.y--;
    }
    below(f);
    placed.push(f);
  }
  for (const w of others) {
    if (mode === 'packed') w.y = 0;
    below(w);
    placed.push(w);
  }
}

/** gravity layout (packed), kept for callers of the old name */
export function settleList(ws: Box[], fixedId?: string) {
  arrangeList(ws, 'packed', fixedId ? [fixedId] : []);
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
  plot: [8, 10], text: [8, 3], kpi: [4, 4], table: [12, 9], crosstab: [8, 8], filter: [5, 10], image: [6, 6], section: [12, 12],
};

/** tiles copied with Ctrl+C (any page, any dashboard of this session) */
let clipboard: Widget[] = [];

class Dash {
  doc = $state<DashDoc>(blankDoc());
  page = $state(0);
  /** selected widget ids; the last one is the primary (its properties are shown) */
  selection = $state<string[]>([]);
  edit = $state(true);
  dirty = $state(false);
  maxed = $state<string | null>(null);
  list = $state.raw<DashEntry[]>([]);
  busy = $state(false);
  private past = $state.raw<string[]>([]);
  private future = $state.raw<string[]>([]);

  get selected(): string | null {
    return this.selection.length ? this.selection[this.selection.length - 1] : null;
  }
  set selected(id: string | null) {
    this.selection = id ? [id] : [];
  }
  /** add or remove a widget from the selection (shift/ctrl-click) */
  toggleSelect(id: string) {
    this.selection = this.selection.includes(id) ? this.selection.filter((s) => s !== id) : [...this.selection, id];
  }
  isSelected(id: string) {
    return this.selection.includes(id);
  }
  get layout(): Layout {
    return this.cur.layout ?? 'free';
  }

  get cur(): Page {
    return this.doc.pages[Math.min(this.page, this.doc.pages.length - 1)];
  }

  widget(id: string | null): Widget | undefined {
    return id ? this.cur.widgets.find((w) => w.id === id) : undefined;
  }

  // -------------------------------------------------------------- history
  private snap() {
    this.past = [...this.past.slice(-59), JSON.stringify({ doc: this.doc, page: this.page })];
    this.future = [];
    this.dirty = true;
  }
  get canUndo() {
    return this.past.length > 0;
  }
  get canRedo() {
    return this.future.length > 0;
  }
  /** several changes as one undo step */
  asOne<T>(change: () => T): T {
    const before = this.past;
    const now = JSON.stringify({ doc: this.doc, page: this.page });
    const r = change();
    if (this.past !== before) this.past = [...before.slice(-59), now];
    return r;
  }
  undo() {
    const s = this.past.at(-1);
    if (!s) return;
    this.past = this.past.slice(0, -1);
    this.future = [...this.future, JSON.stringify({ doc: this.doc, page: this.page })];
    const v = JSON.parse(s);
    this.doc = v.doc;
    this.page = v.page;
    data.setCalc(this.doc.calc ?? []);
  }
  redo() {
    const s = this.future.at(-1);
    if (!s) return;
    this.future = this.future.slice(0, -1);
    this.past = [...this.past, JSON.stringify({ doc: this.doc, page: this.page })];
    const v = JSON.parse(s);
    this.doc = v.doc;
    this.page = v.page;
    data.setCalc(this.doc.calc ?? []);
  }

  // -------------------------------------------------------------- layout
  /** first free spot for a w x h box, scanning rows top-down (sections are backgrounds) */
  freeSpot(w: number, h: number, section = false): [number, number] {
    const ws = this.cur.widgets.filter((o) => section || o.kind !== 'section');
    if (this.layout === 'layered' && !section) {
      // stack new tiles below the content, so they never land on top of others by surprise
      return [0, Math.max(0, ...ws.map((o) => o.y + o.h))];
    }
    for (let y = 0; y < 400; y++)
      for (let x = 0; x <= COLS - w; x++) {
        const box = { x, y, w, h } as Widget;
        if (!ws.some((o) => overlap(box, o))) return [x, y];
      }
    return [0, Math.max(0, ...ws.map((o) => o.y + o.h))];
  }

  /** resolve overlaps after the `moved` widgets were placed, by the page's layout mode */
  settle(...moved: string[]) {
    const boxes = this.cur.widgets.map(boxOf);
    arrangeList(boxes, this.layout, moved);
    const by = new Map(boxes.map((b) => [b.id, b]));
    for (const w of this.cur.widgets) {
      const b = by.get(w.id)!;
      if (b.x !== w.x) w.x = b.x;
      if (b.y !== w.y) w.y = b.y;
    }
  }

  /** where every widget would sit if `targets` were dropped where they are (live preview while dragging) */
  preview(targets: Box[]): Map<string, Box> {
    const t = new Map(targets.map((b) => [b.id, b]));
    const boxes: Box[] = this.cur.widgets.map((o) => ({ ...boxOf(o), ...(t.get(o.id) ?? {}) }));
    arrangeList(boxes, this.layout, targets.map((b) => b.id));
    return new Map(boxes.map((b) => [b.id, b]));
  }

  place(id: string, x: number, y: number, w?: number, h?: number) {
    this.placeMany([{ id, x, y, w: w ?? this.widget(id)?.w ?? 2, h: h ?? this.widget(id)?.h ?? 2 }]);
  }

  /** move / resize several widgets at once (a group drag, align, nudge) as one undo step */
  placeMany(boxes: Box[]) {
    const changes: [Widget, Box][] = [];
    for (const b of boxes) {
      const wd = this.widget(b.id);
      if (!wd) continue;
      const nw = Math.max(1, Math.min(COLS, b.w));
      const nh = Math.max(1, Math.min(120, b.h));
      const nb = { id: b.id, x: Math.max(0, Math.min(COLS - nw, b.x)), y: Math.max(0, b.y), w: nw, h: nh };
      if (nb.x !== wd.x || nb.y !== wd.y || nb.w !== wd.w || nb.h !== wd.h) changes.push([wd, nb]);
    }
    if (!changes.length) return;
    this.snap();
    for (const [wd, nb] of changes) Object.assign(wd, { x: nb.x, y: nb.y, w: nb.w, h: nb.h });
    this.settle(...changes.map(([wd]) => wd.id));
  }

  /** move (or with `resize`, grow) the selection by whole cells: arrow keys */
  nudge(dx: number, dy: number, resize = false) {
    const ws = this.selection.map((id) => this.widget(id)).filter((w): w is Widget => !!w && !w.locked);
    if (!ws.length) return;
    if (!resize) {
      // the group stops as a whole at the page edge
      dx = Math.max(-Math.min(...ws.map((w) => w.x)), Math.min(COLS - Math.max(...ws.map((w) => w.x + w.w)), dx));
      dy = Math.max(-Math.min(...ws.map((w) => w.y)), dy);
      if (!dx && !dy) return;
    }
    this.placeMany(ws.map((w) => (resize ? { id: w.id, x: w.x, y: w.y, w: w.w + dx, h: w.h + dy } : { id: w.id, x: w.x + dx, y: w.y + dy, w: w.w, h: w.h })));
  }

  /** align the selection to its outermost edge, or match the primary's size */
  align(how: 'left' | 'right' | 'top' | 'bottom' | 'width' | 'height' | 'size' | 'hspread') {
    const ws = this.selection.map((id) => this.widget(id)).filter((w): w is Widget => !!w);
    if (ws.length < 2) return;
    const ref = ws[ws.length - 1];
    const l = Math.min(...ws.map((w) => w.x)), r = Math.max(...ws.map((w) => w.x + w.w));
    const t = Math.min(...ws.map((w) => w.y)), b = Math.max(...ws.map((w) => w.y + w.h));
    let out: Box[] = ws.map((w) => ({ id: w.id, x: w.x, y: w.y, w: w.w, h: w.h }));
    if (how === 'left') out = out.map((o) => ({ ...o, x: l }));
    if (how === 'right') out = out.map((o) => ({ ...o, x: r - o.w }));
    if (how === 'top') out = out.map((o) => ({ ...o, y: t }));
    if (how === 'bottom') out = out.map((o) => ({ ...o, y: b - o.h }));
    if (how === 'width' || how === 'size') out = out.map((o) => ({ ...o, w: ref.w }));
    if (how === 'height' || how === 'size') out = out.map((o) => ({ ...o, h: ref.h }));
    if (how === 'hspread') {
      // side by side across the span of the selection, equal widths, top-aligned
      const order = out.slice().sort((a, c) => a.x - c.x);
      const span = r - l, each = Math.max(1, Math.floor(span / order.length));
      out = order.map((o, i) => ({ ...o, x: l + i * each, w: i === order.length - 1 ? span - each * (order.length - 1) : each, y: t }));
    }
    this.placeMany(out);
  }

  /** lay the page's tiles out in reading order as a grid of `cols` equal columns */
  tile(cols: number) {
    const ws = this.cur.widgets.filter((w) => w.kind !== 'section' && !w.locked).sort((a, b) => a.y - b.y || a.x - b.x);
    if (!ws.length) return;
    const each = Math.floor(COLS / cols);
    let y = 0;
    const out: Box[] = [];
    for (let i = 0; i < ws.length; i += cols) {
      const row = ws.slice(i, i + cols);
      const rh = Math.max(...row.map((w) => w.h));
      row.forEach((w, k) => out.push({ id: w.id, x: k * each, y, w: k === row.length - 1 && row.length === cols ? COLS - each * (cols - 1) : each, h: rh }));
      y += rh;
    }
    this.placeMany(out);
  }

  /** pack the page once (float everything up), whatever its layout mode */
  tidy() {
    this.snap();
    const boxes = this.cur.widgets.map(boxOf);
    arrangeList(boxes, 'packed');
    const by = new Map(boxes.map((b) => [b.id, b]));
    for (const w of this.cur.widgets) Object.assign(w, { x: by.get(w.id)!.x, y: by.get(w.id)!.y });
  }

  /** page settings: name, layout mode, fit to window */
  setPage(patch: Partial<Pick<Page, 'name' | 'layout' | 'fit'>>) {
    this.snap();
    Object.assign(this.cur, patch);
    if (patch.layout === 'free') delete this.cur.layout;
    if (patch.fit === false) delete this.cur.fit;
    if (patch.layout && patch.layout !== 'layered') this.settle();
  }

  /** front-to-back order on layered pages */
  order(id: string, where: 'front' | 'back') {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    const zs = this.cur.widgets.filter((w) => w.id !== id).map((w) => w.z ?? 0);
    wd.z = where === 'front' ? Math.max(0, ...zs) + 1 : Math.min(0, ...zs) - 1;
  }

  // ------------------------------------------------------------- widgets
  add(w: Omit<Widget, 'id' | 'x' | 'y' | 'w' | 'h'> & Partial<Pick<Widget, 'w' | 'h'>>): Widget {
    this.snap();
    const [dw, dh] = SIZE[w.kind];
    const ww = w.w ?? dw, hh = w.h ?? dh;
    const [x, y] = this.freeSpot(ww, hh, w.kind === 'section');
    const wd: Widget = { ...w, id: uid(), x, y, w: ww, h: hh };
    if (this.layout === 'layered' && w.kind !== 'section') wd.z = Math.max(0, ...this.cur.widgets.map((o) => o.z ?? 0)) + 1;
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

  /** a page heading: large text without a card */
  addHeading() {
    return this.add({ kind: 'text', text: '# Page title\nA line about what this page shows.', frame: 'none', hideTitle: true, w: 16, h: 3, opts: { size: 'l' } });
  }

  /** a live sentence: values computed from a dataset, kept up to date with the filters */
  addDynamicText() {
    const ds = data.metas.find((m) => m.id === 'wells')?.id ?? data.metas[0]?.id;
    return this.add({ kind: 'text', dataset: ds, text: '**{{count()}}** wells in view, **{{sum(cum_oil)}}** produced in total.', frame: 'flat', hideTitle: true, w: 10, h: 2 });
  }

  addKind(kind: WidgetKind) {
    const ds = data.metas.find((m) => m.id === 'production')?.id ?? data.metas[0]?.id;
    if (kind === 'text') return this.add({ kind, text: '## Heading\nNotes about this page.' });
    if (kind === 'image') return this.add({ kind, title: 'Image', hideTitle: true, frame: 'none' });
    if (kind === 'section') return this.add({ kind, title: 'Section', frame: 'flat' });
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
      ...(v.where?.length ? { where: structuredClone(v.where) } : {}), origin: `app:${source.app}/${source.sample ?? source.path ?? ''}/${v.id}`,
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
    if (patch.w !== undefined || patch.h !== undefined || patch.locked === false) this.settle(id);
  }

  /** the same change to several widgets, one undo step */
  updateMany(ids: string[], patch: Partial<Widget>) {
    const ws = ids.map((id) => this.widget(id)).filter((w): w is Widget => !!w);
    if (!ws.length) return;
    this.snap();
    for (const w of ws) Object.assign(w, patch);
    if (patch.locked === false || patch.locked === undefined) this.settle(...ws.map((w) => w.id));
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
  setDoc(patch: Partial<Pick<DashDoc, 'name' | 'description' | 'palette' | 'semantic' | 'colors'>>) {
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
    this.selection = this.selection.filter((id) => !!this.widget(id));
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
    const o: Record<string, unknown> = { ...(wd.opts ?? {}), [key]: value };
    if (value === undefined) delete o[key];
    wd.opts = o;
  }

  /** a custom plot's spec; the columns it reads become its `fields` binding (one undo step) */
  setSpec(id: string, spec: Spec) {
    const wd = this.widget(id);
    if (!wd) return;
    this.snap();
    wd.opts = { ...(wd.opts ?? {}), spec };
    wd.bind = { ...(wd.bind ?? {}), fields: specFields(spec) };
  }

  remove(id: string) {
    this.removeMany([id]);
  }

  removeMany(ids: string[]) {
    if (!ids.length) return;
    this.snap();
    this.cur.widgets = this.cur.widgets.filter((w) => !ids.includes(w.id));
    this.selection = this.selection.filter((s) => !ids.includes(s));
    if (this.maxed && ids.includes(this.maxed)) this.maxed = null;
    if (this.layout === 'packed') this.settle();
  }

  duplicate(id: string) {
    if (this.isSelected(id) && this.selection.length > 1) {
      this.copy();
      this.paste();
      return;
    }
    this.selected = id;
    this.copy();
    this.paste();
  }

  /** copy the selected tiles (Ctrl+C) */
  copy() {
    clipboard = this.selection.map((id) => this.widget(id)).filter((w): w is Widget => !!w).map((w) => structuredClone($state.snapshot(w)) as Widget);
  }
  get canPaste() {
    return clipboard.length > 0;
  }

  /** paste the copied tiles (Ctrl+V) at the first free spot, keeping their arrangement */
  paste() {
    if (!clipboard.length) return;
    const l = Math.min(...clipboard.map((w) => w.x)), t = Math.min(...clipboard.map((w) => w.y));
    const bw = Math.max(...clipboard.map((w) => w.x + w.w)) - l, bh = Math.max(...clipboard.map((w) => w.y + w.h)) - t;
    this.snap();
    const [x, y] = this.freeSpot(Math.min(COLS, bw), bh, clipboard.every((w) => w.kind === 'section'));
    const z0 = Math.max(0, ...this.cur.widgets.map((o) => o.z ?? 0));
    const made = clipboard.map((w, i) => ({ ...structuredClone(w), id: uid(), x: x + w.x - l, y: y + w.y - t, locked: undefined, ...(this.layout === 'layered' ? { z: z0 + 1 + i } : {}) }));
    this.cur.widgets.push(...made);
    this.selection = made.map((w) => w.id);
    this.settle(...made.map((w) => w.id));
  }

  /** move tiles to another page (first free spot there) */
  moveToPage(ids: string[], page: number) {
    const to = this.doc.pages[page];
    if (!to || to === this.cur) return;
    this.snap();
    const moving = this.cur.widgets.filter((w) => ids.includes(w.id));
    this.cur.widgets = this.cur.widgets.filter((w) => !ids.includes(w.id));
    const bottom = Math.max(0, ...to.widgets.map((w) => w.y + w.h));
    const t = Math.min(...moving.map((w) => w.y));
    for (const w of moving) to.widgets.push({ ...w, y: bottom + w.y - t });
    this.selection = [];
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

  /** the document's sources with the imported files it uses now; a file that could not be
   *  opened stays listed as long as a tile needs it */
  private withFiles(doc: DashDoc): Source[] | undefined {
    const apps = (doc.sources ?? []).filter((s) => s.app !== 'file');
    const text = JSON.stringify({ ...doc, sources: undefined, missingSources: undefined });
    const uses = (id?: string) => !!id && text.includes(JSON.stringify(id));
    const files: Source[] = data.metas.filter((m) => m.source === 'import' && m.path && uses(m.id)).map((m) => ({ app: 'file', path: m.path, id: m.id, name: m.name }));
    const lost = (doc.sources ?? []).filter((s) => s.app === 'file' && uses(s.id) && !files.some((f) => f.id === s.id));
    const all = [...apps, ...files, ...lost];
    return all.length ? all : undefined;
  }

  async save(name?: string) {
    const doc = this.snapshot();
    doc.sources = this.withFiles(doc);
    delete doc.missingSources;
    if (name) doc.name = name;
    const id = name && name !== this.doc.name ? undefined : doc.id;
    const r = await call<{ id: string }>('dashboard_save', { doc, id });
    this.doc.id = r.id;
    this.doc.sources = doc.sources;
    if (name) this.doc.name = name;
    this.dirty = false;
    await this.refreshList();
    return r.id;
  }
}

export const dash = new Dash();
