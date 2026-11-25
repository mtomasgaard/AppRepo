/**
 * Map geometry helpers: the world <-> screen transform, coordinate ticks, scale bar,
 * surface rasters, contour lines and label placement.
 *
 * All drawing works in LOCAL world coordinates: projected X/Y minus a project origin
 * (UTM northings ~6.5e6 lose precision in float32 / canvas maths otherwise).
 */
import { colorLUT, type Interpolator } from '$lib/charts/colors';
import type { GridSpec } from '$lib/api/types.spatial';

// ------------------------------------------------------------------ transform
/** Screen = (x0 + s * wx, y0 - s * wy) for local world coordinates (equal aspect, north up). */
export interface View {
  x0: number;
  y0: number;
  s: number;
}

export const toX = (v: View, wx: number) => v.x0 + v.s * wx;
export const toY = (v: View, wy: number) => v.y0 - v.s * wy;
export const fromX = (v: View, sx: number) => (sx - v.x0) / v.s;
export const fromY = (v: View, sy: number) => (v.y0 - sy) / v.s;

export interface Extent {
  xmin: number;
  xmax: number;
  ymin: number;
  ymax: number;
}

/** View that fits `ext` (local coords) into a w x h box at offset (left, top) with padding. */
export function fitView(ext: Extent, left: number, top: number, w: number, h: number, pad = 36): View {
  const ew = Math.max(ext.xmax - ext.xmin, 1);
  const eh = Math.max(ext.ymax - ext.ymin, 1);
  const s = Math.min((w - 2 * pad) / ew, (h - 2 * pad) / eh);
  const cx = left + w / 2;
  const cy = top + h / 2;
  return { s, x0: cx - s * (ext.xmin + ew / 2), y0: cy + s * (ext.ymin + eh / 2) };
}

// ---------------------------------------------------------------------- ticks
/** Nice step (1, 2, 5 x 10^n) close to `raw`. */
export function niceStep(raw: number): number {
  const p = 10 ** Math.floor(Math.log10(raw));
  const f = raw / p;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
}

/**
 * Coordinate tick label: kilometres with one decimal for steps of 100 m and more (nice steps
 * are 1/2/5 x 10^n, so one decimal is exact), whole metres for finer steps.
 */
export function coordLabel(v: number, step: number): string {
  if (step < 100) return `${Math.round(v).toLocaleString('en-US')} m`;
  return `${(v / 1000).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km`;
}

export function ticks(a: number, b: number, step: number): number[] {
  const out: number[] = [];
  for (let v = Math.ceil(a / step) * step; v <= b; v += step) out.push(v);
  return out;
}

/** Scale bar: a nice ground length close to `targetPx` on screen. */
export function scaleBar(s: number, targetPx = 110): { metres: number; px: number; label: string } {
  const metres = niceStep(targetPx / s);
  return { metres, px: metres * s, label: metres >= 1000 ? `${metres / 1000} km` : `${metres} m` };
}

// ---------------------------------------------------------------------- raster
export interface Raster {
  canvas: HTMLCanvasElement;
  /** local-world extent of the image (cell edges) */
  ext: Extent;
}

/**
 * Colour a [ny, nx] grid (row 0 = SOUTH) into an image, upsampled bilinearly so the surface
 * reads smooth. NaN cells stay transparent (the backend's mask is respected); where some of the
 * four neighbours are NaN the nearest valid value is used so masked edges stay crisp.
 *
 * `toT(v)` maps a value to [0, 1] on the colour scale; `alpha(i)` optionally fades cell i.
 */
