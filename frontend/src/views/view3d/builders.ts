/**
 * Builders for the 3D view's scene layers: well tubes, zone-top markers, pick
 * surfaces, the reference frame (box, ground grid, ticks) and the grid shell.
 * Pure functions: data + styling in, a THREE.Group out (the caller owns disposal).
 */
import * as THREE from 'three';
import { ticks as d3ticks } from 'd3-array';
import type { GridMesh } from '$lib/api/types.grid';
import { linearRGB, sx, sy, sz, tubeGeometry, type Frame, type PathPiece } from './geometry';
import { delaunay, trimHull } from './delaunay';

// ------------------------------------------------------------------- wells
/** A logged run of one well: consecutive valid samples of the colouring curve. */
export interface LogRun {
  md: Float64Array;
  x: Float64Array;
  y: Float64Array;
  tvdss: Float64Array;
  value: Float64Array;
  /** linked views: every sample of the run is marked */
  marked?: boolean;
}

export interface WellGeom {
  name: string;
  /** trajectory pieces inside the displayed depth window, used by the filter (or context) */
  pieces: PathPiece[];
  /** pieces inside the filter's zones that the filter rejects, or of a deselected well */
  demoted: PathPiece[];
  /** logged runs inside the window (curve colour mode only) */
  runs: LogRun[];
  /** linked views: the marked parts of `pieces` (drawn on top, emphasised) */
  marked?: PathPiece[];
}

export interface WellStyle {
  mode: 'neutral' | 'zone' | 'curve';
  /** css colour of a zone code (gray for out-of-focus zones and -1) */
  zoneColor: (code: number) => string;
  /** linear rgb of a curve value, null for missing */
  valueColor: (v: number) => [number, number, number] | null;
  /** 0..1 position of a value on the colour scale (radius scaling), null = no scaling */
  valueT: ((v: number) => number) | null;
  /** base tube radius, scene metres */
  radius: number;
  neutral: string;
  highlightColor: string;
  highlighted: string | null;
  /** linked views: something is marked - marked parts are emphasised, the rest of the used path recedes */
  marking?: boolean;
  /** colour of the silhouette around marked parts */
  markColor?: string;
}

const DIM_OPACITY = 0.22;
/** demoted (not used) path parts: thin, desaturated, see-through */
const DEMOTED_OPACITY = 0.38;
const DEMOTED_RADIUS = 0.5;
/** linked views: used but unmarked parts get thinner and lose some colour (they stay solid) */
const UNMARKED_RADIUS = 0.55;
const UNMARKED_KEEP = 0.5;
const MARKED_RADIUS = 1.3;
/** silhouette around a marked tube, as a fraction of the base radius */
const MARK_OUTLINE = 0.42;
/** sides of the marked tubes and of their silhouette (the two must match: their end rings are joined) */
const MARK_RADIAL = 10;

/** linear-rgb mix of a colour toward gray: what is not used loses its hue */
function desaturate(c: [number, number, number], gray: [number, number, number], keep = 0.3): [number, number, number] {
  return [c[0] * keep + gray[0] * (1 - keep), c[1] * keep + gray[1] * (1 - keep), c[2] * keep + gray[2] * (1 - keep)];
}

function wellMaterial(dim: boolean) {
  return new THREE.MeshLambertMaterial({
    vertexColors: true,
    transparent: dim,
    opacity: dim ? DIM_OPACITY : 1,
    depthWrite: !dim,
  });
}

function scenePoints(f: Frame, x: ArrayLike<number>, y: ArrayLike<number>, z: ArrayLike<number>) {
  const out = new Float32Array(x.length * 3);
  for (let i = 0; i < x.length; i++) {
    out[3 * i] = sx(f, x[i]);
    out[3 * i + 1] = sy(f, y[i]);
    out[3 * i + 2] = sz(f, z[i]);
  }
  return out;
}

