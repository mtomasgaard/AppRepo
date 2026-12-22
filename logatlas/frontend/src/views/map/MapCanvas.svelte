<!--
  The map canvas: equal-aspect projected coordinates, pan / zoom (d3-zoom: wheel + drag,
  double-click or the fit button to fit), coordinate ticks in km along the frame, scale bar
  and north arrow. Layers bottom-up: surface raster or grid cells, contour lines, grid
  outline, project polylines, well trajectories (filter zones in zone colours), zone-value
  markers and collision-free well labels.

  Everything is drawn on one HiDPI canvas, redrawn on requestAnimationFrame; the surface is
  a cached image so panning stays smooth. Hit-testing is done here; the parent says what a
  hit means through `tooltip` and `onpick`.

  Linked views (docs/linked-views.md): while something is marked, the marked stretches of
  every path are drawn in their own colour inside a marking-colour casing and the rest of the
  used path recedes; a ring around each well shows the marked share of its samples. Shift-click
  a well, or drag a lasso with Shift (add) / Alt (subtract) / the Mark tool, to mark from here;
  the parent turns those gestures into marking clauses (`onmarkwell`, `onlasso`).
-->
<script lang="ts" module>
  import type { Box, Extent, Raster } from './geo';

  export interface Marker {
    well: string;
    /** local world coordinates */
    x: number;
    y: number;
    /** null = hollow (no value) */
    fill: string | null;
    /** printed next to the marker when value labels are on */
    text: string | null;
  }
  export interface TrajectoryPath {
    name: string;
    x: Float64Array; // local
    y: Float64Array; // local
    zone: Int16Array;
    md: Float32Array;
    /** MD runs passing the filter; null = the whole path is used */
    pass: [number, number][] | null;
    /** marked MD runs (flat [start, end, ...]); null = none on this well */
    mark?: ArrayLike<number> | null;
  }
  /** curve values along a path, colours already on the shared scale ('' = no value) */
  export interface Lateral {
    name: string;
    x: Float64Array; // local
    y: Float64Array; // local
    md: Float32Array;
    color: string[];
    /** MD gap (m) that breaks the painted line */
    maxGap: number;
    /** per point: 1 = marked; null = nothing is marked */
    mark?: Uint8Array | null;
  }
  /** a lasso kept as part of the marking, local world coordinates */
  export interface MarkArea {
    points: [number, number][];
    kind: 'in' | 'out';
  }
  export interface GridCells {
    /** n x 4 x 2 local corner coordinates */
    quads: Float32Array;
    /** colour index per quad into `palette` (255 = no colour) */
    color: Uint8Array;
    palette: string[];
  }
  export interface Contour {
    level: number;
    segs: Float64Array;
    label: string;
  }
  export interface Arrow {
    x: number;
    y: number;
    /** degrees clockwise from north */
    azimuth: number;
    label: string;
  }
  export type Hit =
    | { kind: 'well'; well: string; onMarker: boolean }
    | { kind: 'grid'; index: number; wx: number; wy: number }
    | { kind: 'map'; wx: number; wy: number };
  export interface TipContent {
    title: string;
    subtitle?: string;
    rows: TipRow[];
  }
  export type { Box, Extent, Raster };
</script>