export function buildRaster(
  values: ArrayLike<number>,
  grid: GridSpec,
  origin: [number, number],
  interp: Interpolator,
  toT: (v: number) => number,
  opts: { bands?: number[] | null; alpha?: ArrayLike<number> | null; maxPx?: number } = {},
): Raster {
  const { nx, ny } = grid;
  const maxPx = opts.maxPx ?? 720;
  const f = Math.max(1, Math.min(6, Math.floor(maxPx / Math.max(nx, ny))));
  const W = nx * f;
  const H = ny * f;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d')!;
  const img = ctx.createImageData(W, H);
  const lut = colorLUT(interp);
  const bands = opts.bands && opts.bands.length > 1 ? opts.bands : null;
  const alpha = opts.alpha;
  const d = img.data;
  const val = (i: number, j: number) => values[j * nx + i];
  for (let py = 0; py < H; py++) {
    // image row 0 is NORTH
    const gy = ny - 1 - ((py + 0.5) / f - 0.5);
    const j0 = Math.max(0, Math.min(ny - 1, Math.floor(gy)));
    const j1 = Math.min(ny - 1, j0 + 1);
    const ty = Math.max(0, Math.min(1, gy - j0));
    for (let px = 0; px < W; px++) {
      const gx = (px + 0.5) / f - 0.5;
      const i0 = Math.max(0, Math.min(nx - 1, Math.floor(gx)));
      const i1 = Math.min(nx - 1, i0 + 1);
      const tx = Math.max(0, Math.min(1, gx - i0));
      const a = val(i0, j0), b = val(i1, j0), c = val(i0, j1), e = val(i1, j1);
      let v: number;
      let ai = 1;
      if (Number.isFinite(a) && Number.isFinite(b) && Number.isFinite(c) && Number.isFinite(e)) {
        v = (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + e * tx) * ty;
        if (alpha) {
          const fa = alpha[j0 * nx + i0], fb = alpha[j0 * nx + i1], fc = alpha[j1 * nx + i0], fe = alpha[j1 * nx + i1];
          ai = (fa * (1 - tx) + fb * tx) * (1 - ty) + (fc * (1 - tx) + fe * tx) * ty;
        }
      } else {
        const ii = tx < 0.5 ? i0 : i1;
        const jj = ty < 0.5 ? j0 : j1;
        v = val(ii, jj);
        if (alpha) ai = alpha[jj * nx + ii];
      }
      const o = (py * W + px) * 4;
      if (!Number.isFinite(v)) {
        d[o + 3] = 0;
        continue;
      }
      if (bands) v = bandMid(v, bands);
      const k = Math.round(Math.max(0, Math.min(1, toT(v))) * 255) * 4;
      d[o] = lut[k];
      d[o + 1] = lut[k + 1];
      d[o + 2] = lut[k + 2];
      d[o + 3] = Math.round(lut[k + 3] * (Number.isFinite(ai) ? ai : 1));
    }
  }
  ctx.putImageData(img, 0, 0);
  const ext = {
    xmin: grid.x0 - grid.dx / 2 - origin[0],
    xmax: grid.x0 + (nx - 0.5) * grid.dx - origin[0],
    ymin: grid.y0 - grid.dy / 2 - origin[1],
    ymax: grid.y0 + (ny - 0.5) * grid.dy - origin[1],
  };
  return { canvas, ext };
}

/** Value at the middle of the contour band holding v (bands = ascending thresholds). */
function bandMid(v: number, t: number[]): number {
  if (v < t[0]) return t[0] - (t[1] - t[0]) / 2;
  for (let k = 0; k < t.length - 1; k++) if (v < t[k + 1]) return (t[k] + t[k + 1]) / 2;
  const n = t.length;
  return t[n - 1] + (t[n - 1] - t[n - 2]) / 2;
}

/** Bilinear value of the grid at a local-world point (NaN outside / masked). */
export function sampleGrid(values: ArrayLike<number>, grid: GridSpec, origin: [number, number], wx: number, wy: number): number {
  const gx = (wx + origin[0] - grid.x0) / grid.dx;
  const gy = (wy + origin[1] - grid.y0) / grid.dy;
  if (gx < -0.5 || gy < -0.5 || gx > grid.nx - 0.5 || gy > grid.ny - 0.5) return NaN;
  const i = Math.max(0, Math.min(grid.nx - 1, Math.round(gx)));
  const j = Math.max(0, Math.min(grid.ny - 1, Math.round(gy)));
  return values[j * grid.nx + i];
}

// -------------------------------------------------------------------- contours
/**
 * Contour line segments by marching squares on the cell-centre lattice, in local world
 * coordinates [x1, y1, x2, y2, ...]. Squares with a NaN corner are skipped, so lines stop at
 * the mask instead of tracing it.
 */
