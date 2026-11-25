/**
 * Geometry helpers for the 3D view: scene frame (origin + vertical exaggeration),
 * depth clipping of well paths, tube meshes with per-vertex colour, colour conversion
 * and disposal.
 *
 * Scene coordinates: x = easting - x0, y = northing - y0, z = -(TVDSS - z0) * ve.
 * Z is up on screen, so depth increases downward. UTM coordinates are far too large
 * for float32 vertex buffers, hence the subtracted origin.
 */
import * as THREE from 'three';

export interface Frame {
  x0: number;
  y0: number;
  /** reference depth (TVDSS, m) mapped to z = 0 */
  z0: number;
  /** vertical exaggeration */
  ve: number;
}

export const sx = (f: Frame, x: number) => x - f.x0;
export const sy = (f: Frame, y: number) => y - f.y0;
export const sz = (f: Frame, tvdss: number) => -(tvdss - f.z0) * f.ve;
/** scene z -> TVDSS */
export const tvdssOf = (f: Frame, z: number) => f.z0 - z / f.ve;

/** A contiguous piece of a well path, in project coordinates. */
export interface PathPiece {
  md: Float64Array;
  x: Float64Array;
  y: Float64Array;
  tvdss: Float64Array;
  /** zone code per point (-1 = none) */
  zone: Int16Array;
}

/**
 * Clip a well path to the TVDSS window [top, base]. Returns the parts inside the
 * window (a well can leave and re-enter it, e.g. a horizontal producer undulating
 * around a contact). Crossing points are interpolated linearly; the zone of an
 * interpolated point is the zone of the inside neighbour.
 */
export function clipPath(
  md: ArrayLike<number>,
  x: ArrayLike<number>,
  y: ArrayLike<number>,
  tvdss: ArrayLike<number>,
  zone: ArrayLike<number>,
  top: number,
  base: number,
): PathPiece[] {
  const pieces: PathPiece[] = [];
  let cur: number[][] | null = null; // rows [md, x, y, z, zone]
  const inside = (z: number) => z >= top && z <= base;
  const lerpRow = (i: number, j: number, zc: number, zoneCode: number) => {
    const t = (zc - tvdss[i]) / (tvdss[j] - tvdss[i]);
    return [md[i] + t * (md[j] - md[i]), x[i] + t * (x[j] - x[i]), y[i] + t * (y[j] - y[i]), zc, zoneCode];
  };
  const flush = () => {
    if (cur && cur.length >= 2) pieces.push(toPiece(cur));
    cur = null;
  };
  const n = md.length;
  for (let i = 0; i < n; i++) {
    const z = tvdss[i];
    if (!Number.isFinite(z) || !Number.isFinite(x[i]) || !Number.isFinite(y[i])) {
      flush();
      continue;
    }
    const prevOk = i > 0 && Number.isFinite(tvdss[i - 1]);
    if (inside(z)) {
      if (!cur) {
        cur = [];
        if (prevOk && !inside(tvdss[i - 1])) {
          const zc = tvdss[i - 1] < top ? top : base;
          cur.push(lerpRow(i - 1, i, zc, zone[i]));
        }
      }
      cur.push([md[i], x[i], y[i], z, zone[i]]);
    } else {
      if (cur && prevOk) {
        const zc = z < top ? top : base;
        cur.push(lerpRow(i - 1, i, zc, zone[i - 1]));
      } else if (prevOk && !inside(tvdss[i - 1])) {
        // segment passes straight through the window (both ends outside)
        const a = tvdss[i - 1];
        if ((a < top && z > base) || (a > base && z < top)) {
          const z1 = a < top ? top : base;
          const z2 = a < top ? base : top;
          pieces.push(toPiece([lerpRow(i - 1, i, z1, zone[i]), lerpRow(i - 1, i, z2, zone[i])]));
        }
      }
      flush();
    }
  }
  flush();
  return pieces;
}

function toPiece(rows: number[][]): PathPiece {
  const n = rows.length;
  const p: PathPiece = {
    md: new Float64Array(n),
    x: new Float64Array(n),
    y: new Float64Array(n),
    tvdss: new Float64Array(n),
    zone: new Int16Array(n),
  };
  rows.forEach((r, i) => {
    p.md[i] = r[0];
    p.x[i] = r[1];
    p.y[i] = r[2];
    p.tvdss[i] = r[3];
    p.zone[i] = r[4];
  });
  return p;
}

/**
 * Tube along a polyline with per-point radius and colour (parallel-transport frames,
 * so the tube does not twist on curved wells). `pts` is flat xyz in scene space,
 * `colors` flat linear rgb per point. Open ends (no caps): the tubes are thin.
 */
