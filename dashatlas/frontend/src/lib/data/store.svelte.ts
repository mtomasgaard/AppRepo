/**
 * The client-side data engine: dataset metadata, lazily loaded columns (typed arrays),
 * calculated columns, shared filters and the global marking.
 *
 *   await data.ensure('logs', ['PHIE', 'PERM']);
 *   const phi = data.col('logs', 'PHIE');            // Column | undefined
 *   const rows = data.rows('logs');                   // Int32Array of rows passing the filters
 *   const marked = data.markedMask('logs');           // Uint8Array | null
 *
 * Filters are Spotfire-like *shared* filters: a filter set on a column applies to every dataset
 * that has a column of that name and kind. So a well filter set on the header table also filters
 * logs, production and tops. Marking is one set of rows of one dataset. Other datasets see it
 * through a shared category column (well, by default). For example, wells marked on the map light
 * up their logs and their production.
 */
import { call } from '$lib/api/client';
import { app } from '$lib/state/app.svelte';
import { compile } from './expr';
import { readable, titlesOf } from './names';
import type { CalcDef, Column, ColumnMeta, DatasetMeta } from './types';

export type Filter =
  | { col: string; kind: 'range'; min: number; max: number; ds?: string }
  | { col: string; kind: 'set'; values: string[]; ds?: string };

interface Wire {
  rows: number;
  columns: Record<string, Float32Array | Float64Array | Uint8Array | Int16Array | Int32Array>;
}

/** Category columns preferred as the link between datasets for marking. */
const LINK_ORDER = ['well', 'realization', 'run', 'rocktype', 'sample'];

function fromWire(meta: ColumnMeta, arr: Wire['columns'][string]): Column {
  if (meta.kind === 'cat') {
    const n = arr.length;
    const codes = new Int32Array(n);
    const miss = arr instanceof Uint8Array ? 255 : -1;
    for (let i = 0; i < n; i++) codes[i] = arr[i] === miss ? -1 : arr[i];
    return { name: meta.name, title: meta.title ?? meta.name, kind: 'cat', unit: null, data: codes, labels: meta.labels ?? [], min: 0, max: (meta.labels?.length ?? 1) - 1 };
  }
  const data = arr instanceof Float32Array || arr instanceof Float64Array ? arr : Float64Array.from(arr);
  return {
    name: meta.name, title: meta.title ?? meta.name, kind: meta.kind, unit: meta.unit ?? null, data, labels: null,
    min: meta.min ?? Number.NaN, max: meta.max ?? Number.NaN,
  };
}

class DataStore {
  metas = $state.raw<DatasetMeta[]>([]);
  /** bumps whenever columns arrive or calculated columns change: read it to re-derive */
  version = $state(0);
  calc = $state.raw<CalcDef[]>([]);
  filters = $state.raw<Filter[]>([]);
  marking = $state.raw<{ ds: string; mask: Uint8Array; count: number } | null>(null);
  loading = $state(0);
  error = $state<string | null>(null);

  private cols = new Map<string, Map<string, Column>>();
  private inflight = new Map<string, Promise<void>>();
  private calcErr = new Map<string, string>();
  private maskCache = new Map<string, { key: string; rows: Int32Array }>();
  private whereCache = new Map<string, Int32Array>();
  private markCache = new Map<string, { mk: object; v: number; mask: Uint8Array | null }>();

  async refresh(): Promise<void> {
    const metas = await call<DatasetMeta[]>('datasets');
    for (const m of metas) {
      const t = titlesOf(m.columns);
      for (const c of m.columns) c.title = t.get(c.name)!;
    }
    this.metas = metas;
    // drop columns of datasets that changed (re-imported) - keep the rest
    for (const id of [...this.cols.keys()]) if (!this.metas.some((m) => m.id === id)) this.cols.delete(id);
    app.generation++;
  }

  /** a dataset was read again: drop its columns so they load anew */
  forget(id: string) {
    this.cols.delete(id);
    if (this.marking?.ds === id) this.marking = null;
    this.version++;
  }

  meta(id: string | undefined | null): DatasetMeta | undefined {
    return id ? this.metas.find((m) => m.id === id) : undefined;
  }

