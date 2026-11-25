/**
 * A list of API requests that load together (one per zone, ...): the kit's `createQuery`
 * for a variable number of calls. Same contract: re-runs when the serialised specs change,
 * latest wins, keeps the previous results while loading (`stale`), debounced.
 * `data` is aligned with the specs; it is replaced only when every call has succeeded -
 * or, with `settle: true`, when every call has finished: items that failed with a user error
 * are null in `data` and carry their error in `itemErrors` (e.g. "no wells in this zone").
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type { QuerySpec } from '$lib/api/query.svelte';

export interface MultiQuery<T> {
  readonly data: T[] | undefined;
  readonly loading: boolean;
  readonly stale: boolean;
  readonly error: ApiCallError | null;
  /** settle mode: per-item user errors aligned with `data` */
  readonly itemErrors: (ApiCallError | null)[];
  refetch(): void;
}

export function createMultiQuery<T>(
  specs: () => QuerySpec[] | null | undefined | false,
  { debounceMs = 200, settle = false }: { debounceMs?: number; settle?: boolean } = {},
): MultiQuery<T> {
  let data = $state.raw<T[] | undefined>(undefined);
  let itemErrors = $state.raw<(ApiCallError | null)[]>([]);
  let loading = $state(false);
  let error = $state.raw<ApiCallError | null>(null);
  let tick = $state(0);
  let seq = 0;
  let lastKey: string | null = null;
  let first = true;

  $effect(() => {
    const s = specs();
    void tick;
    if (!s) {
      seq++;
      lastKey = null;
      loading = false;
      return;
    }
    const key = JSON.stringify(s) + '\u0000' + tick;
    if (key === lastKey) return;
    lastKey = key;
    const id = ++seq;
    const plain: QuerySpec[] = JSON.parse(JSON.stringify(s));
    loading = true;
    let started = false;
    const run = async () => {
      started = true;
      try {
        let out: (T | null)[];
        let errs: (ApiCallError | null)[] = [];
        if (settle) {
          const res = await Promise.allSettled(plain.map((q) => call<T>(q.method, q.params ?? {})));
          out = res.map((r) => (r.status === 'fulfilled' ? r.value : null));
          errs = res.map((r, i) => (r.status === 'rejected' ? toApiError(r.reason, plain[i].method) : null));
          // an internal error is a bug worth showing; user errors are per-item explanations
          const bad = errs.find((e) => e && e.kind !== 'user');
          if (bad) throw bad;
        } else {
          out = await Promise.all(plain.map((q) => call<T>(q.method, q.params ?? {})));
        }
        if (id !== seq) return;
        data = out as T[];
        itemErrors = errs;
        error = null;
      } catch (e) {
        if (id !== seq) return;
        error = toApiError(e, plain[0]?.method ?? '');
      } finally {
        if (id === seq) loading = false;
      }
    };
    const timer = setTimeout(run, first ? 0 : debounceMs);
    first = false;
    return () => {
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
    get itemErrors() {
      return itemErrors;
    },
    refetch() {
      tick++;
    },
  };
}
