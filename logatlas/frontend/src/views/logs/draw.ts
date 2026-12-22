/**
 * Canvas drawing for the single-well log plot. Everything is drawn in CSS px on one canvas:
 * one path per curve per track, lines broken at missing samples (never interpolated across
 * a gap), fills as ~10-15 % alpha areas, hairline grids with log decades on log tracks.
 */
import type { CurveInfo, TopInfo, ZoneInterval } from '$lib/api/types';
import { crisp, strokeGappedLine } from '$lib/charts/canvas';
import { interpolateLab } from 'd3-interpolate';
import { codeColor, curveColor, labelHalo, lithoColor, labelInk, withAlpha, type ChartTheme } from '$lib/charts/colors';
import { fmt } from '$lib/charts/fmt';
import type { DepthMap } from './axis';
import { GEOMETRY_ID, gridFractions, valueToFrac, type Track, type TrackCurve } from './tracks';

/** Log arrays as drawn: `depth` is the array driving the vertical axis (MD or TVDSS). */
export interface LogArrays {
  md: Float32Array;
  tvdss: Float32Array;
  zone: Int16Array;
  curves: Record<string, Float32Array>;
}

export interface PlacedTrack {
  track: Track;
  x: number;
  w: number;
}

export interface DepthScale {
  top: number;
  base: number;
  height: number;
}

export const yOf = (s: DepthScale) => {
  const k = s.height / (s.base - s.top || 1);
  return (d: number) => (d - s.top) * k;
};

