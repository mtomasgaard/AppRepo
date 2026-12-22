/**
 * Transport to the engine: `window.pywebview.api.call(method, paramsJson)`.
 *
 * The same bridge object is provided by pywebview in the desktop app (Python host) and by the
 * Playwright harness (tests/e2e) in tests. In the Windows C# host (WebView2) there is no
 * pywebview: calls go as `chrome.webview.postMessage({id, method, params})` and come back as
 * `{id, body}` messages (see webview2Bridge) - the same envelopes, the same UI. It returns a Promise of a JSON *string*:
 *   {"ok":true,"ms":..,"result":..}  or  {"ok":false,"error":{kind,message,trace}}
 *
 * Binary arrays (`{"$nd":{dtype,shape,b64}}`) are decoded into typed arrays while
 * parsing. In WebView2 large arrays do not pass through the JSON at all: they come beside it in a shared
 * buffer and `$nd` holds their place there (`at`, in bytes) in the stead of `b64`. Every decoded array carries its shape as an extra `shape` property
 * (row-major, flat data): use `shapeOf(arr)` to read it, e.g. a [nrow, ncol] grid
 * is `arr[i * ncol + j]`. NaN inside float arrays means "missing".
 */

export type NumArray = Float32Array | Float64Array | Int32Array | Int16Array | Uint8Array | Uint32Array;

export type ErrorKind = 'user' | 'internal' | 'protocol' | 'transport';

/** A failed API call. `kind: 'user'` messages are written for the user; show them as-is. */
export class ApiCallError extends Error {
  readonly kind: ErrorKind;
  readonly trace: string | null;
  readonly method: string;
  constructor(kind: ErrorKind, message: string, trace: string | null = null, method = '') {
    super(message);
    this.name = 'ApiCallError';
    this.kind = kind;
    this.trace = trace;
    this.method = method;
  }
}

/** Normalise anything thrown into an ApiCallError (for catch blocks). */
export function toApiError(e: unknown, method = ''): ApiCallError {
  if (e instanceof ApiCallError) return e;
  const msg = e instanceof Error ? e.message : String(e);
  return new ApiCallError('transport', msg, e instanceof Error ? (e.stack ?? null) : null, method);
}

// ------------------------------------------------------------------ bridge
/** An envelope whose large arrays are in `buffer`; `release` gives the memory back to the host. */
export interface PackedReply {
  body: string;
  buffer: ArrayBuffer;
  release(): void;
}
interface Bridge {
  call(method: string, paramsJson: string): Promise<string | PackedReply>;
}
declare global {
  interface Window {
    pywebview?: { api?: Partial<Bridge> };
  }
}

interface WebView2 {
  postMessage(message: unknown): void;
  addEventListener(type: 'message', listener: (e: { data: unknown }) => void): void;
  addEventListener(type: 'sharedbufferreceived', listener: (e: { additionalData: unknown; getBuffer(): ArrayBuffer }) => void): void;
  releaseBuffer?(buffer: ArrayBuffer): void;
}
declare global {
  interface Window {
    chrome?: { webview?: WebView2 };
  }
}

/** Something the host says on its own account (PageBridge.Send): the open dashboard, the theme, new data. */
export interface HostEvent {
  event: string;
  id?: string;
  ids?: string[];
  value?: string;
}
let hostListener: ((e: HostEvent) => void) | null = null;
const early: HostEvent[] = [];
/** Listen to the host. Events that came before anyone listened are delivered first. */
export function onHostEvent(fn: (e: HostEvent) => void): void {
  hostListener = fn;
  early.splice(0).forEach(fn);
}

