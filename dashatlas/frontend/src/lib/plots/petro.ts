/**
 * Petrophysics and geology: log tracks, well correlation, neutron-density, Pickett, poro-perm
 * (Winland R35), M-N, Buckles, ternary (QFL, Folk) and modified Lorenz plots.
 */
import { isNum } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { buildScatter } from './basic';
import {
  catColor, clip, colorer, dot, drawLegend, legendHeight, extent, extentOf, fnum, FONT, FONT_B, frame, fval, haloText, labelColor, makeScale, message,
  need, placeLabels, Points, polyline, sortRows, spread, validRows, withAlpha, type Scale,
} from './kit';
import type { Hit, Model, PlotCtx, PlotDef } from './types';

/** the same context with plot roles read from other role keys (crossplots built on the scatter) */
function remap(ctx: PlotCtx, map: Record<string, string>): PlotCtx {
  return { ...ctx, col: (role) => ctx.col(map[role] ?? role), cols: (role) => ctx.cols(map[role] ?? role) };
}

/** a computed column over a dataset's full length (M and N of the M-N plot) */
function computed(name: string, n: number, f: (row: number) => number, unit: string | null = null): Column {
  const data = new Float32Array(n);
  let min = Infinity, max = -Infinity;
  for (let r = 0; r < n; r++) {
    const v = f(r);
    data[r] = v;
    if (isNum(v)) (min = Math.min(min, v)), (max = Math.max(max, v));
  }
  return { name, kind: 'num', unit, data, labels: null, min, max };
}

/** the well to show: the option, else the first marked well, else the first well in the rows */
function pickWell(ctx: PlotCtx, well: Column, rows: Int32Array): number {
  const want = ctx.opt<string>('well');
  if (want) {
    const k = well.labels!.indexOf(want);
    if (k >= 0) return k;
  }
  if (ctx.marked) for (const r of rows) if (ctx.marked[r]) return well.data[r];
  return rows.length ? well.data[rows[0]] : -1;
}

// conventional track scales (name or unit), else the data's range
const TRACK: { re: RegExp; dom?: [number, number]; log?: boolean }[] = [
  { re: /^(GR|SGR|CGR)/i, dom: [0, 150] },
  { re: /^(RHOB|DEN|RHOZ)/i, dom: [1.95, 2.95] },
  { re: /^(NPHI|TNPH|NPOR)/i, dom: [0.45, -0.15] },
  { re: /^(DT|DTC|AC)$/i, dom: [140, 40] },
  { re: /^(RT|RD|RES|ILD|LLD|AT90|RDEP|RS|RM)/i, log: true },
  { re: /^(PERM|K|KH|KLOG)/i, log: true },
  { re: /^(PHIE|PHIT|PHI|POR)/i, dom: [0.45, 0] },
  { re: /^(SW|SWE|SWT)$/i, dom: [1, 0] },
  { re: /^(VSH|VCL)/i, dom: [0, 1] },
];
function trackScale(c: Column, rows: Int32Array): { dom: [number, number]; log: boolean } {
  const t = TRACK.find((x) => x.re.test(c.name));
  const log = !!t?.log || /ohm|mD/i.test(c.unit ?? '');
  if (t?.dom) return { dom: t.dom, log };
  if (log) {
    let lo = Infinity, hi = -Infinity;
    for (const r of rows) {
      const v = c.data[r];
      if (v > 0) (lo = Math.min(lo, v)), (hi = Math.max(hi, v));
    }
    return { dom: lo < hi ? [Math.pow(10, Math.floor(Math.log10(lo))), Math.pow(10, Math.ceil(Math.log10(hi)))] : [0.1, 1000], log };
  }
  return { dom: extent(c, rows, 0.02), log };
}

/** contiguous runs of marked rows (sorted by depth) as [top, base] depth pairs */
function markedRuns(rows: Int32Array, d: Column, marked: Uint8Array | null): [number, number][] {
  const out: [number, number][] = [];
  if (!marked) return out;
  let start = -1;
  for (let i = 0; i <= rows.length; i++) {
    const m = i < rows.length && marked[rows[i]] === 1;
    if (m && start < 0) start = i;
    if (!m && start >= 0) {
      out.push([d.data[rows[start]], d.data[rows[i - 1]]]);
      start = -1;
    }
  }
  return out;
}

function nearestByDepth(rows: Int32Array, d: Column, depth: number): number {
  let lo = 0, hi = rows.length - 1;
  if (hi < 0) return -1;
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    if (d.data[rows[m]] < depth) lo = m + 1;
    else hi = m;
  }
  if (lo > 0 && Math.abs(d.data[rows[lo - 1]] - depth) < Math.abs(d.data[rows[lo]] - depth)) lo--;
  return rows[lo];
}

interface Top {
  name: string;
  depth: number;
  slot: number;
}
/** tops of the second dataset (well, name, depth) for one well, or all when well is '' */
function topsOf(ctx: PlotCtx): Map<string, Top[]> {
  const out = new Map<string, Top[]>();
  const s = ctx.second;
  if (!s) return out;
  const tw = s.col('well'), tn = s.col('name'), td = s.col('depth');
  if (!tn || !td) return out;
  for (const r of s.rows) {
    const v = td.data[r];
    if (!isNum(v) || (tn.kind === 'cat' && tn.data[r] < 0)) continue;
    const w = tw ? fval(tw, r) : '';
    let a = out.get(w);
    if (!a) out.set(w, (a = []));
    a.push({ name: fval(tn, r), depth: v, slot: tn.kind === 'cat' ? tn.data[r] : a.length });
  }
  return out;
}
const topColor = (ctx: PlotCtx, t: Top, nameCol: string) => labelColor(ctx.theme, nameCol, t.name, t.slot < 8 ? t.slot : -1);

// ================================================================= log tracks
/** left gutter of a depth axis: the widest tick label, a gap, then the rotated title (they never overlap) */
function depthGutter(g: CanvasRenderingContext2D, dom: [number, number]): number {
  const wide = Math.max(g.measureText(fnum(dom[0])).width, g.measureText(fnum(dom[1])).width, g.measureText(fnum((dom[0] + dom[1]) / 2)).width);
  return Math.max(46, Math.ceil(wide) + 6 + 20);
}

