<!--
  The canvas: one slice of the model being tuned (a K layer in map geometry, or an I / J section
  in index space), the blocked well cells that condition it, and an A/B comparison when
  parameters are pinned. Existing properties (and N/G from facies) are shown layer by layer.

  Honesty: a preview is labelled as such - it is the slice of what a run WOULD write with these
  parameters, not a stored property. Simulation is one realisation of many; kriging an estimate.
-->
<script lang="ts">
  import type { GridCode, GridLayer } from '$lib/api/types.grid';
  import type { ModelingData, ModelingDescription, ModelingParams, ModelingPreview, SimBoxInfo } from '$lib/api/types.modeling';
  import type { ApiCallError } from '$lib/api/client';
  import { chartTheme, lithoColor, propertyScale, sequential, withAlpha, type Interpolator } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { resize } from '$lib/charts/resize';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import { faciesLog, modelsHere, propertyCodes, stepOutput } from './job';
  import { modeling, paramDiff, type Axis } from './store.svelte';
  import { faciesColor } from './palette';
  import { placeLabels, type LabelItem } from '../map/geo';
  import Elapsed from '$lib/ui/Elapsed.svelte';
  import { drawQuads, fitMap, inQuad, mx, my, rasterCanvas, rgbaOf, type MapView, type Pane } from './sliceDraw';

  interface Props {
    desc: ModelingDescription;
    simbox: SimBoxInfo | null;
    sliceIndex: number | null;
    preview: ModelingPreview | null;
    previewLoading: boolean;
    previewError: ApiCallError | null;
    pinned: ModelingPreview | null;
    geometry: GridLayer | null;
    layer: GridLayer | null;
    shownProperty: string | null;
    data: ModelingData | null;
    curve: string | null;
    /** the job of the current step (for the A/B difference) */
    job: ModelingParams | null;
  }
  let { job, desc, simbox, sliceIndex, preview, previewLoading, previewError, pinned, geometry, layer, shownProperty, data, curve }: Props = $props();

  const NB = 64;
  const s = $derived(modeling.steps[modeling.step]);
  const axis = $derived(modeling.axis);
  const box = $derived(desc.intervals.find((i) => i.zone === modeling.zone)?.simbox ?? simbox);
  const axisRange = $derived<[number, number] | null>(box ? (axis === 'i' ? box.iRange : axis === 'j' ? box.jRange : box.kRange) : null);
  const ntgFromFacies = $derived(modeling.step === 'ntg' && s.source === 'model' && s.ntgRoute === 'facies');
  const layerMode = $derived(!!shownProperty);
  const showKstd = $derived(modeling.showKstd && !!preview?.krigingStd);

  // ------------------------------------------------------------ colour scale
  type Scale =
    | { kind: 'continuous'; domain: [number, number]; log: boolean; interp: Interpolator; palette: string[]; label: string; unit: string }
    | { kind: 'codes'; codes: GridCode[]; palette: string[]; label: string }
    | { kind: 'net'; palette: string[]; label: string };

  const curveInfo = $derived(curve ? desc.curves.find((c) => c.name === curve) : undefined);
  const shownProp = $derived(shownProperty ? desc.properties.find((p) => p.name === shownProperty) : undefined);
  const faciesCurveName = $derived(faciesLog(desc));

  const scale = $derived.by<Scale | null>(() => {
    void ui.theme;
    if (ntgFromFacies) {
      return { kind: 'net', palette: [lithoColor('nonnet'), lithoColor('net')], label: 'N/G from facies' };
    }
    if (layerMode) {
      if (!layer) return null;
      if (layer.kind === 'discrete') {
        const codes = layer.codes;
        return { kind: 'codes', codes, palette: codes.map((c) => faciesColor(shownProp?.curve, codes, c.code)), label: shownProperty ?? '' };
      }
      return continuous(layer.valueRange, shownProp?.curve ?? null, shownProperty ?? '');
    }
    if (!preview) return null;
    if (preview.kind === 'facies') {
      const codes = [...preview.codes].sort((a, b) => a.code - b.code);
      return { kind: 'codes', codes, palette: codes.map((c) => faciesColor(curve, codes, c.code)), label: curve ?? 'facies' };
    }
    if (showKstd) {
      const interp = sequential('orange');
      return { kind: 'continuous', domain: [0, 1], log: false, interp, palette: ramp(interp), label: 'Kriging std (normal-score units)', unit: '' };
    }
    const e = preview.distribution?.edges;
    let lo = e && e.length ? e[0] : (preview.valueRange[0] ?? 0);
    let hi = e && e.length ? e[e.length - 1] : (preview.valueRange[1] ?? 1);
    if (pinned && pinned.kind === 'continuous') {
      lo = Math.min(lo, pinned.valueRange[0] ?? lo);
      hi = Math.max(hi, pinned.valueRange[1] ?? hi);
    }
    return continuous([lo, hi], curve, curve ?? 'value', preview.distribution?.scale === 'log');
  });

  function ramp(interp: Interpolator) {
    return Array.from({ length: NB }, (_, b) => interp((b + 0.5) / NB));
  }
  function continuous(range: [number | null, number | null], c: string | null, label: string, logHint = false): Scale {
    const info = c ? desc.curves.find((x) => x.name === c) : undefined;
    let lo = range[0] ?? 0;
    let hi = range[1] ?? 1;
    const log = (logHint || !!info?.log) && lo > 0 && hi > 0;
    if (hi <= lo) hi = lo + (Math.abs(lo) || 1) * 0.01;
    const interp = propertyScale(c ?? label);
    if (log && lo <= 0) lo = hi / 1000;
    return { kind: 'continuous', domain: [lo, hi], log, interp, palette: ramp(interp), label, unit: info?.unit ?? '' };
  }

  function colorIndex(sc: Scale, v: number): number {
    if (!Number.isFinite(v)) return 255;
    if (sc.kind === 'codes') {
      const i = sc.codes.findIndex((c) => c.code === v);
      return i < 0 ? 255 : i;
    }
    if (sc.kind === 'net') return netSet.has(v) ? 1 : 0;
    const [a, b] = sc.domain;
    const t = sc.log ? (Math.log10(Math.max(v, a)) - Math.log10(a)) / (Math.log10(b) - Math.log10(a)) : (v - a) / (b - a);
    return Math.max(0, Math.min(NB - 1, Math.floor(t * NB)));
  }
  const netSet = $derived(new Set(s.netCodes ?? []));

  // ------------------------------------------------------------ frames (one per pane)
  interface Frame {
    key: 'A' | 'B';
    title: string;
    sub: string;
    preview: ModelingPreview | null;
    values: Float32Array | null;
  }
  const frames = $derived.by<Frame[]>(() => {
    if (layerMode)
      return [
        ntgFromFacies
          ? { key: 'B', title: `N/G from ${shownProperty ?? ''}`, sub: 'net facies → 1, others → 0 (computed from the stored facies)', preview: null, values: null }
          : { key: 'B', title: shownProperty ?? '', sub: 'existing property, as stored', preview: null, values: null },
      ];
    if (!preview) return [];
    const cur: Frame = {
      key: 'B',
      title: pinned ? 'B · current' : 'Preview',
      sub: previewSub(preview),
      preview,
      values: showKstd ? preview.krigingStd : preview.values,
    };
    if (!pinned) return [cur];
    return [
      { key: 'A', title: 'A · pinned', sub: modeling.pin?.label ?? '', preview: pinned, values: showKstd ? pinned.krigingStd : pinned.values },
      cur,
    ];
  });
  function previewSub(p: ModelingPreview) {
    if (p.kind === 'facies') return `truncated Gaussian · one realisation (seed ${p.seed}, r ${p.realization})`;
    if (p.algorithm === 'kriging') return showKstd ? 'kriging standard deviation' : 'kriging estimate (smooth: not a realisation)';
    if (p.algorithm === 'movingAverage') return 'moving-average interpolation';
    return `${p.algorithm === 'sgs' ? 'SGS' : 'GRFS'} · one realisation of many (seed ${p.seed}, r ${p.realization})`;
  }
  const diff = $derived(modeling.pin && preview && pinned && job ? paramDiff(modeling.pin.params, job) : []);

  // ------------------------------------------------------------ geometry lookup
  const geo = $derived.by(() => {
    if (axis !== 'k' || !geometry || !geometry.n) return null;
    const q = geometry.quads;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < q.length; i += 2) {
      if (q[i] < x0) x0 = q[i];
      if (q[i] > x1) x1 = q[i];
      if (q[i + 1] < y0) y0 = q[i + 1];
      if (q[i + 1] > y1) y1 = q[i + 1];
    }
    const byIJ = new Map<number, number>();
    for (let n = 0; n < geometry.n; n++) byIJ.set(geometry.ij[2 * n] * 100000 + geometry.ij[2 * n + 1], n);
    return { q, n: geometry.n, ij: geometry.ij, bounds: [x0, y0, x1, y1] as [number, number, number, number], byIJ, origin: geometry.origin };
  });
  /** layer-mode quads in the geometry's offset frame */
  const layerQuads = $derived.by(() => {
    if (!layer || !layer.n) return null;
    if (!geo) {
      const q = layer.quads;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let i = 0; i < q.length; i += 2) {
        x0 = Math.min(x0, q[i]); x1 = Math.max(x1, q[i]);
        y0 = Math.min(y0, q[i + 1]); y1 = Math.max(y1, q[i + 1]);
      }
      return { q, bounds: [x0, y0, x1, y1] as [number, number, number, number] };
    }
    const dx = layer.origin[0] - geo.origin[0];
    const dy = layer.origin[1] - geo.origin[1];
    const q = new Float32Array(layer.quads.length);
    for (let i = 0; i < q.length; i += 2) {
      q[i] = layer.quads[i] + dx;
      q[i + 1] = layer.quads[i + 1] + dy;
    }
    return { q, bounds: geo.bounds };
  });
  const mapMode = $derived(axis === 'k' && (layerMode ? !!layerQuads : !!geo));

  // ------------------------------------------------------------ layout + view
  let size = $state({ width: 0, height: 0 });
  let canvas = $state<HTMLCanvasElement>();
  let zoom = $state(1);
  let pan = $state<[number, number]>([0, 0]);
  const panes = $derived.by<Pane[]>(() => {
    const W = size.width;
    const H = size.height;
    const top = 22;
    const n = Math.max(1, frames.length);
    const gap = n > 1 ? 12 : 0;
    const w = (W - gap * (n - 1)) / n;
    return Array.from({ length: n }, (_, i) => ({ x: i * (w + gap), y: top, w, h: Math.max(10, H - top) }));
  });
  const views = $derived.by<MapView[]>(() => {
    const b = layerMode ? layerQuads?.bounds : geo?.bounds;
    if (!mapMode || !b) return [];
    return panes.map((p) => fitMap(b, p, zoom, pan));
  });

  // section / index raster geometry
  function rasterRect(p: Pane, rows: number, cols: number) {
    const pad = 14;
    if (axis === 'k') {
      // index-space layer: keep the cell aspect (dx / dy)
      const ax = box ? box.dx : 1;
      const ay = box ? box.dy : 1;
      const s0 = Math.min((p.w - 2 * pad) / (rows * ax), (p.h - 2 * pad) / (cols * ay));
      const w = rows * ax * s0;
      const h = cols * ay * s0;
      return { x: p.x + (p.w - w) / 2, y: p.y + (p.h - h) / 2, w, h };
    }
    return { x: p.x + pad + 24, y: p.y + pad, w: p.w - 2 * pad - 24, h: p.h - 2 * pad - 14 };
  }
  const exaggeration = $derived.by(() => {
    if (axis === 'k' || !box || !frames[0]?.preview || !panes[0]) return null;
    const [rows, cols] = frames[0].preview.shape;
    const r = rasterRect(panes[0], rows, cols);
    const hx = axis === 'i' ? box.dy : box.dx;
    const pxPerMh = r.w / (rows * hx);
    const pxPerMv = r.h / (cols * box.dz);
    return pxPerMv / pxPerMh;
  });

  // ------------------------------------------------------------ draw
  $effect(() => {
    if (!canvas || size.width < 10 || size.height < 10) return;
    const ctx = setupCanvas(canvas, size.width, size.height);
    const t = chartTheme();
    const sc = scale;
    if (!sc) return;
    frames.forEach((f, fi) => {
      const p = panes[fi];
      if (!p) return;
      ctx.save();
      ctx.beginPath();
      ctx.rect(p.x, p.y, p.w, p.h);
      ctx.clip();
      ctx.fillStyle = t.surface2;
      ctx.fillRect(p.x, p.y, p.w, p.h);
      if (layerMode) drawLayer(ctx, fi, sc);
      else if (f.preview && f.values) drawPreview(ctx, f, fi, p, sc, t);
      ctx.restore();
    });
  });

  function drawLayer(ctx: CanvasRenderingContext2D, fi: number, sc: Scale) {
    if (!layer || !layerQuads || !views[fi]) return;
    const ci = new Uint8Array(layer.n);
    for (let n = 0; n < layer.n; n++) ci[n] = colorIndex(sc, layer.values[n]);
    drawQuads(ctx, views[fi], layerQuads.q, ci, sc.palette);
  }

  function drawPreview(ctx: CanvasRenderingContext2D, f: Frame, fi: number, p: Pane, sc: Scale, t: ReturnType<typeof chartTheme>) {
    const pv = f.preview!;
    const vals = f.values!;
    const [rows, cols] = pv.shape;
    const cellColor = (r: number, c: number) => colorIndex(sc, vals[r * cols + c]);
    if (mapMode && geo && views[fi]) {
      const v = views[fi];
      const ci = new Uint8Array(geo.n).fill(255);
      for (let n = 0; n < geo.n; n++) {
        const r = geo.ij[2 * n] - pv.start[0];
        const c = geo.ij[2 * n + 1] - pv.start[1];
        if (r >= 0 && r < rows && c >= 0 && c < cols) ci[n] = cellColor(r, c);
      }
      drawQuads(ctx, v, geo.q, ci, sc.palette);
      // conditioning cells
      const wc = pv.wellCells;
      for (let k = 0; k < wc.a.length; k++) {
        const n = geo.byIJ.get((pv.start[0] + wc.a[k]) * 100000 + pv.start[1] + wc.b[k]);
        if (n === undefined) continue;
        const [cx, cy] = centroid(geo.q, n);
        cellMarker(ctx, mx(v, cx), my(v, cy), sc.palette[colorIndex(sc, showKstd ? 0 : wc.value[k])] ?? t.ink, t);
      }
      wellLabels(ctx, t, (i, j) => {
        const n = geo.byIJ.get(i * 100000 + j);
        if (n === undefined) return null;
        const [cx, cy] = centroid(geo.q, n);
        return [mx(v, cx), my(v, cy)];
      });
    } else {
      const ci = new Uint8Array(rows * cols);
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) ci[r * cols + c] = cellColor(r, c);
      const img = rasterCanvas(rows, cols, ci, rgbaOf(sc.palette), axis === 'k');
      const R = rasterRect(p, rows, cols);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(img, R.x, R.y, R.w, R.h);
      ctx.strokeStyle = t.axis;
      ctx.lineWidth = 1;
      ctx.strokeRect(Math.round(R.x) + 0.5, Math.round(R.y) + 0.5, Math.round(R.w), Math.round(R.h));
      const cw = R.w / rows;
      const ch = R.h / cols;
      const pos = (r: number, c: number): [number, number] => [R.x + (r + 0.5) * cw, axis === 'k' ? R.y + (cols - c - 0.5) * ch : R.y + (c + 0.5) * ch];
      const wc = pv.wellCells;
      for (let k = 0; k < wc.a.length; k++) {
        const [x, y] = pos(wc.a[k], wc.b[k]);
        cellMarker(ctx, x, y, sc.palette[colorIndex(sc, showKstd ? 0 : wc.value[k])] ?? t.ink, t, Math.max(2.5, Math.min(4, Math.min(cw, ch) / 2)));
      }
      // axis labels in index space
      ctx.fillStyle = t.ink2;
      ctx.font = `11px ${t.fontFamily}`;
      const [a0, a1] = pv.axes;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(`${a0.toUpperCase()} ${pv.start[0]} → ${pv.start[0] + rows - 1}`, R.x, R.y + R.h + 3);
      ctx.save();
      ctx.translate(R.x - 6, R.y + R.h / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(axis === 'k' ? `${a1.toUpperCase()} ${pv.start[1]} → ${pv.start[1] + cols - 1}` : `K ${pv.start[1]} (top) → ${pv.start[1] + cols - 1}`, 0, 0);
      ctx.restore();
      wellLabels(ctx, t, (i, j, kk) => {
        if (axis === 'k') return pos(i - pv.start[0], j - pv.start[1]);
        const along = axis === 'i' ? j : i;
        return pos(along - pv.start[0], kk - pv.start[1]);
      });
    }
  }

  function centroid(q: Float32Array, n: number): [number, number] {
    const o = n * 8;
    return [(q[o] + q[o + 2] + q[o + 4] + q[o + 6]) / 4, (q[o + 1] + q[o + 3] + q[o + 5] + q[o + 7]) / 4];
  }
  function cellMarker(ctx: CanvasRenderingContext2D, x: number, y: number, fill: string, t: ReturnType<typeof chartTheme>, r = 4) {
    ctx.beginPath();
    ctx.rect(x - r - 2, y - r - 2, 2 * r + 4, 2 * r + 4);
    ctx.fillStyle = t.ink;
    ctx.fill();
    ctx.beginPath();
    ctx.rect(x - r - 1, y - r - 1, 2 * r + 2, 2 * r + 2);
    ctx.fillStyle = t.surface;
    ctx.fill();
    ctx.fillStyle = fill;
    ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
  }

  /** well names at their cells in this slice (from the blocked cells of the data analysis) */
  function wellLabels(ctx: CanvasRenderingContext2D, t: ReturnType<typeof chartTheme>, at: (i: number, j: number, k: number) => [number, number] | null) {
    if (!data || sliceIndex === null) return;
    const c = data.cells;
    const acc = new Map<number, { x: number; y: number; n: number }>();
    /** the conditioning-cell markers: labels keep clear of them */
    const cellsAt: { x: number; y: number; w: number; h: number }[] = [];
    for (let n = 0; n < c.i.length; n++) {
      const onSlice = axis === 'k' ? c.k[n] === sliceIndex : axis === 'i' ? c.i[n] === sliceIndex : c.j[n] === sliceIndex;
      if (!onSlice) continue;
      const p = at(c.i[n], c.j[n], c.k[n]);
      if (!p) continue;
      cellsAt.push({ x: p[0] - 5, y: p[1] - 5, w: 10, h: 10 });
      const a = acc.get(c.well[n]) ?? { x: 0, y: 0, n: 0 };
      a.x += p[0];
      a.y += p[1];
      a.n++;
      acc.set(c.well[n], a);
    }
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    // collision-free (the map's placement): where wells crowd, the labels that fit are drawn -
    // the highlighted well first, then the wells with the most cells on the slice
    const items: LabelItem[] = [];
    for (const [w, a] of acc) {
      const name = data.wells[w];
      const hi = ui.highlightedWell === name;
      ctx.font = `${hi ? 600 : 400} 11px ${t.fontFamily}`;
      items.push({ id: String(w), x: a.x / a.n, y: a.y / a.n, r: 7, w: ctx.measureText(name).width + 4, h: 14, priority: hi ? 1e9 : a.n });
    }
    const placed = placeLabels(items, cellsAt, { x: 0, y: 0, w: size.width, h: size.height });
    for (const [w] of acc) {
      const box = placed.get(String(w));
      if (!box) continue;
      const name = data.wells[w];
      const hi = ui.highlightedWell === name;
      const x = box.x + 2;
      const y = box.y + box.h / 2;
      ctx.lineWidth = 3;
      ctx.strokeStyle = withAlpha(t.surface, 0.9);
      ctx.font = `${hi ? 600 : 400} 11px ${t.fontFamily}`;
      ctx.strokeText(name, x, y);
      ctx.fillStyle = hi ? t.highlight : t.ink2;
      ctx.fillText(name, x, y);
    }
  }

  // ------------------------------------------------------------ interaction
  let hover = $state<{ x: number; y: number; fi: number } | null>(null);
  let drag: { x: number; y: number; pan: [number, number] } | null = null;

  function paneAt(x: number) {
    return panes.findIndex((p) => x >= p.x && x <= p.x + p.w);
  }
  function onmove(e: PointerEvent) {
    const r = canvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    if (drag) {
      pan = [drag.pan[0] + x - drag.x, drag.pan[1] + y - drag.y];
      return;
    }
    const fi = paneAt(x);
    hover = fi >= 0 ? { x, y, fi } : null;
  }
  function ondown(e: PointerEvent) {
    if (!mapMode) return;
    const r = canvas!.getBoundingClientRect();
    drag = { x: e.clientX - r.left, y: e.clientY - r.top, pan: [...pan] };
    canvas!.setPointerCapture(e.pointerId);
  }
  function onwheel(e: WheelEvent) {
    if (!mapMode) return;
    e.preventDefault();
    const r = canvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    const fi = Math.max(0, paneAt(x));
    const p = panes[fi];
    const f = Math.exp(-e.deltaY * 0.0015);
    const nz = Math.max(0.5, Math.min(40, zoom * f));
    const k = nz / zoom;
    // keep the point under the cursor fixed
    const cx = p.x + p.w / 2 + pan[0];
    const cy = p.y + p.h / 2 + pan[1];
    pan = [pan[0] + (x - cx) * (1 - k), pan[1] + (y - cy) * (1 - k)];
    zoom = nz;
  }
  function resetView() {
    zoom = 1;
    pan = [0, 0];
  }

  interface Hit {
    i: number;
    j: number;
    k: number;
    values: { label: string; v: number }[];
    well: string | null;
  }
  const hit = $derived.by<Hit | null>(() => {
    if (!hover || !scale) return null;
    const f = frames[hover.fi];
    const p = panes[hover.fi];
    if (!f || !p) return null;
    if (layerMode) {
      const v = views[hover.fi];
      if (!v || !layer || !layerQuads) return null;
      const wx = (hover.x - v.ox) / v.s;
      const wy = (v.oy - hover.y) / v.s;
      for (let n = 0; n < layer.n; n++) {
        if (inQuad(layerQuads.q, n, wx, wy))
          return { i: layer.ij[2 * n], j: layer.ij[2 * n + 1], k: sliceIndex ?? 0, values: [{ label: shownProperty ?? '', v: layer.values[n] }], well: null };
      }
      return null;
    }
    const pv = f.preview;
    if (!pv) return null;
    const [rows, cols] = pv.shape;
    let r = -1;
    let c = -1;
    if (mapMode && geo && views[hover.fi]) {
      const v = views[hover.fi];
      const wx = (hover.x - v.ox) / v.s;
      const wy = (v.oy - hover.y) / v.s;
      for (let n = 0; n < geo.n; n++) {
        if (inQuad(geo.q, n, wx, wy)) {
          r = geo.ij[2 * n] - pv.start[0];
          c = geo.ij[2 * n + 1] - pv.start[1];
          break;
        }
      }
    } else {
      const R = rasterRect(p, rows, cols);
      r = Math.floor(((hover.x - R.x) / R.w) * rows);
      const fy = (hover.y - R.y) / R.h;
      c = Math.floor((axis === 'k' ? 1 - fy : fy) * cols);
    }
    if (r < 0 || r >= rows || c < 0 || c >= cols) return null;
    const a = pv.start[0] + r;
    const b = pv.start[1] + c;
    const ijk = axis === 'k' ? { i: a, j: b, k: pv.index } : axis === 'i' ? { i: pv.index, j: a, k: b } : { i: a, j: pv.index, k: b };
    const values = frames.map((fr) => ({
      label: frames.length > 1 ? fr.key : showKstd ? 'Kriging std' : (curve ?? 'value'),
      v: fr.values ? fr.values[r * cols + c] : NaN,
    }));
    if (showKstd && pv.values) values.push({ label: 'Estimate', v: pv.values[r * cols + c] });
    else if (pv.krigingStd && !showKstd) values.push({ label: 'Kriging std', v: pv.krigingStd[r * cols + c] });
    let well: string | null = null;
    if (data) {
      const cl = data.cells;
      for (let n = 0; n < cl.i.length; n++) {
        if (cl.i[n] === ijk.i && cl.j[n] === ijk.j && cl.k[n] === ijk.k) {
          well = data.wells[cl.well[n]];
          break;
        }
      }
    }
    return { ...ijk, values, well };
  });
  function fmtVal(v: number, label: string) {
    if (!Number.isFinite(v)) return 'inactive';
    if (scale?.kind === 'codes') return scale.codes.find((c) => c.code === v)?.name ?? String(v);
    if (scale?.kind === 'net') return netSet.has(v) ? 'net (1)' : 'non-net (0)';
    if (/std/i.test(label)) return fmt.fixed(v, 2);
    return fmt.unit(v, curveInfo?.unit);
  }
  const tipRows = $derived<TipRow[]>(
    hit ? [...hit.values.map((x) => ({ label: x.label, value: fmtVal(x.v, x.label) })), ...(hit.well ? [{ label: 'Blocked cell of', value: hit.well }] : [])] : [],
  );

  // ------------------------------------------------------------ toolbar
  const AXES: { value: Axis; label: string }[] = [
    { value: 'k', label: 'K layer' },
    { value: 'i', label: 'I section' },
    { value: 'j', label: 'J section' },
  ];
  function setIndex(v: number) {
    modeling.index = { ...modeling.index, [axis]: v };
  }
  const legendItems = $derived(
    scale?.kind === 'codes'
      ? scale.codes.map((c, i) => ({ label: c.name, color: scale.palette[i] }))
      : scale?.kind === 'net'
        ? [
            { label: `Net: ${(propertyCodes(desc, stepOutput('facies', desc)) ?? []).filter((c) => netSet.has(c.code)).map((c) => c.name).join(', ') || '–'}`, color: scale.palette[1] },
            { label: 'Non-net', color: scale.palette[0] },
          ]
        : [],
  );
  /** engine notes of the preview not already shown with the data analysis (left panel) */
  const previewNotes = $derived(layerMode || !preview ? [] : preview.notes.filter((n) => !data?.notes.includes(n)));
