/**
 * Spatial and structural: map (wells, paths, gridded surface, contours), filled contour map,
 * 3D scene (trajectories over a surface mesh), 3D scatter, rose diagram, stereonet and
 * variogram. 3D is projected on the CPU into a 2D canvas: no view depends on a GPU.
 */
import { midTitle } from '$lib/data/names';
import { contours } from 'd3-contour';
import { colormap } from '$lib/charts/colors';
import { isNum } from '$lib/data/stats';
import type { Column } from '$lib/data/types';
import {
  callout, catColor, colorer, dot, drawLegend, extentOf, fnum, FONT, FONT_B, frame, fval, haloText, legendHeight, lutColor, message,
  focusCodes, need, placeLabels, Points, polyline, readings, seqMap, validRows, wellSymbol, wellSymbols, withAlpha, type Gradient, type LegendItem,
} from './kit';
import type { Hit, Model, PlotCtx, PlotDef, Side, View } from './types';

// ------------------------------------------------------------------ grids
export interface Grid {
  nx: number;
  ny: number;
  xs: number[];
  ys: number[];
  /** value per cell, index j * nx + i (NaN: empty) */
  v: Float64Array;
  /** row of each cell (-1: empty) */
  row: Int32Array;
  lo: number;
  hi: number;
  dx: number;
  dy: number;
}

/** A regular grid read from x, y, value columns (any row order; holes allowed). */
export function gridOf(rows: Int32Array, x: Column, y: Column, val: Column): Grid | null {
  const key = (v: number) => Math.round(v * 1000) / 1000;
  const ux = new Set<number>(), uy = new Set<number>();
  for (const r of rows) {
    const a = x.data[r], b = y.data[r];
    if (isNum(a) && isNum(b)) ux.add(key(a)), uy.add(key(b));
  }
  const xs = [...ux].sort((a, b) => a - b), ys = [...uy].sort((a, b) => a - b);
  const nx = xs.length, ny = ys.length;
  if (nx < 2 || ny < 2 || nx * ny > 4e6) return null;
  const ix = new Map(xs.map((v, i) => [v, i])), iy = new Map(ys.map((v, i) => [v, i]));
  const v = new Float64Array(nx * ny).fill(Number.NaN);
  const row = new Int32Array(nx * ny).fill(-1);
  let lo = Infinity, hi = -Infinity;
  for (const r of rows) {
    const i = ix.get(key(x.data[r])), j = iy.get(key(y.data[r]));
    if (i === undefined || j === undefined) continue;
    const z = val.data[r];
    v[j * nx + i] = z;
    row[j * nx + i] = r;
    if (isNum(z)) (lo = Math.min(lo, z)), (hi = Math.max(hi, z));
  }
  return { nx, ny, xs, ys, v, row, lo, hi, dx: (xs[nx - 1] - xs[0]) / (nx - 1), dy: (ys[ny - 1] - ys[0]) / (ny - 1) };
}

/** grid colours as an image (north up), drawn scaled */
function gridImage(gr: Grid, map: string, lo: number, hi: number): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = gr.nx;
  c.height = gr.ny;
  const g = c.getContext('2d')!;
  const img = g.createImageData(gr.nx, gr.ny);
  const lut = colormap(map);
  const span = hi - lo || 1;
  for (let j = 0; j < gr.ny; j++)
    for (let i = 0; i < gr.nx; i++) {
      const z = gr.v[j * gr.nx + i];
      const o = ((gr.ny - 1 - j) * gr.nx + i) * 4;
      if (!isNum(z)) continue;
      const k = Math.max(0, Math.min(255, Math.round((0.08 + 0.92 * ((z - lo) / span)) * 255))) * 3;
      img.data[o] = lut[k];
      img.data[o + 1] = lut[k + 1];
      img.data[o + 2] = lut[k + 2];
      img.data[o + 3] = 255;
    }
  g.putImageData(img, 0, 0);
  return c;
}

/** contour lines in grid index space (d3-contour), at "nice" levels */
function gridContours(gr: Grid, step: number) {
  const vals = Array.from(gr.v, (z) => (isNum(z) ? z : gr.lo - 1e9));
  const levels: number[] = [];
  for (let t = Math.ceil(gr.lo / step) * step; t <= gr.hi; t += step) levels.push(t);
  return contours().size([gr.nx, gr.ny]).thresholds(levels)(vals);
}

function niceStep(span: number, n = 12): number {
  const raw = span / n;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * p) return m * p;
  return 10 * p;
}

/** world -> screen for a north-up map fitted in the box, with the view's pan / zoom */
function mapTransform(b: [number, number, number, number], w: number, h: number, top: number, view: View) {
  const [x0, x1, y0, y1] = b;
  const s0 = Math.min((w - 24) / (x1 - x0 || 1), (h - top - 24) / (y1 - y0 || 1));
  const s = s0 * view.zoom;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const ox = w / 2 + view.px, oy = top / 2 + h / 2 + view.py;
  return {
    s,
    sx: (x: number) => ox + (x - cx) * s,
    sy: (y: number) => oy - (y - cy) * s,
    ix: (px: number) => cx + (px - ox) / s,
    iy: (py: number) => cy - (py - oy) / s,
  };
}

function scaleBar(g: CanvasRenderingContext2D, s: number, w: number, h: number, th: PlotCtx['theme']) {
  const target = 110 / s;
  const p = Math.pow(10, Math.floor(Math.log10(target)));
  const len = [1, 2, 5, 10].map((m) => m * p).filter((v) => v <= target).pop() ?? p;
  const px = len * s;
  const x = 12, y = h - 12;
  g.strokeStyle = th.ink2;
  g.lineWidth = 2;
  g.beginPath();
  g.moveTo(x, y - 4);
  g.lineTo(x, y);
  g.lineTo(x + px, y);
  g.lineTo(x + px, y - 4);
  g.stroke();
  g.font = FONT;
  g.textAlign = 'left';
  g.textBaseline = 'bottom';
  haloText(g, len >= 1000 ? `${len / 1000} km` : `${len} m`, x + 4, y - 4, th.ink2, th.surface);
  // north arrow
  const nx = w - 18, ny = h - 34;
  g.fillStyle = th.ink2;
  g.beginPath();
  g.moveTo(nx, ny - 10);
  g.lineTo(nx + 5, ny + 4);
  g.lineTo(nx, ny + 1);
  g.lineTo(nx - 5, ny + 4);
  g.closePath();
  g.fill();
  g.textAlign = 'center';
  g.textBaseline = 'top';
  g.fillText('N', nx, ny + 6);
}

/**
 * Evenly spaced points (simulation cells, any grid rotation, one or many layers) as cells: one
 * per x/y column with its rows and mean colour value, the spacing and the grid angle. Null for
 * scattered points (wells).
 */
function cellsOf(rows: Int32Array, x: Column, y: Column, v: Column | undefined) {
  if (rows.length < 64) return null;
  const at = new Map<string, { cx: number; cy: number; rows: number[]; sum: number; n: number }>();
  for (const r of rows) {
    const k = `${x.data[r]},${y.data[r]}`;
    let c = at.get(k);
    if (!c) at.set(k, (c = { cx: x.data[r], cy: y.data[r], rows: [], sum: 0, n: 0 }));
    c.rows.push(r);
    const val = v && v.kind !== 'cat' ? v.data[r] : Number.NaN;
    if (isNum(val)) (c.sum += val), c.n++;
  }
  const cells = [...at.values()];
  const m = cells.length;
  if (m < 64) return null;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const c of cells) (x0 = Math.min(x0, c.cx)), (x1 = Math.max(x1, c.cx)), (y0 = Math.min(y0, c.cy)), (y1 = Math.max(y1, c.cy));
  const hs = Math.sqrt(((x1 - x0 || 1) * (y1 - y0 || 1)) / m) || 1;
  const hash = new Map<string, number[]>();
  const key = (i: number, j: number) => `${i},${j}`;
  cells.forEach((c, k) => {
    const kk = key(Math.floor((c.cx - x0) / hs), Math.floor((c.cy - y0) / hs));
    let a = hash.get(kk);
    if (!a) hash.set(kk, (a = []));
    a.push(k);
  });
  // nearest neighbour of a sample of cells: spacing and direction
  const ds: number[] = [];
  let s4 = 0, c4 = 0;
  const stride = Math.max(1, Math.floor(m / 1500));
  for (let k = 0; k < m; k += stride) {
    const c = cells[k];
    const i = Math.floor((c.cx - x0) / hs), j = Math.floor((c.cy - y0) / hs);
    let best = Infinity, bx = 0, by = 0;
    for (let di = -1; di <= 1; di++)
      for (let dj = -1; dj <= 1; dj++)
        for (const o of hash.get(key(i + di, j + dj)) ?? []) {
          if (o === k) continue;
          const ex = cells[o].cx - c.cx, ey = cells[o].cy - c.cy;
          const d = ex * ex + ey * ey;
          if (d < best) (best = d), (bx = ex), (by = ey);
        }
    if (!isFinite(best)) continue;
    ds.push(Math.sqrt(best));
    const ang = 4 * Math.atan2(by, bx);
    s4 += Math.sin(ang);
    c4 += Math.cos(ang);
  }
  if (ds.length < 32) return null;
  ds.sort((a, b) => a - b);
  const d = ds[ds.length >> 1];
  if (!(d > 0) || ds.filter((t) => t > d * 0.7 && t < d * 1.3).length < ds.length * 0.8) return null;
  return { cells, d, theta: Math.atan2(s4, c4) / 4 };
}

