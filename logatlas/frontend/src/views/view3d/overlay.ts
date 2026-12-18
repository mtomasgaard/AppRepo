/**
 * Screen-space overlay for the 3D view: well-name labels with greedy collision
 * avoidance, axis tick labels on the box edges facing the viewer, and the
 * orientation gizmo. Recomputed after every rendered frame (cheap: tens of labels).
 */
import * as THREE from 'three';
import type { Scene3D } from './scene';
import type { Tick } from './builders';

export interface PlacedLabel {
  key: string;
  text: string;
  /** top-left corner, CSS px */
  x: number;
  y: number;
  w: number;
  h: number;
  /** anchor point the label belongs to */
  ax: number;
  ay: number;
  strong?: boolean;
  /** other labels hidden under this one */
  more?: number;
  /** short well-type badge ('HA' high-angle, 'H' horizontal) */
  badge?: string;
  align?: 'left' | 'right' | 'center';
}

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
const overlaps = (a: Rect, b: Rect, pad = 2) =>
  a.x < b.x + b.w + pad && b.x < a.x + a.w + pad && a.y < b.y + b.h + pad && b.y < a.y + a.h + pad;

let ctx2d: CanvasRenderingContext2D | null = null;
const widthCache = new Map<string, number>();
/** Text width in CSS px for the overlay font (12px UI font; `bold` for emphasised labels). */
export function textWidth(text: string, bold = false, font = 'system-ui, -apple-system, "Segoe UI", sans-serif'): number {
  const k = (bold ? 'b|' : '|') + text;
  const hit = widthCache.get(k);
  if (hit !== undefined) return hit;
  ctx2d ??= document.createElement('canvas').getContext('2d');
  let w = text.length * 6.5;
  if (ctx2d) {
    ctx2d.font = `${bold ? 600 : 400} 12px ${font}`;
    w = ctx2d.measureText(text).width;
  }
  widthCache.set(k, w);
  return w;
}

export interface WellAnchor {
  name: string;
  pos: THREE.Vector3;
  /** placement priority: lower first */
  rank: number;
  badge?: string;
}

/** width a badge adds to a label (pill with 4px padding + 5px gap) */
export const badgeWidth = (b?: string) => (b ? textWidth(b) * 0.85 + 13 : 0);

const LABEL_H = 18;
const PADX = 6;

/**
 * Place well labels: highlighted / logged wells first, each tried right-above,
 * left-above, right-below and left-below its anchor. A label that fits nowhere is
 * dropped and counted on the label it collides with ("F-1 +4"), so a cluster of
 * platform wells reads as one labelled bundle instead of a pile of text.
 */
export function placeWellLabels(scene: Scene3D, anchors: WellAnchor[], highlighted: string | null, avoid: Rect[] = []): PlacedLabel[] {
  const { width, height } = scene.size;
  const placed: PlacedLabel[] = [];
  const tmp = new THREE.Vector3();
  const sorted = [...anchors].sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name));
  for (const a of sorted) {
    const p = scene.project(a.pos, tmp);
    if (!p || p.x < -20 || p.y < -20 || p.x > width + 20 || p.y > height + 20) continue;
    const strong = a.name === highlighted;
    const w = textWidth(a.name, strong) + 2 * PADX + badgeWidth(a.badge);
    const cands: [number, number, 'left' | 'right'][] = [
      [p.x + 6, p.y - LABEL_H - 4, 'left'],
      [p.x - 6 - w, p.y - LABEL_H - 4, 'right'],
      [p.x + 6, p.y + 4, 'left'],
      [p.x - 6 - w, p.y + 4, 'right'],
    ];
    let done = false;
    for (const [x, y, align] of cands) {
      const r = { x, y, w, h: LABEL_H };
      if (x < 2 || y < 2 || x + w > width - 2 || y + LABEL_H > height - 2) continue;
      if (placed.some((q) => overlaps(q, r)) || avoid.some((q) => overlaps(q, r))) continue;
      placed.push({ key: a.name, text: a.name, ...r, ax: p.x, ay: p.y, strong, align, badge: a.badge });
      done = true;
      break;
    }
    if (!done) {
      // count it on the nearest placed label
      let best: PlacedLabel | null = null;
      let bd = Infinity;
      for (const q of placed) {
        const d = Math.hypot(q.ax - p.x, q.ay - p.y);
        if (d < bd) {
          bd = d;
          best = q;
        }
      }
      if (best && bd < 80) best.more = (best.more ?? 0) + 1;
    }
  }
  // widen labels that gained a "+n" suffix; a lower-priority label the wider one now
  // covers is folded into its count (placed[] is in priority order)
  const out: PlacedLabel[] = [];
  for (const q of placed) {
    if (out.some((o) => overlaps(o, q))) {
      const owner = out.find((o) => overlaps(o, q))!;
      owner.more = (owner.more ?? 0) + 1 + (q.more ?? 0);
      owner.w = textWidth(owner.text, owner.strong) + 2 * PADX + badgeWidth(owner.badge) + textWidth(` +${owner.more}`) + 2;
      owner.x = Math.max(2, Math.min(owner.x, width - 2 - owner.w));
      continue;
    }
    if (q.more) {
      q.w += textWidth(` +${q.more}`) + 2;
      if (q.align === 'right') q.x -= textWidth(` +${q.more}`) + 2;
      q.x = Math.max(2, Math.min(q.x, width - 2 - q.w));
    }
    out.push(q);
  }
  return out;
}