function buildLogTrack(ctx: PlotCtx): Model {
  const d = ctx.col('depth');
  const tracks = ctx.cols('tracks').slice(0, 8);
  if (!d || !tracks.length) return need('Bind depth and one or more curves');
  const th = ctx.theme;
  const wellC = ctx.col('well');
  const fac = ctx.col('facies');
  let rows = validRows(ctx.rows, d);
  let wellName = '';
  if (wellC?.kind === 'cat') {
    const k = pickWell(ctx, wellC, rows);
    rows = rows.filter((r) => wellC.data[r] === k);
    wellName = wellC.labels![k] ?? '';
  }
  rows = sortRows(rows, d);
  const facCol = fac?.kind === 'cat' ? colorer({ ...ctx, rows }, fac) : null;
  const tAll = topsOf(ctx);
  const tops = (tAll.get(wellName) ?? (tAll.size === 1 && tAll.has('') ? tAll.get('')! : [])).sort((a, b) => a.depth - b.depth);
  const topName = ctx.second?.col('name')?.name ?? '';
  const scales = tracks.map((c) => trackScale(c, rows));
  const dDom = extent(d, rows);
  const runs = markedRuns(rows, d, ctx.marked);
  let sy: Scale | null = null;
  let area = { left: 0, top: 0, right: 0, bottom: 0 };
  return {
    draw(g, w, h) {
      if (!rows.length) return message(g, w, h, th, 'No samples for this well');
      g.font = FONT;
      const head = 46, left = depthGutter(g, dDom), facW = facCol ? 18 : 0, gap = 6;
      const top = head + 8, bottom = h - 8;
      const tw = (w - left - facW - 10 - gap * (tracks.length - 1 + (facW ? 1 : 0))) / tracks.length;
      area = { left, top, right: w - 10, bottom };
      sy = makeScale({ domain: dDom, nice: false }, top, bottom);
      const y = sy;
      // depth axis
      g.fillStyle = th.ink2;
      g.textAlign = 'right';
      g.textBaseline = 'middle';
      for (const t of y.ticks) {
        const py = y(t);
        if (py < top || py > bottom) continue;
        g.fillText(fnum(t), left - 6, py);
      }
      g.save();
      g.translate(10, (top + bottom) / 2);
      g.rotate(-Math.PI / 2);
      g.textAlign = 'center';
      g.fillText(clip(g, `${d.name}${d.unit ? ` (${d.unit})` : ''}`, bottom - top), 0, 0);
      g.restore();
      // well name
      g.font = FONT_B;
      g.textAlign = 'left';
      g.textBaseline = 'top';
      g.fillStyle = th.ink;
      g.fillText(wellName, 4, 4);
      let x0 = left;
      // facies strip
      if (facCol && fac) {
        for (let i = 0; i < rows.length; i++) {
          const r = rows[i];
          const ya = y(d.data[r]), yb = i + 1 < rows.length ? y(d.data[rows[i + 1]]) : ya + 1;
          g.fillStyle = facCol.of(r);
          g.fillRect(x0, ya, facW, Math.max(1, yb - ya + 0.5));
        }
        g.save();
        g.translate(x0 + facW / 2, head - 4);
        g.rotate(-Math.PI / 2);
        g.font = FONT;
        g.fillStyle = th.ink2;
        g.textAlign = 'left';
        g.textBaseline = 'middle';
        g.fillText(clip(g, fac.name, head - 8), 0, 0);
        g.restore();
        x0 += facW + gap;
      }
      tracks.forEach((c, k) => {
        const tx = x0 + k * (tw + gap);
        const { dom, log } = scales[k];
        const sx = makeScale({ type: log ? 'log' : 'linear', domain: dom, nice: false }, tx + 3, tx + tw - 3);
        const color = catColor(th, k);
        // frame and grid
        g.strokeStyle = th.grid;
        g.lineWidth = 1;
        g.beginPath();
        for (const t of y.ticks) {
          const py = Math.round(y(t)) + 0.5;
          if (py < top || py > bottom) continue;
          g.moveTo(tx, py);
          g.lineTo(tx + tw, py);
        }
        const vt = log ? sx.ticks : [0.25, 0.5, 0.75].map((f) => dom[0] + f * (dom[1] - dom[0]));
        for (const t of vt) {
          const px = Math.round(sx(t)) + 0.5;
          g.moveTo(px, top);
          g.lineTo(px, bottom);
        }
        g.stroke();
        g.strokeStyle = th.axis;
        g.strokeRect(Math.round(tx) + 0.5, top + 0.5, Math.round(tw) - 1, bottom - top - 1);
        // marked intervals
        for (const [a, b] of runs) {
          g.fillStyle = withAlpha(th.mark, 0.16);
          g.fillRect(tx, y(a) - 1, tw, Math.max(2, y(b) - y(a) + 2));
        }
        // curve
        g.save();
        g.beginPath();
        g.rect(tx, top, tw, bottom - top);
        g.clip();
        const px = new Float32Array(rows.length), py = new Float32Array(rows.length);
        rows.forEach((r, i) => {
          const v = c.data[r];
          px[i] = log && !(v > 0) ? Number.NaN : sx(v);
          py[i] = y(d.data[r]);
        });
        polyline(g, px, py, color, 1.5);
        g.restore();
        // header: name, unit, scale ends
        g.fillStyle = th.ink;
        g.font = FONT_B;
        g.textAlign = 'center';
        g.textBaseline = 'top';
        g.fillText(clip(g, c.name, tw - 4), tx + tw / 2, 4);
        g.font = FONT;
        g.fillStyle = th.ink3;
        if (c.unit) g.fillText(clip(g, c.unit, tw - 4), tx + tw / 2, 18);
        g.strokeStyle = color;
        g.lineWidth = 2;
        g.beginPath();
        g.moveTo(tx + 2, head - 2);
        g.lineTo(tx + tw - 2, head - 2);
        g.stroke();
        g.fillStyle = th.ink2;
        g.textBaseline = 'bottom';
        const e0 = fnum(dom[0]), e1 = fnum(dom[1]);
        if (g.measureText(e0).width + g.measureText(e1).width + 8 < tw) {
          g.textAlign = 'left';
          g.fillText(e0, tx + 1, head - 5);
          g.textAlign = 'right';
          g.fillText(e1, tx + tw - 1, head - 5);
        }
      });
      // tops across every track
      g.font = FONT;
      g.textBaseline = 'middle';
      g.textAlign = 'right';
      const shown = tops.filter((t) => y(t.depth) >= top && y(t.depth) <= bottom);
      const ly = spread(shown.map((t) => y(t.depth) - 8), 14, top + 6, bottom - 6);
      shown.forEach((t, i) => {
        const py = Math.round(y(t.depth)) + 0.5;
        g.strokeStyle = topColor(ctx, t, topName);
        g.lineWidth = 1.5;
        g.setLineDash([5, 3]);
        g.beginPath();
        g.moveTo(left, py);
        g.lineTo(w - 10, py);
        g.stroke();
        g.setLineDash([]);
        haloText(g, t.name, w - 12, ly[i], th.ink, th.surface);
      });
    },
    hit(px, py) {
      if (!sy || py < area.top || py > area.bottom || px < area.left) return null;
      const r = nearestByDepth(rows, d, sy.invert(py));
      if (r < 0) return null;
      const lines: [string, string][] = tracks.map((c) => [c.name, fval(c, r)]);
      if (fac) lines.unshift([fac.name, fval(fac, r)]);
      const t = [...tops].reverse().find((tt) => tt.depth <= d.data[r]);
      if (t) lines.push(['Below', t.name]);
      return { x: px, y: sy(d.data[r]), title: `${wellName} · ${fnum(d.data[r])} ${d.unit ?? ''}`, lines, rows: [r] };
    },
    pick(sel) {
      if (!sy) return null;
      const ys = sel.kind === 'rect' ? [sel.y0, sel.y1] : sel.pts.map((p) => p[1]);
      const a = sy.invert(Math.min(...ys)), b = sy.invert(Math.max(...ys));
      return rows.filter((r) => d.data[r] >= Math.min(a, b) && d.data[r] <= Math.max(a, b));
    },
  };
}