/** Nice depth tick step for the visible span and pixel height (~1 major tick per 60 px). */
export function depthStep(s: DepthScale): { major: number; minor: number } {
  const span = Math.abs(s.base - s.top);
  const target = span / Math.max(1, s.height / 60);
  const p = 10 ** Math.floor(Math.log10(target));
  const m = target / p;
  const major = (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
  return { major, minor: major / 5 };
}

/** Index ranges of consecutive finite values (a missing sample breaks a run). */
function runs(n: number, ok: (i: number) => boolean): [number, number][] {
  const out: [number, number][] = [];
  let s = -1;
  for (let i = 0; i < n; i++) {
    if (ok(i)) {
      if (s < 0) s = i;
    } else if (s >= 0) {
      out.push([s, i - 1]);
      s = -1;
    }
  }
  if (s >= 0) out.push([s, n - 1]);
  return out;
}

export interface SingleDrawInput {
  ctx: CanvasRenderingContext2D;
  width: number;
  height: number;
  theme: ChartTheme;
  depthX: number;
  depthW: number;
  zoneX: number;
  zoneW: number;
  tracks: PlacedTrack[];
  scale: DepthScale;
  axis: 'md' | 'tvdss';
  data: LogArrays | null;
  intervals: ZoneInterval[];
  tops: TopInfo[];
  showPicks: boolean;
  zoneColor: (name: string) => string;
  curveInfo: (name: string) => CurveInfo | undefined;
  /** per-row: 1 passes the global filter, 0 fails (null = no dimming) */
  pass: Uint8Array | null;
  cutoffs: { curve: string; min?: number | null; max?: number | null }[];
  cursor: number | null;
  /** zone currently under the pointer in the zone track (outlined) */
  hoverZone: string | null;
  /** manual exclude-intervals of this well, already in screen space */
  exclusions: ExclusionMark[];
  /** depth range being selected (screen y): for a new exclusion, or to mark that interval */
  selection: [number, number] | null;
  selectionKind?: 'exclude' | 'mark';
  /** linked views: per row 1 = the sample is marked (null = nothing is marked) */
  marked?: Uint8Array | null;
  /** depth axis (identity, or broken into the kept zone intervals); `scale` is in its display units */
  map: DepthMap;
  /** per row: 0 = not shown (outside the selected zones); null = every row shown */
  rowKeep: Uint8Array | null;
}

export interface ExclusionMark {
  /** screen-y spans covered (several when a TVDSS axis folds the interval) */
  spans: [number, number][];
  /** ids of the tracks it greys out; null = every curve track (an all-curves exclusion) */
  trackIds: Set<string> | null;
  label: string;
  /** under the pointer: drawn a little stronger */
  hover: boolean;
}

/** Diagonal hatch used for excluded intervals (quiet: thin ink lines on a surface veil). */
export function hatch(ctx: CanvasRenderingContext2D, t: ChartTheme): CanvasPattern | string {
  const c = document.createElement('canvas');
  c.width = 8;
  c.height = 8;
  const g = c.getContext('2d');
  if (!g) return withAlpha(t.ink2, 0.2);
  g.strokeStyle = withAlpha(t.ink2, 0.55);
  g.lineWidth = 1;
  g.beginPath();
  g.moveTo(-2, 10);
  g.lineTo(10, -2);
  g.moveTo(-2, 2);
  g.lineTo(2, -2);
  g.moveTo(6, 10);
  g.lineTo(10, 6);
  g.stroke();
  return ctx.createPattern(c, 'repeat') ?? withAlpha(t.ink2, 0.2);
}

/** Grey out rows failing `mask` (0) between x0 and x1: one rectangle per run of failing rows. */
export function veilRows(ctx: CanvasRenderingContext2D, ys: Float32Array, mask: Uint8Array, x0: number, x1: number) {
  const n = ys.length;
  for (const [a, b] of runs(n, (i) => mask[i] === 0)) {
    const top = a > 0 ? (ys[a - 1] + ys[a]) / 2 : ys[a];
    const bot = b < n - 1 ? (ys[b] + ys[b + 1]) / 2 : ys[b];
    ctx.fillRect(x0, Math.min(top, bot), x1 - x0, Math.max(1, Math.abs(bot - top)));
  }
}

/**
 * Linked views: rows that are marked, as a band in the marking colour across x0..x1 with a
 * solid flag strip at its left edge (so a single marked sample still shows as a tick).
 */
export function markRows(ctx: CanvasRenderingContext2D, ys: Float32Array, mask: Uint8Array, x0: number, x1: number, t: ChartTheme) {
  const n = ys.length;
  for (const [a, b] of runs(n, (i) => mask[i] === 1 && Number.isFinite(ys[i]))) {
    const top = a > 0 && Number.isFinite(ys[a - 1]) ? (ys[a - 1] + ys[a]) / 2 : ys[a];
    const bot = b < n - 1 && Number.isFinite(ys[b + 1]) ? (ys[b] + ys[b + 1]) / 2 : ys[b];
    const y0 = Math.min(top, bot);
    const h = Math.max(1.5, Math.abs(bot - top));
    ctx.fillStyle = withAlpha(t.mark, t.mode === 'dark' ? 0.2 : 0.13);
    ctx.fillRect(x0, y0, x1 - x0, h);
    ctx.fillStyle = t.mark;
    ctx.fillRect(x0, y0, 4, h);
  }
}

export function drawSingle(p: SingleDrawInput) {
  const { ctx, height, theme: t, scale } = p;
  /** display coordinate -> px, and depth -> px (NaN for depths cut out of a broken axis) */
  const yu = yOf(scale);
  const y = (d: number) => yu(p.map.toU(d));
  const visible = p.map.visibleDepths(Math.min(scale.top, scale.base), Math.max(scale.top, scale.base));
  const depth = p.data ? (p.axis === 'md' ? p.data.md : p.data.tvdss) : null;
  const n = depth?.length ?? 0;
  const allX0 = p.zoneX;
  const allX1 = p.tracks.length ? p.tracks[p.tracks.length - 1].x + p.tracks[p.tracks.length - 1].w : p.zoneX + p.zoneW;

  // ---- depth grid across the curve tracks
  const step = depthStep(scale);
  ctx.lineWidth = 1;
  for (const [k, colour] of [
    [step.minor, withAlpha(t.grid, 0.55)],
    [step.major, t.grid],
  ] as const) {
    ctx.strokeStyle = colour;
    ctx.beginPath();
    for (const [lo, hi] of visible) {
      for (let d = Math.ceil(lo / k) * k; d <= hi; d += k) {
        const yy = crisp(y(d));
        for (const pt of p.tracks) {
          ctx.moveTo(pt.x, yy);
          ctx.lineTo(pt.x + pt.w, yy);
        }
      }
    }
    ctx.stroke();
  }

  // ---- vertical grid per curve track (log decades on log tracks)
  for (const pt of p.tracks) {
    if (pt.track.kind !== 'curves') continue;
    const g = gridFractions(pt.track.curves[0]);
    for (const [fr, colour] of [
      [g.minor, withAlpha(t.grid, 0.55)],
      [g.major, t.grid],
    ] as const) {
      ctx.strokeStyle = colour;
      ctx.beginPath();
      for (const f of fr) {
        const xx = crisp(pt.x + f * pt.w);
        ctx.moveTo(xx, 0);
        ctx.lineTo(xx, height);
      }
      ctx.stroke();
    }
  }

  // ---- depth track: primary axis labels with the other depth alongside
  for (const [lo, hi] of visible) drawDepthTrack(p, y, step.major, lo, hi);

  // ---- zone track
  ctx.save();
  ctx.beginPath();
  ctx.rect(p.zoneX, 0, p.zoneW, height);
  ctx.clip();
  const bands = p.intervals.flatMap((iv) =>
    p.map.pieces(p.axis === 'md' ? iv.topMd : iv.topTvdss, p.axis === 'md' ? iv.baseMd : iv.baseTvdss).map(([u0, u1]) => ({ iv, u0, u1 })),
  );
  for (const { iv, u0, u1 } of bands) {
    const a = yu(u0);
    const b = yu(u1);
    const y0 = Math.min(a, b);
    const h = Math.max(1, Math.abs(b - a));
    const fill = p.zoneColor(iv.zone);
    ctx.fillStyle = fill;
    ctx.fillRect(p.zoneX + 1, y0, p.zoneW - 2, h);
    if (p.hoverZone === iv.zone) {
      ctx.strokeStyle = t.ink;
      ctx.lineWidth = 2;
      ctx.strokeRect(p.zoneX + 2, y0 + 1, p.zoneW - 4, h - 2);
    }
    if (h >= 15) {
      // label centred in the visible part of the band
      const vy0 = Math.max(y0, 0);
      const vy1 = Math.min(y0 + h, height);
      if (vy1 - vy0 >= 15) {
        ctx.font = `500 11px ${t.fontFamily}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        haloText(ctx, ellipsize(ctx, iv.zone, p.zoneW - 10), p.zoneX + p.zoneW / 2, (vy0 + vy1) / 2, fill);
      }
    }
  }
  ctx.restore();

  // ---- curve / discrete tracks
  if (p.data && depth) {
    const ys = new Float32Array(n);
    for (let i = 0; i < n; i++) ys[i] = p.rowKeep && !p.rowKeep[i] ? NaN : y(depth[i]);
    for (const pt of p.tracks) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(pt.x, 0, pt.w, height);
      ctx.clip();
      if (pt.track.kind === 'discrete') drawDiscrete(ctx, pt, p.data, ys);
      else drawCurveTrack(ctx, pt, p.data, ys, height, t, p.curveInfo);
      ctx.restore();
    }

    // ---- samples failing the global filter: veil over the curve tracks
    if (p.pass && p.tracks.length) {
      ctx.fillStyle = withAlpha(t.surface, 0.72);
      // the geometry track is context (where the hole is steep), so it is never veiled
      const logTracks = p.tracks.filter((pt) => pt.track.id !== GEOMETRY_ID);
      if (logTracks.length) veilRows(ctx, ys, p.pass, logTracks[0].x, allX1);
    }
  }

  // ---- linked views: marked samples as bands over all the tracks
  if (p.marked && p.data && depth && p.tracks.length) {
    const ys = new Float32Array(n);
    for (let i = 0; i < n; i++) ys[i] = p.rowKeep && !p.rowKeep[i] ? NaN : y(depth[i]);
    markRows(ctx, ys, p.marked, p.tracks[0].x, allX1, t);
  }

  // ---- manual exclusions: hatched band over the affected tracks, reason as a small label
  if (p.exclusions.length) {
    const pat = hatch(ctx, t);
    for (const ex of p.exclusions) {
      const tr = p.tracks.filter((pt) => (ex.trackIds ? ex.trackIds.has(pt.track.id) : pt.track.id !== GEOMETRY_ID));
      if (!tr.length) continue;
      for (const [a, b] of ex.spans) {
        const y0 = Math.min(a, b);
        const h = Math.max(2, Math.abs(b - a));
        for (const pt of tr) {
          ctx.fillStyle = withAlpha(t.surface, ex.hover ? 0.45 : 0.6);
          ctx.fillRect(pt.x, y0, pt.w, h);
          ctx.fillStyle = pat;
          ctx.fillRect(pt.x, y0, pt.w, h);
        }
        ctx.strokeStyle = ex.hover ? t.ink : t.ink2;
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (const pt of tr) {
          ctx.moveTo(pt.x, crisp(y0));
          ctx.lineTo(pt.x + pt.w, crisp(y0));
          ctx.moveTo(pt.x, crisp(y0 + h));
          ctx.lineTo(pt.x + pt.w, crisp(y0 + h));
        }
        ctx.stroke();
      }
      // label in the first affected track, at the top of the first visible span
      const first = ex.spans
        .map(([a, b]) => [Math.min(a, b), Math.max(a, b)])
        .find(([a, b]) => b > 0 && a < height);
      if (first && ex.label) {
        const ly = Math.max(first[0], 0) + 9;
        if (ly < height - 4) {
          ctx.font = `500 10px ${t.fontFamily}`;
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          const txt = ellipsize(ctx, ex.label, Math.max(40, tr[0].w * Math.min(tr.length, 3) - 12));
          const w = ctx.measureText(txt).width + 8;
          ctx.fillStyle = withAlpha(t.surface, 0.92);
          ctx.fillRect(tr[0].x + 3, ly - 7, w, 14);
          ctx.fillStyle = t.ink;
          ctx.fillText(txt, tr[0].x + 7, ly);
        }
      }
    }
  }

  // ---- cutoffs from the global filter: thin reference lines in the matching tracks
  ctx.setLineDash([5, 3]);
  ctx.lineWidth = 1;
  ctx.strokeStyle = t.ink2;
  for (const pt of p.tracks) {
    if (pt.track.kind !== 'curves') continue;
    for (const tc of pt.track.curves) {
      const f = valueToFrac(tc);
      for (const c of p.cutoffs) {
        if (c.curve !== tc.curve) continue;
        for (const v of [c.min, c.max]) {
          if (v == null) continue;
          const fr = f(v);
          if (!(fr >= 0 && fr <= 1)) continue;
          const xx = crisp(pt.x + fr * pt.w);
          ctx.beginPath();
          ctx.moveTo(xx, 0);
          ctx.lineTo(xx, height);
          ctx.stroke();
          // the limit's value at the top of the line
          ctx.setLineDash([]);
          ctx.font = `10px ${t.fontFamily}`;
          ctx.textBaseline = 'top';
          const label = fmt.num(v) + (c.curve === 'INCL' ? '°' : '');
          const lw = ctx.measureText(label).width + 6;
          const right = xx + lw + 2 <= pt.x + pt.w;
          ctx.textAlign = right ? 'left' : 'right';
          ctx.fillStyle = withAlpha(t.surface, 0.9);
          ctx.fillRect(right ? xx + 1 : xx - lw - 1, 3, lw, 13);
          ctx.fillStyle = t.ink2;
          ctx.fillText(label, right ? xx + 4 : xx - 4, 4);
          ctx.setLineDash([5, 3]);
        }
      }
    }
  }
  ctx.setLineDash([]);

  // ---- depth selection: for a new exclusion (accent) or to mark the interval (marking colour)
  if (p.selection) {
    const [a, b] = p.selection;
    const x0 = p.tracks.length ? p.tracks[0].x : p.zoneX;
    const tone = p.selectionKind === 'mark' ? t.mark : t.accent;
    ctx.fillStyle = withAlpha(tone, 0.14);
    ctx.fillRect(x0, Math.min(a, b), allX1 - x0, Math.abs(b - a));
    ctx.strokeStyle = tone;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x0, Math.min(a, b));
    ctx.lineTo(allX1, Math.min(a, b));
    ctx.moveTo(x0, Math.max(a, b));
    ctx.lineTo(allX1, Math.max(a, b));
    ctx.stroke();
  }

  // ---- well picks: labelled lines across the tracks
  if (p.showPicks) drawPicks(p, y, allX0, allX1);

  // ---- cursor
  if (p.cursor !== null) {
    const yy = crisp(yu(p.cursor));
    ctx.strokeStyle = t.ink;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(p.depthX, yy);
    ctx.lineTo(allX1, yy);
    ctx.stroke();
  }

  // ---- breaks of a broken axis: "//" band with the skipped metres written in it
  for (const g of p.map.gaps()) {
    const a = yu(g.u0);
    const b = yu(g.u1);
    if (b < 0 || a > height) continue;
    const x0 = p.depthX;
    ctx.fillStyle = t.surface2;
    ctx.fillRect(x0, a, allX1 - x0, b - a);
    ctx.strokeStyle = t.ink2;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x0, crisp(a));
    ctx.lineTo(allX1, crisp(a));
    ctx.moveTo(x0, crisp(b) - 1);
    ctx.lineTo(allX1, crisp(b) - 1);
    // the break symbol in the depth and zone tracks
    const mid = (a + b) / 2;
    for (const cx of [p.depthX + p.depthW / 2, p.zoneX + p.zoneW / 2]) {
      ctx.moveTo(cx - 7, mid + 5);
      ctx.lineTo(cx - 1, mid - 5);
      ctx.moveTo(cx + 1, mid + 5);
      ctx.lineTo(cx + 7, mid - 5);
    }
    ctx.stroke();
    if (b - a >= 11) {
      ctx.font = `10px ${t.fontFamily}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = t.ink2;
      const x1 = p.tracks.length ? p.tracks[0].x : p.zoneX + p.zoneW;
      ctx.fillText(`// ${fmt.int(g.skipped)} m not shown`, (x1 + allX1) / 2, mid);
    }
  }

  // ---- track separators
  ctx.strokeStyle = t.axis;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (const xx of [p.zoneX, ...p.tracks.map((pt) => pt.x), allX1]) {
    ctx.moveTo(crisp(xx) - 1, 0);
    ctx.lineTo(crisp(xx) - 1, height);
  }
  ctx.stroke();
}

function drawDepthTrack(p: SingleDrawInput, y: (d: number) => number, major: number, lo: number, hi: number) {
  const { ctx, theme: t } = p;
  const other = p.data ? (p.axis === 'md' ? p.data.tvdss : p.data.md) : null;
  const primary = p.data ? (p.axis === 'md' ? p.data.md : p.data.tvdss) : null;
  ctx.textBaseline = 'middle';
  ctx.strokeStyle = t.axis;
  ctx.lineWidth = 1;
  const decimals = major < 1 ? 1 : 0;
  // keep labels clear of the canvas edges and of the breaks of a broken axis
  const top = p.map.broken ? Math.max(7, y(lo) + 7) : 7;
  const bot = p.map.broken ? Math.min(p.height - 7, y(hi) - 7) : p.height - 7;
  for (let d = Math.ceil(lo / major) * major; d <= hi; d += major) {
    const yy = y(d);
    if (!(yy >= top && yy <= bot)) continue;
    ctx.beginPath();
    ctx.moveTo(p.depthX + p.depthW - 5, crisp(yy));
    ctx.lineTo(p.depthX + p.depthW, crisp(yy));
    ctx.stroke();
    ctx.fillStyle = t.ink;
    ctx.font = `500 11px ${t.fontFamily}`;
    ctx.textAlign = 'right';
    ctx.textAlign = 'left';
    ctx.fillText(fmt.fixed(d, decimals), p.depthX + 5, yy);
    ctx.textAlign = 'right';
    if (other && primary) {
      const i = nearestRow(primary, d, p.axis === 'md');
      if (i >= 0 && Math.abs(primary[i] - d) <= major) {
        ctx.fillStyle = t.ink2;
        ctx.font = `10px ${t.fontFamily}`;
        ctx.fillText(fmt.fixed(other[i], decimals), p.depthX + p.depthW - 7, yy);
      }
    }
  }
}

function drawPicks(p: SingleDrawInput, y: (d: number) => number, x0: number, x1: number) {
  const { ctx, theme: t } = p;
  ctx.font = `11px ${t.fontFamily}`;
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'right';
  let lastLabelY = -Infinity;
  const picks = p.tops
    .map((tp) => ({ name: tp.name, d: p.axis === 'md' ? tp.md : tp.tvdss }))
    .filter((tp): tp is { name: string; d: number } => tp.d != null)
    .sort((a, b) => y(a.d) - y(b.d))
    // picks at the same depth (e.g. a group top and its first formation) share one line and label
    .reduce<{ name: string; d: number }[]>((acc, pk) => {
      const prev = acc[acc.length - 1];
      if (prev && Math.abs(prev.d - pk.d) < 0.01) prev.name += ' / ' + pk.name;
      else acc.push({ ...pk });
      return acc;
    }, []);
  for (const pk of picks) {
    const yy = y(pk.d);
    if (!Number.isFinite(yy) || yy < -1 || yy > p.height + 1) continue;
    ctx.strokeStyle = t.ink2;
    ctx.lineWidth = 1;
    ctx.setLineDash([6, 3]);
    ctx.beginPath();
    ctx.moveTo(x0, crisp(yy));
    ctx.lineTo(x1, crisp(yy));
    ctx.stroke();
    ctx.setLineDash([]);
    // label just above the line at the right end; dropped (line kept) when it would collide
    // with the previous label - the read-out and the zone track still name the interval
    const ly = Math.min(Math.max(yy - 8, 8), p.height - 8);
    if (ly - lastLabelY < 15) continue;
    lastLabelY = ly;
    // right-aligned inside the last track, never wider than it (UX-20): long joint names shorten
    const lastW = p.tracks.length ? p.tracks[p.tracks.length - 1].w : x1 - x0;
    const label = ellipsize(ctx, pk.name, Math.max(60, Math.min(260, lastW - 14)));
    const w = ctx.measureText(label).width + 10;
    ctx.fillStyle = withAlpha(t.surface, 0.9);
    ctx.fillRect(x1 - w - 2, ly - 7, w, 14);
    ctx.fillStyle = t.ink;
    ctx.fillText(label, x1 - 7, ly);
  }
}

export function drawCurveTrack(
  ctx: CanvasRenderingContext2D,
  pt: PlacedTrack,
  data: LogArrays,
  ys: Float32Array,
  height: number,
  t: ChartTheme,
  curveInfo: (name: string) => CurveInfo | undefined,
) {
  const n = ys.length;
  const placed = pt.track.curves
    .map((tc) => ({ tc, v: data.curves[tc.curve], f: valueToFrac(tc), color: curveColor(curveInfo(tc.curve) ?? tc.curve) }))
    .filter((c) => !!c.v);
  const xsOf = (c: (typeof placed)[number]) => {
    const xs = new Float32Array(n);
    for (let i = 0; i < n; i++) xs[i] = pt.x + c.f(c.v[i]) * pt.w;
    return xs;
  };
  const xsAll = placed.map(xsOf);
  const finite = (xs: Float32Array) => (i: number) => Number.isFinite(xs[i]) && Number.isFinite(ys[i]);

  // density-neutron crossover: shade between the two curves, by which one plots left
  if (pt.track.crossover) {
    const di = placed.findIndex((c) => curveInfo(c.tc.curve)?.family === 'density');
    const ni = placed.findIndex((c) => curveInfo(c.tc.curve)?.family === 'neutron');
    if (di >= 0 && ni >= 0) {
      const xd = xsAll[di];
      const xn = xsAll[ni];
      const both = (i: number) => finite(xd)(i) && finite(xn)(i);
      const rs = runs(n, both);
      const shade = (left: Float32Array, right: Float32Array, color: string) => {
        ctx.save();
        ctx.beginPath();
        for (const [a, b] of rs) polygonToEdge(ctx, right, ys, a, b, pt.x - 1);
        ctx.clip();
        ctx.beginPath();
        for (const [a, b] of rs) polygonToEdge(ctx, left, ys, a, b, pt.x + pt.w + 1);
        ctx.fillStyle = color;
        ctx.fill();
        ctx.restore();
      };
      // density left of neutron: clean reservoir or gas, sand yellow; the other way: shaly, grey-green
      shade(xd, xn, withAlpha(lithoColor('sand'), 0.55));
      shade(xn, xd, withAlpha(lithoColor('shale'), 0.28));
    }
  }

  // fills
  placed.forEach((c, k) => {
    const { tc } = c;
    if (tc.fill === 'none') return;
    const xs = xsAll[k];
    if (tc.fill === 'auto') return conventionFill(ctx, pt, c, xs, ys, data, t, curveInfo);
    const rs = runs(n, finite(xs));
    ctx.save();
    if (tc.fill === 'cutLow' || tc.fill === 'cutHigh') {
      if (tc.cut == null) return ctx.restore();
      const cx = pt.x + c.f(tc.cut) * pt.w;
      if (!Number.isFinite(cx)) return ctx.restore();
      const increasing = tc.right > tc.left;
      const lowIsLeft = increasing;
      const keepLeft = tc.fill === 'cutLow' ? lowIsLeft : !lowIsLeft;
      ctx.beginPath();
      if (keepLeft) ctx.rect(pt.x, 0, cx - pt.x, height);
      else ctx.rect(cx, 0, pt.x + pt.w - cx, height);
      ctx.clip();
      ctx.beginPath();
      for (const [a, b] of rs) polygonToEdge(ctx, xs, ys, a, b, cx);
    } else {
      const edge = tc.fill === 'left' ? pt.x - 1 : pt.x + pt.w + 1;
      ctx.beginPath();
      for (const [a, b] of rs) polygonToEdge(ctx, xs, ys, a, b, edge);
    }
    ctx.fillStyle = withAlpha(c.color, 0.16);
    ctx.fill();
    ctx.restore();
  });

  // curves: one path each, 1.5 px (dense log traces read better slightly under 2 px)
  placed.forEach((c, k) => {
    const xs = xsAll[k];
    ctx.strokeStyle = c.color;
    ctx.lineWidth = 1.5;
    ctx.setLineDash(k > 0 && sameScale(placed[0].tc, c.tc) ? [5, 2] : []);
    strokeGappedLine(ctx, n, (i) => xs[i], (i) => ys[i]);
    ctx.setLineDash([]);
  });
}

/** Fill by the curve family's composite-log convention (FillMode 'auto'). */
function conventionFill(
  ctx: CanvasRenderingContext2D,
  pt: PlacedTrack,
  c: { tc: TrackCurve; v: Float32Array; f: (v: number) => number; color: string },
  xs: Float32Array,
  ys: Float32Array,
  data: LogArrays,
  t: ChartTheme,
  curveInfo: (name: string) => CurveInfo | undefined,
) {
  const n = ys.length;
  const family = curveInfo(c.tc.curve)?.family;
  const ok = (i: number) => Number.isFinite(xs[i]) && Number.isFinite(ys[i]);
  /** area between two x per row, over the runs where both exist */
  const between = (x0: (i: number) => number, x1: (i: number) => number, color: string) => {
    ctx.beginPath();
    for (const [a, b] of runs(n, (i) => ok(i) && Number.isFinite(x0(i)) && Number.isFinite(x1(i)))) {
      for (let i = a; i <= b; i++) i === a ? ctx.moveTo(x0(i), ys[i]) : ctx.lineTo(x0(i), ys[i]);
      for (let i = b; i >= a; i--) ctx.lineTo(x1(i), ys[i]);
      ctx.closePath();
    }
    ctx.fillStyle = color;
    ctx.fill();
  };
  const at = (v: number) => {
    const x = pt.x + Math.max(-0.01, Math.min(1.01, c.f(v))) * pt.w;
    return () => x;
  };
  const x = (i: number) => xs[i];
  if (family === 'gr') {
    // left edge to the curve, sand yellow at the clean end to shale grey-green at the shaly end
    const NB = 12;
    const mix = interpolateLab(lithoColor('sand'), lithoColor('shale'));
    const lo = Math.min(c.tc.left, c.tc.right);
    const span = Math.abs(c.tc.right - c.tc.left) || 1;
    const bin = (i: number) => Math.max(0, Math.min(NB - 1, Math.floor(((c.v[i] - lo) / span) * NB)));
    const paths = Array.from({ length: NB }, () => new Path2D());
    for (const [a, b] of runs(n, ok)) {
      for (let i = a; i <= b; ) {
        const k = bin(i);
        let j = i;
        while (j < b && bin(j + 1) === k) j++;
        const top = i > a ? (ys[i - 1] + ys[i]) / 2 : ys[i];
        const bot = j < b ? (ys[j] + ys[j + 1]) / 2 : ys[j];
        const p = paths[k];
        p.moveTo(pt.x, top);
        p.lineTo(i > a ? (xs[i - 1] + xs[i]) / 2 : xs[i], top);
        for (let q = i; q <= j; q++) p.lineTo(xs[q], ys[q]);
        p.lineTo(j < b ? (xs[j] + xs[j + 1]) / 2 : xs[j], bot);
        p.lineTo(pt.x, bot);
        p.closePath();
        i = j + 1;
      }
    }
    paths.forEach((p, k) => {
      ctx.fillStyle = withAlpha(mix(k / (NB - 1)), 0.55);
      ctx.fill(p);
    });
  } else if (family === 'vsh') {
    between(at(0), x, withAlpha(lithoColor('shale'), 0.45));
    between(x, at(1), withAlpha(lithoColor('sand'), 0.28));
  } else if (family === 'porosity') {
    // the pore space: water (bulk volume water, porosity x Sw) next to the matrix, hydrocarbon above it
    const swName = Object.keys(data.curves).find((k) => curveInfo(k)?.family === 'sw');
    const sw = swName ? data.curves[swName] : null;
    const zero = at(0);
    if (sw) {
      const bvw = (i: number) => pt.x + c.f(c.v[i] * Math.min(1, Math.max(0, sw[i]))) * pt.w;
      between(x, bvw, withAlpha(t.fluid.oil, 0.42));
      between(bvw, zero, withAlpha(t.fluid.water, 0.28));
      between(x, (i) => (Number.isFinite(sw[i]) ? NaN : zero()), withAlpha(t.ink2, 0.14));
    } else between(x, zero, withAlpha(t.ink2, 0.14));
  } else if (family === 'sw') {
    between(at(1), x, withAlpha(t.fluid.oil, 0.42));
    between(x, at(0), withAlpha(t.fluid.water, 0.2));
  } else between(at(c.tc.left), x, withAlpha(c.color, 0.16));
}

/** Curves sharing a scale in one track are told apart by dash (the second and third are dashed). */
export function sameScale(a: TrackCurve, b: TrackCurve) {
  return a.left === b.left && a.right === b.right && a.log === b.log;
}

/** Sub-path enclosing the curve run [a, b] and the vertical line x = edge. */
function polygonToEdge(ctx: CanvasRenderingContext2D, xs: Float32Array, ys: Float32Array, a: number, b: number, edge: number) {
  ctx.moveTo(edge, ys[a]);
  for (let i = a; i <= b; i++) ctx.lineTo(xs[i], ys[i]);
  ctx.lineTo(edge, ys[b]);
  ctx.closePath();
}

function drawDiscrete(ctx: CanvasRenderingContext2D, pt: PlacedTrack, data: LogArrays, ys: Float32Array) {
  const tc = pt.track.curves[0];
  const v = data.curves[tc.curve];
  if (!v) return;
  const n = ys.length;
  let i = 0;
  while (i < n) {
    const code = v[i];
    if (!Number.isFinite(code) || !Number.isFinite(ys[i])) {
      i++;
      continue;
    }
    let j = i;
    while (j + 1 < n && v[j + 1] === code && Number.isFinite(ys[j + 1])) j++;
    const top = i > 0 && Number.isFinite(ys[i - 1]) ? (ys[i - 1] + ys[i]) / 2 : ys[i];
    const bot = j < n - 1 && Number.isFinite(ys[j + 1]) ? (ys[j] + ys[j + 1]) / 2 : ys[j];
    ctx.fillStyle = codeColor(tc.curve, code);
    ctx.fillRect(pt.x + 1, Math.min(top, bot), pt.w - 2, Math.max(0.75, Math.abs(bot - top)));
    i = j + 1;
  }
}

/** Row whose depth is closest to `d` (binary search when the array is sorted, else a scan). */
export function nearestRow(arr: Float32Array, d: number, sorted: boolean): number {
  const n = arr.length;
  if (!n) return -1;
  if (sorted) {
    let lo = 0;
    let hi = n - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (arr[mid] < d) lo = mid;
      else hi = mid;
    }
    return Math.abs(arr[lo] - d) <= Math.abs(arr[hi] - d) ? lo : hi;
  }
  let best = -1;
  let bd = Infinity;
  for (let i = 0; i < n; i++) {
    const e = Math.abs(arr[i] - d);
    if (e < bd) {
      bd = e;
      best = i;
    }
  }
  return best;
}

/** A log value for read-outs: like fmt.num, but small values (0.004 v/v, 0.002 mD) stay decimal. */
export function logValue(v: number, unit?: string | null): string {
  if (!Number.isFinite(v)) return '–';
  const a = Math.abs(v);
  const s = a > 0 && a < 0.01 ? String(Number(v.toPrecision(2))) : fmt.num(v);
  return unit ? `${s} ${unit}` : s;
}

/** A label on a coloured band: ink chosen for the fill, with a quiet halo where white ink sits
 *  on a light fill (the pink and aqua bands, UX-35). */
export function haloText(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, fill: string) {
  const halo = labelHalo(fill);
  if (halo) {
    ctx.lineWidth = 2.5;
    ctx.lineJoin = 'round';
    ctx.strokeStyle = halo;
    ctx.strokeText(text, x, y);
  }
  ctx.fillStyle = labelInk(fill);
  ctx.fillText(text, x, y);
}

export function ellipsize(ctx: CanvasRenderingContext2D, s: string, max: number): string {
  if (ctx.measureText(s).width <= max) return s;
  // a zone / formation name drops its rank word before it is cut (UX-35): "Hugin Fm." -> "Hugin"
  const bare = s.replace(/\s+(Fm\.?|Formation|Gp\.?|Group|Mbr\.?|Member)$/i, '');
  if (bare !== s) return ellipsize(ctx, bare, max);
  let lo = 0;
  let hi = s.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(s.slice(0, mid) + '…').width <= max) lo = mid;
    else hi = mid - 1;
  }
  return lo > 0 ? s.slice(0, lo) + '…' : '';
}


/** Pointer capture that tolerates synthetic / already-released pointers. */
export function capture(el: Element, pointerId: number) {
  try {
    el.setPointerCapture(pointerId);
  } catch {
    /* pointer no longer active: dragging still works while it stays over the element */
  }
}