export function buildWells(f: Frame, wells: WellGeom[], st: WellStyle): THREE.Group {
  const group = new THREE.Group();
  group.name = 'wells';
  const neutral = linearRGB(st.neutral);
  const hiCol = linearRGB(st.highlightColor);
  const marking = !!st.marking;
  // marked parts wear a silhouette in the marking colour: a slightly larger tube seen from
  // inside (back faces only), so the tube's own colour stays what it was
  const markCss = new THREE.Color().setStyle(st.markColor ?? '#000');
  const outline = new THREE.MeshBasicMaterial({ color: markCss, side: THREE.BackSide });
  const collar = new THREE.MeshBasicMaterial({ color: markCss, side: THREE.DoubleSide });
  let outlined = false;
  /**
   * `inner` is the marked tube just built from `pts`. The silhouette tube has no ends of its
   * own, so each end is closed with a flat ring from the tube's rim to the silhouette's rim:
   * from any direction a marked stretch then reads as the tube inside a collar.
   */
  const silhouette = (g: THREE.Group, pts: Float32Array, radius: number | Float32Array, n: number, inner: THREE.BufferGeometry) => {
    const extra = st.radius * MARK_OUTLINE;
    const r = typeof radius === 'number' ? radius + extra : radius.map((v) => v + extra);
    const geo = tubeGeometry(pts, r, new Float32Array(n * 3), MARK_RADIAL);
    if (!geo) return;
    g.add(new THREE.Mesh(geo, outline));
    outlined = true;
    const pi = inner.getAttribute('position');
    const po = geo.getAttribute('position');
    if (pi.count !== po.count) return;
    const rings = pi.count / MARK_RADIAL;
    const pos: number[] = [];
    const idx: number[] = [];
    for (const ring of [0, rings - 1]) {
      const base = pos.length / 3;
      for (let s = 0; s < MARK_RADIAL; s++) {
        const a = ring * MARK_RADIAL + s;
        pos.push(pi.getX(a), pi.getY(a), pi.getZ(a), po.getX(a), po.getY(a), po.getZ(a));
      }
      for (let s = 0; s < MARK_RADIAL; s++) {
        const a = base + 2 * s;
        const b = base + 2 * ((s + 1) % MARK_RADIAL);
        idx.push(a, a + 1, b, a + 1, b + 1, b);
      }
    }
    const cap = new THREE.BufferGeometry();
    cap.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    cap.setIndex(idx);
    g.add(new THREE.Mesh(cap, collar));
  };
  for (const w of wells) {
    const isHi = st.highlighted === w.name;
    const dim = !!st.highlighted && !isHi;
    const g = new THREE.Group();
    g.name = w.name;
    const rScale = isHi ? 1.5 : 1;
    // trajectory: thinner under logs in curve mode, so the logged interval stands out
    const pathR = st.radius * rScale * (st.mode === 'curve' ? 0.6 : 1);
    const pathColor = (p: PathPiece, keep: number) => {
      const n = p.md.length;
      const col = new Float32Array(n * 3);
      for (let i = 0; i < n; i++) {
        const c =
          st.mode === 'zone' ? linearRGB(st.zoneColor(p.zone[i])) : isHi && st.mode === 'neutral' ? hiCol : neutral;
        col.set(keep < 1 ? desaturate(c, neutral, keep) : c, 3 * i);
      }
      return col;
    };
    for (const p of w.pieces) {
      // while something is marked, what is used but not marked recedes (thinner, paler, still solid)
      const geo = tubeGeometry(scenePoints(f, p.x, p.y, p.tvdss), pathR * (marking ? UNMARKED_RADIUS : 1), pathColor(p, marking ? UNMARKED_KEEP : 1), 8);
      if (geo) g.add(new THREE.Mesh(geo, wellMaterial(dim)));
    }
    for (const p of w.marked ?? []) {
      const pts = scenePoints(f, p.x, p.y, p.tvdss);
      const r = pathR * (st.mode === 'curve' ? 1 : MARKED_RADIUS);
      // marked parts stay solid whatever the focus well is: the marking is about samples, not wells
      const geo = tubeGeometry(pts, r, pathColor(p, 1), MARK_RADIAL);
      if (geo) g.add(new THREE.Mesh(geo, wellMaterial(false)));
      // under logs the silhouette goes around the (thicker) logged run instead
      if (geo && st.mode !== 'curve') silhouette(g, pts, r, p.md.length, geo);
    }
    for (const p of w.demoted) {
      const n = p.md.length;
      const col = new Float32Array(n * 3);
      for (let i = 0; i < n; i++) {
        const base = st.mode === 'zone' ? linearRGB(st.zoneColor(p.zone[i])) : neutral;
        col.set(desaturate(base, neutral), 3 * i);
      }
      const geo = tubeGeometry(scenePoints(f, p.x, p.y, p.tvdss), st.radius * rScale * DEMOTED_RADIUS, col, 6);
      if (geo)
        g.add(
          new THREE.Mesh(
            geo,
            new THREE.MeshLambertMaterial({
              vertexColors: true,
              transparent: true,
              opacity: dim ? DIM_OPACITY * 0.7 : DEMOTED_OPACITY,
              depthWrite: false,
            }),
          ),
        );
    }
    if (st.mode === 'curve') {
      for (const r of w.runs) {
        const n = r.md.length;
        const col = new Float32Array(n * 3);
        const rad = new Float32Array(n);
        const recede = marking && !r.marked;
        for (let i = 0; i < n; i++) {
          const c = st.valueColor(r.value[i]) ?? neutral;
          col.set(recede ? desaturate(c, neutral, UNMARKED_KEEP) : c, 3 * i);
          const t = st.valueT ? st.valueT(r.value[i]) : 0.5;
          rad[i] = st.radius * rScale * (st.valueT ? 0.7 + 1.5 * (Number.isFinite(t) ? t : 0) : 1.6) * (recede ? UNMARKED_RADIUS : 1);
        }
        const pts = scenePoints(f, r.x, r.y, r.tvdss);
        const lit = marking && !!r.marked;
        const geo = tubeGeometry(pts, rad, col, MARK_RADIAL);
        if (geo) g.add(new THREE.Mesh(geo, wellMaterial(dim && !lit)));
        if (geo && lit) silhouette(g, pts, rad, n, geo);
      }
    }
    group.add(g);
  }
  if (!outlined) {
    outline.dispose();
    collar.dispose();
  }
  return group;
}