// ============================================================ well correlation
function buildCorrelation(ctx: PlotCtx): Model {
  const wellC = ctx.col('well');
  const d = ctx.col('depth');
  const curve = ctx.col('curve');
  if (!wellC || !d || !curve || wellC.kind !== 'cat') return need('Bind well, depth and a curve');
  const th = ctx.theme;
  const max = ctx.opt<number>('max') ?? 8;
  const flatten = (ctx.opt<string>('flatten') ?? '').trim();
  const rows = validRows(ctx.rows, wellC, d);
  const byWell = new Map<number, number[]>();
  for (const r of rows) {
    const k = wellC.data[r];
    let a = byWell.get(k);
    if (!a) byWell.set(k, (a = []));
    a.push(r);
  }
  // wells: marked ones first when there is a marking, then label order
  let codes = [...byWell.keys()].sort((a, b) => a - b);
  if (ctx.marked) {
    const m = codes.filter((k) => byWell.get(k)!.some((r) => ctx.marked![r]));
    if (m.length) codes = m;
  }
  codes = codes.slice(0, max);
  const tAll = topsOf(ctx);
  const topName = ctx.second?.col('name')?.name ?? '';
  const wells = codes.map((k) => {
    const name = wellC.labels![k];
    const rs = Int32Array.from(byWell.get(k)!).sort((a, b) => d.data[a] - d.data[b]);
    const tops = (tAll.get(name) ?? []).slice().sort((a, b) => a.depth - b.depth);
    const ft = flatten ? tops.find((t) => t.name.toLowerCase() === flatten.toLowerCase()) : undefined;
    return { name, rows: rs, tops, shift: ft ? ft.depth : 0, flat: !!ft };
  });
  const sd = (wi: number, v: number) => v - wells[wi].shift;
  // depth range of the logs (tops far above or below them would squash the curves); tops only without logs
  const all: number[] = [];
  wells.forEach((wl, wi) => {
    if (wl.rows.length) all.push(sd(wi, d.data[wl.rows[0]]), sd(wi, d.data[wl.rows[wl.rows.length - 1]]));
  });
  if (!all.length) wells.forEach((wl, wi) => wl.tops.forEach((t) => all.push(sd(wi, t.depth))));
  const dDom = extentOf(all, 0.02);
  wells.forEach((wl, wi) => (wl.tops = wl.tops.filter((t) => sd(wi, t.depth) >= dDom[0] && sd(wi, t.depth) <= dDom[1])));
  const cs = trackScale(curve, rows);
  const c0 = catColor(th, 0);
  let geo: { left: number; cw: number; gap: number; top: number; bottom: number; y: Scale } | null = null;
  return {
    draw(g, w, h) {
      if (!wells.length) return message(g, w, h, th, 'No wells');
      g.font = FONT;
      const left = depthGutter(g, dDom), top = 34, bottom = h - 8, gap = Math.min(60, Math.max(18, (w - left) * 0.08));
      const cw = (w - left - 10 - gap * (wells.length - 1)) / wells.length;
      const y = makeScale({ domain: dDom, nice: false }, top, bottom);
      geo = { left, cw, gap, top, bottom, y };
      g.fillStyle = th.ink2;
      g.textAlign = 'right';
      g.textBaseline = 'middle';
      for (const t of y.ticks) {
        const py = y(t);
        if (py >= top && py <= bottom) g.fillText(fnum(t), left - 6, py);
      }
      g.save();
      g.translate(10, (top + bottom) / 2);
      g.rotate(-Math.PI / 2);
      g.textAlign = 'center';
      g.fillText(clip(g, flatten && wells.some((x) => x.flat) ? `${d.name} below ${flatten}` : `${d.name}${d.unit ? ` (${d.unit})` : ''}`, bottom - top), 0, 0);
      g.restore();
      // correlation lines between neighbouring wells (same top name)
      for (let i = 0; i + 1 < wells.length; i++) {
        const xa = left + i * (cw + gap) + cw, xb = xa + gap;
        for (const t of wells[i].tops) {
          const u = wells[i + 1].tops.find((v) => v.name === t.name);
          if (!u) continue;
          g.strokeStyle = topColor(ctx, t, topName);
          g.lineWidth = 1.5;
          g.beginPath();
          g.moveTo(xa, y(sd(i, t.depth)));
          g.lineTo(xb, y(sd(i + 1, u.depth)));
          g.stroke();
        }
      }
      wells.forEach((wl, i) => {
        const x0 = left + i * (cw + gap);
        const sx = makeScale({ type: cs.log ? 'log' : 'linear', domain: cs.dom, nice: false }, x0 + 2, x0 + cw - 2);
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.strokeRect(Math.round(x0) + 0.5, top + 0.5, Math.round(cw) - 1, bottom - top - 1);
        // fill between the curve and the left edge (a GR "sand" fill reads as a profile)
        g.save();
        g.beginPath();
        g.rect(x0, top, cw, bottom - top);
        g.clip();
        g.beginPath();
        let started = false;
        const pts: [number, number][] = [];
        for (const r of wl.rows) {
          const v = curve.data[r];
          if (!isNum(v) || (cs.log && v <= 0)) continue;
          pts.push([sx(v), y(sd(i, d.data[r]))]);
        }
        if (pts.length) {
          g.moveTo(x0, pts[0][1]);
          for (const [px, py] of pts) g.lineTo(px, py), (started = true);
          g.lineTo(x0, pts[pts.length - 1][1]);
          g.closePath();
          if (started) {
            g.fillStyle = withAlpha(c0, 0.1);
            g.fill();
          }
        }
        for (const r of wl.rows)
          if (ctx.marked?.[r]) {
            g.fillStyle = withAlpha(th.mark, 0.25);
            g.fillRect(x0, y(sd(i, d.data[r])) - 1, cw, 2);
          }
        polyline(g, pts.map((p) => p[0]), pts.map((p) => p[1]), ctx.marked ? withAlpha(c0, 0.6) : c0, 1.5);
        for (const t of wl.tops) {
          const py = Math.round(y(sd(i, t.depth))) + 0.5;
          g.strokeStyle = topColor(ctx, t, topName);
          g.lineWidth = 1.5;
          g.beginPath();
          g.moveTo(x0, py);
          g.lineTo(x0 + cw, py);
          g.stroke();
        }
        g.restore();
        g.font = FONT_B;
        g.fillStyle = th.ink;
        g.textAlign = 'center';
        g.textBaseline = 'top';
        g.fillText(clip(g, wl.name, cw + gap - 4), x0 + cw / 2, 4);
        g.font = FONT;
        g.fillStyle = th.ink3;
        g.fillText(clip(g, curve.name, cw), x0 + cw / 2, 18);
      });
      // top names once, at the right of the last well that has them
      g.font = FONT;
      g.textAlign = 'right';
      g.textBaseline = 'middle';
      const named = new Map<string, { x: number; y: number }>();
      for (let i = wells.length - 1; i >= 0; i--)
        for (const t of wells[i].tops) if (!named.has(t.name)) named.set(t.name, { x: left + i * (cw + gap) + cw - 3, y: y(sd(i, t.depth)) - 8 });
      const ents = [...named.entries()];
      const ly = spread(ents.map(([, p]) => p.y), 14, top + 6, bottom - 6);
      ents.forEach(([name, p], i) => haloText(g, name, p.x, ly[i], th.ink, th.surface));
    },
    hit(px, py) {
      if (!geo || py < geo.top || py > geo.bottom) return null;
      const i = Math.floor((px - geo.left) / (geo.cw + geo.gap));
      if (i < 0 || i >= wells.length || px - geo.left - i * (geo.cw + geo.gap) > geo.cw) return null;
      const wl = wells[i];
      const r = nearestByDepth(wl.rows, d, geo.y.invert(py) + wl.shift);
      if (r < 0) return null;
      return { x: px, y: geo.y(sd(i, d.data[r])), title: `${wl.name} · ${fnum(d.data[r])} ${d.unit ?? ''}`, lines: [[curve.name, fval(curve, r)]], rows: [r] };
    },
    pick(sel) {
      if (!geo) return null;
      const xs = sel.kind === 'rect' ? [sel.x0, sel.x1] : sel.pts.map((p) => p[0]);
      const ys = sel.kind === 'rect' ? [sel.y0, sel.y1] : sel.pts.map((p) => p[1]);
      const out: number[] = [];
      wells.forEach((wl, i) => {
        const x0 = geo!.left + i * (geo!.cw + geo!.gap);
        if (Math.max(...xs) < x0 || Math.min(...xs) > x0 + geo!.cw) return;
        const a = geo!.y.invert(Math.min(...ys)) + wl.shift, b = geo!.y.invert(Math.max(...ys)) + wl.shift;
        for (const r of wl.rows) if (d.data[r] >= Math.min(a, b) && d.data[r] <= Math.max(a, b)) out.push(r);
      });
      return out;
    },
  };
}

