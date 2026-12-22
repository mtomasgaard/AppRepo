/**
 * Comparison plots (plot round 2, tier 1): Pareto, bullet (actual vs plan), dumbbell (before vs
 * after), ridgeline (a distribution per group) and the cash-flow profile (bars and the J-curve).
 * Stacked panels share one x position through `minLeft` / `yAxisWidth` (never two y scales on
 * one panel).
 */
import { aggregate, AGGS, isNum, kde, qSorted, rowsBy, values, type Agg } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import {
  axisType, bar, Boxes, colorer, dot, extentOf, fdate, fnum, FONT, FONT_B, frame, haloText, label, makeScale, message, need,
  Points, polyline, validRows, withAlpha, yAxisWidth, type AxisSpec, type Frame,
} from './kit';
import { codesOf } from './basic';
import type { Model, PlotCtx, PlotDef } from './types';

const dimIf = (ctx: PlotCtx, css: string) => (ctx.marked ? withAlpha(css, 0.35) : css);
const anyMarked = (ctx: PlotCtx, rows: ArrayLike<number>) => {
  if (!ctx.marked) return false;
  for (let i = 0; i < rows.length; i++) if (ctx.marked[rows[i]]) return true;
  return false;
};
const AGG_OPT = { key: 'agg', label: 'Aggregate', type: 'select' as const, default: 'sum', options: AGGS as [string, string][] };

/** one value per category of `cat` (aggregated), in label order */
function perCategory(ctx: PlotCtx, cat: Column, cols: (Column | undefined)[], agg: Agg) {
  const rows = validRows(ctx.rows, cat);
  const by = rowsBy(rows, cat);
  return codesOf(cat, rows).map((k) => {
    const rs = by.get(k)!;
    return { k, name: cat.labels![k], rows: rs, v: cols.map((c) => (c ? aggregate(values(c, rs), agg) : Number.NaN)) };
  });
}

/** years given as plain numbers read as years, not 2.03k */
function yearFmt(c: Column, lo: number, hi: number): AxisSpec['fmt'] {
  if (c.kind === 'date') return undefined;
  return lo >= 1800 && hi <= 2300 ? (v) => String(Math.round(v)) : undefined;
}

/** two panels on one x position: the top one takes `share` of the height */
function stacked(g: CanvasRenderingContext2D, w: number, h: number, share: number, specs: [AxisSpec, AxisSpec]) {
  const hTop = Math.round(h * share);
  const minLeft = Math.max(yAxisWidth(g, w, hTop, specs[0]), yAxisWidth(g, w, h - hTop, specs[1]));
  return { hTop, minLeft };
}