let wv2: Bridge | null = null;
/** The WebView2 host (DashAtlas.Wpf): request / response over postMessage, matched by id. */
function webview2Bridge(): Bridge | null {
  const wv = window.chrome?.webview;
  if (!wv) return null;
  if (wv2) return wv2;
  const waiting = new Map<number, (reply: string | PackedReply) => void>();
  let next = Math.floor(Math.random() * 1e9); // a page that is loaded again never takes an answer meant for the last one
  const take = (id: number | undefined) => {
    const done = typeof id === 'number' ? waiting.get(id) : undefined;
    if (done) waiting.delete(id!);
    return done;
  };
  wv.addEventListener('message', (e) => {
    const m = (typeof e.data === 'string' ? JSON.parse(e.data) : e.data) as { id?: number; body?: string } & Partial<HostEvent>;
    if (m && typeof m.event === 'string') {
      if (hostListener) hostListener(m as HostEvent);
      else early.push(m as HostEvent);
    } else take(m?.id)?.(m.body ?? '');
  });
  wv.addEventListener('sharedbufferreceived', (e) => {
    const m = e.additionalData as { id?: number; body?: string };
    const buffer = e.getBuffer();
    const release = () => wv.releaseBuffer?.(buffer);
    const done = take(m?.id);
    if (done) done({ body: m.body ?? '', buffer, release });
    else release();
  });
  wv2 = {
    call(method: string, paramsJson: string) {
      const id = next++;
      return new Promise<string | PackedReply>((resolve) => {
        waiting.set(id, resolve);
        wv.postMessage({ id, method, params: paramsJson });
      });
    },
  };
  return wv2;
}

function currentBridge(): Bridge | null {
  const api = window.pywebview?.api;
  if (api && typeof api.call === 'function') return api as Bridge;
  return webview2Bridge();
}

/** Which host answers: 'pywebview' (Python desktop and tests), 'webview2' (C# host) or null. */
export function bridgeKind(): 'pywebview' | 'webview2' | null {
  if (typeof window.pywebview?.api?.call === 'function') return 'pywebview';
  return window.chrome?.webview ? 'webview2' : null;
}

let bridgePromise: Promise<Bridge> | null = null;

/**
 * Resolves once the bridge exists. pywebview injects `window.pywebview.api` late and
 * fires `pywebviewready`; we listen for the event and also poll, because the event
 * can fire before we subscribe or the api object can appear after the event.
 */
export function bridgeReady(): Promise<Bridge> {
  if (bridgePromise) return bridgePromise;
  bridgePromise = new Promise((resolve) => {
    const found = currentBridge();
    if (found) return resolve(found);
    const check = () => {
      const b = currentBridge();
      if (!b) return;
      window.removeEventListener('pywebviewready', check);
      clearInterval(timer);
      resolve(b);
    };
    window.addEventListener('pywebviewready', check);
    const timer = setInterval(check, 50);
  });
  return bridgePromise;
}

// --------------------------------------------------------------- decoding
export type NdDtype = 'f4' | 'f8' | 'i4' | 'i2' | 'u1' | 'u4';
const CTORS = {
  f4: Float32Array,
  f8: Float64Array,
  i4: Int32Array,
  i2: Int16Array,
  u1: Uint8Array,
  u4: Uint32Array,
} as const;

type B64Decoder = (b64: string) => Uint8Array;
const fromBase64 = (Uint8Array as unknown as { fromBase64?: B64Decoder }).fromBase64;

function b64ToBytes(b64: string): Uint8Array {
  if (fromBase64) return fromBase64(b64); // native (Chromium 140+, Safari 18.2+)
  const bin = atob(b64);
  const n = bin.length;
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) out[i] = bin.charCodeAt(i);
  return out;
}

if (new Uint8Array(new Uint16Array([1]).buffer)[0] !== 1) {
  // Every platform pywebview runs on is little-endian; fail loudly rather than misread data.
  console.error('DashAtlas: big-endian platform - binary arrays would be decoded incorrectly');
}

interface Nd {
  dtype: NdDtype;
  shape: number[];
  b64?: string;
  at?: number;
}
/** Decode one `$nd` payload into a typed array with `.shape` attached. */
export function decodeNd(nd: Nd, buffer?: ArrayBuffer): NumArray {
  const Ctor = CTORS[nd.dtype];
  if (!Ctor) throw new ApiCallError('protocol', `unknown $nd dtype ${nd.dtype}`);
  let arr: NumArray;
  if (nd.at !== undefined) {
    if (!buffer) throw new ApiCallError('protocol', '$nd points into a buffer that did not come');
    // copied out: the shared memory is read-only and goes back to the host at once
    const n = nd.shape.reduce((a, b) => a * b, 1) * Ctor.BYTES_PER_ELEMENT;
    arr = new Ctor(buffer.slice(nd.at, nd.at + n));
  } else {
    const bytes = b64ToBytes(nd.b64 ?? '');
    // fresh buffer, offset 0 -> always aligned for the element size
    arr = new Ctor(bytes.buffer as ArrayBuffer, bytes.byteOffset, bytes.byteLength / Ctor.BYTES_PER_ELEMENT);
  }
  Object.defineProperty(arr, 'shape', { value: nd.shape, enumerable: false });
  return arr;
}

