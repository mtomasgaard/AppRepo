/**
 * The MARKING shared by every view: a transient selection of samples made in one display
 * (a value range on a histogram, a lasso on a crossplot or the map, wells picked in 3D, a depth
 * interval in the log viewer) that all displays highlight. Concept: docs/linked-views.md.
 *
 *   import { marking, brushMode } from '$lib/state/marking.svelte';
 *
 *   marking.active                      // is anything marked?
 *   marking.runsOf('A-4')               // marked MD runs of a well: flat [start, end, ...] (lib/link/runs.ts)
 *   marking.well('A-4')                 // counts of that well: nMarked, nPass, mdMarked ...
 *   marking.totals                      // { nMarked, nWells, mdMarked, nPass, mdPass } | null
 *   marking.keepFilter(filter.value)    // the filter narrowed to the marked samples: pass it to any
 *                                       // analysis endpoint to get that analysis for the marked subset
 *
 *   // making a selection (one group per place; groups intersect):
 *   marking.brush('range:PHIT', { kind: 'range', curve: 'PHIT', min: 0.25 }, brushMode(event));
 *   const live = marking.beginBrush('xy:PHIT|KLOGH', brushMode(event));   // while dragging
 *   live.update(clause); ... live.end(clause);                            // end(null) = cancelled
 *   marking.toggleWell('A-4'); marking.clearGroup(key); marking.clear(); marking.toggleInvert();
 *
 *   // making it durable (each can be undone with marking.undo()):
 *   marking.keepOnly(); marking.exclude(); await marking.excludeAsIntervals('reason');
 *
 * The marking never changes a statistic: it is evaluated inside the global filter, and only the
 * three actions above turn it into something the analyses use. Reset on every project load.
 */
import type { Filter } from '$lib/api/types';
import type { MarkClause, MarkedWell, MarkGroup, Marking, MarkingIntervals, SelectionRule } from '$lib/api/types.marking';
import type { Exclusion } from '$lib/api/types.quality';
import { createQuery, type Query } from '$lib/api/query.svelte';
import { PERF } from '$lib/perf';
import { fmt } from '$lib/charts/fmt';
import { filter } from './filter.svelte';
import { project } from './project.svelte';
import { quality } from './quality.svelte';

/** plain brush replaces that place's selection, Shift adds to it, Alt subtracts from it */
export type BrushMode = 'replace' | 'add' | 'subtract';

export function brushMode(e: { shiftKey: boolean; altKey: boolean }): BrushMode {
  return e.altKey ? 'subtract' : e.shiftKey ? 'add' : 'replace';
}

/** group keys used by more than one view */
export const WELLS_KEY = 'wells';
export const MAP_KEY = 'map';
export const DEPTH_KEY = 'depth';
export const rangeKey = (curve: string) => `range:${curve}`;
export const xyKey = (x: string, y: string) => `xy:${x}|${y}`;
export const codesKey = (curve: string) => `codes:${curve}`;

/** Marked runs are turned into this many exclude-intervals at most; beyond it a filter rule is the right tool. */
export const MAX_EXCLUDE_INTERVALS = 400;
/** while a brush is being dragged the marking is updated at most this often, ms */
const LIVE_MS = PERF.brushLiveMs;

export interface LiveBrush {
  /** the brush as it is now (throttled) */
  update(clause: MarkClause): void;
  /** final shape; null = cancelled, the selection is put back as it was */
  end(clause: MarkClause | null): void;
}

interface UndoStep {
  /** what was done, e.g. "Kept only PHIT 0.25 – 0.36" */
  text: string;
  restore: () => void | Promise<unknown>;
}

function compose(base: MarkGroup | undefined, key: string, clause: MarkClause, mode: BrushMode): MarkGroup {
  if (mode === 'replace' || !base) {
    return mode === 'subtract' ? { key, include: [], exclude: [clause] } : { key, include: [clause], exclude: [] };
  }
  if (mode === 'add') return { key, include: [...base.include, clause], exclude: base.exclude };
  return { key, include: base.include, exclude: [...base.exclude, clause] };
}

const num = (v: number) => fmt.num(v);

