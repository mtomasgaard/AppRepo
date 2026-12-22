/**
 * Offer a web sub-app's data and visuals to the DashAtlas dashboard of the host window.
 *
 * Copy this file into the sub-app (it has no imports) and call it once at start:
 *
 *   import { defineDashSource } from './dashSource.js';
 *   defineDashSource({
 *     info: () => ({ samples: [{ id: 'current', name: 'Open project' }] }),
 *     manifest: ({ sample }) => ({
 *       datasets: [{ id: 'pvt_table', name: 'PVT table', rows: p.length, columns: [
 *         { name: 'pressure', kind: 'num', unit: 'bar' }, { name: 'fluid', kind: 'cat', labels: ['Oil', 'Gas'] }] }],
 *       visuals: [{ id: 'bo', name: 'Bo vs pressure', plot: 'line', dataset: 'pvt_table', bind: { x: 'pressure', y: ['bo'] }, w: 12, h: 9 }],
 *     }),
 *     columns: ({ dataset, columns }) => ({ pressure: Float32Array, fluid: Uint8Array ... }),
 *   });
 *
 * The host (C#: WebViewSource.Create) then calls window.dashSource(method, params). Typed arrays travel as they are;
 * category columns are codes into `labels` (Uint8Array with 255, Int16Array or Int32Array with -1 for missing), dates are
 * ms since 1970 in a Float64Array, NaN is missing. Dataset ids are shared by all apps: start them with your app's name.
 *
 * @typedef {Record<string, any>} Params
 * @typedef {{ info?: (p: Params) => any, manifest: (p: Params) => any,
 *   columns: (p: { dataset: string, columns: string[] } & Params) => Record<string, ArrayLike<number>> | Promise<Record<string, ArrayLike<number>>> }} DashSource
 */

/** @param {DashSource} source */
export function defineDashSource(source) {
  const calls = {
    dash_info: async (p) => (source.info ? source.info(p) : { samples: [{ id: 'current', name: document.title || 'Current' }] }),
    dash_manifest: async (p) => source.manifest(p),
    dash_columns: async (p) => {
      const got = await source.columns(/** @type {any} */ (p));
      return { columns: Object.fromEntries(p.columns.map((n) => [n, encode(got[n], n)])) };
    },
  };
  /** @type {any} */ (globalThis).dashSource = async (method, params) => {
    const t0 = performance.now();
    try {
      if (!calls[method]) throw new Error(`no method ${method}`);
      const result = await calls[method](params ?? {});
      return JSON.stringify({ ok: true, ms: Math.round(performance.now() - t0), result });
    } catch (e) {
      return JSON.stringify({ ok: false, error: { kind: 'user', message: String(e?.message ?? e), trace: e?.stack ?? null } });
    }
  };
}

function encode(values, name) {
  if (!values) throw new Error(`column ${name} has no values`);
  const type = values.constructor?.name;
  const dtype = { Float32Array: 'f4', Float64Array: 'f8', Int32Array: 'i4', Int16Array: 'i2', Uint8Array: 'u1' }[type];
  const a = dtype ? values : Float64Array.from(values, (v) => (v == null ? NaN : v)); // a plain list of numbers works too
  const bytes = new Uint8Array(a.buffer, a.byteOffset, a.byteLength);
  let b64;
  if (bytes.toBase64) b64 = bytes.toBase64();
  else {
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    b64 = btoa(s);
  }
  return { $nd: { dtype: dtype ?? 'f8', shape: [a.length], b64 } };
}