/**
 * Split a logged run by marked measured-depth runs (flat [start, end, ...]): consecutive
 * sub-runs, each flagged `marked`, sharing their end sample so the tube stays continuous.
 */
export function splitRunByMark(r: LogRun, mark: (md: number) => boolean): LogRun[] {
  const n = r.md.length;
  const out: LogRun[] = [];
  let start = 0;
  let cur = mark(r.md[0]);
  const push = (a: number, b: number, marked: boolean) => {
    if (b - a < 1) return;
    out.push({ md: r.md.slice(a, b + 1), x: r.x.slice(a, b + 1), y: r.y.slice(a, b + 1), tvdss: r.tvdss.slice(a, b + 1), value: r.value.slice(a, b + 1), marked });
  };
  for (let i = 1; i < n; i++) {
    const m = mark(r.md[i]);
    if (m !== cur) {
      // the boundary sample closes the marked side, so a marked stretch is never drawn short
      const end = cur ? i - 1 : i;
      push(start, end, cur);
      start = cur ? i - 1 : i;
      cur = m;
    }
  }
  push(start, n - 1, cur);
  return out;
}

/**
 * Split a well's curve samples into runs of consecutive samples and clip them to
 * the depth window. A run breaks where the MD step is much larger than the typical
 * sample step (missing values / filtered-out intervals): those stretches are left to
 * the neutral trajectory underneath.
 */
export function logRuns(
  md: ArrayLike<number>,
  x: ArrayLike<number>,
  y: ArrayLike<number>,
  tvdss: ArrayLike<number>,
  value: ArrayLike<number>,
  top: number,
  base: number,
): LogRun[] {
  const n = md.length;
  if (n < 2) return [];
  const steps: number[] = [];
  for (let i = 1; i < n; i++) steps.push(md[i] - md[i - 1]);
  const sorted = [...steps].sort((a, b) => a - b);
  const typical = sorted[Math.floor(sorted.length / 2)] || 0.15;
  const maxGap = Math.max(4 * typical, 1.5);
  const runs: LogRun[] = [];
  let start = 0;
  const push = (a: number, b: number) => {
    const idx: number[] = [];
    for (let i = a; i < b; i++) if (tvdss[i] >= top && tvdss[i] <= base && Number.isFinite(value[i])) idx.push(i);
    if (idx.length < 2) return;
    const pick = (arr: ArrayLike<number>) => Float64Array.from(idx, (i) => arr[i]);
    runs.push({ md: pick(md), x: pick(x), y: pick(y), tvdss: pick(tvdss), value: pick(value) });
  };
  for (let i = 1; i <= n; i++) {
    if (i === n || md[i] - md[i - 1] > maxGap) {
      push(start, i);
      start = i;
    }
  }
  return runs;
}

// ------------------------------------------------------------- uncertainty
/** One stretch of a high-angle path with its 1-sigma vertical position uncertainty (m). */
export interface UncertaintyStrip {
  x: number[];
  y: number[];
  tvdss: number[];
  sigma: number[];
}

