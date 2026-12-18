/**
 * Drawing of one model slice on a 2D canvas.
 *
 * K layers are drawn in MAP geometry: the quads of `grid_layer(stat='top', k)` (top face of
 * each column's cell) coloured by the preview value of the same (I, J). Sections (I or J) and
 * K layers without geometry are drawn in INDEX space as a raster (one pixel per cell, scaled
 * without smoothing): rows of the preview along x, columns along y (K downwards in sections).
 */
import { PERF } from '$lib/perf';
import { color as d3color } from 'd3-color';

export interface Pane {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Map view of a pane: world (offset metres) <-> pixels, north up, equal aspect. */
export interface MapView {
  s: number;
  ox: number;
  oy: number;
}

export function fitMap(bounds: [number, number, number, number], pane: Pane, zoom = 1, pan: [number, number] = [0, 0]): MapView {
  const [x0, y0, x1, y1] = bounds;
  const pad = 14;
  const s0 = Math.min((pane.w - 2 * pad) / Math.max(1, x1 - x0), (pane.h - 2 * pad) / Math.max(1, y1 - y0));
  const s = s0 * zoom;
  const cx = (x0 + x1) / 2;
  const cy = (y0 + y1) / 2;
  return { s, ox: pane.x + pane.w / 2 - cx * s + pan[0], oy: pane.y + pane.h / 2 + cy * s + pan[1] };
}
export const mx = (v: MapView, x: number) => v.ox + x * v.s;
export const my = (v: MapView, y: number) => v.oy - y * v.s;

/** Point in the convex-ish quad i (shape n x 4 x 2 in `q`). */
export function inQuad(q: Float32Array, i: number, x: number, y: number): boolean {
  const o = i * 8;
  let inside = false;
  for (let a = 0, b = 3; a < 4; b = a++) {
    const xa = q[o + 2 * a], ya = q[o + 2 * a + 1];
    const xb = q[o + 2 * b], yb = q[o + 2 * b + 1];
    if (ya > y !== yb > y && x < ((xb - xa) * (y - ya)) / (yb - ya) + xa) inside = !inside;
  }
  return inside;
}

/** Fill quads batched by colour: `colorIndex[i]` into `palette` (255 = skip). */
export function drawQuads(ctx: CanvasRenderingContext2D, v: MapView, q: Float32Array, colorIndex: Uint8Array, palette: string[]) {
  const groups: number[][] = palette.map(() => []);
  for (let i = 0; i < colorIndex.length; i++) if (colorIndex[i] !== 255) groups[colorIndex[i]].push(i);
  groups.forEach((idx, c) => {
    if (!idx.length) return;
    ctx.fillStyle = palette[c];
    // hairline in the same colour closes the anti-aliasing seams between cells
    ctx.strokeStyle = palette[c];
    ctx.lineWidth = 0.6;
    // in paths of PERF.canvasPathChunk cells: one path of 50,000 cells took 6 s on the CPU rasteriser
    for (let s = 0; s < idx.length; s += PERF.canvasPathChunk) {
      ctx.beginPath();
      for (let k = s, e = Math.min(idx.length, s + PERF.canvasPathChunk); k < e; k++) {
        const o = idx[k] * 8;
        ctx.moveTo(mx(v, q[o]), my(v, q[o + 1]));
        ctx.lineTo(mx(v, q[o + 2]), my(v, q[o + 3]));
        ctx.lineTo(mx(v, q[o + 4]), my(v, q[o + 5]));
        ctx.lineTo(mx(v, q[o + 6]), my(v, q[o + 7]));
        ctx.closePath();
      }
      ctx.fill();
      ctx.stroke();
    }
  });
}

/** RGBA bytes of CSS colours, for raster drawing. */
export function rgbaOf(colors: string[]): Uint8ClampedArray {
  const out = new Uint8ClampedArray(colors.length * 4);
  colors.forEach((c, i) => {
    const r = d3color(c)?.rgb();
    if (!r) return;
    out[i * 4] = r.r;
    out[i * 4 + 1] = r.g;
    out[i * 4 + 2] = r.b;
    out[i * 4 + 3] = 255;
  });
  return out;
}

/**
 * Raster of a [rows, cols] slice: x = row, y = col (flipped so col 0 is at the bottom when
 * `yUp`). Returns an offscreen canvas of rows x cols pixels.
 */
export function rasterCanvas(rows: number, cols: number, colorIndex: Uint8Array, rgba: Uint8ClampedArray, yUp: boolean): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = Math.max(1, rows);
  c.height = Math.max(1, cols);
  const ctx = c.getContext('2d')!;
  const img = ctx.createImageData(c.width, c.height);
  for (let r = 0; r < rows; r++) {
    for (let k = 0; k < cols; k++) {
      const ci = colorIndex[r * cols + k];
      if (ci === 255) continue;
      const py = yUp ? cols - 1 - k : k;
      const o = (py * c.width + r) * 4;
      img.data[o] = rgba[ci * 4];
      img.data[o + 1] = rgba[ci * 4 + 1];
      img.data[o + 2] = rgba[ci * 4 + 2];
      img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return c;
}
