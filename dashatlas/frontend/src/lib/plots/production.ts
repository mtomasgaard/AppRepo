/**
 * Production and reservoir engineering: Arps decline, rate-cumulative, Chan WOR diagnostic,
 * water cut vs cumulative, Hall plot, P/Z, pressure-depth with fluid gradients and contacts,
 * relative permeability and depth profiles (mud-weight window).
 */
import { arpsFit, arpsRate, isNum, linfit } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { buildLine } from './basic';
import { trellis } from './trellis';
import {
  axisType, callout, catColor, colorer, dot, extentOf, fdate, fnum, FONT, FONT_B, FONT_TICK, frame, fval, haloText, label, labelColor, message, need,
  placeLabels, Points, polyline, readings, spread, validRows, withAlpha, type Frame, type LegendItem,
} from './kit';
import type { Model, PlotCtx, PlotDef } from './types';
import { curveColor, fluidColor } from '$lib/charts/colors';

const YEAR = 365.25 * 864e5;
const DAY = 864e5;

/** rows of one entity (well): the option, the first marked one, or the first */
function oneOf(ctx: PlotCtx, c: Column | undefined, rows: Int32Array, optKey = 'well'): { rows: Int32Array; name: string } {
  if (!c || c.kind !== 'cat') return { rows, name: '' };
  const want = ctx.opt<string>(optKey);
  let k = want ? c.labels!.indexOf(want) : -1;
  if (k < 0 && ctx.marked) for (const r of rows) if (ctx.marked[r]) {
    k = c.data[r];
    break;
  }
  if (k < 0 && rows.length) k = c.data[rows[0]];
  return { rows: rows.filter((r) => c.data[r] === k), name: c.labels![k] ?? '' };
}

/** sum of a measure per x (wells summed into a field total when no well is chosen) */
function sumByX(rows: Int32Array, x: Column, y: Column): { xs: number[]; ys: number[]; rows: number[][] } {
  const m = new Map<number, { v: number; rows: number[] }>();
  for (const r of rows) {
    const k = x.data[r], v = y.data[r];
    if (!isNum(k) || !isNum(v)) continue;
    const e = m.get(k);
    if (e) (e.v += v), e.rows.push(r);
    else m.set(k, { v, rows: [r] });
  }
  const ks = [...m.keys()].sort((a, b) => a - b);
  return { xs: ks, ys: ks.map((k) => m.get(k)!.v), rows: ks.map((k) => m.get(k)!.rows) };
}

// ===================================================================== decline
function buildDecline(ctx: PlotCtx): Model {
  const t = ctx.col('time');
  const q = ctx.col('rate');
  if (!t || !q) return need('Bind time and rate');
  const th = ctx.theme;
  const wellC = ctx.col('well');
  const scope = ctx.opt<string>('scope') ?? 'well';
  const years = ctx.opt<number>('forecast') ?? 10;
  const limit = ctx.opt<number>('limit') ?? 0;
  const logy = ctx.opt<boolean>('logy') ?? true;
  const base = validRows(ctx.rows, t, q);
  const pick = scope === 'well' ? oneOf(ctx, wellC, base) : { rows: base, name: 'All wells' };
  const s = sumByX(pick.rows, t, q);
  const unit = t.kind === 'date' ? YEAR : 1;
  // fit from the peak rate on (the decline period)
  let ip = 0;
  s.ys.forEach((v, i) => v > s.ys[ip] && (ip = i));
  const from = ctx.opt<number>('fromPeak') === 0 ? 0 : ip;
  // three or more dates without production at the end: the well has stopped, so there is nothing to forecast
  let last = s.ys.length - 1;
  while (last > from && !(s.ys[last] > 0)) last--;
  const stopped = s.ys.length - 1 - last >= 3;
  if (!stopped) last = s.ys.length - 1;
  const ft = s.xs.slice(from, last + 1).map((x) => (x - s.xs[from]) / unit);
  const fq = s.ys.slice(from, last + 1);
  const fit = arpsFit(ft, fq);
  const c0 = catColor(th, 0), c1 = catColor(th, 1);
  // the fit drawn from the peak to the horizon or the economic limit
  const perDay = t.kind === 'date' ? 365.25 : 1;
  const fc: { x: number[]; y: number[] } = { x: [], y: [] };
  let abandon = Number.NaN;
  // EUR = produced (the history, trapezoids) + remaining (the fit from the last month to the limit or the horizon)
  let np = 0, remaining = 0;
  for (let i = 1; i < s.xs.length; i++) np += ((s.ys[i - 1] + s.ys[i]) / 2) * ((s.xs[i] - s.xs[i - 1]) / unit) * perDay;
  if (fit) {
    const tH = ft[ft.length - 1], tEnd = tH + (stopped ? 0 : years), steps = 200;
    for (let k = 0; k <= steps; k++) {
      const tt = (tEnd * k) / steps, v = arpsRate(fit, tt);
      if (limit > 0 && v < limit) {
        abandon = s.xs[from] + tt * unit;
        break;
      }
      fc.x.push(s.xs[from] + tt * unit);
      fc.y.push(v);
    }
    let prev = arpsRate(fit, tH);
    for (let k = 1; !stopped && k <= steps && !(limit > 0 && prev < limit); k++) {
      const v = arpsRate(fit, tH + (years * k) / steps);
      if (limit > 0 && v < limit) break;
      remaining += ((prev + v) / 2) * (years / steps) * perDay;
      prev = v;
    }
  }
  const eur = np + remaining;
  const kind = !fit ? '' : fit.b < 0.05 ? 'Exponential' : fit.b > 0.95 ? 'Harmonic' : 'Hyperbolic';
  const histEnd = s.xs[last];
  // the axis covers the producing life: not the dates before first production, nor the idle years after a well stopped
  const first = Math.max(0, s.ys.findIndex((v) => v > 0));
  const xEnd = stopped ? Math.min(s.xs[s.xs.length - 1], histEnd + (histEnd - s.xs[first]) * 0.25) : s.xs[s.xs.length - 1];
  const pts = new Points(s.xs.length);
  let fr: Frame | null = null;
  return {
    draw(g, w, h) {
      pts.reset();
      if (!s.xs.length) return message(g, w, h, th, 'No production');
      const ally = [...s.ys, ...fc.y, ...(limit > 0 ? [limit * 0.8] : [])].filter((v) => v > 0);
      fr = frame(g, w, h, th, {
        x: { type: axisType(t), domain: extentOf([s.xs[first], xEnd, ...fc.x]), label: label(t) },
        y: { type: logy ? 'log' : 'linear', domain: logy ? extentOf(ally) : [0, Math.max(...ally) * 1.05], label: label(q) },
        legend: [
          { label: pick.name ? `${pick.name} history` : 'History', color: c0 },
          { label: 'Arps fit', color: c1, kind: 'line' },
          ...(stopped ? [] : [{ label: 'Forecast', color: c1, kind: 'dash' as const }]),
        ],
      });
      const f = fr;
      g.save();
      g.beginPath();
      g.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
      g.clip();
      s.xs.forEach((x, i) => {
        const v = s.ys[i];
        if ((logy && v <= 0) || i < first || x > xEnd) return;
        const px = f.sx(x), py = f.sy(v);
        pts.push(px, py, s.rows[i][0]);
        const m = ctx.marked && s.rows[i].some((r) => ctx.marked![r]);
        dot(g, px, py, m ? 3.5 : 2.5, m ? th.mark : i < from ? withAlpha(c0, 0.4) : c0, th.surface);
      });
      const hx: number[] = [], hy: number[] = [], px: number[] = [], py: number[] = [];
      fc.x.forEach((x, i) => {
        (x <= histEnd ? (hx.push(f.sx(x)), hy) : (px.push(f.sx(x)), py)).push(f.sy(fc.y[i]));
      });
      if (hx.length && px.length) px.unshift(hx[hx.length - 1]), py.unshift(hy[hy.length - 1]);
      polyline(g, hx, hy, c1, 2);
      polyline(g, px, py, c1, 2, [6, 4]);
      g.restore();
      // the reading: the total first, then what made it. Top right, where rates have fallen; in a narrow tile the corner with fewest marks
      const vu = q.unit ? ` ${q.unit.split('/')[0]}` : '';
      const reading = !fit ? [] : [
        `${stopped ? 'Np' : 'EUR'} ${fnum(eur)}${vu}`,
        ...(stopped ? [`Stopped ${t.kind === 'date' ? fdate(histEnd) : fnum(histEnd)}`] : [`Np ${fnum(np)} · remaining ${fnum(remaining)}`]),
        `${kind} · b ${fit.b.toFixed(2)} · Di ${(fit.di * 100).toFixed(0)} %/yr`,
      ];
      let right = true, readTop = f.top + 6;
      if (reading.length) {
        g.font = FONT_B;
        const rw = Math.max(...reading.map((r) => g.measureText(r).width)) + 12, rh = 50;
        const marks = (x0: number, y0: number) => {
          let n = 0;
          for (let i = 0; i < pts.xs.length; i++) if (pts.xs[i] > x0 - 4 && pts.xs[i] < x0 + rw + 4 && pts.ys[i] > y0 - 4 && pts.ys[i] < y0 + rh + 4) n++;
          for (let i = 0; i < hx.length; i++) if (hx[i] > x0 && hx[i] < x0 + rw && hy[i] > y0 && hy[i] < y0 + rh) n++;
          for (let i = 0; i < px.length; i++) if (px[i] > x0 && px[i] < x0 + rw && py[i] > y0 && py[i] < y0 + rh) n++;
          return n;
        };
        const spots = [
          { right: true, top: f.top + 6 }, { right: false, top: f.bottom - rh - 4 }, { right: true, top: f.bottom - rh - 4 }, { right: false, top: f.top + 6 },
        ].map((p) => ({ ...p, n: marks(p.right ? f.right - rw : f.left, p.top) }));
        const best = spots.reduce((a, b) => (b.n < a.n ? b : a));
        ({ right, top: readTop } = best);
      }
      const above = right && readTop === f.top + 6;
      // history | forecast, named at the top of the divide (under the reading when it stands there)
      const xh = f.sx(histEnd), yh = f.top + (above ? 58 : 8);
      if (fc.x.length && xh < f.right - 30) {
        polyline(g, [xh, xh], [yh + 8, f.bottom], th.ink3, 1, [2, 3]);
        if (!stopped) {
          callout(g, th, 'History', xh - 5, yh, 'right');
          if (xh + 60 < f.right) callout(g, th, 'Forecast', xh + 5, yh, 'left');
        }
      }
      // the economic limit, and where the forecast reaches it
      if (limit > 0) {
        const yl = f.sy(limit);
        polyline(g, [f.left, f.right], [yl, yl], th.ink2, 1.25, [6, 3]);
        callout(g, th, `Economic limit ${fnum(limit)}${q.unit ? ` ${q.unit}` : ''}`, f.left + 6, yl - 8);
        if (isNum(abandon)) {
          const xa = f.sx(abandon);
          dot(g, xa, yl, 4, c1, th.surface);
          callout(g, th, `Abandon ${t.kind === 'date' ? fdate(abandon) : fnum(abandon)}`, xa, yl + 12, xa > f.right - 60 ? 'right' : 'center');
        }
      }
      reading.forEach((r, i) => {
        g.textAlign = right ? 'right' : 'left';
        g.textBaseline = 'top';
        g.font = i ? FONT : FONT_B;
        haloText(g, r, right ? f.right - 6 : f.left + 6, readTop + (i ? 1 + i * 14 : 0), i ? th.ink2 : th.ink, th.surface);
      });
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      const k = s.rows.findIndex((rs) => rs[0] === r);
      return {
        x: pts.xs[i], y: pts.ys[i], title: t.kind === 'date' ? fdate(s.xs[k]) : fnum(s.xs[k]), color: c0,
        lines: [[q.title, fnum(s.ys[k])], ...(fit ? [['Fit', fnum(arpsRate(fit, (s.xs[k] - s.xs[from]) / unit))] as [string, string]] : [])],
        rows: s.rows[k],
      };
    },
    pick(sel) {
      const hit = new Set(pts.select(sel));
      return s.rows.filter((rs) => hit.has(rs[0])).flat();
    },
  };
}