/**
 * Translucent vertical ribbons of +-1 sigma TVD uncertainty around high-angle stretches:
 * how far up or down a lateral could really sit relative to zone tops and grid layers.
 * Built in exaggerated scene space, so the band scales with the vertical exaggeration.
 */
export function buildUncertainty(f: Frame, strips: UncertaintyStrip[], color: string): THREE.Group {
  const group = new THREE.Group();
  group.name = 'uncertainty';
  const pos: number[] = [];
  const idx: number[] = [];
  const edge: number[] = [];
  for (const s of strips) {
    const n = s.x.length;
    if (n < 2) continue;
    const base = pos.length / 3;
    for (let i = 0; i < n; i++) {
      const X = sx(f, s.x[i]), Y = sy(f, s.y[i]);
      pos.push(X, Y, sz(f, s.tvdss[i] - s.sigma[i]), X, Y, sz(f, s.tvdss[i] + s.sigma[i]));
      if (i > 0) {
        const a = base + 2 * (i - 1);
        idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
        for (const k of [0, 1]) edge.push(...pos.slice(3 * (a + k), 3 * (a + k) + 3), ...pos.slice(3 * (a + 2 + k), 3 * (a + 2 + k) + 3));
      }
    }
  }
  if (!idx.length) return group;
  const c = new THREE.Color().setStyle(color);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  const band = new THREE.Mesh(
    geo,
    new THREE.MeshBasicMaterial({ color: c, transparent: true, opacity: 0.16, side: THREE.DoubleSide, depthWrite: false }),
  );
  band.renderOrder = 4;
  const eg = new THREE.BufferGeometry();
  eg.setAttribute('position', new THREE.Float32BufferAttribute(edge, 3));
  const lines = new THREE.LineSegments(eg, new THREE.LineBasicMaterial({ color: c, transparent: true, opacity: 0.6, depthWrite: false }));
  lines.renderOrder = 5;
  group.add(band, lines);
  return group;
}

// ---------------------------------------------------------------- markers
/** Point where a well enters a zone (top of each zone run along the path). */
export interface ZoneEntry {
  well: string;
  zone: number;
  /** base of the zone (exit) rather than its top */
  base?: boolean;
  md: number;
  x: number;
  y: number;
  tvdss: number;
}

/** Zone entries along clipped pieces: midpoint of the two samples straddling the change. */
export function zoneEntries(well: string, md: ArrayLike<number>, x: ArrayLike<number>, y: ArrayLike<number>,
  tvdss: ArrayLike<number>, zone: ArrayLike<number>): ZoneEntry[] {
  const out: ZoneEntry[] = [];
  for (let i = 1; i < md.length; i++) {
    if (zone[i] === zone[i - 1] || zone[i] < 0) continue;
    if (![tvdss[i], tvdss[i - 1], x[i], y[i]].every(Number.isFinite)) continue;
    out.push({
      well,
      zone: zone[i],
      md: (md[i] + md[i - 1]) / 2,
      x: (x[i] + x[i - 1]) / 2,
      y: (y[i] + y[i - 1]) / 2,
      tvdss: (tvdss[i] + tvdss[i - 1]) / 2,
    });
  }
  return out;
}

/** Horizontal discs (zone colour) with a surface-coloured ring, one per zone entry. */
export function buildMarkers(
  f: Frame,
  entries: ZoneEntry[],
  colorOf: (code: number) => string,
  ringColor: string,
  radius: number,
  highlighted: string | null,
): THREE.Group {
  const group = new THREE.Group();
  group.name = 'markers';
  const disc = new THREE.CircleGeometry(radius, 24);
  const ring = new THREE.RingGeometry(radius, radius * 1.3, 24);
  for (const dim of [false, true]) {
    const sel = entries.filter((e) => (!!highlighted && e.well !== highlighted) === dim);
    if (!sel.length) continue;
    const discs = new THREE.InstancedMesh(
      disc,
      new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, transparent: dim, opacity: dim ? DIM_OPACITY : 1, depthWrite: !dim }),
      sel.length,
    );
    const rings = new THREE.InstancedMesh(
      ring,
      new THREE.MeshBasicMaterial({ color: new THREE.Color().setStyle(ringColor), side: THREE.DoubleSide, transparent: dim, opacity: dim ? DIM_OPACITY : 1, depthWrite: !dim }),
      sel.length,
    );
    const m = new THREE.Matrix4();
    const c = new THREE.Color();
    sel.forEach((e, i) => {
      m.makeTranslation(sx(f, e.x), sy(f, e.y), sz(f, e.tvdss));
      discs.setMatrixAt(i, m);
      rings.setMatrixAt(i, m);
      discs.setColorAt(i, c.setStyle(colorOf(e.zone)));
    });
    group.add(discs, rings);
  }
  return group;
}

