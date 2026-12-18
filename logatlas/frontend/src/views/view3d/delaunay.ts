/**
 * Delaunay triangulation of well picks (Bowyer-Watson; O(n^2), fine for the tens to
 * hundreds of wells a project has) and trimming of the hull.
 *
 * Used for the "wells only" zone-top surfaces: a triangulated pick surface is the
 * crudest possible interpolation, so long, skinny triangles on the convex hull (which
 * bridge between far-apart wells and imply structure nobody has seen) are removed.
 */

export type Tri = [number, number, number];

export function delaunay(xs: ArrayLike<number>, ys: ArrayLike<number>): Tri[] {
  const n = xs.length;
  if (n < 3) return [];
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (let i = 0; i < n; i++) {
    minX = Math.min(minX, xs[i]);
    maxX = Math.max(maxX, xs[i]);
    minY = Math.min(minY, ys[i]);
    maxY = Math.max(maxY, ys[i]);
  }
  // work in normalised coordinates for numerical robustness
  const s = Math.max(maxX - minX, maxY - minY) || 1;
  const px = Array.from({ length: n }, (_, i) => (xs[i] - minX) / s);
  const py = Array.from({ length: n }, (_, i) => (ys[i] - minY) / s);
  // super triangle
  px.push(-10, 11, 0.5);
  py.push(-10, -10, 20);
  let tris: { v: Tri; cx: number; cy: number; r2: number }[] = [];
  const mk = (a: number, b: number, c: number) => {
    const ax = px[a], ay = py[a], bx = px[b], by = py[b], cx = px[c], cy = py[c];
    const d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
    if (Math.abs(d) < 1e-14) return null;
    const a2 = ax * ax + ay * ay, b2 = bx * bx + by * by, c2 = cx * cx + cy * cy;
    const ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d;
    const uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d;
    return { v: [a, b, c] as Tri, cx: ux, cy: uy, r2: (ax - ux) ** 2 + (ay - uy) ** 2 };
  };
  tris.push(mk(n, n + 1, n + 2)!);
  for (let i = 0; i < n; i++) {
    const x = px[i], y = py[i];
    const bad: typeof tris = [];
    const good: typeof tris = [];
    for (const t of tris) ((x - t.cx) ** 2 + (y - t.cy) ** 2 < t.r2 * (1 + 1e-12) ? bad : good).push(t);
    // boundary of the cavity = edges of bad triangles not shared by two bad triangles
    const edges = new Map<string, [number, number]>();
    for (const t of bad) {
      for (const [a, b] of [[t.v[0], t.v[1]], [t.v[1], t.v[2]], [t.v[2], t.v[0]]]) {
        const k = a < b ? `${a},${b}` : `${b},${a}`;
        if (edges.has(k)) edges.delete(k);
        else edges.set(k, [a, b]);
      }
    }
    tris = good;
    for (const [a, b] of edges.values()) {
      const t = mk(a, b, i);
      if (t) tris.push(t);
    }
  }
  return tris.filter((t) => t.v.every((v) => v < n)).map((t) => t.v);
}

/**
 * Remove hull triangles that are long (longest edge > `maxEdgeFactor` x the median
 * edge length) or skinny (smallest angle < `minAngleDeg`), repeatedly, so the surface
 * shrinks to where wells actually constrain it. Interior triangles are kept even when
 * imperfect: removing them would punch holes.
 */
export function trimHull(
  tris: Tri[],
  xs: ArrayLike<number>,
  ys: ArrayLike<number>,
  maxEdgeFactor = 2,
  minAngleDeg = 20,
): Tri[] {
  if (!tris.length) return tris;
  const len = (a: number, b: number) => Math.hypot(xs[a] - xs[b], ys[a] - ys[b]);
  const all: number[] = [];
  for (const [a, b, c] of tris) all.push(len(a, b), len(b, c), len(c, a));
  all.sort((p, q) => p - q);
  const median = all[Math.floor(all.length / 2)];
  const minAngle = (minAngleDeg * Math.PI) / 180;
  const isBad = ([a, b, c]: Tri) => {
    const e = [len(a, b), len(b, c), len(c, a)];
    if (Math.max(...e) > maxEdgeFactor * median) return true;
    // smallest angle is opposite the shortest edge (law of cosines)
    const [p, q, r] = [...e].sort((u, v) => u - v);
    const cos = (q * q + r * r - p * p) / (2 * q * r || 1);
    return Math.acos(Math.min(1, Math.max(-1, cos))) < minAngle;
  };
  let cur = tris.slice();
  for (;;) {
    const edgeCount = new Map<string, number>();
    const key = (a: number, b: number) => (a < b ? `${a},${b}` : `${b},${a}`);
    for (const [a, b, c] of cur) for (const k of [key(a, b), key(b, c), key(c, a)]) edgeCount.set(k, (edgeCount.get(k) ?? 0) + 1);
    const onHull = ([a, b, c]: Tri) => [key(a, b), key(b, c), key(c, a)].some((k) => edgeCount.get(k) === 1);
    const next = cur.filter((t) => !(onHull(t) && isBad(t)));
    if (next.length === cur.length) return cur;
    cur = next;
  }
}