  /** column metadata, calculated columns included */
  columns(id: string | undefined | null): ColumnMeta[] {
    const m = this.meta(id);
    if (!m) return [];
    const calc = this.calc
      .filter((c) => c.dataset === id)
      .map((c) => {
        const col = this.cols.get(id!)?.get(c.name);
        return { name: c.name, title: readable(c.name), kind: col?.kind ?? 'num', unit: null, labels: col?.labels ?? undefined, expr: c.expr } as ColumnMeta;
      });
    return [...m.columns, ...calc];
  }

  columnMeta(id: string, name: string): ColumnMeta | undefined {
    return this.columns(id).find((c) => c.name === name);
  }

  /** the name people read for a column; without a dataset, the first one that has it (filters are shared by name) */
  title(name: string, id?: string | null): string {
    const m = id ? this.meta(id) : this.metas.find((d) => d.columns.some((c) => c.name === name));
    return m?.columns.find((c) => c.name === name)?.title ?? readable(name);
  }

  calcError(id: string, name: string): string | undefined {
    return this.calcErr.get(`${id}\u0000${name}`);
  }

  /** load the named columns (and what calculated ones depend on); resolves when present */
  ensure(id: string, names: Iterable<string>): Promise<void> {
    const m = this.meta(id);
    if (!m) return Promise.resolve();
    const have = this.cols.get(id) ?? new Map<string, Column>();
    this.cols.set(id, have);
    const want = new Set<string>();
    const calcs: CalcDef[] = [];
    const visit = (n: string, depth = 0) => {
      if (depth > 8 || have.has(n)) return;
      const c = this.calc.find((d) => d.dataset === id && d.name === n);
      if (c) {
        calcs.push(c);
        try {
          for (const dep of compile(c.expr).deps) visit(dep, depth + 1);
        } catch {
          /* reported when it runs */
        }
      } else if (m.columns.some((cm) => cm.name === n)) want.add(n);
    };
    for (const n of names) visit(n);
    const missing = [...want].filter((n) => !have.has(n));
    const key = `${id}\u0000${missing.sort().join('\u0000')}`;
    let p = missing.length ? this.inflight.get(key) : Promise.resolve();
    if (!p) {
      this.loading++;
      p = call<Wire>('dataset_columns', { id, columns: missing })
        .then((r) => {
          for (const n of missing) {
            const cm = m.columns.find((c) => c.name === n)!;
            have.set(n, fromWire(cm, r.columns[n]));
          }
        })
        .catch((e) => {
          this.error = (e as Error).message;
        })
        .finally(() => {
          this.inflight.delete(key);
          this.loading--;
        });
      this.inflight.set(key, p);
    }
    return p.then(() => {
      let changed = missing.length > 0;
      for (const c of calcs.reverse()) if (!have.has(c.name) && this.runCalc(id, c)) changed = true;
      if (changed) this.version++;
    });
  }

  private runCalc(id: string, c: CalcDef): boolean {
    const have = this.cols.get(id)!;
    const k = `${id}\u0000${c.name}`;
    try {
      const comp = compile(c.expr);
      have.set(c.name, comp.run(have, this.meta(id)!.rows, c.name));
      this.calcErr.delete(k);
      return true;
    } catch (e) {
      this.calcErr.set(k, (e as Error).message);
      return false;
    }
  }

  setCalc(defs: CalcDef[]) {
    for (const old of this.calc) this.cols.get(old.dataset)?.delete(old.name);
    this.calc = defs;
    this.calcErr.clear();
    this.version++;
  }

  col(id: string | undefined | null, name: string | undefined | null): Column | undefined {
    if (!id || !name) return undefined;
    void this.version;
    return this.cols.get(id)?.get(name);
  }

  // ------------------------------------------------------------------ filters
  /** filters that apply to dataset `id` (shared by column name and kind) */
  filtersFor(id: string): Filter[] {
    const cols = this.meta(id)?.columns ?? [];
    return this.filters.filter((f) => {
      const c = cols.find((cm) => cm.name === f.col) ?? this.calc.find((d) => d.dataset === id && d.name === f.col);
      if (!c) return false;
      const kind = 'kind' in c ? (c as ColumnMeta).kind : 'num';
      return f.kind === 'set' ? kind === 'cat' : kind !== 'cat';
    });
  }