// --------------------------------------------------------------- surfaces
export interface SurfaceResult {
  group: THREE.Group;
  /** per zone code: wells used, triangles kept (0 when < 3 wells) */
  stats: Map<number, { nWells: number; nTriangles: number }>;
}

/**
 * Translucent "wells only" surfaces through each zone top: Delaunay triangulation of
 * the first entry of each well into the zone, hull trimmed (see delaunay.ts). Triangle
 * edges are drawn so the surface reads as a triangulation, not a mapped horizon.
 */
export function buildSurfaces(f: Frame, entries: ZoneEntry[], zones: number[], colorOf: (code: number) => string): SurfaceResult {
  const group = new THREE.Group();
  group.name = 'surfaces';
  const stats = new Map<number, { nWells: number; nTriangles: number }>();
  for (const code of zones) {
    // first entry per well, then merge co-located picks (sidetracks share the motherbore)
    const first = new Map<string, ZoneEntry>();
    for (const e of entries) if (e.zone === code && !first.has(e.well)) first.set(e.well, e);
    const pts: ZoneEntry[] = [];
    for (const e of first.values()) if (!pts.some((p) => Math.hypot(p.x - e.x, p.y - e.y) < 5)) pts.push(e);
    const xs = pts.map((p) => p.x);
    const ys = pts.map((p) => p.y);
    const tris = pts.length >= 3 ? trimHull(delaunay(xs, ys), xs, ys) : [];
    stats.set(code, { nWells: pts.length, nTriangles: tris.length });
    if (!tris.length) continue;
    const pos = new Float32Array(pts.length * 3);
    pts.forEach((p, i) => pos.set([sx(f, p.x), sy(f, p.y), sz(f, p.tvdss)], 3 * i));
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setIndex(tris.flat());
    geo.computeVertexNormals();
    const color = new THREE.Color().setStyle(colorOf(code));
    const mesh = new THREE.Mesh(
      geo,
      new THREE.MeshLambertMaterial({ color, transparent: true, opacity: 0.32, side: THREE.DoubleSide, depthWrite: false }),
    );
    mesh.renderOrder = 2;
    const edges = new THREE.LineSegments(
      new THREE.WireframeGeometry(geo),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.7, depthWrite: false }),
    );
    edges.renderOrder = 3;
    group.add(mesh, edges);
  }
  return { group, stats };
}

// ------------------------------------------------------------------ frame
export interface Tick {
  axis: 'x' | 'y' | 'z';
  /** project value: easting / northing (m) or TVDSS (m) */
  value: number;
  /** scene coordinate along the axis */
  s: number;
}

export interface FrameResult {
  group: THREE.Group;
  ticks: Tick[];
}

/**
 * Bounding box with hairline edges, a ground-plane grid on its top face (at the
 * horizontal tick positions) and short depth ticks on the vertical edges.
 */