export function tubeGeometry(
  pts: Float32Array,
  radius: number | Float32Array,
  colors: Float32Array,
  radial = 8,
): THREE.BufferGeometry | null {
  // drop coincident points (zone-boundary samples can be ~0 apart after clipping)
  const keep: number[] = [];
  for (let i = 0; i < pts.length / 3; i++) {
    if (keep.length) {
      const j = keep[keep.length - 1];
      const d = Math.hypot(pts[3 * i] - pts[3 * j], pts[3 * i + 1] - pts[3 * j + 1], pts[3 * i + 2] - pts[3 * j + 2]);
      if (d < 1e-3) continue;
    }
    keep.push(i);
  }
  const n = keep.length;
  if (n < 2) return null;
  const P = (k: number) => new THREE.Vector3(pts[3 * keep[k]], pts[3 * keep[k] + 1], pts[3 * keep[k] + 2]);
  const pos = new Float32Array(n * radial * 3);
  const nor = new Float32Array(n * radial * 3);
  const col = new Float32Array(n * radial * 3);
  const tangent = new THREE.Vector3();
  const normal = new THREE.Vector3();
  const binormal = new THREE.Vector3();
  const dir = new THREE.Vector3();
  for (let k = 0; k < n; k++) {
    const a = P(Math.max(0, k - 1));
    const b = P(Math.min(n - 1, k + 1));
    tangent.subVectors(b, a).normalize();
    if (k === 0) {
      // start frame: any vector not parallel to the tangent
      const ref = Math.abs(tangent.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
      normal.crossVectors(tangent, ref).normalize();
    } else {
      // parallel transport: remove the tangential component of the previous normal
      normal.addScaledVector(tangent, -normal.dot(tangent));
      if (normal.lengthSq() < 1e-8) {
        const ref = Math.abs(tangent.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
        normal.crossVectors(tangent, ref);
      }
      normal.normalize();
    }
    binormal.crossVectors(tangent, normal);
    const c = P(k);
    const r = typeof radius === 'number' ? radius : radius[keep[k]];
    const ci = 3 * keep[k];
    for (let s = 0; s < radial; s++) {
      const th = (s / radial) * Math.PI * 2;
      dir.copy(normal).multiplyScalar(Math.cos(th)).addScaledVector(binormal, Math.sin(th));
      const o = 3 * (k * radial + s);
      pos[o] = c.x + r * dir.x;
      pos[o + 1] = c.y + r * dir.y;
      pos[o + 2] = c.z + r * dir.z;
      nor[o] = dir.x;
      nor[o + 1] = dir.y;
      nor[o + 2] = dir.z;
      col[o] = colors[ci];
      col[o + 1] = colors[ci + 1];
      col[o + 2] = colors[ci + 2];
    }
  }
  const idx = new Uint32Array((n - 1) * radial * 6);
  let q = 0;
  for (let k = 0; k < n - 1; k++) {
    for (let s = 0; s < radial; s++) {
      const a = k * radial + s;
      const b = k * radial + ((s + 1) % radial);
      const c2 = a + radial;
      const d = b + radial;
      // counter-clockwise seen from outside (outward normals)
      idx[q++] = a;
      idx[q++] = b;
      idx[q++] = c2;
      idx[q++] = b;
      idx[q++] = d;
      idx[q++] = c2;
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  g.computeBoundingSphere();
  return g;
}

// ------------------------------------------------------------------ colour
const tmp = new THREE.Color();
/**
 * CSS colour -> linear RGB triple. three.js keeps colours in linear space and converts
 * to sRGB on output, so a colour set this way renders as the same sRGB value the 2D
 * charts and the Colorbar use (before lighting).
 */
export function linearRGB(css: string): [number, number, number] {
  tmp.setStyle(css);
  return [tmp.r, tmp.g, tmp.b];
}

/** 256-step linear-RGB lookup table for an interpolator (t in [0,1]). */
export function linearLUT(interp: (t: number) => string): Float32Array {
  const out = new Float32Array(256 * 3);
  for (let i = 0; i < 256; i++) {
    const [r, g, b] = linearRGB(interp(i / 255));
    out[3 * i] = r;
    out[3 * i + 1] = g;
    out[3 * i + 2] = b;
  }
  return out;
}

// ----------------------------------------------------------------- dispose
/** Free the GPU resources of an object tree (geometries, materials, textures). */
export function disposeTree(obj: THREE.Object3D | null | undefined) {
  if (!obj) return;
  obj.traverse((o) => {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    if (o instanceof THREE.InstancedMesh) o.dispose();
    const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : [];
    for (const mat of mats) {
      for (const v of Object.values(mat)) if (v instanceof THREE.Texture) v.dispose();
      mat.dispose();
    }
  });
  obj.removeFromParent();
}
