/** Basic and statistical plots. */
import { midTitle } from '$lib/data/names';
import { aggregate, AGGS, binEdges, binIndex, groupBy, isNum, kde, linfit, pearson, probit, qSorted, rowsBy, values, type Agg } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { fluidSeriesColors } from '$lib/charts/colors';
import {
  bar, Boxes, catColor, clip, colorer, dot, extent, extentOf, fdate, fnum, FONT, FONT_B, frame, fval, haloText, label,
  inkOn, lutColor, lutInk, markerFor, placeLabels, seqMap, spread, makeScale, message, need, Points, polyline, positiveExtent, seriesOf, sortRows, validRows, withAlpha,
  axisType, callout, focusCodes, readings, focusNames, roundRect, type Frame, type LegendItem,
} from './kit';
import type { Hit, Model, PlotCtx, PlotDef, Selection } from './types';

const AGG_OPT = { key: 'agg', label: 'Aggregate', type: 'select' as const, default: 'sum', options: AGGS as [string, string][] };

/** present category codes of `c` among rows, in label order */
export function codesOf(c: Column, rows: ArrayLike<number>): number[] {
  const seen = new Uint8Array(c.labels!.length);
  for (let i = 0; i < rows.length; i++) {
    const v = c.data[rows[i]];
    if (v >= 0) seen[v] = 1;
  }
  const out: number[] = [];
  seen.forEach((s, k) => s && out.push(k));
  return out;
}

function markColor(ctx: PlotCtx) {
  return ctx.theme.mark;
}

const dimIf = (ctx: PlotCtx, css: string) => (ctx.marked ? withAlpha(css, 0.35) : css);

