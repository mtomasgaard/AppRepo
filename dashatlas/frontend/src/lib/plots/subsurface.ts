/**
 * Subsurface plots (plot round 2, tier 1): type well (P10/P50/P90 profile on months on
 * production), days vs depth (drilling benchmark), vertical proportion curve (facies with
 * depth), saturation-height (capillary pressure per rock type with a Brooks-Corey fit and log
 * Sw over it) and the gun-barrel section (wells along a line, the surface under them).
 */
import { isNum, linfit, qSorted, rowsBy } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import { cellAt, GRID_ROLES, gridOf } from './spatial';
import {
  callout, catColor, clip, colorer, dot, extentOf, fnum, focusCodes, FONT, FONT_B, frame, fval, haloText, label, markerFor, message, need, Points,
  placeLabels, polyline, spread, validRows, wellSymbol, wellSymbols, withAlpha, type LegendItem,
} from './kit';
import { codesOf } from './basic';
import type { Model, PlotCtx, PlotDef } from './types';

const dimIf = (ctx: PlotCtx, css: string) => (ctx.marked ? withAlpha(css, 0.35) : css);
const MONTH = 30.4375 * 864e5;

/** rows per category code, each sorted by `by` */
function groupsSorted(rows: Int32Array, key: Column, by: Column): Map<number, number[]> {
  const m = rowsBy(rows, key);
  for (const rs of m.values()) rs.sort((a, b) => by.data[a] - by.data[b]);
  return m;
}

/** the subject: the option's name, else the first marked group, else `fallback` */
function subjectOf(ctx: PlotCtx, key: Column, groups: Map<number, number[]>, opt: string, fallback: number): number {
  const want = (ctx.opt<string>(opt) ?? '').trim().toLowerCase();
  if (want) {
    const k = key.labels!.findIndex((l) => l.toLowerCase() === want);
    if (k >= 0 && groups.has(k)) return k;
  }
  if (ctx.marked) for (const [k, rs] of groups) if (rs.some((r) => ctx.marked![r])) return k;
  return fallback;
}

