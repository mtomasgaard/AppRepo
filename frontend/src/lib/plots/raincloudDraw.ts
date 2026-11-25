/**
 * Raincloud plot drawn on a 2D canvas - one function used for the screen and for the PNG export,
 * so the saved image is exactly what the user sees.
 *
 * Per group row, top to bottom: the "cloud" (kernel density as a half-violin above the row
 * baseline), a slim box on the baseline (P25-P75, gap at the median, whiskers P10-P90, mean
 * dot) and the "rain" (a subsample of raw values, vertical position from a fixed jitter).
 * Visual weight: cloud first (wash + 2px outline), box second (small but solid), rain as
 * texture (small translucent dots). While a marking exists (rows carry `flags`) the marked
 * rain keeps its colour at full strength and the rest recedes.
 */
import type { RaincloudBlock } from '$lib/api/types.stats';
import type { ChartTheme } from '$lib/charts/colors';
import { withAlpha } from '$lib/charts/colors';
import { fmt } from '$lib/charts/fmt';
import type { Scale } from './scale';

export interface RcRow {
  key: string;
  label: string;
  color: string;
  /** label in bold (the highlighted well's row) */
  strong: boolean;
  well?: string;
  block: RaincloudBlock;
  /** per rain point: 1 = marked (linked views); null / absent = nothing is marked */
  flags?: Uint8Array | null;
}

export interface RcModel {
  rows: RcRow[];
  grid: Float32Array;
  log: boolean;
  axisLabel: string;
  mode: 'raincloud' | 'box';
  rain: boolean;
  scaling: 'height' | 'area';
  /** index into the result's wells of the highlighted well, -1 = none */
  hlWell: number;
}

export interface RowGeom {
  top: number;
  height: number;
  base: number;
  cloudH: number;
  rainTop: number;
  rainH: number;
}

export interface RcLayout {
  width: number;
  height: number;
  gutter: number;
  right: number;
  plotTop: number;
  plotBottom: number;
  rows: RowGeom[];
}

const AXIS_H = 44;

/** Row geometry: generous spacing that tightens a little as groups are added. */
export function layoutRows(model: RcModel, width: number, top = 6, compact = false): RcLayout {
  const n = model.rows.length;
  const rows: RowGeom[] = [];
  let y = top;
  for (let i = 0; i < n; i++) {
    if (model.mode === 'box') {
      const h = 30;
      rows.push({ top: y, height: h, base: y + h / 2, cloudH: 0, rainTop: 0, rainH: 0 });
      y += h;
      continue;
    }
    const cloudH = n <= 2 ? 78 : n <= 4 ? 60 : n <= 6 ? 48 : 40;
    const rainH = model.rain ? (n <= 4 ? 26 : 22) : 0;
    const padTop = 10;
    const padBottom = model.rain ? 16 : 14;
    const base = y + padTop + cloudH + 6;
    const rainTop = base + 9;
    const h = padTop + cloudH + 6 + 9 + rainH + padBottom;
    rows.push({ top: y, height: h, base, cloudH, rainTop, rainH });
    y += h;
  }
  return { width, height: y + AXIS_H, gutter: compact ? 96 : 150, right: model.mode === 'box' ? 54 : 18, plotTop: top, plotBottom: y, rows };
}

function truncate(ctx: CanvasRenderingContext2D, s: string, w: number): string {
  if (ctx.measureText(s).width <= w) return s;
  let t = s;
  while (t.length > 1 && ctx.measureText(t + '…').width > w) t = t.slice(0, -1);
  return t + '…';
}

/** Screen positions of every rain dot, per row (for hit testing). */
export interface RainHits {
  x: Float32Array[];
  y: Float32Array[];
}