export interface Box {
  X0: number;
  X1: number;
  Y0: number;
  Y1: number;
  Zt: number;
  Zb: number;
}

export interface AxisLabels {
  ticks: PlacedLabel[];
  titles: PlacedLabel[];
}

/**
 * Tick labels on one edge per axis: easting / northing along the bottom edges on the
 * viewer's side, depth on the left-most vertical edge. Labels are pushed outward from
 * the box centre; overlapping ones are dropped.
 */
export function placeAxisLabels(
  scene: Scene3D,
  box: Box,
  ticks: Tick[],
  fmt: { x: (v: number) => string; y: (v: number) => string; z: (v: number) => string },
  titles: { x: string; y: string; z: string },
  /** screen areas taken by HTML controls (toolbar, legend...) */
  avoid: Rect[] = [],
): AxisLabels {
  const cam = scene.camera.position;
  const cx = (box.X0 + box.X1) / 2, cy = (box.Y0 + box.Y1) / 2, cz = (box.Zt + box.Zb) / 2;
  const centre = scene.project(new THREE.Vector3(cx, cy, cz));
  if (!centre) return { ticks: [], titles: [] };
  const tmp = new THREE.Vector3();
  const { width, height } = scene.size;
  const onScreen = (v: THREE.Vector3) => {
    const p = scene.project(v, tmp);
    return !!p && p.x > 10 && p.x < width - 10 && p.y > 10 && p.y < height - 10;
  };
  /** first candidate edge (in preference order) with the most ticks on screen */
  const pick = <E>(cands: E[], pos: (e: E, s: number) => THREE.Vector3, axis: Tick['axis']): E => {
    let best = cands[0], bestN = -1;
    for (const c of cands) {
      const n = ticks.filter((t) => t.axis === axis && onScreen(pos(c, t.s))).length;
      if (n > bestN) {
        best = c;
        bestN = n;
      }
    }
    return best;
  };
  // horizontal axes: the bottom edge on the viewer's side, else the top edge on that
  // side (far edges would put labels in the middle of the content)
  const yNear = cam.y < cy ? box.Y0 : box.Y1;
  const xNear = cam.x <= cx + 1e-6 ? box.X0 : box.X1;
  const xEdge = pick([[yNear, box.Zb], [yNear, box.Zt]], (e, s) => tmp.set(s, e[0], e[1]), 'x');
  const yEdge = pick([[xNear, box.Zb], [xNear, box.Zt]], (e, s) => tmp.set(e[0], s, e[1]), 'y');
  // depth: vertical edges, left-most on screen first
  const verticals = ([[box.X0, box.Y0], [box.X1, box.Y0], [box.X1, box.Y1], [box.X0, box.Y1]] as [number, number][])
    .map((v) => ({ v, x: scene.project(tmp.set(v[0], v[1], cz))?.x ?? Infinity }))
    .sort((a, b) => a.x - b.x)
    .map((o) => o.v);
  const zEdge = pick(verticals, (e, s) => tmp.set(e[0], e[1], s), 'z');
  const at = (axis: Tick['axis'], s: number): THREE.Vector3 =>
    axis === 'x'
      ? new THREE.Vector3(s, xEdge[0], xEdge[1])
      : axis === 'y'
        ? new THREE.Vector3(yEdge[0], s, yEdge[1])
        : new THREE.Vector3(zEdge[0], zEdge[1], s);

  const placed: PlacedLabel[] = [];
  const blocked = (r: Rect) => placed.some((q) => overlaps(q, r, 4)) || avoid.some((q) => overlaps(q, r, 2));
  const place = (key: string, text: string, pos: THREE.Vector3, dist: number, list: PlacedLabel[], strong = false) => {
    const p = scene.project(pos);
    if (!p) return;
    let dx = p.x - centre.x, dy = p.y - centre.y;
    const len = Math.hypot(dx, dy) || 1;
    dx /= len;
    dy /= len;
    const w = textWidth(text, strong) + 4;
    const h = 16;
    // centre of the label pushed out along (dx, dy), keeping clear of the edge; when
    // that leaves the canvas (box edge near the border) put it on the inner side
    const rectAt = (sgn: number) => {
      const lx = p.x + sgn * dx * (dist + (Math.abs(dx) * w) / 2);
      const ly = p.y + sgn * dy * (dist + (Math.abs(dy) * h) / 2);
      return { x: lx - w / 2, y: ly - h / 2, w, h };
    };
    const inside = (q: Rect) => q.x >= 0 && q.y >= 0 && q.x + q.w <= width && q.y + q.h <= height;
    let r = rectAt(1);
    if (!inside(r)) r = rectAt(-1);
    if (!inside(r)) return;
    if (blocked(r)) return;
    const lab = { key, text, ...r, ax: p.x, ay: p.y, strong, align: 'center' as const };
    placed.push(lab);
    list.push(lab);
  };
  const tickLabels: PlacedLabel[] = [];
  const titleLabels: PlacedLabel[] = [];
  // titles first so they claim the mid-edge spot
  place('tx', titles.x, at('x', (box.X0 + box.X1) / 2), 30, titleLabels, true);
  place('ty', titles.y, at('y', (box.Y0 + box.Y1) / 2), 30, titleLabels, true);
  for (const t of ticks) {
    const f = t.axis === 'x' ? fmt.x : t.axis === 'y' ? fmt.y : fmt.z;
    place(`${t.axis}${t.value}`, f(t.value), at(t.axis, t.s), 8, tickLabels);
  }
  // depth title above the depth edge's top end
  const top = scene.project(new THREE.Vector3(zEdge[0], zEdge[1], box.Zt));
  if (top) {
    const w = textWidth(titles.z, true) + 4;
    const r = { x: top.x - w / 2, y: top.y - 30, w, h: 16 };
    if (r.y > 0 && r.x > 0 && r.x + r.w < width && !blocked(r)) {
      const lab = { key: 'tz', text: titles.z, ...r, ax: top.x, ay: top.y, strong: true, align: 'center' as const };
      titleLabels.push(lab);
    }
  }
  return { ticks: tickLabels, titles: titleLabels };
}

export interface GizmoAxis {
  key: 'E' | 'N' | 'Up';
  /** screen direction (y down), unit-ish length */
  dx: number;
  dy: number;
  /** pointing toward the viewer */
  front: boolean;
}

/** World E / N / Up directions as seen by the camera (for the orientation gizmo). */
export function gizmoAxes(camera: THREE.Camera): GizmoAxis[] {
  const m = camera.matrixWorldInverse;
  const out: GizmoAxis[] = [];
  const v = new THREE.Vector3();
  for (const [key, x, y, z] of [['E', 1, 0, 0], ['N', 0, 1, 0], ['Up', 0, 0, 1]] as const) {
    v.set(x, y, z).transformDirection(m);
    out.push({ key, dx: v.x, dy: -v.y, front: v.z > 0 });
  }
  return out;
}
