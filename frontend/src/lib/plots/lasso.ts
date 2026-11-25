/**
 * Freehand lasso helpers shared by the crossplot, the map and the 3D view: thin a dragged
 * path to a polygon worth sending, and test points against it.
 */

/** Ramer-Douglas-Peucker with a pixel tolerance; loosened until at most `maxPoints` remain. */
export function simplify(pts: [number, number][], tolerance = 1.5, maxPoints = 240): [number, number][] {
  if (pts.length <= 3) return pts;
  let tol = tolerance;
  let out = rdp(pts, tol);
  while (out.length > maxPoints) {
    tol *= 1.6;
    out = rdp(pts, tol);
  }
  return out;
}

function rdp(pts: [number, number][], tol: number): [number, number][] {
  const n = pts.length;
  const keep = new Uint8Array(n);
  keep[0] = keep[n - 1] = 1;
  const stack: [number, number][] = [[0, n - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    const [ax, ay] = pts[a];
    const [bx, by] = pts[b];
    const dx = bx - ax;
    const dy = by - ay;
    const len2 = dx * dx + dy * dy;
    let worst = -1;
    let wd = tol * tol;
    for (let i = a + 1; i < b; i++) {
      const [px, py] = pts[i];
      const t = len2 > 0 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
      const d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2;
      if (d2 > wd) {
        wd = d2;
        worst = i;
      }
    }
    if (worst >= 0) {
      keep[worst] = 1;
      stack.push([a, worst], [worst, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

/** Even-odd test of a point against a polygon (closed implicitly). */
export function pointInPolygon(x: number, y: number, poly: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** svg path of a screen polygon */
export function polygonPath(pts: [number, number][], close = true): string {
  if (!pts.length) return '';
  return pts.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)},${b.toFixed(1)}`).join('') + (close ? 'Z' : '');
}
