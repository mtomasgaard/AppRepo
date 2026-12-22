/**
 * Petrophysics and geology: log tracks, well correlation, neutron-density, Pickett, poro-perm
 * (Winland R35), M-N, Buckles, ternary (QFL, Folk) and modified Lorenz plots.
 */
import { isNum } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { buildScatter } from './basic';
import {
  callout, catColor, clip, colorer, dot, drawLegend, legendHeight, extent, extentOf, fnum, FONT, FONT_B, frame, fval, haloText, labelColor, makeScale, message,
  need, placeLabels, Points, polyline, readings, sortRows, spread, validRows, withAlpha, FONT_TICK, type Scale,
} from './kit';
import { curveColor, fluidColor, lithoColor } from '$lib/charts/colors';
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
  return { name, title: name, kind: 'num', unit, data, labels: null, min, max };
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
  { re: /^(CALI|CAL|HCAL|BS|BIT|C1)$/i, dom: [6, 16] },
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

/** left gutter of a depth axis: the widest tick label, a gap, then the rotated title (they never overlap) */
function depthGutter(g: CanvasRenderingContext2D, dom: [number, number]): number {
  const wide = Math.max(g.measureText(fnum(dom[0])).width, g.measureText(fnum(dom[1])).width, g.measureText(fnum((dom[0] + dom[1]) / 2)).width);
  return Math.max(46, Math.ceil(wide) + 6 + 20);
}

// ================================================================= log tracks
/*
 * A composite log in the conventions of log displays: curves grouped into tracks by mnemonic
 * (GR, SP, caliper | depth | resistivity on a log grid | density-neutron with crossover | sonic |
 * VSH | PHIE with bulk volume water | SW | permeability), tracks touching, each curve with a header
 * scale bar in its colour and dash, standard fills, a lithology strip next to the depth, and tops
 * across all tracks named in a zone column. Option layout "separate": one curve per track.
 */
type Fam = 'gr' | 'sp' | 'cal' | 'res' | 'den' | 'neu' | 'pef' | 'dt' | 'vsh' | 'phi' | 'sw' | 'perm' | 'other';
const FAMS: [Fam, RegExp][] = [
  ['gr', /^(GR|SGR|CGR|HGR|GRC|ECGR|HSGR)(_|$)/i],
  ['sp', /^SP(_|$)/i],
  ['cal', /^(CALI|CAL|HCAL|C1|C2|BS|BIT)(_|$)/i],
  ['res', /^(RT|RD|RDEP|RMED|RSHA|RS|RM|RES|ILD|ILM|LLD|LLS|AT90|AT60|AT30|AT20|AT10|MSFL|RXO|RXOZ|HDRS|HMRS|SFL)(_|$)/i],
  ['den', /^(RHOB|RHOZ|DEN|ZDEN)(_|$)/i],
  ['neu', /^(NPHI|TNPH|NPOR|CNC|NPL|NPHIL)(_|$)/i],
  ['pef', /^(PEF|PE|PEFZ)(_|$)/i],
  ['dt', /^(DT|DTC|AC|DTCO|DT24|DTS|DTSM)(_|$)/i],
  ['vsh', /^(VSH|VCL|VSHALE|VCLAY)(_|$)/i],
  ['phi', /^(PHIE|PHIT|PHI|POR|PHIF)(_|$)/i],
  ['sw', /^(SW|SWE|SWT|SWU)(_|$)/i],
  ['perm', /^(PERM|K|KH|KLOG|KINT)(_|$)/i],
];
function famOf(c: Column): Fam {
  const f = FAMS.find(([, re]) => re.test(c.name));
  if (f) return f[0];
  const u = (c.unit ?? '').toLowerCase();
  if (/ohm/.test(u)) return 'res';
  if (/^(api|gapi)$/.test(u)) return 'gr';
  return 'other';
}
// composite tracks in display order (depth goes after the first)
const LOG_TRACKS: [string, Fam[], number][] = [
  ['gr', ['gr', 'sp', 'cal'], 1],
  ['res', ['res'], 1.1],
  ['nd', ['den', 'neu', 'pef'], 1.2],
  ['dt', ['dt'], 0.9],
  ['vsh', ['vsh'], 0.8],
  ['phi', ['phi'], 0.9],
  ['sw', ['sw'], 0.8],
  ['perm', ['perm'], 0.9],
];
/** 0 deep, 1 medium, 2 shallow resistivity */
const resRank = (n: string) => (/^(RT|RD|RDEP|ILD|LLD|AT90|HDRS)/i.test(n) ? 0 : /^(RMED|RM|ILM|AT60|AT30|AT20|HMRS)/i.test(n) ? 1 : 2);

interface Curve {
  c: Column;
  fam: Fam;
  dom: [number, number];
  log: boolean;
  color: string;
  dash: number[];
  width: number;
}
interface LTrack {
  key: string;
  curves: Curve[];
  weight: number;
}