export function drawRaincloud(
  ctx: CanvasRenderingContext2D,
  model: RcModel,
  lay: RcLayout,
  x: Scale,
  t: ChartTheme,
  originY = 0,
): RainHits {
  const font = (px: number, weight = 400) => `${weight} ${px}px ${t.fontFamily}`;
  const x0 = x.range[0];
  const x1 = x.range[1];
  const yTop = originY + lay.plotTop;
  const yBot = originY + lay.plotBottom;

  // grid + axis
  ctx.lineWidth = 1;
  ctx.strokeStyle = t.grid;
  for (const v of x.ticks) {
    const px = Math.round(x(v)) + 0.5;
    if (!Number.isFinite(px)) continue;
    ctx.beginPath();
    ctx.moveTo(px, yTop);
    ctx.lineTo(px, yBot);
    ctx.stroke();
  }
  ctx.strokeStyle = t.axis;
  ctx.beginPath();
  ctx.moveTo(x0, Math.round(yBot) + 0.5);
  ctx.lineTo(x1, Math.round(yBot) + 0.5);
  ctx.stroke();
  ctx.fillStyle = t.ink2;
  ctx.font = font(11);
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  for (const v of x.ticks) {
    const px = x(v);
    if (Number.isFinite(px)) ctx.fillText(x.format(v), px, yBot + 6);
  }
  ctx.font = font(12);
  ctx.fillText(model.axisLabel, (x0 + x1) / 2, yBot + 24);
  if (model.mode === 'box') {
    ctx.textAlign = 'right';
    ctx.font = font(11);
    ctx.fillText('n', lay.width - 2, yBot + 6);
  }

  const maxAll = Math.max(1e-12, ...model.rows.map((r) => r.block.densityMax ?? 0));
  const hits: RainHits = { x: [], y: [] };
  const gx = model.grid;
  const gpx = new Float32Array(gx.length);
  for (let k = 0; k < gx.length; k++) gpx[k] = x(gx[k]);

  model.rows.forEach((r, i) => {
    const g = lay.rows[i];
    const base = originY + g.base;
    const s = r.block.stats;

    // separator between rows (hairline, quiet)
    if (i > 0 && model.mode === 'raincloud') {
      ctx.strokeStyle = t.grid;
      ctx.beginPath();
      ctx.moveTo(8, Math.round(originY + g.top) + 0.5);
      ctx.lineTo(lay.width, Math.round(originY + g.top) + 0.5);
      ctx.stroke();
    }

    // ---- cloud
    const dens = r.block.density;
    if (model.mode === 'raincloud' && dens && r.block.densityMax) {
      const scale = model.scaling === 'height' ? r.block.densityMax : maxAll;
      // trim the near-zero tails so a cloud ends where its data end (no flat line along the axis)
      const floor = r.block.densityMax * 0.004;
      let k0 = 0;
      let k1 = dens.length - 1;
      while (k0 < k1 && dens[k0] < floor) k0++;
      while (k1 > k0 && dens[k1] < floor) k1--;
      const cb = base - 6; // cloud sits just above the box
      ctx.beginPath();
      let started = false;
      let firstX = 0;
      let lastX = 0;
      for (let k = k0; k <= k1; k++) {
        const px = gpx[k];
        if (!Number.isFinite(px)) continue;
        const py = cb - (dens[k] / scale) * g.cloudH;
        if (!started) {
          ctx.moveTo(px, cb);
          ctx.lineTo(px, py);
          firstX = px;
          started = true;
        } else ctx.lineTo(px, py);
        lastX = px;
      }
      if (started) {
        ctx.lineTo(lastX, cb);
        ctx.closePath();
        ctx.fillStyle = withAlpha(r.color, t.mode === 'dark' ? 0.2 : 0.15);
        ctx.fill();
        // outline only along the density curve, not the flat base
        ctx.beginPath();
        let pen = false;
        for (let k = k0; k <= k1; k++) {
          const px = gpx[k];
          if (!Number.isFinite(px)) continue;
          const py = cb - (dens[k] / scale) * g.cloudH;
          if (pen) ctx.lineTo(px, py);
          else ctx.moveTo(px, py);
          pen = true;
        }
        ctx.strokeStyle = r.color;
        ctx.lineWidth = 2;
        ctx.lineJoin = 'round';
        ctx.stroke();
        ctx.lineWidth = 1;
        ctx.strokeStyle = withAlpha(r.color, 0.5);
        ctx.beginPath();
        ctx.moveTo(firstX, Math.round(cb) + 0.5);
        ctx.lineTo(lastX, Math.round(cb) + 0.5);
        ctx.stroke();
      }
    }

    // ---- rain
    const hx = new Float32Array(0);
    hits.x.push(hx);
    hits.y.push(hx);
    if (model.mode === 'raincloud' && model.rain) {
      const p = r.block.points;
      const n = p.value.length;
      const px = new Float32Array(n);
      const py = new Float32Array(n);
      for (let k = 0; k < n; k++) {
        px[k] = x(p.value[k]);
        py[k] = originY + g.rainTop + p.jitter[k] * g.rainH;
      }
      hits.x[i] = px;
      hits.y[i] = py;
      const hl = model.hlWell;
      const mk = r.flags ?? null;
      ctx.fillStyle = r.color;
      ctx.globalAlpha = mk ? 0.16 : hl >= 0 ? 0.22 : 0.45;
      ctx.beginPath();
      for (let k = 0; k < n; k++) {
        if (p.well[k] === hl || (mk && mk[k]) || !Number.isFinite(px[k])) continue;
        ctx.moveTo(px[k] + 1.7, py[k]);
        ctx.arc(px[k], py[k], 1.7, 0, Math.PI * 2);
      }
      ctx.fill();
      if (mk) {
        ctx.globalAlpha = 0.95;
        ctx.beginPath();
        for (let k = 0; k < n; k++) {
          if (!mk[k] || p.well[k] === hl || !Number.isFinite(px[k])) continue;
          ctx.moveTo(px[k] + 2.2, py[k]);
          ctx.arc(px[k], py[k], 2.2, 0, Math.PI * 2);
        }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (hl >= 0) {
        ctx.fillStyle = t.highlight;
        for (const pass of mk ? [0, 1] : [1]) {
          ctx.globalAlpha = mk && pass === 0 ? 0.3 : 0.8;
          ctx.beginPath();
          for (let k = 0; k < n; k++) {
            if (p.well[k] !== hl || !Number.isFinite(px[k]) || (mk && mk[k] !== pass)) continue;
            ctx.moveTo(px[k] + 2, py[k]);
            ctx.arc(px[k], py[k], 2, 0, Math.PI * 2);
          }
          ctx.fill();
        }
        ctx.globalAlpha = 1;
      }
    }

    // ---- box
    const clamp = (v: number | null | undefined) => {
      if (v == null) return null;
      const p = x(v);
      return Number.isFinite(p) ? Math.max(x0, Math.min(x1, p)) : null;
    };
    const a = clamp(s.p10);
    const b = clamp(s.p90);
    const q1 = clamp(s.p25);
    const q3 = clamp(s.p75);
    const m = clamp(s.p50);
    const mu = clamp(s.mean);
    const bh = model.mode === 'box' ? 14 : 8;
    if (s.n > 0) {
      ctx.strokeStyle = r.color;
      ctx.lineWidth = model.mode === 'box' ? 2 : 1.5;
      if (a != null && b != null) {
        ctx.beginPath();
        ctx.moveTo(a, base);
        ctx.lineTo(b, base);
        const cap = model.mode === 'box' ? 5 : 4;
        ctx.moveTo(a, base - cap);
        ctx.lineTo(a, base + cap);
        ctx.moveTo(b, base - cap);
        ctx.lineTo(b, base + cap);
        ctx.stroke();
      }
      if (q1 != null && q3 != null) {
        ctx.fillStyle = r.color;
        ctx.beginPath();
        ctx.roundRect(q1, base - bh / 2, Math.max(2, q3 - q1), bh, 2);
        ctx.fill();
      }
      if (m != null) {
        ctx.strokeStyle = t.surface;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(m, base - bh / 2 - 1);
        ctx.lineTo(m, base + bh / 2 + 1);
        ctx.stroke();
      }
      if (mu != null) {
        const rr = model.mode === 'box' ? 4 : 3;
        ctx.fillStyle = t.surface;
        ctx.beginPath();
        ctx.arc(mu, base, rr + 2, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = t.ink;
        ctx.beginPath();
        ctx.arc(mu, base, rr, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.lineWidth = 1;
    }

    // ---- labels
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = t.ink;
    ctx.font = font(13, r.strong ? 600 : 400);
    const labelY = model.mode === 'box' ? base + 4 : base - 4;
    ctx.fillText(truncate(ctx, r.label, lay.gutter - 24), 8, labelY);
    ctx.fillStyle = t.ink2;
    ctx.font = font(11);
    if (model.mode === 'raincloud') ctx.fillText(`n = ${fmt.int(s.n)}`, 8, base + 12);
    if (model.mode === 'box') {
      ctx.textAlign = 'right';
      ctx.fillText(fmt.compact(s.n), lay.width - 2, base + 4);
    }
  });
  return hits;
}