// =================================================================== typewell
function buildTypewell(ctx: PlotCtx): Model {
  const t = ctx.col('time'), q = ctx.col('rate'), well = ctx.col('well');
  if (!t || !q || !well || well.kind !== 'cat') return need('Bind time, rate and well');
  const th = ctx.theme;
  const minWells = Math.max(1, Math.round(ctx.opt<number>('minwells') ?? 5));
  const logy = !!ctx.opt<boolean>('logy');
  const showWells = ctx.opt<boolean>('wells') ?? true;
  const zeros = !!ctx.opt<boolean>('zeros');
  const unit = t.kind === 'date' ? MONTH : 1;
  const groups = groupsSorted(validRows(ctx.rows, t, q, well), well, t);
  // each well on its own clock: months since its first positive rate
  const wells: { k: number; m: number[]; v: number[]; rows: number[] }[] = [];
  const byMonth = new Map<number, number[]>();
  for (const [k, rs] of groups) {
    const first = rs.find((r) => q.data[r] > 0);
    if (first === undefined) continue;
    const t0 = t.data[first];
    const w = { k, m: [] as number[], v: [] as number[], rows: [] as number[] };
    for (const r of rs) {
      const m = Math.round((t.data[r] - t0) / unit);
      if (m < 0) continue;
      w.m.push(m);
      w.v.push(q.data[r]);
      w.rows.push(r);
      if (!zeros && !(q.data[r] > 0)) continue; // shut-in months do not make a typical rate
      let a = byMonth.get(m);
      if (!a) byMonth.set(m, (a = []));
      a.push(q.data[r]);
    }
    wells.push(w);
  }
  const months = [...byMonth.keys()].filter((m) => byMonth.get(m)!.length >= minWells).sort((a, b) => a - b);
  const pct = months.map((m) => {
    const s = byMonth.get(m)!.slice().sort((a, b) => a - b);
    return { m, n: s.length, p90: qSorted(s, 0.1), p50: qSorted(s, 0.5), p10: qSorted(s, 0.9), mean: s.reduce((a, b) => a + b, 0) / s.length };
  });
  const pts = new Points(200_000);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!pct.length) return message(g, w, h, th, `No month with ${minWells}+ wells`);
      const all = showWells ? wells.flatMap((wl) => wl.v) : pct.flatMap((p) => [p.p10, p.p90]);
      const pos = all.filter((v) => v > 0);
      const yd: [number, number] = logy ? [Math.min(...pos), Math.max(...pos) * 1.1] : [0, Math.max(...all) * 1.05];
      const xd: [number, number] = [0, months[months.length - 1]];
      const f = frame(g, w, h, th, {
        x: { domain: xd, label: unit === MONTH ? 'Months on production' : `${t.title} since first rate` },
        y: { domain: yd, type: logy ? 'log' : 'linear', label: label(q) },
        legend: [
          ...(showWells ? [{ label: 'Wells', color: withAlpha(th.ink3, 0.6), kind: 'line' as const }] : []),
          { label: 'P10–P90', color: withAlpha(th.cat[0], 0.28), kind: 'box' }, { label: 'P50', color: th.cat[0], kind: 'line' },
          { label: 'Mean', color: th.ink, kind: 'dash' },
        ],
        right: 38,
      });
      g.save();
      g.beginPath();
      g.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
      g.clip();
      const sy = (v: number) => (logy && !(v > 0) ? Number.NaN : f.sy(v));
      if (showWells)
        for (const wl of wells) {
          const m = ctx.marked && wl.rows.some((r) => ctx.marked![r]);
          const xs = wl.m.map((x) => f.sx(x)), ys = wl.v.map(sy);
          polyline(g, xs, ys, m ? th.mark : withAlpha(th.ink3, wells.length > 30 ? 0.28 : 0.45), m ? 1.75 : 1);
          xs.forEach((x, i) => isNum(ys[i]) && pts.push(x, ys[i], wl.rows[i]));
        }
      // the band, then the percentile lines
      const xs = pct.map((p) => f.sx(p.m));
      g.beginPath();
      pct.forEach((p, i) => (i ? g.lineTo(xs[i], sy(p.p10)) : g.moveTo(xs[i], sy(p.p10))));
      for (let i = pct.length - 1; i >= 0; i--) g.lineTo(xs[i], sy(pct[i].p90));
      g.closePath();
      g.fillStyle = withAlpha(th.cat[0], 0.2);
      g.fill();
      polyline(g, xs, pct.map((p) => sy(p.p10)), withAlpha(th.cat[0], 0.75), 1.25);
      polyline(g, xs, pct.map((p) => sy(p.p90)), withAlpha(th.cat[0], 0.75), 1.25);
      polyline(g, xs, pct.map((p) => sy(p.mean)), th.ink, 1.25, [4, 3]);
      polyline(g, xs, pct.map((p) => sy(p.p50)), th.cat[0], 2.25);
      g.restore();
      // end labels, spread apart
      const last = pct[pct.length - 1];
      const ends = [['P10', last.p10], ['P50', last.p50], ['P90', last.p90]] as [string, number][];
      const ys = spread(ends.map(([, v]) => sy(v)), 12, f.top, f.bottom);
      g.font = FONT_B;
      g.textAlign = 'left';
      g.textBaseline = 'middle';
      ends.forEach(([n], i) => {
        g.fillStyle = n === 'P50' ? th.cat[0] : th.ink2;
        g.fillText(n, f.right + 6, ys[i]);
      });
      g.font = FONT;
      g.fillStyle = th.ink3;
      g.textAlign = 'right';
      g.textBaseline = 'top';
      g.fillText(`${wells.length} wells · to ${last.n} at month ${last.m}`, f.right, f.top + 2);
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 6);
      if (i >= 0) {
        const r = pts.rows[i];
        return { x: pts.xs[i], y: pts.ys[i], title: well.labels![well.data[r]], lines: [[q.title, fnum(q.data[r])]], rows: [r] };
      }
      return null;
    },
    pick: (sel) => pts.select(sel),
  };
}