/** r, g, b of a #rgb, #rrggbb or rgb()/rgba() colour (null for anything else) */
function rgbOf(css: string): [number, number, number] | null {
  const s = css.trim();
  if (/^#[0-9a-f]{3}$/i.test(s)) return [1, 2, 3].map((i) => parseInt(s[i] + s[i], 16)) as [number, number, number];
  if (/^#[0-9a-f]{6}/i.test(s)) return [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16)) as [number, number, number];
  const m = s.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/i);
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
}
/** a mixed b at t (0..1) as an opaque colour */
function mixCss(a: string, b: string, t: number): string {
  const x = rgbOf(a), y = rgbOf(b);
  if (!x || !y) return t < 0.5 ? a : b;
  return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * t)).join(',')})`;
}

function buildLogTrack(ctx: PlotCtx): Model {
  const d = ctx.col('depth');
  const bound = ctx.cols('tracks').slice(0, 10);
  if (!d || !bound.length) return need('Bind depth and one or more curves');
  const th = ctx.theme;
  const wellC = ctx.col('well');
  const fac = ctx.col('facies');
  const separate = ctx.opt<string>('layout') === 'separate';
  let rows = validRows(ctx.rows, d);
  let wellName = '';
  if (wellC?.kind === 'cat') {
    const k = pickWell(ctx, wellC, rows);
    rows = rows.filter((r) => wellC.data[r] === k);
    wellName = wellC.labels![k] ?? '';
  }
  rows = sortRows(rows, d);
  const n = rows.length;
  const facCol = fac?.kind === 'cat' ? colorer({ ...ctx, rows }, fac) : null;
  const tAll = topsOf(ctx);
  const tops = (tAll.get(wellName) ?? (tAll.size === 1 && tAll.has('') ? tAll.get('')! : [])).sort((a, b) => a.depth - b.depth);
  const topName = ctx.second?.col('name')?.name ?? '';
  const dDom = extent(d, rows);
  const runs = markedRuns(rows, d, ctx.marked);

  // curves: family, scale, colour and dash by convention
  let other = 0;
  const curves: Curve[] = bound.map((c) => {
    const fam = famOf(c);
    let { dom, log } = trackScale(c, rows);
    if (fam === 'res' && log && dom[0] >= 0.1 && dom[1] <= 5000) dom = [0.2, 2000];
    if (fam === 'cal' && !TRACK.some((t) => t.re.test(c.name) && t.dom)) dom = [6, 16];
    if (fam === 'pef') dom = [0, 10];
    const rk = fam === 'res' ? resRank(c.name) : 0;
    const key = fam === 'res' ? ['resD', 'resM', 'resS'][rk] : fam;
    const color = curveColor(th, key) ?? catColor(th, other++);
    const dash = fam === 'res' ? [[], [6, 3], [2, 2]][rk] : fam === 'neu' ? [6, 3] : fam === 'sp' ? [4, 3] : fam === 'cal' ? (/^(BS|BIT)/i.test(c.name) ? [2, 3] : [5, 3]) : [];
    return { c, fam, dom, log, color, dash, width: fam === 'cal' || fam === 'pef' ? 1 : 1.4 };
  });
  const tracks: LTrack[] = [];
  if (separate) for (const cv of curves) tracks.push({ key: cv.fam, curves: [cv], weight: 1 });
  else {
    for (const [key, fams, weight] of LOG_TRACKS) {
      const cs = curves.filter((cv) => fams.includes(cv.fam)).sort((a, b) => fams.indexOf(a.fam) - fams.indexOf(b.fam) || resRank(a.c.name) - resRank(b.c.name));
      if (cs.length) tracks.push({ key, curves: cs.slice(0, 3), weight });
    }
    for (const cv of curves) if (cv.fam === 'other') tracks.push({ key: 'other', curves: [cv], weight: 0.9 });
  }
  const swCol = curves.find((cv) => cv.fam === 'sw')?.c ?? null;
  // fills by convention, in the dashboard's lithology and fluid colours (neutral when domain colours are off)
  const sand = lithoColor(th, 'sand'), shale = lithoColor(th, 'shale');
  const oil = th.semantic ? fluidColor(th, 'oil') : null, water = th.semantic ? fluidColor(th, 'water') : null;
  // fills are opaque (a colour blended into the surface): dense logs draw many overlapping sample bands,
  // and translucent ones would stack up to solid colour
  const tint = (css: string, a: number) => mixCss(th.surface, css, a);
  const ramp = sand && shale ? Array.from({ length: 24 }, (_, i) => tint(mixCss(sand, shale, i / 23), 0.62)) : null;
  const hasGr = tracks.length > 0 && tracks[0].key === 'gr' && !separate;
  const nHead = Math.max(1, ...tracks.map((t) => t.curves.length));

  let geo: { x0: number; x1: number; top: number; bottom: number; y: Scale } | null = null;
  return {
    draw(g, w, h) {
      if (!n) return message(g, w, h, th, 'No samples for this well');
      g.font = FONT;
      const pad = 4, rowH = 28;
      const head = 22 + nHead * rowH, top = head, bottom = h - 6;
      const y = makeScale({ domain: dDom, nice: false, ticks: Math.max(3, Math.round((bottom - top) / 56)) }, top, bottom);
      const dw = Math.max(40, Math.ceil(Math.max(g.measureText(fnum(dDom[0])).width, g.measureText(fnum(dDom[1])).width)) + 16);
      const facW = facCol ? 14 : 0;
      const shownTops = tops.filter((t) => y(t.depth) >= top && y(t.depth) <= bottom);
      const tc = shownTops.length && w > 420 ? Math.min(118, Math.ceil(Math.max(...shownTops.map((t) => g.measureText(t.name).width))) + 18) : 0;
      const avail = Math.max(40, w - pad * 2 - dw - facW - tc);
      const sumW = tracks.reduce((s, t) => s + t.weight, 0);
      // columns left to right
      type Col = { kind: 'track'; t: LTrack; x: number; w: number } | { kind: 'depth' | 'facies' | 'tops'; x: number; w: number };
      const cols: Col[] = [];
      let x = pad;
      const addTrack = (t: LTrack) => {
        const cw = (avail * t.weight) / sumW;
        cols.push({ kind: 'track', t, x, w: cw });
        x += cw;
      };
      tracks.forEach((t, i) => {
        if (i === 0 && hasGr) addTrack(t);
        if ((i === 0 && hasGr && tracks.length >= 1) || (i === 0 && !hasGr)) {
          cols.push({ kind: 'depth', x, w: dw });
          x += dw;
          if (facW) cols.push({ kind: 'facies', x, w: facW }), (x += facW);
        }
        if (!(i === 0 && hasGr)) addTrack(t);
      });
      const x1 = x;
      if (tc) cols.push({ kind: 'tops', x, w: tc });
      geo = { x0: pad, x1, top, bottom, y };

      // depth grid: majors labelled, minors at a fifth
      const major = y.ticks;
      const step = major.length > 1 ? major[1] - major[0] : 0;
      const minor: number[] = [];
      if (step > 0) for (let v = Math.ceil(dDom[0] / (step / 5)) * (step / 5); v <= dDom[1]; v += step / 5) minor.push(v);
      const hline = (xa: number, xb: number, vs: number[], css: string) => {
        g.strokeStyle = css;
        g.lineWidth = 1;
        g.beginPath();
        for (const v of vs) {
          const py = Math.round(y(v)) + 0.5;
          if (py < top || py > bottom) continue;
          g.moveTo(xa, py);
          g.lineTo(xb, py);
        }
        g.stroke();
      };

      // well name
      g.font = FONT_B;
      g.fillStyle = th.ink;
      g.textAlign = 'left';
      g.textBaseline = 'top';
      g.fillText(clip(g, wellName, w - 2 * pad), pad, 4);

      // per-sample depth bands (gaps in the logging stay gaps)
      const py = new Float32Array(n), ph = new Float32Array(n);
      const steps: number[] = [];
      for (let i = 1; i < n; i += Math.max(1, Math.floor(n / 200))) steps.push(d.data[rows[i]] - d.data[rows[i - 1]]);
      steps.sort((a, b) => a - b);
      const med = steps.length ? steps[steps.length >> 1] : 1;
      for (let i = 0; i < n; i++) {
        const v = d.data[rows[i]];
        py[i] = y(v);
        const nx = i + 1 < n ? d.data[rows[i + 1]] : v + med;
        ph[i] = Math.max(1, y(nx - v > 5 * med ? v + med : nx) - py[i] + 0.5);
      }
      const band = (xa: (i: number) => number, xb: (i: number) => number, color: (i: number) => string | null) => {
        let last = '';
        for (let i = 0; i < n; i++) {
          const a = xa(i), b = xb(i);
          if (!isNum(a) || !isNum(b) || a === b) continue;
          const css = color(i);
          if (!css) continue;
          if (css !== last) (g.fillStyle = css), (last = css);
          g.fillRect(Math.min(a, b), py[i], Math.abs(b - a), ph[i]);
        }
      };

      for (const col of cols) {
        const { x: cx, w: cw } = col;
        // header cell
        g.fillStyle = th.surface2;
        g.fillRect(cx, 22, cw, head - 22);
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.strokeRect(Math.round(cx) + 0.5, 22.5, Math.round(cw), head - 22);
        if (col.kind === 'depth') {
          g.font = FONT_B;
          g.fillStyle = th.ink;
          g.textAlign = 'center';
          g.textBaseline = 'bottom';
          g.fillText(clip(g, d.title.toUpperCase(), cw - 4), cx + cw / 2, head - 16);
          g.font = FONT_TICK;
          g.fillStyle = th.ink3;
          if (d.unit) g.fillText(clip(g, d.unit, cw - 4), cx + cw / 2, head - 4);
          // ticks at both edges, labels centred
          g.strokeStyle = th.ink3;
          g.beginPath();
          for (const v of minor) {
            const p = Math.round(y(v)) + 0.5;
            if (p < top || p > bottom) continue;
            g.moveTo(cx, p), g.lineTo(cx + 3, p), g.moveTo(cx + cw - 3, p), g.lineTo(cx + cw, p);
          }
          for (const v of major) {
            const p = Math.round(y(v)) + 0.5;
            if (p < top || p > bottom) continue;
            g.moveTo(cx, p), g.lineTo(cx + 6, p), g.moveTo(cx + cw - 6, p), g.lineTo(cx + cw, p);
          }
          g.stroke();
          g.font = FONT_TICK;
          g.fillStyle = th.ink2;
          g.textBaseline = 'middle';
          for (const v of major) {
            const p = y(v);
            if (p >= top + 5 && p <= bottom - 5) haloText(g, fnum(v), cx + cw / 2, p, th.ink2, th.surface);
          }
        } else if (col.kind === 'facies' && facCol && fac) {
          for (let i = 0; i < n; i++) {
            g.fillStyle = facCol.of(rows[i]);
            g.fillRect(cx, py[i], cw, ph[i]);
          }
          g.save();
          g.translate(cx + cw / 2, head - 4);
          g.rotate(-Math.PI / 2);
          g.font = FONT_TICK;
          g.fillStyle = th.ink2;
          g.textAlign = 'left';
          g.textBaseline = 'middle';
          g.fillText(clip(g, fac.title, head - 26), 0, 0);
          g.restore();
        } else if (col.kind === 'tops') {
          g.font = FONT_TICK;
          g.fillStyle = th.ink2;
          g.textAlign = 'left';
          g.textBaseline = 'bottom';
          g.fillText('Tops', cx + 6, head - 4);
        } else if (col.kind === 'track') {
          const t = col.t;
          const sx = t.curves.map((cv) => makeScale({ type: cv.log ? 'log' : 'linear', domain: cv.dom, nice: false }, cx + 1, cx + cw - 1));
          // header rows: name and unit, then the scale bar in the curve's colour and dash, ends below
          t.curves.forEach((cv, k) => {
            const y0 = 22 + k * rowH;
            g.font = FONT_B;
            g.textAlign = 'center';
            g.textBaseline = 'top';
            const nm = cv.c.title, un = cv.c.unit ? ` ${cv.c.unit}` : '';
            const wn = g.measureText(nm).width;
            g.font = FONT_TICK;
            const wu = g.measureText(un).width;
            const both = wn + wu <= cw - 6;
            const sx0 = cx + cw / 2 - (both ? (wn + wu) / 2 : Math.min(wn, cw - 6) / 2);
            g.textAlign = 'left';
            g.font = FONT_B;
            g.fillStyle = th.ink;
            g.fillText(clip(g, nm, cw - 6), sx0, y0 + 3);
            if (both) {
              g.font = FONT_TICK;
              g.fillStyle = th.ink3;
              g.fillText(un, sx0 + wn, y0 + 4);
            }
            polyline(g, [cx + 4, cx + cw - 4], [y0 + 17.5, y0 + 17.5], cv.color, 2, cv.dash);
            g.font = FONT_TICK;
            g.fillStyle = th.ink3;
            g.textBaseline = 'top';
            const e0 = fnum(cv.dom[0]), e1 = fnum(cv.dom[1]);
            if (g.measureText(e0).width + g.measureText(e1).width + 10 < cw) {
              g.textAlign = 'left';
              g.fillText(e0, cx + 3, y0 + 19);
              g.textAlign = 'right';
              g.fillText(e1, cx + cw - 3, y0 + 19);
            }
          });
          g.save();
          g.beginPath();
          g.rect(cx, top, cw, bottom - top);
          g.clip();
          // grid: depth minors and majors; decades on log tracks, quarters on linear ones
          hline(cx, cx + cw, minor, withAlpha(th.grid, 0.55));
          hline(cx, cx + cw, major, th.grid);
          const lead = t.curves[0];
          const s0 = sx[0];
          g.beginPath();
          if (lead.log) {
            const lo = Math.log10(Math.min(lead.dom[0], lead.dom[1])), hi = Math.log10(Math.max(lead.dom[0], lead.dom[1]));
            g.strokeStyle = withAlpha(th.grid, 0.6);
            for (let e = Math.floor(lo); e < Math.ceil(hi); e++)
              for (let m = 2; m <= 9; m++) {
                const v = m * Math.pow(10, e);
                if (v <= Math.pow(10, lo) || v >= Math.pow(10, hi)) continue;
                const p = Math.round(s0(v)) + 0.5;
                g.moveTo(p, top), g.lineTo(p, bottom);
              }
            g.stroke();
            g.beginPath();
            g.strokeStyle = th.grid;
            for (let e = Math.ceil(lo); e <= Math.floor(hi); e++) {
              const p = Math.round(s0(Math.pow(10, e))) + 0.5;
              g.moveTo(p, top), g.lineTo(p, bottom);
            }
          } else {
            g.strokeStyle = th.grid;
            for (const f of [0.25, 0.5, 0.75]) {
              const p = Math.round(cx + f * cw) + 0.5;
              g.moveTo(p, top), g.lineTo(p, bottom);
            }
          }
          g.stroke();
          // fills
          const xv = (k: number) => (i: number) => {
            const v = t.curves[k].c.data[rows[i]];
            return t.curves[k].log && !(v > 0) ? Number.NaN : sx[k](v);
          };
          const ix = (k: number, fam: Fam) => t.curves.findIndex((cv, j) => j >= k && cv.fam === fam);
          const gi = ix(0, 'gr');
          if (gi >= 0) {
            const cv = t.curves[gi];
            const span = cv.dom[1] - cv.dom[0];
            band(() => cx, xv(gi), (i) => {
              const v = cv.c.data[rows[i]];
              if (!isNum(v)) return null;
              if (!ramp) return tint(cv.color, 0.16);
              return ramp[Math.max(0, Math.min(23, Math.round(((v - cv.dom[0]) / span) * 23)))];
            });
          }
          const di = ix(0, 'den'), ni = ix(0, 'neu');
          if (di >= 0 && ni >= 0) {
            const xd = xv(di), xn = xv(ni);
            const cross = tint(sand ?? t.curves[di].color, sand ? 0.6 : 0.18), sh = tint(shale ?? th.other, shale ? 0.3 : 0.14);
            band(xd, xn, (i) => (xd(i) < xn(i) ? cross : sh));
          }
          const vi = ix(0, 'vsh');
          if (vi >= 0) {
            const cv = t.curves[vi];
            const fs = tint(shale ?? cv.color, shale ? 0.5 : 0.16), fd = sand ? tint(sand, 0.3) : '';
            band(() => sx[vi](0), xv(vi), () => fs);
            if (sand) band(xv(vi), () => sx[vi](1), () => fd);
          }
          const pi = ix(0, 'phi');
          if (pi >= 0) {
            const cv = t.curves[pi];
            const x0v = sx[pi](0);
            if (swCol && oil && water) {
              const bvw = (i: number) => {
                const r = rows[i];
                const p = cv.c.data[r], s = swCol.data[r];
                return isNum(p) && isNum(s) ? sx[pi](p * Math.min(1, Math.max(0, s))) : Number.NaN;
              };
              const fo = tint(oil, 0.42), fw = tint(water, 0.28);
              band(xv(pi), bvw, () => fo);
              band(bvw, () => x0v, () => fw);
            } else {
              const fp = tint(cv.color, 0.22);
              band(xv(pi), () => x0v, () => fp);
            }
          }
          const si = ix(0, 'sw');
          if (si >= 0) {
            const cv = t.curves[si];
            const fo = tint(oil ?? cv.color, oil ? 0.42 : 0.16), fw = water ? tint(water, 0.2) : '';
            band(() => sx[si](1), xv(si), () => fo);
            if (water) band(xv(si), () => sx[si](0), () => fw);
          }
          // marked intervals
          for (const [a, b] of runs) {
            g.fillStyle = withAlpha(th.mark, 0.18);
            g.fillRect(cx, y(a) - 1, cw, Math.max(2, y(b) - y(a) + 2));
          }
          // curves
          t.curves.forEach((cv, k) => {
            const f = xv(k);
            const px = new Float32Array(n);
            for (let i = 0; i < n; i++) px[i] = f(i);
            polyline(g, px, py, ctx.marked ? withAlpha(cv.color, 0.7) : cv.color, cv.width, cv.dash);
          });
          g.restore();
        }
        // body border
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.strokeRect(Math.round(cx) + 0.5, top + 0.5, Math.round(cw), bottom - top - 1);
      }

      // tops: a line across the tracks, the name in the tops column (zones tinted below their top)
      g.font = FONT_TICK;
      g.textBaseline = 'middle';
      const tcol = cols.find((c) => c.kind === 'tops');
      if (tcol) {
        shownTops.forEach((t, i) => {
          const a = Math.max(top, y(t.depth)), b = i + 1 < shownTops.length ? y(shownTops[i + 1].depth) : bottom;
          g.fillStyle = withAlpha(topColor(ctx, t, topName), 0.1);
          g.fillRect(tcol.x + 1, a, tcol.w - 1, Math.max(0, b - a));
        });
      }
      const ly = spread(shownTops.map((t) => y(t.depth)), 13, top + 7, bottom - 7);
      shownTops.forEach((t, i) => {
        const p = Math.round(y(t.depth)) + 0.5;
        const css = topColor(ctx, t, topName);
        g.strokeStyle = css;
        g.lineWidth = 1.25;
        g.beginPath();
        g.moveTo(pad, p);
        g.lineTo(tcol ? tcol.x + 5 : x1, p);
        if (tcol) g.lineTo(tcol.x + 9, ly[i]);
        g.stroke();
        if (tcol) {
          g.textAlign = 'left';
          haloText(g, clip(g, t.name, tcol.w - 14), tcol.x + 12, ly[i], th.ink, th.surface);
        } else {
          g.textAlign = 'right';
          haloText(g, t.name, x1 - 3, ly[i] - 7, th.ink, th.surface);
        }
      });
    },
    hit(px, pyy) {
      if (!geo || pyy < geo.top || pyy > geo.bottom || px < geo.x0 || px > geo.x1) return null;
      const r = nearestByDepth(rows, d, geo.y.invert(pyy));
      if (r < 0) return null;
      const lines: [string, string][] = curves.map((cv) => [cv.c.title, fval(cv.c, r)]);
      if (fac) lines.unshift([fac.title, fval(fac, r)]);
      const t = [...tops].reverse().find((tt) => tt.depth <= d.data[r]);
      if (t) lines.push(['Below', t.name]);
      return { x: px, y: geo.y(d.data[r]), title: `${wellName} · ${fnum(d.data[r])} ${d.unit ?? ''}`, lines, rows: [r] };
    },
    pick(sel) {
      if (!geo) return null;
      const ys = sel.kind === 'rect' ? [sel.y0, sel.y1] : sel.pts.map((p) => p[1]);
      const a = geo.y.invert(Math.min(...ys)), b = geo.y.invert(Math.max(...ys));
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
  const fam = famOf(curve);
  const cColor = curveColor(th, fam === 'res' ? 'resD' : fam) ?? catColor(th, 0);
  const tint = (css: string, a: number) => mixCss(th.surface, css, a);
  const sand = lithoColor(th, 'sand'), shale = lithoColor(th, 'shale');
  const ramp = fam === 'gr' && sand && shale ? Array.from({ length: 24 }, (_, i) => tint(mixCss(sand, shale, i / 23), 0.62)) : null;
  const plainFill = tint(cColor, 0.18);
  const flatOn = !!flatten && wells.some((x) => x.flat);
  let geo: { left: number; cw: number; gap: number; top: number; bottom: number; y: Scale } | null = null;
  return {
    draw(g, w, h) {
      if (!wells.length) return message(g, w, h, th, 'No wells');
      g.font = FONT;
      const head = 54, top = head + 1, bottom = h - 6;
      const left = depthGutter(g, dDom);
      const names = [...new Set(wells.flatMap((wl) => wl.tops.map((t) => t.name)))];
      const tc = names.length && w > 520 ? Math.min(118, Math.ceil(Math.max(...names.map((s) => g.measureText(s).width))) + 16) : 0;
      const gap = Math.min(70, Math.max(22, (w - left - tc) * 0.09));
      const cw = (w - left - 6 - tc - gap * (wells.length - 1)) / wells.length;
      const y = makeScale({ domain: dDom, nice: false, ticks: Math.max(3, Math.round((bottom - top) / 56)) }, top, bottom);
      geo = { left, cw, gap, top, bottom, y };
      const xOf = (i: number) => left + i * (cw + gap);
      const major = y.ticks;
      const step = major.length > 1 ? major[1] - major[0] : 0;
      const minor: number[] = [];
      if (step > 0) for (let v = Math.ceil(dDom[0] / (step / 5)) * (step / 5); v <= dDom[1]; v += step / 5) minor.push(v);
      // depth axis: labels, minor and major ticks, title
      g.fillStyle = th.ink2;
      g.font = FONT_TICK;
      g.textAlign = 'right';
      g.textBaseline = 'middle';
      g.strokeStyle = th.ink3;
      g.lineWidth = 1;
      g.beginPath();
      for (const v of minor) {
        const p = Math.round(y(v)) + 0.5;
        if (p >= top && p <= bottom) g.moveTo(left - 3, p), g.lineTo(left, p);
      }
      for (const v of major) {
        const p = Math.round(y(v)) + 0.5;
        if (p < top || p > bottom) continue;
        g.moveTo(left - 6, p), g.lineTo(left, p);
        g.fillText(fnum(v), left - 8, p);
      }
      g.stroke();
      g.save();
      g.translate(10, (top + bottom) / 2);
      g.rotate(-Math.PI / 2);
      g.textAlign = 'center';
      g.font = FONT;
      g.fillText(clip(g, flatOn ? `${d.title} below ${flatten}` : `${d.title}${d.unit ? ` (${d.unit})` : ''}`, bottom - top), 0, 0);
      g.restore();

      // zones: tinted from each top to the next, inside the wells and across the gaps between them
      const zoneCss = (t: Top) => tint(topColor(ctx, t, topName), 0.14);
      wells.forEach((wl, i) => {
        const x0 = xOf(i);
        wl.tops.forEach((t, k) => {
          const nx = wl.tops[k + 1];
          if (!nx) return;
          const a = Math.max(top, y(sd(i, t.depth))), b = Math.min(bottom, y(sd(i, nx.depth)));
          if (b <= a) return;
          g.fillStyle = zoneCss(t);
          g.fillRect(x0, a, cw, b - a);
        });
      });
      for (let i = 0; i + 1 < wells.length; i++) {
        const xa = xOf(i) + cw, xb = xOf(i + 1);
        const A = wells[i].tops, B = wells[i + 1].tops;
        const both = A.filter((t) => B.some((u) => u.name === t.name));
        both.forEach((t, k) => {
          const nx = both[k + 1];
          if (!nx) return;
          const u = B.find((v) => v.name === t.name)!, un = B.find((v) => v.name === nx.name)!;
          g.fillStyle = zoneCss(t);
          g.beginPath();
          g.moveTo(xa, y(sd(i, t.depth)));
          g.lineTo(xb, y(sd(i + 1, u.depth)));
          g.lineTo(xb, y(sd(i + 1, un.depth)));
          g.lineTo(xa, y(sd(i, nx.depth)));
          g.closePath();
          g.fill();
        });
        // correlation lines (same top name)
        for (const t of A) {
          const u = B.find((v) => v.name === t.name);
          if (!u) continue;
          g.strokeStyle = topColor(ctx, t, topName);
          g.lineWidth = 1.25;
          g.beginPath();
          g.moveTo(xa, y(sd(i, t.depth)));
          g.lineTo(xb, y(sd(i + 1, u.depth)));
          g.stroke();
        }
      }

      wells.forEach((wl, i) => {
        const x0 = xOf(i);
        const sx = makeScale({ type: cs.log ? 'log' : 'linear', domain: cs.dom, nice: false }, x0 + 1, x0 + cw - 1);
        // header cell: well name, curve and unit, the scale bar, its ends
        g.fillStyle = th.surface2;
        g.fillRect(x0, 0, cw, head);
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.strokeRect(Math.round(x0) + 0.5, 0.5, Math.round(cw), head);
        g.font = FONT_B;
        g.fillStyle = th.ink;
        g.textAlign = 'center';
        g.textBaseline = 'top';
        // a long well name may run over the gap beside its column
        const nmW = g.measureText(wl.name).width;
        if (nmW > cw - 6) g.font = `600 10px ${th.fontFamily || 'system-ui, sans-serif'}`;
        haloText(g, clip(g, wl.name, cw + gap - 6), x0 + cw / 2, 5, th.ink, th.surface2);
        g.font = FONT_TICK;
        g.fillStyle = th.ink3;
        g.fillText(clip(g, `${curve.title}${curve.unit ? ` ${curve.unit}` : ''}`, cw - 6), x0 + cw / 2, 21);
        polyline(g, [x0 + 4, x0 + cw - 4], [head - 15.5, head - 15.5], cColor, 2);
        const e0 = fnum(cs.dom[0]), e1 = fnum(cs.dom[1]);
        if (g.measureText(e0).width + g.measureText(e1).width + 10 < cw) {
          g.textBaseline = 'top';
          g.textAlign = 'left';
          g.fillText(e0, x0 + 3, head - 13);
          g.textAlign = 'right';
          g.fillText(e1, x0 + cw - 3, head - 13);
        }
        // body: depth grid, fill, marking, curve, tops, TD
        g.save();
        g.beginPath();
        g.rect(x0, top, cw, bottom - top);
        g.clip();
        g.lineWidth = 1;
        for (const [vs, css] of [[minor, withAlpha(th.grid, 0.55)], [major, th.grid]] as [number[], string][]) {
          g.strokeStyle = css;
          g.beginPath();
          for (const v of vs) {
            const p = Math.round(y(v)) + 0.5;
            g.moveTo(x0, p), g.lineTo(x0 + cw, p);
          }
          g.stroke();
        }
        const pts: [number, number][] = [];
        const vals: number[] = [];
        for (const r of wl.rows) {
          const v = curve.data[r];
          if (!isNum(v) || (cs.log && v <= 0)) continue;
          pts.push([sx(v), y(sd(i, d.data[r]))]);
          vals.push(v);
        }
        // fill from the track's left edge to the curve: the GR lithology ramp, else a light tint
        const span = cs.dom[1] - cs.dom[0];
        let last = '';
        for (let k = 0; k < pts.length; k++) {
          const [px, py] = pts[k];
          const nyy = k + 1 < pts.length ? pts[k + 1][1] : py + 1;
          const css = ramp ? ramp[Math.max(0, Math.min(23, Math.round(((vals[k] - cs.dom[0]) / span) * 23)))] : plainFill;
          if (css !== last) (g.fillStyle = css), (last = css);
          g.fillRect(x0, py, px - x0, Math.max(1, Math.min(nyy - py, 6) + 0.5));
        }
        for (const r of wl.rows)
          if (ctx.marked?.[r]) {
            g.fillStyle = withAlpha(th.mark, 0.25);
            g.fillRect(x0, y(sd(i, d.data[r])) - 1, cw, 2);
          }
        polyline(g, pts.map((p) => p[0]), pts.map((p) => p[1]), ctx.marked ? withAlpha(cColor, 0.7) : cColor, 1.25);
        for (const t of wl.tops) {
          const p = Math.round(y(sd(i, t.depth))) + 0.5;
          g.strokeStyle = topColor(ctx, t, topName);
          g.lineWidth = 1.25;
          g.beginPath();
          g.moveTo(x0, p);
          g.lineTo(x0 + cw, p);
          g.stroke();
        }
        g.restore();
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.strokeRect(Math.round(x0) + 0.5, top + 0.5, Math.round(cw), bottom - top - 1);
        if (wl.rows.length) {
          const td = d.data[wl.rows[wl.rows.length - 1]];
          const p = y(sd(i, td));
          if (p < bottom - 14) {
            g.font = FONT_TICK;
            g.textAlign = 'center';
            g.textBaseline = 'top';
            haloText(g, `TD ${fnum(td)}`, x0 + cw / 2, p + 3, th.ink3, th.surface);
          }
        }
      });

      // flattening datum
      if (flatOn) {
        const p = Math.round(y(0)) + 0.5;
        polyline(g, [left, xOf(wells.length - 1) + cw], [p, p], th.ink, 1.5, [8, 4]);
        g.font = FONT_B;
        g.textAlign = 'left';
        g.textBaseline = 'bottom';
        haloText(g, `Datum: ${flatten}`, left + 4, p - 3, th.ink, th.surface);
      }
      // top names: in the column on the right for tops of the last well, else inside the last well that has them
      g.font = FONT_TICK;
      g.textBaseline = 'middle';
      const lastX = xOf(wells.length - 1) + cw;
      const right: { name: string; y: number; css: string }[] = [];
      const inner: { name: string; x: number; y: number }[] = [];
      const seen = new Set<string>();
      for (let i = wells.length - 1; i >= 0; i--)
        for (const t of wells[i].tops) {
          if (seen.has(t.name)) continue;
          seen.add(t.name);
          if (i === wells.length - 1 && tc) right.push({ name: t.name, y: y(sd(i, t.depth)), css: topColor(ctx, t, topName) });
          else inner.push({ name: t.name, x: xOf(i) + cw - 3, y: y(sd(i, t.depth)) - 7 });
        }
      const ry = spread(right.map((e) => e.y), 13, top + 7, bottom - 7);
      right.forEach((e, k) => {
        g.strokeStyle = e.css;
        g.lineWidth = 1.25;
        g.beginPath();
        g.moveTo(lastX, Math.round(e.y) + 0.5);
        g.lineTo(lastX + 5, Math.round(e.y) + 0.5);
        g.lineTo(lastX + 9, ry[k]);
        g.stroke();
        g.textAlign = 'left';
        haloText(g, clip(g, e.name, tc - 12), lastX + 11, ry[k], th.ink, th.surface);
      });
      const iy = spread(inner.map((e) => e.y), 13, top + 7, bottom - 7);
      inner.forEach((e, k) => {
        g.textAlign = 'right';
        haloText(g, e.name, e.x, iy[k], th.ink, th.surface);
      });
    },
    hit(px, py) {
      if (!geo || py < geo.top || py > geo.bottom) return null;
      const i = Math.floor((px - geo.left) / (geo.cw + geo.gap));
      if (i < 0 || i >= wells.length || px - geo.left - i * (geo.cw + geo.gap) > geo.cw) return null;
      const wl = wells[i];
      const r = nearestByDepth(wl.rows, d, geo.y.invert(py) + wl.shift);
      if (r < 0) return null;
      return { x: px, y: geo.y(sd(i, d.data[r])), title: `${wl.name} · ${fnum(d.data[r])} ${d.unit ?? ''}`, lines: [[curve.title, fval(curve, r)]], rows: [r] };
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
  // where gas and shale move a point on this chart (gas: lower neutron and density; shale: higher neutron)
  const arrow = (g: CanvasRenderingContext2D, x: number, y: number, dx: number, dy: number, text: string, align: CanvasTextAlign) => {
    const ink = th.ink2, L = Math.hypot(dx, dy), ux = dx / L, uy = dy / L;
    polyline(g, [x, x + dx], [y, y + dy], ink, 1.25);
    g.fillStyle = ink;
    g.beginPath();
    g.moveTo(x + dx, y + dy);
    g.lineTo(x + dx - 6 * ux + 3 * uy, y + dy - 6 * uy - 3 * ux);
    g.lineTo(x + dx - 6 * ux - 3 * uy, y + dy - 6 * uy + 3 * ux);
    g.closePath();
    g.fill();
    g.font = FONT;
    g.textAlign = align;
    g.textBaseline = 'middle';
    haloText(g, text, x + dx + (align === 'right' ? -4 : 4), y + dy, ink, th.surface);
  };
  return buildScatter(remap(ctx, { x: 'nphi', y: 'rhob' }), {
    xDomain: [-0.05, 0.45], yDomain: [1.9, 3.0], reverseY: true,
    over: (g, f) => {
      names?.();
      // lower left is empty on this chart (no rock is that dense at that neutron): the reading key goes there
      const x = f.left + 46, y = f.bottom - 26;
      arrow(g, x, y, -22, -16, 'Gas', 'right');
      arrow(g, x, y, 24, 8, 'Shale', 'left');
    },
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
    over: (g, f) => {
      names?.();
      // the Archie parameters the lines are drawn with, and the porosity exponent as the lines' slope
      callout(g, th, `a ${fnum(a)} · m ${fnum(m)} · n ${fnum(n)} · Rw ${fnum(rw)} Ω·m`, f.right - 6, f.top + 8, 'right');
    },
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
    // log k against porosity climbs to the upper right, so the lower right is free for the fit
    eqCorner: 'br',
    eqNames: ['φ', 'k'],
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
        // the quartz-rich fields are too small to hold a name: named just outside the edges they touch
        if (side >= 220) {
          const sa = P(...tri(0.85, 0.15, 0)), sl = P(...tri(0.85, 0, 0.15)), q = P(...tri(0.975, 0.025, 0));
          g.textAlign = 'right';
          g.fillText('SA', sa[0] - 7, sa[1]);
          g.fillText('Q', q[0] - 7, q[1]);
          g.textAlign = 'left';
          g.fillText('SL', sl[0] + 7, sl[1]);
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
      g.fillText(A.title, ta[0], ta[1] - 4);
      g.textBaseline = 'top';
      g.textAlign = 'left';
      g.fillText(B.title, tl[0] - 6, tl[1] + 5);
      g.textAlign = 'right';
      g.fillText(C.title, tr[0] + 6, tr[1] + 5);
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
      const lines: [string, string][] = [[A.title, pc(A.data[r])], [B.title, pc(B.data[r])], [C.title, pc(C.data[r])]];
      if (folk) lines.push(['Folk class', folkClass(A.data[r] / s, B.data[r] / s, C.data[r] / s)]);
      if (cc) lines.push([cc.title, fval(cc, r)]);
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
        if (curves.length > 1) readings(g, th, f, 'Lorenz coefficient', [...curves].sort((a, b) => b.lc - a.lc).map((c) => ({ text: `${c.name}  ${c.lc.toFixed(2)}`, color: c.color })), 'br', 0.45);
        else callout(g, th, `Lorenz coefficient ${curves[0].lc.toFixed(2)}`, f.right - 8, f.bottom - 8, 'right', 'alphabetic');
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[d.title, fval(d, r)], [phi.title, fval(phi, r)], [k.title, fval(k, r)]];
      if (by) lines.unshift([by.title, fval(by, r)]);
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
    options: [
      { key: 'well', label: 'Well (blank: marked or first)', type: 'text', default: '' },
      { key: 'layout', label: 'Tracks', type: 'select', default: 'composite', options: [['composite', 'Composite (curves grouped by kind)'], ['separate', 'One track per curve']] },
    ],
    interaction: 'xy',
    sample: { dataset: 'logs', bind: { depth: 'md', tracks: ['GR', 'RT', 'RHOB', 'NPHI', 'VSH', 'PHIE', 'SW'], well: 'well', facies: 'facies' }, dataset2: 'tops', bind2: { well: 'well', name: 'surface', depth: 'md' } },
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
    interaction: 'xy', sample: { dataset: 'logs', bind: { phi: 'PHIE', perm: 'PERM', color: 'facies' }, opts: { fit: 'exp' } }, build: buildPoroPerm,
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