// ====================================================== rate vs cumulative
function buildRateCum(ctx: PlotCtx): Model {
  const cum = ctx.col('cum'), rate = ctx.col('rate');
  if (!cum || !rate) return need('Bind cumulative and rate');
  const th = ctx.theme;
  const by = ctx.col('series');
  const rows = validRows(ctx.rows, cum, rate);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const groups = new Map<number, number[]>();
  for (const r of rows) {
    const k = by?.kind === 'cat' ? by.data[r] : -1;
    let a = groups.get(k);
    if (!a) groups.set(k, (a = []));
    a.push(r);
  }
  const limit = ctx.opt<number>('limit') ?? 0;
  const lastCum = (rs: number[]) => Math.max(...rs.map((r) => cum.data[r]));
  const top8 = new Set([...groups.entries()].sort((a, b) => lastCum(b[1]) - lastCum(a[1])).slice(0, 8).map(([k]) => k));
  const series = [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([code, rs]) => {
    rs.sort((a, b) => cum.data[a] - cum.data[b]);
    // straight-line extrapolation of the last third to the rate limit
    const tail = rs.slice(Math.floor(rs.length * 0.66)).filter((r) => rate.data[r] > 0);
    const fit = tail.length >= 3 ? linfit(tail.map((r) => cum.data[r]), tail.map((r) => rate.data[r])) : null;
    const eur = fit && fit.b < 0 ? (limit - fit.a) / fit.b : Number.NaN;
    const other = groups.size > 8 && !top8.has(code);
    return { code, rows: rs, color: other ? th.other : code >= 0 ? col.of(rs[0]) : catColor(th, 0), fit, eur, name: code >= 0 ? by!.labels![code] : 'All', other };
  });
  // the eight largest keep their colours (in label order); the rest fold into "Other"
  if (groups.size > 8) {
    const keep = series.filter((x) => !x.other);
    keep.forEach((x, i) => (x.color = catColor(th, i)));
  }
  const pts = new Points(rows.length);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const xmax = Math.max(...rows.map((r) => cum.data[r]), ...series.map((s) => (isNum(s.eur) ? s.eur : 0)));
      const f = frame(g, w, h, th, {
        x: { domain: [0, xmax * 1.03], label: label(cum) },
        y: { domain: [0, Math.max(...rows.map((r) => rate.data[r])) * 1.05], label: label(rate) },
        legend: series.length > 1 ? [...series.filter((x) => !x.other).map((x) => ({ label: x.name, color: x.color, kind: 'line' as const })), ...(series.some((x) => x.other) ? [{ label: 'Other', color: th.other, kind: 'line' as const }] : [])] : undefined,
      });
      g.save();
      g.beginPath();
      g.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
      g.clip();
      for (const s of [...series.filter((x) => x.other), ...series.filter((x) => !x.other)]) {
        const xs = s.rows.map((r) => f.sx(cum.data[r])), ys = s.rows.map((r) => f.sy(rate.data[r]));
        polyline(g, xs, ys, ctx.marked ? withAlpha(s.color, 0.4) : s.color, s.other ? 1 : 1.5);
        s.rows.forEach((r, i) => {
          pts.push(xs[i], ys[i], r);
          if (ctx.marked?.[r]) dot(g, xs[i], ys[i], 3, th.mark, th.surface);
        });
        if (s.fit && isNum(s.eur) && !s.other && series.length <= 8) {
          const last = s.rows[s.rows.length - 1];
          polyline(g, [f.sx(cum.data[last]), f.sx(s.eur)], [f.sy(s.fit.a + s.fit.b * cum.data[last]), f.sy(limit)], s.color, 1.5, [5, 4]);
          dot(g, f.sx(s.eur), f.sy(limit), 3.5, th.surface, s.color);
        }
      }
      g.restore();
      // the limit the lines run to, and the EUR where each meets it: said at the point for one, ranked for several
      if (limit > 0) {
        const yl = f.sy(limit);
        polyline(g, [f.left, f.right], [yl, yl], th.ink2, 1.25, [6, 3]);
        callout(g, th, `Rate limit ${fnum(limit)}${rate.unit ? ` ${rate.unit}` : ''}`, f.left + 6, yl - 8);
      }
      const cu = cum.unit ? ` ${cum.unit}` : '';
      const withEur = series.filter((x) => isNum(x.eur) && !x.other);
      if (series.length === 1 && withEur.length) {
        g.font = FONT_B;
        g.textAlign = 'right';
        g.textBaseline = 'top';
        haloText(g, `EUR ${fnum(withEur[0].eur)}${cu}`, f.right - 6, f.top + 6, th.ink, th.surface);
        callout(g, th, 'straight line to the limit', f.right - 6, f.top + 21, 'right', 'top');
      } else if (withEur.length > 1 && series.length <= 8) {
        const rank = [...withEur].sort((a, b) => b.eur - a.eur);
        readings(g, th, f, `EUR${cu ? ` (${cu.trim()})` : ''}, straight line`, rank.map((x) => ({ text: `${x.name}  ${fnum(x.eur)}`, color: x.color })), 'tr');
      }
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const s = series.find((ss) => ss.rows.includes(r));
      return {
        x: pts.xs[i], y: pts.ys[i], title: s?.name, color: s?.color, rows: [r],
        lines: [[cum.title, fval(cum, r)], [rate.title, fval(rate, r)], ...(s && isNum(s.eur) ? [['EUR (linear)', fnum(s.eur)] as [string, string]] : [])],
      };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ===================================================================== Chan
/**
 * Chan: one well (chosen, else marked), or with neither the wells with the most water as small
 * multiples, each saying whether its WOR derivative rises (channelling) or falls (coning).
 */
function buildChan(ctx: PlotCtx): Model {
  const t = ctx.col('time');
  const wor = ctx.col('wor');
  if (!t || !wor) return need('Bind time and WOR');
  const wc = ctx.col('well');
  const rows = validRows(ctx.rows, t, wor);
  const anyMarked = !!ctx.marked && rows.some((r) => ctx.marked![r]);
  if (wc?.kind === 'cat' && !ctx.opt<string>('well') && !anyMarked) {
    const most = new Map<number, number>();
    for (const r of rows) {
      const k = wc.data[r], v = wor.data[r];
      if (k >= 0 && v > 0) most.set(k, Math.max(most.get(k) ?? 0, v));
    }
    const n = Math.max(1, Math.min(24, Math.round(ctx.opt<number>('top') ?? 6)));
    const keep = new Set([...most.entries()].sort((a, b) => b[1] - a[1]).slice(0, n).map(([k]) => k));
    if (keep.size > 1)
      return trellis({ build: (c: PlotCtx) => chanOne(c, true) } as PlotDef, { ...ctx, rows: rows.filter((r) => keep.has(wc.data[r])) }, wc);
  }
  return chanOne(ctx, false);
}

function chanOne(ctx: PlotCtx, panel: boolean): Model {
  const t = ctx.col('time')!;
  const wor = ctx.col('wor')!;
  const th = ctx.theme;
  const pick = oneOf(ctx, ctx.col('well'), validRows(ctx.rows, t, wor));
  const rs = Array.from(pick.rows).filter((r) => wor.data[r] > 0).sort((a, b) => t.data[a] - t.data[b]);
  const t0 = rs.length ? t.data[rs[0]] : 0;
  const days = rs.map((r) => Math.max(1, (t.data[r] - t0) / (t.kind === 'date' ? DAY : 1) + 1));
  const w = rs.map((r) => wor.data[r]);
  // derivative on a log-smoothed series (central differences)
  const dw = w.map((_, i) => {
    const a = Math.max(0, i - 2), b = Math.min(w.length - 1, i + 2);
    return b > a ? (w[b] - w[a]) / (days[b] - days[a]) : Number.NaN;
  });
  const c0 = catColor(th, 0), c1 = catColor(th, 1);
  const pts = new Points(rs.length * 2);
  // the trend of the derivative over the later half (log-log slope): rising is channelling, falling coning
  const late = dw.map((v, i) => [days[i], v] as const).filter(([d, v], i) => v > 0 && d > 0 && i >= dw.length * 0.4);
  const fit = late.length >= 4 ? linfit(late.map(([d]) => Math.log10(d)), late.map(([, v]) => Math.log10(v))) : null;
  const verdict = !fit || !isNum(fit.b) ? '' : fit.b > 0.15 ? '↗ WOR′ rising: channelling' : fit.b < -0.15 ? '↘ WOR′ falling: coning' : 'WOR′ flat';
  // in small multiples the reading goes next to the panel title, off the data
  const short = !fit || !isNum(fit.b) ? undefined : fit.b > 0.15 ? '↗ channelling' : fit.b < -0.15 ? '↘ coning' : '→ flat';
  return {
    badge: panel ? short : undefined,
    draw(g, W, H) {
      pts.reset();
      if (rs.length < 3) return message(g, W, H, th, 'Too few points with water production');
      const ys = [...w, ...dw.filter((v) => v > 0)];
      const f = frame(g, W, H, th, {
        x: { type: 'log', domain: extentOf(days), label: panel ? 'Days' : `Days since ${fdate(t0)}${pick.name ? ` · ${pick.name}` : ''}` },
        y: { type: 'log', domain: extentOf(ys.filter((v) => v > 0)), label: panel ? 'WOR, WOR′' : 'WOR and WOR′ (1/d)' },
        legend: [{ label: 'WOR', color: c0 }, { label: 'WOR′', color: c1 }],
      });
      if (verdict && !panel) callout(g, th, verdict, f.left + 6, f.top + 8);
      rs.forEach((r, i) => {
        const px = f.sx(days[i]);
        const m = ctx.marked?.[r];
        dot(g, px, f.sy(w[i]), 2.5, m ? th.mark : c0, th.surface);
        pts.push(px, f.sy(w[i]), r);
        if (dw[i] > 0) {
          dot(g, px, f.sy(dw[i]), 2.5, m ? th.mark : c1, th.surface);
          pts.push(px, f.sy(dw[i]), r);
        }
      });
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const k = rs.indexOf(r);
      return { x: pts.xs[i], y: pts.ys[i], title: fdate(t.data[r]), rows: [r], lines: [['WOR', fnum(w[k])], ['WOR′', isNum(dw[k]) ? fnum(dw[k]) : '–'], ['Days', fnum(days[k])]] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ===================================================================== Hall
function buildHall(ctx: PlotCtx): Model {
  const t = ctx.col('time'), inj = ctx.col('rate'), p = ctx.col('pressure');
  if (!t || !inj || !p) return need('Bind time, injection rate and pressure');
  const th = ctx.theme;
  const pres = ctx.opt<number>('pres') ?? 250;
  const by = ctx.col('well');
  const rows = validRows(ctx.rows, t, inj, p).filter((r) => inj.data[r] > 0);
  const col = colorer({ ...ctx, rows }, by?.kind === 'cat' ? by : undefined);
  const groups = new Map<number, number[]>();
  for (const r of rows) {
    const k = by?.kind === 'cat' ? by.data[r] : -1;
    let a = groups.get(k);
    if (!a) groups.set(k, (a = []));
    a.push(r);
  }
  const series = [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([code, rs]) => {
    rs.sort((a, b) => t.data[a] - t.data[b]);
    let wi = 0, hall = 0;
    const xs: number[] = [], ys: number[] = [];
    rs.forEach((r, i) => {
      const dt = i ? (t.data[r] - t.data[rs[i - 1]]) / (t.kind === 'date' ? DAY : 1) : 0;
      wi += inj.data[r] * dt;
      hall += (p.data[r] - pres) * dt;
      xs.push(wi);
      ys.push(hall);
    });
    // the Hall slope early (first 40 %) and late (last 40 %): steeper is plugging / skin, flatter is fracturing
    const fitOf = (a: number, b: number) => (b - a >= 3 ? linfit(xs.slice(a, b), ys.slice(a, b)) : null);
    const k = Math.floor(xs.length * 0.4);
    const early = fitOf(0, k), late = fitOf(xs.length - k, xs.length);
    const ratio = early && late && early.b > 0 ? late.b / early.b : Number.NaN;
    const reading = !isNum(ratio) ? '' : ratio > 1.15 ? '↗ plugging' : ratio < 0.87 ? '↘ fracturing' : '→ steady';
    return { name: code >= 0 ? by!.labels![code] : 'All', color: code >= 0 ? col.of(rs[0]) : catColor(th, 0), rows: rs, xs, ys, early, late, ratio, reading };
  });
  const pts = new Points(rows.length);
  const unit = inj.unit?.split('/')[0] ?? '';
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No injection');
      const f = frame(g, w, h, th, {
        x: { domain: [0, Math.max(...series.flatMap((s) => s.xs)) * 1.02], label: `Cumulative injection${unit ? ` (${unit})` : ''}` },
        y: { domain: extentOf(series.flatMap((s) => s.ys)), label: `Σ (Pwf − ${pres}) · Δt${p.unit ? ` (${p.unit}·d)` : ''}` },
        legend: series.length > 1 && series.length <= 12 ? series.map((s) => ({ label: s.name, color: s.color, kind: 'line' as const })) : undefined,
      });
      for (const s of series) {
        const px = s.xs.map((v) => f.sx(v)), py = s.ys.map((v) => f.sy(v));
        polyline(g, px, py, s.color, 2);
        s.rows.forEach((r, i) => {
          pts.push(px[i], py[i], r);
          if (ctx.marked?.[r]) dot(g, px[i], py[i], 3, th.mark, th.surface);
        });
      }
      // one well: the early and late slopes drawn over the curve; several: the readings, ranked, top left
      g.font = FONT;
      const read = series.filter((s) => s.reading);
      if (series.length === 1 && read.length) {
        const s = series[0];
        for (const [fit, a, b] of [[s.early, 0, Math.floor(s.xs.length * 0.6)], [s.late, Math.floor(s.xs.length * 0.4), s.xs.length - 1]] as const) {
          if (!fit) continue;
          const xa = s.xs[a], xb = s.xs[b];
          polyline(g, [f.sx(xa), f.sx(xb)], [f.sy(fit.a + fit.b * xa), f.sy(fit.a + fit.b * xb)], th.ink2, 1.25, [5, 3]);
        }
        callout(g, th, `${s.reading} · late / early slope ${fnum(s.ratio)}`, f.left + 8, f.top + 8);
      } else if (read.length) {
        // lower right: Hall curves start at the origin and rise, so the space under them is free
        const rank = [...read].sort((a, b) => Math.abs(Math.log(b.ratio)) - Math.abs(Math.log(a.ratio)));
        readings(g, th, f, 'Late / early slope', rank.map((s) => ({ text: `${s.name}  ${fnum(s.ratio)} ${s.reading}`, color: s.color })), 'br');
      }
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const s = series.find((ss) => ss.rows.includes(r))!;
      const k = s.rows.indexOf(r);
      const slope = k > 2 ? (s.ys[k] - s.ys[k - 3]) / (s.xs[k] - s.xs[k - 3] || 1) : Number.NaN;
      return { x: pts.xs[i], y: pts.ys[i], title: `${s.name} · ${fdate(t.data[r])}`, color: s.color, rows: [r], lines: [['Hall', fnum(s.ys[k])], ['Slope', isNum(slope) ? fnum(slope) : '–']] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ======================================================================= P/Z
function buildPZ(ctx: PlotCtx): Model {
  const gp = ctx.col('gp'), pz = ctx.col('pz');
  if (!gp || !pz) return need('Bind cumulative gas and P/Z');
  const th = ctx.theme;
  const rows = validRows(ctx.rows, gp, pz);
  const fit = rows.length >= 2 ? linfit(Array.from(rows, (r) => gp.data[r]), Array.from(rows, (r) => pz.data[r])) : null;
  const giip = fit && fit.b < 0 ? -fit.a / fit.b : Number.NaN;
  const abandon = ctx.opt<number>('abandon') ?? 0;
  let gpNow = 0;
  for (const r of rows) gpNow = Math.max(gpNow, gp.data[r]);
  const c0 = catColor(th, 0), c1 = catColor(th, 1);
  const pts = new Points(rows.length);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const xmax = Math.max(...rows.map((r) => gp.data[r]), isNum(giip) ? giip : 0);
      const f = frame(g, w, h, th, {
        x: { domain: [0, xmax * 1.05], label: label(gp) },
        y: { domain: [0, Math.max(...rows.map((r) => pz.data[r]), fit ? fit.a : 0) * 1.05], label: label(pz) },
        legend: [{ label: 'Measured', color: c0 }, { label: 'Material balance line', color: c1, kind: 'dash' }],
      });
      const gu = gp.unit ? ` ${gp.unit}` : '';
      if (fit && isNum(giip)) {
        polyline(g, [f.sx(0), f.sx(giip)], [f.sy(fit.a), f.sy(0)], c1, 2, [6, 4]);
        dot(g, f.sx(giip), f.sy(0), 4, c1, th.surface);
        g.font = FONT_B;
        g.textAlign = 'right';
        g.textBaseline = 'bottom';
        // left of the point by as much as keeps the text under the falling line
        const slope = (f.sy(0) - f.sy(fit.a)) / Math.max(1, f.sx(giip) - f.sx(0));
        haloText(g, `GIIP ${fnum(giip)}${gu}`, f.sx(giip) - Math.min(120, Math.max(6, 18 / Math.max(slope, 0.01))), f.sy(0) - 4, th.ink, th.surface);
        callout(g, th, `Pi/Zi ${fnum(fit.a)}`, f.sx(0) + 8, f.sy(fit.a) - 10);
        // abandonment: the P/Z the field is given up at, and the recoverable gas where the line meets it
        if (abandon > 0 && abandon < fit.a) {
          const gr = (abandon - fit.a) / fit.b, ya = f.sy(abandon), xa = f.sx(gr);
          polyline(g, [f.left, f.right], [ya, ya], th.ink2, 1.25, [6, 3]);
          polyline(g, [xa, xa], [ya, f.bottom], th.ink3, 1, [2, 3]);
          dot(g, xa, ya, 4, c1, th.surface);
          callout(g, th, `Abandonment P/Z ${fnum(abandon)}`, f.left + 6, ya - 8);
          callout(g, th, `Recoverable ${fnum(gr)}${gu} · RF ${((gr / giip) * 100).toFixed(0)} %`, f.right - 8, f.top + 25, 'right');
        }
      }
      for (const r of rows) {
        const px = f.sx(gp.data[r]), py = f.sy(pz.data[r]);
        pts.push(px, py, r);
        dot(g, px, py, 3.5, ctx.marked?.[r] ? th.mark : c0, th.surface);
      }
      // produced so far, as a share of GIIP: top right (the line falls away from it)
      if (isNum(giip)) callout(g, th, `Produced ${fnum(gpNow)}${gu} · ${((gpNow / giip) * 100).toFixed(0)} % of GIIP`, f.right - 8, f.top + 10, 'right');
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      return { x: pts.xs[i], y: pts.ys[i], rows: [r], color: c0, lines: [[gp.title, fval(gp, r)], [pz.title, fval(pz, r)], ...(isNum(giip) ? [['GIIP', fnum(giip)] as [string, string]] : [])] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// =========================================================== pressure-depth
function buildPressureDepth(ctx: PlotCtx): Model {
  const p = ctx.col('pressure'), d = ctx.col('depth');
  if (!p || !d) return need('Bind pressure and depth');
  const th = ctx.theme;
  const fluid = ctx.col('fluid');
  const cc = ctx.col('color') ?? fluid;
  const rows = validRows(ctx.rows, p, d);
  const col = colorer(ctx, cc);
  // a gradient per fluid, P = a + b * depth, fitted only on the chosen rows (e.g. the initial survey)
  const fitBy = ctx.col('fitby');
  const fitVal = (ctx.opt<string>('fitvalue') ?? '').trim();
  const fitCode = fitBy?.kind === 'cat' ? (fitVal ? fitBy.labels!.indexOf(fitVal) : 0) : -1;
  const used = (r: number) => !fitBy || fitBy.kind !== 'cat' || fitBy.data[r] === fitCode;
  const grads: { name: string; color: string; a: number; b: number; lo: number; hi: number; n: number }[] = [];
  if (fluid?.kind === 'cat') {
    const byF = new Map<number, number[]>();
    for (const r of rows) {
      const k = fluid.data[r];
      if (k < 0 || !used(r)) continue;
      let a = byF.get(k);
      if (!a) byF.set(k, (a = []));
      a.push(r);
    }
    for (const [k, rs] of [...byF.entries()].sort((a, b) => a[0] - b[0])) {
      if (rs.length < 3) continue;
      const fit = linfit(rs.map((r) => d.data[r]), rs.map((r) => p.data[r]));
      const ds = rs.map((r) => d.data[r]);
      grads.push({ name: fluid.labels![k], color: labelColor(th, fluid.name, fluid.labels![k], k < 8 ? k : -1, fluid.labels!), a: fit.a, b: fit.b, lo: Math.min(...ds), hi: Math.max(...ds), n: rs.length });
    }
    grads.sort((a, b) => a.lo - b.lo);
  }
  // contacts where consecutive (by depth) gradient lines cross; below[i] is the contact under gradient i
  const contacts: { name: string; depth: number; pressure: number }[] = [];
  const below: number[] = grads.map(() => Number.NaN);
  for (let i = 0; i + 1 < grads.length; i++) {
    const A = grads[i], B = grads[i + 1];
    if (Math.abs(A.b - B.b) < 1e-12) continue;
    const dc = (B.a - A.a) / (A.b - B.b);
    if (!isNum(dc)) continue;
    below[i] = dc;
    contacts.push({ name: `${A.name[0]}${B.name[0]}C`.toUpperCase(), depth: dc, pressure: A.a + A.b * dc });
  }
  const pts = new Points(rows.length);
  const du = (d.unit ?? 'm').split(' ')[0];
  const gunit = `${p.unit ?? ''}/${du}`;
  // the units' water: the gradient of 1 g/cc, and the hydrostatic line from sea level (sea water, 1.025 g/cc)
  const pu = (p.unit ?? '').toLowerCase(), dm = du.toLowerCase().startsWith('m'), df = du.toLowerCase().startsWith('ft');
  const unitG: [number, number] | null =
    pu === 'bar' && dm ? [0.0981, 1.013] : pu === 'psi' && df ? [0.4335, 14.7] : pu === 'kpa' && dm ? [9.81, 101.3] : pu === 'mpa' && dm ? [0.00981, 0.1013] : null;
  const hydro = (ctx.opt<boolean>('hydro') ?? true) && unitG ? { b: unitG[0] * 1.025, a: unitG[1] } : null;
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No pressure points');
      const legend: LegendItem[] = [...col.legend];
      const f = frame(g, w, h, th, {
        x: { domain: extentOf(rows.map((r) => p.data[r]), 0.06), label: label(p) },
        y: { domain: extentOf([...rows.map((r) => d.data[r]), ...contacts.map((c) => c.depth)], 0.04), label: label(d), reverse: true },
        legend: legend.length ? legend : undefined, gradient: col.gradient,
      });
      g.save();
      g.beginPath();
      g.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
      g.clip();
      // each fluid owns the depths from the contact above it to the contact below: tinted, its gradient solid there
      // and dashed beyond; labelled with the gradient and the density it means
      const labels: { x: number; y: number; text: string }[] = [];
      const d0 = f.sy.invert(f.top), d1 = f.sy.invert(f.bottom);
      const legs = grads.map((gr, i) => ({ gr, top: i > 0 && isNum(below[i - 1]) ? below[i - 1] : d0, bot: isNum(below[i]) ? below[i] : d1 }));
      for (const { gr, top, bot } of legs) {
        const y0 = Math.max(f.top, f.sy(top)), y1 = Math.min(f.bottom, f.sy(bot));
        if (y1 > y0) {
          g.fillStyle = withAlpha(gr.color, th.mode === 'dark' ? 0.1 : 0.07);
          g.fillRect(f.left, y0, f.right - f.left, y1 - y0);
        }
      }
      if (hydro) {
        polyline(g, [f.sx(hydro.a + hydro.b * d0), f.sx(hydro.a + hydro.b * d1)], [f.top, f.bottom], th.ink3, 1, [1.5, 3]);
        const dh = d0 + (d1 - d0) * 0.12;
        labels.push({ x: f.sx(hydro.a + hydro.b * dh), y: f.sy(dh), text: `Hydrostatic ${hydro.b.toFixed(3)} ${gunit}` });
      }
      for (const { gr, top, bot } of legs) {
        const at = (dd: number) => f.sx(gr.a + gr.b * dd);
        polyline(g, [at(d0), at(d1)], [f.top, f.bottom], withAlpha(gr.color, 0.45), 1, [5, 4]);
        polyline(g, [at(top), at(bot)], [f.sy(top), f.sy(bot)], gr.color, 2);
        const dmid = (gr.lo + gr.hi) / 2;
        const rho = unitG ? ` · ${(gr.b / unitG[0]).toFixed(2)} g/cc` : '';
        labels.push({ x: at(dmid), y: f.sy(dmid), text: `${gr.name} ${gr.b.toFixed(3)} ${gunit}${rho}` });
      }
      g.font = FONT;
      g.textAlign = 'left';
      g.textBaseline = 'middle';
      const cy = spread(contacts.map((c) => f.sy(c.depth) - 8), 13, f.top + 6, f.bottom - 6);
      contacts.forEach((c, i) => {
        const py = f.sy(c.depth);
        g.strokeStyle = th.ink2;
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(f.left, py);
        g.lineTo(f.right, py);
        g.stroke();
        haloText(g, `${c.name} ${fnum(c.depth)}`, f.left + 4, cy[i], th.ink, th.surface);
      });
      for (const r of rows) {
        const px = f.sx(p.data[r]), py = f.sy(d.data[r]);
        pts.push(px, py, r);
        const c = ctx.marked?.[r] ? th.mark : ctx.marked ? withAlpha(col.of(r), 0.35) : col.of(r);
        if (used(r)) dot(g, px, py, 3.5, c, th.surface);
        else {
          // not used in the gradient fit: hollow
          g.strokeStyle = c;
          g.lineWidth = 1.5;
          g.beginPath();
          g.arc(px, py, 3, 0, Math.PI * 2);
          g.stroke();
        }
      }
      placeLabels(g, labels.map((l) => ({ ...l, r: 6 })), th, f);
      g.restore();
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[p.title, fval(p, r)], [d.title, fval(d, r)]];
      if (fluid) lines.push([fluid.title, fval(fluid, r)]);
      if (cc && cc !== fluid) lines.push([cc.title, fval(cc, r)]);
      if (fitBy) lines.push([fitBy.title, `${fval(fitBy, r)}${used(r) ? ' (in fit)' : ''}`]);
      return { x: pts.xs[i], y: pts.ys[i], rows: [r], color: col.of(r), lines };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ==================================================================== relperm
function buildRelperm(ctx: PlotCtx): Model {
  const sw = ctx.col('sw');
  const curves = ctx.cols('kr');
  if (!sw || !curves.length) return need('Bind saturation and one or more kr curves');
  const th = ctx.theme;
  const by = ctx.col('series');
  const logy = ctx.opt<boolean>('logy');
  const rows = validRows(ctx.rows, sw);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const groups = new Map<number, number[]>();
  for (const r of rows) {
    const k = by?.kind === 'cat' ? by.data[r] : -1;
    let a = groups.get(k);
    if (!a) groups.set(k, (a = []));
    a.push(r);
  }
  const dashes = [[], [6, 4], [2, 3], [8, 3, 2, 3]];
  const pts = new Points(rows.length * curves.length);
  // which curve is which phase (krw water, kro oil, krg gas)
  const phase = (c: Column) => (/krw|water|(^|_)w$/i.test(c.name) ? 'water' : /kro|oil|(^|_)o$/i.test(c.name) ? 'oil' : /krg|gas|(^|_)g$/i.test(c.name) ? 'gas' : null);
  const phases = curves.map(phase);
  const grouped = by?.kind === 'cat' && groups.size > 1;
  const wi = phases.indexOf('water'), oi = phases.indexOf('oil');
  // per group: connate water (last Sw with krw ~ 0), 1 - Sor (first Sw with kro ~ 0) and the krw = kro crossover
  const reads = [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([k, rs]) => {
    rs.sort((a, b) => sw.data[a] - sw.data[b]);
    let swc = Number.NaN, sor1 = Number.NaN, cross = Number.NaN;
    if (wi >= 0 && oi >= 0) {
      const kw = curves[wi].data, ko = curves[oi].data;
      for (const r of rs) if (kw[r] <= 1e-6) swc = sw.data[r];
      for (let i = rs.length - 1; i >= 0; i--) if (ko[rs[i]] <= 1e-6) sor1 = sw.data[rs[i]];
      for (let i = 1; i < rs.length; i++) {
        const a = rs[i - 1], b = rs[i];
        const d0 = kw[a] - ko[a], d1 = kw[b] - ko[b];
        if (isNum(d0) && isNum(d1) && d0 <= 0 && d1 > 0) {
          cross = sw.data[a] + ((sw.data[b] - sw.data[a]) * -d0) / (d1 - d0 || 1);
          break;
        }
      }
    }
    return { name: k >= 0 && by ? by.labels![k] : '', color: grouped ? col.of(rs[0]) : th.ink2, swc, sor1, cross };
  });
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const ys = curves.flatMap((c) => Array.from(rows, (r) => c.data[r])).filter((v) => isNum(v) && (!logy || v > 0));
      // one rock type: curves in their phase colours; several: rock-type colours, phase by dash
      const phaseCss = (ci: number) => (!grouped && phases[ci] && th.semantic ? fluidColor(th, phases[ci]!) : null);
      const legend: LegendItem[] = [
        ...(grouped ? col.legend.map((l) => ({ ...l, kind: 'line' as const })) : []),
        ...curves.map((c, i) => ({ label: c.title, color: phaseCss(i) ?? th.ink2, kind: (grouped && i ? 'dash' : 'line') as LegendItem['kind'] })),
      ];
      const f = frame(g, w, h, th, {
        x: { domain: [0, 1], label: label(sw), nice: false },
        y: { type: logy ? 'log' : 'linear', domain: logy ? extentOf(ys) : [0, Math.max(1, ...ys)], label: curves.length === 1 ? label(curves[0]) : 'Relative permeability' },
        legend,
      });
      const one = reads.length === 1 ? reads[0] : null;
      // the mobile range Swc .. 1 - Sor (one rock type), shaded under the curves
      if (one && isNum(one.swc) && isNum(one.sor1) && one.sor1 > one.swc) {
        g.fillStyle = withAlpha(th.ink3, th.mode === 'dark' ? 0.1 : 0.06);
        g.fillRect(f.sx(one.swc), f.top, f.sx(one.sor1) - f.sx(one.swc), f.bottom - f.top);
      }
      for (const [, rs] of [...groups.entries()].sort((a, b) => a[0] - b[0])) {
        const color = grouped ? col.of(rs[0]) : catColor(th, 0);
        curves.forEach((c, ci) => {
          const px = rs.map((r) => f.sx(sw.data[r])), py = rs.map((r) => (logy && !(c.data[r] > 0) ? Number.NaN : f.sy(c.data[r])));
          polyline(g, px, py, phaseCss(ci) ?? color, 2, grouped ? dashes[ci % dashes.length] : []);
          rs.forEach((r, i) => isNum(py[i]) && pts.push(px[i], py[i], r));
        });
      }
      // endpoints and crossover
      g.font = FONT;
      if (one) {
        for (const [v, s] of [[one.swc, `Swc ${fnum(one.swc)}`], [one.sor1, `1−Sor ${fnum(one.sor1)}`]] as [number, string][]) {
          if (!isNum(v)) continue;
          const px = Math.round(f.sx(v)) + 0.5;
          polyline(g, [px, px], [f.top, f.bottom], th.ink3, 1, [3, 3]);
          callout(g, th, s, px + (v < 0.5 ? 4 : -4), f.top + 8, v < 0.5 ? 'left' : 'right');
        }
      }
      const crossed = reads.filter((r) => isNum(r.cross));
      for (const r of crossed) {
        const kw = curves[wi];
        // the kr value at the crossover, on the water curve
        const rs = groups.get(by && r.name ? by.labels!.indexOf(r.name) : -1) ?? [];
        let kv = Number.NaN;
        for (let i = 1; i < rs.length; i++)
          if (sw.data[rs[i]] >= r.cross) {
            const a = rs[i - 1], b = rs[i], t = (r.cross - sw.data[a]) / (sw.data[b] - sw.data[a] || 1);
            kv = kw.data[a] + t * (kw.data[b] - kw.data[a]);
            break;
          }
        if (isNum(kv) && (!logy || kv > 0)) dot(g, f.sx(r.cross), f.sy(kv), 3.5, r.color === th.ink2 ? th.ink : r.color, th.surface);
      }
      // the reading: crossover Sw (above 0.5 suggests water-wet, Craig's rule), ranked when there are several rock types
      if (crossed.length) {
        const wet = (x: number) => (x > 0.5 ? 'water-wet' : 'oil-wet');
        const cx = (f.left + f.right) / 2;
        if (crossed.length === 1) callout(g, th, `Crossover Sw ${fnum(crossed[0].cross)} · ${wet(crossed[0].cross)}`, cx, f.top + (one ? 24 : 8), 'center');
        else readings(g, th, f, 'Crossover Sw', crossed.map((r) => ({ text: `${r.name}  ${fnum(r.cross)} · ${wet(r.cross)}`, color: r.color })), 'tc');
      }
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[sw.title, fval(sw, r)], ...curves.map((c) => [c.title, fval(c, r)] as [string, string])];
      if (by) lines.unshift([by.title, fval(by, r)]);
      return { x: pts.xs[i], y: pts.ys[i], rows: [r], lines };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ============================================================== depth profile
/** a pressure-gradient curve by its name: pore pressure, fracture gradient, mud weight, overburden, hydrostatic */
function ppfgKey(name: string): 'pp' | 'fg' | 'mw' | 'ob' | 'hyd' | null {
  const n = name.toLowerCase();
  if (/pore|^pp\b|^ppg$/.test(n)) return 'pp';
  if (/frac|^fg\b|^fit\b|^lot\b/.test(n)) return 'fg';
  if (/mud|^mw\b|^ecd/.test(n)) return 'mw';
  if (/overburden|^ob\b|^obg|^sv\b|vertical stress/.test(n)) return 'ob';
  if (/hydro/.test(n)) return 'hyd';
  return null;
}

function buildDepthProfile(ctx: PlotCtx): Model {
  const d = ctx.col('depth');
  const curves = ctx.cols('curves');
  if (!d || !curves.length) return need('Bind depth and one or more curves');
  const th = ctx.theme;
  const lo = ctx.col('low'), hi = ctx.col('high');
  const rows = validRows(ctx.rows, d).slice().sort((a, b) => d.data[a] - d.data[b]);
  const pts = new Points(rows.length * curves.length);
  // curves in the same unit share the axis (one x scale per chart)
  const unit = curves[0].unit ?? '';
  const use = curves.filter((c) => (c.unit ?? '') === unit);
  // pressure curves keep their drilling colours (pore pressure red, fracture blue, mud weight orange, ...)
  let other = 0;
  const looks = use.map((c) => {
    const k = ppfgKey(c.name);
    const color = (k && curveColor(th, k)) ?? catColor(th, other++);
    return { c, k, color, width: k === 'mw' ? 2.25 : k === 'hyd' ? 1.25 : 2, dash: k === 'hyd' ? [5, 4] : k === 'ob' ? [8, 3] : [] };
  });
  // casing shoes: the depths given, else where the mud weight steps (a new section is drilled below each shoe)
  const shoeOpt = String(ctx.opt<string>('shoes') ?? '').trim().toLowerCase();
  let shoes: number[] = [];
  if (shoeOpt && shoeOpt !== 'none') shoes = shoeOpt.split(/[,; ]+/).map(Number).filter(isNum);
  else if (!shoeOpt) {
    const mw = looks.find((l) => l.k === 'mw')?.c;
    if (mw)
      for (let i = 1; i < rows.length; i++) {
        const a = mw.data[rows[i - 1]], b = mw.data[rows[i]];
        if (isNum(a) && isNum(b) && Math.abs(b - a) > 0.005 * Math.max(1, Math.abs(a))) shoes.push(d.data[rows[i - 1]]);
      }
  }
  shoes = shoes.sort((a, b) => a - b).slice(0, 8);
  const emw = /^(sg|ppg|g\/cc|g\/cm3|kg\/l)$/i.test(unit.trim());
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const xs = use.flatMap((c) => Array.from(rows, (r) => c.data[r]));
      const legend = looks.map((l) => ({ label: l.c.title, color: l.color, kind: (l.dash.length ? 'dash' : 'line') as 'dash' | 'line' }));
      const casingW = shoes.length ? 16 + shoes.length * 5 + g.measureText('0,000').width : 0;
      const xName = emw ? 'Equivalent mud weight' : use.length === 1 ? use[0].title : 'Value';
      const f = frame(g, w, h, th, {
        x: { domain: extentOf(xs, 0.04), label: unit ? `${xName} (${unit})` : use[0].title },
        y: { domain: extentOf(Array.from(rows, (r) => d.data[r])), label: label(d), reverse: true },
        legend: use.length > 4 ? legend : undefined,
        xTop: true,
        ...(casingW ? { right: casingW } : {}),
      });
      // the window between two curves (the mud window: pore pressure .. fracture gradient), named where widest
      if (lo && hi) {
        g.beginPath();
        rows.forEach((r, i) => (i ? g.lineTo(f.sx(lo.data[r]), f.sy(d.data[r])) : g.moveTo(f.sx(lo.data[r]), f.sy(d.data[r]))));
        for (let i = rows.length - 1; i >= 0; i--) g.lineTo(f.sx(hi.data[rows[i]]), f.sy(d.data[rows[i]]));
        g.closePath();
        g.fillStyle = withAlpha(th.ink3, th.mode === 'dark' ? 0.14 : 0.09);
        g.fill();
        let best = -1, bw = 0;
        rows.forEach((r, i) => {
          const wpx = f.sx(hi.data[r]) - f.sx(lo.data[r]);
          if (i > rows.length * 0.08 && i < rows.length * 0.92 && wpx > bw) (bw = wpx), (best = r);
        });
        if (best >= 0 && bw > 70) callout(g, th, `${lo && hi && ppfgKey(lo.name) === 'pp' && ppfgKey(hi.name) === 'fg' ? 'Mud window' : 'Window'}`, (f.sx(lo.data[best]) + f.sx(hi.data[best])) / 2, f.sy(d.data[best]), 'center');
      }
      const ends: { y: number; x: number; text: string }[] = [];
      for (const l of looks) {
        const px = rows.map((r) => f.sx(l.c.data[r])), py = rows.map((r) => f.sy(d.data[r]));
        polyline(g, px, py, l.color, l.width, l.dash);
        rows.forEach((r, k) => isNum(px[k]) && pts.push(px[k], py[k], r));
        let k = rows.length - 1;
        while (k > 0 && !isNum(px[k])) k--;
        ends.push({ x: px[k], y: py[k] - 9, text: l.c.title });
      }
      if (use.length <= 4) {
        const ys = spread(ends.map((e) => e.y), 12, f.top + 6, f.bottom - 6);
        g.font = FONT;
        g.textBaseline = 'middle';
        ends.forEach((e, i) => {
          g.textAlign = e.x > (f.left + f.right) / 2 ? 'right' : 'left';
          haloText(g, e.text, e.x + (g.textAlign === 'right' ? -4 : 4), ys[i], th.ink2, th.surface);
        });
      }
      // a half casing schematic right of the plot: each string from the top to its shoe, deeper strings inside
      if (shoes.length) {
        const axis = f.right + 8;
        g.font = FONT_TICK;
        g.textAlign = 'left';
        g.textBaseline = 'middle';
        shoes.forEach((z, i) => {
          const x = axis + (shoes.length - i) * 5, y = f.sy(z);
          if (!(y >= f.top && y <= f.bottom + 1)) return;
          polyline(g, [x, x], [f.top, y], th.ink2, 1.5);
          g.fillStyle = th.ink2;
          g.beginPath();
          g.moveTo(x, y);
          g.lineTo(x + 5, y);
          g.lineTo(x, y - 6);
          g.closePath();
          g.fill();
          polyline(g, [f.right, x], [y, y], th.ink3, 1, [1.5, 2.5]);
          haloText(g, fnum(z), axis + shoes.length * 5 + 8, y, th.ink2, th.surface);
        });
      }
    },
    hit(x, y) {
      const i = pts.nearest(x, y, 10);
      if (i < 0) return null;
      const r = pts.rows[i];
      return { x: pts.xs[i], y: pts.ys[i], title: `${fnum(d.data[r])} ${d.unit ?? ''}`, rows: [r], lines: use.map((c) => [c.title, fval(c, r)] as [string, string]) };
    },
    pick: (sel) => pts.select(sel),
  };
}

const LOGY = { key: 'logy', label: 'Log y', type: 'bool' as const, default: false };

export const PRODUCTION: PlotDef[] = [
  {
    id: 'decline', name: 'Decline curve (Arps)', group: 'production', glyph: 'decline', blurb: 'Rate history, Arps fit from the peak, forecast and EUR',
    roles: [{ key: 'time', label: 'Time', kind: 'numdate', required: true }, { key: 'rate', label: 'Rate', kind: 'num', required: true }, { key: 'well', label: 'Well', kind: 'cat' }],
    options: [
      { key: 'scope', label: 'Scope', type: 'select', default: 'well', options: [['well', 'One well (marked or first)'], ['all', 'Sum of all rows']] },
      { key: 'well', label: 'Well', type: 'text', default: '' }, { key: 'forecast', label: 'Forecast (years)', type: 'number', default: 10, min: 0, max: 50, step: 1 },
      { key: 'limit', label: 'Economic limit rate', type: 'number', default: 0, min: 0, step: 1 }, { key: 'logy', label: 'Log rate', type: 'bool', default: true },
    ],
    interaction: 'xy', sample: { dataset: 'production', bind: { time: 'date', rate: 'oil_rate', well: 'well' }, opts: { well: 'A-03', limit: 10 } }, build: buildDecline,
  },
  {
    id: 'ratecum', name: 'Rate vs cumulative', group: 'production', glyph: 'decline', blurb: 'Rate against cumulative with straight-line EUR',
    roles: [{ key: 'cum', label: 'Cumulative', kind: 'num', required: true }, { key: 'rate', label: 'Rate', kind: 'num', required: true }, { key: 'series', label: 'Per', kind: 'cat' }],
    options: [{ key: 'limit', label: 'Rate limit', type: 'number', default: 0, min: 0, step: 1 }],
    interaction: 'xy', sample: { dataset: 'production', bind: { cum: 'oil_cum', rate: 'oil_rate', series: 'well' } }, build: buildRateCum,
  },
  {
    id: 'wctcum', name: 'Water cut vs cumulative', group: 'production', glyph: 'line', blurb: 'Water cut development per well against cumulative oil',
    roles: [{ key: 'x', label: 'Cumulative', kind: 'num', required: true }, { key: 'y', label: 'Water cut', kind: 'num', required: true, multi: true }, { key: 'series', label: 'Per', kind: 'cat' }],
    options: [{ key: 'agg', label: 'Aggregate', type: 'select', default: 'mean', options: [['mean', 'Mean'], ['max', 'Max']] }, { key: 'markers', label: 'Markers', type: 'bool', default: false }],
    interaction: 'xy', sample: { dataset: 'production', bind: { x: 'oil_cum', y: ['wct'], series: 'well' } },
    // the economic water-cut limit (95 %), unless the tile sets its own reference lines
    build: (c) => {
      const y = c.cols('y')[0];
      const pct = !!y && (/%/.test(y.unit ?? '') || y.max > 1.5);
      const refs = c.theme.look?.refs ?? [{ y: pct ? 95 : 0.95, label: 'WCT limit 95 %' }];
      return buildLine({ ...c, theme: { ...c.theme, look: { ...c.theme.look, refs } } });
    },
  },
  {
    id: 'chan', name: 'Chan diagnostic', group: 'production', glyph: 'chan', blurb: 'WOR and its derivative, log-log: coning vs channelling',
    roles: [{ key: 'time', label: 'Time', kind: 'numdate', required: true }, { key: 'wor', label: 'WOR', kind: 'num', required: true }, { key: 'well', label: 'Well', kind: 'cat' }],
    options: [{ key: 'well', label: 'Well (empty: the wells with most water)', type: 'text', default: '' }, { key: 'top', label: 'Wells shown', type: 'number', default: 6, min: 1, max: 24, step: 1 }],
    interaction: 'xy', sample: { dataset: 'production', bind: { time: 'date', wor: 'wor', well: 'well' } }, build: buildChan,
  },
  {
    id: 'hall', name: 'Hall plot', group: 'production', glyph: 'hall', blurb: 'Injector performance: pressure integral vs cumulative injection',
    roles: [{ key: 'time', label: 'Time', kind: 'numdate', required: true }, { key: 'rate', label: 'Injection rate', kind: 'num', required: true }, { key: 'pressure', label: 'Bottom-hole pressure', kind: 'num', required: true }, { key: 'well', label: 'Well', kind: 'cat' }],
    options: [{ key: 'pres', label: 'Reservoir pressure', type: 'number', default: 250, min: 0, step: 5 }],
    interaction: 'xy', sample: { dataset: 'production', bind: { time: 'date', rate: 'inj_rate', pressure: 'bhp', well: 'well' } }, build: buildHall,
  },
  {
    id: 'pz', name: 'P/Z vs cumulative gas', group: 'production', glyph: 'pz', blurb: 'Gas material balance: straight line to GIIP',
    roles: [{ key: 'gp', label: 'Cumulative gas', kind: 'num', required: true }, { key: 'pz', label: 'P/Z', kind: 'num', required: true }],
    options: [{ key: 'abandon', label: 'Abandonment P/Z', type: 'number', default: 0, min: 0, step: 1 }],
    interaction: 'xy', sample: { dataset: 'gasfield', bind: { gp: 'gp', pz: 'p_over_z' }, opts: { abandon: 60 } }, build: buildPZ,
  },
  {
    id: 'pressuredepth', name: 'Pressure vs depth', group: 'production', glyph: 'pressure', blurb: 'Formation pressures, fluid gradients and contacts',
    roles: [
      { key: 'pressure', label: 'Pressure', kind: 'num', required: true }, { key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'fluid', label: 'Fluid', kind: 'cat' },
      { key: 'color', label: 'Colour', kind: 'any' }, { key: 'fitby', label: 'Fit gradients only on', kind: 'cat' },
    ],
    options: [
      { key: 'fitvalue', label: 'Fit value (blank: first)', type: 'text', default: '' },
      { key: 'hydro', label: 'Hydrostatic line (bar/m, psi/ft, kPa/m, MPa/m)', type: 'bool', default: true },
    ],
    interaction: 'xy', sample: { dataset: 'pressure', bind: { pressure: 'pressure', depth: 'tvdss', fluid: 'fluid', fitby: 'survey' } }, build: buildPressureDepth,
  },
  {
    id: 'relperm', name: 'Relative permeability', group: 'production', glyph: 'relperm', blurb: 'kr curves against saturation per rock type',
    roles: [{ key: 'sw', label: 'Saturation', kind: 'num', required: true }, { key: 'kr', label: 'kr curves', kind: 'num', required: true, multi: true }, { key: 'series', label: 'Per', kind: 'cat' }],
    options: [LOGY],
    interaction: 'xy', sample: { dataset: 'scal', bind: { sw: 'sw', kr: ['krw', 'kro'], series: 'rocktype' } }, build: buildRelperm,
  },
  {
    id: 'depthprofile', name: 'Depth profile', group: 'production', glyph: 'depth', blurb: 'Curves against depth; shaded window (mud weight) and casing shoes',
    roles: [{ key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'curves', label: 'Curves', kind: 'num', required: true, multi: true }, { key: 'low', label: 'Window low', kind: 'num' }, { key: 'high', label: 'Window high', kind: 'num' }],
    options: [{ key: 'shoes', label: 'Casing shoe depths (blank: where the mud weight steps; none: off)', type: 'text', default: '' }],
    interaction: 'xy',
    sample: { dataset: 'geomech', bind: { depth: 'tvdss', curves: ['hydrostatic', 'pore_pressure', 'mud_weight', 'frac_gradient', 'overburden'], low: 'pore_pressure', high: 'frac_gradient' } },
    build: buildDepthProfile,
  },
];