/** Shape of a decoded array (row-major); `[length]` for plain 1-D arrays. */
export function shapeOf(arr: ArrayLike<number>): number[] {
  return (arr as { shape?: number[] }).shape ?? [arr.length];
}

/** Parse a response envelope (exported for tests / the fake bridge). */
export function parseEnvelope(text: string, buffer?: ArrayBuffer): unknown {
  return JSON.parse(text, (_key, value: unknown) =>
    value !== null && typeof value === 'object' && '$nd' in value ? decodeNd((value as { $nd: Nd }).$nd, buffer) : value,
  );
}
function unpack(raw: string | PackedReply): unknown {
  if (typeof raw === 'string') return parseEnvelope(raw);
  try {
    return parseEnvelope(raw.body, raw.buffer);
  } finally {
    raw.release();
  }
}

// ------------------------------------------------------------- pending calls
/** Number of in-flight calls; read by the e2e harness to wait for idle. */
let pending = 0;
let failedCalls = 0;
const idleWaiters: (() => void)[] = [];
export function pendingCalls(): number {
  return pending;
}
export function failedCallCount(): number {
  return failedCalls;
}
/** Resolves when no API call is in flight (checked again after a short settle). */
export function whenIdle(settleMs = 150): Promise<void> {
  return new Promise((resolve) => {
    const tryResolve = () => {
      if (pending > 0) return void idleWaiters.push(tryResolve);
      setTimeout(() => (pending > 0 ? idleWaiters.push(tryResolve) : resolve()), settleMs);
    };
    tryResolve();
  });
}

// --------------------------------------------------------------------- call
export interface CallOptions {
  /**
   * false = not counted as pending: `whenIdle()` (the e2e harness's "the app has settled") does not
   * wait for it. For calls that are not app state - the assistant panel's long polls, which
   * would otherwise keep the app "busy" for as long as a conversation runs (lib/assistant).
   */
  track?: boolean;
}

/**
 * Call an API method. Resolves with the decoded `result`, rejects with ApiCallError.
 *
 *   const summary = await call<ProjectSummary>('project_summary');
 *   const logs = await call<WellLogs>('well_logs', { well: 'A-1', curves: ['GR'] });
 *   await call('assistant_poll', { after, waitMs: 300 }, { track: false });   // not app state
 */
export async function call<T = unknown>(method: string, params: object = {}, opts: CallOptions = {}): Promise<T> {
  const track = opts.track !== false;
  if (track) pending++;
  try {
    const bridge = await bridgeReady();
    let raw: string | PackedReply;
    try {
      raw = await bridge.call(method, JSON.stringify(params));
    } catch (e) {
      throw new ApiCallError('transport', `Bridge call failed: ${(e as Error)?.message ?? e}`, null, method);
    }
    let env: { ok: boolean; result?: unknown; error?: { kind: ErrorKind; message: string; trace: string | null } };
    try {
      env = unpack(raw) as typeof env;
    } catch (e) {
      throw new ApiCallError('protocol', `Malformed response from ${method}: ${(e as Error).message}`, null, method);
    }
    if (!env.ok) {
      const err = env.error ?? { kind: 'protocol' as ErrorKind, message: 'Unknown error', trace: null };
      throw new ApiCallError(err.kind, err.message, err.trace ?? null, method);
    }
    return env.result as T;
  } catch (e) {
    if (!(e instanceof ApiCallError) || e.kind !== 'user') failedCalls++;
    throw toApiError(e, method);
  } finally {
    if (track) {
      pending--;
      if (pending === 0) idleWaiters.splice(0).forEach((f) => f());
    }
  }
}