// ============================================================ crossplot charts
interface TLine {
  xs: number[];
  ys: number[];
  text: string;
  dash?: number[];
  strong?: boolean;
}
/**
 * Template lines (lithology, Sw, BVW, R35...) labelled along themselves: each label walks back from
 * the line's end to the first spot inside the frame that no earlier label covers, so lines that
 * converge at one edge still get readable names (or none, rather than a pile).
 */
function templates(g: CanvasRenderingContext2D, f: { sx: Scale; sy: Scale; left: number; right: number; top: number; bottom: number }, th: PlotCtx['theme'], lines: TLine[]): () => void {
  g.font = FONT;
  const taken: [number, number, number, number][] = [];
  const placed: { x: number; y: number; text: string; ink: string }[] = [];
  for (const l of lines) {
    const px = l.xs.map((v) => f.sx(v)), py = l.ys.map((v) => f.sy(v));
    polyline(g, px, py, l.strong ? th.ink2 : th.ink3, 1, l.dash ?? []);
    const tw = g.measureText(l.text).width;
    for (let i = px.length - 1; i >= 0; i--) {
      const x1 = px[i] - 3, y = py[i] - 8;
      const box: [number, number, number, number] = [x1 - tw - 2, y - 6, x1 + 2, y + 6];
      if (!isNum(x1) || !isNum(y) || box[0] < f.left + 2 || box[2] > f.right - 1 || box[1] < f.top + 1 || box[3] > f.bottom - 1) continue;
      if (taken.some((t) => box[0] < t[2] && box[2] > t[0] && box[1] < t[3] && box[3] > t[1])) continue;
      taken.push(box);
      placed.push({ x: x1, y, text: l.text, ink: th.ink2 });
      break;
    }
  }
  // the names go on top of the points (drawn by the caller's over hook)
  return () => {
    g.font = FONT;
    g.textAlign = 'right';
    g.textBaseline = 'middle';
    for (const a of placed) haloText(g, a.text, a.x, a.y, a.ink, th.surface);
  };
}

// neutron (limestone units, fresh water) - density lines; approximate chart-book responses
const ND_LITH: [string, (phi: number) => [number, number]][] = [
  ['Sandstone', (p) => [-0.035 + 0.98 * p + 0.06 * p * p, 2.65 - 1.65 * p]],
  ['Limestone', (p) => [p, 2.71 - 1.71 * p]],
  ['Dolomite', (p) => [0.015 + 1.1 * p - 0.15 * p * p, 2.87 - 1.87 * p]],
];