// ======================================================================== map
function buildMap(ctx: PlotCtx): Model {
  const x = ctx.col('x'), y = ctx.col('y');
  const s2 = ctx.second;
  const gx = s2?.col('x'), gy = s2?.col('y'), gv = s2?.col('value');
  if ((!x || !y) && !(gx && gy && gv)) return need('Bind x and y (points) or a grid');
  const th = ctx.theme;
  const cc = ctx.col('color'), sc = ctx.col('size'), lab = ctx.col('label'), path = ctx.col('path');
  const rows = x && y ? validRows(ctx.rows, x, y) : new Int32Array(0);
  const col0 = colorer(ctx, cc);
  // highlight on the colour column (the colourer greys the rest), else on the label column (wells by name)
  const lf = !col0.focus && lab ? focusCodes(th, lab) : null;
  const isFocus = col0.focus ?? (lf ? (r: number) => lf.has(lab!.data[r]) : null);
  const col = lf ? { ...col0, of: (r: number) => (lf.has(lab!.data[r]) ? col0.of(r) : th.other) } : col0;
  // well symbols by type (oil, gas, injector, dry...)
  const sym = wellSymbols(th, ctx.col('symbol'), cc || lf ? (r) => col.of(r) : null, rows);
  const grid = gx && gy && gv && s2 ? gridOf(s2.rows, gx, gy, gv) : null;
  const gmap = seqMap(ctx, ctx.opt<string>('gridmap') || 'blues', gv);
  const showContours = ctx.opt<boolean>('contours') ?? true;
  const img = grid ? gridImage(grid, gmap, grid.lo, grid.hi) : null;
  const step = grid ? (ctx.opt<number>('interval') || niceStep(grid.hi - grid.lo)) : 1;
  const iso = grid && showContours ? gridContours(grid, step) : [];
  // paths (trajectories): rows per group in row order
  const paths: { code: number; rows: number[] }[] = [];
  if (path?.kind === 'cat') {
    const m = new Map<number, number[]>();
    for (const r of rows) {
      const k = path.data[r];
      let a = m.get(k);
      if (!a) m.set(k, (a = []));
      a.push(r);
    }
    for (const [code, rs] of m) paths.push({ code, rows: rs });
  }
  let sLo = 0, sHi = 1;
  if (sc) [sLo, sHi] = extentOf(Array.from(rows, (r) => sc.data[r]));
  const rad = (r: number) => (sc && isNum(sc.data[r]) ? Math.sqrt(9 + ((sc.data[r] - sLo) / (sHi - sLo || 1)) * 260) : paths.length ? 3 : 4.5);
  // bounds: points and grid
  const bx: number[] = [], by: number[] = [];
  for (const r of rows) bx.push(x!.data[r]), by.push(y!.data[r]);
  if (grid) bx.push(grid.xs[0] - grid.dx / 2, grid.xs[grid.nx - 1] + grid.dx / 2), by.push(grid.ys[0] - grid.dy / 2, grid.ys[grid.ny - 1] + grid.dy / 2);
  const [x0, x1] = extentOf(bx, 0.03), [y0, y1] = extentOf(by, 0.03);
  const pts = new Points(rows.length);
  // simulation cells: filled cells per column (mean over layers), not a cloud of dots
  const lat = !grid && !paths.length && !sc && x && y && (!cc || cc.kind !== 'cat') ? cellsOf(rows, x, y, cc) : null;
  const cellRows = new Map<number, number[]>();
  if (lat) for (const c of lat.cells) cellRows.set(c.rows[0], c.rows);
  let tf: ReturnType<typeof mapTransform> | null = null;
  const grad: Gradient | null = grid ? { title: `${gv!.title}${gv!.unit ? ` (${gv!.unit})` : ''}`, lo: grid.lo, hi: grid.hi, map: gmap } : col.gradient;
  return {
    draw(g, w, h, view) {
      pts.reset();
      const legend: LegendItem[] = [...col.legend, ...(sym?.legend ?? [])];
      const top = (th.look?.legend === false ? 0 : legendHeight(g, w, legend.length ? legend : undefined, grad)) + 8;
      const t = mapTransform([x0, x1, y0, y1], w, h, top, view);
      tf = t;
      g.save();
      g.beginPath();
      g.rect(0, top, w, h - top);
      g.clip();
      if (grid && img) {
        g.imageSmoothingEnabled = t.s * grid.dx < 6;
        const left = t.sx(grid.xs[0] - grid.dx / 2), right = t.sx(grid.xs[grid.nx - 1] + grid.dx / 2);
        const topY = t.sy(grid.ys[grid.ny - 1] + grid.dy / 2), botY = t.sy(grid.ys[0] - grid.dy / 2);
        g.globalAlpha = 0.9;
        g.drawImage(img, left, topY, right - left, botY - topY);
        g.globalAlpha = 1;
        // contour lines, every 5th heavier and labelled
        const toX = (i: number) => t.sx(grid.xs[0] + (i - 0.5) * grid.dx), toY = (j: number) => t.sy(grid.ys[0] + (j - 0.5) * grid.dy);
        const labels: { x: number; y: number; text: string; r: number }[] = [];
        iso.forEach((c) => {
          const major = Math.abs(c.value / step / 5 - Math.round(c.value / step / 5)) < 1e-6;
          g.strokeStyle = withAlpha(th.ink, major ? 0.55 : 0.25);
          g.lineWidth = major ? 1.2 : 0.7;
          g.beginPath();
          let best: number[][] | null = null;
          for (const poly of c.coordinates)
            for (const ring of poly) {
              ring.forEach(([i, j], k) => (k ? g.lineTo(toX(i), toY(j)) : g.moveTo(toX(i), toY(j))));
              if (!best || ring.length > best.length) best = ring;
            }
          g.stroke();
          if (major && best && best.length > 20) {
            const [i, j] = best[Math.floor(best.length / 3)];
            labels.push({ x: toX(i), y: toY(j), text: fnum(c.value), r: 0 });
          }
        });
        placeLabels(g, labels, th, { left: 0, top, right: w, bottom: h }, 30);
      }
      // paths
      for (const p of paths) {
        const c = p.rows.some((r) => ctx.marked?.[r]) ? th.mark : cc ? col.of(p.rows[0]) : th.ink2;
        polyline(g, p.rows.map((r) => t.sx(x!.data[r])), p.rows.map((r) => t.sy(y!.data[r])), c, 1.5);
        for (const r of p.rows) pts.push(t.sx(x!.data[r]), t.sy(y!.data[r]), r);
      }
      // points (paths: only their ends)
      const marked = ctx.marked;
      if (lat) {
        const gr = col.gradient;
        const tOf = (v: number) => (gr ? 0.12 + 0.88 * ((v - gr.lo) / (gr.hi - gr.lo || 1)) : 0);
        // one rotated square per cell, a touch larger than the spacing so neighbours close up
        const half = (lat.d * t.s * 1.04) / 2;
        const ca = Math.cos(lat.theta) * half, sa = Math.sin(lat.theta) * half;
        const off = [[ca - sa, -(sa + ca)], [-ca - sa, -(-sa + ca)], [-ca + sa, -(-sa - ca)], [ca + sa, -(sa - ca)]];
        for (const c of lat.cells) {
          const px = t.sx(c.cx), py = t.sy(c.cy);
          if (px < -half * 2 || px > w + half * 2 || py < top - half * 2 || py > h + half * 2) continue;
          const m = !!marked && c.rows.some((r) => marked[r]);
          const base = gr && c.n ? lutColor(gr.map, tOf(c.sum / c.n)) : cc ? th.other : catColor(th, 0);
          g.fillStyle = m ? th.mark : marked ? withAlpha(base, 0.35) : base;
          g.beginPath();
          g.moveTo(px + off[0][0], py + off[0][1]);
          for (let q = 1; q < 4; q++) g.lineTo(px + off[q][0], py + off[q][1]);
          g.closePath();
          g.fill();
          pts.push(px, py, c.rows[0]);
        }
      }
      const show = lat ? [] : paths.length ? paths.map((p) => p.rows[p.rows.length - 1]) : Array.from(rows);
      let order = sc ? show.slice().sort((a, b) => sc.data[b] - sc.data[a]) : show;
      if (isFocus) order = [...order.filter((r) => !isFocus(r)), ...order.filter((r) => isFocus(r))]; // context under focus
      for (const r of order) {
        const px = t.sx(x!.data[r]), py = t.sy(y!.data[r]);
        if (!paths.length) pts.push(px, py, r);
        if (marked?.[r]) continue;
        if (sym) {
          const c = sym.color(r);
          wellSymbol(g, px, py, rad(r), sym.kind(r), marked ? withAlpha(c, 0.35) : c, th);
          continue;
        }
        const c = col.of(r);
        dot(g, px, py, rad(r), marked ? withAlpha(c, 0.35) : sc ? withAlpha(c, 0.8) : c, th.surface);
      }
      if (marked)
        for (const r of order)
          if (marked[r]) {
            if (sym) wellSymbol(g, t.sx(x!.data[r]), t.sy(y!.data[r]), Math.max(4, rad(r)), sym.kind(r), th.mark, th);
            else dot(g, t.sx(x!.data[r]), t.sy(y!.data[r]), Math.max(4, rad(r)), th.mark, th.surface);
          }
      const labelCol = lab ?? (paths.length ? path : undefined);
      if (labelCol && (order.length <= 600 || isFocus)) {
        const pri = order.filter((r) => !isFocus || isFocus(r)).sort((a, b) => (marked?.[b] ?? 0) - (marked?.[a] ?? 0));
        placeLabels(g, pri.map((r) => ({ x: t.sx(x!.data[r]), y: t.sy(y!.data[r]), text: fval(labelCol, r), r: rad(r) })), th, { left: 0, top, right: w, bottom: h }, 80);
      }
      g.restore();
      drawLegend(g, w, th, legend.length ? legend : undefined, grad, 8);
      scaleBar(g, t.s, w, h, th);
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 10);
      if (i >= 0) {
        const r = pts.rows[i];
        const lines: [string, string][] = [];
        if (cc) lines.push([cc.title, fval(cc, r)]);
        const symCol = ctx.col('symbol');
        if (symCol && symCol !== cc) lines.push([symCol.title, fval(symCol, r)]);
        if (sc) lines.push([sc.title, fval(sc, r)]);
        lines.push(['X', fnum(x!.data[r])], ['Y', fnum(y!.data[r])]);
        if (grid && tf) {
          const z = cellAt(grid, x!.data[r], y!.data[r]);
          if (isNum(z)) lines.push([gv!.title, fnum(z)]);
        }
        const title = lab ? fval(lab, r) : path ? fval(path, r) : undefined;
        const cr = cellRows.get(r);
        if (cr && cc && cr.length > 1) {
          const vs = cr.map((k) => cc.data[k]).filter(isNum);
          lines[0] = [`${cc.title} (mean of ${cr.length})`, vs.length ? fnum(vs.reduce((a, b) => a + b, 0) / vs.length) : '–'];
        }
        return { x: pts.xs[i], y: pts.ys[i], title, lines, rows: cr ?? [r], color: col.of(r) };
      }
      if (grid && tf) {
        const wx = tf.ix(px), wy = tf.iy(py);
        const z = cellAt(grid, wx, wy);
        if (isNum(z)) return { x: px, y: py, lines: [[gv!.title, fnum(z)], ['X', fnum(wx)], ['Y', fnum(wy)]] } as Hit;
      }
      return null;
    },
    pick: (sel) => (lat ? pts.select(sel).flatMap((r) => cellRows.get(r) ?? [r]) : pts.select(sel)),
  };
}