// ================================================================== daysdepth
function buildDaysDepth(ctx: PlotCtx): Model {
  const day = ctx.col('day'), md = ctx.col('depth'), well = ctx.col('well'), ph = ctx.col('phase');
  if (!day || !md || !well || well.kind !== 'cat') return need('Bind day, depth and well');
  const th = ctx.theme;
  const groups = groupsSorted(validRows(ctx.rows, day, md, well), well, day);
  const keys = [...groups.keys()];
  const subj = subjectOf(ctx, well, groups, 'subject', keys[keys.length - 1]);
  const phase = ph?.kind === 'cat' ? colorer(ctx, ph) : null;
  const pts = new Points(100_000);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!keys.length) return message(g, w, h, th, 'No rows');
      const [d0, d1] = extentOf([...groups.values()].flat().map((r) => day.data[r]));
      const [z0, z1] = extentOf([...groups.values()].flat().map((r) => md.data[r]));
      const sub = well.labels![subj];
      const f = frame(g, w, h, th, {
        x: { domain: [Math.min(0, d0), d1 * 1.02], label: label(day) },
        y: { domain: [Math.min(0, z0), z1 * 1.02], reverse: true, label: label(md) },
        legend: [{ label: 'Offsets', color: th.ink3, kind: 'line' }, ...(phase ? phase.legend : [{ label: sub, color: th.cat[0], kind: 'line' as const }])],
        right: 48,
      });
      const ends: { x: number; y: number; text: string }[] = [];
      for (const [k, rs] of groups) {
        if (k === subj) continue;
        const xs = rs.map((r) => f.sx(day.data[r])), ys = rs.map((r) => f.sy(md.data[r]));
        const m = ctx.marked && rs.some((r) => ctx.marked![r]);
        polyline(g, xs, ys, m ? th.mark : withAlpha(th.ink3, 0.7), 1.25);
        xs.forEach((x, i) => pts.push(x, ys[i], rs[i]));
        ends.push({ x: xs[xs.length - 1], y: ys[ys.length - 1], text: well.labels![k] });
      }
      // the subject well's flat time (under 10 m a day: casing, testing, waiting), shaded behind everything
      const rs = groups.get(subj) ?? [];
      let flat = 0;
      g.fillStyle = withAlpha(th.ink3, th.mode === 'dark' ? 0.14 : 0.09);
      for (let i = 1; i < rs.length; i++) {
        const a = rs[i - 1], b = rs[i], dd = day.data[b] - day.data[a];
        if (!(dd > 0) || (md.data[b] - md.data[a]) / dd >= 10) continue;
        flat += dd;
        const x0 = f.sx(day.data[a]), x1 = f.sx(day.data[b]);
        g.fillRect(x0, f.top, Math.max(1, x1 - x0), f.bottom - f.top);
      }
      // the subject well on top, by phase
      for (let i = 1; i < rs.length; i++) {
        const a = rs[i - 1], b = rs[i];
        g.strokeStyle = dimIf(ctx, phase ? phase.of(b) : th.cat[0]);
        g.lineWidth = 2.5;
        g.lineCap = 'round';
        g.beginPath();
        g.moveTo(f.sx(day.data[a]), f.sy(md.data[a]));
        g.lineTo(f.sx(day.data[b]), f.sy(md.data[b]));
        g.stroke();
      }
      for (const r of rs) pts.push(f.sx(day.data[r]), f.sy(md.data[r]), r);
      // a casing shoe at the end of each section but the last, named left of it (the space under the curve)
      if (ph?.kind === 'cat')
        for (let i = 1; i < rs.length; i++) {
          const a = rs[i - 1], b = rs[i];
          if (ph.data[a] === ph.data[b]) continue;
          const x = f.sx(day.data[a]), y = f.sy(md.data[a]);
          g.fillStyle = th.ink;
          g.beginPath();
          g.moveTo(x, y);
          g.lineTo(x - 6, y);
          g.lineTo(x, y - 7);
          g.closePath();
          g.fill();
          callout(g, th, `${ph.labels![ph.data[a]]} · ${fnum(md.data[a])}`, x - 9, y - 3, 'right');
        }
      if (rs.length) {
        const r = rs[rs.length - 1];
        dot(g, f.sx(day.data[r]), f.sy(md.data[r]), 3.5, th.ink, th.surface);
        ends.push({ x: f.sx(day.data[r]), y: f.sy(md.data[r]), text: `${sub} · ${fnum(day.data[r])} d` });
        // the reading, lower left (under every curve): days to depth, flat time, and the offsets' median to that depth
        const target = md.data[r], days = day.data[r];
        const reach: number[] = [];
        for (const [k, ors] of groups) {
          if (k === subj) continue;
          for (let i = 1; i < ors.length; i++) {
            const a = ors[i - 1], b = ors[i];
            if (md.data[b] < target) continue;
            const t = (target - md.data[a]) / (md.data[b] - md.data[a] || 1);
            reach.push(day.data[a] + Math.max(0, Math.min(1, t)) * (day.data[b] - day.data[a]));
            break;
          }
        }
        reach.sort((a, b) => a - b);
        const p50 = reach.length ? reach[Math.floor((reach.length - 1) / 2)] : Number.NaN;
        const lines = [
          `Flat time ${fnum(flat)} d · ${days > 0 ? Math.round((flat / days) * 100) : 0} %`,
          ...(isNum(p50) ? [`Offsets P50 ${fnum(Math.round(p50))} d to this depth · ${Math.abs(p50 - days) < 10 ? Math.abs(p50 - days).toFixed(1) : Math.round(Math.abs(p50 - days))} d ${days <= p50 ? 'ahead' : 'behind'}`] : []),
        ];
        let yy = f.bottom - 8 - lines.length * 14;
        g.font = FONT_B;
        g.textAlign = 'left';
        g.textBaseline = 'alphabetic';
        haloText(g, `${sub} · ${fnum(days)} d to ${fnum(target)}${md.unit ? ` ${md.unit}` : ''}`, f.left + 8, yy, th.ink, th.surface);
        for (const l of lines) callout(g, th, l, f.left + 8, (yy += 14), 'left', 'alphabetic');
      }
      g.font = FONT;
      g.textBaseline = 'middle';
      g.textAlign = 'left';
      const ys = spread(ends.map((e) => e.y), 12, f.top, f.bottom + 8);
      ends.forEach((e, i) => {
        g.fillStyle = e.text.startsWith(sub) ? th.ink : th.ink2;
        g.font = e.text.startsWith(sub) ? FONT_B : FONT;
        g.fillText(clip(g, e.text, w - e.x - 8), Math.min(e.x + 6, w - 40), ys[i]);
      });
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      return {
        x: pts.xs[i], y: pts.ys[i], title: well.labels![well.data[r]],
        lines: [[day.title, fnum(day.data[r])], [md.title, fnum(md.data[r])], ...(ph?.kind === 'cat' ? [[ph.title, ph.labels![ph.data[r]] ?? '']] as [string, string][] : [])], rows: [r],
      };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ======================================================================== vpc
