/**
 * Software 3D renderer for grid faces (no GPU): quads with a z-buffer, flat shading, back-face
 * culling, optional cell edges, an id buffer for picking. Runs on the CPU into an ImageData, so the
 * 3D view works where WebGL does not (VDI, GPU disabled or unstable).
 *
 * World frame: x east, y north, z up; the grid's depth d maps to z = (zc - d) * vex.
 */

export interface Camera {
  az: number; // radians, 0 = looking north
  el: number; // radians above the horizon
  dist: number;
  tx: number; // target (world frame)
  ty: number;
  tz: number;
  fov: number; // vertical, radians
}

export interface Frame {
  w: number;
  h: number;
  focal: number;
  eye: [number, number, number];
  r: [number, number, number];
  u: [number, number, number];
  f: [number, number, number];
}

export function frame(cam: Camera, w: number, h: number): Frame {
  const ce = Math.cos(cam.el);
  const eye: [number, number, number] = [
    cam.tx - cam.dist * ce * Math.sin(cam.az),
    cam.ty - cam.dist * ce * Math.cos(cam.az),
    cam.tz + cam.dist * Math.sin(cam.el),
  ];
  const f = norm([cam.tx - eye[0], cam.ty - eye[1], cam.tz - eye[2]]);
  let r = cross(f, [0, 0, 1]);
  if (Math.hypot(...r) < 1e-6) r = [Math.cos(cam.az), -Math.sin(cam.az), 0];
  r = norm(r);
  const u = cross(r, f);
  return { w, h, focal: h / 2 / Math.tan(cam.fov / 2), eye, r, u, f };
}

/** World point -> [screen x, screen y, camera depth] (depth <= 0: behind the camera). */
export function project(F: Frame, x: number, y: number, z: number): [number, number, number] {
  const dx = x - F.eye[0];
  const dy = y - F.eye[1];
  const dz = z - F.eye[2];
  const zc = dx * F.f[0] + dy * F.f[1] + dz * F.f[2];
  const xc = dx * F.r[0] + dy * F.r[1] + dz * F.r[2];
  const yc = dx * F.u[0] + dy * F.u[1] + dz * F.u[2];
  return [F.w / 2 + (xc / zc) * F.focal, F.h / 2 - (yc / zc) * F.focal, zc];
}