function buildND(ctx: PlotCtx): Model {
  const th = ctx.theme;
  let names: (() => void) | null = null;
  return buildScatter(remap(ctx, { x: 'nphi', y: 'rhob' }), {
    xDomain: [-0.05, 0.45], yDomain: [1.9, 3.0], reverseY: true,
    over: () => names?.(),
    under(g, f) {
      const ink = th.ink3;
      names = templates(g, f, th, ND_LITH.map(([name, fn]) => {
        const ps = Array.from({ length: 46 }, (_, i) => fn(i / 100));
        return { xs: ps.map((p) => p[0]), ys: ps.map((p) => p[1]), text: name };
      }));
      for (const [name, fn] of ND_LITH) {
        // porosity ticks every 10 p.u.
        for (const phi of [0.1, 0.2, 0.3, 0.4]) {
          const [n, r] = fn(phi);
          dot(g, f.sx(n), f.sy(r), 2, ink);
          if (name === 'Limestone') {
            g.font = FONT;
            g.textAlign = 'left';
            g.textBaseline = 'top';
            haloText(g, `${phi * 100}`, f.sx(n) + 3, f.sy(r) + 2, ink, th.surface);
          }
        }
      }
    },
  });
}

function buildPickett(ctx: PlotCtx): Model {
  const th = ctx.theme;
  const a = ctx.opt<number>('a') ?? 1, m = ctx.opt<number>('m') ?? 2, n = ctx.opt<number>('n') ?? 2, rw = ctx.opt<number>('rw') ?? 0.05;
  let names: (() => void) | null = null;
  return buildScatter(remap(ctx, { x: 'rt', y: 'phi' }), {
    logx: true, logy: true,
    over: () => names?.(),
    under(g, f) {
      const [r0, r1] = f.sx.domain;
      const xs = Array.from({ length: 50 }, (_, i) => Math.pow(10, Math.log10(r0) + (i / 49) * (Math.log10(r1) - Math.log10(r0))));
      names = templates(g, f, th, [1, 0.5, 0.3, 0.2].map((sw) => ({
        xs, ys: xs.map((rt) => Math.pow((a * rw) / (rt * Math.pow(sw, n)), 1 / m)), text: `Sw ${Math.round(sw * 100)}%`, strong: sw === 1, dash: sw === 1 ? [] : [5, 3],
      })));
    },
    extra: (r) => {
      const rt = ctx.col('rt')!.data[r], phi = ctx.col('phi')!.data[r];
      const sw = Math.pow((a * rw) / (Math.pow(phi, m) * rt), 1 / n);
      return [['Archie Sw', isNum(sw) ? fnum(Math.min(1, sw)) : '–']];
    },
  });
}

function buildPoroPerm(ctx: PlotCtx): Model {
  const th = ctx.theme;
  const phiC = ctx.col('phi');
  const pct = phiC && phiC.max > 1.5; // porosity in percent
  let names: (() => void) | null = null;
  return buildScatter(remap(ctx, { x: 'phi', y: 'perm' }), {
    logy: true,
    over: () => names?.(),
    under(g, f) {
      if (!ctx.opt<boolean>('winland')) return;
      const [p0, p1] = f.sx.domain;
      const xs = Array.from({ length: 40 }, (_, i) => Math.max(1e-3, p0 + (i / 39) * (p1 - p0)));
      // Winland: log R35 = 0.732 + 0.588 log k - 0.864 log phi(%)
      names = templates(g, f, th, [0.5, 1, 2, 5, 10, 20].map((r35) => ({
        xs, ys: xs.map((p) => Math.pow(10, (Math.log10(r35) - 0.732 + 0.864 * Math.log10(pct ? p : p * 100)) / 0.588)), text: `${r35} µm`, dash: [5, 3],
      })));
    },
    extra: (r) => {
      const k = ctx.col('perm')!.data[r], p = ctx.col('phi')!.data[r];
      const r35 = Math.pow(10, 0.732 + 0.588 * Math.log10(k) - 0.864 * Math.log10(pct ? p : p * 100));
      return [['Winland R35', isNum(r35) ? `${fnum(r35)} µm` : '–']];
    },
  });
}

// M-N plot (dt fluid 189 us/ft, fluid density 1.0, neutron fluid 1.0) - mineral points
const MN_MINERALS: [string, number, number][] = [
  ['Sandstone', 0.628, 0.81], ['Sandstone', 0.669, 0.835], ['Limestone', 0.585, 0.827], ['Dolomite', 0.516, 0.778],
  ['Anhydrite', 0.505, 0.702], ['Gypsum', 0.378, 1.015],
];

function buildMN(ctx: PlotCtx): Model {
  const dt = ctx.col('dt'), rhob = ctx.col('rhob'), nphi = ctx.col('nphi');
  if (!dt || !rhob || !nphi) return need('Bind DT, RHOB and NPHI');
  const th = ctx.theme;
  const len = dt.data.length;
  const M = computed('M', len, (r) => (0.01 * (189 - dt.data[r])) / (rhob.data[r] - 1));
  const N = computed('N', len, (r) => (1 - nphi.data[r]) / (rhob.data[r] - 1));
  const c2: PlotCtx = { ...ctx, col: (role) => (role === 'x' ? N : role === 'y' ? M : ctx.col(role)) };
  return buildScatter(c2, {
    xDomain: [0.3, 0.8], yDomain: [0.6, 1.1], xLabel: 'N', yLabel: 'M',
    over(g, f) {
      const seen = new Set<string>();
      const labels: { x: number; y: number; text: string; r: number }[] = [];
      for (const [name, n, m] of MN_MINERALS) {
        const px = f.sx(n), py = f.sy(m);
        g.fillStyle = th.ink;
        g.beginPath();
        g.moveTo(px, py - 5);
        g.lineTo(px + 4.5, py + 3);
        g.lineTo(px - 4.5, py + 3);
        g.closePath();
        g.fill();
        if (!seen.has(name)) seen.add(name), labels.push({ x: px, y: py, text: name, r: 5 });
      }
      placeLabels(g, labels, th, f);
    },
    extra: (r) => [['DT', fval(dt, r)], ['RHOB', fval(rhob, r)], ['NPHI', fval(nphi, r)]],
  });
}