/** A clause in a few words, e.g. "PHIT 0.25 – 0.36", "lasso on KLOGH × PHIT", "3 wells". */
export function describeClause(c: MarkClause): string {
  switch (c.kind) {
    case 'range': {
      const lo = c.min ?? null;
      const hi = c.max ?? null;
      if (lo !== null && hi !== null) return `${c.curve} ${num(lo)} – ${num(hi)}`;
      return lo !== null ? `${c.curve} ≥ ${num(lo)}` : `${c.curve} ≤ ${num(hi!)}`;
    }
    case 'polygon': {
      if (c.x === 'X' && c.y === 'Y') return 'map area';
      // the area's extent on each axis says which part of the crossplot it is (UX-27)
      const xs = c.points.map((p) => p[0]);
      const ys = c.points.map((p) => p[1]);
      return `${c.x} ${num(Math.min(...xs))}–${num(Math.max(...xs))} × ${c.y} ${num(Math.min(...ys))}–${num(Math.max(...ys))}`;
    }
    case 'wells':
      return c.wells.length === 1 ? c.wells[0] : fmt.plural(c.wells.length, 'well');
    case 'zones':
      return c.zones.length === 1 ? c.zones[0] : fmt.plural(c.zones.length, 'zone');
    case 'codes': {
      const info = project.curve(c.curve);
      const names = c.codes.map((code) => info?.codes.find((k) => k.code === code)?.name ?? String(code));
      return `${c.curve}: ${names.length <= 3 ? names.join(', ') : fmt.plural(names.length, 'code')}`;
    }
    case 'intervals': {
      if (c.intervals.length === 1) {
        const iv = c.intervals[0];
        return `${iv.well} ${fmt.int(iv.mdMin)} – ${fmt.int(iv.mdMax)} m`;
      }
      return fmt.plural(c.intervals.length, 'depth interval');
    }
  }
}

/** A group in a few words for its chip. */
export function describeGroup(g: MarkGroup): string {
  let text: string;
  if (g.include.length === 1) text = describeClause(g.include[0]);
  else if (g.include.length === 0) text = 'everything';
  else {
    const first = g.include[0];
    const same = g.include.every((c) => c.kind === first.kind);
    if (same && first.kind === 'range') text = `${first.curve}: ${g.include.length} ranges`;
    else if (same && first.kind === 'polygon')
      text = first.x === 'X' && first.y === 'Y' ? `${g.include.length} map areas` : `${g.include.length} areas on ${first.y} × ${first.x}`;
    else text = `${describeClause(first)} + ${g.include.length - 1} more`;
  }
  if (g.exclude.length) text += ` except ${g.exclude.length === 1 ? describeClause(g.exclude[0]) : `${g.exclude.length} parts`}`;
  return text;
}

class MarkingState {
  /** one group per place a brush was made, in the order they were made */
  groups = $state.raw<MarkGroup[]>([]);
  /** the selection is flipped inside the filter */
  invert = $state(false);
  /** the last conversion (keep only / exclude / exclude as intervals), for Undo */
  lastAction = $state.raw<UndoStep | null>(null);
  /** a conversion is being saved */
  busy = $state(false);
  /** why the last conversion was refused */
  notice = $state<string | null>(null);

  #query: Query<MarkingIntervals> | null = null;

  active = $derived(this.groups.length > 0);

  /** the Marking to send to the API; null when nothing is marked */
  value = $derived.by<Marking | null>(() => {
    if (!this.groups.length) return null;
    const m: Marking = { groups: this.groups };
    if (this.invert) m.invert = true;
    return m;
  });

  /** a filter rule the user points at in the filter bar: the map draws its areas */
  previewRule = $state.raw<SelectionRule | null>(null);

  /** what is marked, in words (for rule labels and the status text) */
  label = $derived.by(() => {
    const parts = this.groups.map(describeGroup);
    return (this.invert ? 'not: ' : '') + parts.join(' · ');
  });

