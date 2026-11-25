<!--
  Single-well log plot: depth + zone tracks, editable curve tracks drawn on one HiDPI canvas,
  a depth overview bar for navigation, a cursor with a fixed read-out strip aligned under the
  tracks, picks, global-filter cutoffs and (optionally) dimming of samples failing the filter.

  Data: the whole well once at overview resolution, plus the visible MD window (padded) at a
  resolution matched to the pixel height, re-requested (debounced) as the user zooms/pans.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { WellLogs, ZoneInterval } from '$lib/api/types';
  import { setupCanvas, crisp } from '$lib/charts/canvas';
  import { chartTheme, codeColor, curveColor, withAlpha, zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { resize } from '$lib/charts/resize';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { drawSingle, logValue, nearestRow, sameScale, yOf, type LogArrays, type PlacedTrack } from './draw';
  import { logs, type DepthAxis } from './store.svelte';
  import TrackHeader from './TrackHeader.svelte';
  import { DEPTH_W, MIN_TRACK_W, ZONE_W, trackFor, type Track } from './tracks';
  import WellPicker from './WellPicker.svelte';

  let { modeSwitch }: { modeSwitch: Snippet } = $props();

  const OVERVIEW_SAMPLES = 1500;
  const OV_W = 24;
  const GAP = 10;
  const CURVE_ROW = 34;
  const READ_ROW = 16;

  const s = $derived(project.summary!);
  const wells = $derived(s.wells);
  const inFilter = $derived(new Set(filter.activeWells));

  // ------------------------------------------------------------ well choice
  function defaultWell(): string | null {
    const hl = ui.highlightedWell;
    if (hl && project.well(hl)) return hl;
    const active = filter.activeWells.map((n) => project.well(n)!).filter(Boolean);
    return (active.find((w) => w.nSamples > 0) ?? wells.find((w) => w.nSamples > 0) ?? wells[0])?.name ?? null;
  }
  $effect(() => {
    if (!logs.well || !project.well(logs.well)) logs.well = defaultWell();
  });
  // follow the shared highlighted well
  $effect(() => {
    const hl = ui.highlightedWell;
    if (hl && hl !== logs.well && project.well(hl)) logs.well = hl;
  });
  function choose(name: string) {
    logs.well = name;
    ui.highlightedWell = name;
  }
  const wellIdx = $derived(wells.findIndex((w) => w.name === logs.well));
  function step(d: -1 | 1) {
    const n = wells.length;
    if (!n) return;
    choose(wells[(wellIdx + d + n) % n].name);
  }
  const info = $derived(logs.well ? project.well(logs.well) : undefined);
  const hasLogs = $derived((info?.nSamples ?? 0) > 0);

  // ------------------------------------------------------------ data
  const overview = createQuery<WellLogs>(() =>
    logs.well ? { method: 'well_logs', params: { well: logs.well, maxSamples: OVERVIEW_SAMPLES } } : null,
  );
  const ov = $derived(overview.data && overview.data.well === logs.well ? overview.data : undefined);

  /** full extent of the well on the current axis */
  const extent = $derived.by<[number, number] | null>(() => {
    if (!ov || !ov.md.length) return null;
    const arr = logs.axis === 'md' ? ov.md : ov.tvdss;
    let lo = Infinity;
    let hi = -Infinity;
    for (const v of arr) {
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    if (!(hi > lo)) return Number.isFinite(lo) ? [lo - 5, lo + 5] : null;
    return [lo, hi];
  });

  // visible window [top, base] in axis units, kept per well + axis while the view lives
  let win = $state<{ key: string; top: number; base: number } | null>(null);
  const winKey = $derived(`${logs.well}|${logs.axis}|${project.generation}`);
  const view = $derived.by(() => {
    if (win && win.key === winKey) return win;
    if (!extent) return null;
    const pad = (extent[1] - extent[0]) * 0.01;
    return { key: winKey, top: extent[0] - pad, base: extent[1] + pad };
  });
  function setView(top: number, base: number) {
    if (!extent) return;
    const full = extent[1] - extent[0];
    let span = Math.max(0.5, Math.min(base - top, full * 1.2 + 10));
    let t = top;
    const slack = Math.max(span * 0.1, 2);
    t = Math.max(extent[0] - slack, Math.min(t, extent[1] + slack - span));
    if (span > full + 2 * slack) {
      span = full + 2 * slack;
      t = extent[0] - slack;
    }
    win = { key: winKey, top: t, base: t + span };
  }
  function fitAll() {
    win = null;
  }
  function fitInterval(a: number, b: number) {
    const pad = Math.max((b - a) * 0.08, 1);
    setView(a - pad, b + pad);
  }

  /** MD range covered by an axis window (via the overview's MD <-> TVDSS pairs). */
  function mdRangeOf(top: number, base: number): [number, number] | null {
    if (!ov) return null;
    if (logs.axis === 'md') return [top, base];
    let lo = Infinity;
    let hi = -Infinity;
    const n = ov.md.length;
    for (let i = 0; i < n; i++) {
      const z = ov.tvdss[i];
      if (z >= top && z <= base) {
        const a = ov.md[Math.max(0, i - 1)];
        const b = ov.md[Math.min(n - 1, i + 1)];
        if (a < lo) lo = a;
        if (b > hi) hi = b;
      }
    }
    return hi > lo ? [lo, hi] : null;
  }

  function niceStep(x: number) {
    const p = 10 ** Math.floor(Math.log10(Math.max(x, 1e-6)));
    const m = x / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
  }

  // detail: the visible MD window at pixel resolution (debounced, latest wins)
  let detail = $state.raw<{ well: string; range: [number, number]; density: number; data: WellLogs } | null>(null);
  let detailError = $state.raw<ApiCallError | null>(null);
  let detailLoading = $state(false);
  let detailSeq = 0;
  $effect(() => {
    const well = logs.well;
    const v = view;
    const h = bodyH;
    if (!well || !v || !ov || !ov.decimated || h <= 0) return;
    const mdr = mdRangeOf(v.top, v.base);
    if (!mdr) return;
    const span = Math.max(mdr[1] - mdr[0], 0.5);
    // rows per metre wanted: ~2 rows per pixel row (decimation returns min+max per bucket)
    const want = (h * 2) / span;
    const d = detail;
    if (d && d.well === well && d.range[0] <= mdr[0] && d.range[1] >= mdr[1] && d.density >= want * 0.7 && d.density <= want * 4) return;
    const q = niceStep(span / 4);
    const a = Math.floor((mdr[0] - span * 0.5) / q) * q;
    const b = Math.ceil((mdr[1] + span * 0.5) / q) * q;
    const maxSamples = Math.min(20000, Math.max(600, Math.round((want * (b - a)) / 200) * 200));
    const id = ++detailSeq;
    const timer = setTimeout(async () => {
      detailLoading = true;
      try {
        const r = await call<WellLogs>('well_logs', { well, mdRange: [a, b], maxSamples });
        if (id !== detailSeq) return;
        detail = { well, range: [a, b], density: maxSamples / (b - a), data: r };
        detailError = null;
      } catch (e) {
        if (id === detailSeq) detailError = toApiError(e, 'well_logs');
      } finally {
        if (id === detailSeq) detailLoading = false;
      }
    }, 160);
    return () => clearTimeout(timer);
  });

  /** what is drawn: the detail window when it covers the view, else the overview */
  const shown = $derived.by<{ data: WellLogs; decimated: boolean; nTotal: number; isDetail: boolean } | null>(() => {
    if (!ov) return null;
    const v = view;
    const d = detail;
    if (v && d && d.well === logs.well) {
      const mdr = mdRangeOf(v.top, v.base);
      if (mdr && d.range[0] <= mdr[0] + 1e-6 && d.range[1] >= mdr[1] - 1e-6)
        return { data: d.data, decimated: d.data.decimated, nTotal: d.data.nTotal, isDetail: true };
    }
    return { data: ov, decimated: ov.decimated, nTotal: ov.nTotal, isDetail: false };
  });
  const arrays = $derived<LogArrays | null>(shown ? shown.data : null);
  const intervals = $derived<ZoneInterval[]>(ov?.zoneIntervals ?? []);
  const tops = $derived(ov?.tops ?? []);
  const wellZones = $derived.by(() => {
    const seen = new Set(intervals.map((iv) => iv.zone));
    return s.zones.map((z) => z.name).filter((z) => seen.has(z));
  });

  // ------------------------------------------------------------ global filter mask
  const pass = $derived.by<Uint8Array | null>(() => {
    if (!logs.showFilter || !arrays) return null;
    const f = filter.value;
    const n = arrays.md.length;
    const out = new Uint8Array(n).fill(1);
    if (f.zones) {
      const codes = new Set(f.zones.map((z) => project.zone(z)?.code).filter((c) => c !== undefined));
      for (let i = 0; i < n; i++) if (!codes.has(arrays.zone[i])) out[i] = 0;
    }
    for (const c of f.cutoffs ?? []) {
      const v = arrays.curves[c.curve];
      for (let i = 0; i < n; i++) {
        const x = v ? v[i] : NaN;
        if (!(x === x) || (c.min != null && x < c.min) || (c.max != null && x > c.max)) out[i] = 0;
      }
    }
    return out;
  });
  const passShare = $derived.by(() => {
    if (!pass || !pass.length) return null;
    let k = 0;
    for (const p of pass) k += p;
    return k / pass.length;
  });
  const cutoffCurves = $derived(new Set((filter.value.cutoffs ?? []).map((c) => c.curve)));

  // ------------------------------------------------------------ layout
  let areaW = $state(0);
  let areaH = $state(0);
  const tracks = $derived(logs.tracks);
  const present = $derived(new Set(info?.curves ?? []));
  const maxCurves = $derived(Math.max(1, ...tracks.map((t) => t.curves.length)));
  const headH = $derived(
    Math.max(60, ...tracks.map((t) => t.curves.length * CURVE_ROW + (t.crossover ? 16 : 0) + 18)),
  );
  const readH = $derived(Math.max(2, maxCurves) * READ_ROW + 14);
  const bodyH = $derived(Math.max(120, areaH - headH - readH));
  const placed = $derived.by(() => {
    const avail = Math.max(0, areaW - OV_W - GAP);
    const rest = avail - DEPTH_W - ZONE_W;
    const sumW = tracks.reduce((a, t) => a + t.weight, 0) || 1;
    let x = DEPTH_W + ZONE_W;
    const out: PlacedTrack[] = [];
    for (const t of tracks) {
      const w = Math.floor(Math.max(MIN_TRACK_W * t.weight, (rest * t.weight) / sumW));
      out.push({ track: t, x, w });
      x += w;
    }
    return { tracks: out, width: Math.max(x, DEPTH_W + ZONE_W) };
  });

  function updateTrack(i: number, t: Track) {
    logs.tracks = tracks.map((tt, k) => (k === i ? t : tt));
  }
  function removeTrack(i: number) {
    logs.tracks = tracks.filter((_, k) => k !== i);
  }
  function moveTrack(i: number, d: -1 | 1) {
    const next = [...tracks];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    logs.tracks = next;
  }
  let addPick = $state('');
  function addTrack(name: string) {
    const ci = project.curve(name);
    if (ci) logs.tracks = [...tracks, trackFor(ci)];
    addPick = '';
  }

  // ------------------------------------------------------------ interaction
  let canvas = $state<HTMLCanvasElement>();
  let ovCanvas = $state<HTMLCanvasElement>();
  let cursor = $state<number | null>(null);
  let hoverZone = $state<string | null>(null);
  let drag = $state.raw<{ y: number; top: number; base: number; moved: boolean; x: number } | null>(null);

  const depthAtY = (y: number) => (view ? view.top + (y / bodyH) * (view.base - view.top) : 0);
  function zoneIntervalAt(d: number): ZoneInterval | undefined {
    return intervals.find((iv) => {
      const a = logs.axis === 'md' ? iv.topMd : iv.topTvdss;
      const b = logs.axis === 'md' ? iv.baseMd : iv.baseTvdss;
      return d >= Math.min(a, b) && d <= Math.max(a, b);
    });
  }
  function local(e: PointerEvent | WheelEvent) {
    const r = canvas!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function onMove(e: PointerEvent) {
    const p = local(e);
    if (drag && view) {
      const dy = p.y - drag.y;
      if (Math.abs(dy) > 3) drag.moved = true;
      const k = (drag.base - drag.top) / bodyH;
      setView(drag.top - dy * k, drag.base - dy * k);
    }
    cursor = depthAtY(p.y);
    const inZone = p.x >= DEPTH_W && p.x < DEPTH_W + ZONE_W;
    hoverZone = inZone ? (zoneIntervalAt(cursor)?.zone ?? null) : null;
  }
  function onDown(e: PointerEvent) {
    if (!view || e.button !== 0) return;
    const p = local(e);
    drag = { y: p.y, x: p.x, top: view.top, base: view.base, moved: false };
    canvas!.setPointerCapture(e.pointerId);
  }
  function onUp() {
    if (drag && !drag.moved && drag.x >= DEPTH_W && drag.x < DEPTH_W + ZONE_W) {
      const iv = zoneIntervalAt(depthAtY(drag.y));
      if (iv) fitRun(iv);
    }
    drag = null;
  }
  function fitRun(iv: ZoneInterval) {
    const ds = logs.axis === 'md' ? [iv.topMd, iv.baseMd] : [iv.topTvdss, iv.baseTvdss];
    fitInterval(Math.min(...ds), Math.max(...ds));
  }
  /** Zoom to a zone: its first penetration (a high-angle well can re-enter a zone several times). */
  function fitZone(z: string) {
    const run = intervals.find((iv) => iv.zone === z);
    if (run) fitRun(run);
  }
  const wheel = (node: HTMLElement) => {
    const fn = (e: WheelEvent) => {
      if (!view) return;
      e.preventDefault();
      const p = local(e);
      const anchor = depthAtY(p.y);
      const f = Math.exp(e.deltaY * 0.0015);
      const top = anchor - (anchor - view.top) * f;
      const base = anchor + (view.base - anchor) * f;
      setView(top, base);
    };
    node.addEventListener('wheel', fn, { passive: false });
    return { destroy: () => node.removeEventListener('wheel', fn) };
  };
  function onKey(e: KeyboardEvent) {
    if (!view) return;
    const span = view.base - view.top;
    const m: Record<string, [number, number]> = {
      ArrowDown: [span * 0.1, span * 0.1],
      ArrowUp: [-span * 0.1, -span * 0.1],
      PageDown: [span * 0.8, span * 0.8],
      PageUp: [-span * 0.8, -span * 0.8],
      '+': [span * 0.2, -span * 0.2],
      '=': [span * 0.2, -span * 0.2],
      '-': [-span * 0.25, span * 0.25],
    };
    const d = m[e.key];
    if (!d) return;
    e.preventDefault();
    setView(view.top + d[0], view.base + d[1]);
  }

  // overview bar: click / drag to centre the window there
  let ovDrag = false;
  function ovPoint(e: PointerEvent) {
    if (!extent || !view) return;
    const r = ovCanvas!.getBoundingClientRect();
    const d = extent[0] + ((e.clientY - r.top) / r.height) * (extent[1] - extent[0]);
    const span = view.base - view.top;
    setView(d - span / 2, d + span / 2);
  }

  // ------------------------------------------------------------ drawing (rAF)
  let raf = 0;
  $effect(() => {
    const theme = chartTheme();
    const input = {
      theme,
      width: placed.width,
      height: bodyH,
      tracks: placed.tracks,
      scale: view ? { top: view.top, base: view.base, height: bodyH } : null,
      axis: logs.axis as DepthAxis,
      data: arrays,
      intervals,
      tops,
      showPicks: logs.showPicks,
      pass,
      cutoffs: filter.value.cutoffs ?? [],
      cursor,
      hoverZone,
      zc: new Map(s.zones.map((z) => [z.name, zoneColor(z.name)])),
      extent,
    };
    // touch the per-curve colours so a theme flip / filter change re-renders
    for (const pt of placed.tracks) for (const tc of pt.track.curves) curveColor(project.curve(tc.curve) ?? tc.curve);
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      if (canvas && input.scale) {
        const ctx = setupCanvas(canvas, input.width, input.height);
        drawSingle({
          ctx,
          width: input.width,
          height: input.height,
          theme: input.theme,
          depthX: 0,
          depthW: DEPTH_W,
          zoneX: DEPTH_W,
          zoneW: ZONE_W,
          tracks: input.tracks,
          scale: input.scale,
          axis: input.axis,
          data: input.data,
          intervals: input.intervals,
          tops: input.tops,
          showPicks: input.showPicks,
          zoneColor: (n) => input.zc.get(n) ?? input.theme.other,
          curveInfo: (n) => project.curve(n),
          pass: input.pass,
          cutoffs: input.cutoffs,
          cursor: input.cursor,
          hoverZone: input.hoverZone,
        });
      }
      if (ovCanvas && input.extent && input.scale) drawOverview(input.extent, input.scale, input.theme, input.zc);
    });
    return () => cancelAnimationFrame(raf);
  });

  function drawOverview(
    ext: [number, number],
    sc: { top: number; base: number },
    t: ReturnType<typeof chartTheme>,
    zc: Map<string, string>,
  ) {
    const H = bodyH;
    const ctx = setupCanvas(ovCanvas!, OV_W, H);
    const y = yOf({ top: ext[0], base: ext[1], height: H });
    ctx.fillStyle = t.surface2;
    ctx.fillRect(0, 0, OV_W, H);
    for (const iv of intervals) {
      const a = y(logs.axis === 'md' ? iv.topMd : iv.topTvdss);
      const b = y(logs.axis === 'md' ? iv.baseMd : iv.baseTvdss);
      ctx.fillStyle = zc.get(iv.zone) ?? t.other;
      ctx.fillRect(4, Math.min(a, b), OV_W - 8, Math.max(1, Math.abs(b - a)));
    }
    const a = Math.max(0, y(sc.top));
    const b = Math.min(H, y(sc.base));
    ctx.fillStyle = withAlpha(t.page, 0.55);
    ctx.fillRect(0, 0, OV_W, a);
    ctx.fillRect(0, b, OV_W, H - b);
    ctx.strokeStyle = t.ink;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(1, crisp(a), OV_W - 2, Math.max(2, b - a - 1));
  }

  // ------------------------------------------------------------ read-out
  const readout = $derived.by(() => {
    if (cursor === null || !arrays || !view) return null;
    const depth = logs.axis === 'md' ? arrays.md : arrays.tvdss;
    const i = nearestRow(depth, cursor, logs.axis === 'md');
    const tol = (2 * (view.base - view.top)) / bodyH + 0.3;
    const ok = i >= 0 && Math.abs(depth[i] - cursor) <= Math.max(tol, 0.6);
    const iv = zoneIntervalAt(cursor);
    return {
      row: ok ? i : -1,
      md: ok ? arrays.md[i] : logs.axis === 'md' ? cursor : NaN,
      tvdss: ok ? arrays.tvdss[i] : logs.axis === 'tvdss' ? cursor : NaN,
      zone: iv?.zone ?? null,
      pass: ok && pass ? pass[i] === 1 : null,
    };
  });
  function valueAt(curve: string): number {
    const r = readout;
    if (!r || r.row < 0 || !arrays) return NaN;
    return arrays.curves[curve]?.[r.row] ?? NaN;
  }

  const discreteLegends = $derived(
    tracks
      .filter((t) => t.kind === 'discrete')
      .map((t) => {
        const c = project.curve(t.curves[0].curve);
        return { curve: t.curves[0].curve, items: (c?.codes ?? []).map((k) => ({ label: k.name, color: codeColor(t.curves[0].curve, k.code) })) };
      })
      .filter((l) => l.items.length),
  );
  const addOptions = $derived([
    { value: '', label: 'Add track…' },
    ...s.curves.map((c) => ({ value: c.name, label: `${c.name}${c.unit ? ` (${c.unit})` : ''}${present.has(c.name) ? '' : ' – not in this well'}` })),
  ]);
  const zoneOptions = $derived([{ value: '', label: 'Fit zone…' }, ...wellZones.map((z) => ({ value: z, label: z }))]);
  let zonePick = $state('');

  // ------------------------------------------------------------ CSV export (full resolution, visible window)
  let exportMsg = $state<string | null>(null);
  let exporting = $state(false);
  async function exportCsv() {
    if (!logs.well || !view) return;
    const mdr = mdRangeOf(view.top, view.base);
    if (!mdr) return;
    exporting = true;
    exportMsg = null;
    try {
      const r = await call<WellLogs>('well_logs', { well: logs.well, mdRange: mdr, maxSamples: 500000 });
      const names = Object.keys(r.curves);
      const zname = new Map(s.zones.map((z) => [z.code, z.name]));
      const rows = Array.from(r.md, (_, i) => [
        round(r.md[i]),
        round(r.tvdss[i]),
        zname.get(r.zone[i]) ?? null,
        ...names.map((c) => (Number.isFinite(r.curves[c][i]) ? r.curves[c][i] : null)),
      ]);
      const out = await call<{ path: string | null }>('export_csv', {
        defaultName: `${logs.well.replace(/[^\w.-]+/g, '_')}_${Math.round(mdr[0])}-${Math.round(mdr[1])}m.csv`,
        columns: ['MD', 'TVDSS', 'ZONE', ...names],
        rows,
      });
      exportMsg = out.path ? `Saved ${fmt.int(rows.length)} rows to ${out.path}` : null;
    } catch (e) {
      exportMsg = toApiError(e).message;
    } finally {
      exporting = false;
    }
  }
  const round = (v: number) => Math.round(v * 1000) / 1000;
  const highAngle = $derived(logs.axis === 'tvdss' && (info?.maxInclination ?? 0) > 60);
</script>

<div class="single">
  <div class="toolbar">
    {@render modeSwitch()}
    <span class="sep"></span>
    <Segmented
      label="Depth axis"
      bind:value={logs.axis}
      options={[
        { value: 'md', label: 'MD' },
        { value: 'tvdss', label: 'TVDSS' },
      ]}
      onchange={() => (win = null)}
    />
    <Button size="sm" icon="refresh" onclick={fitAll} disabled={!extent}>Fit all</Button>
    <Select label="Fit zone" hideLabel bind:value={zonePick} options={zoneOptions} disabled={!wellZones.length}
      onchange={(z) => z && fitZone(z)} width="150px" />
    <Toggle label="Picks" bind:checked={logs.showPicks} />
    <Toggle label="Show filter" bind:checked={logs.showFilter} disabled={!hasLogs} />
    <span class="grow"></span>
    <Select label="Add track" hideLabel bind:value={addPick} options={addOptions} onchange={(v) => v && addTrack(v)} width="150px" />
    <IconButton icon="layers" label="Reset track layout" onclick={() => logs.resetLayout()} />
    <IconButton icon="download" label="Export visible interval as CSV (full resolution)" onclick={exportCsv} disabled={!hasLogs || exporting} />
  </div>

  <div class="body">
    <aside class="side">
      <div class="nav">
        <IconButton icon="chevronRight" class="flip" label="Previous well" onclick={() => step(-1)} />
        <div class="cur" title={logs.well ?? ''}>
          <span class="lbl">Well {wellIdx + 1} of {wells.length}</span>
          <strong>{logs.well ?? '–'}</strong>
        </div>
        <IconButton icon="chevronRight" label="Next well" onclick={() => step(1)} />
      </div>
      <WellPicker {wells} selected={logs.well} {inFilter} onselect={choose} />
    </aside>

    <section class="plotcol">
      <div class="status muted">
        {#if info}
          <span>{info.name}</span>
          <span>·</span>
          {#if hasLogs}
            <span>n = {fmt.int(shown?.nTotal ?? info.nSamples)} samples in view range</span>
            {#if shown?.decimated}<span class="warn" title="Each depth bucket keeps its min and max, so spikes and thin beds survive. Zoom in for every sample.">· decimated for display</span>{/if}
          {:else}
            <span>picks only – no log curves</span>
          {/if}
          {#if view}<span>· {fmt.range(view.top, view.base, 'm')} {logs.axis === 'md' ? 'MD' : 'TVDSS'}</span>{/if}
          {#if passShare !== null}<span>· {fmt.pct(passShare)} of shown samples pass the filter</span>{/if}
          {#if info.maxInclination != null && info.maxInclination > 10}<span>· max incl. {fmt.deg(info.maxInclination)}</span>{/if}
          {#if highAngle}<span class="warn"><Icon name="warning" size={12} /> high-angle well: a TVDSS axis folds the log</span>{/if}
          {#if exportMsg}<span>· {exportMsg}</span>{/if}
        {/if}
      </div>

      <div class="area" use:resize={(sz) => ((areaW = sz.width), (areaH = sz.height))}>
        {#if overview.error && !ov}
          <ErrorNotice error={overview.error} onretry={overview.refetch} />
        {:else}
          <div class="ovbar" style:top="{headH}px">
            <canvas
              bind:this={ovCanvas}
              aria-label="Depth overview: drag to move the visible window"
              onpointerdown={(e) => { ovDrag = true; (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); ovPoint(e); }}
              onpointermove={(e) => ovDrag && ovPoint(e)}
              onpointerup={() => (ovDrag = false)}
            ></canvas>
          </div>
          <div class="tracks" style:left="{OV_W + GAP}px">
            <div class="inner" style:width="{placed.width}px">
              <div class="heads" style:height="{headH}px">
                <div class="fixed" style:width="{DEPTH_W}px">
                  <span class="ax">{logs.axis === 'md' ? 'MD' : 'TVDSS'}</span>
                  <span class="ax2">{logs.axis === 'md' ? 'TVDSS' : 'MD'}</span>
                  <span class="unit">m</span>
                </div>
                <div class="fixed zonehead" style:width="{ZONE_W}px">
                  <span class="ax">Zone</span>
                  <span class="unit">click a band to zoom</span>
                </div>
                {#each placed.tracks as pt, i (pt.track.id)}
                  <TrackHeader
                    track={pt.track}
                    width={pt.w}
                    {present}
                    curves={s.curves}
                    {cutoffCurves}
                    first={i === 0}
                    last={i === placed.tracks.length - 1}
                    onchange={(t) => updateTrack(i, t)}
                    onremove={() => removeTrack(i)}
                    onmove={(d) => moveTrack(i, d)}
                  />
                {/each}
              </div>
              <div class="canvaswrap" class:stale={detailLoading && !shown?.isDetail}>
                <canvas
                  bind:this={canvas}
                  class:dragging={!!drag}
                  tabindex="0"
                  aria-label="Log tracks of {logs.well}: wheel to zoom, drag to pan, arrow keys / PageUp / PageDown / + / - from the keyboard"
                  use:wheel
                  onpointermove={onMove}
                  onpointerdown={onDown}
                  onpointerup={onUp}
                  onpointerleave={() => { if (!drag) { cursor = null; hoverZone = null; } }}
                  onkeydown={onKey}
                ></canvas>
                {#if ov && !hasLogs}
                  <div class="nolog" style:left="{DEPTH_W + ZONE_W + 16}px">
                    <Icon name="info" size={16} />
                    <p><strong>{logs.well}</strong> has picks and a trajectory but no log curves, so only its zones, picks and depths are shown.</p>
                  </div>
                {/if}
              </div>
              <div class="readout num" style:height="{readH}px" aria-live="off">
                <div class="cell" style:width="{DEPTH_W}px">
                  {#if readout}
                    <span class="rv"><b>{fmt.fixed(readout.md, 1)}</b> <i>MD</i></span>
                    <span class="rv"><b>{fmt.fixed(readout.tvdss, 1)}</b> <i>TVDSS</i></span>
                  {:else}
                    <span class="hint">Hover the tracks</span>
                  {/if}
                </div>
                <div class="cell" style:width="{ZONE_W}px">
                  {#if readout}
                    <span class="rv zone"><span class="chip" style:background={readout.zone ? zoneColor(readout.zone) : 'transparent'}></span><b>{readout.zone ?? 'no zone'}</b></span>
                    {#if readout.pass !== null}<span class="rv"><i>{readout.pass ? 'passes filter' : 'fails filter'}</i></span>{/if}
                  {/if}
                </div>
                {#each placed.tracks as pt (pt.track.id)}
                  <div class="cell" style:width="{pt.w}px">
                    {#if readout}
                      {#each pt.track.curves as tc, k (tc.curve)}
                        {@const ci = project.curve(tc.curve)}
                        <span class="rv">
                          {#if pt.track.kind === 'curves'}
                            <svg width="10" height="4" aria-hidden="true"><line x1="0" x2="10" y1="2" y2="2" stroke={curveColor(ci ?? tc.curve)} stroke-width="2" stroke-dasharray={k > 0 && sameScale(pt.track.curves[0], tc) ? '3 1.5' : undefined} /></svg>
                          {:else}
                            <span class="chip" style:background={Number.isFinite(valueAt(tc.curve)) ? codeColor(tc.curve, valueAt(tc.curve)) : 'transparent'}></span>
                          {/if}
                          <b>{ci?.kind === 'discrete' ? fmt.value(valueAt(tc.curve), ci) : logValue(valueAt(tc.curve), ci?.unit)}</b>
                          <i>{tc.curve}</i>
                        </span>
                      {/each}
                    {/if}
                  </div>
                {/each}
              </div>
            </div>
          </div>
          <LoadingVeil show={overview.loading && !ov} />
        {/if}
      </div>
      {#if discreteLegends.length || detailError}
        <div class="legends">
          {#each discreteLegends as l (l.curve)}
            <span class="ltitle">{l.curve}</span>
            <Legend items={l.items} shape="rect" />
          {/each}
          {#if detailError}<ErrorNotice error={detailError} compact />{/if}
        </div>
      {/if}
    </section>
  </div>
</div>

<style>
  .single {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 16px;
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
  }
  .sep {
    width: 1px;
    height: 20px;
    background: var(--border);
  }
  .grow {
    flex: 1;
  }
  .body {
    flex: 1;
    min-height: 0;
    display: flex;
  }
  .side {
    width: 208px;
    flex: none;
    display: flex;
    flex-direction: column;
    border-right: 1px solid var(--border);
    padding-top: 8px;
    min-height: 0;
  }
  .nav {
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 0 6px 8px;
  }
  .cur {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    line-height: 1.2;
  }
  .cur strong {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lbl {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .plotcol {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    padding: 8px 16px 10px;
    gap: 6px;
  }
  .status {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    align-items: center;
    font-size: var(--fs-sm);
    min-height: 18px;
  }
  .status .warn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .area {
    position: relative;
    flex: 1;
    min-height: 0;
  }
  .ovbar {
    position: absolute;
    left: 0;
    width: 24px;
  }
  .ovbar canvas {
    display: block;
    border-radius: 3px;
    cursor: ns-resize;
  }
  .tracks {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    overflow-x: auto;
    overflow-y: hidden;
  }
  .inner {
    border: 1px solid var(--axis);
    border-radius: 2px;
    background: var(--surface);
    box-sizing: content-box;
  }
  .heads {
    display: flex;
    border-bottom: 1px solid var(--axis);
  }
  .fixed {
    flex: none;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    padding: 4px 6px;
    border-right: 1px solid var(--axis);
    font-size: var(--fs-sm);
    line-height: 16px;
  }
  .fixed .ax {
    font-weight: 600;
  }
  .fixed .ax2,
  .fixed .unit {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .zonehead .unit {
    line-height: 13px;
  }
  .canvaswrap {
    position: relative;
    transition: opacity 0.15s;
  }
  .canvaswrap.stale {
    opacity: 0.85;
  }
  canvas {
    display: block;
    touch-action: none;
  }
  .canvaswrap canvas {
    cursor: crosshair;
  }
  .canvaswrap canvas.dragging {
    cursor: grabbing;
  }
  .canvaswrap canvas:focus-visible {
    box-shadow: inset 0 0 0 2px var(--accent);
    border-radius: 0;
  }
  .nolog {
    position: absolute;
    top: 24px;
    max-width: 360px;
    display: flex;
    gap: 8px;
    padding: 10px 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--ink-2);
    font-size: var(--fs-sm);
    pointer-events: none;
  }
  .readout {
    display: flex;
    border-top: 1px solid var(--axis);
    background: var(--surface-2);
    font-size: var(--fs-xs);
  }
  .cell {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: 0;
    padding: 6px 6px;
    border-right: 1px solid var(--border);
    overflow: hidden;
  }
  .rv {
    display: flex;
    align-items: center;
    gap: 4px;
    line-height: 16px;
    white-space: nowrap;
  }
  .rv b {
    color: var(--ink);
    font-weight: 600;
  }
  .rv i {
    color: var(--ink-2);
    font-style: normal;
  }
  .rv.zone b {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .chip {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 2px;
    flex: none;
  }
  .hint {
    color: var(--ink-2);
  }
  .legends {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    padding-left: 34px;
  }
  .ltitle {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  :global(.ibtn.flip) {
    transform: scaleX(-1);
  }
</style>