export function cellAt(gr: Grid, x: number, y: number): number {
  const i = Math.round((x - gr.xs[0]) / gr.dx), j = Math.round((y - gr.ys[0]) / gr.dy);
  if (i < 0 || j < 0 || i >= gr.nx || j >= gr.ny) return Number.NaN;
  return gr.v[j * gr.nx + i];
}

// ============================================================ filled contours
function buildContour(ctx: PlotCtx): Model {
  const x = ctx.col('x'), y = ctx.col('y'), v = ctx.col('value');
  if (!x || !y || !v) return need('Bind x, y and a value on a grid');
  const th = ctx.theme;
  const grid = gridOf(ctx.rows, x, y, v);
  if (!grid) return need('x and y do not form a regular grid');
  const map = seqMap(ctx, 'blues', v);
  const step = ctx.opt<number>('interval') || niceStep(grid.hi - grid.lo, 10);
  const bands = gridContours(grid, step);
  const lut = colormap(map);
  const bandColor = (val: number) => {
    const k = Math.max(0, Math.min(255, Math.round((0.08 + 0.92 * ((val + step / 2 - grid.lo) / (grid.hi - grid.lo || 1))) * 255))) * 3;
    return `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`;
  };
  let tf: ReturnType<typeof mapTransform> | null = null;
  const x0 = grid.xs[0] - grid.dx / 2, x1 = grid.xs[grid.nx - 1] + grid.dx / 2, y0 = grid.ys[0] - grid.dy / 2, y1 = grid.ys[grid.ny - 1] + grid.dy / 2;
  const grad: Gradient = { title: `${v.title}${v.unit ? ` (${v.unit})` : ''}`, lo: grid.lo, hi: grid.hi, map };
  return {
    draw(g, w, h, view) {
      const top = (th.look?.legend === false ? 0 : legendHeight(g, w, undefined, grad)) + 8;
      const t = mapTransform([x0, x1, y0, y1], w, h, top, view);
      tf = t;
      const toX = (i: number) => t.sx(grid.xs[0] + (i - 0.5) * grid.dx), toY = (j: number) => t.sy(grid.ys[0] + (j - 0.5) * grid.dy);
      g.save();
      g.beginPath();
      g.rect(0, top, w, h - top);
      g.clip();
      for (const b of bands) {
        g.beginPath();
        for (const poly of b.coordinates) for (const ring of poly) ring.forEach(([i, j], k) => (k ? g.lineTo(toX(i), toY(j)) : g.moveTo(toX(i), toY(j))));
        g.fillStyle = bandColor(b.value);
        g.fill('evenodd');
      }
      // isolines over the bands: index contours (every 5th, or every 2nd with few levels) heavier and labelled
      const every = bands.length > 12 ? 5 : 2;
      const labels: { x: number; y: number; text: string; r: number }[] = [];
      bands.forEach((b) => {
        const k = Math.round(b.value / step);
        const index = k % every === 0;
        g.strokeStyle = withAlpha(th.ink, index ? 0.55 : 0.22);
        g.lineWidth = index ? 1.2 : 0.7;
        g.beginPath();
        let best: number[][] | null = null;
        for (const poly of b.coordinates)
          for (const ring of poly) {
            ring.forEach(([i, j], q) => (q ? g.lineTo(toX(i), toY(j)) : g.moveTo(toX(i), toY(j))));
            if (!best || ring.length > best.length) best = ring;
          }
        g.stroke();
        // the lowest level traces the grid's edge: no label there
        if (index && best && best.length > 16 && b.value > grid.lo + step * 0.01) {
          const [i, j] = best[Math.floor(best.length / 3)];
          labels.push({ x: toX(i), y: toY(j), text: fnum(b.value), r: 0 });
        }
      });
      placeLabels(g, labels, th, { left: 0, top, right: w, bottom: h }, 30);
      // marked cells
      if (ctx.marked) {
        g.fillStyle = withAlpha(th.mark, 0.55);
        const cw = grid.dx * t.s, ch = grid.dy * t.s;
        for (let k = 0; k < grid.row.length; k++) {
          const r = grid.row[k];
          if (r >= 0 && ctx.marked[r]) g.fillRect(t.sx(grid.xs[k % grid.nx]) - cw / 2, t.sy(grid.ys[Math.floor(k / grid.nx)]) - ch / 2, cw + 0.5, ch + 0.5);
        }
      }
      g.restore();
      drawLegend(g, w, th, undefined, grad, 8);
      scaleBar(g, t.s, w, h, th);
    },
    hit(px, py) {
      if (!tf) return null;
      const wx = tf.ix(px), wy = tf.iy(py);
      const i = Math.round((wx - grid.xs[0]) / grid.dx), j = Math.round((wy - grid.ys[0]) / grid.dy);
      if (i < 0 || j < 0 || i >= grid.nx || j >= grid.ny) return null;
      const z = grid.v[j * grid.nx + i];
      if (!isNum(z)) return null;
      const r = grid.row[j * grid.nx + i];
      return { x: px, y: py, lines: [[v.title, fnum(z)], ['X', fnum(grid.xs[i])], ['Y', fnum(grid.ys[j])]], rows: r >= 0 ? [r] : undefined };
    },
    pick(sel) {
      if (!tf) return null;
      const out: number[] = [];
      const inside = (px: number, py: number) => (sel.kind === 'rect'
        ? px >= Math.min(sel.x0, sel.x1) && px <= Math.max(sel.x0, sel.x1) && py >= Math.min(sel.y0, sel.y1) && py <= Math.max(sel.y0, sel.y1)
        : pointInPoly(px, py, sel.pts));
      for (let k = 0; k < grid.row.length; k++) {
        const r = grid.row[k];
        if (r >= 0 && inside(tf.sx(grid.xs[k % grid.nx]), tf.sy(grid.ys[Math.floor(k / grid.nx)]))) out.push(r);
      }
      return out;
    },
  };
}