export function contourSegments(values: ArrayLike<number>, grid: GridSpec, origin: [number, number], level: number): Float64Array {
  const { nx, ny, dx, dy } = grid;
  const ox = grid.x0 - origin[0];
  const oy = grid.y0 - origin[1];
  const out: number[] = [];
  const lerp = (a: number, b: number) => (level - a) / (b - a);
  for (let j = 0; j < ny - 1; j++) {
    for (let i = 0; i < nx - 1; i++) {
      const a = values[j * nx + i]; // SW
      const b = values[j * nx + i + 1]; // SE
      const c = values[(j + 1) * nx + i + 1]; // NE
      const d = values[(j + 1) * nx + i]; // NW
      if (!(Number.isFinite(a) && Number.isFinite(b) && Number.isFinite(c) && Number.isFinite(d))) continue;
      const code = (a >= level ? 1 : 0) | (b >= level ? 2 : 0) | (c >= level ? 4 : 0) | (d >= level ? 8 : 0);
      if (code === 0 || code === 15) continue;
      const x = ox + i * dx;
      const y = oy + j * dy;
      // edge crossing points: S (a-b), E (b-c), N (d-c), W (a-d)
      const S = () => [x + lerp(a, b) * dx, y];
      const E = () => [x + dx, y + lerp(b, c) * dy];
      const N = () => [x + lerp(d, c) * dx, y + dy];
      const Wp = () => [x, y + lerp(a, d) * dy];
      const seg = (p: number[], q: number[]) => out.push(p[0], p[1], q[0], q[1]);
      switch (code) {
        case 1: case 14: seg(S(), Wp()); break;
        case 2: case 13: seg(S(), E()); break;
        case 3: case 12: seg(Wp(), E()); break;
        case 4: case 11: seg(E(), N()); break;
        case 6: case 9: seg(S(), N()); break;
        case 7: case 8: seg(Wp(), N()); break;
        case 5: case 10: {
          const centre = (a + b + c + d) / 4 >= level;
          if ((code === 5) === centre) { seg(S(), E()); seg(Wp(), N()); }
          else { seg(S(), Wp()); seg(E(), N()); }
          break;
        }
      }
    }
  }
  return Float64Array.from(out);
}

// ---------------------------------------------------------------------- labels
export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface LabelItem {
  id: string;
  /** anchor (marker centre), screen px */
  x: number;
  y: number;
  /** gap from the anchor (marker radius + spacing) */
  r: number;
  w: number;
  h: number;
  /** higher = placed first */
  priority: number;
}

const overlaps = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * Greedy label placement: highest priority first, four candidate positions around the
 * anchor (right, left, above, below); a label that fits nowhere is hidden (still reachable
 * by hover) rather than drawn over another one.
 */
export function placeLabels(items: LabelItem[], obstacles: Box[], bounds: Box): Map<string, Box> {
  const placed: Box[] = [];
  const out = new Map<string, Box>();
  const sorted = [...items].sort((a, b) => b.priority - a.priority);
  for (const it of sorted) {
    const cands: Box[] = [
      { x: it.x + it.r, y: it.y - it.h / 2, w: it.w, h: it.h },
      { x: it.x - it.r - it.w, y: it.y - it.h / 2, w: it.w, h: it.h },
      { x: it.x - it.w / 2, y: it.y - it.r - it.h, w: it.w, h: it.h },
      { x: it.x - it.w / 2, y: it.y + it.r, w: it.w, h: it.h },
    ];
    for (const c of cands) {
      if (c.x < bounds.x || c.y < bounds.y || c.x + c.w > bounds.x + bounds.w || c.y + c.h > bounds.y + bounds.h) continue;
      if (placed.some((p) => overlaps(p, c)) || obstacles.some((o) => overlaps(o, c))) continue;
      placed.push(c);
      out.set(it.id, c);
      break;
    }
  }
  return out;
}

/** Distance from point p to segment ab (screen px). */
export function segDist(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const l2 = dx * dx + dy * dy;
  let t = l2 ? ((px - ax) * dx + (py - ay) * dy) / l2 : 0;
  t = Math.max(0, Math.min(1, t));
  const qx = ax + t * dx - px;
  const qy = ay + t * dy - py;
  return Math.sqrt(qx * qx + qy * qy);
}

/** Point-in-polygon (ray casting) for a quad given as 8 numbers. */
export function inQuad(q: ArrayLike<number>, o: number, x: number, y: number): boolean {
  let inside = false;
  for (let a = 0, b = 3; a < 4; b = a++) {
    const xa = q[o + 2 * a], ya = q[o + 2 * a + 1], xb = q[o + 2 * b], yb = q[o + 2 * b + 1];
    if (ya > y !== yb > y && x < ((xb - xa) * (y - ya)) / (yb - ya) + xa) inside = !inside;
  }
  return inside;
}