export function norm(v: [number, number, number]): [number, number, number] {
  const l = Math.hypot(v[0], v[1], v[2]) || 1;
  return [v[0] / l, v[1] / l, v[2] / l];
}
export function cross(a: number[], b: number[]): [number, number, number] {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

/** World-frame positions (n * 4 * 3) and unit normals (n * 3) of the quads for an exaggeration. */
export function worldQuads(quads: Float32Array, zc: number, vex: number) {
  const n = quads.length / 12;
  const pos = new Float32Array(quads.length);
  const nrm = new Float32Array(n * 3);
  for (let q = 0; q < n; q++) {
    const o = q * 12;
    for (let v = 0; v < 4; v++) {
      pos[o + v * 3] = quads[o + v * 3];
      pos[o + v * 3 + 1] = quads[o + v * 3 + 1];
      pos[o + v * 3 + 2] = (zc - quads[o + v * 3 + 2]) * vex;
    }
    // normal from the diagonals (robust for non-planar quads), outward by construction
    const ax = pos[o + 6] - pos[o], ay = pos[o + 7] - pos[o + 1], az = pos[o + 8] - pos[o + 2];
    const bx = pos[o + 9] - pos[o + 3], by = pos[o + 10] - pos[o + 4], bz = pos[o + 11] - pos[o + 5];
    let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
    const l = Math.hypot(nx, ny, nz) || 1;
    nx /= l; ny /= l; nz /= l;
    nrm[q * 3] = nx;
    nrm[q * 3 + 1] = ny;
    nrm[q * 3 + 2] = nz;
  }
  return { pos, nrm, n };
}

export class Raster {
  w = 0;
  h = 0;
  img: ImageData | null = null;
  px: Uint32Array = new Uint32Array(0);
  zb: Float32Array = new Float32Array(0);
  id: Int32Array = new Int32Array(0);
  private sx = new Float32Array(0);
  private sy = new Float32Array(0);
  private iz = new Float32Array(0);

  resize(w: number, h: number) {
    if (w === this.w && h === this.h && this.img) return;
    this.w = w;
    this.h = h;
    this.img = new ImageData(w, h);
    this.px = new Uint32Array(this.img.data.buffer);
    this.zb = new Float32Array(w * h);
    this.id = new Int32Array(w * h);
  }

  /**
   * Draw quads. ``colors`` (n, packed ABGR) per quad, ``nrm`` per-quad normals for shading,
   * ``edges`` darkens cell edges on quads larger than a few pixels.
   */
  render(F: Frame, pos: Float32Array, nrm: Float32Array, colors: Uint32Array, n: number, edges: boolean) {
    const { w, h } = this;
    this.px.fill(0);
    this.zb.fill(0);
    this.id.fill(0);
    const nv = n * 4;
    if (this.sx.length < nv) {
      this.sx = new Float32Array(nv);
      this.sy = new Float32Array(nv);
      this.iz = new Float32Array(nv);
    }
    const { sx, sy, iz } = this;
    const [ex, ey, ez] = F.eye;
    const [rx, ry, rz] = F.r;
    const [ux, uy, uz] = F.u;
    const [fx, fy, fz] = F.f;
    const hw = w / 2, hh = h / 2, foc = F.focal;
    for (let v = 0; v < nv; v++) {
      const dx = pos[v * 3] - ex, dy = pos[v * 3 + 1] - ey, dz = pos[v * 3 + 2] - ez;
      const zc = dx * fx + dy * fy + dz * fz;
      const izv = zc > 1e-6 ? 1 / zc : -1;
      iz[v] = izv;
      sx[v] = hw + (dx * rx + dy * ry + dz * rz) * izv * foc;
      sy[v] = hh - (dx * ux + dy * uy + dz * uz) * izv * foc;
    }
    // light: mostly from the viewer, some from above
    const L = norm([-fx * 0.75, -fy * 0.75, -fz * 0.75 + 0.65]);
    for (let q = 0; q < n; q++) {
      const a = q * 4;
      if (iz[a] < 0 || iz[a + 1] < 0 || iz[a + 2] < 0 || iz[a + 3] < 0) continue;
      const x0 = sx[a], y0 = sy[a], x1 = sx[a + 1], y1 = sy[a + 1], x2 = sx[a + 2], y2 = sy[a + 2], x3 = sx[a + 3], y3 = sy[a + 3];
      // back-face cull on the quad's screen winding (outward faces turn clockwise on screen)
      const area = (x2 - x0) * (y3 - y1) - (x3 - x1) * (y2 - y0);
      if (area >= 0) continue;
      const minx = Math.min(x0, x1, x2, x3), maxx = Math.max(x0, x1, x2, x3);
      const miny = Math.min(y0, y1, y2, y3), maxy = Math.max(y0, y1, y2, y3);
      if (maxx < 0 || maxy < 0 || minx >= w || miny >= h) continue;
      const lam = Math.max(0, nrm[q * 3] * L[0] + nrm[q * 3 + 1] * L[1] + nrm[q * 3 + 2] * L[2]);
      const shade = 0.42 + 0.58 * lam;
      const c = colors[q];
      const r = Math.min(255, (c & 255) * shade) | 0;
      const g = Math.min(255, ((c >> 8) & 255) * shade) | 0;
      const b = Math.min(255, ((c >> 16) & 255) * shade) | 0;
      const col = 0xff000000 | (b << 16) | (g << 8) | r;
      const ecol = edges && maxx - minx > 7 && maxy - miny > 7 ? 0xff000000 | (((b * 0.6) | 0) << 16) | (((g * 0.6) | 0) << 8) | ((r * 0.6) | 0) : 0;
      // the quad as two triangles: (0,1,2) with real edges 01, 12; (0,2,3) with real edges 23, 30
      this.tri(x0, y0, iz[a], x1, y1, iz[a + 1], x2, y2, iz[a + 2], col, ecol, 0b101, q + 1);
      this.tri(x0, y0, iz[a], x2, y2, iz[a + 2], x3, y3, iz[a + 3], col, ecol, 0b011, q + 1);
    }
  }

  /** Rasterise a clockwise (on screen) triangle. ``emask`` bit e: the edge opposite vertex e is a cell edge. */
  private tri(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number, x2: number, y2: number, z2: number,
    col: number, ecol: number, emask: number, idv: number) {
    const { w, h, px, zb, id } = this;
    let area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    if (area === 0) return;
    // orient so that the weights are positive inside
    if (area > 0) {
      const tx = x1, ty = y1, tz = z1;
      x1 = x2; y1 = y2; z1 = z2;
      x2 = tx; y2 = ty; z2 = tz;
      area = -area;
      emask = (emask & 1) | ((emask & 4) >> 1) | ((emask & 2) << 1); // edges opposite v1 / v2 swap
    }
    const ia = 1 / -area;
    const minx = Math.max(0, Math.floor(Math.min(x0, x1, x2)));
    const maxx = Math.min(w - 1, Math.ceil(Math.max(x0, x1, x2)));
    const miny = Math.max(0, Math.floor(Math.min(y0, y1, y2)));
    const maxy = Math.min(h - 1, Math.ceil(Math.max(y0, y1, y2)));
    if (minx > maxx || miny > maxy) return;
    // edge functions (positive inside for area < 0): e0 opposite v0 (edge v1->v2), ...
    const a0 = y1 - y2, b0 = x2 - x1;
    const a1 = y2 - y0, b1 = x0 - x2;
    const a2 = y0 - y1, b2 = x1 - x0;
    const px0 = minx + 0.5, py0 = miny + 0.5;
    let r0 = -(a0 * (px0 - x1) + b0 * (py0 - y1));
    let r1 = -(a1 * (px0 - x2) + b1 * (py0 - y2));
    let r2 = -(a2 * (px0 - x0) + b2 * (py0 - y0));
    const l0 = ecol && emask & 1 ? 1 / Math.hypot(a0, b0) : 0;
    const l1 = ecol && emask & 2 ? 1 / Math.hypot(a1, b1) : 0;
    const l2 = ecol && emask & 4 ? 1 / Math.hypot(a2, b2) : 0;
    for (let y = miny; y <= maxy; y++) {
      let w0 = r0, w1 = r1, w2 = r2;
      let o = y * w + minx;
      for (let x = minx; x <= maxx; x++, o++) {
        if (w0 >= 0 && w1 >= 0 && w2 >= 0) {
          const z = (w0 * z0 + w1 * z1 + w2 * z2) * ia;
          if (z > zb[o]) {
            zb[o] = z;
            id[o] = idv;
            px[o] = ecol && ((l0 && w0 * l0 < 0.9) || (l1 && w1 * l1 < 0.9) || (l2 && w2 * l2 < 0.9)) ? ecol : col;
          }
        }
        w0 -= a0;
        w1 -= a1;
        w2 -= a2;
      }
      r0 -= b0;
      r1 -= b1;
      r2 -= b2;
    }
  }
}