function pointInPoly(x: number, y: number, pts: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i], [xj, yj] = pts[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// ======================================================================== 3D
interface Cam {
  p(x: number, y: number, z: number): [number, number, number];
}
/** orthographic camera: yaw about the vertical, pitch = elevation (pi/2 = from above) */
function camera(b: number[][], w: number, h: number, top: number, view: View, vex: number): Cam {
  const [[x0, x1], [y0, y1], [z0, z1]] = b;
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, cz = (z0 + z1) / 2;
  const span = Math.max(x1 - x0, y1 - y0, (z1 - z0) * vex) || 1;
  const s = (Math.min(w, h - top) * 0.78 * view.zoom) / span;
  const cyaw = Math.cos(view.yaw), syaw = Math.sin(view.yaw), cp = Math.cos(view.pitch), sp = Math.sin(view.pitch);
  const ox = w / 2 + view.px, oy = top / 2 + h / 2 + view.py;
  return {
    p(x, y, z) {
      const px = x - cx, py = y - cy, pz = (z - cz) * vex;
      const xr = px * cyaw - py * syaw, yr = px * syaw + py * cyaw;
      const up = yr * sp + pz * cp;
      const depth = -yr * cp + pz * sp;
      return [ox + xr * s, oy - up * s, depth];
    },
  };
}

function box3d(g: CanvasRenderingContext2D, cam: Cam, b: number[][], th: PlotCtx['theme'], names: [string, string, string]) {
  const [[x0, x1], [y0, y1], [z0, z1]] = b;
  const P = (i: number, j: number, k: number) => cam.p([x0, x1][i], [y0, y1][j], [z0, z1][k]);
  g.strokeStyle = th.grid;
  g.lineWidth = 1;
  g.beginPath();
  const edges: [number[], number[]][] = [];
  for (const j of [0, 1]) for (const k of [0, 1]) edges.push([[0, j, k], [1, j, k]]);
  for (const i of [0, 1]) for (const k of [0, 1]) edges.push([[i, 0, k], [i, 1, k]]);
  for (const i of [0, 1]) for (const j of [0, 1]) edges.push([[i, j, 0], [i, j, 1]]);
  for (const [a, c] of edges) {
    const pa = P(a[0], a[1], a[2]), pc = P(c[0], c[1], c[2]);
    g.moveTo(pa[0], pa[1]);
    g.lineTo(pc[0], pc[1]);
  }
  g.stroke();
  g.font = FONT;
  g.fillStyle = th.ink3;
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  const lx = P(1, 0, 0), ly = P(0, 1, 0), lz = P(0, 0, 1);
  g.fillText(names[0], lx[0], lx[1] + 12);
  g.fillText(names[1], ly[0], ly[1] + 12);
  g.fillText(names[2], lz[0] - 14, lz[1]);
}

function shade(rgb: [number, number, number], k: number): string {
  return `rgb(${Math.round(rgb[0] * k)},${Math.round(rgb[1] * k)},${Math.round(rgb[2] * k)})`;
}

function buildScene3D(ctx: PlotCtx): Model {
  const x = ctx.col('x'), y = ctx.col('y'), z = ctx.col('z');
  const s2 = ctx.second;
  const gx = s2?.col('x'), gy = s2?.col('y'), gz = s2?.col('z'), gc = s2?.col('color');
  if (!(x && y && z) && !(gx && gy && gz)) return need('Bind x, y, z (paths) or a surface');
  const th = ctx.theme;
  const depthDown = ctx.opt<boolean>('depth') ?? true; // z is depth (positive down)
  const vex = ctx.opt<number>('vex') ?? 5;
  const path = ctx.col('path'), cc = ctx.col('color');
  const rows = x && y && z ? validRows(ctx.rows, x, y, z) : new Int32Array(0);
  const col = colorer(ctx, cc);
  // well symbols by type at the top of each path; the path takes the type's colour when nothing else colours it
  const sym = wellSymbols(th, ctx.col('symbol'), cc ? (r) => col.of(r) : null, rows);
  const Z = (v: number) => (depthDown ? -v : v);
  // surface, decimated to <= 90 x 90 quads
  const grid = gx && gy && gz && s2 ? gridOf(s2.rows, gx, gy, gz) : null;
  const gcol = grid && gc && gc !== gz ? gridOf(s2!.rows, gx!, gy!, gc) : grid;
  const map = seqMap(ctx, 'blues', gc ?? gz);
  const lut = colormap(map);
  const groups = new Map<number, number[]>();
  for (const r of rows) {
    const k = path?.kind === 'cat' ? path.data[r] : -1;
    let a = groups.get(k);
    if (!a) groups.set(k, (a = []));
    a.push(r);
  }
  // positions (a 3D scatter of unlike measures is normalised to a unit cube)
  const norm = !!ctx.opt<boolean>('normalize');
  const ext = (f: (r: number) => number) => extentOf(Array.from(rows, f));
  const ex = x ? ext((r) => x.data[r]) : [0, 1], ey = y ? ext((r) => y.data[r]) : [0, 1], ez = z ? ext((r) => Z(z.data[r])) : [0, 1];
  const PX = (r: number) => (norm ? (x!.data[r] - ex[0]) / (ex[1] - ex[0] || 1) : x!.data[r]);
  const PY = (r: number) => (norm ? (y!.data[r] - ey[0]) / (ey[1] - ey[0] || 1) : y!.data[r]);
  const PZ = (r: number) => (norm ? (Z(z!.data[r]) - ez[0]) / (ez[1] - ez[0] || 1) : Z(z!.data[r]));
  const bx: number[] = [], by: number[] = [], bz: number[] = [];
  for (const r of rows) bx.push(PX(r)), by.push(PY(r)), bz.push(PZ(r));
  if (grid) bx.push(grid.xs[0], grid.xs[grid.nx - 1]), by.push(grid.ys[0], grid.ys[grid.ny - 1]), bz.push(Z(grid.lo), Z(grid.hi));
  const b = [extentOf(bx), extentOf(by), extentOf(bz)];
  const pts = new Points(rows.length);
  const step = grid ? Math.max(1, Math.ceil(Math.max(grid.nx, grid.ny) / 90)) : 1;
  const grad: Gradient | null = gcol ? { title: (gc ?? gz)!.title, lo: gcol.lo, hi: gcol.hi, map } : col.gradient;
  return {
    draw(g, w, h, view) {
      pts.reset();
      const legend = col.legend.length || sym?.legend.length ? [...col.legend, ...(sym?.legend ?? [])] : undefined;
      const top = (th.look?.legend === false ? 0 : legendHeight(g, w, legend, grad)) + 8;
      const cam = camera(b, w, h, top, view, vex);
      box3d(g, cam, b, th, [x?.title ?? gx!.title, y?.title ?? gy!.title, z?.title ?? gz!.title]);
      // primitives sorted far to near (painter's algorithm)
      const prims: { d: number; f: () => void }[] = [];
      if (grid && gcol) {
        const L = [0.35, -0.45, 0.82];
        for (let j = 0; j + step < grid.ny; j += step)
          for (let i = 0; i + step < grid.nx; i += step) {
            const ids = [j * grid.nx + i, j * grid.nx + i + step, (j + step) * grid.nx + i + step, (j + step) * grid.nx + i];
            const zs = ids.map((k) => grid.v[k]);
            if (!zs.every(isNum)) continue;
            const xs = [grid.xs[i], grid.xs[i + step], grid.xs[i + step], grid.xs[i]], ys = [grid.ys[j], grid.ys[j], grid.ys[j + step], grid.ys[j + step]];
            const P = ids.map((_, k) => cam.p(xs[k], ys[k], Z(zs[k])));
            // normal (world, vertical exaggeration applied) for a soft light
            const ux = xs[1] - xs[0], uz = (Z(zs[1]) - Z(zs[0])) * vex, vy = ys[3] - ys[0], vz = (Z(zs[3]) - Z(zs[0])) * vex;
            const n = [-uz * vy, -ux * vz, ux * vy];
            const nl = Math.hypot(n[0], n[1], n[2]) || 1;
            const lam = Math.max(0, (n[0] * L[0] + n[1] * L[1] + n[2] * L[2]) / nl);
            const cv = gcol.v[ids[0]];
            const t = (cv - gcol.lo) / (gcol.hi - gcol.lo || 1);
            const k3 = Math.max(0, Math.min(255, Math.round((0.08 + 0.92 * (isNum(t) ? t : 0)) * 255))) * 3;
            const fill = shade([lut[k3], lut[k3 + 1], lut[k3 + 2]], 0.62 + 0.38 * lam);
            prims.push({
              d: (P[0][2] + P[1][2] + P[2][2] + P[3][2]) / 4,
              f: () => {
                g.beginPath();
                g.moveTo(P[0][0], P[0][1]);
                for (let k = 1; k < 4; k++) g.lineTo(P[k][0], P[k][1]);
                g.closePath();
                g.fillStyle = fill;
                g.fill();
                g.strokeStyle = fill;
                g.lineWidth = 0.6;
                g.stroke();
              },
            });
          }
      }
      for (const [code, rs] of groups) {
        const color = rs.some((r) => ctx.marked?.[r]) ? th.mark : cc ? col.of(rs[0]) : sym && path ? sym.color(rs[0]) : code >= 0 ? th.ink : th.ink2;
        const P = rs.map((r) => cam.p(PX(r), PY(r), PZ(r)));
        rs.forEach((r, k) => pts.push(P[k][0], P[k][1], r));
        if (sym && path && P.length) prims.push({ d: P[0][2] + 2e-6, f: () => wellSymbol(g, P[0][0], P[0][1], 4.5, sym.kind(rs[0]), color, th) });
        if (path) {
          for (let k = 1; k < P.length; k++) {
            const a = P[k - 1], c = P[k];
            prims.push({
              d: (a[2] + c[2]) / 2 + 1e-6,
              f: () => {
                g.strokeStyle = color;
                g.lineWidth = 2;
                g.lineCap = 'round';
                g.beginPath();
                g.moveTo(a[0], a[1]);
                g.lineTo(c[0], c[1]);
                g.stroke();
              },
            });
          }
        } else
          rs.forEach((r, k) => prims.push({ d: P[k][2], f: () => dot(g, P[k][0], P[k][1], 3, ctx.marked?.[r] ? th.mark : col.of(r), th.surface) }));
      }
      prims.sort((a, c) => a.d - c.d);
      for (const p of prims) p.f();
      // path names at their top
      if (path?.kind === 'cat' && groups.size <= 60) {
        const labels = [...groups.entries()].map(([code, rs]) => {
          const P = cam.p(PX(rs[0]), PY(rs[0]), PZ(rs[0]));
          return { x: P[0], y: P[1], text: path.labels![code], r: 3 };
        });
        placeLabels(g, labels, th, { left: 0, top, right: w, bottom: h }, 60);
      }
      drawLegend(g, w, th, legend, grad, 8);
      g.font = FONT;
      g.textAlign = 'right';
      g.textBaseline = 'bottom';
      g.fillStyle = th.ink3;
      g.fillText(`vertical ×${vex}`, w - 8, h - 6);
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [[x!.title, fnum(x!.data[r])], [y!.title, fnum(y!.data[r])], [z!.title, fnum(z!.data[r])]];
      if (cc) lines.push([cc.title, fval(cc, r)]);
      return { x: pts.xs[i], y: pts.ys[i], title: path ? fval(path, r) : undefined, lines, rows: [r] };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ============================================================== rose diagram
function buildRose(ctx: PlotCtx): Model {
  const az = ctx.col('azimuth');
  if (!az) return need('Bind an azimuth');
  const th = ctx.theme;
  const by = ctx.col('color');
  const nb = ctx.opt<number>('bins') ?? 36;
  const bidir = ctx.opt<boolean>('bidirectional');
  const rows = validRows(ctx.rows, az);
  const col = colorer(ctx, by?.kind === 'cat' ? by : undefined);
  const codes = by?.kind === 'cat' ? [...new Set(Array.from(rows, (r) => by.data[r]))].filter((k) => k >= 0).sort((a, b) => a - b) : [-1];
  // counts[bin][series]
  const counts = Array.from({ length: nb }, () => codes.map(() => [] as number[]));
  const add = (deg: number, r: number) => {
    const b = Math.floor((((deg % 360) + 360) % 360) / (360 / nb)) % nb;
    const si = by?.kind === 'cat' ? codes.indexOf(by.data[r]) : 0;
    if (si >= 0) counts[b][si].push(r);
  };
  for (const r of rows) {
    add(az.data[r], r);
    if (bidir) add(az.data[r] + 180, r);
  }
  const tot = counts.map((c) => c.reduce((s, a) => s + a.length, 0));
  const max = Math.max(1, ...tot);
  const total = Math.max(1, tot.reduce((a, b) => a + b, 0));
  // the peak sector (in 0-180 for strikes, which repeat)
  let peak = 0;
  tot.forEach((v, b) => (!bidir || b * (360 / nb) < 180) && v > tot[peak] && (peak = b));
  let geo = { cx: 0, cy: 0, R: 0 };
  return {
    draw(g, w, h) {
      if (!rows.length) return message(g, w, h, th, 'No azimuths');
      const legend = col.legend.length ? col.legend : undefined;
      const top = (th.look?.legend === false ? 0 : legendHeight(g, w, legend, null)) + 8;
      const R = Math.max(20, Math.min(w, h - top) / 2 - 22);
      const cx = w / 2, cy = top + (h - top) / 2;
      geo = { cx, cy, R };
      // rings (count, square-root scale keeps area honest) and spokes
      g.strokeStyle = th.grid;
      g.lineWidth = 1;
      g.font = FONT;
      g.fillStyle = th.ink3;
      for (const f of [0.25, 0.5, 0.75, 1]) {
        g.beginPath();
        g.arc(cx, cy, R * Math.sqrt(f), 0, Math.PI * 2);
        g.stroke();
      }
      for (let a = 0; a < 360; a += 30) {
        const t = (a * Math.PI) / 180;
        g.beginPath();
        g.moveTo(cx, cy);
        g.lineTo(cx + R * Math.sin(t), cy - R * Math.cos(t));
        g.stroke();
      }
      g.fillStyle = th.ink2;
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      for (const [s, a] of [['N', 0], ['E', 90], ['S', 180], ['W', 270]] as [string, number][]) {
        const t = (a * Math.PI) / 180;
        g.fillText(s, cx + (R + 12) * Math.sin(t), cy - (R + 12) * Math.cos(t));
      }
      const dA = (2 * Math.PI) / nb;
      counts.forEach((c, b) => {
        let acc = 0;
        c.forEach((rs, si) => {
          if (!rs.length) return;
          const r0 = R * Math.sqrt(acc / max), r1 = R * Math.sqrt((acc + rs.length) / max);
          acc += rs.length;
          const a0 = b * dA - Math.PI / 2, a1 = a0 + dA;
          g.beginPath();
          g.arc(cx, cy, r1, a0 + 0.01, a1 - 0.01);
          g.arc(cx, cy, r0, a1 - 0.01, a0 + 0.01, true);
          g.closePath();
          const m = ctx.marked && rs.some((r) => ctx.marked![r]);
          g.fillStyle = m ? th.mark : ctx.marked ? withAlpha(col.of(rs[0]), 0.35) : by ? col.of(rs[0]) : catColor(th, 0);
          g.fill();
          void si;
        });
      });
      // ring values (% of the azimuths counted) along the emptiest sector, on the inner, middle and outer rings
      let quiet = 0;
      tot.forEach((v, b) => v < tot[quiet] && (quiet = b));
      const ang = ((quiet + 0.5) * dA);
      g.font = FONT;
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      for (const f of [0.25, 0.5, 1]) {
        const ra = R * Math.sqrt(f), pc = (100 * max * f) / total;
        haloText(g, `${pc < 10 ? pc.toFixed(1) : Math.round(pc)} %`, cx + ra * Math.sin(ang), cy - ra * Math.cos(ang), th.ink3, th.surface);
      }
      drawLegend(g, w, th, legend, null, 8);
      const step = 360 / nb, az3 = (v: number) => String(Math.round(v) % 360).padStart(3, '0');
      callout(g, th, `n ${fnum(rows.length)}`, 8, h - 22, 'left', 'alphabetic');
      callout(g, th, `Peak ${az3(peak * step)}–${az3((peak + 1) * step)}°${bidir ? ' (strike)' : ''}`, 8, h - 8, 'left', 'alphabetic');
    },
    hit(px, py) {
      const dx = px - geo.cx, dy = py - geo.cy;
      const r = Math.hypot(dx, dy);
      if (r > geo.R + 4 || r < 2) return null;
      let a = (Math.atan2(dx, -dy) * 180) / Math.PI;
      if (a < 0) a += 360;
      const b = Math.floor(a / (360 / nb)) % nb;
      const lo = b * (360 / nb);
      const all = counts[b].flat();
      return { x: px, y: py, title: `${fnum(lo)}°–${fnum(lo + 360 / nb)}°`, lines: [['Count', String(tot[b])], ...counts[b].map((rs, si) => (codes[si] >= 0 ? [by!.labels![codes[si]], String(rs.length)] : null)).filter((l): l is [string, string] => !!l && l[1] !== '0')], rows: all };
    },
  };
}

// ================================================================= stereonet
function buildStereonet(ctx: PlotCtx): Model {
  const dd = ctx.col('azimuth'), dip = ctx.col('dip');
  if (!dd || !dip) return need('Bind dip direction and dip');
  const th = ctx.theme;
  const cc = ctx.col('color');
  const planes = ctx.opt<boolean>('planes');
  const rows = validRows(ctx.rows, dd, dip);
  const col = colorer(ctx, cc);
  const pts = new Points(rows.length);
  const rad = Math.PI / 180;
  // lower hemisphere, equal area (Schmidt): r = R * sqrt(2) * sin(theta / 2), theta = 90 - plunge
  const proj = (trend: number, plunge: number, R: number): [number, number] => {
    const r = R * Math.SQRT2 * Math.sin(((90 - plunge) * rad) / 2);
    return [r * Math.sin(trend * rad), -r * Math.cos(trend * rad)];
  };
  // unit vectors (east, north, down) of the poles; a plane's pole trends opposite its dip direction
  const vec = (trend: number, plunge: number): [number, number, number] => [
    Math.cos(plunge * rad) * Math.sin(trend * rad), Math.cos(plunge * rad) * Math.cos(trend * rad), Math.sin(plunge * rad),
  ];
  const stride = Math.max(1, Math.ceil(rows.length / 4000));
  const poles = Array.from(rows.filter((_, i) => i % stride === 0), (r) => vec(dd.data[r] + 180, 90 - dip.data[r]));
  // pole density, exponential Kamb (Vollmer 1995): in σ, where a uniform spread reads 3; contoured from 4σ every 2σ
  const N = 61;
  const density = (ctx.opt<boolean>('density') ?? true) && poles.length >= 30 ? new Float64Array(N * N).fill(-1) : null;
  let dMax = 0;
  if (density) {
    const n = poles.length, k = 2 * (1 + n / 9), units = Math.sqrt((n * (k / 2 - 1)) / (k * k));
    for (let j = 0; j < N; j++)
      for (let i = 0; i < N; i++) {
        const px = -1 + (2 * i) / (N - 1), py = -1 + (2 * j) / (N - 1), r = Math.hypot(px, py);
        if (r > 1.02) continue;
        const theta = 2 * Math.asin(Math.min(1, r) / Math.SQRT2) / rad;
        const v = vec(Math.atan2(px, -py) / rad, 90 - theta);
        let c = 0;
        for (const p of poles) c += Math.exp(k * (Math.abs(v[0] * p[0] + v[1] * p[1] + v[2] * p[2]) - 1));
        const val = c / units;
        density[j * N + i] = val;
        dMax = Math.max(dMax, val);
      }
  }
  let dStep = 2;
  while (dMax / dStep > 8) dStep *= 2;
  const dLevels: number[] = [];
  for (let t = 4; t <= dMax; t += dStep) dLevels.push(t);
  const dBands = density && dLevels.length ? contours().size([N, N]).thresholds(dLevels)(Array.from(density)) : [];
  // the mean plane of each set (axial mean of its poles, each flipped toward the running mean)
  const sets = new Map<number, number[]>();
  for (const r of rows) {
    const key = cc?.kind === 'cat' ? cc.data[r] : -1;
    let a = sets.get(key);
    if (!a) sets.set(key, (a = []));
    a.push(r);
  }
  const means = [...sets.entries()].sort((a, b) => a[0] - b[0]).slice(0, 8).filter(([, rs]) => rs.length >= 3).map(([key, rs]) => {
    const vs = rs.map((r) => vec(dd.data[r] + 180, 90 - dip.data[r]));
    let m = vs[0];
    for (let it = 0; it < 3; it++) {
      const s3 = [0, 0, 0];
      for (const v of vs) {
        const sg = v[0] * m[0] + v[1] * m[1] + v[2] * m[2] < 0 ? -1 : 1;
        s3[0] += sg * v[0], s3[1] += sg * v[1], s3[2] += sg * v[2];
      }
      const L = Math.hypot(s3[0], s3[1], s3[2]) || 1;
      m = [s3[0] / L, s3[1] / L, s3[2] / L];
    }
    if (m[2] < 0) m = [-m[0], -m[1], -m[2]];
    // the resultant length (0 spread, 1 parallel): a mean is drawn only for a concentrated set, not for two clusters
    let rl = 0;
    for (const v of vs) rl += Math.abs(v[0] * m[0] + v[1] * m[1] + v[2] * m[2]);
    const plunge = Math.asin(Math.min(1, m[2])) / rad, trend = ((Math.atan2(m[0], m[1]) / rad) + 360) % 360;
    return { name: key >= 0 ? cc!.labels![key] : 'All', color: col.of(rs[0]), trend, plunge, dip: 90 - plunge, dd: (trend + 180) % 360, rl: rl / vs.length };
  }).filter((m) => m.rl >= 0.9);
  // the density maxima (local peaks of at least 6σ and 12 % of the highest, axially 15° apart): the sets as read
  // off the contours, each named by its plane
  const maxima: { i: number; j: number; val: number; v: [number, number, number] }[] = [];
  if (density) {
    const at = (i: number, j: number) => (i < 0 || j < 0 || i >= N || j >= N ? -1 : density[j * N + i]);
    for (let j = 0; j < N; j++)
      for (let i = 0; i < N; i++) {
        const val = at(i, j);
        if (val < Math.max(6, dMax * 0.12)) continue;
        let peak = true;
        for (let dj = -1; dj <= 1 && peak; dj++) for (let di = -1; di <= 1; di++) if ((di || dj) && at(i + di, j + dj) > val) peak = false;
        if (!peak) continue;
        const px = -1 + (2 * i) / (N - 1), py = -1 + (2 * j) / (N - 1);
        const theta = 2 * Math.asin(Math.min(1, Math.hypot(px, py)) / Math.SQRT2) / rad;
        maxima.push({ i, j, val, v: vec(Math.atan2(px, -py) / rad, 90 - theta) });
      }
    maxima.sort((a, b) => b.val - a.val);
    const cos15 = Math.cos(15 * rad);
    for (let a = 0; a < maxima.length; a++)
      for (let b = maxima.length - 1; b > a; b--) {
        const u = maxima[a].v, w = maxima[b].v;
        if (Math.abs(u[0] * w[0] + u[1] * w[1] + u[2] * w[2]) > cos15) maxima.splice(b, 1);
      }
    maxima.splice(6);
  }
  return {
    draw(g, w, h) {
      pts.reset();
      if (!rows.length) return message(g, w, h, th, 'No orientations');
      const legend = col.legend.length ? col.legend : undefined;
      const top = (th.look?.legend === false ? 0 : legendHeight(g, w, legend, col.gradient)) + 8;
      const R = Math.max(20, Math.min(w, h - top) / 2 - 20);
      const cx = w / 2, cy = top + (h - top) / 2;
      // Schmidt net, 10° grid: great circles striking N-S (dips 10..80° east and west) and small circles about
      // the N-S axis; every 30° a touch stronger
      const trace = (vec: (t: number) => [number, number, number]) => {
        g.beginPath();
        for (let k = 0; k <= 48; k++) {
          const [vx, vy, vz] = vec((k / 48) * Math.PI);
          const plunge = Math.asin(Math.max(-1, Math.min(1, -vz))) / rad;
          const [px, py] = proj(Math.atan2(vx, vy) / rad, plunge, R);
          if (k) g.lineTo(cx + px, cy + py);
          else g.moveTo(cx + px, cy + py);
        }
        g.stroke();
      };
      g.lineWidth = 0.7;
      for (let a = 10; a < 90; a += 10) {
        g.strokeStyle = withAlpha(th.grid, a % 30 ? 0.7 : 1);
        const c = Math.cos(a * rad), sn = Math.sin(a * rad);
        // great circles: planes through the N-S line dipping a° east / west
        for (const e of [1, -1]) trace((t) => [e * Math.sin(t) * c, Math.cos(t), -Math.sin(t) * sn]);
        // small circles: cones of half-angle a about the north and the south end of the axis
        for (const n of [1, -1]) trace((t) => [sn * Math.cos(t), n * c, -sn * Math.sin(t)]);
      }
      g.strokeStyle = th.grid;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(cx - R, cy);
      g.lineTo(cx + R, cy);
      g.moveTo(cx, cy - R);
      g.lineTo(cx, cy + R);
      g.stroke();
      g.strokeStyle = th.axis;
      g.beginPath();
      g.arc(cx, cy, R, 0, Math.PI * 2);
      g.stroke();
      g.font = FONT_B;
      g.fillStyle = th.ink2;
      g.textAlign = 'center';
      g.textBaseline = 'bottom';
      g.fillText('N', cx, cy - R - 3);
      // density bands under the poles, in the ink's greys so the sets keep their colours
      if (dBands.length) {
        g.save();
        g.beginPath();
        g.arc(cx, cy, R, 0, Math.PI * 2);
        g.clip();
        const toX = (i: number) => cx + (-1 + (2 * i) / (N - 1)) * R, toY = (j: number) => cy + (-1 + (2 * j) / (N - 1)) * R;
        // d3-contour puts sample i at x = i + 0.5
        dBands.forEach((band, li) => {
          g.beginPath();
          for (const poly of band.coordinates)
            for (const ring of poly) ring.forEach(([x, y], k) => (k ? g.lineTo(toX(x - 0.5), toY(y - 0.5)) : g.moveTo(toX(x - 0.5), toY(y - 0.5))));
          g.fillStyle = withAlpha(th.ink3, (th.mode === 'dark' ? 0.12 : 0.08) + 0.05 * li);
          g.fill('evenodd');
          g.strokeStyle = withAlpha(th.ink3, 0.6);
          g.lineWidth = 0.75;
          g.stroke();
        });
        g.restore();
      }
      if (planes && rows.length <= 200) {
        for (const r of rows) {
          const a = dd.data[r], d = dip.data[r];
          const s = a - 90;
          const sv = [Math.sin(s * rad), Math.cos(s * rad), 0];
          const dv = [Math.sin(a * rad) * Math.cos(d * rad), Math.cos(a * rad) * Math.cos(d * rad), -Math.sin(d * rad)];
          const xs: number[] = [], ys: number[] = [];
          for (let k = 0; k <= 60; k++) {
            const t = (k / 60) * Math.PI;
            const v = [Math.cos(t) * sv[0] + Math.sin(t) * dv[0], Math.cos(t) * sv[1] + Math.sin(t) * dv[1], Math.cos(t) * sv[2] + Math.sin(t) * dv[2]];
            const plunge = Math.asin(Math.max(-1, Math.min(1, -v[2]))) / rad;
            const trend = Math.atan2(v[0], v[1]) / rad;
            const [px, py] = proj(trend, plunge, R);
            xs.push(cx + px);
            ys.push(cy + py);
          }
          polyline(g, xs, ys, withAlpha(ctx.marked?.[r] ? th.mark : col.of(r), 0.5), 1);
        }
      }
      for (const r of rows) {
        const [px, py] = proj(dd.data[r] + 180, 90 - dip.data[r], R);
        pts.push(cx + px, cy + py, r);
        if (ctx.marked?.[r]) continue;
        dot(g, cx + px, cy + py, 3, ctx.marked ? withAlpha(col.of(r), 0.35) : col.of(r), th.surface);
      }
      if (ctx.marked) for (let i = 0; i < pts.n; i++) if (ctx.marked[pts.rows[i]]) dot(g, pts.xs[i], pts.ys[i], 3.5, th.mark, th.surface);
      // each set's mean plane as a great circle in its colour, its mean pole a square
      for (const m of means) {
        const s0 = m.dd - 90;
        const sv = [Math.sin(s0 * rad), Math.cos(s0 * rad), 0];
        const dv = [Math.sin(m.dd * rad) * Math.cos(m.dip * rad), Math.cos(m.dd * rad) * Math.cos(m.dip * rad), -Math.sin(m.dip * rad)];
        const xs: number[] = [], ys: number[] = [];
        for (let k = 0; k <= 60; k++) {
          const t = (k / 60) * Math.PI;
          const v = [0, 1, 2].map((q) => Math.cos(t) * sv[q] + Math.sin(t) * dv[q]);
          const [px, py] = proj(Math.atan2(v[0], v[1]) / rad, Math.asin(Math.max(-1, Math.min(1, -v[2]))) / rad, R);
          xs.push(cx + px);
          ys.push(cy + py);
        }
        polyline(g, xs, ys, th.surface, 4);
        polyline(g, xs, ys, m.color, 2);
        const [qx, qy] = proj(m.trend, m.plunge, R);
        g.fillStyle = m.color;
        g.strokeStyle = th.surface;
        g.lineWidth = 1.5;
        g.beginPath();
        g.rect(cx + qx - 4.5, cy + qy - 4.5, 9, 9);
        g.fill();
        g.stroke();
      }
      // density maxima: a cross and the plane they stand for (dip / dip direction)
      g.font = FONT;
      for (const mx of maxima) {
        const x = cx + (-1 + (2 * mx.i) / (N - 1)) * R, y = cy + (-1 + (2 * mx.j) / (N - 1)) * R;
        polyline(g, [x - 5, x + 5], [y, y], th.ink, 1.75);
        polyline(g, [x, x], [y - 5, y + 5], th.ink, 1.75);
        let v = mx.v;
        if (v[2] < 0) v = [-v[0], -v[1], -v[2]];
        const pl = Math.asin(Math.min(1, v[2])) / rad, tr = ((Math.atan2(v[0], v[1]) / rad) + 360) % 360;
        const right = x < cx;
        g.textAlign = right ? 'left' : 'right';
        g.textBaseline = 'middle';
        haloText(g, `${Math.round(90 - pl)}/${String(Math.round((tr + 180) % 360)).padStart(3, '0')}`, x + (right ? 8 : -8), y - 9, th.ink, th.surface);
      }
      drawLegend(g, w, th, legend, col.gradient, 8);
      // the readings in the free corners: mean planes (dip / dip direction) lower left, the density key lower right
      const az3 = (v: number) => String(Math.round(v) % 360).padStart(3, '0');
      const box = { left: 0, top, right: w, bottom: h };
      if (means.length === 1 && cc?.kind !== 'cat') callout(g, th, `Mean plane ${Math.round(means[0].dip)} / ${az3(means[0].dd)}`, 8, h - 8, 'left', 'alphabetic');
      else if (means.length) readings(g, th, box, 'Mean plane, dip / dip dir.', means.map((m) => ({ text: `${m.name}  ${Math.round(m.dip)} / ${az3(m.dd)}`, color: m.color })), 'bl', 0.4);
      if (dBands.length) {
        callout(g, th, `Pole density ${dLevels[0]}–${dLevels[dLevels.length - 1]}σ`, w - 8, h - 22, 'right', 'alphabetic');
        callout(g, th, `every ${dStep}σ · exp. Kamb · n ${fnum(poles.length)}${maxima.length ? ' · + maxima' : ''}`, w - 8, h - 8, 'right', 'alphabetic');
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 8);
      if (i < 0) return null;
      const r = pts.rows[i];
      const lines: [string, string][] = [['Dip direction', `${fnum(dd.data[r])}°`], ['Dip', `${fnum(dip.data[r])}°`]];
      if (cc) lines.push([cc.title, fval(cc, r)]);
      return { x: pts.xs[i], y: pts.ys[i], rows: [r], color: col.of(r), lines, title: 'Pole' };
    },
    pick: (sel) => pts.select(sel),
  };
}

// ================================================================= variogram
function buildVariogram(ctx: PlotCtx): Model {
  const x = ctx.col('x'), y = ctx.col('y'), v = ctx.col('value');
  if (!x || !y || !v) return need('Bind x, y and a value');
  const th = ctx.theme;
  const nl = ctx.opt<number>('lags') ?? 15;
  const all = validRows(ctx.rows, x, y, v);
  // at most 1500 samples (deterministic stride) keeps the pair count near a million
  const stride = Math.max(1, Math.ceil(all.length / 1500));
  const rows = all.filter((_, i) => i % stride === 0);
  let maxD = 0;
  for (let i = 0; i < rows.length; i += Math.max(1, Math.floor(rows.length / 200)))
    for (let j = 0; j < rows.length; j += Math.max(1, Math.floor(rows.length / 200))) maxD = Math.max(maxD, Math.hypot(x.data[rows[i]] - x.data[rows[j]], y.data[rows[i]] - y.data[rows[j]]));
  const maxLag = (ctx.opt<number>('maxlag') || maxD / 2) || 1;
  const lag = maxLag / nl;
  const gs = new Float64Array(nl), ns = new Float64Array(nl), ds = new Float64Array(nl);
  for (let i = 0; i < rows.length; i++) {
    const xi = x.data[rows[i]], yi = y.data[rows[i]], vi = v.data[rows[i]];
    for (let j = i + 1; j < rows.length; j++) {
      const d = Math.hypot(xi - x.data[rows[j]], yi - y.data[rows[j]]);
      const k = Math.floor(d / lag);
      if (k >= nl) continue;
      const dv = vi - v.data[rows[j]];
      gs[k] += dv * dv;
      ns[k]++;
      ds[k] += d;
    }
  }
  const exp = Array.from({ length: nl }, (_, k) => ({ h: ns[k] ? ds[k] / ns[k] : (k + 0.5) * lag, g: ns[k] ? gs[k] / (2 * ns[k]) : Number.NaN, n: ns[k] })).filter((e) => e.n > 0);
  // spherical model by grid search: nugget, sill, range
  const sph = (h: number, c0: number, c: number, a: number) => (h >= a ? c0 + c : c0 + c * (1.5 * (h / a) - 0.5 * (h / a) ** 3));
  let best = { c0: 0, c: 1, a: maxLag / 2, err: Infinity };
  const gmax = Math.max(...exp.map((e) => e.g));
  for (let ia = 1; ia <= 30; ia++)
    for (let ic = 0; ic <= 10; ic++) {
      const a = (maxLag * ia) / 30, c0 = (gmax * ic) / 20;
      // best sill for this nugget and range by weighted least squares
      let num = 0, den = 0;
      for (const e of exp) {
        const f = e.h >= a ? 1 : 1.5 * (e.h / a) - 0.5 * (e.h / a) ** 3;
        num += e.n * f * (e.g - c0);
        den += e.n * f * f;
      }
      const c = den ? Math.max(0, num / den) : 0;
      let err = 0;
      for (const e of exp) err += e.n * (e.g - sph(e.h, c0, c, a)) ** 2;
      if (err < best.err) best = { c0, c, a, err };
    }
  const c0 = catColor(th, 0), c1 = catColor(th, 1);
  const pts = new Points(exp.length);
  const nMax = Math.max(1, ...exp.map((e) => e.n));
  return {
    draw(g, w, h) {
      pts.reset();
      if (!exp.length) return message(g, w, h, th, 'Too few samples');
      const f = frame(g, w, h, th, {
        x: { domain: [0, maxLag], label: `Lag distance${x.unit ? ` (${x.unit})` : ''}` },
        y: { domain: [0, Math.max(gmax, best.c0 + best.c) * 1.1], label: `Semivariance of ${midTitle(v)}` },
        legend: [{ label: 'Experimental (size: pairs)', color: c0 }, { label: 'Spherical model', color: c1, kind: 'line' }],
      });
      const xs = Array.from({ length: 80 }, (_, i) => (maxLag * i) / 79);
      const sill = best.c0 + best.c, ys = f.sy(sill), xr = f.sx(best.a);
      // the model's three numbers where they are: the sill line, the range drop, the nugget at the origin
      polyline(g, [f.sx(0), f.sx(maxLag)], [ys, ys], th.ink3, 1, [4, 4]);
      if (best.a < maxLag * 0.999) polyline(g, [xr, xr], [ys, f.bottom], th.ink3, 1, [4, 4]);
      polyline(g, xs.map((h2) => f.sx(h2)), xs.map((h2) => f.sy(sph(h2, best.c0, best.c, best.a))), c1, 2);
      callout(g, th, `Sill ${fnum(sill)}`, f.left + 6, ys - 9);
      if (best.a < maxLag * 0.999) callout(g, th, `Range ${fnum(best.a)}`, xr + 5, f.bottom - 9);
      // still rising at the last lag: the range is beyond the lags (or there is a trend)
      else callout(g, th, `Range ≥ ${fnum(best.a)}`, f.right - 6, ys + 12, 'right');
      if (best.c0 > 0) {
        dot(g, f.sx(0), f.sy(best.c0), 3.5, c1, th.surface);
        callout(g, th, `Nugget ${fnum(best.c0)}`, f.sx(0) + 8, f.sy(best.c0) + 10);
      }
      for (const e of exp) {
        const px = f.sx(e.h), py = f.sy(e.g);
        pts.push(px, py, 0);
        dot(g, px, py, 3 + 4 * Math.sqrt(e.n / nMax), c0, th.surface);
      }
    },
    hit(px, py) {
      const i = pts.nearest(px, py, 12);
      if (i < 0) return null;
      const e = exp[i];
      return { x: pts.xs[i], y: pts.ys[i], title: `Lag ${fnum(e.h)}`, color: c0, lines: [['γ', fnum(e.g)], ['Pairs', fnum(e.n)], ['Model', fnum(sph(e.h, best.c0, best.c, best.a))]] };
    },
  };
}

// ================================================================= 3D scatter
function buildScatter3D(ctx: PlotCtx): Model {
  return buildScene3D({ ...ctx, second: null as Side | null, opt: <T,>(k: string) => (k === 'normalize' ? (true as T) : ctx.opt<T>(k)) });
}

export const GRID_ROLES = { label: 'Surface (grid)', grid: true, roles: [{ key: 'x', label: 'X', kind: 'num' as const, required: true }, { key: 'y', label: 'Y', kind: 'num' as const, required: true }, { key: 'value', label: 'Value', kind: 'num' as const, required: true }] };
const MAP_OPTS = [
  { key: 'contours', label: 'Contours', type: 'bool' as const, default: true },
  { key: 'interval', label: 'Contour interval (0: auto)', type: 'number' as const, default: 0, min: 0 },
];

export const SPATIAL: PlotDef[] = [
  {
    id: 'map', name: 'Map', group: 'spatial', glyph: 'map', blurb: 'Wells or paths over a gridded surface with contours; pan, zoom, lasso',
    roles: [
      { key: 'x', label: 'X / easting', kind: 'num', required: true }, { key: 'y', label: 'Y / northing', kind: 'num', required: true },
      { key: 'color', label: 'Colour', kind: 'any' }, { key: 'size', label: 'Size', kind: 'num' }, { key: 'label', label: 'Label', kind: 'cat' },
      { key: 'path', label: 'Connect as paths by', kind: 'cat' }, { key: 'symbol', label: 'Well type (symbol)', kind: 'cat' },
    ],
    second: GRID_ROLES,
    options: MAP_OPTS,
    interaction: 'map',
    sample: { dataset: 'wells', bind: { x: 'x', y: 'y', symbol: 'type', label: 'well' }, dataset2: 'surfaces', bind2: { x: 'x', y: 'y', value: 'top_res' } },
    build: buildMap,
  },
  {
    id: 'contour', name: 'Contour map', group: 'spatial', glyph: 'contour', blurb: 'Filled contour bands of a gridded property',
    roles: [{ key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'value', label: 'Value', kind: 'num', required: true }],
    options: [{ key: 'interval', label: 'Interval (0: auto)', type: 'number', default: 0, min: 0 }],
    interaction: 'map', sample: { dataset: 'surfaces', bind: { x: 'x', y: 'y', value: 'net_pay' } }, build: buildContour,
  },
  {
    id: 'scene3d', name: '3D scene', group: 'spatial', glyph: 'cube', blurb: 'Well paths and a surface mesh; drag to orbit, Shift-drag to mark',
    roles: [
      { key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'z', label: 'Z / depth', kind: 'num', required: true },
      { key: 'path', label: 'Path by', kind: 'cat' }, { key: 'color', label: 'Colour', kind: 'any' }, { key: 'symbol', label: 'Well type (symbol)', kind: 'cat' },
    ],
    second: { label: 'Surface (grid)', grid: true, roles: [{ key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'z', label: 'Z / depth', kind: 'num', required: true }, { key: 'color', label: 'Colour by', kind: 'num' }] },
    options: [{ key: 'vex', label: 'Vertical exaggeration', type: 'number', default: 5, min: 1, max: 50, step: 1 }, { key: 'depth', label: 'Z is depth (down)', type: 'bool', default: true }],
    interaction: 'orbit',
    sample: { dataset: 'trajectories', bind: { x: 'x', y: 'y', z: 'tvdss', path: 'well', symbol: 'type' }, dataset2: 'surfaces', bind2: { x: 'x', y: 'y', z: 'top_res', color: 'top_res' } },
    build: buildScene3D,
  },
  {
    id: 'scatter3d', name: '3D scatter', group: 'spatial', glyph: 'cloud', blurb: 'Three measures as a rotatable point cloud',
    roles: [{ key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'z', label: 'Z', kind: 'num', required: true }, { key: 'color', label: 'Colour', kind: 'any' }],
    options: [{ key: 'vex', label: 'Z stretch', type: 'number', default: 1, min: 0.1, max: 10, step: 0.1 }, { key: 'depth', label: 'Z points down', type: 'bool', default: false }],
    interaction: 'orbit', sample: { dataset: 'logs', bind: { x: 'NPHI', y: 'RHOB', z: 'GR', color: 'facies' } }, build: buildScatter3D,
  },
  {
    id: 'rose', name: 'Rose diagram', group: 'spatial', glyph: 'rose', blurb: 'Azimuth frequency: fractures, well azimuths, palaeocurrents',
    roles: [{ key: 'azimuth', label: 'Azimuth', kind: 'num', required: true }, { key: 'color', label: 'Stack by', kind: 'cat' }],
    options: [{ key: 'bins', label: 'Sectors', type: 'number', default: 36, min: 4, max: 72, step: 1 }, { key: 'bidirectional', label: 'Bidirectional (strikes)', type: 'bool', default: false }],
    interaction: 'none', sample: { dataset: 'fractures', bind: { azimuth: 'dip_azimuth', color: 'type' } }, build: buildRose,
  },
  {
    id: 'stereonet', name: 'Stereonet', group: 'spatial', glyph: 'stereonet', blurb: 'Poles to planes, lower hemisphere equal area',
    roles: [{ key: 'azimuth', label: 'Dip direction', kind: 'num', required: true }, { key: 'dip', label: 'Dip', kind: 'num', required: true }, { key: 'color', label: 'Colour', kind: 'any' }],
    options: [
      { key: 'planes', label: 'Great circles (≤ 200)', type: 'bool', default: false },
      { key: 'density', label: 'Pole density contours (Kamb, 30+ poles)', type: 'bool', default: true },
    ],
    interaction: 'xy', sample: { dataset: 'fractures', bind: { azimuth: 'dip_azimuth', dip: 'dip', color: 'type' } }, build: buildStereonet,
  },
  {
    id: 'variogram', name: 'Variogram', group: 'spatial', glyph: 'variogram', blurb: 'Experimental semivariogram with a spherical model',
    roles: [{ key: 'x', label: 'X', kind: 'num', required: true }, { key: 'y', label: 'Y', kind: 'num', required: true }, { key: 'value', label: 'Value', kind: 'num', required: true }],
    options: [{ key: 'lags', label: 'Lags', type: 'number', default: 15, min: 4, max: 60, step: 1 }, { key: 'maxlag', label: 'Max lag (0: auto)', type: 'number', default: 0, min: 0 }],
    interaction: 'none', sample: { dataset: 'surfaces', bind: { x: 'x', y: 'y', value: 'porosity' } }, build: buildVariogram,
  },
];
