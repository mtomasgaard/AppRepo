/**
 * Well-correlation helpers: well ordering, the datum each well is hung on, and per-well zone
 * extents. Depths are TVDSS (positive down); a flattened display plots `tvdss - datum`.
 */
import type { WellInfo, WellLogs, ZoneInterval } from '$lib/api/types';
import type { WellOrder } from './store.svelte';

/** Datum keys: 'tvdss' (none), 'zone:<name>' (zone top), 'pick:<name>' (well pick). */
export function datumLabel(key: string): string {
  if (key === 'tvdss') return 'TVDSS (no flattening)';
  const [kind, ...rest] = key.split(':');
  const name = rest.join(':');
  return kind === 'zone' ? `Top ${name}` : `Pick ${name}`;
}

/** Shallowest top of a zone in a well (first penetration), TVDSS. */
function zoneTop(ivs: ZoneInterval[], zone: string): number | null {
  let best: number | null = null;
  for (const iv of ivs) if (iv.zone === zone) best = best === null ? Math.min(iv.topTvdss, iv.baseTvdss) : Math.min(best, iv.topTvdss, iv.baseTvdss);
  return best;
}

/** TVDSS of a datum key in one well, or null when the well lacks it. */
export function datumDepth(key: string, logs: WellLogs): number | null {
  if (key === 'tvdss') return 0;
  const [kind, ...rest] = key.split(':');
  const name = rest.join(':');
  if (kind === 'zone') return zoneTop(logs.zoneIntervals, name);
  const t = logs.tops.find((tp) => tp.name === name);
  return t?.tvdss ?? null;
}

/** Every zone top and pick a well has, as datum keys -> TVDSS. */
function references(logs: WellLogs): Map<string, number> {
  const out = new Map<string, number>();
  for (const iv of logs.zoneIntervals) {
    const k = `zone:${iv.zone}`;
    const top = Math.min(iv.topTvdss, iv.baseTvdss);
    if (!out.has(k) || top < out.get(k)!) out.set(k, top);
  }
  for (const t of logs.tops) if (t.tvdss != null && !out.has(`pick:${t.name}`)) out.set(`pick:${t.name}`, t.tvdss);
  return out;
}

export interface Hang {
  /** TVDSS the well is hung on (0 when not flattening) */
  datum: number;
  /** datum missing in this well: position inferred from another reference */
  inferred: boolean;
  /** explanation for inferred hangs */
  note: string | null;
}

/**
 * Where each well hangs. A well lacking the datum is hung by the reference (another zone
 * top or pick) it shares with the most wells that do have the datum, using the mean
 * datum-minus-reference offset of those wells (an isochore assumption). Without any shared
 * reference it is hung at the mean datum depth of the other wells, i.e. effectively in TVDSS.
 */
export function hangWells(key: string, data: Map<string, WellLogs>): Map<string, Hang> {
  const out = new Map<string, Hang>();
  if (key === 'tvdss') {
    for (const w of data.keys()) out.set(w, { datum: 0, inferred: false, note: null });
    return out;
  }
  const refs = new Map<string, Map<string, number>>();
  const have = new Map<string, number>();
  for (const [w, d] of data) {
    refs.set(w, references(d));
    const z = datumDepth(key, d);
    if (z != null) have.set(w, z);
  }
  const meanDatum = have.size ? [...have.values()].reduce((a, b) => a + b, 0) / have.size : 0;
  for (const [w] of data) {
    const z = have.get(w);
    if (z != null) {
      out.set(w, { datum: z, inferred: false, note: null });
      continue;
    }
    let best: { ref: string; datum: number; n: number } | null = null;
    for (const [ref, depth] of refs.get(w)!) {
      if (ref === key) continue;
      const offs: number[] = [];
      for (const [o, oz] of have) {
        const r = refs.get(o)!.get(ref);
        if (r != null) offs.push(oz - r);
      }
      if (offs.length && (!best || offs.length > best.n)) {
        best = { ref, datum: offs.reduce((a, b) => a + b, 0) / offs.length + depth, n: offs.length };
      }
    }
    if (best) {
      out.set(w, {
        datum: best.datum,
        inferred: true,
        note: `${datumLabel(key)} not in this well: hung from ${datumLabel(best.ref).toLowerCase()} using the mean offset in ${best.n} well${best.n === 1 ? '' : 's'}`,
      });
    } else {
      out.set(w, {
        datum: meanDatum,
        inferred: true,
        note: `${datumLabel(key)} not in this well and no shared reference: shown at its TVDSS`,
      });
    }
  }
  return out;
}

/** Order wells for display. `distance` measures from the first well of `names`. */
export function orderWells(names: string[], order: WellOrder, info: (n: string) => WellInfo | undefined, anchor?: string | null): string[] {
  // wells without a location (null x / y) sort last
  const w = names.map((n) => ({ n, i: info(n), x: info(n)?.x ?? Infinity, y: info(n)?.y ?? -Infinity })).filter((x) => x.i);
  if (order === 'easting') w.sort((a, b) => a.x - b.x);
  else if (order === 'northing') w.sort((a, b) => b.y - a.y);
  else if (order === 'distance') {
    const a0 = (anchor && w.find((x) => x.n === anchor)) || w[0];
    if (a0) {
      const d = (x: (typeof w)[number]) => (x === a0 ? 0 : Number.isFinite(Math.hypot(x.x - a0.x, x.y - a0.y)) ? Math.hypot(x.x - a0.x, x.y - a0.y) : Infinity);
      w.sort((a, b) => d(a) - d(b));
    }
  }
  return w.map((x) => x.n);
}

/** Zone extent (shallowest top, deepest base) of each zone in a well, TVDSS. */
export function zoneExtents(ivs: ZoneInterval[]): Map<string, [number, number]> {
  const out = new Map<string, [number, number]>();
  for (const iv of ivs) {
    const a = Math.min(iv.topTvdss, iv.baseTvdss);
    const b = Math.max(iv.topTvdss, iv.baseTvdss);
    const cur = out.get(iv.zone);
    out.set(iv.zone, cur ? [Math.min(cur[0], a), Math.max(cur[1], b)] : [a, b]);
  }
  return out;
}