</script>

<div class="sc">
  <div class="tools">
    <Segmented label="Slice" size="sm" value={axis} options={AXES} onchange={(v) => (modeling.axis = v)} />
    {#if axisRange && sliceIndex !== null}
      <label class="idx">
        <span class="lbl">{axis.toUpperCase()}</span>
        <input
          type="range"
          min={axisRange[0]}
          max={axisRange[1]}
          step="1"
          value={sliceIndex}
          aria-label="{axis.toUpperCase()} index"
          oninput={(e) => setIndex(Number((e.currentTarget as HTMLInputElement).value))}
          style:--pct="{axisRange[1] > axisRange[0] ? ((sliceIndex - axisRange[0]) / (axisRange[1] - axisRange[0])) * 100 : 0}%"
        />
        <span class="val">{sliceIndex} <span class="lbl">of {axisRange[0]}–{axisRange[1]}</span></span>
      </label>
    {/if}
    {#if preview?.krigingStd && !layerMode}
      <Toggle label="Kriging std" bind:checked={modeling.showKstd} />
    {/if}
    <span class="status">
      {#if layerMode}
        <span class="tag">stored property</span>
      {:else if preview}
        <span class="tag preview" title="the slice a run would write with these parameters - nothing is stored until you run">preview · not stored</span>
        <span class="muted">{fmt.duration(preview.ms.total)}{previewLoading ? ' · updating…' : ''}<Elapsed active={previewLoading} /></span>
      {/if}
    </span>
  </div>

  <div class="stage" use:resize={(sz) => (size = sz)}>
    <canvas
      bind:this={canvas}
      class:grab={mapMode}
      class:stale={previewLoading && !!preview && !layerMode}
      onpointermove={onmove}
      onpointerdown={ondown}
      onpointerup={() => (drag = null)}
      onpointerleave={() => {
        hover = null;
        drag = null;
      }}
      onwheel={onwheel}
      ondblclick={resetView}
      aria-label="Model slice {axis.toUpperCase()} {sliceIndex}{mapMode ? '; drag to pan, wheel to zoom, double-click to fit' : ''}"
    ></canvas>
    {#each frames as f, fi (f.key)}
      {#if panes[fi]}
        <div class="ptitle" style:left="{panes[fi].x}px" style:width="{panes[fi].w}px">
          <span class="strong">{f.title}</span>
          <span class="muted">{f.sub}</span>
        </div>
      {/if}
    {/each}
    {#if hit && hover}
      <Tooltip open x={hover.x} y={hover.y} title="I {hit.i} · J {hit.j} · K {hit.k}" rows={tipRows} />
    {/if}

    {#if layerMode && axis !== 'k'}
      <div class="over"><EmptyState compact icon="layers" title="Existing properties are shown layer by layer" message="Switch to K layer; sections are drawn for model previews." /></div>
    {:else if layerMode && !layer}
      <div class="over"><EmptyState compact icon="layers" title={shownProperty ? `Reading ${shownProperty}…` : 'No property'} /></div>
    {:else if !layerMode && previewError && !preview}
      <div class="over"><ErrorNotice error={previewError} title="The preview failed" /></div>
    {:else if !layerMode && !preview && !modelsHere(modeling.step)}
      <div class="over"><EmptyState compact icon="info" title="Nothing to preview" message="Choose a property or a facies model for this step." /></div>
    {:else if !layerMode && !preview}
      <div class="over"><EmptyState compact icon="modeling" title={s.defaultsLoading || previewLoading ? 'Simulating the first preview…' : 'Waiting for parameters'} /><span class="muted"><Elapsed active={s.defaultsLoading || previewLoading} /></span></div>
    {/if}
    {#if previewError && preview && !layerMode}
      <div class="err"><ErrorNotice compact error={previewError} title="The latest parameters failed; the last good preview is shown" /></div>
    {/if}
  </div>

  <div class="foot">
    {#if scale?.kind === 'continuous'}
      <Colorbar domain={scale.domain} interpolator={scale.interp} label={scale.label} unit={scale.unit} scale={scale.log ? 'log' : 'linear'} length={200} />
    {:else if legendItems.length}
      <Legend items={legendItems} />
    {/if}
    <span class="meta">
      {#if preview && !layerMode}
        slice n = {fmt.int(preview.stats.n)}{#if preview.stats.mean !== null}{" · "}mean {fmt.unit(preview.stats.mean, curveInfo?.unit)} · std {fmt.num(preview.stats.std)}{/if}
        · <span title="Conditioning cells in the slice, of those in the zone">{fmt.int(preview.wellCells.a.length)} of {fmt.int(preview.conditioning.n)} well cells</span>
      {/if}
      {#if exaggeration}{" · "}vertical exaggeration ×{fmt.int(exaggeration)}{/if}
      {#if mapMode && zoom !== 1}{" · "}<button class="link" onclick={resetView}>fit</button>{/if}
    </span>
  </div>
  {#if diff.length}
    <div class="diff" aria-label="A versus B">
      <span class="strong">A → B</span>
      {#each diff.slice(0, 6) as d, i (i)}<span class="d">{d}</span>{/each}
      {#if diff.length > 6}<span class="muted">+{diff.length - 6} more</span>{/if}
    </div>
  {:else if pinned && preview}
    <div class="diff"><span class="muted">A and B have the same parameters: change something to compare (A keeps its data filter).</span></div>
  {/if}
  {#if previewNotes.length}
    <ul class="notes">{#each previewNotes as n, i (i)}<li>{n}</li>{/each}</ul>
  {/if}
</div>

<style>
  .sc {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    background: var(--surface);
  }
  .tools {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 12px;
    flex-wrap: wrap;
    row-gap: 6px;
  }
  .idx {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .idx input {
    width: 180px;
  }
  .val {
    font-variant-numeric: tabular-nums;
    font-weight: 600;
    min-width: 64px;
  }
  .lbl,
  .muted {
    color: var(--ink-2);
    font-weight: 400;
    font-size: var(--fs-sm);
  }
  .strong {
    font-weight: 600;
  }
  .status {
    margin-left: auto;
    display: flex;
    gap: 8px;
    align-items: center;
  }
  .tag {
    font-size: var(--fs-xs);
    padding: 1px 7px;
    border-radius: 9px;
    border: 1px solid var(--border-strong);
    color: var(--ink-2);
  }
  .tag.preview {
    border-style: solid;
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .stage {
    flex: 1;
    min-height: 120px;
    position: relative;
    margin: 0 12px;
  }
  canvas {
    position: absolute;
    inset: 0;
    display: block;
    transition: opacity 0.15s;
  }
  canvas.grab {
    cursor: grab;
  }
  canvas.stale {
    opacity: 0.85;
  }
  .ptitle {
    position: absolute;
    top: 0;
    height: 20px;
    display: flex;
    gap: 8px;
    align-items: baseline;
    white-space: nowrap;
    overflow: hidden;
    font-size: var(--fs-sm);
    pointer-events: none;
  }
  .ptitle .muted {
    overflow: hidden;
    text-overflow: ellipsis;
    font-size: var(--fs-xs);
  }
  .over {
    position: absolute;
    inset: 22px 0 0;
    display: grid;
    place-items: center;
    background: var(--surface);
  }
  .err {
    position: absolute;
    left: 8px;
    right: 8px;
    bottom: 8px;
  }
  .foot {
    display: flex;
    align-items: center;
    gap: 16px;
    padding: 6px 12px 8px;
    flex-wrap: wrap;
    row-gap: 4px;
  }
  .meta {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .link {
    border: 0;
    background: none;
    color: var(--accent-ink);
    cursor: pointer;
    font: inherit;
    padding: 0;
  }
  .diff {
    display: flex;
    gap: 6px 12px;
    flex-wrap: wrap;
    padding: 0 12px 8px;
    font-size: var(--fs-xs);
  }
  .d {
    font-family: var(--font-mono);
    color: var(--ink);
  }
  .notes {
    margin: 0 12px 8px;
    padding: 6px 10px 6px 24px;
    background: var(--surface-2);
    border-radius: var(--radius-sm);
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  input[type='range'] {
    -webkit-appearance: none;
    appearance: none;
    height: 18px;
    background: transparent;
    margin: 0;
    cursor: pointer;
  }
  input[type='range']::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(to right, var(--accent) 0 var(--pct), var(--surface-2) var(--pct) 100%);
    border: 1px solid var(--border);
  }
  input[type='range']::-webkit-slider-thumb {
    -webkit-appearance: none;
    appearance: none;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: var(--surface);
    border: 2px solid var(--accent);
    margin-top: -6px;
  }
  input[type='range']:focus-visible {
    outline: none;
  }
  input[type='range']:focus-visible::-webkit-slider-thumb {
    box-shadow: var(--focus-ring);
  }
</style>