function buildBuckles(ctx: PlotCtx): Model {
  const th = ctx.theme;
  let names: (() => void) | null = null;
  return buildScatter(remap(ctx, { x: 'phi', y: 'sw' }), {
    yDomain: [0, 1],
    over: () => names?.(),
    under(g, f) {
      const [p0, p1] = f.sx.domain;
      const xs = Array.from({ length: 60 }, (_, i) => Math.max(0.005, p0 + (i / 59) * (p1 - p0)));
      names = templates(g, f, th, [0.02, 0.04, 0.06, 0.08, 0.1, 0.15].map((b) => ({ xs, ys: xs.map((p) => b / p), text: `BVW ${b}`, dash: [5, 3] })));
    },
    extra: (r) => {
      const p = ctx.col('phi')!.data[r], s = ctx.col('sw')!.data[r];
      return [['BVW', fnum(p * s)]];
    },
  });
}

// ===================================================================== ternary
function buildTernary(ctx: PlotCtx): Model {
  const A = ctx.col('top'), B = ctx.col('left'), C = ctx.col('right');
  if (!A || !B || !C) return need('Bind the three components');
  const th = ctx.theme;
  const cc = ctx.col('color');
  const lab = ctx.col('label');
  const folk = ctx.opt<string>('fields') === 'folk';
  const rows = validRows(ctx.rows, A, B, C).filter((r) => A.data[r] + B.data[r] + C.data[r] > 0);
  const col = colorer(ctx, cc);
  const pts = new Points(rows.length);
  // barycentric -> unit triangle: top apex (0.5, h), left (0, 0), right (1, 0)
  const H = Math.sqrt(3) / 2;
  const tri = (a: number, b: number, c: number): [number, number] => {
    const s = a + b + c;
    return [(0.5 * a + c) / s, (H * a) / s];
  };
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows with all three components');
      g.font = FONT;
      const legH = th.look?.legend === false ? 0 : legendHeight(g, w, col.legend.length ? col.legend : undefined, col.gradient);
      const side = Math.max(40, Math.min(w - 60, (h - legH - 44) / H));
      const ox = (w - side) / 2, oy = h - 22;
      const P = (x: number, y: number): [number, number] => [ox + x * side, oy - y * side];
      drawLegend(g, w, th, col.legend.length ? col.legend : undefined, col.gradient, 8);
      // grid every 20%
      g.strokeStyle = th.grid;
      g.lineWidth = 1;
      g.beginPath();
      for (const f of [0.2, 0.4, 0.6, 0.8]) {
        for (const [p, q] of [
          [tri(f, 1 - f, 0), tri(f, 0, 1 - f)],
          [tri(0, f, 1 - f), tri(1 - f, f, 0)],
          [tri(1 - f, 0, f), tri(0, 1 - f, f)],
        ]) {
          const a = P(...p), b = P(...q);
          g.moveTo(a[0], a[1]);
          g.lineTo(b[0], b[1]);
        }
      }
      g.stroke();
      if (folk) {
        g.strokeStyle = th.ink3;
        g.beginPath();
        const seg = (p: [number, number], q: [number, number]) => {
          const a = P(...p), b = P(...q);
          g.moveTo(a[0], a[1]);
          g.lineTo(b[0], b[1]);
        };
        seg(tri(0.95, 0.05, 0), tri(0.95, 0, 0.05));
        seg(tri(0.75, 0.25, 0), tri(0.75, 0, 0.25));
        seg(tri(0.95, 0.025, 0.025), tri(0, 0.5, 0.5));
        seg(tri(0.75, 0.25 * 0.75, 0.25 * 0.25), tri(0, 0.75, 0.25));
        seg(tri(0.75, 0.25 * 0.25, 0.25 * 0.75), tri(0, 0.25, 0.75));
        g.stroke();
        g.fillStyle = th.ink3;
        g.font = FONT;
        g.textAlign = 'center';
        g.textBaseline = 'middle';
        if (side >= 220)
          for (const [t, a, b, c] of [['Ar', 0.3, 0.6, 0.1], ['LA', 0.3, 0.44, 0.26], ['FL', 0.3, 0.26, 0.44], ['Li', 0.3, 0.1, 0.6]] as [string, number, number, number][]) {
            const p = P(...tri(a, b, c));
            g.fillText(t, p[0], p[1]);
          }
      }
      // triangle
      const [ta, tl, tr] = [P(0.5, H), P(0, 0), P(1, 0)];
      g.strokeStyle = th.axis;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(...ta);
      g.lineTo(...tl);
      g.lineTo(...tr);
      g.closePath();
      g.stroke();
      g.fillStyle = th.ink;
      g.font = FONT_B;
      g.textAlign = 'center';
      g.textBaseline = 'bottom';
      g.fillText(A.name, ta[0], ta[1] - 4);
      g.textBaseline = 'top';
      g.textAlign = 'left';
      g.fillText(B.name, tl[0] - 6, tl[1] + 5);
      g.textAlign = 'right';
      g.fillText(C.name, tr[0] + 6, tr[1] + 5);
      const marked = ctx.marked;
      for (const r of rows) {
        const [px, py] = P(...tri(A.data[r], B.data[r], C.data[r]));
        pts.push(px, py, r);
        if (marked?.[r]) continue;
        dot(g, px, py, 3.5, marked ? withAlpha(col.of(r), 0.3) : col.of(r), marked ? undefined : th.surface);
      }
      if (marked) for (const r of rows) if (marked[r]) dot(g, ...P(...tri(A.data[r], B.data[r], C.data[r])), 3.5, th.mark, th.surface);
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      const s = A.data[r] + B.data[r] + C.data[r];
      const pc = (v: number) => `${((100 * v) / s).toFixed(1)}%`;
      const lines: [string, string][] = [[A.name, pc(A.data[r])], [B.name, pc(B.data[r])], [C.name, pc(C.data[r])]];
      if (folk) lines.push(['Folk class', folkClass(A.data[r] / s, B.data[r] / s, C.data[r] / s)]);
      if (cc) lines.push([cc.name, fval(cc, r)]);
      return { x: pts.xs[i], y: pts.ys[i], title: lab ? fval(lab, r) : undefined, lines, rows: [r], color: col.of(r) };
    },
    pick: (sel) => pts.select(sel),
  };
}