function buildVpc(ctx: PlotCtx): Model {
  const d = ctx.col('depth'), fac = ctx.col('facies');
  if (!d || !fac || fac.kind !== 'cat') return need('Bind depth and facies');
  const zone = ctx.col('zone'), well = ctx.col('well');
  const th = ctx.theme;
  const nb = Math.max(4, Math.min(120, Math.round(ctx.opt<number>('bins') ?? 24)));
  const rel = !!ctx.opt<boolean>('relative') && zone?.kind === 'cat';
  const rows = validRows(ctx.rows, d, fac);
  // position of each row: depth, or 0..1 down its zone (per well when a well is bound)
  const pos = new Float64Array(rows.length).fill(Number.NaN);
  if (rel) {
    const span = new Map<string, [number, number]>();
    const keyOf = (r: number) => `${well ? well.data[r] : 0}|${zone!.data[r]}`;
    for (const r of rows) {
      const k = keyOf(r), v = d.data[r];
      const s = span.get(k);
      if (!s) span.set(k, [v, v]);
      else (s[0] = Math.min(s[0], v)), (s[1] = Math.max(s[1], v));
    }
    rows.forEach((r, i) => {
      const s = span.get(keyOf(r))!;
      pos[i] = s[1] > s[0] ? (d.data[r] - s[0]) / (s[1] - s[0]) : 0.5;
    });
  } else rows.forEach((r, i) => (pos[i] = d.data[r]));
  const [lo, hi] = rel ? [0, 1] : extentOf(pos);
  const codes = codesOf(fac, rows);
  const counts = Array.from({ length: nb }, () => new Float64Array(fac.labels!.length));
  const binRows: number[][] = Array.from({ length: nb }, () => []);
  rows.forEach((r, i) => {
    const b = Math.min(nb - 1, Math.max(0, Math.floor(((pos[i] - lo) / (hi - lo || 1)) * nb)));
    counts[b][fac.data[r]]++;
    binRows[b].push(r);
  });
  const col = colorer(ctx, fac);
  let geo: { top: number; bh: number; left: number; right: number } | null = null;
  const colorOf = new Map(codes.map((k) => {
    const r = rows.find((rr) => fac.data[rr] === k)!;
    return [k, col.of(r)];
  }));
  return {
    draw(g, w, h) {
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const f = frame(g, w, h, th, {
        x: { domain: [0, 100], at: [0, 25, 50, 75, 100], fmt: (t) => `${t}%`, label: 'Proportion' },
        y: rel ? { domain: [0, 1], reverse: true, at: [0, 0.25, 0.5, 0.75, 1], fmt: (t) => (t === 0 ? 'Top' : t === 1 ? 'Base' : `${t * 100}%`), label: `Position in ${zone!.title}` }
          : { domain: [lo, hi], reverse: true, label: label(d) },
        legend: col.legend, grid: 'none',
      });
      const bh = (f.bottom - f.top) / nb;
      geo = { top: f.top, bh, left: f.left, right: f.right };
      for (let b = 0; b < nb; b++) {
        const tot = counts[b].reduce((a, c) => a + c, 0);
        if (!tot) continue;
        let x = 0;
        const y0 = f.top + b * bh;
        for (const k of codes) {
          const c = counts[b][k];
          if (!c) continue;
          const x0 = f.sx(x), x1 = f.sx(x + (c / tot) * 100);
          g.fillStyle = dimIf(ctx, colorOf.get(k)!);
          g.fillRect(x0, y0, Math.max(0.5, x1 - x0 - (x1 < f.right - 1 ? 1 : 0)), Math.max(0.5, bh - (bh > 4 ? 1 : 0)));
          x += (c / tot) * 100;
        }
        if (ctx.marked) {
          const m = binRows[b].filter((r) => ctx.marked![r]).length;
          if (m) {
            g.strokeStyle = th.mark;
            g.lineWidth = 1.5;
            g.strokeRect(f.left + 0.75, y0 + 0.75, f.right - f.left - 1.5, bh - 1.5);
          }
        }
      }
    },
    hit(px, py) {
      if (!geo || px < geo.left || px > geo.right) return null;
      const b = Math.floor((py - geo.top) / geo.bh);
      if (b < 0 || b >= nb) return null;
      const tot = counts[b].reduce((a, c) => a + c, 0);
      if (!tot) return null;
      const at = (t: number) => (rel ? `${(t * 100).toFixed(0)}%` : fnum(t));
      const a0 = lo + ((hi - lo) * b) / nb, a1 = lo + ((hi - lo) * (b + 1)) / nb;
      return {
        x: px, y: geo.top + b * geo.bh, title: `${at(a0)} – ${at(a1)}`,
        lines: codes.filter((k) => counts[b][k]).map((k) => [fac.labels![k], `${((counts[b][k] / tot) * 100).toFixed(0)}%`] as [string, string]),
        rows: binRows[b],
      };
    },
  };
}