export function buildFrame(
  f: Frame,
  ext: { xmin: number; xmax: number; ymin: number; ymax: number; ztop: number; zbase: number },
  colors: { axis: string; grid: string },
  maxTicks = { xy: 6, z: 6 },
): FrameResult {
  const group = new THREE.Group();
  group.name = 'frame';
  const X0 = sx(f, ext.xmin), X1 = sx(f, ext.xmax);
  const Y0 = sy(f, ext.ymin), Y1 = sy(f, ext.ymax);
  const Zt = sz(f, ext.ztop), Zb = sz(f, ext.zbase);
  const box: number[] = [];
  const seg = (a: number[], b: number[], arr: number[]) => arr.push(...a, ...b);
  const corners = (z: number) => [[X0, Y0, z], [X1, Y0, z], [X1, Y1, z], [X0, Y1, z]];
  const top = corners(Zt), bot = corners(Zb);
  for (let i = 0; i < 4; i++) {
    seg(top[i], top[(i + 1) % 4], box);
    seg(bot[i], bot[(i + 1) % 4], box);
    seg(top[i], bot[i], box);
  }
  const ticks: Tick[] = [];
  const xt = d3ticks(ext.xmin, ext.xmax, maxTicks.xy).filter((v) => v > ext.xmin && v < ext.xmax);
  const yt = d3ticks(ext.ymin, ext.ymax, maxTicks.xy).filter((v) => v > ext.ymin && v < ext.ymax);
  const zt = d3ticks(ext.ztop, ext.zbase, maxTicks.z).filter((v) => v >= ext.ztop && v <= ext.zbase);
  const grid: number[] = [];
  for (const v of xt) {
    seg([sx(f, v), Y0, Zt], [sx(f, v), Y1, Zt], grid);
    ticks.push({ axis: 'x', value: v, s: sx(f, v) });
  }
  for (const v of yt) {
    seg([X0, sy(f, v), Zt], [X1, sy(f, v), Zt], grid);
    ticks.push({ axis: 'y', value: v, s: sy(f, v) });
  }
  const tl = 0.012 * Math.max(X1 - X0, Y1 - Y0);
  for (const v of zt) {
    const z = sz(f, v);
    ticks.push({ axis: 'z', value: v, s: z });
    // small horizontal ticks pointing outward on the four vertical edges
    seg([X0, Y0, z], [X0 - tl, Y0, z], box);
    seg([X0, Y0, z], [X0, Y0 - tl, z], box);
    seg([X1, Y0, z], [X1 + tl, Y0, z], box);
    seg([X1, Y0, z], [X1, Y0 - tl, z], box);
    seg([X1, Y1, z], [X1 + tl, Y1, z], box);
    seg([X1, Y1, z], [X1, Y1 + tl, z], box);
    seg([X0, Y1, z], [X0 - tl, Y1, z], box);
    seg([X0, Y1, z], [X0, Y1 + tl, z], box);
  }
  const mkLines = (arr: number[], css: string) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(arr, 3));
    return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: new THREE.Color().setStyle(css) }));
  };
  if (grid.length) group.add(mkLines(grid, colors.grid));
  group.add(mkLines(box, colors.axis));
  return { group, ticks };
}

// ------------------------------------------------------------------- grid
export interface GridStyle {
  /** linear rgb per face value; null -> neutral */
  faceColor: (v: number) => [number, number, number] | null;
  neutral: string;
  opacity: number;
  edges: boolean;
  edgeColor: string;
}

/**
 * The grid shell (faces of the selected cells that border unselected space).
 * Vertices are offsets from the grid origin with z = TVDSS; the group transform maps
 * them into the scene (shift + vertical exaggeration), so geometry is not rebuilt
 * when only the exaggeration changes.
 */
export function buildGrid(f: Frame, m: GridMesh, st: GridStyle): THREE.Group {
  const group = new THREE.Group();
  group.name = 'grid';
  group.position.set(m.origin[0] - f.x0, m.origin[1] - f.y0, f.z0 * f.ve);
  group.scale.set(1, 1, -f.ve);
  if (!m.nFaces) return group;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(m.vertices, 3));
  geo.setIndex(new THREE.BufferAttribute(m.indices, 1));
  const nv = m.vertices.length / 3;
  const col = new Float32Array(nv * 3);
  const neutral = linearRGB(st.neutral);
  for (let face = 0; face < m.nFaces; face++) {
    const c = (m.values ? st.faceColor(m.values[face]) : null) ?? neutral;
    for (let k = 0; k < 4; k++) col.set(c, 3 * (4 * face + k));
  }
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geo.computeVertexNormals();
  geo.computeBoundingSphere();
  const transparent = st.opacity < 0.999;
  const mesh = new THREE.Mesh(
    geo,
    new THREE.MeshLambertMaterial({
      vertexColors: true,
      side: THREE.DoubleSide,
      transparent,
      opacity: st.opacity,
      depthWrite: !transparent,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    }),
  );
  mesh.name = 'gridShell';
  mesh.renderOrder = transparent ? 1 : 0;
  group.add(mesh);
  if (st.edges) {
    // quad outlines: vertices 4f..4f+3 of each face, in ring order
    const idx = new Uint32Array(m.nFaces * 8);
    for (let face = 0; face < m.nFaces; face++) {
      const b = 4 * face;
      idx.set([b, b + 1, b + 1, b + 2, b + 2, b + 3, b + 3, b], 8 * face);
    }
    const eg = new THREE.BufferGeometry();
    eg.setAttribute('position', geo.getAttribute('position'));
    eg.setIndex(new THREE.BufferAttribute(idx, 1));
    const lines = new THREE.LineSegments(
      eg,
      new THREE.LineBasicMaterial({ color: new THREE.Color().setStyle(st.edgeColor), transparent: true, opacity: 0.3 * st.opacity, depthWrite: false }),
    );
    lines.renderOrder = 2;
    group.add(lines);
  }
  return group;
}