/** Folk (1974) sandstone class from quartz, feldspar and lithic fractions */
function folkClass(q: number, f: number, l: number): string {
  const fr = f / Math.max(f + l, 1e-9);
  if (q >= 0.95) return 'Quartzarenite';
  if (q >= 0.75) return fr >= 0.5 ? 'Subarkose' : 'Sublitharenite';
  return fr >= 0.75 ? 'Arkose' : fr >= 0.5 ? 'Lithic arkose' : fr >= 0.25 ? 'Feldspathic litharenite' : 'Litharenite';
}

// ====================================================================== Lorenz
function buildLorenz(ctx: PlotCtx): Model {
  const phi = ctx.col('phi'), k = ctx.col('perm'), d = ctx.col('depth');
  if (!phi || !k || !d) return need('Bind porosity, permeability and depth');
  const th = ctx.theme;
  const by = ctx.col('series');
  const flow = ctx.opt<string>('order') === 'flow';
  const rows = validRows(ctx.rows, phi, k, d).filter((r) => phi.data[r] >= 0 && k.data[r] >= 0);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const groups = new Map<number, number[]>();
  for (const r of rows) {
    const g = by?.kind === 'cat' ? by.data[r] : -1;
    let a = groups.get(g);
    if (!a) groups.set(g, (a = []));
    a.push(r);
  }
  const curves = [...groups.entries()].sort((a, b) => a[0] - b[0]).slice(0, 12).map(([code, rs]) => {
    rs.sort((a, b) => d.data[a] - d.data[b]);
    const hs = rs.map((r, i) => {
      const next = i + 1 < rs.length ? d.data[rs[i + 1]] - d.data[r] : i > 0 ? d.data[r] - d.data[rs[i - 1]] : 1;
      return Math.max(0, Math.min(next, 10));
    });
    const order = rs.map((_, i) => i);
    if (flow) order.sort((a, b) => k.data[rs[b]] / Math.max(phi.data[rs[b]], 1e-6) - k.data[rs[a]] / Math.max(phi.data[rs[a]], 1e-6));
    let sk = 0, sp = 0;
    for (const i of order) (sk += k.data[rs[i]] * hs[i]), (sp += phi.data[rs[i]] * hs[i]);
    const xs = [0], ys = [0], rr = [-1];
    let ck = 0, cp = 0;
    for (const i of order) {
      ck += k.data[rs[i]] * hs[i];
      cp += phi.data[rs[i]] * hs[i];
      xs.push(cp / (sp || 1));
      ys.push(ck / (sk || 1));
      rr.push(rs[i]);
    }
    let area = 0;
    for (let i = 1; i < xs.length; i++) area += ((xs[i] - xs[i - 1]) * (ys[i] + ys[i - 1])) / 2;
    const name = code >= 0 ? by!.labels![code] : 'All';
    return { name, color: code >= 0 ? col.of(rs[0]) : catColor(th, 0), xs, ys, rows: rr, lc: Math.abs(2 * (area - 0.5)) };
  });
  const pts = new Points(rows.length + curves.length);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      // the ranked coefficient block names every curve when it fits; a legend only when it does not
      const blockFits = flow && curves.length <= Math.floor(((h - 80) * 0.45) / 15) - 1;
      const f = frame(g, w, h, th, {
        x: { domain: [0, 1], label: 'Cumulative storage capacity (φh)', nice: false },
        y: { domain: [0, 1], label: 'Cumulative flow capacity (kh)', nice: false },
        legend: curves.length > 1 && !blockFits ? curves.map((c) => ({ label: c.name, color: c.color, kind: 'line' as const })) : undefined,
      });
      polyline(g, [f.sx(0), f.sx(1)], [f.sy(0), f.sy(1)], th.ink3, 1, [4, 4]);
      for (const c of curves) {
        const px = c.xs.map((v) => f.sx(v)), py = c.ys.map((v) => f.sy(v));
        polyline(g, px, py, ctx.marked ? withAlpha(c.color, 0.5) : c.color, 2);
        c.rows.forEach((r, i) => {
          if (r < 0) return;
          pts.push(px[i], py[i], r);
          if (ctx.marked?.[r]) dot(g, px[i], py[i], 3, th.mark, th.surface);
        });
      }
      // the Lorenz coefficient, said once: lower right (curves lie above the diagonal), ranked when there are several
      if (flow) {
        g.font = FONT;
        g.textAlign = 'right';
        g.textBaseline = 'alphabetic';
        const lh = 15, xr = f.right - 8;
        const fit = Math.max(0, Math.floor(((f.bottom - f.top) * 0.45) / lh) - 1);
        const list = curves.length > 1 ? [...curves].sort((a, b) => b.lc - a.lc).slice(0, fit) : [];
        let y = f.bottom - 8 - list.length * lh;
        haloText(g, list.length ? 'Lorenz coefficient' : `Lorenz coefficient ${curves[0].lc.toFixed(2)}`, xr, y, th.ink2, th.surface);
        for (const c of list) {
          y += lh;
          const s = `${c.name}  ${c.lc.toFixed(2)}`;
          haloText(g, s, xr, y, th.ink2, th.surface);
          const x1 = xr - g.measureText(s).width - 5;
          polyline(g, [x1 - 12, x1], [y - 4, y - 4], c.color, 2);
        }
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[d.name, fval(d, r)], [phi.name, fval(phi, r)], [k.name, fval(k, r)]];
      if (by) lines.unshift([by.name, fval(by, r)]);
      return { x: pts.xs[i], y: pts.ys[i], lines, rows: [r] } as Hit;
    },
    pick: (sel) => pts.select(sel),
  };
}

const COLOR = { key: 'color', label: 'Colour', kind: 'any' as const };
const LABEL = { key: 'label', label: 'Label', kind: 'cat' as const };
const TOPS = { label: 'Tops', roles: [{ key: 'well', label: 'Well', kind: 'cat' as const }, { key: 'name', label: 'Top name', kind: 'cat' as const, required: true }, { key: 'depth', label: 'Depth', kind: 'num' as const, required: true }] };
const FIT = { key: 'fit', label: 'Fit', type: 'select' as const, default: 'none', options: [['none', 'None'], ['linear', 'Linear'], ['exp', 'Exponential (log y)'], ['power', 'Power (log-log)']] as [string, string][] };