  /** columns the filters of `id` read (load them before asking for rows) */
  filterColumns(id: string): string[] {
    return this.filtersFor(id).map((f) => f.col);
  }

  /** rows of `id` that pass every applicable filter (all rows when none apply) */
  rows(id: string): Int32Array {
    void this.version;
    const fs = this.filtersFor(id);
    const key = JSON.stringify(fs) + '|' + this.version;
    const hit = this.maskCache.get(id);
    if (hit && hit.key === key) return hit.rows;
    const rows = this.pass(id, fs);
    this.maskCache.set(id, { key, rows });
    return rows;
  }

  /** a tile's own filters (`where`) that apply to dataset `id`: those on a column it has */
  whereFor(id: string, where: Filter[] | undefined): Filter[] {
    if (!where?.length) return [];
    const cols = this.meta(id)?.columns ?? [];
    return where.filter((f) => cols.some((c) => c.name === f.col) || this.calc.some((d) => d.dataset === id && d.name === f.col));
  }

  /**
   * The filter that keeps a tile to one case (a simulation run) when it does not tell cases apart, so that runs are never added
   * together: the first case the shared filters leave. None when a role or option names the case column, or the tile filters it.
   */
  oneCase(id: string | undefined, uses: unknown, where: Filter[] | undefined): Filter | null {
    const m = id ? this.meta(id) : undefined;
    const col = m?.case;
    const labels = m?.columns.find((c) => c.name === col)?.labels;
    if (!m || !col || !labels || labels.length < 2) return null;
    if (where?.some((f) => f.col === col) || JSON.stringify(uses ?? null).includes(JSON.stringify(col))) return null;
    const shared = this.filtersFor(m.id).flatMap((f) => (f.col === col && f.kind === 'set' ? [f.values] : []));
    const left = labels.find((l) => shared.every((v) => v.includes(l)));
    return left === undefined ? null : { col, kind: 'set', values: [left] };
  }

  /** rows of `id` that pass the shared filters and a tile's own filters (`where`) */
  rowsWhere(id: string, where: Filter[] | undefined): Int32Array {
    const own = this.whereFor(id, where);
    if (!own.length) return this.rows(id);
    void this.version;
    const fs = [...this.filtersFor(id), ...own];
    const key = id + '|' + JSON.stringify(fs) + '|' + this.version;
    const hit = this.whereCache.get(key);
    if (hit) return hit;
    const rows = this.pass(id, fs);
    if (this.whereCache.size > 64) this.whereCache.clear();
    this.whereCache.set(key, rows);
    return rows;
  }

  /** rows of `id` passing filters `fs` */
  private pass(id: string, fs: Filter[]): Int32Array {
    const m = this.meta(id);
    if (!m) return new Int32Array(0);
    const n = m.rows;
    const keep = new Uint8Array(n).fill(1);
    for (const f of fs) {
      const c = this.cols.get(id)?.get(f.col);
      if (!c) continue; // not loaded yet: ensure() will bump version
      const d = c.data;
      if (f.kind === 'range') {
        for (let i = 0; i < n; i++) {
          const v = d[i];
          if (!(v >= f.min && v <= f.max)) keep[i] = 0;
        }
      } else {
        const ok = new Uint8Array((c.labels?.length ?? 0) + 1);
        const want = new Set(f.values);
        c.labels?.forEach((l, k) => (ok[k] = want.has(l) ? 1 : 0));
        for (let i = 0; i < n; i++) if (d[i] < 0 || !ok[d[i]]) keep[i] = 0;
      }
    }
    let cnt = 0;
    for (let i = 0; i < n; i++) cnt += keep[i];
    const rows = new Int32Array(cnt);
    for (let i = 0, k = 0; i < n; i++) if (keep[i]) rows[k++] = i;
    return rows;
  }

