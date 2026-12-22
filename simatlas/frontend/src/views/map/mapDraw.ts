/**
 * Map rendering helpers (Canvas 2D, no GPU needed).
 *
 * Grid columns are quads of their four pillars (local coordinates = world - origin). Two paths:
 *  - regular lattice (`affine`): the layer is an nx x ny image drawn under one affine transform:
 *    one drawImage per frame, fast enough to play through time at 60 fps;
 *  - general corner-point: quads filled per colour bin (64 Path2D objects in local coordinates,
 *    built once per data change; a frame only re-fills them under the view transform).
 */
import { categoricalRgb } from '$lib/charts/colors';

export interface View {
  cx: number; // local x at the canvas centre
  cy: number;
  s: number; // px per metre
  w: number;
  h: number;
}

export const toScreen = (v: View, x: number, y: number): [number, number] => [(x - v.cx) * v.s + v.w / 2, v.h / 2 - (y - v.cy) * v.s];
export const toLocal = (v: View, sx: number, sy: number): [number, number] => [(sx - v.w / 2) / v.s + v.cx, (v.h / 2 - sy) / v.s + v.cy];

export interface ColorSpec {
  lut: Uint8Array;
  lo: number;
  hi: number;
  integer: boolean;
}

function rgbOf(v: number, c: ColorSpec): [number, number, number] {
  if (c.integer) return categoricalRgb(v);
  const t = (v - c.lo) / (c.hi - c.lo || 1);
  const i = Math.max(0, Math.min(255, Math.round(t * 255))) * 3;
  return [c.lut[i], c.lut[i + 1], c.lut[i + 2]];
}

/** nx x ny image of the values (transparent where NaN). */
export function valueImage(values: Float32Array, nx: number, ny: number, c: ColorSpec): HTMLCanvasElement {
  const cv = document.createElement('canvas');
  cv.width = nx;
  cv.height = ny;
  const ctx = cv.getContext('2d')!;
  const img = ctx.createImageData(nx, ny);
  const d = img.data;
  const span = c.hi - c.lo || 1;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const v = values[j * nx + i];
      const o = (j * nx + i) * 4;
      if (!Number.isFinite(v)) {
        d[o + 3] = 0;
        continue;
      }
      if (c.integer) {
        const [r, g, b] = categoricalRgb(v);
        d[o] = r;
        d[o + 1] = g;
        d[o + 2] = b;
      } else {
        const t = (v - c.lo) / span;
        const li = Math.max(0, Math.min(255, Math.round(t * 255))) * 3;
        d[o] = c.lut[li];
        d[o + 1] = c.lut[li + 1];
        d[o + 2] = c.lut[li + 2];
      }
      d[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return cv;
}

/** Affine (local): p(i, j) = o + i a + j b. Set ctx to draw an nx x ny image there under view v. */
export function setAffine(ctx: CanvasRenderingContext2D, v: View, aff: number[], dpr: number) {
  const [ox, oy, ax, ay, bx, by] = aff;
  const s = v.s * dpr;
  ctx.setTransform(s * ax, -s * ay, s * bx, -s * by, ((ox - v.cx) * v.s + v.w / 2) * dpr, (v.h / 2 - (oy - v.cy) * v.s) * dpr);
}

const NBIN = 64;

/** Colour-binned quad paths in local coordinates for a general (non-lattice) grid. */
export function quadPaths(values: Float32Array, pillars: Float32Array, nx: number, ny: number, c: ColorSpec) {
  const paths = new Map<string, Path2D>();
  const P = (i: number, j: number) => (j * (nx + 1) + i) * 2;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const v = values[j * nx + i];
      if (!Number.isFinite(v)) continue;
      let key: string;
      if (c.integer) key = `rgb(${categoricalRgb(v).join(',')})`;
      else {
        const t = (v - c.lo) / (c.hi - c.lo || 1);
        const b = Math.max(0, Math.min(NBIN - 1, Math.floor(t * NBIN)));
        const [r, g, bl] = rgbOf(c.lo + ((b + 0.5) / NBIN) * (c.hi - c.lo), c);
        key = `rgb(${r},${g},${bl})`;
      }
      let p = paths.get(key);
      if (!p) paths.set(key, (p = new Path2D()));
      const a = P(i, j);
      const b2 = P(i + 1, j);
      const c2 = P(i + 1, j + 1);
      const d = P(i, j + 1);
      p.moveTo(pillars[a], pillars[a + 1]);
      p.lineTo(pillars[b2], pillars[b2 + 1]);
      p.lineTo(pillars[c2], pillars[c2 + 1]);
      p.lineTo(pillars[d], pillars[d + 1]);
      p.closePath();
    }
  }
  return paths;
}

/** View transform for paths in local coordinates. */
export function setLocal(ctx: CanvasRenderingContext2D, v: View, dpr: number) {
  const s = v.s * dpr;
  ctx.setTransform(s, 0, 0, -s, (v.w / 2 - v.cx * v.s) * dpr, (v.h / 2 + v.cy * v.s) * dpr);
}

