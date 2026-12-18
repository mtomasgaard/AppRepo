<!--
  Single-well log plot: depth + zone tracks, editable curve tracks drawn on one HiDPI canvas,
  a depth overview bar for navigation, a cursor with a fixed read-out strip aligned under the
  tracks, picks, global-filter cutoffs and (optionally) dimming of samples failing the filter.

  Data: the whole well once at overview resolution, plus the visible MD window (padded) at a
  resolution matched to the pixel height, re-requested (debounced) as the user zooms/pans.

  Linked views: the samples of this well that are marked (lib/state/marking.svelte.ts) are
  drawn as bands in the marking colour with a flag strip, and ticked on the depth overview bar;
  "Mark interval" (then drag) adds a depth interval of this well to the marking.
-->
<script lang="ts">
  import { dock } from '$lib/link/dock.svelte';
  import type { Snippet } from 'svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { WellLogs, ZoneInterval } from '$lib/api/types';
  import type { Exclusion, FilterIntervals } from '$lib/api/types.quality';
  import { quality, WELL_TYPES } from '$lib/state/quality.svelte';
  import { setupCanvas, crisp } from '$lib/charts/canvas';
  import { chartTheme, codeColor, curveColor, withAlpha, zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { resize } from '$lib/charts/resize';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { DEPTH_KEY, marking } from '$lib/state/marking.svelte';
  import { maskByRuns } from '$lib/link/runs';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { capture, drawSingle, logValue, nearestRow, sameScale, yOf, type ExclusionMark, type LogArrays, type PlacedTrack } from './draw';
  import ExclusionForm from './ExclusionForm.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import { DepthMap } from './axis';
  import { GEOMETRY_CURVES, mdPassMask, filterIsActive, steepIntervals } from './quality';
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
  const wellType = $derived(logs.well ? quality.wellType(logs.well) : 'unknown');
  const typeLabel = (t: string) => WELL_TYPES.find((w) => w.type === t)?.label ?? null;
  /** log curves of the well plus the derived geometry curves (INCL, TVDUNC) every well carries */
  const fetchCurves = $derived([...(info?.curves ?? []), ...GEOMETRY_CURVES]);

  // ------------------------------------------------------------ data
  const overview = createQuery<WellLogs>(() =>
    logs.well ? { method: 'well_logs', params: { well: logs.well, curves: fetchCurves, maxSamples: OVERVIEW_SAMPLES } } : null,
  );
  const ov = $derived(overview.data && overview.data.well === logs.well ? overview.data : undefined);

  /** full extent of the well on the current axis (depth units) */
  const depthExtent = $derived.by<[number, number] | null>(() => {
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

  // ---- "Selected zones only": a broken depth axis made of the selected zones' intervals
  const zoneFilterNarrow = $derived(filter.zones !== null && filter.activeZones.length < s.zones.length);
  const zoneOnly = $derived(logs.zoneOnlyPref ?? zoneFilterNarrow);
  const selectedZones = $derived(new Set(filter.activeZones));
  /** broken axis over the kept intervals; null when the well has none of the selected zones */
  const keptMap = $derived.by<DepthMap | null>(() =>
    DepthMap.fromRanges(
      (ov?.zoneIntervals ?? [])
        .filter((iv) => selectedZones.has(iv.zone))
        .map((iv) => (logs.axis === 'md' ? [iv.topMd, iv.baseMd] : [iv.topTvdss, iv.baseTvdss]) as [number, number]),
    ),
  );
  const noKept = $derived(zoneOnly && !!ov && !keptMap);

  // visible window [top, base] in display units, kept per well + axis + zone mode while the view lives.
  // On a broken axis the breaks are sized to the zoom (`gapU`, ~3 % of the visible span), so a
  // break stays a thin marker when zoomed in instead of growing with the depth scale.
  let win = $state<{ key: string; top: number; base: number; gapU: number } | null>(null);
  const winKey = $derived(
    `${logs.well}|${logs.axis}|${project.generation}|${zoneOnly ? filter.activeZones.join(',') : 'all'}`,
  );
  const map = $derived<DepthMap>(
    zoneOnly && keptMap ? (win && win.key === winKey ? keptMap.withGap(win.gapU) : keptMap) : DepthMap.identity(),
  );
  /** extent in display units (= depth on an unbroken axis) */
  const extentOf = (m: DepthMap): [number, number] | null =>
    !depthExtent ? null : m.broken ? [0, m.totalU] : depthExtent;
  const extent = $derived(extentOf(map));
  const view = $derived.by(() => {
    if (win && win.key === winKey) return win;
    if (!extent) return null;
    const pad = (extent[1] - extent[0]) * 0.01;
    return { key: winKey, top: extent[0] - pad, base: extent[1] + pad, gapU: map.gapU };
  });
  /** Set the window (display units of the current map); `anchor` keeps its depth under the same pixel when breaks resize. */
  function setView(top: number, base: number, anchor = (top + base) / 2) {
    let m = map;
    let span = base - top;
    if (m.broken && keptMap) {
      const g = Math.max(span * 0.03, 0.05);
      if (Math.abs(g - m.gapU) > m.gapU * 0.01) {
        const frac = (anchor - top) / (span || 1);
        const dA = m.toDNearest(anchor);
        m = keptMap.withGap(g);
        top = m.toUNearest(dA) - frac * span;
        base = top + span;
      }
    }
    const ext = extentOf(m);
    if (!ext) return;
    const full = ext[1] - ext[0];
    span = Math.max(0.5, Math.min(base - top, full * 1.2 + 10));
    let t = top;
    const slack = Math.max(span * 0.1, 2);
    t = Math.max(ext[0] - slack, Math.min(t, ext[1] + slack - span));
    if (span > full + 2 * slack) {
      span = full + 2 * slack;
      t = ext[0] - slack;
    }
    win = { key: winKey, top: t, base: t + span, gapU: m.gapU };
  }
  function fitAll() {
    win = null;
  }
  function fitInterval(a: number, b: number) {
    const pad = Math.max((b - a) * 0.08, 1);
    setView(a - pad, b + pad, a);
  }

  /** MD range covered by a display window (broken axis: across its kept segments; TVDSS via the overview's MD <-> TVDSS pairs). */
  function mdRangeOf(uTop: number, uBase: number): [number, number] | null {
    if (!ov) return null;
    const vis = map.visibleDepths(uTop, uBase);
    if (!vis.length) return null;
    const top = Math.min(...vis.map((v) => v[0]));
    const base = Math.max(...vis.map((v) => v[1]));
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
    // rows per metre wanted: ~2 rows per pixel row (decimation returns min+max per bucket);
    // pixels map to display units, so a broken or TVDSS axis asks per metre shown
    const want = (h * 2) / Math.max(Math.min(span, v.base - v.top), 0.5);
    const d = detail;
    if (d && d.well === well && d.range[0] <= mdr[0] && d.range[1] >= mdr[1] && d.density >= want * 0.7 && d.density <= want * 4) return;
    const q = niceStep(span / 4);
    const a = Math.floor((mdr[0] - span * 0.5) / q) * q;
    const b = Math.ceil((mdr[1] + span * 0.5) / q) * q;
    const maxSamples = Math.min(20000, Math.max(600, Math.round((want * (b - a)) / 200) * 200));
    const curves = fetchCurves;
    const id = ++detailSeq;
    const timer = setTimeout(async () => {
      detailLoading = true;
      try {
        const r = await call<WellLogs>('well_logs', { well, curves, mdRange: [a, b], maxSamples });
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
  /** rows drawn: only samples inside the selected zones when the axis is broken */
  const rowKeep = $derived.by<Uint8Array | null>(() => {
    if (!zoneOnly || !arrays) return null;
    const codes = new Set(filter.activeZones.map((z) => project.zone(z)?.code).filter((c) => c !== undefined));
    return Uint8Array.from(arrays.zone, (z) => (codes.has(z) ? 1 : 0));
  });
  const intervals = $derived<ZoneInterval[]>(ov?.zoneIntervals ?? []);
  const tops = $derived(ov?.tops ?? []);
  const wellZones = $derived.by(() => {
    const seen = new Set(intervals.map((iv) => iv.zone));
    return s.zones.map((z) => z.name).filter((z) => seen.has(z));
  });

  // ------------------------------------------------------------ global filter: what the analyses use
  /** dimming is on by default whenever a cutoff or data-quality rule removes samples */
  const showFilter = $derived(logs.showFilterPref ?? filterIsActive());
  const intervalsQ = createQuery<FilterIntervals>(() =>
    logs.well && showFilter ? { method: 'filter_intervals', params: { filter: filter.value, wells: [logs.well] } } : null,
  );
  const fiWell = $derived(intervalsQ.data?.wells.find((w) => w.name === logs.well));
  /** per shown row: 1 = the sample passes the filter (exact: from the backend's passing MD runs) */
  const pass = $derived<Uint8Array | null>(showFilter && arrays && fiWell ? mdPassMask(arrays.md, fiWell.pass) : null);
  const passShare = $derived(showFilter && fiWell && fiWell.nTotal ? fiWell.nPass / fiWell.nTotal : null);
  const cutoffCurves = $derived(new Set((filter.value.cutoffs ?? []).map((c) => c.curve)));

  // ------------------------------------------------------------ linked views: the marking
  const markInfo = $derived(logs.well && marking.active ? marking.well(logs.well) : undefined);
  /** per shown row: 1 = the sample is marked (rows are actual samples, so the runs test exactly) */
  const marked = $derived<Uint8Array | null>(
    marking.active && arrays && logs.well ? maskByRuns(arrays.md, marking.runsOf(logs.well)) : null,
  );
  /** marked rows of the overview (whole well), for the navigation bar */
  const ovMarked = $derived<Uint8Array | null>(
    marking.active && ov && logs.well && markInfo?.nRuns ? maskByRuns(ov.md, marking.runsOf(logs.well)) : null,
  );

  // ------------------------------------------------------------ layout
  let areaW = $state(0);
  let areaH = $state(0);
  /** geometry track shown automatically for wells whose path is not vertical */
  const showGeometry = $derived(logs.showGeometryPref ?? (wellType !== 'vertical' && wellType !== 'unknown'));
  const tracks = $derived(logs.tracks);
  const allTracks = $derived(showGeometry ? [logs.geomTrack, ...tracks] : tracks);
  const present = $derived(new Set([...(info?.curves ?? []), ...GEOMETRY_CURVES]));
  const maxCurves = $derived(Math.max(1, ...allTracks.map((t) => t.curves.length)));
  const headH = $derived(
    Math.max(60, ...allTracks.map((t) => t.curves.length * CURVE_ROW + (t.crossover ? 16 : 0) + 18)),
  );
  const readH = $derived(Math.max(2, maxCurves) * READ_ROW + 14);
  const bodyH = $derived(Math.max(120, areaH - headH - readH));
  const placed = $derived.by(() => {
    const avail = Math.max(0, areaW - OV_W - GAP);
    const rest = avail - DEPTH_W - ZONE_W;
    const sumW = allTracks.reduce((a, t) => a + t.weight, 0) || 1;
    let x = DEPTH_W + ZONE_W;
    const out: PlacedTrack[] = [];
    for (const t of allTracks) {
      const w = Math.floor(Math.max(MIN_TRACK_W * t.weight, (rest * t.weight) / sumW));
      out.push({ track: t, x, w });
      x += w;
    }
    return { tracks: out, width: Math.max(x, DEPTH_W + ZONE_W) };
  });

  // ------------------------------------------------------------ manual exclusions
  /** exclusions of this well, with their index in quality.exclusions (for edit / remove) */
  const wellExclusions = $derived(
    quality.exclusions.map((ex, index) => ({ ex, index })).filter((e) => e.ex.well === logs.well),
  );
  /** screen-y spans of an MD interval: direct on an MD axis, via the shown rows on a TVDSS axis */
  function spansOf(mdMin: number, mdMax: number): [number, number][] {
    if (!view) return [];
    const y = yOf({ top: view.top, base: view.base, height: bodyH });
    if (logs.axis === 'md' || !arrays) return map.pieces(mdMin, mdMax).map(([a, b]) => [y(a), y(b)] as [number, number]);
    const out: [number, number][] = [];
    let cur: [number, number] | null = null;
    for (let i = 0; i < arrays.md.length; i++) {
      const yy = y(map.toU(arrays.tvdss[i]));
      const inside = arrays.md[i] >= mdMin && arrays.md[i] <= mdMax && Number.isFinite(yy) && (!rowKeep || rowKeep[i] === 1);
      if (inside) {
        if (cur) cur = [Math.min(cur[0], yy), Math.max(cur[1], yy)];
        else cur = [yy, yy];
      } else if (cur) {
        out.push(cur);
        cur = null;
      }
    }
    if (cur) out.push(cur);
    return out;
  }
  let hoverEx = $state<number | null>(null);
  const exMarks = $derived.by<(ExclusionMark & { index: number })[]>(() =>
    wellExclusions.map(({ ex, index }) => {
      const ids = ex.curves.length
        ? new Set(placed.tracks.filter((pt) => pt.track.curves.some((tc) => ex.curves.includes(tc.curve))).map((pt) => pt.track.id))
        : null;
      const scope = ex.curves.length ? ` (${ex.curves.join(', ')})` : '';
      return {
        index,
        spans: spansOf(ex.mdMin, ex.mdMax),
        trackIds: ids,
        label: `${ex.reason || 'Excluded'}${scope}`,
        hover: hoverEx === index,
      };
    }),
  );
  function exclusionAt(x: number, y: number): number | null {
    for (const m of exMarks) {
      const inTrack = placed.tracks.some((pt) => x >= pt.x && x < pt.x + pt.w && (!m.trackIds || m.trackIds.has(pt.track.id)));
      if (!inTrack) continue;
      if (m.spans.some(([a, b]) => y >= Math.min(a, b) - 2 && y <= Math.max(a, b) + 2)) return m.index;
    }
    return null;
  }

  /** open form: a new interval from a depth selection, or an existing exclusion */
  let form = $state<{ initial: Exclusion; index: number | null } | null>(null);
  /** MD interval in the open form: drawn hatched while the form is open (UX-15) */
  let pending = $state<[number, number] | null>(null);
  let excludeMode = $state(false);
  /** "Mark interval" is armed: a drag marks that depth interval instead of panning */
  let markMode = $state(false);
  let selection = $state<[number, number] | null>(null);
  /** what the depth range being dragged is for */
  let selectionKind = $state<'exclude' | 'mark'>('exclude');
  let selectionAlt = false;
  function openNew(mdMin: number, mdMax: number) {
    if (!logs.well) return;
    form = { initial: { well: logs.well, mdMin, mdMax, reason: '', curves: [] }, index: null };
  }
  function openEdit(index: number) {
    const ex = quality.exclusions[index];
    if (ex) form = { initial: { ...ex, curves: [...ex.curves] }, index };
  }

  // one-click helper: the filter's inclination limit (or 60 deg) as explicit intervals of this well
  const steepLimit = $derived(filter.maxInclination ?? 60);
  let steepBusy = $state(false);
  let steepMsg = $state<string | null>(null);
  async function excludeSteep() {
    if (!logs.well || !extentMd) return;
    steepBusy = true;
    steepMsg = null;
    try {
      const pieces = await steepIntervals(logs.well, steepLimit, extentMd[0], extentMd[1]);
      if (!pieces.length) {
        steepMsg = `No section of ${logs.well} is steeper than ${steepLimit}°.`;
        return;
      }
      const reason = `High-angle section (> ${steepLimit}°)`;
      const added = pieces.map(([a, b]) => ({ well: logs.well!, mdMin: a, mdMax: b, reason, curves: [] }));
      const ok = await quality.setExclusions([...quality.exclusions, ...added]);
      steepMsg = ok ? `Excluded ${added.length} interval${added.length === 1 ? '' : 's'} steeper than ${steepLimit}°.` : null;
    } catch (e) {
      steepMsg = toApiError(e).message;
    } finally {
      steepBusy = false;
    }
  }
  const extentMd = $derived.by<[number, number] | null>(() => {
    if (!ov || !ov.md.length) return null;
    return [ov.md[0], ov.md[ov.md.length - 1]];
  });
  const maxInclShown = $derived.by(() => {
    const v = ov?.curves.INCL;
    if (!v) return info?.maxInclination ?? 0;
    let m = 0;
    for (const x of v) if (x > m) m = x;
    return m;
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
  /** zone run under a display position (none inside a break) */
  function zoneIntervalAt(u: number): ZoneInterval | undefined {
    const d = map.toD(u);
    if (d === null) return undefined;
    return intervals.find((iv) => {
      if (zoneOnly && !selectedZones.has(iv.zone)) return false;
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
    if (selection) {
      selection = [selection[0], Math.max(0, Math.min(bodyH, p.y))];
    } else if (drag && view) {
      const dy = p.y - drag.y;
      if (Math.abs(dy) > 3) drag.moved = true;
      const k = (drag.base - drag.top) / bodyH;
      setView(drag.top - dy * k, drag.base - dy * k);
    }
    cursor = depthAtY(p.y);
    const inZone = p.x >= DEPTH_W && p.x < DEPTH_W + ZONE_W;
    hoverZone = inZone ? (zoneIntervalAt(cursor)?.zone ?? null) : null;
    hoverEx = drag || selection ? null : exclusionAt(p.x, p.y);
  }
  function onDown(e: PointerEvent) {
    if (!view || e.button !== 0) return;
    const p = local(e);
    capture(canvas!, e.pointerId);
    // "Mark interval" mode: the range is added to the marking (Alt: taken out of it)
    if (markMode) {
      selectionKind = 'mark';
      selectionAlt = e.altKey;
      selection = [p.y, p.y];
      return;
    }
    // "Exclude interval" mode or shift-drag: select a depth range instead of panning
    if (excludeMode || e.shiftKey) {
      selectionKind = 'exclude';
      selection = [p.y, p.y];
      return;
    }
    drag = { y: p.y, x: p.x, top: view.top, base: view.base, moved: false };
  }
  function onUp() {
    if (selection) {
      const [a, b] = selection;
      selection = null;
      if (Math.abs(b - a) >= 4) {
        const d0 = depthAtY(Math.min(a, b));
        const d1 = depthAtY(Math.max(a, b));
        const mdr = mdRangeOf(d0, d1);
        if (mdr && selectionKind === 'mark' && logs.well) {
          // intervals accumulate (several stretches, several wells); the chip in the marking bar clears them
          marking.brush(
            DEPTH_KEY,
            { kind: 'intervals', intervals: [{ well: logs.well, mdMin: Math.round(mdr[0] * 10) / 10, mdMax: Math.round(mdr[1] * 10) / 10 }] },
            selectionAlt ? 'subtract' : 'add',
          );
        } else if (mdr) {
          openNew(mdr[0], mdr[1]);
          excludeMode = false;
        }
      }
      return;
    }
    if (drag && !drag.moved) {
      if (drag.x >= DEPTH_W && drag.x < DEPTH_W + ZONE_W) {
        const iv = zoneIntervalAt(depthAtY(drag.y));
        if (iv) fitRun(iv);
      } else {
        const hit = exclusionAt(drag.x, drag.y);
        if (hit !== null) openEdit(hit);
      }
    }
    drag = null;
  }
  function fitRun(iv: ZoneInterval) {
    const us = map.pieces(logs.axis === 'md' ? iv.topMd : iv.topTvdss, logs.axis === 'md' ? iv.baseMd : iv.baseTvdss).flat();
    if (us.length) fitInterval(Math.min(...us), Math.max(...us));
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
      setView(top, base, anchor);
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
    if (!depthExtent || !view) return;
    const r = ovCanvas!.getBoundingClientRect();
    const d = depthExtent[0] + ((e.clientY - r.top) / r.height) * (depthExtent[1] - depthExtent[0]);
    const u = map.toUNearest(d);
    const span = view.base - view.top;
    setView(u - span / 2, u + span / 2);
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
      intervals: zoneOnly && keptMap ? intervals.filter((iv) => selectedZones.has(iv.zone)) : intervals,
      tops,
      showPicks: logs.showPicks,
      pass,
      cutoffs: filter.value.cutoffs ?? [],
      cursor,
      hoverZone,
      exMarks: pending && form ? [...exMarks, { index: -1, spans: spansOf(pending[0], pending[1]), trackIds: null, label: form.index === null ? 'New exclusion' : 'Editing', hover: true }] : exMarks,
      selection,
      selectionKind,
      marked,
      ovMarked,
      zc: new Map(s.zones.map((z) => [z.name, zoneColor(z.name)])),
      extent: depthExtent,
      map,
      rowKeep,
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
          exclusions: input.exMarks,
          selection: input.selection,
          selectionKind: input.selectionKind,
          marked: input.marked,
          map: input.map,
          rowKeep: input.rowKeep,
        });
      }
      if (ovCanvas && input.extent && input.scale) drawOverview(input.extent, input.scale, input.theme, input.zc, input.map, input.ovMarked);
    });
    return () => cancelAnimationFrame(raf);
  });

  function drawOverview(
    ext: [number, number],
    sc: { top: number; base: number },
    t: ReturnType<typeof chartTheme>,
    zc: Map<string, string>,
    m: DepthMap,
    mk: Uint8Array | null,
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
    // what is visible: one window rectangle per kept segment the view touches
    const wins = m.visibleDepths(sc.top, sc.base).map(([d0, d1]) => [Math.max(0, y(d0)), Math.min(H, y(d1))]);
    ctx.fillStyle = withAlpha(t.page, 0.55);
    let last = 0;
    for (const [a, b] of [...wins].sort((p, q) => p[0] - q[0])) {
      if (a > last) ctx.fillRect(0, last, OV_W, a - last);
      last = Math.max(last, b);
    }
    ctx.fillRect(0, last, OV_W, H - last);
    // kept intervals of a broken axis: ink ticks on the left edge
    if (m.broken) {
      ctx.fillStyle = t.ink2;
      for (const sg of m.segs) ctx.fillRect(0, y(sg.a), 2, Math.max(1, y(sg.b) - y(sg.a)));
    }
    // linked views: where the marked samples sit along the whole well (find them when zoomed in)
    if (mk && ov) {
      const depth = logs.axis === 'md' ? ov.md : ov.tvdss;
      ctx.fillStyle = t.mark;
      let i = 0;
      while (i < mk.length) {
        if (!mk[i]) {
          i++;
          continue;
        }
        let j = i;
        while (j + 1 < mk.length && mk[j + 1]) j++;
        const a = y(depth[i]);
        const b = y(depth[j]);
        ctx.fillRect(OV_W - 4, Math.min(a, b) - 0.75, 4, Math.max(1.5, Math.abs(b - a) + 1.5));
        i = j + 1;
      }
    }
    ctx.strokeStyle = t.ink;
    ctx.lineWidth = 1.5;
    for (const [a, b] of wins) ctx.strokeRect(1, crisp(a), OV_W - 2, Math.max(2, b - a - 1));
  }

  // ------------------------------------------------------------ read-out
  const readout = $derived.by(() => {
    if (cursor === null || !arrays || !view) return null;
    const cd = map.toD(cursor);
    if (cd === null) return null; // inside a break
    const depth = logs.axis === 'md' ? arrays.md : arrays.tvdss;
    const i = nearestKept(depth, cd);
    const tol = (2 * (view.base - view.top)) / bodyH + 0.3;
    const ok = i >= 0 && Math.abs(depth[i] - cd) <= Math.max(tol, 0.6);
    const iv = zoneIntervalAt(cursor);
    return {
      row: ok ? i : -1,
      md: ok ? arrays.md[i] : logs.axis === 'md' ? cd : NaN,
      tvdss: ok ? arrays.tvdss[i] : logs.axis === 'tvdss' ? cd : NaN,
      zone: iv?.zone ?? null,
      pass: ok && pass ? pass[i] === 1 : null,
      marked: ok && marked ? marked[i] === 1 : null,
      excluded: ok ? (wellExclusions.find((e) => arrays.md[i] >= e.ex.mdMin && arrays.md[i] <= e.ex.mdMax)?.ex ?? null) : null,
    };
  });
  /** nearest shown row (rows outside the selected zones are not candidates on a broken axis) */
  function nearestKept(depth: Float32Array, d: number): number {
    if (!rowKeep) return nearestRow(depth, d, logs.axis === 'md');
    let best = -1;
    let bd = Infinity;
    for (let i = 0; i < depth.length; i++) {
      if (!rowKeep[i]) continue;
      const e = Math.abs(depth[i] - d);
      if (e < bd) {
        bd = e;
        best = i;
      }
    }
    return best;
  }
  function valueAt(curve: string): number {
    const r = readout;
    if (!r || r.row < 0 || !arrays) return NaN;
    return arrays.curves[curve]?.[r.row] ?? NaN;
  }

  const discreteLegends = $derived(
    allTracks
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
      const keepCodes = zoneOnly ? new Set(filter.activeZones.map((z) => project.zone(z)?.code)) : null;
      const idx = Array.from(r.md, (_, i) => i).filter((i) => !keepCodes || keepCodes.has(r.zone[i]));
      const rows = idx.map((i) => [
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
  /** depth range on screen (true depths, also on a broken axis) */
  const visibleRange = $derived.by<[number, number] | null>(() => {
    if (!view) return null;
    const vis = map.visibleDepths(view.top, view.base);
    return vis.length ? [Math.min(...vis.map((v) => v[0])), Math.max(...vis.map((v) => v[1]))] : null;
  });
  const highAngle = $derived(logs.axis === 'tvdss' && (info?.maxInclination ?? 0) > 60);

  // plots lying over the view in a narrow window start below this toolbar (UX-06)
  let toolbarH = $state(0);
  $effect(() => {
    dock.overlayTop = toolbarH;
    return () => (dock.overlayTop = 0);
  });
</script>

<div class="single">
  <div class="toolbar" bind:clientHeight={toolbarH}>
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
    <Toggle
      label="Selected zones only"
      checked={zoneOnly}
      onchange={(c) => (logs.zoneOnlyPref = c)}
    />
    <Toggle label="Picks" bind:checked={logs.showPicks} />
    <Toggle
      label="Show filter"
      checked={showFilter}
      onchange={(c) => (logs.showFilterPref = c)}
    />
    <Toggle label="Geometry" checked={showGeometry} onchange={(c) => (logs.showGeometryPref = c)} />
    <Button
      size="sm"
      icon="minus"
      variant={excludeMode ? 'primary' : 'default'}
      aria-pressed={excludeMode}
      title="Drag over a depth range to exclude it from the analyses (or shift-drag at any time)"
      onclick={() => { excludeMode = !excludeMode; if (excludeMode) markMode = false; }}
      disabled={!quality.available || !ov}
    >{excludeMode ? 'Drag a depth range…' : 'Exclude interval'}</Button>
  </div>

  <div class="chiprow">
    {#if wellZones.length}<ZoneChips zones={wellZones} compact label="Zones in this well" />{/if}
    {#if zoneOnly && keptMap && keptMap.segs.length > 1}
      <span class="muted segs">{keptMap.segs.length} intervals shown, {fmt.int(keptMap.gaps().reduce((a, g) => a + g.skipped, 0))} m between them not shown</span>
    {/if}
    <span class="grow"></span>
    <Button
      size="sm"
      icon="plus"
      variant={markMode ? 'primary' : 'default'}
      aria-pressed={markMode}
      title="Drag over a depth range to mark it: the marked samples are highlighted in the map, the 3D view and the plots (Alt-drag takes a range out again). Nothing is removed from the analyses."
      onclick={() => { markMode = !markMode; if (markMode) excludeMode = false; }}
      disabled={!ov || !hasLogs}
    >{markMode ? 'Drag to mark…' : 'Mark interval'}</Button>
    <Select label="Add track" hideLabel bind:value={addPick} options={addOptions} onchange={(v) => v && addTrack(v)} width="150px" />
    <IconButton icon="layers" label="Reset track layout" onclick={() => logs.resetLayout()} />
    <IconButton icon="download" label="Export visible interval as CSV (full resolution)" onclick={exportCsv} disabled={!hasLogs || exporting} />
  </div>

  <div class="body">
    {#if !logs.listOpen}
    <aside class="side slim" aria-label="Wells">
      <IconButton icon="chevronRight" label="Show the well list" onclick={() => (logs.listOpen = true)} data-logs-list />
      <IconButton icon="chevronRight" class="up" label="Previous well" onclick={() => step(-1)} />
      <IconButton icon="chevronRight" class="down" label="Next well" onclick={() => step(1)} />
    </aside>
    {:else}
    <aside class="side">
      <div class="nav">
        <IconButton icon="chevronRight" class="flip" label="Previous well" onclick={() => step(-1)} />
        <div class="cur" title={logs.well ?? ''}>
          <span class="lbl">Well {wellIdx + 1} of {wells.length}</span>
          <strong>{logs.well ?? '–'}</strong>
          {#if typeLabel(wellType)}<span class="wtype" class:steep={wellType === 'highAngle' || wellType === 'horizontal'}>{typeLabel(wellType)}</span>{/if}
        </div>
        <IconButton icon="chevronRight" label="Next well" onclick={() => step(1)} />
      </div>
      <button type="button" class="hide" onclick={() => (logs.listOpen = false)} title="Hide the well list (the tracks get the width)" data-logs-list>
        Hide list
      </button>
      <WellPicker {wells} selected={logs.well} {inFilter} onselect={choose} typeOf={(n) => quality.wellType(n)}
        markedOf={(n) => (marking.active ? marking.well(n)?.nMarked : undefined)} />
    </aside>
    {/if}

    <section class="plotcol">
      <div class="status muted">
        {#if info}
          <span>{info.name}</span>
          <span>·</span>
          {#if hasLogs}
            <span title="depth rows of the well's sampling inside the view, with or without a log value; the well has {fmt.int(info.nSamples)} samples with a log value (the count in the well list and the Overview)">{fmt.int(shown?.nTotal ?? info.nSamples)} depth rows in view</span>
            {#if shown?.decimated}<span class="warn" title="Each depth bucket keeps its min and max, so spikes and thin beds survive. Zoom in for every sample.">· decimated for display</span>{/if}
          {:else}
            <span>picks only – no log curves</span>
          {/if}
          {#if visibleRange}<span>· {fmt.range(visibleRange[0], visibleRange[1], 'm')} {logs.axis === 'md' ? 'MD' : 'TVDSS'}{map.broken ? ' (selected zones only)' : ''}</span>{/if}
          {#if passShare !== null && fiWell}<span title="Samples of this well used by the analyses under the global filter (zones, cutoffs, data-quality rules, exclusions); the rest is dimmed">· {fmt.pct(passShare)} of the well's samples pass the filter ({fmt.int(fiWell.nPass)} of {fmt.int(fiWell.nTotal)})</span>{/if}
          {#if marking.active && markInfo}<span class="mkd" title="Samples of this well in the current marking (bands in the tracks, ticks on the depth bar)">· <i></i>{markInfo.nMarked ? `${fmt.int(markInfo.nMarked)} marked samples · ${fmt.metres(markInfo.mdMarked)}` : 'nothing marked in this well'}</span>{/if}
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
              onpointerdown={(e) => { ovDrag = true; capture(e.currentTarget as HTMLElement, e.pointerId); ovPoint(e); }}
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
                <div class="fixed zonehead" style:width="{ZONE_W}px" title="Click a zone band to zoom to it">
                  <span class="ax">Zone</span>
                </div>
                {#each placed.tracks as pt, i (pt.track.id)}
                  {@const isGeom = showGeometry && i === 0}
                  {@const k = showGeometry ? i - 1 : i}
                  <TrackHeader
                    track={pt.track}
                    width={pt.w}
                    {present}
                    curves={s.curves}
                    {cutoffCurves}
                    first={isGeom || k === 0}
                    last={isGeom || k === tracks.length - 1}
                    onchange={(t) => (isGeom ? (logs.geomTrack = t) : updateTrack(k, t))}
                    onremove={() => (isGeom ? (logs.showGeometryPref = false) : removeTrack(k))}
                    onmove={(d) => !isGeom && moveTrack(k, d)}
                  />
                {/each}
              </div>
              <div class="canvaswrap" class:stale={detailLoading && !shown?.isDetail}>
                <canvas
                  bind:this={canvas}
                  class:dragging={!!drag}
                  class:selecting={excludeMode || markMode || !!selection}
                  class:onex={hoverEx !== null && !excludeMode}
                  tabindex="0"
                  aria-label="Log tracks of {logs.well}: wheel to zoom, drag to pan, shift-drag to exclude an interval, click an excluded band to edit it, arrow keys / PageUp / PageDown / + / - from the keyboard"
                  use:wheel
                  onpointermove={onMove}
                  onpointerdown={onDown}
                  onpointerup={onUp}
                  onpointerleave={() => { if (!drag && !selection) { cursor = null; hoverZone = null; hoverEx = null; } }}
                  onkeydown={onKey}
                ></canvas>
                {#if noKept}
                  <div class="nozone" style:left="{DEPTH_W + 16}px">
                    <Icon name="info" size={16} />
                    <div>
                      <p><strong>{logs.well}</strong> does not penetrate {filter.activeZones.length === 1 ? filter.activeZones[0] : 'any of the selected zones'}.</p>
                      <Button size="sm" onclick={() => (logs.zoneOnlyPref = false)}>Show whole well</Button>
                    </div>
                  </div>
                {:else if ov && !hasLogs}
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
                  {/if}
                </div>
                <div class="cell" style:width="{ZONE_W}px">
                  {#if readout}
                    <span class="rv zone"><span class="chip" style:background={readout.zone ? zoneColor(readout.zone) : 'transparent'}></span><b>{readout.zone ?? 'no zone'}</b></span>
                    {#if readout.excluded}<span class="rv" title={readout.excluded.reason}><i>excluded{readout.excluded.curves.length ? ` (${readout.excluded.curves.join(', ')})` : ''}</i></span>
                    {:else if readout.marked}<span class="rv"><i>marked</i></span>
                    {:else if readout.pass !== null}<span class="rv"><i>{readout.pass ? 'passes filter' : 'fails filter'}</i></span>{/if}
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
        {#if form && logs.well}
          <div class="formwrap">
            <ExclusionForm
              well={logs.well}
              initial={form.initial}
              index={form.index}
              curves={info?.curves ?? []}
              onclose={() => ((form = null), (pending = null))}
              onpreview={(a, b) => (pending = a != null && b != null && b > a ? [a, b] : null)}
            />
          </div>
        {/if}
      </div>
      {#if quality.available && ov && wellExclusions.length}
        <!-- only when the well has exclusions: how to make one is in the "Exclude interval" button's tooltip -->
        <div class="exstrip">
          <span class="ltitle">Excluded</span>
          {#each wellExclusions as { ex, index } (index)}
            <span class="expill" class:hl={hoverEx === index}>
              <button type="button" class="exedit" title="Edit this exclusion" onclick={() => openEdit(index)} onmouseenter={() => (hoverEx = index)} onmouseleave={() => (hoverEx = null)}>
                <b class="num">{fmt.num(ex.mdMin)}–{fmt.num(ex.mdMax)} m</b>
                <span>{ex.reason || 'no reason'}{ex.curves.length ? ` · ${ex.curves.join(', ')}` : ''}</span>
              </button>
              <IconButton icon="x" size="sm" label="Remove this exclusion" onclick={() => quality.removeExclusion(index)} disabled={quality.saving} />
            </span>
          {/each}
          {#if maxInclShown > steepLimit}
            <Button size="sm" variant="ghost" icon="plus" onclick={excludeSteep} disabled={steepBusy || quality.saving}
              title="Turn the inclination limit into explicit exclusions of this well (saved with the project)">
              Exclude section steeper than {steepLimit}°
            </Button>
          {/if}
          {#if steepMsg}<span class="muted">{steepMsg}</span>{/if}
          {#if !filter.applyExclusions && wellExclusions.length}<span class="muted">· not applied (Data quality setting)</span>{/if}
        </div>
      {/if}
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
  .side.slim {
    width: 40px;
    align-items: center;
    gap: 4px;
  }
  .side.slim :global(.ibtn.up) {
    transform: rotate(-90deg);
  }
  .side.slim :global(.ibtn.down) {
    transform: rotate(90deg);
  }
  .hide {
    align-self: flex-end;
    margin: -4px 8px 4px 0;
    padding: 0 4px;
    border: 0;
    background: transparent;
    color: var(--ink-3);
    font: inherit;
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .hide:hover {
    color: var(--ink);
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
  .status .mkd {
    color: var(--ink);
  }
  .status .mkd i {
    display: inline-block;
    width: 3px;
    height: 11px;
    margin: 0 5px -1px 3px;
    border-radius: 1px;
    background: var(--mark);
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
  .canvaswrap canvas.selecting {
    cursor: row-resize;
  }
  .canvaswrap canvas.onex {
    cursor: pointer;
  }
  .formwrap {
    position: absolute;
    top: 8px;
    right: 8px;
    z-index: 20;
  }
  .wtype {
    margin-top: 2px;
    padding: 0 6px;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 16px;
  }
  .wtype.steep {
    border-color: var(--ink-2);
    color: var(--ink);
  }
  .exstrip {
    display: flex;
    align-items: center;
    gap: 6px 10px;
    flex-wrap: wrap;
    padding-left: 34px;
    font-size: var(--fs-sm);
  }
  .expill {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding-left: 2px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface);
  }
  .expill.hl {
    border-color: var(--ink-2);
  }
  .exedit {
    display: inline-flex;
    gap: 6px;
    padding: 2px 6px;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    font-size: var(--fs-sm);
  }
  .exedit b {
    color: var(--ink);
    font-weight: 600;
  }
  .canvaswrap canvas:focus-visible {
    box-shadow: inset 0 0 0 2px var(--accent);
    border-radius: 0;
  }
  .chiprow {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    padding: 6px 16px;
    border-bottom: 1px solid var(--border);
  }
  .segs {
    font-size: var(--fs-sm);
  }
  .nozone {
    position: absolute;
    top: 24px;
    max-width: 380px;
    display: flex;
    gap: 8px;
    padding: 12px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .nozone p {
    margin-bottom: 8px;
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
