/**
 * Depth axis of the single-well plot, possibly BROKEN: with "Selected zones only" the kept
 * intervals (the selected zones' runs in this well) are laid out one after another with a
 * short gap between non-contiguous ones. Depth labels stay true inside each segment.
 *
 * Display coordinate `u` (what the view window, zoom and pan work in):
 *   identity map: u = depth (MD or TVDSS)
 *   broken map:   u = segment.u0 + (depth - segment.a) inside a segment; NaN outside.
 */

export interface Segment {
  /** depth range on the axis (MD or TVDSS), a < b */
  a: number;
  b: number;
  /** display coordinate of `a` */
  u0: number;
}

export interface Gap {
  u0: number;
  u1: number;
  /** depth metres skipped between the two segments */
  skipped: number;
}

/** Intervals closer than this (m) are joined into one segment (adjacent zones). */
const JOIN = 0.5;

export class DepthMap {
  readonly broken: boolean;
  readonly segs: Segment[];
  readonly gapU: number;
  readonly totalU: number;

  private constructor(broken: boolean, segs: Segment[], gapU: number) {
    this.broken = broken;
    this.segs = segs;
    this.gapU = gapU;
    const last = segs[segs.length - 1];
    this.totalU = last ? last.u0 + (last.b - last.a) : 0;
  }

  static identity(): DepthMap {
    return new DepthMap(false, [], 0);
  }

  /** Broken axis over the union of `ranges` (any order, may overlap). Null when nothing is kept. */
  /** the same kept segments with another gap size (display units) */
  withGap(gapU: number): DepthMap {
    if (!this.broken || gapU === this.gapU) return this;
    let u = 0;
    const segs = this.segs.map((sg, i) => {
      const s = { a: sg.a, b: sg.b, u0: u + (i > 0 ? gapU : 0) };
      u = s.u0 + (sg.b - sg.a);
      return s;
    });
    return new DepthMap(true, segs, gapU);
  }

  static fromRanges(ranges: [number, number][]): DepthMap | null {
    const rs = ranges
      .map(([a, b]) => (a <= b ? [a, b] : [b, a]) as [number, number])
      .filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b))
      .sort((p, q) => p[0] - q[0]);
    if (!rs.length) return null;
    const merged: [number, number][] = [];
    for (const r of rs) {
      const cur = merged[merged.length - 1];
      if (cur && r[0] <= cur[1] + JOIN) cur[1] = Math.max(cur[1], r[1]);
      else merged.push([r[0], r[1]]);
    }
    const kept = merged.reduce((s, [a, b]) => s + (b - a), 0);
    // a gap reads as a gap at fit-all without eating the plot: ~3 % of the kept length
    const gapU = Math.max(kept * 0.03, 0.5);
    let u = 0;
    const segs: Segment[] = merged.map(([a, b], i) => {
      const s = { a, b, u0: u + (i > 0 ? gapU : 0) };
      u = s.u0 + (b - a);
      return s;
    });
    return new DepthMap(true, segs, gapU);
  }

  /** depth -> display coordinate (NaN when the depth is not shown) */
  toU(d: number): number {
    if (!this.broken) return d;
    for (const s of this.segs) if (d >= s.a - 1e-6 && d <= s.b + 1e-6) return s.u0 + (d - s.a);
    return NaN;
  }

  /** depth -> display coordinate, snapping a cut-out depth to the nearest kept one */
  toUNearest(d: number): number {
    if (!this.broken) return d;
    let best = 0;
    let bd = Infinity;
    for (const s of this.segs) {
      const cd = Math.min(s.b, Math.max(s.a, d));
      if (Math.abs(cd - d) < bd) {
        bd = Math.abs(cd - d);
        best = s.u0 + (cd - s.a);
      }
    }
    return best;
  }

  /** display coordinate -> depth, or null inside a gap */
  toD(u: number): number | null {
    if (!this.broken) return u;
    for (const s of this.segs) if (u >= s.u0 - 1e-6 && u <= s.u0 + (s.b - s.a) + 1e-6) return s.a + (u - s.u0);
    return null;
  }

  /** display coordinate -> depth, snapping a gap / outside position to the nearest kept depth */
  toDNearest(u: number): number {
    if (!this.broken) return u;
    let best = this.segs[0].a;
    let bd = Infinity;
    for (const s of this.segs) {
      const lo = s.u0;
      const hi = s.u0 + (s.b - s.a);
      const cu = Math.min(hi, Math.max(lo, u));
      const dist = Math.abs(cu - u);
      if (dist < bd) {
        bd = dist;
        best = s.a + (cu - s.u0);
      }
    }
    return best;
  }

  /** depth ranges visible in the display window [uTop, uBase] (one per segment touched) */
  visibleDepths(uTop: number, uBase: number): [number, number][] {
    if (!this.broken) return [[Math.min(uTop, uBase), Math.max(uTop, uBase)]];
    const out: [number, number][] = [];
    for (const s of this.segs) {
      const lo = Math.max(uTop, s.u0);
      const hi = Math.min(uBase, s.u0 + (s.b - s.a));
      if (hi >= lo) out.push([s.a + (lo - s.u0), s.a + (hi - s.u0)]);
    }
    return out;
  }

  /** a depth interval as display ranges: its parts inside the kept segments */
  pieces(a: number, b: number): [number, number][] {
    const lo = Math.min(a, b);
    const hi = Math.max(a, b);
    if (!this.broken) return [[lo, hi]];
    const out: [number, number][] = [];
    for (const s of this.segs) {
      const x = Math.max(lo, s.a);
      const y = Math.min(hi, s.b);
      if (y >= x) out.push([s.u0 + (x - s.a), s.u0 + (y - s.a)]);
    }
    return out;
  }

  gaps(): Gap[] {
    const out: Gap[] = [];
    for (let i = 1; i < this.segs.length; i++) {
      const p = this.segs[i - 1];
      const s = this.segs[i];
      out.push({ u0: p.u0 + (p.b - p.a), u1: s.u0, skipped: s.a - p.b });
    }
    return out;
  }
}