/** Column (i, j) under a local point: lattice inverse, or a search near the guess for general grids. */
export function locate(x: number, y: number, pillars: Float32Array, nx: number, ny: number, aff: number[] | null): [number, number] | null {
  if (aff) {
    const [ox, oy, ax, ay, bx, by] = aff;
    const det = ax * by - ay * bx;
    if (Math.abs(det) < 1e-12) return null;
    const dx = x - ox;
    const dy = y - oy;
    const u = (dx * by - dy * bx) / det;
    const w = (ax * dy - ay * dx) / det;
    const i = Math.floor(u);
    const j = Math.floor(w);
    return i >= 0 && j >= 0 && i < nx && j < ny ? [i, j] : null;
  }
  // general: nearest pillar by coarse scan, then point-in-quad around it
  let best = -1;
  let bd = Infinity;
  const stride = Math.max(1, Math.floor(Math.sqrt((nx * ny) / 4000)));
  for (let j = 0; j <= ny; j += stride)
    for (let i = 0; i <= nx; i += stride) {
      const o = (j * (nx + 1) + i) * 2;
      const d = (pillars[o] - x) ** 2 + (pillars[o + 1] - y) ** 2;
      if (d < bd) (bd = d), (best = j * (nx + 1) + i);
    }
  if (best < 0) return null;
  const bi = best % (nx + 1);
  const bj = Math.floor(best / (nx + 1));
  const r = stride + 2;
  for (let j = Math.max(0, bj - r); j < Math.min(ny, bj + r); j++)
    for (let i = Math.max(0, bi - r); i < Math.min(nx, bi + r); i++) {
      if (inQuad(x, y, pillars, nx, i, j)) return [i, j];
    }
  return null;
}

function inQuad(x: number, y: number, p: Float32Array, nx: number, i: number, j: number): boolean {
  const idx = [(j * (nx + 1) + i) * 2, (j * (nx + 1) + i + 1) * 2, ((j + 1) * (nx + 1) + i + 1) * 2, ((j + 1) * (nx + 1) + i) * 2];
  let inside = false;
  for (let a = 0, b = 3; a < 4; b = a++) {
    const xa = p[idx[a]];
    const ya = p[idx[a] + 1];
    const xb = p[idx[b]];
    const yb = p[idx[b] + 1];
    if (ya > y !== yb > y && x < ((xb - xa) * (y - ya)) / (yb - ya) + xa) inside = !inside;
  }
  return inside;
}

/** Nice round length for a scale bar about `target` metres long. */
export function niceLength(target: number): number {
  const p = Math.pow(10, Math.floor(Math.log10(target)));
  for (const m of [5, 2, 1]) if (m * p <= target) return m * p;
  return p;
}

export interface LabelAt {
  name: string;
  x: number;
  y: number;
}
/**
 * Names beside their markers, only where they fit: right, left, below, above, else left out.
 * Boxes are relative to the markers, so panning never changes which names show. `sel` wins and is
 * always drawn.
 */
export function placeLabels(pts: { name: string; x: number; y: number; r: number; sel: boolean }[], measure: (t: string) => number): LabelAt[] {
  const HH = 6.5;
  const boxes: [number, number, number, number][] = pts.map((p) => [p.x - p.r - 1, p.y - p.r - 1, p.x + p.r + 1, p.y + p.r + 1]);
  // markers and names by row, so a field with hundreds of wells stays cheap to lay out
  const ROW = 32;
  const rows = new Map<number, [number, number, number, number, number][]>();
  const add = (b: [number, number, number, number], own: number) => {
    for (let r = Math.floor(b[1] / ROW); r <= Math.floor(b[3] / ROW); r++) {
      const a = rows.get(r);
      if (a) a.push([...b, own]);
      else rows.set(r, [[...b, own]]);
    }
  };
  boxes.forEach((b, i) => add(b, i));
  const free = (b: [number, number, number, number], own: number) => {
    for (let r = Math.floor(b[1] / ROW); r <= Math.floor(b[3] / ROW); r++)
      for (const o of rows.get(r) ?? []) if (o[4] !== own && b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]) return false;
    return true;
  };
  const out: LabelAt[] = [];
  const order = pts.map((_, i) => i).sort((a, b) => Number(pts[b].sel) - Number(pts[a].sel) || a - b);
  for (const i of order) {
    const p = pts[i];
    const w = measure(p.name);
    const d = p.r + 4;
    const spots: [number, number][] = [
      [p.x + d, p.y],
      [p.x - d - w, p.y],
      [p.x - w / 2, p.y + d + HH],
      [p.x - w / 2, p.y - d - HH],
    ];
    for (const [k, [x, y]] of spots.entries()) {
      const b: [number, number, number, number] = [x - 2, y - HH, x + w + 2, y + HH];
      if (!free(b, i) && !(p.sel && k === 0)) continue;
      add(b, -1);
      out.push({ name: p.name, x, y });
      break;
    }
  }
  return out;
}