// ===================================================================== pareto
function buildPareto(ctx: PlotCtx): Model {
  const cat = ctx.col('category');
  const v = ctx.col('value');
  if (!cat || cat.kind !== 'cat') return need('Bind a category');
  const th = ctx.theme;
  const agg = (v ? 'sum' : 'count') as Agg;
  const top = Math.max(3, Math.round(ctx.opt<number>('top') ?? 20));
  const cut = Math.min(99, Math.max(1, ctx.opt<number>('threshold') ?? 80));
  let items = perCategory(ctx, cat, [v], agg).map((it) => ({ name: it.name, rows: it.rows, v: v ? it.v[0] : it.rows.length }))
    .filter((it) => isNum(it.v) && it.v > 0)
    .sort((a, b) => b.v - a.v);
  if (items.length > top) {
    const rest = items.slice(top - 1);
    items = [...items.slice(0, top - 1), { name: `Other (${rest.length})`, rows: rest.flatMap((r) => r.rows), v: rest.reduce((a, r) => a + r.v, 0) }];
  }
  const total = items.reduce((a, it) => a + it.v, 0);
  let acc = 0;
  const cum = items.map((it) => (acc += it.v) / (total || 1) * 100);
  const vital = Math.max(1, cum.findIndex((c) => c >= cut - 1e-9) + 1);
  const boxes = new Boxes();
  const pts = new Points(items.length);
  const vLabel = v ? label(v) : 'Count';
  return {
    draw(g, w, h) {
      boxes.reset();
      pts.reset();
      if (!items.length) return message(g, w, h, th, 'No positive values');
      const names = items.map((it) => it.name);
      const ySpecTop: AxisSpec = { domain: [0, 100], at: [0, 50, cut, 100].filter((t, i, a) => a.indexOf(t) === i).sort((a, b) => a - b), fmt: (t) => `${t}%`, label: 'Cumulative share' };
      const ySpecBot: AxisSpec = { domain: [0, items[0].v * 1.06], label: vLabel };
      const { hTop, minLeft } = stacked(g, w, h, 0.36, [ySpecTop, ySpecBot]);
      const ft = frame(g, w, hTop, th, { x: { domain: [0, 0], bands: names, hidden: true }, y: ySpecTop, minLeft, grid: 'y', refs: 'none' });
      g.save();
      g.translate(0, hTop);
      const fb = frame(g, w, h - hTop, th, { x: { domain: [0, 0], bands: names }, y: ySpecBot, minLeft, grid: 'y' });
      const band = Math.abs(fb.sx(1) - fb.sx(0));
      const bw = Math.max(2, Math.min(band * 0.64, 44));
      items.forEach((it, i) => {
        const col = i < vital ? th.cat[0] : withAlpha(th.cat[0], 0.38);
        const m = anyMarked(ctx, it.rows);
        bar(g, fb.sx(i) - bw / 2, fb.sy(0), bw, fb.sy(it.v), m ? th.mark : dimIf(ctx, col));
        boxes.add(fb.sx(i) - bw / 2, fb.sy(it.v) + hTop, bw, fb.sy(0) - fb.sy(it.v), it.rows, () => ({
          x: fb.sx(i), y: fb.sy(it.v) + hTop, title: it.name, color: col,
          lines: [[vLabel, fnum(it.v)], ['Share', `${((it.v / total) * 100).toFixed(1)}%`], ['Cumulative', `${cum[i].toFixed(1)}%`]],
        }));
      });
      g.restore();
      // the cumulative curve and the cut-off
      const xs = items.map((_, i) => ft.sx(i));
      const ys = cum.map((c) => ft.sy(c));
      g.strokeStyle = th.ink3;
      g.setLineDash([4, 3]);
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(ft.left, Math.round(ft.sy(cut)) + 0.5);
      g.lineTo(ft.right, Math.round(ft.sy(cut)) + 0.5);
      g.moveTo(Math.round(xs[vital - 1]) + 0.5, ft.sy(cut));
      g.lineTo(Math.round(xs[vital - 1]) + 0.5, h - 4);
      g.stroke();
      g.setLineDash([]);
      polyline(g, xs, ys, th.ink, 1.75);
      items.forEach((it, i) => {
        dot(g, xs[i], ys[i], i < vital ? 3.25 : 2.5, i < vital ? th.ink : th.ink3, th.surface);
        pts.push(xs[i], ys[i], i);
      });
      g.font = FONT_B;
      g.textAlign = xs[vital - 1] > (ft.left + ft.right) / 2 ? 'right' : 'left';
      g.textBaseline = 'bottom';
      const lx = xs[vital - 1] + (g.textAlign === 'right' ? -6 : 6);
      haloText(g, `${vital} of ${items.length} make ${cum[vital - 1].toFixed(0)}%`, lx, ft.sy(cut) - 4, th.ink, th.surface);
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 10);
      if (i >= 0) {
        const k = pts.rows[i];
        return { x: pts.xs[i], y: pts.ys[i], title: items[k].name, lines: [['Cumulative', `${cum[k].toFixed(1)}%`]], rows: items[k].rows };
      }
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ===================================================================== bullet
function buildBullet(ctx: PlotCtx): Model {
  const cat = ctx.col('category');
  const v = ctx.col('value');
  if (!cat || cat.kind !== 'cat' || !v) return need('Bind a category and a value');
  const tg = ctx.col('target'), lo = ctx.col('low'), hi = ctx.col('high');
  const th = ctx.theme;
  const agg = (ctx.opt<Agg>('agg') ?? 'sum') as Agg;
  const items = perCategory(ctx, cat, [v, tg, lo, hi], agg).map((it) => ({ name: it.name, rows: it.rows, v: it.v[0], t: it.v[1], lo: it.v[2], hi: it.v[3] }));
  const sort = ctx.opt<string>('sort') ?? 'none';
  if (sort === 'value') items.sort((a, b) => b.v - a.v);
  if (sort === 'pct' && tg) items.sort((a, b) => b.v / b.t - a.v / a.t);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      if (!items.length) return message(g, w, h, th, 'No rows');
      const max = Math.max(...items.flatMap((it) => [it.v, it.t, it.hi, it.lo].filter(isNum)), 0);
      const min = Math.min(0, ...items.flatMap((it) => [it.v, it.t, it.lo].filter(isNum)));
      const names = items.map((it) => it.name);
      const right = tg ? 46 : 8;
      const f = frame(g, w, h, th, {
        x: { domain: [min, max * 1.04], label: label(v) },
        y: { domain: [0, 0], bands: names, reverse: true },
        legend: [
          { label: label(v), color: th.cat[0], kind: 'box' },
          ...(tg ? [{ label: tg.title, color: th.ink, kind: 'line' as const }] : []),
          ...(lo || hi ? [{ label: [lo?.title, hi?.title].filter(Boolean).join('–'), color: withAlpha(th.ink, 0.14), kind: 'box' as const }] : []),
        ],
        right, grid: 'x',
      });
      const band = Math.abs(f.sy(1) - f.sy(0));
      const bh = Math.min(band * 0.78, 26), vh = Math.max(3, bh * 0.4);
      g.font = FONT;
      items.forEach((it, i) => {
        const yc = f.sy(i);
        // the qualitative range behind (low..high), lighter outside it
        g.fillStyle = withAlpha(th.ink, 0.05);
        g.fillRect(f.sx(min), yc - bh / 2, f.sx(max * 1.04) - f.sx(min), bh);
        if (isNum(it.lo) || isNum(it.hi)) {
          const a = f.sx(isNum(it.lo) ? it.lo : min), b = f.sx(isNum(it.hi) ? it.hi : max);
          g.fillStyle = withAlpha(th.ink, 0.1);
          g.fillRect(a, yc - bh / 2, b - a, bh);
        }
        if (isNum(it.v)) {
          const m = anyMarked(ctx, it.rows);
          bar(g, f.sx(0), yc - vh / 2, vh, f.sx(it.v), m ? th.mark : dimIf(ctx, th.cat[0]), true);
        }
        if (isNum(it.t)) {
          g.fillStyle = th.ink;
          g.fillRect(Math.round(f.sx(it.t)) - 1, yc - bh * 0.42, 2.5, bh * 0.84);
          const pct = (it.v / it.t) * 100;
          g.fillStyle = th.ink2;
          g.textAlign = 'left';
          g.textBaseline = 'middle';
          if (isNum(pct)) g.fillText(`${pct.toFixed(0)}%`, f.right + 8, yc);
        }
        boxes.add(f.left, yc - bh / 2, f.right - f.left, bh, it.rows, () => ({
          x: f.sx(isNum(it.v) ? it.v : 0), y: yc - bh / 2, title: it.name, color: th.cat[0],
          lines: [
            [label(v), fnum(it.v)],
            ...(tg ? [[tg.title, fnum(it.t)] as [string, string], ['Of target', `${((it.v / it.t) * 100).toFixed(1)}%`] as [string, string]] : []),
            ...(lo || hi ? [['Range', `${fnum(it.lo)} – ${fnum(it.hi)}`] as [string, string]] : []),
          ],
        }));
      });
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// =================================================================== dumbbell
function buildDumbbell(ctx: PlotCtx): Model {
  const cat = ctx.col('category');
  const a = ctx.col('from');
  const b = ctx.col('to');
  if (!cat || cat.kind !== 'cat' || !a || !b) return need('Bind a category and two values');
  const th = ctx.theme;
  const agg = (ctx.opt<Agg>('agg') ?? 'mean') as Agg;
  const items = perCategory(ctx, cat, [a, b], agg).map((it) => ({ name: it.name, rows: it.rows, a: it.v[0], b: it.v[1] }))
    .filter((it) => isNum(it.a) || isNum(it.b));
  const sort = ctx.opt<string>('sort') ?? 'change';
  if (sort === 'change') items.sort((p, q) => (q.b - q.a) / Math.abs(q.a || 1) - (p.b - p.a) / Math.abs(p.a || 1));
  if (sort === 'to') items.sort((p, q) => q.b - p.b);
  const boxes = new Boxes();
  const up = th.cat[0], down = th.cat[1];
  return {
    draw(g, w, h) {
      boxes.reset();
      if (!items.length) return message(g, w, h, th, 'No rows');
      const [lo, hi] = extentOf(items.flatMap((it) => [it.a, it.b]), 0.04);
      const f = frame(g, w, h, th, {
        x: { domain: [Math.min(lo, ctx.opt<boolean>('zero') ? 0 : lo), hi], label: label(b) === label(a) ? label(a) : `${a.title} → ${b.title}` },
        y: { domain: [0, 0], bands: items.map((it) => it.name), reverse: true },
        legend: [{ label: a.title, color: th.ink3, kind: 'dot' }, { label: `${b.title}, up`, color: up, kind: 'dot' }, { label: `${b.title}, down`, color: down, kind: 'dot' }],
        right: 44, grid: 'x',
      });
      const band = Math.abs(f.sy(1) - f.sy(0));
      const r = Math.max(2.5, Math.min(5, band * 0.22));
      g.font = FONT;
      items.forEach((it, i) => {
        const y = f.sy(i);
        const xa = f.sx(it.a), xb = f.sx(it.b);
        const col = it.b >= it.a ? up : down;
        const m = anyMarked(ctx, it.rows);
        if (isNum(xa) && isNum(xb)) {
          g.strokeStyle = dimIf(ctx, withAlpha(col, 0.45));
          g.lineWidth = Math.max(2, r * 0.8);
          g.lineCap = 'round';
          g.beginPath();
          g.moveTo(xa, y);
          g.lineTo(xb, y);
          g.stroke();
        }
        if (isNum(xa)) {
          dot(g, xa, y, r, th.surface, m ? th.mark : th.ink3, 1.75);
          dot(g, xa, y, Math.max(0, r - 1.75), th.surface);
        }
        if (isNum(xb)) dot(g, xb, y, r, m ? th.mark : dimIf(ctx, col), th.surface);
        const pct = ((it.b - it.a) / Math.abs(it.a || 1)) * 100;
        if (isNum(pct)) {
          g.fillStyle = th.ink2;
          g.textAlign = 'left';
          g.textBaseline = 'middle';
          g.fillText(`${pct >= 0 ? '+' : '−'}${Math.abs(pct).toFixed(0)}%`, f.right + 8, y);
        }
        boxes.add(f.left, y - band / 2, f.right - f.left, band, it.rows, () => ({
          x: isNum(xb) ? xb : xa, y: y - r, title: it.name, color: col,
          lines: [[a.title, fnum(it.a)], [b.title, fnum(it.b)], ['Change', `${fnum(it.b - it.a)} (${pct.toFixed(1)}%)`]],
        }));
      });
    },
    hit(px, py) {
      const bx = boxes.at(px, py);
      return bx ? { ...bx.hit(), rows: bx.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ================================================================== ridgeline
function buildRidgeline(ctx: PlotCtx): Model {
  const v = ctx.col('value');
  const grp = ctx.col('group');
  if (!v || !grp || grp.kind !== 'cat') return need('Bind a value and a group');
  const th = ctx.theme;
  const log = !!ctx.opt<boolean>('log');
  const overlap = Math.max(0.5, Math.min(4, ctx.opt<number>('overlap') ?? 1.8));
  const rows = validRows(ctx.rows, v, grp);
  const by = rowsBy(rows, grp);
  const codes = codesOf(grp, rows);
  const col = colorer(ctx, grp);
  const tf = (x: number) => (log ? (x > 0 ? Math.log10(x) : Number.NaN) : x);
  const all: number[] = [];
  const groups = codes.map((k) => {
    const rs = by.get(k)!;
    const s = Float64Array.from(values(v, rs), tf).filter(isNum).sort();
    for (const x of s) all.push(x);
    return { k, name: grp.labels![k], rows: rs, s, color: col.of(rs[0]) };
  }).filter((gr) => gr.s.length > 1);
  all.sort((p, q) => p - q);
  const lo = qSorted(all, 0.005), hi = qSorted(all, 0.995);
  const grid = Array.from({ length: 120 }, (_, i) => lo + ((hi - lo) * i) / 119);
  const dens = groups.map((gr) => kde(gr.s as Float64Array, grid));
  const peak = Math.max(...dens.flatMap((d) => d), 1e-12);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      if (!groups.length) return message(g, w, h, th, 'No groups with values');
      const inv = (x: number) => (log ? 10 ** x : x);
      const f = frame(g, w, h, th, {
        x: { domain: [inv(lo), inv(hi)], type: log ? 'log' : 'linear', label: label(v), nice: false },
        y: { domain: [0, 0], bands: groups.map((gr) => gr.name), reverse: true },
        top: 8 + Math.round(Math.min(60, (h / (groups.length + 1)) * (overlap - 1))),
        grid: 'x',
      });
      const band = Math.abs(f.sy(1) - f.sy(0));
      const amp = band * overlap;
      // top rows first, lower ridges over them
      groups.forEach((gr, i) => {
        const base = f.sy(i) + band * 0.28;
        const d = dens[i];
        const px = grid.map((x) => f.sx(inv(x)));
        const py = d.map((y) => base - (y / peak) * amp);
        g.beginPath();
        g.moveTo(px[0], base);
        px.forEach((x, j) => g.lineTo(x, py[j]));
        g.lineTo(px[px.length - 1], base);
        g.closePath();
        g.fillStyle = th.surface;
        g.fill();
        const m = anyMarked(ctx, gr.rows);
        g.fillStyle = m ? withAlpha(th.mark, 0.5) : dimIf(ctx, withAlpha(gr.color, 0.42));
        g.fill();
        polyline(g, px, py, dimIf(ctx, gr.color), 1.5);
        // median tick
        const med = inv(qSorted(gr.s, 0.5));
        const xm = f.sx(med);
        const ym = base - (d[Math.max(0, Math.min(d.length - 1, Math.round(((tf(med) - lo) / (hi - lo || 1)) * 119)))] / peak) * amp;
        g.strokeStyle = th.ink;
        g.lineWidth = 1.25;
        g.beginPath();
        g.moveTo(xm, base);
        g.lineTo(xm, ym);
        g.stroke();
        boxes.add(f.left, base - amp, f.right - f.left, amp, gr.rows, () => ({
          x: xm, y: ym, title: gr.name, color: gr.color,
          lines: [['n', String(gr.s.length)], ['P10', fnum(inv(qSorted(gr.s, 0.1)))], ['Median', fnum(med)], ['P90', fnum(inv(qSorted(gr.s, 0.9)))]],
        }));
      });
    },
    hit(px, py) {
      // the ridge whose baseline is nearest below the pointer
      let best: ReturnType<Boxes['at']> = null;
      for (const b of boxes.items) if (px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h + 2) best = b;
      return best ? { ...best.hit(), rows: best.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// =================================================================== cashflow
function buildCashflow(ctx: PlotCtx): Model {
  const t = ctx.col('time');
  const v = ctx.col('value');
  if (!t || !v) return need('Bind a time and a cash flow');
  const th = ctx.theme;
  const rate = Math.max(0, ctx.opt<number>('rate') ?? 0) / 100;
  const rows = validRows(ctx.rows, t, v);
  const byT = new Map<number, number[]>();
  for (const r of rows) {
    const k = t.data[r];
    let a = byT.get(k);
    if (!a) byT.set(k, (a = []));
    a.push(r);
  }
  const ts = [...byT.keys()].sort((p, q) => p - q);
  const year = t.kind === 'date' ? 365.25 * 864e5 : 1;
  const cf = ts.map((k) => values(v, byT.get(k)!).reduce((p, q) => p + q, 0));
  const disc = ts.map((k, i) => cf[i] / (1 + rate) ** ((k - ts[0]) / year));
  let acc = 0;
  const cum = disc.map((c) => (acc += c));
  // payback: where the cumulative crosses zero for the last time (interpolated)
  let payback = Number.NaN;
  for (let i = 1; i < cum.length; i++) if (cum[i - 1] < 0 && cum[i] >= 0) payback = ts[i - 1] + ((ts[i] - ts[i - 1]) * -cum[i - 1]) / (cum[i] - cum[i - 1]);
  const iMin = cum.indexOf(Math.min(...cum));
  const step = ts.length > 1 ? Math.min(...ts.slice(1).map((k, i) => k - ts[i])) : year;
  const boxes = new Boxes();
  const pts = new Points(ts.length);
  const vName = label(v);
  const cumName = rate ? `Cumulative, discounted ${(rate * 100).toFixed(0)}%` : 'Cumulative';
  return {
    draw(g, w, h) {
      boxes.reset();
      pts.reset();
      if (!ts.length) return message(g, w, h, th, 'No rows');
      const xd: [number, number] = [ts[0] - step * 0.6, ts[ts.length - 1] + step * 0.6];
      const xfmt = t.kind === 'date' ? (x: number) => fdate(x).slice(-4) : yearFmt(t, ts[0], ts[ts.length - 1]);
      const xSpec: AxisSpec = { domain: xd, type: axisType(t), fmt: xfmt, nice: false };
      const [c0, c1] = extentOf([...cum, 0], 0.08);
      const [b0, b1] = extentOf([...cf, 0], 0.06);
      const ySpecTop: AxisSpec = { domain: [c0, c1], label: cumName };
      const ySpecBot: AxisSpec = { domain: [b0, b1], label: vName };
      const { hTop, minLeft } = stacked(g, w, h, 0.5, [ySpecTop, ySpecBot]);
      const ft: Frame = frame(g, w, hTop, th, { x: { ...xSpec, hidden: true }, y: ySpecTop, minLeft, grid: 'y', refs: 'x' });
      // zero line, J-curve, exposure and payback
      g.strokeStyle = th.axis;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(ft.left, Math.round(ft.sy(0)) + 0.5);
      g.lineTo(ft.right, Math.round(ft.sy(0)) + 0.5);
      g.stroke();
      const px = ts.map((k) => ft.sx(k)), py = cum.map((c) => ft.sy(c));
      g.beginPath();
      g.moveTo(px[0], ft.sy(0));
      px.forEach((x, i) => g.lineTo(x, py[i]));
      g.lineTo(px[px.length - 1], ft.sy(0));
      g.closePath();
      g.fillStyle = withAlpha(th.ink, 0.06);
      g.fill();
      polyline(g, px, py, th.ink, 2);
      px.forEach((x, i) => pts.push(x, py[i], i));
      g.font = FONT_B;
      g.textBaseline = 'top';
      g.textAlign = px[iMin] > (ft.left + ft.right) / 2 ? 'right' : 'left';
      dot(g, px[iMin], py[iMin], 3.5, th.ink, th.surface);
      haloText(g, `Max exposure ${fnum(cum[iMin])}`, px[iMin] + (g.textAlign === 'left' ? 7 : -7), py[iMin] + 4, th.ink, th.surface);
      const end = cum.length - 1;
      dot(g, px[end], py[end], 3.5, th.ink, th.surface);
      g.textAlign = 'right';
      g.textBaseline = 'bottom';
      haloText(g, `${rate ? 'NPV' : 'Total'} ${fnum(cum[end])}`, px[end] - 6, py[end] - 6, th.ink, th.surface);
      g.save();
      g.translate(0, hTop);
      const fb = frame(g, w, h - hTop, th, { x: xSpec, y: ySpecBot, minLeft, grid: 'y' });
      const bw = Math.max(2, Math.min(Math.abs(fb.sx(ts[0] + step) - fb.sx(ts[0])) * 0.64, 40));
      ts.forEach((k, i) => {
        const col = cf[i] >= 0 ? th.cat[0] : th.cat[1];
        const rs = byT.get(k)!;
        const m = anyMarked(ctx, rs);
        bar(g, fb.sx(k) - bw / 2, fb.sy(0), bw, fb.sy(cf[i]), m ? th.mark : dimIf(ctx, col));
        boxes.add(fb.sx(k) - bw / 2, Math.min(fb.sy(0), fb.sy(cf[i])) + hTop, bw, Math.abs(fb.sy(cf[i]) - fb.sy(0)), rs, () => ({
          x: fb.sx(k), y: fb.sy(cf[i]) + hTop, title: xfmt ? xfmt(k) : fnum(k), color: col, lines: [[vName, fnum(cf[i])], [cumName, fnum(cum[i])]],
        }));
      });
      g.strokeStyle = th.axis;
      g.beginPath();
      g.moveTo(fb.left, Math.round(fb.sy(0)) + 0.5);
      g.lineTo(fb.right, Math.round(fb.sy(0)) + 0.5);
      g.stroke();
      g.restore();
      if (isNum(payback)) {
        const x = Math.round(ft.sx(payback)) + 0.5;
        g.strokeStyle = th.ink3;
        g.lineWidth = 1;
        g.setLineDash([4, 3]);
        g.beginPath();
        g.moveTo(x, ft.top);
        g.lineTo(x, h - 22);
        g.stroke();
        g.setLineDash([]);
        g.font = FONT_B;
        g.textAlign = 'left';
        g.textBaseline = 'top';
        const yrs = (payback - ts[0]) / year;
        haloText(g, `Payback ${yrs.toFixed(1)} y`, x + 5, ft.top + 2, th.ink, th.surface);
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 9);
      if (i >= 0) {
        const k = pts.rows[i];
        return { x: pts.xs[i], y: pts.ys[i], title: t.kind === 'date' ? fdate(ts[k]) : String(ts[k]), lines: [[cumName, fnum(cum[k])], [vName, fnum(cf[k])]], rows: byT.get(ts[k]) };
      }
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

export const COMPARE: PlotDef[] = [
  {
    id: 'pareto', name: 'Pareto', group: 'basic', glyph: 'pareto', blurb: 'The few categories that make most of the total',
    roles: [{ key: 'category', label: 'Category', kind: 'cat', required: true }, { key: 'value', label: 'Value (sum)', kind: 'num' }],
    options: [
      { key: 'top', label: 'Bars before "Other"', type: 'number', default: 20, min: 3, max: 60, step: 1 },
      { key: 'threshold', label: 'Cut-off (%)', type: 'number', default: 80, min: 1, max: 99, step: 1 },
    ],
    interaction: 'xy', sample: { dataset: 'wells', bind: { category: 'well', value: 'cum_oil' } }, build: buildPareto,
  },
  {
    id: 'bullet', name: 'Bullet (actual vs plan)', group: 'basic', glyph: 'bullet', blurb: 'Actual against target per item, in its range',
    roles: [
      { key: 'category', label: 'Category', kind: 'cat', required: true }, { key: 'value', label: 'Actual', kind: 'num', required: true },
      { key: 'target', label: 'Target', kind: 'num' }, { key: 'low', label: 'Range low', kind: 'num' }, { key: 'high', label: 'Range high', kind: 'num' },
    ],
    options: [AGG_OPT, { key: 'sort', label: 'Sort', type: 'select', default: 'none', options: [['none', 'As listed'], ['value', 'By actual'], ['pct', 'By % of target']] }],
    interaction: 'xy', sample: { dataset: 'plan', bind: { category: 'well', value: 'ip_actual', target: 'ip_plan', low: 'ip_low', high: 'ip_high' }, opts: { sort: 'pct' } }, build: buildBullet,
  },
  {
    id: 'dumbbell', name: 'Dumbbell (before vs after)', group: 'basic', glyph: 'dumbbell', blurb: 'Two values per item and the change between them',
    roles: [
      { key: 'category', label: 'Category', kind: 'cat', required: true }, { key: 'from', label: 'From (before, plan)', kind: 'num', required: true },
      { key: 'to', label: 'To (after, actual)', kind: 'num', required: true },
    ],
    options: [
      { ...AGG_OPT, default: 'mean' },
      { key: 'sort', label: 'Sort', type: 'select', default: 'change', options: [['change', 'By change'], ['to', 'By "to" value'], ['none', 'As listed']] },
      { key: 'zero', label: 'Axis from zero', type: 'bool', default: false },
    ],
    interaction: 'xy', sample: { dataset: 'plan', bind: { category: 'well', from: 'eur_plan', to: 'eur_actual' } }, build: buildDumbbell,
  },
  {
    id: 'ridgeline', name: 'Ridgeline', group: 'basic', glyph: 'ridgeline', blurb: 'How a distribution shifts across many groups',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'group', label: 'Group', kind: 'cat', required: true }],
    options: [
      { key: 'overlap', label: 'Overlap', type: 'number', default: 1.8, min: 0.5, max: 4, step: 0.1 },
      { key: 'log', label: 'Log scale', type: 'bool', default: false },
    ],
    interaction: 'xy', sample: { dataset: 'logs', bind: { value: 'GR', group: 'zone' } }, build: buildRidgeline,
  },
  {
    id: 'cashflow', name: 'Cash-flow profile', group: 'uncertainty', glyph: 'cashflow', blurb: 'Yearly cash flow and the cumulative J-curve, payback marked',
    roles: [{ key: 'time', label: 'Year or date', kind: 'numdate', required: true }, { key: 'value', label: 'Cash flow', kind: 'num', required: true }],
    options: [{ key: 'rate', label: 'Discount rate (%)', type: 'number', default: 0, min: 0, max: 30, step: 0.5 }],
    interaction: 'xy', sample: { dataset: 'cashflow', bind: { time: 'year', value: 'cashflow' } }, build: buildCashflow,
  },
];