<script lang="ts">
  import type { Snippet } from 'svelte';
  import { untrack } from 'svelte';
  import { select } from 'd3-selection';
  import { zoom as d3zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from 'd3-zoom';
  import type { MapPolyline } from '$lib/api/types';
  import { chartTheme, zoneColorByCode, withAlpha } from '$lib/charts/colors';
  import { setupCanvas, crisp } from '$lib/charts/canvas';
  import { resize } from '$lib/charts/resize';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { splitByRuns } from '$lib/link/runs';
  import { simplify } from '$lib/plots/lasso';
  import { PERF } from '$lib/perf';
  import { brushMode, type BrushMode } from '$lib/state/marking.svelte';
  import {
    coordLabel, fitView, fromX, fromY, inQuad, niceStep, placeLabels, scaleBar, segDist, ticks, toX, toY,
    type LabelItem, type View,
  } from './geo';

  interface Props {
    origin: [number, number];
    /** extent to fit, local coordinates */
    extent: Extent;
    /** px taken by overlays (top bar; legend at the bottom right): the fit keeps the data clear of them */
    insets?: { top: number; right: number; bottom: number };
    /** "fit" pressed while already fitted: the view offers its other extent (all wells) */
    onfitagain?: () => void;
    polylines: MapPolyline[];
    trajectories: TrajectoryPath[];
    /** wells in the global filter (others recede) */
    activeWells: Set<string>;
    /** zone codes of the global filter: emphasised along the trajectories */
    zoneCodes: Set<number>;
    /** well -> label anchor (local coords), wells without one are labelled at their path end */
    markers: Marker[];
    raster: Raster | null;
    laterals: Lateral[];
    rasterOpacity?: number;
    contours: Contour[];
    grid: GridCells | null;
    gridOutline: { xy: Float64Array; hole: boolean }[];
    arrow: Arrow | null;
    highlighted: string | null;
    showTrajectories: boolean;
    showLabels: boolean;
    /** draw only the path parts inside the filter's zones (no overburden, no surface dots) */
    zonesOnly?: boolean;
    /** zones-only mode: where each well enters the selected zones (label anchor + quiet ring) */
    entries?: Map<string, { x: number; y: number }> | null;
    /** surface locations to draw as small markers (wellheads / platform slots) */
    heads?: { well: string; x: number; y: number }[];
    tooltip: (hit: Hit) => TipContent | null;
    onpick: (well: string | null) => void;
    /** overlays (legends, colour bars, notices) */
    children?: Snippet;
    stale?: boolean;
    /** linked views: something is marked (unmarked path parts recede) */
    marking?: boolean;
    /** well -> marked share (0..1) of its samples in the filter */
    markShare?: Map<string, number> | null;
    /** lassos that are part of the marking */
    markAreas?: MarkArea[];
    /** Shift-click (or a click with the Mark tool) on a well */
    onmarkwell?: (well: string) => void;
    /** a lasso was drawn: local world coordinates and how it combines */
    onlasso?: (points: [number, number][], mode: BrushMode) => void;
    /** a click on empty map with the Mark tool: drop the selections made on the map */
    onclearmark?: () => void;
  }
  let {
    origin, extent, insets = { top: 0, right: 0, bottom: 0 }, onfitagain, polylines, trajectories, activeWells, zoneCodes, markers, raster, laterals, rasterOpacity = 1, contours,
    grid, gridOutline, arrow, highlighted, showTrajectories, showLabels, tooltip, onpick, children, stale = false,
    zonesOnly = false, entries = null, heads = [],
    marking = false, markShare = null, markAreas = [], onmarkwell, onlasso, onclearmark,
  }: Props = $props();

  const BAND = 22; // tick band along the bottom and left edges
  const R = 5; // marker radius (10 px marker + 2 px ring)

  let canvas: HTMLCanvasElement;
  let size = $state({ width: 0, height: 0 });
  let transform = $state.raw<ZoomTransform>(zoomIdentity);
  let hover = $state.raw<{ hit: Hit; x: number; y: number } | null>(null);
  let zoomer: ZoomBehavior<HTMLCanvasElement, unknown> | null = null;

  const inner = $derived({ x: BAND, y: 0, w: Math.max(10, size.width - BAND), h: Math.max(10, size.height - BAND) });
  /**
   * The fit: the extent in the part of the canvas no overlay covers - below the top bar, and either
   * above the legend or left of it, whichever shows the data larger (UX-02). It follows the canvas
   * size (dock opened, window resized) until the user pans or zooms; "fit" returns to it.
   */
  const fitted = $derived.by(() => {
    const top = inner.y + Math.min(insets.top, inner.h * 0.4);
    const h = inner.h - (top - inner.y);
    const above = { x: inner.x, y: top, w: inner.w, h: Math.max(10, h - Math.min(insets.bottom, h * 0.5)) };
    const beside = { x: inner.x, y: top, w: Math.max(10, inner.w - Math.min(insets.right, inner.w * 0.5)), h };
    const pad = insets.top || insets.bottom ? 16 : 36;
    const a = fitView(extent, above.x, above.y, above.w, above.h, pad);
    const b = fitView(extent, beside.x, beside.y, beside.w, beside.h, pad);
    return a.s >= b.s ? a : b;
  });
  /** the fit the user's pan / zoom is relative to: frozen while they have moved the map */
  let held = $state.raw<View | null>(null);
  const userMoved = $derived(transform.k !== 1 || transform.x !== 0 || transform.y !== 0);
  const base = $derived(userMoved && held ? held : fitted);
  $effect(() => {
    const f = fitted;
    if (!untrack(() => userMoved)) held = f;
  });
  const view = $derived<View>({
    s: base.s * transform.k,
    x0: transform.x + transform.k * base.x0,
    y0: transform.y + transform.k * base.y0,
  });

  // ------------------------------------------------------------------ zoom
  $effect(() => {
    const z = d3zoom<HTMLCanvasElement, unknown>()
      .scaleExtent([0.4, 400])
      .clickDistance(4)
      // Shift / Alt drags and the Mark tool draw a lasso instead of panning
      .filter((e: Event) => (e.type === 'wheel' || (!(e as MouseEvent).button && !lassoGesture(e as MouseEvent))) && e.type !== 'dblclick')
      .on('zoom', (e) => (transform = e.transform));
    zoomer = z;
    const sel = select(canvas);
    sel.call(z).on('dblclick.zoom', null);
    return () => {
      sel.on('.zoom', null);
    };
  });

  // a new extent to fit (other zone / project): reset the zoom so the fit applies
  $effect(() => {
    void extent;
    untrack(fit);
  });

  function fit() {
    if (zoomer) select(canvas).call(zoomer.transform, zoomIdentity);
  }
  /** the fit button / double-click: back to the fit; when already there, the other extent */
  function fitOrCycle() {
    if (!userMoved && onfitagain) onfitagain();
    else fit();
  }
  function zoomBy(f: number) {
    if (zoomer) select(canvas).call(zoomer.scaleBy, f, [inner.x + inner.w / 2, inner.y + inner.h / 2]);
  }

  // ------------------------------------------------------------- labels
  let measureCtx: CanvasRenderingContext2D | null = null;
  function textWidth(t: string, bold = false): number {
    measureCtx ??= document.createElement('canvas').getContext('2d');
    measureCtx!.font = `${bold ? 600 : 400} 11px ${chartTheme().fontFamily}`;
    return measureCtx!.measureText(t).width;
  }

  const markerByWell = $derived(new Map(markers.map((m) => [m.well, m])));
  /** where each well is labelled: its marker, else the end of its path */
  const anchors = $derived.by(() => {
    const out = new Map<string, { x: number; y: number; marker: boolean }>();
    for (const t of trajectories) {
      if (!activeWells.has(t.name)) continue;
      const n = t.x.length;
      const e = entries?.get(t.name);
      if (e) out.set(t.name, { x: e.x, y: e.y, marker: false });
      else if (n && !zonesOnly) out.set(t.name, { x: t.x[n - 1], y: t.y[n - 1], marker: false });
    }
    for (const m of markers) out.set(m.well, { x: m.x, y: m.y, marker: true });
    return out;
  });

  interface Placed {
    well: string;
    box: Box;
    text: string;
    bold: boolean;
  }
  function layoutLabels(v: View): Placed[] {
    if (!showLabels && !highlighted) return [];
    const items: (LabelItem & { text: string; bold: boolean })[] = [];
    const obstacles: Box[] = [];
    for (const m of markers) {
      const sx = toX(v, m.x);
      const sy = toY(v, m.y);
      obstacles.push({ x: sx - R - 1, y: sy - R - 1, w: 2 * R + 2, h: 2 * R + 2 });
    }
    if (arrow) {
      const g = arrowGeometry(v, arrow);
      const w = textWidth(arrow.label, true) + 6;
      obstacles.push({ x: g.right ? g.tx : g.tx - w, y: g.ey - 8, w, h: 16 });
      obstacles.push({ x: Math.min(g.bx, g.ex) - 4, y: Math.min(g.by, g.ey) - 4, w: Math.abs(g.ex - g.bx) + 8, h: Math.abs(g.ey - g.by) + 8 });
    }
    for (const [well, a] of anchors) {
      const isHi = well === highlighted;
      if (!showLabels && !isHi) continue;
      const m = markerByWell.get(well);
      const text = m?.text ? `${well}  ${m.text}` : well;
      const sx = toX(v, a.x);
      const sy = toY(v, a.y);
      items.push({
        id: well, x: sx, y: sy, r: a.marker ? R + 4 : 5, w: textWidth(text, isHi) + 4, h: 14,
        priority: isHi ? 1e6 : m?.fill ? 2 : m ? 1 : 0,
        text, bold: isHi,
      });
    }
    const placed = placeLabels(items, obstacles, { x: inner.x + 2, y: inner.y + 2, w: inner.w - 4, h: inner.h - 4 });
    return items.filter((it) => placed.has(it.id)).map((it) => ({ well: it.id, box: placed.get(it.id)!, text: it.text, bold: it.bold }));
  }
  let lastLabels: Placed[] = [];

  // --------------------------------------------------------------- draw
  let frame = 0;
  function requestDraw() {
    if (!frame) frame = requestAnimationFrame(() => {
      frame = 0;
      draw();
    });
  }
  $effect(() => () => cancelAnimationFrame(frame));

  /*
   * Two layers. The map content (everything but the pointer's hover marks, the lasso being drawn
   * and the frame) is drawn into an offscreen canvas only when what it shows changes; a frame is
   * that bitmap plus the overlay. While the view moves (pan / zoom) and the content takes long to
   * draw (many wells), the bitmap is moved / scaled with the view and the content is redrawn
   * once the view has rested for MOTION_REST ms - the map follows the pointer at the frame rate
   * whatever the field size. Small maps that draw quickly are redrawn on every move, as before.
   */
  let layer: HTMLCanvasElement | null = null;
  let baseView: View | null = null;
  let baseDirty = true;
  let baseMs = 0;
  let restTimer: ReturnType<typeof setTimeout> | undefined;
  const MOTION_REST = PERF.mapMotionRestMs;
  /** a full content draw slower than this moves the bitmap while the view moves */
  const SLOW_DRAW_MS = PERF.mapSlowDrawMs;
  $effect(() => () => clearTimeout(restTimer));

  $effect(() => {
    // dependencies of the content layer
    void [size, raster, laterals, rasterOpacity, contours, grid, gridOutline, polylines, trajectories, activeWells,
      zoneCodes, markers, arrow, highlighted, showTrajectories, showLabels, zonesOnly, entries, heads, chartTheme(),
      marking, markShare, markAreas];
    untrack(() => {
      baseDirty = true;
      requestDraw();
    });
  });
  $effect(() => {
    // dependencies of a frame only
    void [view, hover, lasso];
    untrack(requestDraw);
  });

  const sameView = (a: View | null, b: View) => !!a && a.s === b.s && a.x0 === b.x0 && a.y0 === b.y0;

  function draw() {
    const { width, height } = size;
    if (!canvas || width < 20 || height < 20) return;
    const v = view;
    if (baseDirty || !layer || (!sameView(baseView, v) && baseMs < SLOW_DRAW_MS)) drawBase(v, width, height);
    else if (!sameView(baseView, v)) {
      clearTimeout(restTimer);
      restTimer = setTimeout(() => {
        restTimer = undefined;
        baseDirty = true;
        requestDraw();
      }, MOTION_REST);
    }
    compose(v, width, height);
  }

  /** the frame: the content bitmap (moved / scaled if the view moved since), hover marks, lasso, frame */
  function compose(v: View, width: number, height: number) {
    const ctx = setupCanvas(canvas, width, height);
    const t = chartTheme();
    const bv = baseView!;
    if (sameView(bv, v)) ctx.drawImage(layer!, 0, 0, width, height);
    else {
      ctx.fillStyle = t.surface;
      ctx.fillRect(0, 0, width, height);
      ctx.save();
      ctx.beginPath();
      ctx.rect(inner.x, inner.y, inner.w, inner.h);
      ctx.clip();
      const k = v.s / bv.s;
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(layer!, v.x0 - k * bv.x0, v.y0 - k * bv.y0, width * k, height * k);
      ctx.restore();
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(inner.x, inner.y, inner.w, inner.h);
    ctx.clip();
    drawHover(ctx, v, t);
    drawLasso(ctx, t);
    ctx.restore();
    drawFrame(ctx, v, t, width, height);
  }

  /** what the pointer is over: a ring on the well's marker (its label if it had no room), the grid cell */
  function drawHover(ctx: CanvasRenderingContext2D, v: View, t: ReturnType<typeof chartTheme>) {
    const h = hover?.hit;
    if (!h) return;
    if (h.kind === 'grid' && grid) {
      const q = grid.quads;
      const o = h.index * 8;
      ctx.beginPath();
      ctx.moveTo(toX(v, q[o]), toY(v, q[o + 1]));
      for (let k = 1; k < 4; k++) ctx.lineTo(toX(v, q[o + 2 * k]), toY(v, q[o + 2 * k + 1]));
      ctx.closePath();
      ctx.strokeStyle = t.ink;
      ctx.lineWidth = 1.5;
      ctx.stroke();
      return;
    }
    if (h.kind !== 'well' || h.well === highlighted) return;
    const m = markerByWell.get(h.well);
    if (m) {
      ctx.beginPath();
      ctx.arc(toX(v, m.x), toY(v, m.y), R + (marking && (markShare?.get(m.well) ?? 0) > 0 ? 7.5 : 3.5), 0, Math.PI * 2);
      ctx.strokeStyle = t.ink2;
      ctx.lineWidth = 1.25;
      ctx.stroke();
    }
    const a = anchors.get(h.well);
    if (showLabels && a && sameView(baseView, v) && !lastLabels.some((l) => l.well === h.well)) {
      const text = m?.text ? `${h.well}  ${m.text}` : h.well;
      const x = toX(v, a.x) + (a.marker ? R + 6 : 7);
      const y = toY(v, a.y);
      ctx.font = `400 11px ${t.fontFamily}`;
      ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round';
      ctx.strokeStyle = withAlpha(t.surface, 0.9);
      ctx.lineWidth = 3;
      ctx.strokeText(text, x, y);
      ctx.fillStyle = activeWells.has(h.well) ? t.ink : t.ink2;
      ctx.fillText(text, x, y);
    }
  }

  function drawLasso(ctx: CanvasRenderingContext2D, t: ReturnType<typeof chartTheme>) {
    if (!lasso || !lasso.moved) return;
    ctx.beginPath();
    lasso.pts.forEach(([a, b], i) => (i ? ctx.lineTo(a, b) : ctx.moveTo(a, b)));
    ctx.closePath();
    ctx.fillStyle = lasso.mode === 'subtract' ? withAlpha(t.surface, 0.5) : withAlpha(t.mark, 0.12);
    ctx.fill();
    ctx.strokeStyle = t.mark;
    ctx.lineWidth = 1.25;
    ctx.setLineDash(lasso.mode === 'subtract' ? [4, 3] : []);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  /** the content layer, drawn into the offscreen bitmap for view `v` */
  function drawBase(v: View, width: number, height: number) {
    const t0 = performance.now();
    layer ??= document.createElement('canvas');
    const ctx = setupCanvas(layer, width, height);
    const t = chartTheme();
    ctx.fillStyle = t.surface;
    ctx.fillRect(0, 0, width, height);

    ctx.save();
    ctx.beginPath();
    ctx.rect(inner.x, inner.y, inner.w, inner.h);
    ctx.clip();

    // surface raster
    if (raster) {
      const { ext } = raster;
      ctx.imageSmoothingEnabled = true;
      ctx.globalAlpha = rasterOpacity;
      ctx.drawImage(raster.canvas, toX(v, ext.xmin), toY(v, ext.ymax), (ext.xmax - ext.xmin) * v.s, (ext.ymax - ext.ymin) * v.s);
      ctx.globalAlpha = 1;
    }
    // grid cells, batched by colour
    if (grid) drawGrid(ctx, v, grid);

    // contour lines (their labels go on last, clear of wells and well labels)
    if (contours.length) drawContourLines(ctx, v, t.ink, t.surface);

    // grid outline
    if (gridOutline.length) {
      // quiet: the outline follows cell edges, which reads as a heavy band at field scale
      ctx.strokeStyle = withAlpha(t.ink3, 0.55);
      ctx.lineWidth = 1;
      ctx.setLineDash([]);
      for (const ring of gridOutline) {
        ctx.beginPath();
        const xy = ring.xy;
        for (let i = 0; i < xy.length; i += 2) {
          const sx = toX(v, xy[i] - origin[0]);
          const sy = toY(v, xy[i + 1] - origin[1]);
          if (i) ctx.lineTo(sx, sy);
          else ctx.moveTo(sx, sy);
        }
        ctx.closePath();
        ctx.stroke();
      }
    }
    // project polylines (field outline...)
    ctx.lineJoin = 'round';
    for (const pl of polylines) {
      ctx.beginPath();
      for (let i = 0; i < pl.x.length; i++) {
        const sx = toX(v, pl.x[i] - origin[0]);
        const sy = toY(v, pl.y[i] - origin[1]);
        if (i) ctx.lineTo(sx, sy);
        else ctx.moveTo(sx, sy);
      }
      if (pl.closed) ctx.closePath();
      // quiet: outlines are context, the wells and the surface are the content
      ctx.strokeStyle = t.ink2;
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    if (arrow) drawArrow(ctx, v, arrow, t.ink, t.surface);

    // lassos that are part of the marking, under the wells
    if (markAreas.length) drawAreas(ctx, v);

    // trajectories
    markedPieces = [];
    if (showTrajectories) {
      for (const tr of trajectories) if (tr.name !== highlighted) drawTrajectory(ctx, v, tr, false);
    }
    const hiTraj = trajectories.find((tr) => tr.name === highlighted);
    if (hiTraj) drawTrajectory(ctx, v, hiTraj, true);

    if (laterals.length) drawLaterals(ctx, v);
    // marked stretches on top of every path
    if (markedPieces.length) drawMarked(ctx, v);

    // wellheads / platform slots
    if (heads.length) {
      const seen = new Set<string>();
      for (const h of heads) {
        const sx = toX(v, h.x);
        const sy = toY(v, h.y);
        const key = `${Math.round(sx / 2)},${Math.round(sy / 2)}`;
        const hi = h.well === highlighted;
        if (seen.has(key) && !hi) continue;
        seen.add(key);
        ctx.beginPath();
        ctx.rect(sx - 3.5, sy - 3.5, 7, 7);
        ctx.fillStyle = t.surface;
        ctx.fill();
        ctx.beginPath();
        ctx.rect(sx - 2.25, sy - 2.25, 4.5, 4.5);
        ctx.fillStyle = hi ? t.highlight : activeWells.has(h.well) ? t.ink2 : t.ink3;
        ctx.fill();
      }
    }
    // zones-only mode: a quiet ring where each well enters the selected zones
    if (entries) {
      const marked = new Set(markers.map((m) => m.well));
      for (const [well, e] of entries) {
        if (marked.has(well)) continue;
        const sx = toX(v, e.x);
        const sy = toY(v, e.y);
        ctx.beginPath();
        ctx.arc(sx, sy, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = t.surface;
        ctx.fill();
        ctx.strokeStyle = well === highlighted ? t.highlight : t.ink2;
        ctx.lineWidth = well === highlighted ? 2 : 1.25;
        ctx.stroke();
      }
    }

    // markers
    for (const m of markers) {
      const sx = toX(v, m.x);
      const sy = toY(v, m.y);
      const hi = m.well === highlighted;
      const r = m.fill ? R : R - 1.5;
      ctx.beginPath();
      ctx.arc(sx, sy, r + 2, 0, Math.PI * 2);
      ctx.fillStyle = t.surface;
      ctx.fill();
      ctx.beginPath();
      ctx.arc(sx, sy, R, 0, Math.PI * 2);
      if (m.fill) {
        ctx.fillStyle = m.fill;
        ctx.fill();
        // faint ink edge: a marker matching the surface under it must still read as a marker
        ctx.strokeStyle = withAlpha(t.ink, 0.45);
        ctx.lineWidth = 1;
        ctx.stroke();
      } else {
        // no value: smaller gray dot (the reason is in the tooltip)
        ctx.beginPath();
        ctx.arc(sx, sy, R - 1.5, 0, Math.PI * 2);
        ctx.fillStyle = t.other;
        ctx.fill();
      }
      if (marking && !(markShare?.get(m.well) ?? 0)) {
        // nothing of this well is marked: the marker recedes under a surface veil
        ctx.beginPath();
        ctx.arc(sx, sy, R + 0.5, 0, Math.PI * 2);
        ctx.fillStyle = withAlpha(t.surface, 0.62);
        ctx.fill();
      }
      if (hi) {
        ctx.beginPath();
        ctx.arc(sx, sy, R + (marking && (markShare?.get(m.well) ?? 0) > 0 ? 7.5 : 3.5), 0, Math.PI * 2);
        ctx.strokeStyle = t.highlight;
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }
    // marked share of each well: a ring gauge around its marker (or where it is labelled)
    if (marking && markShare) {
      for (const [well, a] of anchors) {
        const share = markShare.get(well) ?? 0;
        if (!(share > 0)) continue;
        const sx = toX(v, a.x);
        const sy = toY(v, a.y);
        const r = a.marker ? R + 4 : 7;
        ctx.lineCap = 'butt';
        ctx.beginPath();
        ctx.arc(sx, sy, r, 0, Math.PI * 2);
        ctx.strokeStyle = withAlpha(t.surface, 0.9);
        ctx.lineWidth = 4.5;
        ctx.stroke();
        ctx.strokeStyle = withAlpha(t.mark, 0.28);
        ctx.lineWidth = 2.5;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(sx, sy, r, -Math.PI / 2, -Math.PI / 2 + Math.max(0.3, Math.min(1, share) * Math.PI * 2));
        ctx.strokeStyle = t.mark;
        ctx.lineWidth = 2.5;
        ctx.stroke();
      }
    }

    // labels
    lastLabels = layoutLabels(v);
    if (contours.length) drawContourLabels(ctx, v, t.ink, t.surface);
    ctx.font = `400 11px ${t.fontFamily}`;
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    for (const l of lastLabels) {
      ctx.font = `${l.bold ? 600 : 400} 11px ${t.fontFamily}`;
      const ty = l.box.y + l.box.h / 2;
      ctx.strokeStyle = withAlpha(t.surface, 0.9);
      ctx.lineWidth = 3;
      ctx.strokeText(l.text, l.box.x + 2, ty);
      ctx.fillStyle = activeWells.has(l.well) ? t.ink : t.ink2;
      ctx.fillText(l.text, l.box.x + 2, ty);
    }
    ctx.restore();
    baseView = v;
    baseDirty = false;
    baseMs = performance.now() - t0;
  }

  function drawTrajectory(ctx: CanvasRenderingContext2D, v: View, tr: TrajectoryPath, hi: boolean) {
    const t = chartTheme();
    const n = tr.x.length;
    if (!n) return;
    const active = activeWells.has(tr.name);
    const path = () => {
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const sx = toX(v, tr.x[i]);
        const sy = toY(v, tr.y[i]);
        if (i) ctx.lineTo(sx, sy);
        else ctx.moveTo(sx, sy);
      }
    };
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    if (!zonesOnly && (active || hi)) {
      path();
      ctx.strokeStyle = withAlpha(t.surface, hi ? 0.8 : 0.45);
      ctx.lineWidth = hi ? 6 : 3.5;
      ctx.stroke();
    }
    if (!zonesOnly) {
      path();
      ctx.strokeStyle = hi ? t.highlight : active ? t.ink2 : withAlpha(t.ink3, 0.6);
      ctx.lineWidth = hi ? 2.5 : active ? 1.25 : 1;
      ctx.stroke();
    }
    // parts inside the filter's zones: zone colour where the samples pass the filter, a thin
    // dashed trace where the data-quality filter (or a cutoff) excludes them
    if (active || hi) {
      const used: Piece[] = [];
      const excluded: Piece[] = [];
      for (let i = 0; i < n - 1; i++) {
        const z = tr.zone[i];
        if (z < 0 || !zoneCodes.has(z) || tr.zone[i + 1] !== z) continue;
        splitByPass(tr, i, z, used, excluded);
      }
      const stroke = (pieces: Piece[], style: string, width: number) => {
        ctx.lineWidth = width;
        ctx.strokeStyle = style;
        ctx.beginPath();
        for (const p of pieces) {
          ctx.moveTo(toX(v, p.x0), toY(v, p.y0));
          ctx.lineTo(toX(v, p.x1), toY(v, p.y1));
        }
        ctx.stroke();
      };
      // surface halo first (all pieces), so a zone colour stays legible on a surface of a similar hue
      // (zones-only mode has no ink path to carry the highlight: the halo does)
      stroke(used, hi && zonesOnly ? t.highlight : withAlpha(t.surface, 0.85), hi ? 7 : 5);
      // linked views: marked stretches are lifted out (drawn last, in a casing); the rest recedes
      let plain = used;
      if (marking) {
        plain = [];
        for (const p of used) {
          for (const [a, b, inside] of splitByRuns(p.m0, p.m1, tr.mark)) {
            const q = subPiece(p, a, b);
            if (inside) markedPieces.push({ ...q, core: zoneColorByCode(p.z), hi });
            else plain.push(q);
          }
        }
      }
      const byZone = new Map<number, Piece[]>();
      for (const p of plain) byZone.set(p.z, [...(byZone.get(p.z) ?? []), p]);
      for (const [z, pieces] of byZone)
        stroke(pieces, marking ? withAlpha(zoneColorByCode(z), 0.4) : zoneColorByCode(z), marking ? (hi ? 3 : 2) : hi ? 4 : 3);
      if (excluded.length) {
        ctx.lineCap = 'butt';
        stroke(excluded, withAlpha(t.surface, 0.8), 4);
        ctx.setLineDash([4, 3]);
        stroke(excluded, t.ink2, 1.75);
        ctx.setLineDash([]);
        ctx.lineCap = 'round';
      }
    }
    // marked samples outside the zone-coloured parts (without a zone filter, unzoned samples can be marked)
    if (marking && tr.mark && active && !zonesOnly) {
      for (let i = 0; i < n - 1; i++) {
        const z = tr.zone[i];
        if (z >= 0 && zoneCodes.has(z) && tr.zone[i + 1] === z) continue;
        const seg: Piece = { x0: tr.x[i], y0: tr.y[i], x1: tr.x[i + 1], y1: tr.y[i + 1], z, m0: tr.md[i], m1: tr.md[i + 1] };
        for (const [a, b, inside] of splitByRuns(seg.m0, seg.m1, tr.mark)) if (inside) markedPieces.push({ ...subPiece(seg, a, b), core: t.ink2, hi });
      }
    }
  }

  interface Piece {
    x0: number;
    y0: number;
    x1: number;
    y1: number;
    z: number;
    /** measured depth at its ends */
    m0: number;
    m1: number;
  }
  /** marked path parts collected while the trajectories of a frame are drawn */
  let markedPieces: (Piece & { core: string; hi: boolean })[] = [];
  /** the part of a piece between two measured depths */
  function subPiece(p: Piece, a: number, b: number): Piece {
    const f = (m: number) => (p.m1 > p.m0 ? (m - p.m0) / (p.m1 - p.m0) : 0);
    const fa = f(a);
    const fb = f(b);
    return {
      x0: p.x0 + fa * (p.x1 - p.x0), y0: p.y0 + fa * (p.y1 - p.y0),
      x1: p.x0 + fb * (p.x1 - p.x0), y1: p.y0 + fb * (p.y1 - p.y0),
      z: p.z, m0: a, m1: b,
    };
  }
  /**
   * Marked stretches: the path's own colour inside a casing in the marking colour (a surface
   * gap between the two keeps the colour readable). Short stretches end up as dots.
   */
  function drawMarked(ctx: CanvasRenderingContext2D, v: View) {
    const t = chartTheme();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    const pass = (style: string, width: number, pick: (p: (typeof markedPieces)[number]) => boolean = () => true) => {
      ctx.strokeStyle = style;
      ctx.lineWidth = width;
      ctx.beginPath();
      for (const p of markedPieces) {
        if (!pick(p)) continue;
        ctx.moveTo(toX(v, p.x0), toY(v, p.y0));
        ctx.lineTo(toX(v, p.x1), toY(v, p.y1));
      }
      ctx.stroke();
    };
    pass(t.mark, 9.5);
    pass(t.surface, 6);
    for (const core of new Set(markedPieces.map((p) => p.core))) pass(core, 4, (p) => p.core === core);
  }
  /** Lassos kept in the marking: outline in the marking colour, subtracted ones dashed. */
  function drawAreas(ctx: CanvasRenderingContext2D, v: View) {
    const t = chartTheme();
    for (const a of markAreas) {
      ctx.beginPath();
      a.points.forEach(([x, y], i) => (i ? ctx.lineTo(toX(v, x), toY(v, y)) : ctx.moveTo(toX(v, x), toY(v, y))));
      ctx.closePath();
      ctx.fillStyle = a.kind === 'in' ? withAlpha(t.mark, 0.07) : withAlpha(t.surface, 0.5);
      ctx.fill();
      ctx.strokeStyle = t.mark;
      ctx.lineWidth = 1.5;
      ctx.setLineDash(a.kind === 'in' ? [] : [4, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  /** Split path segment i -> i+1 by the well's pass runs (MD), interpolating positions along MD. */
  function splitByPass(tr: TrajectoryPath, i: number, z: number, used: Piece[], excluded: Piece[]) {
    const m0 = tr.md[i];
    const m1 = tr.md[i + 1];
    const at = (m: number) => {
      const f = m1 > m0 ? (m - m0) / (m1 - m0) : 0;
      return [tr.x[i] + f * (tr.x[i + 1] - tr.x[i]), tr.y[i] + f * (tr.y[i + 1] - tr.y[i])];
    };
    const push = (list: Piece[], a: number, b: number) => {
      const [x0, y0] = at(a);
      const [x1, y1] = at(b);
      list.push({ x0, y0, x1, y1, z, m0: a, m1: b });
    };
    if (!tr.pass) return push(used, m0, m1);
    // runs are [first, last] passing sample MD: pad by half a typical step so slivers between
    // a run end and the zone boundary do not show as "excluded"
    const PAD = 0.5;
    let cur = m0;
    for (const [a0, b0] of tr.pass) {
      const a = Math.max(m0, a0 - PAD);
      const b = Math.min(m1, b0 + PAD);
      if (b <= cur || a >= m1) continue;
      if (a > cur) push(excluded, cur, a);
      push(used, Math.max(a, cur), b);
      cur = b;
    }
    if (cur < m1) push(excluded, cur, m1);
  }

  /** Curve values painted along the zone part of each path (same colour scale as the markers). */
  /**
   * The segments of a lateral as drawn, decimated to the screen: points closer than
   * PERF.mapSegmentMinPx to the last kept point are merged into the next segment (it takes the
   * colour of its end sample) - at field scale hundreds of thousands of sub-pixel segments cost
   * seconds to rasterise and show nothing more. Flat [x0, y0, x1, y1, i, continues, ...].
   */
  function lodSegments(L: Lateral, v: View): number[] {
    const out: number[] = [];
    const n = L.x.length;
    const valid = (i: number) => !(L.md[i] - L.md[i - 1] > L.maxGap || !L.color[i] || !L.color[i - 1]);
    let px = 0;
    let py = 0;
    let have = false;
    let cont = 0;
    for (let i = 1; i < n; i++) {
      if (!valid(i)) {
        have = false;
        continue;
      }
      if (!have) {
        px = toX(v, L.x[i - 1]);
        py = toY(v, L.y[i - 1]);
        have = true;
        cont = 0;
      }
      const x = toX(v, L.x[i]);
      const y = toY(v, L.y[i]);
      const last = i === n - 1 || !valid(i + 1);
      if (!last && Math.abs(x - px) + Math.abs(y - py) < PERF.mapSegmentMinPx) continue;
      out.push(px, py, x, y, i, cont);
      px = x;
      py = y;
      cont = 1;
    }
    return out;
  }
  /** stroke the segments `pick` selects as polylines (a sub-path per run), PERF.canvasPathChunk runs per stroke */
  function strokeRuns(ctx: CanvasRenderingContext2D, seg: number[], pick: (i: number) => boolean) {
    let n = 0;
    let prevIn = false;
    ctx.beginPath();
    for (let o = 0; o < seg.length; o += 6) {
      const inside = pick(seg[o + 4]);
      if (!inside) {
        prevIn = false;
        continue;
      }
      if (!(prevIn && seg[o + 5])) {
        if (++n > PERF.canvasPathChunk) {
          ctx.stroke();
          ctx.beginPath();
          n = 1;
        }
        ctx.moveTo(seg[o], seg[o + 1]);
      }
      ctx.lineTo(seg[o + 2], seg[o + 3]);
      prevIn = true;
    }
    ctx.stroke();
  }

  function drawLaterals(ctx: CanvasRenderingContext2D, v: View) {
    const t = chartTheme();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const L of laterals) {
      const hi = L.name === highlighted;
      const mk = marking ? (L.mark ?? null) : null;
      const on = (i: number) => !!mk && mk[i] === 1 && mk[i - 1] === 1;
      const seg = lodSegments(L, v);
      // halo under the whole painted run
      ctx.strokeStyle = hi ? t.highlight : withAlpha(t.surface, 0.9);
      ctx.lineWidth = hi ? 9 : 7.5;
      strokeRuns(ctx, seg, () => true);
      if (mk) {
        // linked views: marked stretches of the painted run get the marking-colour casing
        for (const [style, width] of [[t.mark, 11.5], [t.surface, 8]] as const) {
          ctx.strokeStyle = style;
          ctx.lineWidth = width;
          strokeRuns(ctx, seg, on);
        }
      }
      // one path per colour (a stroke per segment cost seconds per frame at hundreds of wells);
      // while something is marked, the unmarked values are painted thinner and paler
      const byColor = new Map<string, number[]>();
      for (let o = 0; o < seg.length; o += 6) {
        const i = seg[o + 4];
        const key = (mk && !on(i) ? '0' : '1') + L.color[i];
        let list = byColor.get(key);
        if (!list) byColor.set(key, (list = []));
        list.push(o);
      }
      for (const [key, offs] of byColor) {
        const thin = key[0] === '0';
        ctx.lineWidth = thin ? 2.5 : 5;
        ctx.globalAlpha = thin ? 0.55 : 1;
        ctx.strokeStyle = key.slice(1);
        for (let s = 0; s < offs.length; s += PERF.canvasPathChunk) {
          ctx.beginPath();
          for (let k = s, e = Math.min(offs.length, s + PERF.canvasPathChunk); k < e; k++) {
            const o = offs[k];
            ctx.moveTo(seg[o], seg[o + 1]);
            ctx.lineTo(seg[o + 2], seg[o + 3]);
          }
          ctx.stroke();
        }
      }
      ctx.globalAlpha = 1;
    }
  }

  function drawGrid(ctx: CanvasRenderingContext2D, v: View, g: GridCells) {
    const n = g.color.length;
    const groups: number[][] = g.palette.map(() => []);
    for (let i = 0; i < n; i++) if (g.color[i] !== 255) groups[g.color[i]].push(i);
    const q = g.quads;
    groups.forEach((idx, c) => {
      if (!idx.length) return;
      ctx.fillStyle = g.palette[c];
      // hairline in the same colour closes the anti-aliasing seams between cells
      ctx.strokeStyle = g.palette[c];
      ctx.lineWidth = 0.6;
      // in paths of PERF.canvasPathChunk cells (one path of 50,000 cells: 6 s on the CPU rasteriser)
      for (let s = 0; s < idx.length; s += PERF.canvasPathChunk) {
        ctx.beginPath();
        for (let k = s, e = Math.min(idx.length, s + PERF.canvasPathChunk); k < e; k++) {
          const o = idx[k] * 8;
          ctx.moveTo(toX(v, q[o]), toY(v, q[o + 1]));
          ctx.lineTo(toX(v, q[o + 2]), toY(v, q[o + 3]));
          ctx.lineTo(toX(v, q[o + 4]), toY(v, q[o + 5]));
          ctx.lineTo(toX(v, q[o + 6]), toY(v, q[o + 7]));
          ctx.closePath();
        }
        ctx.fill();
        ctx.stroke();
      }
    });
  }

  function drawContourLines(ctx: CanvasRenderingContext2D, v: View, ink: string, surface: string) {
    ctx.beginPath();
    for (const c of contours) {
      const s = c.segs;
      for (let i = 0; i < s.length; i += 4) {
        ctx.moveTo(toX(v, s[i]), toY(v, s[i + 1]));
        ctx.lineTo(toX(v, s[i + 2]), toY(v, s[i + 3]));
      }
    }
    // a faint halo first: the line reads on the dark and on the pale end of the colour map
    ctx.strokeStyle = withAlpha(surface, 0.3);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.strokeStyle = withAlpha(ink, 0.5);
    ctx.lineWidth = 0.75;
    ctx.stroke();
  }

  /**
   * One quiet label per level, written along its line (rotated, a surface halo, no box) so it reads
   * as the line's value and not as a well's (UX-33). Placed on the segment nearest the view centre
   * that is clear of wells, well labels and the other levels' labels (not stacked in a column).
   */
  function drawContourLabels(ctx: CanvasRenderingContext2D, v: View, ink: string, surface: string) {
    const cx = inner.x + inner.w / 2;
    const cy = inner.y + inner.h / 2;
    ctx.font = `400 10px ${chartTheme().fontFamily}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const used: Box[] = lastLabels.map((l) => l.box);
    for (const m of markers) used.push({ x: toX(v, m.x) - R - 3, y: toY(v, m.y) - R - 3, w: 2 * R + 6, h: 2 * R + 6 });
    const clear = (b: Box) => !used.some((u) => u.x < b.x + b.w && b.x < u.x + u.w && u.y < b.y + b.h && b.y < u.y + u.h);
    const others: [number, number][] = [];
    const SPREAD = 70; // px between the labels of different levels
    for (const c of contours) {
      const w = ctx.measureText(c.label).width + 4;
      const s = c.segs;
      let best = -1;
      let bd = Infinity;
      for (let i = 0; i < s.length; i += 4) {
        const mx = toX(v, (s[i] + s[i + 2]) / 2);
        const my = toY(v, (s[i + 1] + s[i + 3]) / 2);
        if (mx < inner.x + 30 || mx > inner.x + inner.w - 30 || my < 20 || my > inner.y + inner.h - 20) continue;
        if (others.some(([ox, oy]) => (ox - mx) ** 2 + (oy - my) ** 2 < SPREAD * SPREAD)) continue;
        const d = (mx - cx) ** 2 + (my - cy) ** 2;
        if (d >= bd || !clear({ x: mx - w / 2, y: my - w / 2, w, h: w })) continue;
        bd = d;
        best = i;
      }
      if (best < 0) continue;
      const ax = toX(v, s[best]), ay = toY(v, s[best + 1]), bx = toX(v, s[best + 2]), by = toY(v, s[best + 3]);
      const mx = (ax + bx) / 2;
      const my = (ay + by) / 2;
      let ang = Math.atan2(by - ay, bx - ax);
      if (ang > Math.PI / 2) ang -= Math.PI;
      if (ang < -Math.PI / 2) ang += Math.PI;
      used.push({ x: mx - w / 2, y: my - w / 2, w, h: w });
      others.push([mx, my]);
      ctx.save();
      ctx.translate(mx, my);
      ctx.rotate(ang);
      ctx.lineWidth = 3;
      ctx.lineJoin = 'round';
      ctx.strokeStyle = withAlpha(surface, 0.85);
      ctx.strokeText(c.label, 0, 0);
      ctx.fillStyle = withAlpha(ink, 0.7);
      ctx.fillText(c.label, 0, 0);
      ctx.restore();
    }
    ctx.textAlign = 'start';
  }

  /** gradient arrow: from just behind the trend centre towards the azimuth, label beyond the tip */
  function arrowGeometry(v: View, a: Arrow) {
    const sx = toX(v, a.x);
    const sy = toY(v, a.y);
    const L = 56;
    const rad = (a.azimuth * Math.PI) / 180;
    const right = Math.sin(rad) >= 0;
    const ex = sx + Math.sin(rad) * L;
    const ey = sy - Math.cos(rad) * L;
    return { rad, ex, ey, bx: sx - Math.sin(rad) * L * 0.25, by: sy + Math.cos(rad) * L * 0.25, right, tx: ex + (right ? 8 : -8) };
  }

  function drawArrow(ctx: CanvasRenderingContext2D, v: View, a: Arrow, ink: string, surface: string) {
    const { rad, ex, ey, bx, by, right, tx } = arrowGeometry(v, a);
    for (const [col, w] of [[withAlpha(surface, 0.85), 6], [ink, 2]] as const) {
      ctx.strokeStyle = col;
      ctx.lineWidth = w;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(bx, by);
      ctx.lineTo(ex, ey);
      const h = 9;
      ctx.moveTo(ex, ey);
      ctx.lineTo(ex - h * Math.sin(rad - 0.45), ey + h * Math.cos(rad - 0.45));
      ctx.moveTo(ex, ey);
      ctx.lineTo(ex - h * Math.sin(rad + 0.45), ey + h * Math.cos(rad + 0.45));
      ctx.stroke();
    }
    ctx.font = `600 11px ${chartTheme().fontFamily}`;
    ctx.textBaseline = 'middle';
    ctx.textAlign = right ? 'left' : 'right';
    ctx.strokeStyle = withAlpha(surface, 0.9);
    ctx.lineWidth = 3;
    ctx.strokeText(a.label, tx, ey);
    ctx.fillStyle = ink;
    ctx.fillText(a.label, tx, ey);
    ctx.textAlign = 'start';
  }

  function drawFrame(ctx: CanvasRenderingContext2D, v: View, t: ReturnType<typeof chartTheme>, width: number, height: number) {
    // bands
    ctx.fillStyle = t.surface;
    ctx.fillRect(0, 0, BAND, height);
    ctx.fillRect(0, height - BAND, width, BAND);
    ctx.strokeStyle = t.axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(crisp(BAND - 1), 0);
    ctx.lineTo(crisp(BAND - 1), height - BAND);
    ctx.lineTo(width, crisp(height - BAND));
    ctx.stroke();

    const step = niceStep(130 / v.s);
    ctx.font = `400 10px ${t.fontFamily}`;
    ctx.fillStyle = t.ink2;
    // eastings along the bottom
    const ex0 = fromX(v, inner.x) + origin[0];
    const ex1 = fromX(v, inner.x + inner.w) + origin[0];
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (const e of ticks(ex0, ex1, step)) {
      const sx = toX(v, e - origin[0]);
      ctx.beginPath();
      ctx.moveTo(crisp(sx), height - BAND);
      ctx.lineTo(crisp(sx), height - BAND + 4);
      ctx.stroke();
      if (sx > BAND + 30 && sx < width - 30) ctx.fillText(coordLabel(e, step), sx, height - BAND + 6);
    }
    // northings along the left, rotated
    const ny0 = fromY(v, inner.y + inner.h) + origin[1];
    const ny1 = fromY(v, inner.y) + origin[1];
    for (const nv of ticks(ny0, ny1, step)) {
      const sy = toY(v, nv - origin[1]);
      ctx.beginPath();
      ctx.moveTo(BAND - 5, crisp(sy));
      ctx.lineTo(BAND - 1, crisp(sy));
      ctx.stroke();
      if (sy < 36 || sy > height - BAND - 36) continue;
      ctx.save();
      ctx.translate(BAND - 8, sy);
      ctx.rotate(-Math.PI / 2);
      ctx.textBaseline = 'bottom';
      ctx.fillText(coordLabel(nv, step), 0, 0);
      ctx.restore();
    }
    ctx.textAlign = 'start';

    // scale bar (bottom left of the map area)
    const sb = scaleBar(v.s);
    const x0 = inner.x + 14;
    const y0 = inner.y + inner.h - 16;
    ctx.fillStyle = withAlpha(t.surface, 0.85);
    ctx.fillRect(x0 - 6, y0 - 18, sb.px + 12 + 40, 26);
    ctx.strokeStyle = t.ink;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x0, y0 - 4);
    ctx.lineTo(x0, y0);
    ctx.lineTo(x0 + sb.px, y0);
    ctx.lineTo(x0 + sb.px, y0 - 4);
    ctx.moveTo(x0 + sb.px / 2, y0);
    ctx.lineTo(x0 + sb.px / 2, y0 - 3);
    ctx.stroke();
    ctx.fillStyle = t.ink;
    ctx.font = `500 11px ${t.fontFamily}`;
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(sb.label, x0 + sb.px + 6, y0 + 1);

    // north arrow (grid north) top-left of the map area
    const nx = inner.x + 22;
    const ny = inner.y + 18;
    ctx.fillStyle = withAlpha(t.surface, 0.85);
    ctx.beginPath();
    ctx.arc(nx, ny + 9, 15, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = t.ink;
    ctx.beginPath();
    ctx.moveTo(nx, ny);
    ctx.lineTo(nx + 5, ny + 14);
    ctx.lineTo(nx, ny + 11);
    ctx.lineTo(nx - 5, ny + 14);
    ctx.closePath();
    ctx.fill();
    ctx.font = `600 10px ${t.fontFamily}`;
    ctx.textAlign = 'center';
    ctx.fillText('N', nx, ny + 25);
    ctx.textAlign = 'start';
  }

  // ------------------------------------------------------------ hit-test
  function hitTest(px: number, py: number): Hit | null {
    if (px < inner.x || py > inner.y + inner.h) return null;
    const v = view;
    let best: { well: string; d: number; marker: boolean } | null = null;
    for (const m of markers) {
      const d = Math.hypot(toX(v, m.x) - px, toY(v, m.y) - py);
      if (d <= 12 && (!best || d < best.d)) best = { well: m.well, d, marker: true };
    }
    if (best) return { kind: 'well', well: best.well, onMarker: true };
    for (const l of lastLabels) {
      const b = l.box;
      if (px >= b.x && px <= b.x + b.w && py >= b.y && py <= b.y + b.h) return { kind: 'well', well: l.well, onMarker: false };
    }
    if (showTrajectories) {
      for (const tr of trajectories) {
        for (let i = 0; i < tr.x.length; i++) {
          const ax = toX(v, tr.x[i]);
          const ay = toY(v, tr.y[i]);
          if (zonesOnly && !(zoneCodes.has(tr.zone[i]) && (!i || zoneCodes.has(tr.zone[i - 1])))) continue;
          const d = i ? segDist(px, py, toX(v, tr.x[i - 1]), toY(v, tr.y[i - 1]), ax, ay) : Math.hypot(ax - px, ay - py);
          if (d <= 6 && (!best || d < best.d)) best = { well: tr.name, d, marker: false };
        }
      }
      if (best) return { kind: 'well', well: best.well, onMarker: false };
    }
    const wx = fromX(v, px);
    const wy = fromY(v, py);
    if (grid) {
      const q = grid.quads;
      for (let i = 0; i < grid.color.length; i++) {
        if (grid.color[i] !== 255 && inQuad(q, i * 8, wx, wy)) return { kind: 'grid', index: i, wx, wy };
      }
    }
    return { kind: 'map', wx, wy };
  }

  // e2e hook: where a well is on screen (client coordinates), so tests can click it for real
  $effect(() => {
    const hook = {
      locate: (well: string): [number, number] | null => {
        const a = anchors.get(well);
        if (!a) return null;
        const r = canvas.getBoundingClientRect();
        return [r.left + toX(view, a.x), r.top + toY(view, a.y)];
      },
    };
    (window as unknown as { __map?: typeof hook }).__map = hook;
    return () => {
      delete (window as unknown as { __map?: typeof hook }).__map;
    };
  });

  // ------------------------------------------------------- marking gestures
  /** the Mark tool is armed: a plain drag draws a lasso, a click on a well marks it */
  let markTool = $state(false);
  let lasso = $state.raw<{ pts: [number, number][]; mode: BrushMode; moved: boolean } | null>(null);
  /** does this mouse-down start a lasso rather than a pan? */
  function lassoGesture(e: MouseEvent): boolean {
    return !!onlasso && (markTool || e.shiftKey || e.altKey);
  }
  function ondown(e: PointerEvent) {
    if (e.button !== 0 || !lassoGesture(e)) return;
    const r = canvas.getBoundingClientRect();
    // without the tool Shift adds and Alt subtracts; with it a plain drag replaces
    const mode: BrushMode = markTool ? brushMode(e) : e.altKey ? 'subtract' : 'add';
    lasso = { pts: [[e.clientX - r.left, e.clientY - r.top]], mode, moved: false };
    hover = null;
    try {
      canvas.setPointerCapture(e.pointerId);
    } catch {
      /* synthetic pointer */
    }
  }
  function onup(e: PointerEvent) {
    const l = lasso;
    lasso = null;
    if (!l) return;
    const r = canvas.getBoundingClientRect();
    if (l.moved) {
      const pts = simplify(l.pts, 1.5, 200);
      if (pts.length >= 3) onlasso?.(pts.map(([px, py]) => [fromX(view, px), fromY(view, py)] as [number, number]), l.mode);
      return;
    }
    // a click: a well is added to / removed from the marking; empty map with the tool clears the map's selections
    const hit = hitTest(e.clientX - r.left, e.clientY - r.top);
    if (hit?.kind === 'well') onmarkwell?.(hit.well);
    else if (markTool) onclearmark?.();
  }

  function onmove(e: PointerEvent) {
    const r = canvas.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    if (lasso) {
      const last = lasso.pts[lasso.pts.length - 1];
      const first = lasso.pts[0];
      const moved = lasso.moved || Math.hypot(x - first[0], y - first[1]) > 4;
      if (Math.hypot(x - last[0], y - last[1]) >= 2.5) lasso = { ...lasso, pts: [...lasso.pts, [x, y]], moved };
      return;
    }
    if (e.buttons) return; // dragging
    const hit = hitTest(x, y);
    hover = hit ? { hit, x, y } : null;
    canvas.style.cursor = markTool ? 'crosshair' : hit?.kind === 'well' ? 'pointer' : 'grab';
  }
  function onclick(e: MouseEvent) {
    if (lassoGesture(e)) return; // handled as a marking gesture
    const r = canvas.getBoundingClientRect();
    const hit = hitTest(e.clientX - r.left, e.clientY - r.top);
    if (hit?.kind === 'well') onpick(hit.well === highlighted ? null : hit.well);
  }

  const tip = $derived(hover ? tooltip(hover.hit) : null);
</script>

<div class="map" use:resize={(s) => (size = s)} class:stale>
  <canvas
    bind:this={canvas}
    class:marktool={markTool}
    onpointermove={onmove}
    onpointerdown={ondown}
    onpointerup={onup}
    onpointercancel={() => (lasso = null)}
    onpointerleave={() => (hover = null)}
    {onclick}
    ondblclick={fitOrCycle}
    aria-label="Map of wells{raster || grid ? ' and the mapped surface' : ''}; drag to pan, wheel to zoom, double-click to fit{onlasso ? '; Shift-click a well or Shift-drag a lasso to mark' : ''}"
  ></canvas>
  <div class="tools">
    <IconButton icon="plus" label="Zoom in" size="sm" onclick={() => zoomBy(1.6)} />
    <IconButton icon="minus" label="Zoom out" size="sm" onclick={() => zoomBy(1 / 1.6)} />
    <!-- the kit has no "fit" icon: same look as IconButton, inline glyph -->
    <button type="button" class="fitbtn" aria-label="Fit to data (double-click)" title="Fit to data; again: all wells (double-click)" onclick={fitOrCycle}>
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"
        stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
      </svg>
    </button>
    {#if onlasso}
      <IconButton icon="lasso" size="sm" pressed={markTool} onclick={() => (markTool = !markTool)}
        label={markTool
          ? 'Mark tool on: drag a lasso to mark the samples inside it, click a well to mark it (Shift adds, Alt subtracts). Click to switch off.'
          : 'Mark tool: lasso an area or click wells to mark them in every view (or hold Shift without the tool)'} />
    {/if}
  </div>
  {#if children}{@render children()}{/if}
  <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} subtitle={tip?.subtitle} rows={tip?.rows ?? []} />
</div>

<style>
  .map {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
    background: var(--surface);
  }
  canvas {
    display: block;
    cursor: grab;
    touch-action: none;
  }
  canvas:active {
    cursor: grabbing;
  }
  canvas.marktool,
  canvas.marktool:active {
    cursor: crosshair;
  }
  .stale canvas {
    opacity: 0.7;
    transition: opacity 0.2s;
  }
  .tools {
    position: absolute;
    top: 10px;
    right: 10px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 3px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
  }
  .fitbtn {
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
  }
  .fitbtn:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .fitbtn:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