  setFilter(f: Filter | null, col?: string) {
    const name = f?.col ?? col;
    this.filters = [...this.filters.filter((x) => x.col !== name), ...(f ? [f] : [])];
  }

  clearFilters() {
    this.filters = [];
  }

  // ------------------------------------------------------------------ marking
  /** the category column linking `id` to the marked dataset, if any */
  linkColumn(id: string, other: string): string | null {
    const a = this.meta(id)?.columns.filter((c) => c.kind === 'cat').map((c) => c.name) ?? [];
    const b = new Set(this.meta(other)?.columns.filter((c) => c.kind === 'cat').map((c) => c.name) ?? []);
    const common = a.filter((n) => b.has(n));
    return LINK_ORDER.find((n) => common.includes(n)) ?? null;
  }

  /** [dataset, column] pairs to load so the marking can show in `id` (call ensure on them) */
  markingNeeds(id: string): [string, string][] {
    const mk = this.marking;
    if (!mk || mk.ds === id) return [];
    const link = this.linkColumn(id, mk.ds);
    return link ? [[mk.ds, link], [id, link]] : [];
  }

  /** per-row marked flags of `id`, or null when nothing of it is marked */
  markedMask(id: string): Uint8Array | null {
    void this.version;
    const mk = this.marking;
    if (!mk || !mk.count) return null;
    if (mk.ds === id) return mk.mask;
    const hit = this.markCache.get(id);
    if (hit && hit.mk === mk && hit.v === this.version) return hit.mask;
    const link = this.linkColumn(id, mk.ds);
    let mask: Uint8Array | null = null;
    const src = link ? this.cols.get(mk.ds)?.get(link) : undefined;
    const dst = link ? this.cols.get(id)?.get(link) : undefined;
    if (src && dst) {
      const marked = new Set<string>();
      for (let i = 0; i < mk.mask.length; i++) if (mk.mask[i] && src.data[i] >= 0) marked.add(src.labels![src.data[i]]);
      const okCode = dst.labels!.map((l) => marked.has(l));
      const m = new Uint8Array(dst.data.length);
      let any = false;
      for (let i = 0; i < m.length; i++) {
        const c = dst.data[i];
        if (c >= 0 && okCode[c]) {
          m[i] = 1;
          any = true;
        }
      }
      if (any) mask = m;
    }
    if (src && dst) this.markCache.set(id, { mk, v: this.version, mask });
    return mask;
  }

  /** labels of a category column among the marked rows (for "marked wells" lists) */
  markedLabels(col: string): string[] {
    const mk = this.marking;
    if (!mk) return [];
    const c = this.cols.get(mk.ds)?.get(col);
    if (!c || c.kind !== 'cat') return [];
    const s = new Set<string>();
    for (let i = 0; i < mk.mask.length; i++) if (mk.mask[i] && c.data[i] >= 0) s.add(c.labels![c.data[i]]);
    return [...s];
  }

  /** mark rows of `id` (Ctrl adds, Alt subtracts, otherwise replaces) */
  mark(id: string, rows: ArrayLike<number>, mode: 'replace' | 'add' | 'subtract' | 'toggle' = 'replace') {
    const n = this.meta(id)?.rows ?? 0;
    const base = this.marking && this.marking.ds === id && mode !== 'replace' ? this.marking.mask.slice() : new Uint8Array(n);
    for (let k = 0; k < rows.length; k++) {
      const i = rows[k];
      if (mode === 'subtract') base[i] = 0;
      else if (mode === 'toggle') base[i] = base[i] ? 0 : 1;
      else base[i] = 1;
    }
    let count = 0;
    for (let i = 0; i < n; i++) count += base[i];
    this.marking = count ? { ds: id, mask: base, count } : null;
    this.markCache.clear();
  }

  clearMarking() {
    this.marking = null;
    this.markCache.clear();
  }
}

export const data = new DataStore();

/** Mode for a pointer event: Ctrl/Cmd adds, Alt subtracts. */
export function markMode(e: { ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean; shiftKey?: boolean }) {
  return e.ctrlKey || e.metaKey || e.shiftKey ? 'add' : e.altKey ? 'subtract' : 'replace';
}