// ======================================================================== bar
function buildBar(ctx: PlotCtx): Model {
  const cat = ctx.col('category');
  const val = ctx.col('value');
  const by = ctx.col('color');
  if (!cat) return need('Bind a category');
  const agg = (val ? ctx.opt<Agg>('agg') : 'count') as Agg;
  const horiz = ctx.opt<boolean>('horizontal');
  const stacked = ctx.opt<string>('mode') !== 'grouped';
  const sort = ctx.opt<string>('sort');
  const topN = ctx.opt<number>('top') || 0;
  const th = ctx.theme;
  // colour = the category itself (or fixed colours on it): one bar per category in its own colour, not a split
  let perCat = (!!by && by.name === cat.name) || (!by && !!th.fixed?.[cat.name]);
  // a colour that is a property of the category (each well's platform): whole bars in that colour, not grouped slots
  let prop: Column | undefined;
  if (by && by.kind === 'cat' && !perCat) {
    const seen = new Map<number, number>();
    let one = true;
    for (const r of validRows(ctx.rows, cat, val, by)) {
      const k = cat.data[r], v = by.data[r];
      const was = seen.get(k);
      if (was === undefined) seen.set(k, v);
      else if (was !== v) {
        one = false;
        break;
      }
    }
    if (one && seen.size > 1) (prop = by), (perCat = true);
  }
  const split = by && by.kind === 'cat' && !perCat ? by : undefined;
  const rows = validRows(ctx.rows, cat, val, split ?? prop);
  const byCat = rowsBy(rows, cat);
  let codes = codesOf(cat, rows);
  const total = (rs: ArrayLike<number>) => aggregate(val ? values(val, rs) : new Float64Array(rs.length), agg);
  const totals = new Map(codes.map((k) => [k, total(byCat.get(k) ?? [])]));
  if (sort === 'desc') codes.sort((a, b) => totals.get(b)! - totals.get(a)!);
  if (sort === 'asc') codes.sort((a, b) => totals.get(a)! - totals.get(b)!);
  if (topN > 0) codes = codes.slice(0, topN);
  const col = colorer(ctx, split ?? prop);
  const catCol = perCat ? (prop ? col : colorer(ctx, cat)) : null;
  const segs = split ? codesOf(split, rows) : [-1];
  // values per [category][segment]
  const cells = codes.map((k) => {
    const rs = byCat.get(k) ?? [];
    const parts = rowsBy(rs, split);
    return segs.map((s) => {
      const r = s < 0 ? rs : (parts.get(s) ?? []);
      return { rows: r, v: r.length ? total(r) : Number.NaN };
    });
  });
  const additive = agg === 'sum' || agg === 'count';
  const stack = stacked && additive && segs.length > 1;
  let lo = 0, hi = 0;
  for (const c of cells) {
    let pos = 0, neg = 0;
    for (const s of c) {
      if (!isNum(s.v)) continue;
      if (stack) s.v >= 0 ? (pos += s.v) : (neg += s.v);
      else {
        hi = Math.max(hi, s.v);
        lo = Math.min(lo, s.v);
      }
    }
    hi = Math.max(hi, pos);
    lo = Math.min(lo, neg);
  }
  const boxes = new Boxes();
  const names = codes.map((k) => cat.labels![k]);
  const vLabel = val ? `${AGGS.find((a) => a[0] === agg)![1]} of ${label({ ...val, title: midTitle(val) })}` : 'Count';
  // highlight on the categories: those bars keep their colour and show their value, the rest go grey
  const fc = split ? null : focusCodes(th, cat);
  const barVals = Float64Array.from(codes.map((k) => totals.get(k)!));
  return {
    draw(g, w, h) {
      boxes.reset();
      if (!codes.length) return message(g, w, h, th, 'No rows');
      const f = frame(g, w, h, th, {
        x: horiz ? { domain: [lo, hi * 1.04], label: vLabel, vals: barVals } : { domain: [0, 0], bands: names },
        y: horiz ? { domain: [0, 0], bands: names, reverse: true } : { domain: [lo, hi * 1.04], label: vLabel, vals: barVals },
        legend: split || prop ? col.legend : undefined,
      });
      const callouts: { x: number; y: number; text: string }[] = [];
      const band = Math.abs((horiz ? f.sy(1) - f.sy(0) : f.sx(1) - f.sx(0)));
      // one colour per segment, as the colourer gives it (fixed colours, slot order)
      const segColor = segs.map((sg, j) => {
        if (sg < 0) return th.cat[0];
        const c = cells.find((cc) => cc[j].rows.length);
        return c ? col.of(c[j].rows[0]) : th.other;
      });
      // thin bars: 64 % of the band, and no wider than 44 px a bar (28 px each in a group)
      const nSub = stack ? 1 : segs.length;
      const gap = 2;
      const bw = Math.max(2, Math.min(band * 0.64, nSub > 1 ? nSub * 28 + gap * (nSub - 1) : 44));
      cells.forEach((c, i) => {
        let pos = 0, neg = 0;
        const n = stack ? 1 : c.length;
        const sub = (bw - gap * (n - 1)) / n;
        c.forEach((s, j) => {
          if (!isNum(s.v)) return;
          const base = stack ? (s.v >= 0 ? pos : neg) : 0;
          const end = base + s.v;
          if (stack) s.v >= 0 ? (pos = end) : (neg = end);
          const color = fc && !fc.has(codes[i]) ? th.other : catCol && s.rows.length ? catCol.of(s.rows[0]) : segColor[j];
          if (fc?.has(codes[i]) && j === c.length - 1 && isNum(totals.get(codes[i])!)) {
            // one bar per category here (no split): its end is the total
            const tv = totals.get(codes[i])!;
            const e = horiz ? f.sx(end) : f.sy(end);
            const mid = horiz ? f.sy(i) : f.sx(i);
            callouts.push(horiz ? { x: e + (tv < 0 ? -5 : 5), y: mid, text: fnum(tv) } : { x: mid, y: e + (tv < 0 ? 8 : -8), text: fnum(tv) });
          }
          const c0 = (horiz ? f.sy(i) : f.sx(i)) - bw / 2 + (stack ? 0 : j * (sub + gap));
          const width = stack ? bw : sub;
          const a = horiz ? f.sx(base) : f.sy(base);
          const b = horiz ? f.sx(end) : f.sy(end);
          const inner = stack && end !== base ? (horiz ? (b > a ? -gap / 2 : gap / 2) : (b < a ? gap / 2 : -gap / 2)) : 0;
          if (horiz) bar(g, a, c0, width, b + inner, dimIf(ctx, color), true);
          else bar(g, c0, a, width, b + inner, dimIf(ctx, color));
          // marked part (additive aggregations: the marked share of the bar)
          if (ctx.marked) {
            const mr: number[] = [];
            for (let q = 0; q < s.rows.length; q++) if (ctx.marked[s.rows[q]]) mr.push(s.rows[q]);
            if (mr.length) {
              const mv = additive ? total(mr) : s.v;
              const mb = horiz ? f.sx(base + mv) : f.sy(base + mv);
              if (horiz) bar(g, a, c0, width, mb, markColor(ctx), true);
              else bar(g, c0, a, width, mb, markColor(ctx));
            }
          }
          const label2 = segs[j] >= 0 ? split!.labels![segs[j]] : '';
          if (horiz) boxes.add(Math.min(a, b), c0, Math.abs(b - a), width, s.rows, () => ({ x: b, y: c0, title: names[i], lines: [[label2 || vLabel, fnum(s.v)], ['Rows', String(s.rows.length)]], color }));
          else boxes.add(c0, Math.min(a, b), width, Math.abs(b - a), s.rows, () => ({ x: c0 + width / 2, y: b, title: names[i], lines: [[label2 || vLabel, fnum(s.v)], ['Rows', String(s.rows.length)]], color }));
        });
      });
      for (const cl of callouts) callout(g, th, cl.text, cl.x, cl.y, horiz ? 'left' : 'center');
    },
    hit(x, y) {
      const b = boxes.at(x, y);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ============================================================== line / area
interface Series {
  name: string;
  color: string;
  xs: number[];
  ys: number[];
  rows: number[][];
  dash?: number[];
  /** the tile highlights some series: is this one of them (undefined: no highlight) */
  focus?: boolean;
  /** the y column it came from (its name) */
  col?: string;
}

function lineSeries(ctx: PlotCtx, x: Column, ys: Column[], by: Column | undefined, agg: string): Series[] {
  const th = ctx.theme;
  const out: Series[] = [];
  const groups = seriesOf(validRows(ctx.rows, x), by);
  const col = colorer(ctx, by);
  // oil, gas and water rate columns take their fluid colours (domain colours on)
  const fluid = fluidSeriesColors(th, ys.map((c) => c.name));
  // highlight: series of the series column, else y columns by name
  const byName = col.focus ? null : focusNames(th, ys.map((c) => c.name));
  groups.forEach(([code, rs], gi) => {
    ys.forEach((yc, yi) => {
      const sorted = sortRows(rs, x);
      const xs: number[] = [], vs: number[] = [], rr: number[][] = [];
      if (agg === 'none') {
        for (const r of sorted) {
          xs.push(x.data[r]);
          vs.push(yc.data[r]);
          rr.push([r]);
        }
      } else {
        let i = 0;
        while (i < sorted.length) {
          const xv = x.data[sorted[i]];
          const bucket: number[] = [];
          const vals: number[] = [];
          while (i < sorted.length && x.data[sorted[i]] === xv) {
            const v = yc.data[sorted[i]];
            bucket.push(sorted[i]);
            if (isNum(v)) vals.push(v);
            i++;
          }
          xs.push(xv);
          vs.push(vals.length ? aggregate(vals, agg as Agg) : Number.NaN);
          rr.push(bucket);
        }
      }
      const name = [code >= 0 ? by!.labels![code] : '', ys.length > 1 || code < 0 ? yc.title : ''].filter(Boolean).join(' · ');
      const focus = col.focus ? col.focus(rs[0]) : byName ? byName(yc.name) : undefined;
      const color = focus === false ? th.other : code >= 0 && ys.length === 1 ? col.of(rs[0]) : fluid && code < 0 ? fluid[yi] : catColor(th, code >= 0 ? gi * ys.length + yi : yi);
      out.push({ name, color, xs, ys: vs, rows: rr, focus, col: yc.name });
    });
  });
  return out;
}

function xyHover(series: Series[], f: () => Frame | null, x: number, xc: Column): Hit | null {
  const fr = f();
  if (!fr || !fr.inside(x, fr.top + 1)) return null;
  const xv = fr.sx.invert(x);
  let bestX = Number.NaN, bd = Infinity;
  for (const s of series)
    for (const v of s.xs) {
      const d = Math.abs(v - xv);
      if (d < bd) {
        bd = d;
        bestX = v;
      }
    }
  if (!isNum(bestX)) return null;
  const lines: [string, string][] = [];
  const rows: number[] = [];
  for (const s of series.slice(0, 12)) {
    const i = s.xs.indexOf(bestX);
    if (i >= 0 && isNum(s.ys[i])) {
      lines.push([s.name || 'value', fnum(s.ys[i])]);
      rows.push(...s.rows[i]);
    }
  }
  return { x: fr.sx(bestX), y: fr.top + 10, title: xc.kind === 'date' ? fdate(bestX) : fnum(bestX), lines, rows };
}

/** A soft fade under a single line (no baseline claim: it fades out, it is not an area chart). */
function wash(g: CanvasRenderingContext2D, px: number[], py: number[], bottom: number, color: string) {
  let top = Infinity, first = -1, last = -1;
  for (let i = 0; i < px.length; i++)
    if (isNum(px[i]) && isNum(py[i])) {
      if (first < 0) first = i;
      last = i;
      top = Math.min(top, py[i]);
    }
  if (first < 0 || last === first) return;
  const gr = g.createLinearGradient(0, top, 0, bottom);
  gr.addColorStop(0, withAlpha(color, 0.16));
  gr.addColorStop(1, withAlpha(color, 0));
  g.beginPath();
  g.moveTo(px[first], bottom);
  for (let i = first; i <= last; i++) if (isNum(px[i]) && isNum(py[i])) g.lineTo(px[i], py[i]);
  g.lineTo(px[last], bottom);
  g.closePath();
  g.fillStyle = gr;
  g.fill();
}

/** nameUpTo: how many series are named at their line ends instead of a legend (spider plots name all their parameters) */
function buildLine(ctx: PlotCtx, area = false, nameUpTo = 4): Model {
  const x = ctx.col('x');
  const ys = ctx.cols('y');
  if (!x || !ys.length) return need('Bind x and y');
  const by = ctx.col('series');
  const th = ctx.theme;
  const logY = ctx.opt<boolean>('logy');
  const agg = ctx.opt<string>('agg') ?? 'sum';
  const markers = ctx.opt<boolean>('markers');
  const series = lineSeries(ctx, x, ys, by?.kind === 'cat' ? by : undefined, area ? 'sum' : agg);
  // panels: y columns grouped by unit (never two scales on one axis)
  const units = [...new Set(ys.map((c) => c.unit ?? ''))];
  const panels = area ? [ys.map((c) => c.name)] : units.map((u) => ys.filter((c) => (c.unit ?? '') === u).map((c) => c.name));
  const pts = new Points(200_000);
  let frames: Frame[] = [];
  // stacked area: cumulative per x across series
  let stackTop: Map<number, number>[] = [];
  if (area) {
    const xsAll = [...new Set(series.flatMap((s) => s.xs))].sort((a, b) => a - b);
    let acc = new Map(xsAll.map((v) => [v, 0]));
    stackTop = series.map((s) => {
      const m = new Map(acc);
      s.xs.forEach((xv, i) => m.set(xv, (acc.get(xv) ?? 0) + (isNum(s.ys[i]) ? s.ys[i] : 0)));
      acc = m;
      return m;
    });
  }
  const panelSeries = panels.map((names) => series.filter((s) => names.includes(s.col!)));
  // highlight: grey context first, the named series over it; the named ones are labelled at their ends
  const hl = series.some((s) => s.focus !== undefined);
  if (hl) panelSeries.forEach((ss) => ss.sort((a, b) => Number(!!a.focus) - Number(!!b.focus)));
  const endValues = !area && !!ctx.opt<boolean>('endvalues');
  const labelled = (ss: Series[]) => (hl ? ss.filter((s) => s.focus) : ss);
  // a few series per panel are named at their line ends (in a gutter), so they need no legend
  const direct = (ss: Series[]) => {
    const n = labelled(ss).length;
    return !area && n <= (hl ? Math.max(6, nameUpTo) : nameUpTo) && (n > 1 || ((!!by || hl || endValues) && n === 1));
  };
  const allDirect = panelSeries.every(direct);
  // the values drawn in each panel: stat references (mean, P50) are of these
  const panelVals = panelSeries.map((ss) => Float64Array.from(ss.flatMap((s) => s.ys)));
  const endText = (s: Series, i: number) => {
    const v = endValues && isNum(s.ys[i]) ? fnum(s.ys[i]) : '';
    return s.name && v ? `${s.name}  ${v}` : s.name || v;
  };
  // many series: the coloured ones are named and the grey rest fold into one "Other" (frame's foldLegend)
  const coloured = series.filter((s) => s.color !== th.other).length;
  const legend: LegendItem[] = allDirect ? [] : series.length <= 24 || coloured <= 12 ? series.map((s) => ({ label: s.name, color: s.color, kind: area ? 'box' : 'line' })) : [];
  return {
    draw(g, w, h) {
      pts.reset();
      frames = [];
      const ph = (h - 4) / panels.length;
      g.font = FONT;
      panels.forEach((names, pi) => {
        const ss = panelSeries[pi];
        const named = direct(ss);
        const lastOf = (s: Series) => {
          let i = s.ys.length - 1;
          while (i > 0 && !isNum(s.ys[i])) i--;
          return i;
        };
        const gutter = named ? Math.min(w * 0.3, Math.max(...labelled(ss).map((s) => g.measureText(endText(s, lastOf(s))).width)) + 16) : 0;
        const vals = area ? [...stackTop[stackTop.length - 1].values(), 0] : ss.flatMap((s) => s.ys);
        let dom = logY ? extentOf(vals.filter((v) => v > 0)) : extentOf(vals);
        if (!logY && dom[0] > 0 && dom[0] < dom[1] * 0.4) dom = [0, dom[1]];
        g.save();
        g.translate(0, pi * ph);
        const unit = ys.find((c) => names.includes(c.name))?.unit;
        const f = frame(g, w, ph, th, {
          x: { type: axisType(x), domain: extentOf(series.flatMap((s) => s.xs)), label: pi === panels.length - 1 ? label(x) : undefined, hidden: pi < panels.length - 1 },
          y: { type: logY ? 'log' : 'linear', domain: dom, label: names.length === 1 ? label(ys.find((c) => c.name === names[0])) : unit ?? '', vals: area ? undefined : panelVals[pi] },
          legend: pi === 0 ? legend : undefined,
          right: gutter,
          // y references on the first panel (one unit); time markers across every panel
          refs: pi === 0 ? 'xy' : 'x',
        });
        frames.push({ ...f, top: f.top + pi * ph, bottom: f.bottom + pi * ph, inside: (px, py) => f.inside(px, py - pi * ph) });
        if (area) {
          // translucent layers, then a solid top line on each (lines last, so no fill covers one)
          series.forEach((s, si) => {
            const topM = stackTop[si];
            const botM = si ? stackTop[si - 1] : null;
            const xs = [...topM.keys()];
            g.beginPath();
            xs.forEach((xv, i) => (i ? g.lineTo(f.sx(xv), f.sy(topM.get(xv)!)) : g.moveTo(f.sx(xv), f.sy(topM.get(xv)!))));
            for (let i = xs.length - 1; i >= 0; i--) g.lineTo(f.sx(xs[i]), f.sy(botM ? botM.get(xs[i])! : 0));
            g.closePath();
            g.fillStyle = dimIf(ctx, withAlpha(s.color, 0.42));
            g.fill();
          });
          series.forEach((s, si) => {
            const topM = stackTop[si];
            const xs = [...topM.keys()];
            polyline(g, xs.map((xv) => f.sx(xv)), xs.map((xv) => f.sy(topM.get(xv)!)), dimIf(ctx, s.color), 1.75);
          });
        } else {
          for (const s of ss) {
            const px = s.xs.map((v) => f.sx(v));
            const py = s.ys.map((v) => f.sy(v));
            const context = s.focus === false;
            if (ss.length === 1 && !logY) wash(g, px, py, f.bottom, s.color);
            // many grey context lines read as one texture: lighter still
            polyline(g, px, py, dimIf(ctx, context && ss.length > 10 ? withAlpha(s.color, 0.6) : s.color), context ? 1.25 : 2);
            px.forEach((xx, i) => {
              if (!isNum(py[i])) return;
              const m = ctx.marked && s.rows[i].some((r) => ctx.marked![r]);
              if (m) dot(g, xx, py[i] + 0, 3.5, th.mark, th.surface);
              else if (!context && (markers || s.xs.length < 40)) dot(g, xx, py[i], 2.5, s.color, th.surface);
              pts.push(xx, py[i] + pi * ph, s.rows[i][0]);
            });
          }
          // the latest value of each series stands out; few series are named in the right gutter
          const ends = labelled(ss).map((s) => {
            const i = lastOf(s);
            return { s, i, x: f.sx(s.xs[i]), y: isNum(s.ys[i]) ? f.sy(s.ys[i]) : Number.NaN };
          }).filter((e) => isNum(e.y) && isNum(e.x));
          if (ends.length <= (hl ? 6 : 4)) for (const e of ends) dot(g, e.x, e.y, 3.5, dimIf(ctx, e.s.color), th.surface, 1.5);
          if (named) {
            g.font = FONT;
            g.textAlign = 'left';
            g.textBaseline = 'middle';
            const ys2 = spread(ends.map((e) => e.y), 14, f.top + 4, f.bottom - 4);
            ends.forEach((e, k) => {
              const lx = f.right + 8;
              if (Math.abs(ys2[k] - e.y) > 3) {
                // a short leader when the label had to move off its line
                g.strokeStyle = th.grid;
                g.lineWidth = 1;
                g.beginPath();
                g.moveTo(Math.max(e.x + 4, f.right + 1), e.y);
                g.lineTo(lx - 2, ys2[k]);
                g.stroke();
              }
              g.fillStyle = th.ink2;
              g.fillText(clip(g, endText(e.s, e.i), gutter - 10), lx, ys2[k]);
            });
          }
        }
        g.restore();
      });
    },
    hit(px, py) {
      const fi = frames.findIndex((f) => py >= f.top - 4 && py <= f.bottom + 4);
      const hit = xyHover(series, () => frames[Math.max(0, fi)] ?? null, px, x);
      if (hit) hit.y = py;
      return hit;
    },
    pick(sel) {
      const rows = pts.select(sel);
      // whole x-buckets of aggregated lines
      const set = new Set<number>();
      for (const s of series) s.rows.forEach((rr) => rr.some((r) => rows.includes(r)) && rr.forEach((r) => set.add(r)));
      return [...set];
    },
  };
}

// ==================================================================== scatter
function fitLine(kind: string, xs: number[], ys: number[], logx: boolean, logy: boolean) {
  // fit in the transformed space the user sees; kind 'linear' | 'exp' (log y) | 'power' (log-log)
  const tx = (v: number) => (kind === 'power' || logx ? Math.log10(v) : v);
  const ty = (v: number) => (kind === 'exp' || kind === 'power' || logy ? Math.log10(v) : v);
  const X: number[] = [], Y: number[] = [];
  xs.forEach((v, i) => {
    const a = tx(v), b = ty(ys[i]);
    if (isNum(a) && isNum(b)) {
      X.push(a);
      Y.push(b);
    }
  });
  const fit = linfit(X, Y);
  const back = (v: number) => {
    const yy = fit.a + fit.b * tx(v);
    return kind === 'exp' || kind === 'power' || logy ? Math.pow(10, yy) : yy;
  };
  return { ...fit, at: back };
}

export interface ScatterOpts {
  bubble?: boolean;
  logx?: boolean;
  logy?: boolean;
  xDomain?: [number, number];
  yDomain?: [number, number];
  reverseY?: boolean;
  xLabel?: string;
  yLabel?: string;
  /** the fit's reading: where it goes (default top right) and the symbols its equation uses (default x, y) */
  eqCorner?: 'tl' | 'tr' | 'bl' | 'br';
  eqNames?: [string, string];
  /** chart furniture drawn under the points (template lines, zones) and over them (labels) */
  under?: (g: CanvasRenderingContext2D, f: Frame) => void;
  over?: (g: CanvasRenderingContext2D, f: Frame) => void;
  /** extra tooltip lines */
  extra?: (row: number) => [string, string][];
}

export function buildScatter(ctx: PlotCtx, opts: ScatterOpts = {}): Model {
  const x = ctx.col('x');
  const y = ctx.col('y');
  if (!x || !y) return need('Bind x and y');
  const th = ctx.theme;
  const cc = ctx.col('color');
  const sc = ctx.col('size');
  const lab = ctx.col('label');
  const logx = opts.logx ?? !!ctx.opt<boolean>('logx');
  const logy = opts.logy ?? !!ctx.opt<boolean>('logy');
  const fitKind = ctx.opt<string>('fit') ?? 'none';
  const rows = validRows(ctx.rows, x, y).filter((r) => (!logx || x.data[r] > 0) && (!logy || y.data[r] > 0));
  const col0 = colorer(ctx, cc);
  // highlight: on the colour column (the colourer greys the rest), else on the label column (wells by name)
  const lf = !col0.focus && lab ? focusCodes(th, lab) : null;
  const isFocus = col0.focus ?? (lf ? (r: number) => lf.has(lab!.data[r]) : null);
  const col = lf ? { ...col0, of: (r: number) => (lf.has(lab!.data[r]) ? col0.of(r) : th.other) } : col0;
  const big = rows.length > 20_000;
  const mk = markerFor(rows.length, 4);
  const baseR = ctx.opt<number>('size') ?? (big ? 1.4 : mk.r);
  let sLo = 0, sHi = 1;
  if (sc) [sLo, sHi] = extent(sc, rows);
  const rad = (r: number) => {
    if (!sc) return baseR;
    const v = sc.data[r];
    if (!isNum(v)) return 2;
    const t = (v - sLo) / (sHi - sLo || 1);
    return Math.sqrt(4 + t * (opts.bubble ? 520 : 140)); // area ~ value
  };
  const pts = new Points(rows.length);
  const xDom = opts.xDomain ?? (logx ? positiveExtent(x, rows) : extent(x, rows, 0.03));
  const yDom = opts.yDomain ?? (logy ? positiveExtent(y, rows) : extent(y, rows, 0.03));
  const fits: { name: string; color: string; f: ReturnType<typeof fitLine>; lo: number; hi: number }[] = [];
  if (fitKind !== 'none' && rows.length > 2) {
    const groups = cc?.kind === 'cat' ? seriesOf(rows, cc) : [[-1, rows] as [number, Int32Array]];
    for (const [code, rs] of groups.slice(0, 8)) {
      if (rs.length < 3) continue;
      const xs = Array.from(rs, (r) => x.data[r]), ys2 = Array.from(rs, (r) => y.data[r]);
      let lo = Infinity, hi = -Infinity;
      for (const v of xs) (lo = Math.min(lo, v)), (hi = Math.max(hi, v));
      fits.push({ name: code >= 0 ? cc!.labels![code] : 'All', color: code >= 0 ? col.of(rs[0]) : th.ink2, f: fitLine(fitKind, xs, ys2, logx, logy), lo, hi });
    }
  }
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows with both values');
      const f = frame(g, w, h, th, {
        x: { type: logx ? 'log' : axisType(x), domain: xDom, label: opts.xLabel ?? label(x), nice: !opts.xDomain },
        y: { type: logy ? 'log' : axisType(y), domain: yDom, label: opts.yLabel ?? label(y), reverse: opts.reverseY, nice: !opts.yDomain },
        legend: col.legend.length ? col.legend : undefined,
        gradient: col.gradient,
      });
      g.save();
      g.beginPath();
      // a marker's width past the plot edge: points on a domain limit (0, or 1 for fractions) draw whole
      g.rect(f.left - 5, f.top - 5, f.right - f.left + 10, f.bottom - f.top + 10);
      g.clip();
      opts.under?.(g, f);
      let order = sc ? sortRows(rows, sc).reverse() : rows; // big bubbles first
      if (isFocus) order = Int32Array.from([...order.filter((r) => !isFocus(r)), ...order.filter((r) => isFocus(r))]); // context under focus
      const marked = ctx.marked;
      for (let i = 0; i < order.length; i++) {
        const r = order[i];
        const px = f.sx(x.data[r]), py = f.sy(y.data[r]);
        pts.push(px, py, r);
        if (marked && marked[r]) continue;
        const c = col.of(r);
        if (big) {
          g.fillStyle = marked ? withAlpha(c, 0.25) : withAlpha(c, 0.55);
          g.fillRect(px - 1, py - 1, 2, 2);
        } else dot(g, px, py, rad(r), marked ? withAlpha(c, 0.3) : opts.bubble ? withAlpha(c, 0.75) : mk.alpha < 1 ? withAlpha(c, mk.alpha) : c, marked ? undefined : th.surface, sc ? 1.25 : mk.ring);
      }
      if (marked)
        for (let i = 0; i < order.length; i++) {
          const r = order[i];
          if (!marked[r]) continue;
          dot(g, f.sx(x.data[r]), f.sy(y.data[r]), Math.max(2.5, rad(r)), th.mark, th.surface);
        }
      // fits
      // one fit spans the plot; a fit per group spans only that group's data, so no line is read where it has none
      for (const ft of fits) {
        const xs: number[] = [], yv: number[] = [];
        const [d0, d1] = fits.length > 1 ? [Math.max(ft.lo, f.sx.domain[0]), Math.min(ft.hi, f.sx.domain[1])] : f.sx.domain;
        for (let k = 0; k <= 60; k++) {
          const t = k / 60;
          const xv = logx ? Math.pow(10, Math.log10(d0) + t * (Math.log10(d1) - Math.log10(d0))) : d0 + t * (d1 - d0);
          xs.push(f.sx(xv));
          yv.push(f.sy(ft.f.at(xv)));
        }
        // haloed: a group's fit runs through its own points, in its own colour
        polyline(g, xs, yv, th.surface, 4.5);
        polyline(g, xs, yv, ft.color, 2, [6, 4]);
      }
      if (lab && (rows.length <= 2000 || isFocus)) {
        // biggest (or marked) first; labels that would collide are left to the tooltip; with a highlight only the highlighted
        const pri = (sc ? sortRows(rows, sc).reverse() : rows).filter((r) => !isFocus || isFocus(r)).sort((a, b) => (marked?.[b] ?? 0) - (marked?.[a] ?? 0));
        placeLabels(g, Array.from(pri, (r) => ({ x: f.sx(x.data[r]), y: f.sy(y.data[r]), text: fval(lab, r), r: rad(r) })), th, f, 40);
      }
      opts.over?.(g, f);
      g.restore();
      // the fit said once: one equation in the corner, or one row per group in a readings block
      if (fits.length) {
        const [xn, yn] = opts.eqNames ?? ['x', 'y'];
        const eqOf = (ft: (typeof fits)[number]) => {
          const a = fnum(ft.f.a), b = `${ft.f.b < 0 ? '−' : '+'} ${fnum(Math.abs(ft.f.b))}`;
          const eq = fitKind === 'linear' ? `${yn} = ${a} ${b} ${xn}` : fitKind === 'exp' ? `log ${yn} = ${a} ${b} ${xn}` : `log ${yn} = ${a} ${b} log ${xn}`;
          return `${eq}  r² ${fnum(ft.f.r2)}`;
        };
        const corner = opts.eqCorner ?? 'tr';
        if (fits.length === 1) {
          const right = corner[1] !== 'l', bottom = corner[0] === 'b';
          callout(g, th, eqOf(fits[0]), right ? f.right - 6 : f.left + 6, bottom ? f.bottom - 8 : f.top + 6, right ? 'right' : 'left', bottom ? 'alphabetic' : 'top');
        } else readings(g, th, f, 'Fit', fits.map((ft) => ({ text: `${ft.name}  ${eqOf(ft)}`, color: ft.color, dash: [6, 4] })), corner, 0.45);
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[x.title, fval(x, r)], [y.title, fval(y, r)]];
      if (cc) lines.push([cc.title, fval(cc, r)]);
      if (sc) lines.push([sc.title, fval(sc, r)]);
      if (opts.extra) lines.push(...opts.extra(r));
      for (const ft of fits) if (ft.name === 'All' || (cc && fval(cc, r) === ft.name)) lines.push([`Fit r²${fits.length > 1 ? ` (${ft.name})` : ''}`, fnum(ft.f.r2)]);
      return { x: pts.xs[i], y: pts.ys[i], title: lab ? fval(lab, r) : undefined, lines, rows: [r], color: col.of(r) };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ============================================================ density (2D)
function buildHexbin(ctx: PlotCtx): Model {
  const x = ctx.col('x');
  const y = ctx.col('y');
  if (!x || !y) return need('Bind x and y');
  const v = ctx.col('value');
  const th = ctx.theme;
  const nb = ctx.opt<number>('bins') || 40;
  const rows = validRows(ctx.rows, x, y);
  const [x0, x1] = extent(x, rows);
  const [y0, y1] = extent(y, rows);
  const cnt = new Float64Array(nb * nb), sum = new Float64Array(nb * nb), mk = new Float64Array(nb * nb);
  const cellRows: number[][] = Array.from({ length: nb * nb }, () => []);
  for (const r of rows) {
    const i = Math.min(nb - 1, Math.floor(((x.data[r] - x0) / (x1 - x0 || 1)) * nb));
    const j = Math.min(nb - 1, Math.floor(((y.data[r] - y0) / (y1 - y0 || 1)) * nb));
    const k = j * nb + i;
    cnt[k]++;
    cellRows[k].push(r);
    if (v && isNum(v.data[r])) sum[k] += v.data[r];
    if (ctx.marked?.[r]) mk[k]++;
  }
  const vals = Array.from(cnt, (c, k) => (c ? (v ? sum[k] / c : c) : Number.NaN));
  const [lo, hi] = extentOf(vals);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const f = frame(g, w, h, th, {
        x: { domain: [x0, x1], label: label(x), nice: false }, y: { domain: [y0, y1], label: label(y), nice: false },
        gradient: { title: v ? `Mean ${midTitle(v)}` : 'Count', lo, hi, map: seqMap(ctx, 'blues', v) },
      });
      const cw = (f.right - f.left) / nb, ch = (f.bottom - f.top) / nb;
      for (let k = 0; k < cnt.length; k++) {
        if (!cnt[k]) continue;
        const i = k % nb, j = Math.floor(k / nb);
        const px = f.left + i * cw, py = f.bottom - (j + 1) * ch;
        const t = v ? (vals[k] - lo) / (hi - lo || 1) : Math.log1p(cnt[k]) / Math.log1p(hi || 1);
        g.fillStyle = lutColor(seqMap(ctx, 'blues', v), 0.1 + 0.9 * t);
        g.fillRect(px, py, cw - 0.5, ch - 0.5);
        if (mk[k]) {
          g.strokeStyle = th.mark;
          g.lineWidth = 1.5;
          g.strokeRect(px + 0.75, py + 0.75, cw - 2, ch - 2);
        }
        boxes.add(px, py, cw, ch, cellRows[k], () => ({ x: px + cw / 2, y: py, lines: [['Count', String(cnt[k])], ...(v ? ([[`Mean ${midTitle(v)}`, fnum(vals[k])]] as [string, string][]) : [])] }));
      }
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ================================================================== histogram
function buildHistogram(ctx: PlotCtx): Model {
  const v = ctx.col('value');
  if (!v) return need('Bind a value');
  const by = ctx.col('color');
  const th = ctx.theme;
  const logx = ctx.opt<boolean>('logx');
  const nb = ctx.opt<number>('bins') || 30;
  const cum = ctx.opt<boolean>('cumulative');
  const rows = validRows(ctx.rows, v).filter((r) => !logx || v.data[r] > 0);
  const [lo, hi] = logx ? positiveExtent(v, rows) : extent(v, rows);
  const edges = binEdges(lo, hi, nb, logx);
  const groups = seriesOf(rows, by?.kind === 'cat' ? by : undefined);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const counts = groups.map(([, rs]) => {
    const c = Array.from({ length: nb }, () => [] as number[]);
    for (const r of rs) {
      const b = binIndex(edges, v.data[r], logx);
      if (b >= 0) c[b].push(r);
    }
    return c;
  });
  const stackMax = Math.max(1, ...edges.slice(0, -1).map((_, b) => counts.reduce((s, c) => s + c[b].length, 0)));
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const f = frame(g, w, h, th, {
        x: { type: logx ? 'log' : 'linear', domain: [edges[0], edges[nb]], label: label(v), nice: false },
        y: { domain: [0, stackMax * 1.05], label: 'Count' },
        legend: col.legend,
      });
      for (let b = 0; b < nb; b++) {
        let acc = 0;
        const x0 = f.sx(edges[b]) + 1, x1 = f.sx(edges[b + 1]) - 1;
        groups.forEach(([, rs], gi) => {
          const rr = counts[gi][b];
          if (!rr.length) return;
          const color = groups.length > 1 ? col.of(rs[0]) : th.cat[0];
          const y0 = f.sy(acc), y1 = f.sy(acc + rr.length) + (gi < groups.length - 1 ? 0 : 0);
          bar(g, x0, y0, Math.max(1, x1 - x0), y1 + (acc ? 1 : 0), dimIf(ctx, color));
          if (ctx.marked) {
            const m = rr.filter((r) => ctx.marked![r]).length;
            if (m) bar(g, x0, y0, Math.max(1, x1 - x0), f.sy(acc + m), th.mark);
          }
          const a = acc;
          boxes.add(x0, y1, x1 - x0, y0 - y1, rr, () => ({ x: (x0 + x1) / 2, y: f.sy(a + rr.length), title: `${fnum(edges[b])} – ${fnum(edges[b + 1])}`, lines: [[groups.length > 1 ? by!.labels![groups[gi][0]] : 'Count', String(rr.length)]], color }));
          acc += rr.length;
        });
      }
      if (cum) {
        const all = values(v, rows).sort();
        const xs: number[] = [], ys: number[] = [];
        all.forEach((val, i) => {
          if (i % Math.max(1, Math.floor(all.length / 300)) === 0 || i === all.length - 1) {
            xs.push(f.sx(val));
            ys.push(f.sy(((i + 1) / all.length) * stackMax));
          }
        });
        polyline(g, xs, ys, th.ink2, 1.5, [4, 3]);
        g.font = FONT;
        g.fillStyle = th.ink2;
        g.textAlign = 'right';
        g.fillText('100%', f.right - 2, f.sy(stackMax) - 6);
      }
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ========================================================== box and violin
function buildBox(ctx: PlotCtx, violin = false): Model {
  const v = ctx.col('value');
  if (!v) return need('Bind a value');
  const c = ctx.col('category');
  const th = ctx.theme;
  const logy = ctx.opt<boolean>('logy');
  const rows = validRows(ctx.rows, v, c).filter((r) => !logy || v.data[r] > 0);
  const groups = seriesOf(rows, c?.kind === 'cat' ? c : undefined);
  const col = colorer(ctx, c?.kind === 'cat' ? c : undefined);
  const stats = groups.map(([code, rs]) => {
    const s = Float64Array.from(rs, (r) => v.data[r]).sort();
    const q1 = qSorted(s, 0.25), q3 = qSorted(s, 0.75), iqr = q3 - q1;
    const lw = s.find((x) => x >= q1 - 1.5 * iqr) ?? s[0];
    let uw = s[s.length - 1];
    for (let i = s.length - 1; i >= 0; i--) if (s[i] <= q3 + 1.5 * iqr) {
      uw = s[i];
      break;
    }
    return { code, rs, s, q1, q3, med: qSorted(s, 0.5), lw, uw, name: code >= 0 ? c!.labels![code] : v.title, color: code >= 0 ? col.of(rs[0]) : th.cat[0] };
  });
  const pts = new Points(rows.length);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      pts.reset();
      boxes.reset();
      const f = frame(g, w, h, th, {
        x: { domain: [0, 0], bands: stats.map((s) => s.name) },
        y: { type: logy ? 'log' : 'linear', domain: logy ? positiveExtent(v, rows) : extent(v, rows, 0.04), label: label(v) },
      });
      const bw = Math.min(70, Math.abs(f.sx(1) - f.sx(0)) * 0.6);
      stats.forEach((s, i) => {
        const cx = f.sx(i);
        if (violin) {
          const grid = Array.from({ length: 60 }, (_, k) => s.s[0] + ((s.s[s.s.length - 1] - s.s[0]) * k) / 59);
          const dens = kde(s.s, grid);
          const dm = Math.max(...dens) || 1;
          g.beginPath();
          grid.forEach((gv, k) => g.lineTo(cx + (dens[k] / dm) * bw * 0.5, f.sy(gv)));
          for (let k = grid.length - 1; k >= 0; k--) g.lineTo(cx - (dens[k] / dm) * bw * 0.5, f.sy(grid[k]));
          g.closePath();
          g.fillStyle = dimIf(ctx, withAlpha(s.color, 0.55));
          g.fill();
          g.strokeStyle = s.color;
          g.lineWidth = 1.5;
          g.stroke();
          g.fillStyle = th.surface;
          g.fillRect(cx - 3, f.sy(s.q3), 6, f.sy(s.q1) - f.sy(s.q3));
          g.fillStyle = th.ink;
          g.fillRect(cx - 6, f.sy(s.med) - 1, 12, 2);
        } else {
          g.strokeStyle = th.ink2;
          g.lineWidth = 1.5;
          g.beginPath();
          g.moveTo(cx, f.sy(s.lw));
          g.lineTo(cx, f.sy(s.q1));
          g.moveTo(cx, f.sy(s.q3));
          g.lineTo(cx, f.sy(s.uw));
          g.moveTo(cx - bw / 4, f.sy(s.lw));
          g.lineTo(cx + bw / 4, f.sy(s.lw));
          g.moveTo(cx - bw / 4, f.sy(s.uw));
          g.lineTo(cx + bw / 4, f.sy(s.uw));
          g.stroke();
          g.fillStyle = dimIf(ctx, s.color);
          g.fillRect(cx - bw / 2, f.sy(s.q3), bw, f.sy(s.q1) - f.sy(s.q3));
          g.fillStyle = th.surface;
          g.fillRect(cx - bw / 2, f.sy(s.med) - 1, bw, 2);
          for (const r of s.rs) {
            const val = v.data[r];
            if (val < s.lw || val > s.uw) dot(g, cx, f.sy(val), 2.5, s.color, th.surface);
          }
        }
        for (const r of s.rs) {
          const py = f.sy(v.data[r]);
          pts.push(cx, py, r);
          if (ctx.marked?.[r]) dot(g, cx + ((r * 7919) % 11) - 5, py, 2.5, th.mark, th.surface);
        }
        boxes.add(cx - bw / 2, f.sy(s.uw), bw, f.sy(s.lw) - f.sy(s.uw), s.rs, () => ({
          x: cx, y: f.sy(s.q3), title: s.name, color: s.color,
          lines: [['n', String(s.s.length)], ['P90', fnum(qSorted(s.s, 0.9))], ['Q3', fnum(s.q3)], ['Median', fnum(s.med)], ['Q1', fnum(s.q1)], ['P10', fnum(qSorted(s.s, 0.1))]],
        }));
      });
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => pts.select(sel),
  };
}

// =================================================================== heatmap
function buildHeatmap(ctx: PlotCtx): Model {
  const cx = ctx.col('x');
  const cy = ctx.col('y');
  if (!cx || !cy || cx.kind !== 'cat' || cy.kind !== 'cat') return need('Bind two categories');
  const v = ctx.col('value');
  const agg = (v ? ctx.opt<Agg>('agg') : 'count') as Agg;
  const th = ctx.theme;
  const rows = validRows(ctx.rows, cx, cy);
  const xs = codesOf(cx, rows), ys = codesOf(cy, rows);
  const cell = new Map<string, number[]>();
  for (const r of rows) {
    const k = `${cx.data[r]},${cy.data[r]}`;
    let a = cell.get(k);
    if (!a) cell.set(k, (a = []));
    a.push(r);
  }
  const val = new Map([...cell].map(([k, rs]) => [k, aggregate(v ? values(v, rs) : new Float64Array(rs.length), agg)]));
  const [lo, hi] = extentOf(val.values());
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const f = frame(g, w, h, th, {
        x: { domain: [0, 0], bands: xs.map((k) => cx.labels![k]) },
        y: { domain: [0, 0], bands: ys.map((k) => cy.labels![k]), reverse: true },
        gradient: { title: v ? `${agg} ${midTitle(v)}` : 'Count', lo, hi, map: seqMap(ctx, 'blues', v) },
      });
      const cw = Math.abs(f.sx(1) - f.sx(0)), ch = Math.abs(f.sy(1) - f.sy(0));
      g.font = FONT;
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      const big = Math.max(Math.abs(lo), Math.abs(hi));
      const dp = big >= 1000 || !isNum(big) || big === 0 ? -1 : Math.max(0, Math.min(4, Math.ceil(-Math.log10(big)) + 2));
      const cellText = (x: number) => (dp < 0 ? fnum(x) : x.toFixed(dp));
      const fits = g.measureText(cellText(big)).width + 6 < cw - 2 && ch > 15;
      xs.forEach((a, i) => ys.forEach((b, j) => {
        const k = `${a},${b}`;
        const rs = cell.get(k);
        if (!rs) return;
        const t = (val.get(k)! - lo) / (hi - lo || 1);
        const px = f.sx(i) - cw / 2 + 1, py = f.sy(j) - ch / 2 + 1;
        const map = seqMap(ctx, 'blues', v);
        g.fillStyle = lutColor(map, 0.08 + 0.92 * t);
        g.fillRect(px, py, cw - 2, ch - 2);
        if (ctx.marked && rs.some((r) => ctx.marked![r])) {
          g.strokeStyle = th.mark;
          g.lineWidth = 2;
          g.strokeRect(px + 1, py + 1, cw - 4, ch - 4);
        }
        if (fits) {
          g.fillStyle = lutInk(map, 0.08 + 0.92 * t);
          g.fillText(cellText(val.get(k)!), px + cw / 2 - 1, py + ch / 2 - 1);
        }
        boxes.add(px, py, cw - 2, ch - 2, rs, () => ({ x: px + cw / 2, y: py, title: `${cx.labels![a]} · ${cy.labels![b]}`, lines: [[v ? `${agg} ${midTitle(v)}` : 'Count', fnum(val.get(k)!)], ['Rows', String(rs.length)]] }));
      }));
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// =================================================================== treemap
function squarify(items: { v: number; i: number }[], x: number, y: number, w: number, h: number, out: Map<number, [number, number, number, number]>) {
  const total = items.reduce((s, it) => s + it.v, 0);
  if (!items.length || total <= 0) return;
  let rest = items.slice().sort((a, b) => b.v - a.v);
  while (rest.length) {
    const short = Math.min(w, h);
    const scale = (w * h) / rest.reduce((s, it) => s + it.v, 0);
    let row: typeof rest = [];
    let worst = Infinity;
    for (const it of rest) {
      const cand = [...row, it];
      const sum = cand.reduce((s, c) => s + c.v * scale, 0);
      const mx = Math.max(...cand.map((c) => c.v * scale)), mn = Math.min(...cand.map((c) => c.v * scale));
      const wr = Math.max((short * short * mx) / (sum * sum), (sum * sum) / (short * short * mn));
      if (wr > worst) break;
      worst = wr;
      row = cand;
    }
    const sum = row.reduce((s, c) => s + c.v * scale, 0);
    const thick = sum / short;
    let off = 0;
    for (const it of row) {
      const len = (it.v * scale) / thick;
      if (w >= h) out.set(it.i, [x, y + off, thick, len]);
      else out.set(it.i, [x + off, y, len, thick]);
      off += len;
    }
    if (w >= h) {
      x += thick;
      w -= thick;
    } else {
      y += thick;
      h -= thick;
    }
    rest = rest.slice(row.length);
  }
}

function buildTreemap(ctx: PlotCtx): Model {
  const g1 = ctx.col('group');
  const g2 = ctx.col('subgroup');
  const sz = ctx.col('size');
  if (!g1 || g1.kind !== 'cat') return need('Bind a group');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, g1, sz);
  const col = colorer(ctx, g1);
  const outer = rowsBy(rows, g1);
  const total = (rs: number[]) => (sz ? values(sz, rs).reduce((a, b) => a + Math.max(0, b), 0) : rs.length);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const top = col.legend.length > 1 ? 24 : 4;
      const lay = new Map<number, [number, number, number, number]>();
      const keys = [...outer.keys()];
      squarify(keys.map((k) => ({ v: total(outer.get(k)!), i: k })), 4, top, w - 8, h - top - 4, lay);
      g.font = FONT;
      g.textBaseline = 'top';
      g.textAlign = 'left';
      for (const k of keys) {
        const [x, y, bw, bh] = lay.get(k) ?? [0, 0, 0, 0];
        const rs = outer.get(k)!;
        const color = col.of(rs[0]);
        const inner = new Map<number, [number, number, number, number]>();
        const sub = g2?.kind === 'cat' ? rowsBy(rs, g2) : new Map([[0, rs]]);
        squarify([...sub.keys()].map((s) => ({ v: total(sub.get(s)!), i: s })), x + 1, y + 1, bw - 2, bh - 2, inner);
        for (const [s, rr] of sub) {
          const [sx, sy, sw, sh] = inner.get(s) ?? [0, 0, 0, 0];
          if (sw < 1 || sh < 1) continue;
          const m = ctx.marked && rr.some((r) => ctx.marked![r]);
          g.fillStyle = m ? th.mark : dimIf(ctx, color);
          roundRect(g, sx + 1, sy + 1, sw - 2, sh - 2, 3);
          g.fill();
          const name = g2?.kind === 'cat' ? g2.labels![s] : g1.labels![k];
          if (sw > 40 && sh > 26) {
            g.fillStyle = m ? '#fff' : inkOn(color);
            g.font = FONT_B;
            g.fillText(name, sx + 5, sy + 5, sw - 10);
            g.font = FONT;
            g.fillText(fnum(total(rr)), sx + 5, sy + 18, sw - 10);
          }
          boxes.add(sx, sy, sw, sh, rr, () => ({ x: sx + sw / 2, y: sy, title: name, color, lines: [[g1.title, g1.labels![k]], [sz ? `Sum ${midTitle(sz)}` : 'Rows', fnum(total(rr))]] }));
        }
        g.strokeStyle = th.surface;
        g.lineWidth = 2;
        g.strokeRect(x, y, bw, bh);
      }
      if (col.legend.length > 1) {
        let lx = 8;
        for (const it of col.legend) {
          dot(g, lx + 5, 12, 4, it.color);
          g.fillStyle = th.ink2;
          g.textBaseline = 'middle';
          g.fillText(it.label, lx + 13, 12);
          lx += 24 + g.measureText(it.label).width;
          if (lx > w - 40) break;
        }
      }
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// =========================================================== parallel coords
function buildParallel(ctx: PlotCtx): Model {
  const axes = ctx.cols('axes').filter((c) => c.kind !== 'cat');
  if (axes.length < 2) return need('Bind two or more numeric axes');
  const th = ctx.theme;
  const cc = ctx.col('color');
  const rows = validRows(ctx.rows, ...axes);
  const col = colorer(ctx, cc);
  const ext = axes.map((a) => extent(a, rows));
  const step = Math.max(1, Math.floor(rows.length / 4000));
  let layout: { x: number[]; top: number; bottom: number } | null = null;
  return {
    draw(g, w, h) {
      const top = 30 + (col.legend.length > 1 || col.gradient ? 22 : 0), bottom = h - 22;
      const xs = axes.map((_, i) => 40 + ((w - 80) * i) / (axes.length - 1));
      layout = { x: xs, top, bottom };
      const yOf = (a: number, v: number) => bottom - ((v - ext[a][0]) / (ext[a][1] - ext[a][0] || 1)) * (bottom - top);
      if (col.legend.length > 1 || col.gradient) frame(g, w, 30, th, { x: { domain: [0, 1], hidden: true }, y: { domain: [0, 1], hidden: true }, legend: col.legend, gradient: col.gradient });
      g.clearRect(0, 20, w, h);
      const drawRow = (r: number, color: string, lw: number) => {
        g.strokeStyle = color;
        g.lineWidth = lw;
        g.beginPath();
        axes.forEach((a, i) => (i ? g.lineTo(xs[i], yOf(i, a.data[r])) : g.moveTo(xs[i], yOf(i, a.data[r]))));
        g.stroke();
      };
      for (let k = 0; k < rows.length; k += step) {
        const r = rows[k];
        if (ctx.marked?.[r]) continue;
        drawRow(r, withAlpha(col.of(r), ctx.marked ? 0.12 : 0.35), 1);
      }
      if (ctx.marked) for (const r of rows) if (ctx.marked[r]) drawRow(r, th.mark, 1.5);
      g.font = FONT;
      axes.forEach((a, i) => {
        g.strokeStyle = th.axis;
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(xs[i] + 0.5, top);
        g.lineTo(xs[i] + 0.5, bottom);
        g.stroke();
        g.fillStyle = th.ink;
        g.textAlign = 'center';
        g.textBaseline = 'bottom';
        g.fillText(a.title, xs[i], top - 12);
        g.fillStyle = th.ink2;
        g.fillText(fnum(ext[i][1]), xs[i], top - 1);
        g.textBaseline = 'top';
        g.fillText(fnum(ext[i][0]), xs[i], bottom + 3);
      });
    },
    hit(px, py) {
      if (!layout) return null;
      const i = layout.x.findIndex((x) => Math.abs(x - px) < 12);
      if (i < 0) return null;
      const v = ext[i][0] + ((layout.bottom - py) / (layout.bottom - layout.top)) * (ext[i][1] - ext[i][0]);
      return { x: px, y: py, title: axes[i].title, lines: [['Value', fnum(v)], ['Drag', 'over an axis to mark a range']] };
    },
    pick(sel) {
      if (!layout || sel.kind !== 'rect') return null;
      const x0 = Math.min(sel.x0, sel.x1), x1 = Math.max(sel.x0, sel.x1);
      const lay = layout;
      const hitAxes = lay.x.map((x, i) => [x, i] as const).filter(([x]) => x >= x0 - 8 && x <= x1 + 8);
      if (!hitAxes.length) return null;
      const yTo = (i: number, py: number) => ext[i][0] + ((lay.bottom - py) / (lay.bottom - lay.top)) * (ext[i][1] - ext[i][0]);
      return Array.from(rows).filter((r) => hitAxes.every(([, i]) => {
        const a = yTo(i, Math.max(sel.y0, sel.y1)), b = yTo(i, Math.min(sel.y0, sel.y1));
        const v = axes[i].data[r];
        return v >= a && v <= b;
      }));
    },
  };
}

// ============================================================ correlations
function buildCorr(ctx: PlotCtx): Model {
  const cs = ctx.cols('columns').filter((c) => c.kind !== 'cat');
  if (cs.length < 2) return need('Bind two or more numeric columns');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, ...cs);
  const r = cs.map((a) => cs.map((b) => pearson(Array.from(rows, (i) => a.data[i]), Array.from(rows, (i) => b.data[i]))));
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const names = cs.map((c) => c.title);
      const f = frame(g, w, h, th, {
        x: { domain: [0, 0], bands: names }, y: { domain: [0, 0], bands: names, reverse: true },
        gradient: { title: 'Pearson r', lo: -1, hi: 1, map: 'diverging' },
      });
      const cw = Math.abs(f.sx(1) - f.sx(0)), ch = Math.abs(f.sy(1) - f.sy(0));
      g.font = FONT;
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      cs.forEach((_, i) => cs.forEach((__, j) => {
        const v = r[i][j];
        const px = f.sx(i) - cw / 2 + 1, py = f.sy(j) - ch / 2 + 1;
        g.fillStyle = lutColor('diverging', 0.5 + v * 0.4);
        g.fillRect(px, py, cw - 2, ch - 2);
        if (cw > 28) {
          g.fillStyle = lutInk('diverging', 0.5 + v * 0.4);
          g.fillText(isNum(v) ? v.toFixed(2) : '–', px + cw / 2 - 1, py + ch / 2 - 1);
        }
        boxes.add(px, py, cw, ch, [], () => ({ x: px + cw / 2, y: py, title: `${names[i]} × ${names[j]}`, lines: [['r', isNum(v) ? v.toFixed(3) : '–'], ['n', String(rows.length)]] }));
      }));
    },
    hit(px, py) {
      return boxes.at(px, py)?.hit() ?? null;
    },
  };
}

function buildSplom(ctx: PlotCtx): Model {
  const cs = ctx.cols('columns').filter((c) => c.kind !== 'cat').slice(0, 5);
  if (cs.length < 2) return need('Bind two to five numeric columns');
  const th = ctx.theme;
  const cc = ctx.col('color');
  const rows = validRows(ctx.rows, ...cs);
  const col = colorer(ctx, cc);
  const ext = cs.map((c) => extent(c, rows, 0.04));
  const pts = new Points(rows.length * cs.length * cs.length);
  return {
    draw(g, w, h) {
      pts.reset();
      const top = col.legend.length > 1 ? 22 : 4;
      if (col.legend.length > 1) frame(g, w, 26, th, { x: { domain: [0, 1], hidden: true }, y: { domain: [0, 1], hidden: true }, legend: col.legend });
      g.clearRect(0, top, w, h);
      const n = cs.length;
      const left = 4, size = Math.min((w - left - 4) / n, (h - top - 4) / n);
      g.font = FONT;
      cs.forEach((a, i) => cs.forEach((b, j) => {
        const x0 = left + i * size, y0 = top + j * size;
        g.strokeStyle = th.grid;
        g.strokeRect(x0 + 2.5, y0 + 2.5, size - 5, size - 5);
        const sx = (v: number) => x0 + 4 + ((v - ext[i][0]) / (ext[i][1] - ext[i][0] || 1)) * (size - 8);
        const sy = (v: number) => y0 + size - 4 - ((v - ext[j][0]) / (ext[j][1] - ext[j][0] || 1)) * (size - 8);
        if (i === j) {
          const vals = values(a, rows);
          const e = binEdges(ext[i][0], ext[i][1], 16);
          const cnt = new Array(16).fill(0);
          for (const v of vals) {
            const k = binIndex(e, v);
            if (k >= 0) cnt[k]++;
          }
          const mx = Math.max(...cnt) || 1;
          cnt.forEach((c, k) => {
            g.fillStyle = th.cat[0];
            const bx = sx(e[k]), bw = sx(e[k + 1]) - bx - 1;
            g.fillRect(bx, y0 + size - 4 - (c / mx) * (size - 22), bw, (c / mx) * (size - 22));
          });
          g.fillStyle = th.ink;
          g.textAlign = 'left';
          g.textBaseline = 'top';
          g.fillText(a.title, x0 + 6, y0 + 5);
          return;
        }
        const step = Math.max(1, Math.floor(rows.length / 3000));
        for (let k = 0; k < rows.length; k += step) {
          const r = rows[k];
          const px = sx(a.data[r]), py = sy(b.data[r]);
          pts.push(px, py, r);
          g.fillStyle = ctx.marked?.[r] ? th.mark : withAlpha(col.of(r), ctx.marked ? 0.25 : 0.6);
          g.fillRect(px - 1.25, py - 1.25, 2.5, 2.5);
        }
      }));
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 6);
      if (i < 0) return null;
      const r = pts.rows[i];
      return { x: px, y: py, lines: cs.map((c) => [c.title, fval(c, r)] as [string, string]), rows: [r] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ================================================================= waterfall
function buildWaterfall(ctx: PlotCtx): Model {
  const st = ctx.col('step');
  const v = ctx.col('value');
  if (!st || !v) return need('Bind steps and values');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, st, v);
  const by = rowsBy(rows, st);
  const codes = codesOf(st, rows);
  const items = codes.map((k) => ({ name: st.labels![k], v: values(v, by.get(k)!).reduce((a, b) => a + b, 0), rows: by.get(k)! }));
  const totalName = ctx.opt<string>('total') || 'Total';
  let acc = 0;
  const bars = items.map((it) => {
    const b = { ...it, from: acc, to: acc + it.v };
    acc += it.v;
    return b;
  });
  bars.push({ name: totalName, v: acc, rows: [], from: 0, to: acc });
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const dom = extentOf(bars.flatMap((b) => [b.from, b.to, 0]));
      const f = frame(g, w, h, th, {
        x: { domain: [0, 0], bands: bars.map((b) => b.name) },
        y: { domain: [dom[0], dom[1] * 1.06], label: label(v) },
        legend: [{ label: 'Increase', color: th.cat[0], kind: 'box' }, { label: 'Decrease', color: th.cat[1], kind: 'box' }, { label: totalName, color: th.ink2, kind: 'box' }],
      });
      const bw = Math.abs(f.sx(1) - f.sx(0)) * 0.66;
      bars.forEach((b, i) => {
        const x = f.sx(i) - bw / 2;
        const total = i === bars.length - 1;
        const color = total ? th.ink2 : b.v >= 0 ? th.cat[0] : th.cat[1];
        const m = ctx.marked && b.rows.some((r) => ctx.marked![r]);
        g.fillStyle = m ? th.mark : dimIf(ctx, color);
        const y0 = f.sy(Math.max(b.from, b.to)), y1 = f.sy(Math.min(b.from, b.to));
        g.fillRect(x, y0, bw, Math.max(1, y1 - y0));
        if (i < bars.length - 1) {
          g.strokeStyle = th.axis;
          g.setLineDash([3, 3]);
          g.beginPath();
          g.moveTo(x + bw, f.sy(b.to) + 0.5);
          g.lineTo(f.sx(i + 1) - bw / 2, f.sy(b.to) + 0.5);
          g.stroke();
          g.setLineDash([]);
        }
        g.font = FONT;
        g.fillStyle = th.ink2;
        g.textAlign = 'center';
        g.textBaseline = 'bottom';
        g.fillText(fnum(b.v), x + bw / 2, y0 - 3);
        boxes.add(x, y0, bw, y1 - y0, b.rows, () => ({ x: x + bw / 2, y: y0, title: b.name, color, lines: [[v.title, fnum(b.v)], ['Running total', fnum(b.to)]] }));
      });
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

// ============================================================ cdf / probit
function buildCdf(ctx: PlotCtx, prob = false): Model {
  const v = ctx.col('value');
  if (!v) return need('Bind a value');
  const by = ctx.col('series');
  const th = ctx.theme;
  const exceed = ctx.opt<boolean>('exceedance');
  const logx = ctx.opt<boolean>('logx');
  const rows = validRows(ctx.rows, v).filter((r) => !logx || v.data[r] > 0);
  const groups = seriesOf(rows, by?.kind === 'cat' ? by : undefined);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const curves = groups.map(([code, rs]) => {
    const srt = Int32Array.from(rs).sort((a, b) => v.data[a] - v.data[b]);
    return { name: code >= 0 ? by!.labels![code] : v.title, color: code >= 0 ? col.of(rs[0]) : th.cat[0], rows: srt, vals: Array.from(srt, (r) => v.data[r]) };
  });
  const pts = new Points(rows.length);
  // probability paper reaches the data's own tails (the plotting positions of the largest series), up to 0.01% / 99.99%
  const pEnd = Math.max(1e-4, Math.min(0.005, 0.5 / Math.max(1, ...curves.map((c) => c.vals.length))));
  const PROBS = [0.0001, 0.001, 0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 0.999, 0.9999].filter((p) => p >= pEnd * 0.999 && p <= 1 - pEnd * 0.999);
  return {
    draw(g, w, h) {
      pts.reset();
      const xDom = logx ? positiveExtent(v, rows) : extent(v, rows);
      g.font = FONT;
      // probability paper labels its own y ticks: make room for the widest ("99.99%")
      const minLeft = prob ? Math.ceil(Math.max(...PROBS.map((p) => g.measureText(`${+(p * 100).toPrecision(3)}%`).width))) + 16 : undefined;
      const f = frame(g, w, h, th, {
        minLeft,
        x: { type: logx ? 'log' : 'linear', domain: xDom, label: label(v) },
        y: prob
          ? { domain: [probit(pEnd), probit(1 - pEnd)], nice: false, label: 'Cumulative probability', fmt: () => '' }
          : { domain: [0, 1], nice: false, label: exceed ? 'Probability of exceeding' : 'Cumulative probability', fmt: (p) => `${Math.round(p * 100)}%` },
        legend: curves.length > 1 ? curves.map((c) => ({ label: c.name, color: c.color, kind: 'line' })) : undefined,
      });
      if (prob) {
        g.font = FONT;
        g.fillStyle = th.ink2;
        g.textAlign = 'right';
        g.textBaseline = 'middle';
        g.strokeStyle = th.grid;
        let lastY = Infinity;
        for (const p of PROBS) {
          const y = Math.round(f.sy(probit(p))) + 0.5;
          g.beginPath();
          g.moveTo(f.left, y);
          g.lineTo(f.right, y);
          g.stroke();
          if (Math.abs(lastY - y) < 11 && p !== 0.5) continue; // no colliding labels on a short tile
          g.fillText(`${+(p * 100).toPrecision(3)}%`, f.left - 6, y);
          lastY = y;
        }
        g.save();
        g.beginPath();
        g.rect(f.left - 3, f.top - 3, f.right - f.left + 6, f.bottom - f.top + 6);
        g.clip();
      }
      for (const c of curves) {
        const n = c.vals.length;
        const xs: number[] = [], ys: number[] = [];
        c.vals.forEach((val, i) => {
          const p = (i + 0.5) / n;
          const yv = prob ? probit(p) : exceed ? 1 - p : p;
          const px = f.sx(val), py = f.sy(yv);
          xs.push(px);
          ys.push(py);
          pts.push(px, py, c.rows[i]);
        });
        if (prob) {
          // the petroleum percentiles on the paper: P90 at 10 % (exceeded nine times in ten), P50, P10 at 90 %
          if (c === curves[0])
            for (const [nm, q] of [['P90', 0.1], ['P50', 0.5], ['P10', 0.9]] as [string, number][]) {
              const y = Math.round(f.sy(probit(q))) + 0.5;
              polyline(g, [f.left, f.right], [y, y], th.ink3, 1, [4, 3]);
              callout(g, th, nm, f.right - 4, y - 7, 'right');
            }
          for (let i = 0; i < xs.length; i += Math.max(1, Math.floor(xs.length / 1500))) {
            const m = ctx.marked?.[c.rows[i]];
            dot(g, xs[i], ys[i], m ? 3 : 2.2, m ? th.mark : dimIf(ctx, c.color));
          }
        } else polyline(g, xs, ys, dimIf(ctx, c.color), 2);
        if (!prob && ctx.marked)
          c.rows.forEach((r, i) => ctx.marked![r] && dot(g, xs[i], ys[i], 3, th.mark, th.surface));
        // P90 / P50 / P10 (petroleum convention: P90 = the low case, exceeded 90% of the time)
        if (!prob && curves.length <= 3) {
          const s = Float64Array.from(c.vals);
          for (const [nm, q] of [['P90', 0.1], ['P50', 0.5], ['P10', 0.9]] as [string, number][]) {
            const val = qSorted(s, q);
            const px = f.sx(val), py = f.sy(exceed ? 1 - q : q);
            g.strokeStyle = th.ink3;
            g.setLineDash([3, 3]);
            g.lineWidth = 1;
            g.beginPath();
            g.moveTo(px, f.bottom);
            g.lineTo(px, py);
            g.lineTo(f.left, py);
            g.stroke();
            g.setLineDash([]);
            dot(g, px, py, 4, c.color, th.surface);
            g.font = FONT_B;
            g.textAlign = 'left';
            g.textBaseline = 'bottom';
            haloText(g, `${nm} ${fnum(val)}`, px + 6, py - 3, th.ink, th.surface);
          }
        }
      }
      if (prob) g.restore();
      // the reading: the mean and the spread (P10 / P90) for one curve; on probability paper P90 / P50 / P10 for one
      // series, the P50 per series (lower right: the points climb from lower left to upper right)
      const pct = (c: (typeof curves)[number], q: number) => qSorted(Float64Array.from(c.vals), q);
      if (!prob && curves.length === 1 && curves[0].vals.length > 1) {
        const c = curves[0], mean = c.vals.reduce((a, b) => a + b, 0) / c.vals.length;
        const p90 = pct(c, 0.1), p10 = pct(c, 0.9);
        const mx = f.sx(mean);
        g.fillStyle = th.ink;
        g.beginPath();
        g.moveTo(mx, f.bottom - 1);
        g.lineTo(mx - 4.5, f.bottom + 6);
        g.lineTo(mx + 4.5, f.bottom + 6);
        g.closePath();
        g.fill();
        // an exceedance curve falls to the right (top right free), a cumulative one rises (top left free)
        const right = !!exceed;
        callout(g, th, `Mean ${fnum(mean)} ▲${p90 > 0 ? ` · P10/P90 ${(p10 / p90).toFixed(2)}` : ''}`, right ? f.right - 6 : f.left + 8, f.top + 8, right ? 'right' : 'left');
      } else if (prob && curves.length > 1) {
        const rows2 = curves.map((c) => ({ c, p50: pct(c, 0.5) })).sort((a, b) => b.p50 - a.p50);
        readings(g, th, f, 'P50', rows2.map(({ c, p50 }) => ({ text: `${c.name}  ${fnum(p50)}`, color: c.color })), 'br', 0.42);
      } else if (prob && curves.length === 1) {
        const c = curves[0];
        callout(g, th, `P90 ${fnum(pct(c, 0.1))} · P50 ${fnum(pct(c, 0.5))} · P10 ${fnum(pct(c, 0.9))}`, f.right - 6, f.bottom - 8, 'right', 'alphabetic');
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const c = curves.find((cc) => cc.rows.includes(r))!;
      const k = c.rows.indexOf(r);
      const p = (k + 0.5) / c.rows.length;
      return { x: pts.xs[i], y: pts.ys[i], title: c.name, color: c.color, rows: [r], lines: [[v.title, fval(v, r)], [exceed ? 'P(exceed)' : 'P(≤)', `${((exceed ? 1 - p : p) * 100).toFixed(1)}%`]] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ================================================================== timeline
function buildTimeline(ctx: PlotCtx): Model {
  const lane = ctx.col('lane');
  const s = ctx.col('start');
  const e = ctx.col('end');
  if (!lane || !s || !e) return need('Bind lane, start and end');
  const cc = ctx.col('color');
  const lab = ctx.col('label');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, lane, s, e);
  const lanes = codesOf(lane, rows);
  const col = colorer(ctx, cc);
  const boxes = new Boxes();
  return {
    draw(g, w, h) {
      boxes.reset();
      const dom = extentOf([...Array.from(rows, (r) => s.data[r]), ...Array.from(rows, (r) => e.data[r])]);
      const f = frame(g, w, h, th, {
        x: { type: s.kind === 'date' ? 'time' : 'linear', domain: dom },
        y: { domain: [0, 0], bands: lanes.map((k) => lane.labels![k]), reverse: true },
        legend: col.legend,
      });
      const bh = Math.min(26, Math.abs(f.sy(1) - f.sy(0)) * 0.6);
      g.font = FONT;
      g.textBaseline = 'middle';
      g.textAlign = 'left';
      const span = dom[1] - dom[0] || 1;
      for (const r of rows) {
        const li = lanes.indexOf(lane.data[r]);
        const x0 = f.sx(s.data[r]), x1 = f.sx(e.data[r]);
        const y = f.sy(li) - bh / 2;
        const color = ctx.marked?.[r] ? th.mark : dimIf(ctx, col.of(r));
        // no duration: a milestone, a diamond named to its right
        if (e.data[r] - s.data[r] <= span * 0.002) {
          const d = Math.max(5, Math.min(8, bh / 2)), cy2 = y + bh / 2;
          g.fillStyle = color;
          g.strokeStyle = th.surface;
          g.lineWidth = 1.5;
          g.beginPath();
          g.moveTo(x0, cy2 - d);
          g.lineTo(x0 + d, cy2);
          g.lineTo(x0, cy2 + d);
          g.lineTo(x0 - d, cy2);
          g.closePath();
          g.fill();
          g.stroke();
          if (lab) haloText(g, fval(lab, r), x0 + d + 4, cy2, th.ink2, th.surface);
          boxes.add(x0 - d, cy2 - d, 2 * d, 2 * d, [r], () => ({
            x: x0, y: cy2 - d, title: lab ? fval(lab, r) : lane.labels![lane.data[r]], color: col.of(r), lines: [['Date', fval(s, r)], ...(cc ? ([[cc.title, fval(cc, r)]] as [string, string][]) : [])],
          }));
          continue;
        }
        g.fillStyle = color;
        g.beginPath();
        g.roundRect(x0 + 1, y, Math.max(2, x1 - x0 - 2), bh, 3);
        g.fill();
        if (lab && x1 - x0 > 40) {
          g.fillStyle = inkOn(color);
          g.fillText(fval(lab, r), x0 + 6, y + bh / 2, x1 - x0 - 10);
        }
        boxes.add(x0, y, x1 - x0, bh, [r], () => ({
          x: (x0 + x1) / 2, y, title: lab ? fval(lab, r) : lane.labels![lane.data[r]], color: col.of(r),
          lines: [['Start', fval(s, r)], ['End', fval(e, r)], ...(cc ? ([[cc.title, fval(cc, r)]] as [string, string][]) : []), ...(s.kind === 'date' ? ([['Days', fnum((e.data[r] - s.data[r]) / 864e5)]] as [string, string][]) : [])],
        }));
      }
      // today (or the date the tile names), over the bars
      const tOpt = String(ctx.opt<string>('today') ?? '').trim();
      const tv = tOpt.toLowerCase() === 'none' ? Number.NaN : s.kind !== 'date' ? Number(tOpt || Number.NaN) : tOpt ? Date.parse(tOpt) : Date.now();
      if (isNum(tv) && tv >= dom[0] && tv <= dom[1]) {
        const x = Math.round(f.sx(tv)) + 0.5;
        polyline(g, [x, x], [f.top, f.bottom], th.ink, 1.25, [4, 3]);
        g.font = FONT_B;
        g.textAlign = x > f.right - 60 ? 'right' : 'left';
        g.textBaseline = 'top';
        haloText(g, tOpt ? (s.kind === 'date' ? fdate(tv) : fnum(tv)) : 'Today', x + (x > f.right - 60 ? -4 : 4), f.top + 2, th.ink, th.surface);
      }
    },
    hit(px, py) {
      const b = boxes.at(px, py);
      return b ? { ...b.hit(), rows: b.rows } : null;
    },
    pick: (sel) => boxes.select(sel),
  };
}

const LOGY = { key: 'logy', label: 'Log y', type: 'bool' as const, default: false };
const LOGX = { key: 'logx', label: 'Log x', type: 'bool' as const, default: false };

export const BASIC: PlotDef[] = [
  {
    id: 'bar', name: 'Bar chart', group: 'basic', glyph: 'bar', blurb: 'Compare or rank an aggregated value across categories (top wells, totals per platform)',
    roles: [{ key: 'category', label: 'Category', kind: 'cat', required: true }, { key: 'value', label: 'Value', kind: 'num' }, { key: 'color', label: 'Split by', kind: 'cat' }],
    options: [AGG_OPT, { key: 'mode', label: 'Segments', type: 'select', default: 'stacked', options: [['stacked', 'Stacked'], ['grouped', 'Side by side']] },
      { key: 'horizontal', label: 'Horizontal', type: 'bool', default: false },
      { key: 'sort', label: 'Sort', type: 'select', default: 'none', options: [['none', 'Category order'], ['desc', 'Largest first'], ['asc', 'Smallest first']] },
      { key: 'top', label: 'Top N (0 = all)', type: 'number', default: 0, min: 0, step: 1 }],
    interaction: 'xy', sample: { dataset: 'wells', bind: { category: 'segment', value: 'cum_oil', color: 'platform' } }, build: buildBar,
  },
  {
    id: 'line', name: 'Line chart', group: 'basic', glyph: 'line', blurb: 'Rates and other values over time or depth, per well or series; one panel per unit',
    roles: [{ key: 'x', label: 'X', kind: 'numdate', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true, multi: true }, { key: 'series', label: 'Series', kind: 'cat' }],
    options: [{ key: 'agg', label: 'Same x', type: 'select', default: 'sum', options: [['sum', 'Sum'], ['mean', 'Mean'], ['max', 'Max'], ['none', 'Keep all']] }, LOGY, { key: 'markers', label: 'Markers', type: 'bool', default: false }, { key: 'endvalues', label: 'Last values', type: 'bool', default: false }],
    interaction: 'xy', sample: { dataset: 'production', bind: { x: 'date', y: ['oil_rate', 'water_rate'], series: 'platform' } }, build: (c) => buildLine(c),
  },
  {
    id: 'area', name: 'Stacked area', group: 'basic', glyph: 'area', blurb: 'Contributions to a total over time',
    roles: [{ key: 'x', label: 'X', kind: 'numdate', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'series', label: 'Stack by', kind: 'cat' }],
    interaction: 'xy', sample: { dataset: 'production', bind: { x: 'date', y: 'oil_rate', series: 'platform' } }, build: (c) => buildLine(c, true),
  },
  {
    id: 'scatter', name: 'Scatter / crossplot', group: 'basic', glyph: 'scatter', blurb: 'Two measures per row; colour, size, fits',
    roles: [{ key: 'x', label: 'X', kind: 'numdate', required: true }, { key: 'y', label: 'Y', kind: 'numdate', required: true }, { key: 'color', label: 'Colour', kind: 'any' }, { key: 'size', label: 'Size', kind: 'num' }, { key: 'label', label: 'Label', kind: 'cat' }],
    options: [LOGX, LOGY, { key: 'fit', label: 'Fit', type: 'select', default: 'none', options: [['none', 'None'], ['linear', 'Linear'], ['exp', 'Exponential (log y)'], ['power', 'Power (log-log)']] }, { key: 'size', label: 'Marker size', type: 'number', default: 3.5, min: 1, max: 10, step: 0.5 }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { x: 'PHIE', y: 'SW', color: 'zone' } }, build: (c) => buildScatter(c),
  },
  {
    id: 'bubble', name: 'Bubble chart', group: 'basic', glyph: 'bubble', blurb: 'Scatter with a third measure as bubble area',
    roles: [{ key: 'x', label: 'X', kind: 'numdate', required: true }, { key: 'y', label: 'Y', kind: 'numdate', required: true }, { key: 'size', label: 'Size', kind: 'num', required: true }, { key: 'color', label: 'Colour', kind: 'any' }, { key: 'label', label: 'Label', kind: 'cat' }],
    options: [LOGX, LOGY],
    interaction: 'xy', sample: { dataset: 'wells', bind: { x: 'phi_avg', y: 'perm_avg', size: 'cum_oil', color: 'segment', label: 'well' }, opts: { logy: true } }, build: (c) => buildScatter(c, { bubble: true }),
  },
  {
    id: 'hexbin', name: 'Density crossplot', group: 'basic', glyph: 'hexbin', blurb: '2D histogram for big crossplots (count or mean)',
    roles: [{ key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'value', label: 'Mean of', kind: 'num' }],
    options: [{ key: 'bins', label: 'Bins', type: 'number', default: 40, min: 5, max: 200, step: 1 }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { x: 'NPHI', y: 'RHOB' } }, build: buildHexbin,
  },
  {
    id: 'histogram', name: 'Histogram', group: 'basic', glyph: 'histogram', blurb: 'Distribution of a measure, stacked by category',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'color', label: 'Stack by', kind: 'cat' }],
    options: [{ key: 'bins', label: 'Bins', type: 'number', default: 30, min: 3, max: 200, step: 1 }, LOGX, { key: 'cumulative', label: 'Cumulative line', type: 'bool', default: false }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { value: 'PHIE', color: 'facies' } }, build: buildHistogram,
  },
  {
    id: 'box', name: 'Box plot', group: 'basic', glyph: 'box', blurb: 'Median, quartiles and outliers per category',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'category', label: 'Category', kind: 'cat' }],
    options: [LOGY], interaction: 'xy', sample: { dataset: 'logs', bind: { value: 'PERM', category: 'facies' }, opts: { logy: true } }, build: (c) => buildBox(c),
  },
  {
    id: 'violin', name: 'Violin plot', group: 'basic', glyph: 'violin', blurb: 'Distribution shape per category',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'category', label: 'Category', kind: 'cat' }],
    options: [LOGY], interaction: 'xy', sample: { dataset: 'logs', bind: { value: 'PHIE', category: 'zone' } }, build: (c) => buildBox(c, true),
  },
  {
    id: 'heatmap', name: 'Heat map', group: 'basic', glyph: 'heatmap', blurb: 'A value across two categories',
    roles: [{ key: 'x', label: 'Columns', kind: 'cat', required: true }, { key: 'y', label: 'Rows', kind: 'cat', required: true }, { key: 'value', label: 'Value', kind: 'num' }],
    options: [{ ...AGG_OPT, default: 'mean' }], interaction: 'xy', sample: { dataset: 'logs', bind: { x: 'zone', y: 'well', value: 'PHIE' }, opts: { agg: 'mean' } }, build: buildHeatmap,
  },
  {
    id: 'treemap', name: 'Treemap', group: 'basic', glyph: 'treemap', blurb: 'Part-to-whole across a hierarchy',
    roles: [{ key: 'group', label: 'Group', kind: 'cat', required: true }, { key: 'subgroup', label: 'Subgroup', kind: 'cat' }, { key: 'size', label: 'Size', kind: 'num' }],
    interaction: 'xy', sample: { dataset: 'wells', bind: { group: 'segment', subgroup: 'well', size: 'cum_oil' } }, build: buildTreemap,
  },
  {
    id: 'parallel', name: 'Parallel coordinates', group: 'basic', glyph: 'parallel', blurb: 'Screen many measures at once; drag on an axis to mark',
    roles: [{ key: 'axes', label: 'Axes', kind: 'num', required: true, multi: true }, { key: 'color', label: 'Colour', kind: 'any' }],
    interaction: 'xy', sample: { dataset: 'volumetrics', bind: { axes: ['grv', 'ntg', 'phi', 'sw', 'bo', 'stoiip'], color: 'stoiip' } }, build: buildParallel,
  },
  {
    id: 'corrmatrix', name: 'Correlation matrix', group: 'basic', glyph: 'matrix', blurb: 'Pairwise Pearson r',
    roles: [{ key: 'columns', label: 'Columns', kind: 'num', required: true, multi: true }],
    interaction: 'none', sample: { dataset: 'logs', bind: { columns: ['GR', 'RHOB', 'NPHI', 'DT', 'PHIE', 'SW', 'VSH'] } }, build: buildCorr,
  },
  {
    id: 'splom', name: 'Scatter matrix', group: 'basic', glyph: 'matrix', blurb: 'Every pair of up to five measures',
    roles: [{ key: 'columns', label: 'Columns', kind: 'num', required: true, multi: true }, { key: 'color', label: 'Colour', kind: 'any' }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { columns: ['GR', 'RHOB', 'NPHI', 'PHIE'], color: 'facies' } }, build: buildSplom,
  },
  {
    id: 'waterfall', name: 'Waterfall', group: 'basic', glyph: 'waterfall', blurb: 'How items build up to a total (NPV bridge)',
    roles: [{ key: 'step', label: 'Step', kind: 'cat', required: true }, { key: 'value', label: 'Value', kind: 'num', required: true }],
    options: [{ key: 'total', label: 'Total label', type: 'text', default: 'NPV' }],
    interaction: 'xy', sample: { dataset: 'npv', bind: { step: 'step', value: 'value' } }, build: buildWaterfall,
  },
  {
    id: 'cdf', name: 'S-curve (cumulative)', group: 'uncertainty', glyph: 'scurve', blurb: 'Cumulative or exceedance probability with P90/P50/P10',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'series', label: 'Series', kind: 'cat' }],
    options: [{ key: 'exceedance', label: 'Exceedance (expectation curve)', type: 'bool', default: true }, LOGX],
    interaction: 'xy', sample: { dataset: 'volumetrics', bind: { value: 'stoiip' } }, build: (c) => buildCdf(c),
  },
  {
    id: 'probit', name: 'Probability plot', group: 'basic', glyph: 'probit', blurb: 'Normal / log-normal probability paper',
    roles: [{ key: 'value', label: 'Value', kind: 'num', required: true }, { key: 'series', label: 'Series', kind: 'cat' }],
    options: [{ ...LOGX, label: 'Log x (log-normal)', default: true }],
    interaction: 'xy', sample: { dataset: 'logs', bind: { value: 'PERM', series: 'zone' }, opts: { logx: true } }, build: (c) => buildCdf(c, true),
  },
  {
    id: 'timeline', name: 'Timeline (Gantt)', group: 'basic', glyph: 'gantt', blurb: 'Activities over time by lane',
    roles: [{ key: 'lane', label: 'Lane', kind: 'cat', required: true }, { key: 'start', label: 'Start', kind: 'numdate', required: true }, { key: 'end', label: 'End', kind: 'numdate', required: true }, { key: 'color', label: 'Colour', kind: 'cat' }, { key: 'label', label: 'Label', kind: 'cat' }],
    options: [{ key: 'today', label: 'Today line (blank: today; a date; none: off)', type: 'text', default: '' }],
    interaction: 'xy', sample: { dataset: 'schedule', bind: { lane: 'rig', start: 'start', end: 'end', color: 'activity', label: 'well' } }, build: buildTimeline,
  },
];

export { buildLine };
export type { Selection };
