/**
 * Reactive API query for Svelte 5 runes.
 *
 *   const hist = createQuery<Histogram>(() => ({
 *     method: 'histogram',
 *     params: { curve: curve, filter: filterState.value },
 *   }));
 *   // hist.data / hist.loading / hist.error / hist.stale / hist.refetch()
 *
 * - Re-runs whenever anything the spec function reads changes (deep: params are
 *   serialised, so mutating a nested array counts) and only when the serialised
 *   request actually differs - or another project was opened.
 * - Latest wins: responses of superseded requests are dropped, and at most one request per
 *   query is in flight - a newer one waits for it and only the newest waits (coalescing).
 * - Keeps the previous `data` while a new request is loading (`stale` is true then),
 *   so charts hold their frame at reduced opacity instead of flashing.
 * - Rapid input changes are debounced (`debounceMs`, default 120 ms; the first
 *   request is sent immediately).
 * - Return `null`/`false` from the spec to pause (nothing is fetched; data is kept).
 *
 * Must be called during component initialisation (it owns an $effect).
 * `data` is stored with $state.raw: never mutate it, it is not deeply reactive.
 */
import { call, toApiError, type ApiCallError } from './client';
import { project } from '$lib/state/project.svelte';
import { PERF } from '$lib/perf';

export interface QuerySpec {
  method: string;
  params?: object;
}

export interface Query<T> {
  /** last successful result (kept while refetching and after an error) */
  readonly data: T | undefined;
  /** a request is in flight (or debouncing) */
  readonly loading: boolean;
  /** loading while older data is shown - fade the chart, do not replace it */
  readonly stale: boolean;
  /** error of the latest request, cleared by the next success */
  readonly error: ApiCallError | null;
  /** round-trip time of the last successful request, ms */
  readonly ms: number | null;
  /** re-send the current request (bypasses the "unchanged" check) */
  refetch(): void;
}

/** counters for the UI benchmark (tests/e2e/perf.mjs): requests sent, answers dropped as superseded */
export const queryStats = { sent: 0, superseded: 0 };

export interface QueryOptions {
  debounceMs?: number;
}

export function createQuery<T>(
  spec: () => QuerySpec | null | undefined | false,
  { debounceMs = PERF.queryDebounceMs }: QueryOptions = {},
): Query<T> {
  let data = $state.raw<T | undefined>(undefined);
  let loading = $state(false);
  let error = $state.raw<ApiCallError | null>(null);
  let ms = $state<number | null>(null);
  let tick = $state(0);

  let seq = 0;
  let lastKey: string | null = null;
  let lastTick = 0;
  let first = true;
  /** one request in flight per query: a newer one waits for it (only the latest waits) */
  let inflight = false;
  let queued: { id: number; run: () => void } | null = null;

  $effect(() => {
    const s = spec();
    const t = tick;
    if (!s) {
      seq++; // drop anything in flight
      lastKey = null;
      loading = false;
      return;
    }
    // the project generation is part of the request identity: opening another project
    // re-sends every query, including those whose params happen to be unchanged
    const key = project.generation + '\u0000' + s.method + '\u0000' + JSON.stringify(s.params ?? {});
    if (key === lastKey && t === lastTick) return;
    lastKey = key;
    lastTick = t;
    const id = ++seq;
    const params = JSON.parse(JSON.stringify(s.params ?? {})); // plain snapshot of proxies
    loading = true;
    let started = false;
    const run = async () => {
      if (inflight) {
        // Coalesce: while an answer is outstanding, keep only the newest request and send it
        // when that answer is in. A drag of 40 pointer moves then costs 2 - 3 engine calls,
        // not 40 queued behind each other (every one of them computed).
        queued = { id, run };
        return;
      }
      started = true;
      inflight = true;
      queryStats.sent++;
      const t0 = performance.now();
      try {
        const result = await call<T>(s.method, params);
        if (id !== seq) {
          queryStats.superseded++;
          return;
        }
        data = result;
        error = null;
        ms = Math.round(performance.now() - t0);
      } catch (e) {
        if (id !== seq) {
          queryStats.superseded++;
          return;
        }
        error = toApiError(e, s.method);
      } finally {
        inflight = false;
        if (id === seq) loading = false;
        const next = queued;
        queued = null;
        if (next && next.id === seq) next.run();
      }
    };
    const delay = first ? 0 : debounceMs;
    first = false;
    const timer = setTimeout(run, delay);
    return () => {
      // A request still waiting out its debounce is cancelled; forget its key so the
      // next run schedules it again even if the request is unchanged.
      if (!started) {
        clearTimeout(timer);
        if (lastKey === key) lastKey = null;
      }
    };
  });

  return {
    get data() {
      return data;
    },
    get loading() {
      return loading;
    },
    get stale() {
      return loading && data !== undefined;
    },
    get error() {
      return error;
    },
    get ms() {
      return ms;
    },
    refetch() {
      tick++;
    },
  };
}