// ======================================================================== shf
function buildShf(ctx: PlotCtx): Model {
  const sw = ctx.col('sw'), pc = ctx.col('pc'), rt = ctx.col('rocktype');
  if (!sw || !pc) return need('Bind Sw and Pc');
  const th = ctx.theme;
  const fit = ctx.opt<boolean>('fit') ?? true;
  const asHeight = !!ctx.opt<boolean>('height');
  const drho = Math.max(1, ctx.opt<number>('drho') ?? 250);
  const fwl = ctx.opt<number>('fwl') ?? 0;
  const toH = (p: number) => (asHeight ? (p * 1e5) / (drho * 9.81) : p); // bar -> m above free water
  const rows = validRows(ctx.rows, sw, pc);
  const col = colorer(ctx, rt);
  const groups = rt?.kind === 'cat' ? [...rowsBy(rows, rt)] : [[-1, Array.from(rows)] as [number, number[]]];
  // Brooks-Corey per rock type: Pc = Pd * Swn^(-1/lambda), Swn = (Sw - Swirr) / (1 - Swirr)
  const fits = fit ? groups.map(([k, rs]) => {
    const s = rs.map((r) => sw.data[r]), p = rs.map((r) => pc.data[r]);
    const swirr = Math.max(0, Math.min(...s) - 0.02);
    const lx: number[] = [], ly: number[] = [];
    s.forEach((v, i) => {
      const n = (v - swirr) / (1 - swirr);
      if (n > 0 && n < 1 && p[i] > 0) lx.push(Math.log(n)), ly.push(Math.log(p[i]));
    });
    const lf = linfit(lx, ly);
    return { k, swirr, pd: Math.exp(lf.a), lam: -1 / lf.b, r2: lf.r2, color: k >= 0 ? col.of(rs[0]) : th.cat[0], name: k >= 0 ? rt!.labels![k] : 'All' };
  }).filter((f) => isNum(f.pd) && isNum(f.lam) && f.lam > 0) : [];
  // log Sw against height above the free-water level (second dataset)
  const s2 = ctx.second;
  const lsw = s2?.col('sw'), ldep = s2?.col('depth');
  const logPts: [number, number, number][] = [];
  if (s2 && lsw && ldep && fwl > 0)
    for (const r of validRows(s2.rows, lsw, ldep)) {
      const hgt = fwl - ldep.data[r];
      if (hgt >= 0) logPts.push([lsw.data[r], asHeight ? hgt : (hgt * drho * 9.81) / 1e5, r]);
    }
  const pts = new Points(rows.length + logPts.length);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No rows');
      const ymax = Math.max(...Array.from(rows, (r) => toH(pc.data[r])), ...logPts.map((p) => p[1])) * 1.05;
      const legend: LegendItem[] = [...(rt?.kind === 'cat' ? col.legend : [])];
      if (fits.length) legend.push({ label: 'Brooks-Corey fit', color: th.ink2, kind: 'line' });
      if (logPts.length) legend.push({ label: 'Log Sw', color: th.ink3, kind: 'dot' });
      const f = frame(g, w, h, th, {
        x: { domain: [0, 1], label: label(sw) },
        y: { domain: [0, ymax], label: asHeight ? `Height above FWL (m), Δρ ${drho} kg/m3` : label(pc) },
        legend,
      });
      const mk = markerFor(logPts.length, 2.5);
      for (const [x, y, r] of logPts) {
        const px = f.sx(x), py = f.sy(y);
        dot(g, px, py, mk.r, withAlpha(th.ink3, 0.35));
        pts.push(px, py, -1 - r);
      }
      for (const ft of fits) {
        const xs: number[] = [], ys: number[] = [];
        for (let i = 1; i <= 80; i++) {
          const s = ft.swirr + ((1 - ft.swirr) * i) / 80;
          const p = ft.pd * ((s - ft.swirr) / (1 - ft.swirr)) ** (-1 / ft.lam);
          const yv = toH(p);
          if (yv > ymax * 1.2) continue;
          xs.push(f.sx(s));
          ys.push(f.sy(Math.min(yv, ymax * 1.2)));
        }
        g.save();
        g.beginPath();
        g.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
        g.clip();
        polyline(g, xs, ys, dimIf(ctx, ft.color), 1.75);
        g.restore();
      }
      for (const r of rows) {
        const px = f.sx(sw.data[r]), py = f.sy(toH(pc.data[r]));
        const m = ctx.marked?.[r];
        dot(g, px, py, m ? 4 : 3.25, m ? th.mark : dimIf(ctx, col.of(r)), th.surface);
        pts.push(px, py, r);
      }
      if (fits.length) {
        g.font = FONT;
        g.textAlign = 'right';
        g.textBaseline = 'top';
        fits.forEach((ft, i) => {
          g.fillStyle = th.ink2;
          haloText(g, `${ft.name}: Pd ${fnum(toH(ft.pd))}, λ ${ft.lam.toFixed(2)}, Swirr ${ft.swirr.toFixed(2)}`, f.right - 4, f.top + 4 + i * 14, th.ink2, th.surface);
        });
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      if (r < 0) {
        const lr = -1 - r;
        return { x: pts.xs[i], y: pts.ys[i], title: 'Log Sw', lines: [['Sw', fnum(lsw!.data[lr])], [ldep!.title, fnum(ldep!.data[lr])]] };
      }
      return {
        x: pts.xs[i], y: pts.ys[i], title: rt?.kind === 'cat' ? rt.labels![rt.data[r]] : 'Sample', color: col.of(r),
        lines: [[sw.title, fnum(sw.data[r])], [pc.title, fnum(pc.data[r])], ...(asHeight ? [['Height', `${fnum(toH(pc.data[r]))} m`]] as [string, string][] : [])], rows: [r],
      };
    },
    pick: (sel) => pts.select(sel).filter((r) => r >= 0),
  };
}