  constructor() {
    // the one shared evaluation of the marking: exact runs per well under the global filter
    $effect.root(() => {
      this.#query = createQuery<MarkingIntervals>(
        () =>
          this.value && project.summary && project.has('marking_intervals')
            ? { method: 'marking_intervals', params: { marking: this.value, filter: filter.value } }
            : null,
        { debounceMs: PERF.markingDebounceMs },
      );
    });
  }

  /** marked runs and counts per well; undefined when nothing is marked or not computed yet */
  get intervals(): MarkingIntervals | undefined {
    return this.active ? this.#query?.data : undefined;
  }
  /** a newer marking is being evaluated (displays keep their frame meanwhile) */
  get stale(): boolean {
    return this.active && !!this.#query?.loading;
  }
  get error() {
    return this.active ? (this.#query?.error ?? null) : null;
  }

  #byWell = $derived(new Map((this.intervals?.wells ?? []).map((w) => [w.name, w])));

  well(name: string): MarkedWell | undefined {
    return this.#byWell.get(name);
  }
  /** marked MD runs of a well, flat [start0, end0, ...]; null when it has none */
  runsOf(name: string): Float64Array | null {
    const w = this.#byWell.get(name);
    return w && w.nRuns ? w.runs : null;
  }
  get totals() {
    const d = this.intervals;
    return d ? { nMarked: d.nMarked, nWells: d.nWells, mdMarked: d.mdMarked, nPass: d.nPass, mdPass: d.mdPass, nRuns: d.nRuns } : null;
  }

  group(key: string): MarkGroup | undefined {
    return this.groups.find((g) => g.key === key);
  }

  /** `f` narrowed to the marked samples (unchanged when nothing is marked). */
  keepFilter(f: Filter): Filter {
    const m = this.value;
    return m ? { ...f, selections: [...(f.selections ?? []), { mode: 'keep', marking: m }] } : f;
  }

  // ------------------------------------------------------------- selecting
  #setGroup(key: string, g: MarkGroup | null | undefined) {
    const rest = this.groups.filter((x) => x.key !== key);
    const at = this.groups.findIndex((x) => x.key === key);
    if (g && (g.include.length || g.exclude.length)) {
      if (at >= 0) this.groups = this.groups.map((x) => (x.key === key ? g : x));
      else this.groups = [...rest, g];
    } else this.groups = rest;
    if (!this.groups.length) this.invert = false;
    this.notice = null;
  }

  /** One finished brush. */
  brush(key: string, clause: MarkClause, mode: BrushMode = 'replace') {
    this.#setGroup(key, compose(this.group(key), key, clause, mode));
  }

  /** brushes being dragged: Escape cancels them (UX-14) */
  #live = new Set<() => void>();
  /** Cancel the brushes being dragged (their groups return to what they were); false if none. */
  cancelLive(): boolean {
    if (!this.#live.size) return false;
    for (const cancel of [...this.#live]) cancel();
    return true;
  }

  /** A brush being dragged: the marking follows it (throttled) until `end`. */
  beginBrush(key: string, mode: BrushMode = 'replace'): LiveBrush {
    const original = this.group(key);
    let last = 0;
    let cancelled = false;
    let pending: MarkClause | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const apply = (c: MarkClause) => {
      last = performance.now();
      this.#setGroup(key, compose(original, key, c, mode));
    };
    const flush = () => {
      timer = undefined;
      if (pending) apply(pending);
      pending = null;
    };
    const cancel = () => {
      cancelled = true;
      clearTimeout(timer);
      timer = undefined;
      pending = null;
      this.#live.delete(cancel);
      this.#setGroup(key, original);
    };
    this.#live.add(cancel);
    return {
      update: (c) => {
        if (cancelled) return;
        pending = c;
        if (timer === undefined) timer = setTimeout(flush, Math.max(0, LIVE_MS - (performance.now() - last)));
      },
      end: (c) => {
        if (cancelled) return;
        this.#live.delete(cancel);
        clearTimeout(timer);
        timer = undefined;
        pending = null;
        if (c) apply(c);
        else this.#setGroup(key, original);
      },
    };
  }

  /** Add / remove a well from the marking (Shift-click on the map, in 3D). */
  toggleWell(name: string) {
    const g = this.group(WELLS_KEY);
    const cur = g?.include.flatMap((c) => (c.kind === 'wells' ? c.wells : [])) ?? [];
    const next = cur.includes(name) ? cur.filter((w) => w !== name) : [...cur, name];
    this.setWells(next);
  }
  /** Replace the marked wells (lasso in 3D); `mode` combines with those already picked. */
  setWells(names: string[], mode: BrushMode = 'replace') {
    const cur = this.group(WELLS_KEY)?.include.flatMap((c) => (c.kind === 'wells' ? c.wells : [])) ?? [];
    const next =
      mode === 'add' ? [...new Set([...cur, ...names])] : mode === 'subtract' ? cur.filter((w) => !names.includes(w)) : [...new Set(names)];
    this.#setGroup(WELLS_KEY, next.length ? { key: WELLS_KEY, include: [{ kind: 'wells', wells: next }], exclude: [] } : null);
  }
  /** wells picked one by one or by lasso in 3D (not: wells that merely contain marked samples) */
  get pickedWells(): string[] {
    return this.group(WELLS_KEY)?.include.flatMap((c) => (c.kind === 'wells' ? c.wells : [])) ?? [];
  }

  clearGroup(key: string) {
    if (this.group(key)) this.#setGroup(key, null);
  }
  clear() {
    this.groups = [];
    this.invert = false;
    this.notice = null;
  }
  toggleInvert() {
    if (this.active) this.invert = !this.invert;
  }
  /** Replace the whole marking (tests, undo). */
  set(m: Marking | null) {
    this.groups = (m?.groups ?? []).filter((g) => g.include.length || g.exclude.length);
    this.invert = !!m?.invert && this.groups.length > 0;
  }

  // ------------------------------------------------------- making it durable
  /** the marking is nothing but picked wells: it maps onto the filter's well selection */
  #wellsOnly(): string[] | null {
    if (this.invert || this.groups.length !== 1) return null;
    const g = this.groups[0];
    if (g.exclude.length || !g.include.length || !g.include.every((c) => c.kind === 'wells')) return null;
    return [...new Set(g.include.flatMap((c) => (c.kind === 'wells' ? c.wells : [])))];
  }

  #consume(text: string, extra?: () => void | Promise<unknown>) {
    const m = this.value;
    const before = { wells: filter.wells, selections: filter.selections };
    this.lastAction = {
      text,
      restore: async () => {
        filter.wells = before.wells;
        filter.selections = before.selections;
        await extra?.();
        this.set(m);
      },
    };
    this.clear();
  }

  #toFilter(mode: SelectionRule['mode']) {
    const m = this.value;
    if (!m) return;
    // name what is kept: the wells it lies in (UX-27)
    const nw = this.intervals?.wells.filter((w) => w.nMarked > 0).length;
    const label = this.label + (nw ? ` (${fmt.plural(nw, 'well')})` : '');
    const names = this.#wellsOnly();
    const all = (project.summary?.wells ?? []).map((w) => w.name);
    const verb = mode === 'keep' ? 'Kept only' : 'Excluded';
    this.#consume(`${verb} ${label}`);
    if (names) {
      const cur = filter.wells ?? all;
      const pick = new Set(names);
      const next = cur.filter((w) => pick.has(w) === (mode === 'keep'));
      filter.wells = next.length === all.length ? null : next;
    } else {
      filter.selections = [...filter.selections, { mode, marking: m, label }];
    }
  }

  /** Narrow the global filter to the marked samples. */
  keepOnly() {
    this.#toFilter('keep');
  }
  /** Remove the marked samples from the global filter. */
  exclude() {
    this.#toFilter('exclude');
  }

  /** number of exclude-intervals `excludeAsIntervals` would create */
  get nIntervals(): number {
    return this.intervals?.nRuns ?? 0;
  }

  /**
   * Turn the marked runs into manual exclude-intervals (all curves) with a reason, saved with
   * the project. Resolves false - with `notice` set - when that is not possible.
   */
  async excludeAsIntervals(reason: string): Promise<boolean> {
    const d = this.intervals;
    if (!d || this.stale) {
      this.notice = 'The marking is still being evaluated - try again in a moment.';
      return false;
    }
    if (!quality.available) {
      this.notice = 'Exclude-intervals are not available in this session.';
      return false;
    }
    const added: Exclusion[] = [];
    for (const w of d.wells) {
      for (let i = 0; i < w.runs.length; i += 2) {
        if (w.runs[i + 1] > w.runs[i]) added.push({ well: w.name, mdMin: w.runs[i], mdMax: w.runs[i + 1], reason, curves: [] });
      }
    }
    if (!added.length) {
      this.notice = 'Nothing is marked.';
      return false;
    }
    if (added.length > MAX_EXCLUDE_INTERVALS) {
      this.notice = `This marking is ${fmt.int(added.length)} separate stretches of hole. Exclude-intervals are meant for stretches you can name: use Exclude (a filter rule) for scattered samples.`;
      return false;
    }
    const before = quality.exclusions;
    const label = this.label;
    this.busy = true;
    try {
      const ok = await quality.setExclusions([...before, ...added]);
      if (!ok) {
        this.notice = quality.error?.message ?? 'The exclusions could not be saved.';
        return false;
      }
      this.#consume(`Excluded ${fmt.plural(added.length, 'interval')} (${label})`, () => quality.setExclusions(before));
      return true;
    } finally {
      this.busy = false;
    }
  }

  /** Take back the last conversion: the filter / exclusions and the marking return as they were. */
  async undo() {
    const step = this.lastAction;
    if (!step) return;
    this.lastAction = null;
    this.busy = true;
    try {
      await step.restore();
    } finally {
      this.busy = false;
    }
  }

  /** forget everything (another project was opened) */
  reset() {
    this.clear();
    this.lastAction = null;
  }
}

export const marking = new MarkingState();
project.onLoad(() => marking.reset());