export const PETRO: PlotDef[] = [
  {
    id: 'logtrack', name: 'Log tracks', group: 'petro', glyph: 'logs', blurb: 'Curves against depth for one well, facies strip and tops',
    roles: [
      { key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'tracks', label: 'Curves', kind: 'num', required: true, multi: true },
      { key: 'well', label: 'Well', kind: 'cat' }, { key: 'facies', label: 'Facies strip', kind: 'cat' },
    ],
    second: TOPS,
    options: [{ key: 'well', label: 'Well (blank: marked or first)', type: 'text', default: '' }],
    interaction: 'xy',
    sample: { dataset: 'logs', bind: { depth: 'md', tracks: ['GR', 'RHOB', 'NPHI', 'RT', 'PHIE', 'SW'], well: 'well', facies: 'facies' }, dataset2: 'tops', bind2: { well: 'well', name: 'surface', depth: 'md' } },
    build: buildLogTrack,
  },
  {
    id: 'correlation', name: 'Well correlation', group: 'petro', glyph: 'correlation', blurb: 'One curve per well side by side, tops connected',
    roles: [{ key: 'well', label: 'Well', kind: 'cat', required: true }, { key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'curve', label: 'Curve', kind: 'num', required: true }],
    second: TOPS,
    options: [{ key: 'max', label: 'Wells shown', type: 'number', default: 6, min: 2, max: 16, step: 1 }, { key: 'flatten', label: 'Flatten on top', type: 'text', default: '' }],
    interaction: 'xy',
    sample: { dataset: 'logs', bind: { well: 'well', depth: 'tvdss', curve: 'GR' }, dataset2: 'tops', bind2: { well: 'well', name: 'surface', depth: 'tvdss' }, opts: { max: 5 } },
    build: buildCorrelation,
  },
  {
    id: 'ndx', name: 'Neutron-density crossplot', group: 'petro', glyph: 'lith', blurb: 'Lithology and porosity from NPHI and RHOB',
    roles: [{ key: 'nphi', label: 'Neutron', kind: 'num', required: true }, { key: 'rhob', label: 'Density', kind: 'num', required: true }, COLOR, { key: 'size', label: 'Size', kind: 'num' }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { nphi: 'NPHI', rhob: 'RHOB', color: 'facies' } }, build: buildND,
  },
  {
    id: 'pickett', name: 'Pickett plot', group: 'petro', glyph: 'pickett', blurb: 'Resistivity vs porosity, log-log, with Archie Sw lines',
    roles: [{ key: 'rt', label: 'Resistivity', kind: 'num', required: true }, { key: 'phi', label: 'Porosity', kind: 'num', required: true }, COLOR],
    options: [
      { key: 'rw', label: 'Rw (ohm.m)', type: 'number', default: 0.05, min: 0.001, max: 5, step: 0.005 }, { key: 'a', label: 'a', type: 'number', default: 1, min: 0.3, max: 2, step: 0.05 },
      { key: 'm', label: 'm', type: 'number', default: 2, min: 1, max: 3.5, step: 0.05 }, { key: 'n', label: 'n', type: 'number', default: 2, min: 1, max: 3.5, step: 0.05 },
    ],
    interaction: 'xy', sample: { dataset: 'logs', bind: { rt: 'RT', phi: 'PHIE', color: 'SW' } }, build: buildPickett,
  },
  {
    id: 'poroperm', name: 'Porosity-permeability', group: 'petro', glyph: 'scatter', blurb: 'Log permeability vs porosity, fits and Winland R35 lines',
    roles: [{ key: 'phi', label: 'Porosity', kind: 'num', required: true }, { key: 'perm', label: 'Permeability', kind: 'num', required: true }, COLOR, LABEL],
    options: [FIT, { key: 'winland', label: 'Winland R35 lines', type: 'bool', default: true }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { phi: 'PHIE', perm: 'PERM', color: 'facies' } }, build: buildPoroPerm,
  },
  {
    id: 'mn', name: 'M-N plot', group: 'petro', glyph: 'lith', blurb: 'Mineralogy from sonic, density and neutron',
    roles: [{ key: 'dt', label: 'Sonic', kind: 'num', required: true }, { key: 'rhob', label: 'Density', kind: 'num', required: true }, { key: 'nphi', label: 'Neutron', kind: 'num', required: true }, COLOR],
    interaction: 'xy', sample: { dataset: 'logs', bind: { dt: 'DT', rhob: 'RHOB', nphi: 'NPHI', color: 'facies' } }, build: buildMN,
  },
  {
    id: 'buckles', name: 'Buckles plot', group: 'petro', glyph: 'scatter', blurb: 'Water saturation vs porosity with bulk-volume-water lines',
    roles: [{ key: 'phi', label: 'Porosity', kind: 'num', required: true }, { key: 'sw', label: 'Water saturation', kind: 'num', required: true }, COLOR],
    interaction: 'xy', sample: { dataset: 'logs', bind: { phi: 'PHIE', sw: 'SW', color: 'zone' } }, build: buildBuckles,
  },
  {
    id: 'ternary', name: 'Ternary plot', group: 'petro', glyph: 'ternary', blurb: 'Three-part composition (QFL), optional Folk fields',
    roles: [{ key: 'top', label: 'Top apex', kind: 'num', required: true }, { key: 'left', label: 'Left apex', kind: 'num', required: true }, { key: 'right', label: 'Right apex', kind: 'num', required: true }, COLOR, LABEL],
    options: [{ key: 'fields', label: 'Classification', type: 'select', default: 'none', options: [['none', 'None'], ['folk', 'Folk (sandstone)']] }],
    interaction: 'xy', sample: { dataset: 'petrography', bind: { top: 'quartz', left: 'feldspar', right: 'lithics', color: 'facies' }, opts: { fields: 'folk' } }, build: buildTernary,
  },
  {
    id: 'lorenz', name: 'Lorenz plot', group: 'petro', glyph: 'lorenz', blurb: 'Flow vs storage capacity: heterogeneity and flow units',
    roles: [{ key: 'phi', label: 'Porosity', kind: 'num', required: true }, { key: 'perm', label: 'Permeability', kind: 'num', required: true }, { key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'series', label: 'Per', kind: 'cat' }],
    options: [{ key: 'order', label: 'Order', type: 'select', default: 'stratigraphic', options: [['stratigraphic', 'Stratigraphic (by depth)'], ['flow', 'Classic (by k/φ)']] }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { phi: 'PHIE', perm: 'PERM', depth: 'md', series: 'zone' }, opts: { order: 'flow' } }, build: buildLorenz,
  },
];