// ==================================================================== section
function buildSection(ctx: PlotCtx): Model {
  const x = ctx.col('x'), y = ctx.col('y'), z = ctx.col('depth');
  if (!x || !y || !z) return need('Bind x, y and depth');
  const th = ctx.theme;
  const lab = ctx.col('label'), cc = ctx.col('color');
  const rows = validRows(ctx.rows, x, y, z);
  const col0 = colorer(ctx, cc);
  // highlight on the colour column, else on the label column (wells by name)
  const lf = !col0.focus && lab ? focusCodes(th, lab) : null;
  const isFocus = col0.focus ?? (lf ? (r: number) => lf.has(lab!.data[r]) : null);
  const col = lf ? { ...col0, of: (r: number) => (lf.has(lab!.data[r]) ? col0.of(r) : th.other) } : col0;
  // well symbols on top of the sticks
  const sym = wellSymbols(th, ctx.col('symbol'), cc || lf ? (r) => col.of(r) : null, rows);
  if (!rows.length) return need('No rows');
  // the line: through the wells' centre, along the azimuth given or their long axis
  let cx = 0, cy = 0;
  for (const r of rows) (cx += x.data[r]), (cy += y.data[r]);
  cx /= rows.length;
  cy /= rows.length;
  let sxx = 0, syy = 0, sxy = 0;
  for (const r of rows) {
    const dx = x.data[r] - cx, dy = y.data[r] - cy;
    sxx += dx * dx;
    syy += dy * dy;
    sxy += dx * dy;
  }
  const azOpt = ctx.opt<number>('azimuth');
  // azimuth from north, clockwise (map convention); the long axis otherwise
  const theta = isNum(azOpt) && azOpt >= 0 ? ((90 - azOpt) * Math.PI) / 180 : 0.5 * Math.atan2(2 * sxy, sxx - syy);
  const ux = Math.cos(theta), uy = Math.sin(theta);
  const az = ((90 - (theta * 180) / Math.PI) % 180 + 180) % 180;
  const along = (r: number) => (x.data[r] - cx) * ux + (y.data[r] - cy) * uy;
  const off = (r: number) => Math.abs(-(x.data[r] - cx) * uy + (y.data[r] - cy) * ux);
  const maxOff = ctx.opt<number>('corridor') || Infinity;
  const inRows = Array.from(rows).filter((r) => off(r) <= maxOff);
  const [d0, d1] = extentOf(inRows.map(along), 0.08);
  // the surface under the line, sampled from the grid
  const s2 = ctx.second;
  const gx = s2?.col('x'), gy = s2?.col('y'), gv = s2?.col('value');
  const grid = s2 && gx && gy && gv ? gridOf(s2.rows, gx, gy, gv) : null;
  const prof: [number, number][] = [];
  if (grid)
    for (let i = 0; i <= 160; i++) {
      const s = d0 + ((d1 - d0) * i) / 160;
      prof.push([s, cellAt(grid, cx + s * ux, cy + s * uy)]);
    }
  const pts = new Points(inRows.length);
  return {
    draw(g, w, h) {
      pts.reset();
      if (!inRows.length) return message(g, w, h, th, 'No wells in the corridor');
      const zs = [...inRows.map((r) => z.data[r]), ...prof.map((p) => p[1]).filter(isNum)];
      const [z0, z1] = extentOf(zs, 0.12);
      const f = frame(g, w, h, th, {
        x: { domain: [d0 - d0, d1 - d0], label: `Distance along ${az.toFixed(0)}° (m)` },
        y: { domain: [z0, z1], reverse: true, label: label(z) },
        legend: [...col.legend, ...(sym?.legend ?? []), ...(prof.length ? [{ label: gv!.title, color: th.ink2, kind: 'line' as const }] : [])],
      });
      // the symbols sit in a row along the top of the plot (the depth axis is padded clear of the wells)
      const head = f.top + 7;
      const X = (s: number) => f.sx(s - d0);
      if (prof.length) {
        // rock below the surface, a light wash
        g.beginPath();
        let pen = false;
        for (const [s, v] of prof) {
          if (!isNum(v)) continue;
          if (pen) g.lineTo(X(s), f.sy(v));
          else g.moveTo(X(s), f.sy(v)), (pen = true);
        }
        g.lineTo(f.right, f.bottom);
        g.lineTo(f.left, f.bottom);
        g.closePath();
        g.fillStyle = withAlpha(th.ink, 0.05);
        g.fill();
        polyline(g, prof.map((p) => X(p[0])), prof.map((p) => (isNum(p[1]) ? f.sy(p[1]) : Number.NaN)), th.ink2, 1.5);
      }
      // stems from the top of the plot to each well's point: the "barrel" read
      let sorted = inRows.slice().sort((a, b) => along(a) - along(b));
      if (isFocus) sorted = [...sorted.filter((r) => !isFocus(r)), ...sorted.filter((r) => isFocus(r))]; // context under focus
      for (const r of sorted) {
        const px = X(along(r)), py = f.sy(z.data[r]);
        g.strokeStyle = withAlpha(th.ink3, 0.5);
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(Math.round(px) + 0.5, sym ? head : f.top);
        g.lineTo(Math.round(px) + 0.5, py);
        g.stroke();
      }
      const items: { x: number; y: number; text: string; r?: number }[] = [];
      for (const r of sorted) {
        const px = X(along(r)), py = f.sy(z.data[r]);
        const m = ctx.marked?.[r];
        const c = cc || lf ? col.of(r) : sym ? sym.color(r) : catColor(th, 0);
        if (sym) wellSymbol(g, px, head, 4, sym.kind(r), m ? th.mark : dimIf(ctx, c), th);
        dot(g, px, py, m ? 5 : 4.5, m ? th.mark : dimIf(ctx, c), th.surface, 1.5);
        pts.push(px, py, r);
        if (lab?.kind === 'cat' && (!isFocus || isFocus(r))) items.push({ x: px, y: py, text: lab.labels![lab.data[r]] ?? '', r: 5 });
      }
      placeLabels(g, items, th, f);
      if (isFinite(maxOff)) {
        g.font = FONT;
        g.fillStyle = th.ink3;
        g.textAlign = 'right';
        g.textBaseline = 'bottom';
        g.fillText(`wells within ${fnum(maxOff)} m of the line`, f.right, f.bottom - 4);
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 9);
      if (i < 0) return null;
      const r = pts.rows[i];
      return {
        x: pts.xs[i], y: pts.ys[i], title: lab?.kind === 'cat' ? lab.labels![lab.data[r]] : 'Well', color: col.of(r),
        lines: [[z.title, fnum(z.data[r])], ...(ctx.col('symbol') ? [[ctx.col('symbol')!.title, fval(ctx.col('symbol'), r)] as [string, string]] : []), ['Along line', `${fnum(along(r) - d0)} m`], ['Off line', `${fnum(off(r))} m`]], rows: [r],
      };
    },
    pick: (sel) => pts.select(sel),
  };
}

