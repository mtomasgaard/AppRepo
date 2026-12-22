/** Uncertainty and sensitivity: tornado (one-at-a-time and Monte Carlo), spider and fan charts. */
import { midTitle } from '$lib/data/names';
import { isNum, pearson, qSorted, spearman } from '$lib/data/stats';
import {
  bar, Boxes, catColor, clip, extentOf, fnum, FONT, frame, fval, haloText, label, lutColor, message, need, Points,
  polyline, spread, validRows, withAlpha, axisType, type Frame,
} from './kit';
import { buildLine } from './basic';
import type { Model, PlotCtx, PlotDef } from './types';

// ==================================================================== tornado
/** One-at-a-time sensitivity: low / high case of the output per parameter, bars from the base case. */
function buildTornado(ctx: PlotCtx): Model {
  const cat = ctx.col('parameter');
  const lo = ctx.col('low');
  const hi = ctx.col('high');
  if (!cat || !lo || !hi) return need('Bind parameter, low and high');
  const baseC = ctx.col('base');
  const loIn = ctx.col('low_input');
  const hiIn = ctx.col('high_input');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, cat, lo, hi);
  const top = ctx.opt<number>('top') ?? 12;
  let base = ctx.opt<number>('base');
  if (!isNum(base as number) || base === 0) {
    const bs = baseC ? Array.from(rows, (r) => baseC.data[r]).filter(isNum) : [];
    base = bs.length ? bs.reduce((a, b) => a + b, 0) / bs.length : (Array.from(rows, (r) => (lo.data[r] + hi.data[r]) / 2).reduce((a, b) => a + b, 0) / Math.max(1, rows.length));
  }
  const b0 = base as number;
  const items = Array.from(rows, (r) => ({ r, name: fval(cat, r), lo: lo.data[r], hi: hi.data[r], swing: Math.abs(hi.data[r] - lo.data[r]) }))
    .sort((a, b) => b.swing - a.swing)
    .slice(0, top);
  const cLo = catColor(th, 0), cHi = catColor(th, 1);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      if (!items.length) return message(g, w, h, th, 'No parameters');
      g.font = FONT;
      const labW = Math.min(w * 0.35, Math.max(...items.map((it) => g.measureText(it.name).width)) + 12);
      const xs = items.flatMap((it) => [it.lo, it.hi]).concat(b0);
      // room for the value labels outside both ends, in pixels, so they never meet the names
      const valW = Math.max(...items.flatMap((it) => [g.measureText(fnum(it.lo)).width, g.measureText(fnum(it.hi)).width])) + 10;
      const plotW = Math.max(60, w - labW - 30);
      const [mn, mx] = extentOf(xs);
      const pad = ((mx - mn || 1) * valW) / Math.max(20, plotW - 2 * valW);
      const [a, b] = [mn - pad, mx + pad];
      g.save();
      g.translate(labW, 0);
      const f = frame(g, w - labW, h, th, {
        x: { domain: [a, b], label: `${ctx.opt<string>('output') || 'Output'}${lo.unit ? ` (${lo.unit})` : ''}` },
        y: { domain: [0, 1], hidden: true },
        legend: [{ label: 'Low case', color: cLo, kind: 'box' }, { label: 'High case', color: cHi, kind: 'box' }],
      });
      const band = (f.bottom - f.top) / items.length;
      const bh = Math.min(26, band * 0.66);
      const x0 = f.sx(b0);
      items.forEach((it, i) => {
        const cy = f.top + band * (i + 0.5);
        const marked = ctx.marked?.[it.r] === 1;
        // the side nearer the base first, so both ends stay visible when they fall on one side
        for (const [v, c, isLo] of [[it.lo, cLo, true], [it.hi, cHi, false]] as [number, string, boolean][]) {
          const px = f.sx(v);
          bar(g, x0, cy - bh / 2, bh, px, marked ? th.mark : ctx.marked ? withAlpha(c, 0.35) : c, true);
          boxes.add(Math.min(x0, px) + labW, cy - bh / 2, Math.abs(px - x0), bh, [it.r], () => ({
            x: px + labW, y: cy, title: it.name, color: c,
            lines: [
              [isLo ? 'Low case' : 'High case', fnum(v)],
              ['Base', fnum(b0)],
              ['Swing', fnum(it.swing)],
              ...(loIn && hiIn ? [['Input', `${fval(loIn, it.r)} → ${fval(hiIn, it.r)}`] as [string, string]] : []),
            ],
          }));
        }
        // value labels at both ends, outside the bars
        g.font = FONT;
        g.textBaseline = 'middle';
        const pl = f.sx(Math.min(it.lo, it.hi)), ph = f.sx(Math.max(it.lo, it.hi));
        const left = Math.min(pl, x0), right = Math.max(ph, x0);
        g.textAlign = 'right';
        haloText(g, fnum(Math.min(it.lo, it.hi)), left - 4, cy, th.ink2, th.surface);
        g.textAlign = 'left';
        haloText(g, fnum(Math.max(it.lo, it.hi)), right + 4, cy, th.ink2, th.surface);
        // parameter name in the gutter
        g.textAlign = 'right';
        g.fillStyle = th.ink;
        g.fillText(clip(g, it.name, labW - 10), f.left - 8, cy);
      });
      // base line
      g.strokeStyle = th.ink2;
      g.lineWidth = 1;
      g.setLineDash([3, 3]);
      g.beginPath();
      g.moveTo(Math.round(x0) + 0.5, f.top - 4);
      g.lineTo(Math.round(x0) + 0.5, f.bottom);
      g.stroke();
      g.setLineDash([]);
      g.restore();
    },
    hit(x, y) {
      const b = boxes.at(x, y);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ============================================================ MC sensitivity
/** Monte Carlo sensitivity: rank correlation (or share of variance) of each input with the output. */
function buildTornadoMC(ctx: PlotCtx): Model {
  const out = ctx.col('output');
  const ins = ctx.cols('inputs');
  if (!out || !ins.length) return need('Bind an output and the inputs');
  const th = ctx.theme;
  const method = ctx.opt<string>('method') ?? 'spearman';
  const rows = validRows(ctx.rows, out, ...ins);
  const ys = Array.from(rows, (r) => out.data[r]);
  let items = ins.filter((c) => c.name !== out.name).map((c) => {
    const xs = Array.from(rows, (r) => c.data[r]);
    const r = method === 'pearson' ? pearson(xs, ys) : spearman(xs, ys);
    return { name: c.title, r: isNum(r) ? r : 0 };
  });
  if (method === 'variance') {
    const tot = items.reduce((s, it) => s + it.r * it.r, 0) || 1;
    items = items.map((it) => ({ ...it, r: (Math.sign(it.r) * it.r * it.r) / tot }));
  }
  items.sort((a, b) => Math.abs(b.r) - Math.abs(a.r));
  const neg = lutColor('diverging', 0.2), pos = lutColor('diverging', 0.8);
  const boxes = new Boxes();
  const xLab = method === 'variance' ? `Share of variance of ${midTitle(out)}` : `${method === 'pearson' ? 'Pearson' : 'Rank'} correlation with ${midTitle(out)}`;
  return {
    draw(g, w, h) {
      boxes.reset();
      if (rows.length < 3) return message(g, w, h, th, 'Too few rows');
      g.font = FONT;
      const labW = Math.min(w * 0.3, Math.max(...items.map((it) => g.measureText(it.name).width)) + 12);
      g.save();
      g.translate(labW, 0);
      const f = frame(g, w - labW, h, th, {
        x: { domain: [-1, 1], label: xLab, fmt: (v) => (method === 'variance' ? `${Math.round(Math.abs(v) * 100)}%` : fnum(v)) },
        y: { domain: [0, 1], hidden: true },
        legend: [{ label: 'Raises output', color: pos, kind: 'box' }, { label: 'Lowers output', color: neg, kind: 'box' }],
      });
      const band = (f.bottom - f.top) / Math.max(items.length, 1);
      const bh = Math.min(24, band * 0.66);
      const x0 = f.sx(0);
      items.forEach((it, i) => {
        const cy = f.top + band * (i + 0.5);
        const px = f.sx(it.r);
        bar(g, x0, cy - bh / 2, bh, px, it.r >= 0 ? pos : neg, true);
        boxes.add(Math.min(x0, px) + labW, cy - bh / 2, Math.abs(px - x0), bh, [], () => ({
          x: px + labW, y: cy, title: it.name, color: it.r >= 0 ? pos : neg,
          lines: [[method === 'variance' ? 'Share' : 'r', method === 'variance' ? `${(it.r * 100).toFixed(1)}%` : fnum(it.r)], ['Samples', String(rows.length)]],
        }));
        g.font = FONT;
        g.textBaseline = 'middle';
        g.textAlign = it.r >= 0 ? 'left' : 'right';
        haloText(g, method === 'variance' ? `${Math.round(Math.abs(it.r) * 100)}%` : fnum(it.r), px + (it.r >= 0 ? 4 : -4), cy, th.ink2, th.surface);
        g.textAlign = 'right';
        g.fillStyle = th.ink;
        g.fillText(clip(g, it.name, labW - 10), f.left - 8, cy);
      });
      g.strokeStyle = th.axis;
      g.beginPath();
      g.moveTo(Math.round(x0) + 0.5, f.top);
      g.lineTo(Math.round(x0) + 0.5, f.bottom);
      g.stroke();
      g.restore();
    },
    hit(x, y) {
      return boxes.at(x, y)?.hit() ?? null;
    },
  };
}

// ======================================================================= fan
/** Ensemble fan: P90-P10 (and P95-P5) bands and the P50 line through many realizations. */
function buildFan(ctx: PlotCtx): Model {
  const x = ctx.col('x');
  const y = ctx.col('y');
  if (!x || !y) return need('Bind x and y');
  const real = ctx.col('realization');
  const th = ctx.theme;
  const wide = ctx.opt<string>('bands') === 'p5p95';
  const showLines = ctx.opt<boolean>('lines');
  const rows = validRows(ctx.rows, x, y);
  // group by x
  const byX = new Map<number, number[]>();
  for (const r of rows) {
    const k = x.data[r];
    let a = byX.get(k);
    if (!a) byX.set(k, (a = []));
    a.push(r);
  }
  const xs = [...byX.keys()].sort((a, b) => a - b);
  const qs = wide ? [0.05, 0.1, 0.5, 0.9, 0.95] : [0.1, 0.5, 0.9];
  const pct = xs.map((k) => {
    const v = Float64Array.from(byX.get(k)!, (r) => y.data[r]).sort();
    return qs.map((q) => qSorted(v, q));
  });
  // realization lines (spaghetti)
  const lines = new Map<number, number[]>();
  if (real && (showLines || ctx.marked)) {
    for (const r of rows) {
      const k = real.kind === 'cat' ? real.data[r] : real.data[r];
      let a = lines.get(k);
      if (!a) lines.set(k, (a = []));
      a.push(r);
    }
    for (const a of lines.values()) a.sort((p, q) => x.data[p] - x.data[q]);
  }
  const pts = new Points(rows.length);
  const c = catColor(th, 0);
  const qi = (q: number) => qs.indexOf(q);
  let fr: Frame | null = null;
  return {
    draw(g, w, h) {
      pts.reset();
      if (!xs.length) return message(g, w, h, th, 'No rows');
      const yd = extentOf(pct.flat());
      fr = frame(g, w, h, th, {
        x: { type: axisType(x), domain: [xs[0], xs[xs.length - 1]], label: label(x) },
        y: { domain: [Math.min(0, yd[0]), yd[1] * 1.04], label: label(y) },
        legend: [
          { label: 'P90–P10', color: withAlpha(c, 0.35), kind: 'box' },
          ...(wide ? [{ label: 'P95–P5', color: withAlpha(c, 0.15), kind: 'box' as const }] : []),
          { label: 'P50', color: c, kind: 'line' },
        ],
        right: 30,
      });
      const f = fr;
      const band = (a: number, b: number, alpha: number) => {
        g.beginPath();
        xs.forEach((k, i) => (i ? g.lineTo(f.sx(k), f.sy(pct[i][a])) : g.moveTo(f.sx(k), f.sy(pct[i][a]))));
        for (let i = xs.length - 1; i >= 0; i--) g.lineTo(f.sx(xs[i]), f.sy(pct[i][b]));
        g.closePath();
        g.fillStyle = withAlpha(c, alpha);
        g.fill();
      };
      if (wide) band(qi(0.05), qi(0.95), 0.14);
      band(qi(0.1), qi(0.9), 0.3);
      // spaghetti (thin, recessive) and marked realizations
      for (const [, rs] of lines) {
        const m = ctx.marked && rs.some((r) => ctx.marked![r]);
        if (!showLines && !m) continue;
        polyline(g, rs.map((r) => f.sx(x.data[r])), rs.map((r) => f.sy(y.data[r])), m ? th.mark : withAlpha(th.ink3, 0.35), m ? 2 : 1);
      }
      for (const r of rows) pts.push(f.sx(x.data[r]), f.sy(y.data[r]), r);
      polyline(g, xs.map((k) => f.sx(k)), pct.map((p) => f.sy(p[qi(0.5)])), c, 2);
      for (const q of [0.1, 0.9]) polyline(g, xs.map((k) => f.sx(k)), pct.map((p) => f.sy(p[qi(q)])), withAlpha(c, 0.7), 1);
      // P-labels at the right end (exceedance convention: P90 is the low case)
      const last = pct[pct.length - 1];
      const tags: [string, number][] = [['P90', last[qi(0.1)]], ['P50', last[qi(0.5)]], ['P10', last[qi(0.9)]]];
      const ys2 = spread(tags.map(([, v]) => f.sy(v)), 12, f.top, f.bottom);
      g.font = FONT;
      g.textAlign = 'left';
      g.textBaseline = 'middle';
      tags.forEach(([t], i) => haloText(g, t, f.right + 4, ys2[i], th.ink2, th.surface));
    },
    hit(px, py) {
      const f = fr;
      if (!f || !f.inside(px, py)) return null;
      const xv = f.sx.invert(px);
      let i = 0, bd = Infinity;
      xs.forEach((k, j) => {
        const d = Math.abs(k - xv);
        if (d < bd) (bd = d), (i = j);
      });
      const p = pct[i];
      return {
        x: f.sx(xs[i]), y: py, title: x.kind === 'date' ? new Date(xs[i]).toISOString().slice(0, 10) : fnum(xs[i]), color: c,
        lines: [['P10', fnum(p[qi(0.9)])], ['P50', fnum(p[qi(0.5)])], ['P90', fnum(p[qi(0.1)])], ['Realizations', String(byX.get(xs[i])!.length)]],
      };
    },
    pick(sel) {
      // marking a few curves marks whole realizations
      const hitRows = pts.select(sel);
      if (!real) return hitRows;
      const keys = new Set(hitRows.map((r) => real.data[r]));
      return rows.filter((r) => keys.has(real.data[r]));
    },
  };
}

export const UNCERTAINTY: PlotDef[] = [
  {
    id: 'tornado', name: 'Tornado', group: 'uncertainty', glyph: 'tornado', blurb: 'One-at-a-time sensitivity: swing of the output per parameter',
    roles: [
      { key: 'parameter', label: 'Parameter', kind: 'cat', required: true }, { key: 'low', label: 'Low case', kind: 'num', required: true },
      { key: 'high', label: 'High case', kind: 'num', required: true }, { key: 'base', label: 'Base case', kind: 'num' },
      { key: 'low_input', label: 'Low input', kind: 'num' }, { key: 'high_input', label: 'High input', kind: 'num' },
    ],
    options: [{ key: 'top', label: 'Show top', type: 'number', default: 12, min: 2, max: 40, step: 1 }, { key: 'base', label: 'Base value (0: from data)', type: 'number', default: 0 }, { key: 'output', label: 'Output name', type: 'text', default: 'STOIIP' }],
    interaction: 'xy', sample: { dataset: 'sensitivity', bind: { parameter: 'parameter', low: 'low', high: 'high', base: 'base', low_input: 'low_input', high_input: 'high_input' } }, build: buildTornado,
  },
  {
    id: 'tornadomc', name: 'Sensitivity (Monte Carlo)', group: 'uncertainty', glyph: 'tornado', blurb: 'Rank correlation or variance share of each input with the output',
    roles: [{ key: 'output', label: 'Output', kind: 'num', required: true }, { key: 'inputs', label: 'Inputs', kind: 'num', required: true, multi: true }],
    options: [{ key: 'method', label: 'Measure', type: 'select', default: 'spearman', options: [['spearman', 'Rank correlation'], ['pearson', 'Pearson correlation'], ['variance', 'Share of variance']] }],
    interaction: 'none', sample: { dataset: 'volumetrics', bind: { output: 'stoiip', inputs: ['grv', 'ntg', 'phi', 'sw', 'bo'] } }, build: buildTornadoMC,
  },
  {
    id: 'spider', name: 'Spider plot', group: 'uncertainty', glyph: 'spider', blurb: 'Output against % change of each input, one line per parameter',
    roles: [{ key: 'x', label: 'Input change', kind: 'num', required: true }, { key: 'y', label: 'Output', kind: 'num', required: true, multi: true }, { key: 'series', label: 'Parameter', kind: 'cat', required: true }],
    options: [{ key: 'agg', label: 'Aggregate', type: 'select', default: 'mean', options: [['mean', 'Mean'], ['sum', 'Sum']] }, { key: 'markers', label: 'Markers', type: 'bool', default: true }],
    interaction: 'xy', sample: { dataset: 'spider', bind: { x: 'input_pct', y: ['stoiip'], series: 'parameter' } }, build: (c) => buildLine(c, false, 8),
  },
  {
    id: 'fan', name: 'Fan chart (ensemble)', group: 'uncertainty', glyph: 'fan', blurb: 'P90–P10 band and P50 over many realizations',
    roles: [{ key: 'x', label: 'X', kind: 'numdate', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'realization', label: 'Realization', kind: 'any' }],
    options: [{ key: 'bands', label: 'Bands', type: 'select', default: 'p10p90', options: [['p10p90', 'P90–P10'], ['p5p95', 'P95–P5 and P90–P10']] }, { key: 'lines', label: 'Show realizations', type: 'bool', default: false }],
    interaction: 'xy', sample: { dataset: 'ensemble', bind: { x: 'date', y: 'oil_cum', realization: 'realization' }, opts: { bands: 'p5p95' } }, build: buildFan,
  },
];