const TOP_LOGS = { label: 'Log Sw (optional)', roles: [{ key: 'sw', label: 'Sw', kind: 'num' as const, required: true }, { key: 'depth', label: 'Depth (TVD)', kind: 'num' as const, required: true }] };

export const SUBSURFACE: PlotDef[] = [
  {
    id: 'typewell', name: 'Type curve (P10/P50/P90)', group: 'production', glyph: 'typewell', blurb: 'The typical producer: rate percentiles on months on production',
    roles: [{ key: 'time', label: 'Time', kind: 'numdate', required: true }, { key: 'rate', label: 'Rate', kind: 'num', required: true }, { key: 'well', label: 'Well', kind: 'cat', required: true }],
    options: [
      { key: 'minwells', label: 'Fewest wells a month', type: 'number', default: 5, min: 1, max: 50, step: 1 },
      { key: 'wells', label: 'Show the wells', type: 'bool', default: true }, { key: 'logy', label: 'Log rate', type: 'bool', default: false },
      { key: 'zeros', label: 'Count shut-in months', type: 'bool', default: false },
    ],
    interaction: 'xy', sample: { dataset: 'production', bind: { time: 'date', rate: 'oil_rate', well: 'well' } }, build: buildTypewell,
  },
  {
    id: 'daysdepth', name: 'Days vs depth', group: 'production', glyph: 'daysdepth', blurb: 'Drilling progress of one well against its offsets',
    roles: [
      { key: 'day', label: 'Days', kind: 'num', required: true }, { key: 'depth', label: 'Depth', kind: 'num', required: true },
      { key: 'well', label: 'Well', kind: 'cat', required: true }, { key: 'phase', label: 'Phase / section', kind: 'cat' },
    ],
    options: [{ key: 'subject', label: 'Subject well (else marked or last)', type: 'text', default: '' }],
    interaction: 'xy', sample: { dataset: 'drilling', bind: { day: 'day', depth: 'md', well: 'well', phase: 'phase' }, opts: { subject: 'B-14' } }, build: buildDaysDepth,
  },
  {
    id: 'vpc', name: 'Vertical proportion curve', group: 'petro', glyph: 'vpc', blurb: 'Facies proportions with depth or position in the zone',
    roles: [
      { key: 'depth', label: 'Depth', kind: 'num', required: true }, { key: 'facies', label: 'Facies', kind: 'cat', required: true },
      { key: 'zone', label: 'Zone', kind: 'cat' }, { key: 'well', label: 'Well', kind: 'cat' },
    ],
    options: [
      { key: 'bins', label: 'Depth bins', type: 'number', default: 24, min: 4, max: 120, step: 1 },
      { key: 'relative', label: 'Position in zone (needs zone)', type: 'bool', default: false },
    ],
    interaction: 'none', sample: { dataset: 'logs', bind: { depth: 'tvdss', facies: 'facies', zone: 'zone', well: 'well' } }, build: buildVpc,
  },
  {
    id: 'shf', name: 'Saturation-height (Pc)', group: 'petro', glyph: 'shf', blurb: 'Capillary pressure or height against Sw per rock type, fitted',
    roles: [{ key: 'sw', label: 'Sw', kind: 'num', required: true }, { key: 'pc', label: 'Pc', kind: 'num', required: true }, { key: 'rocktype', label: 'Rock type', kind: 'cat' }],
    second: TOP_LOGS,
    options: [
      { key: 'fit', label: 'Brooks-Corey fit', type: 'bool', default: true }, { key: 'height', label: 'As height above FWL', type: 'bool', default: false },
      { key: 'drho', label: 'Density difference (kg/m3)', type: 'number', default: 250, min: 1, max: 1200, step: 10 },
      { key: 'fwl', label: 'Free-water level, TVD (logs)', type: 'number', default: 0, min: 0, step: 1 },
    ],
    interaction: 'xy', sample: { dataset: 'scal', bind: { sw: 'sw', pc: 'pc', rocktype: 'rocktype' }, opts: { height: true, fwl: 2640 }, dataset2: 'logs', bind2: { sw: 'SW', depth: 'tvdss' } }, build: buildShf,
  },
  {
    id: 'section', name: 'Section (gun barrel)', group: 'spatial', glyph: 'section', blurb: 'Wells along a line at their depth, the surface beneath',
    roles: [
      { key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'depth', label: 'Depth', kind: 'num', required: true },
      { key: 'label', label: 'Label', kind: 'cat' }, { key: 'color', label: 'Colour', kind: 'any' }, { key: 'symbol', label: 'Well type (symbol)', kind: 'cat' },
    ],
    second: GRID_ROLES,
    options: [
      { key: 'azimuth', label: 'Line azimuth (−1: auto)', type: 'number', default: -1, min: -1, max: 180, step: 1 },
      { key: 'corridor', label: 'Corridor half-width (m, 0: all)', type: 'number', default: 0, min: 0, step: 50 },
    ],
    interaction: 'xy', sample: { dataset: 'wells', bind: { x: 'x', y: 'y', depth: 'top_res', label: 'well', symbol: 'type' }, dataset2: 'surfaces', bind2: { x: 'x', y: 'y', value: 'top_res' } }, build: buildSection,
  },
];
