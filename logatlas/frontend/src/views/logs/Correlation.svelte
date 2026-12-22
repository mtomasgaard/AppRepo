<!--
  Correlation panel: several wells side by side in TVDSS or flattened on a datum (zone top or
  pick), each with a zone track and 1-3 curves on shared scales, zone tops joined between
  neighbouring wells by filled correlation bands. Shared vertical zoom/pan, a cursor with a
  per-well read-out, and the zone tops as a table.
-->
<script lang="ts">
  import { dock } from '$lib/link/dock.svelte';
  import type { Snippet } from 'svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { WellLogs } from '$lib/api/types';
  import type { FilterIntervals } from '$lib/api/types.quality';
  import { createQuery } from '$lib/api/query.svelte';
  import { quality } from '$lib/state/quality.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import { filterIsActive, mdPassMask } from './quality';
  import { setupCanvas, crisp } from '$lib/charts/canvas';
  import { chartTheme, curveColor, labelInk, withAlpha, zoneColor, type ChartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { resize } from '$lib/charts/resize';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Button from '$lib/ui/Button.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ViewMenu from './ViewMenu.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { hangWells, orderWells, zoneExtents, type Hang } from './correlation';
  import { capture, depthStep, drawCurveTrack, ellipsize, haloText, logValue, markRows, nearestRow, veilRows, yOf } from './draw';
  import { marking } from '$lib/state/marking.svelte';
  import { maskByRuns } from '$lib/link/runs';
  import { logs, type WellOrder } from './store.svelte';
  import { defaultCurve, gridFractions, valueToFrac, type TrackCurve } from './tracks';

  let { modeSwitch }: { modeSwitch: Snippet } = $props();

  const MAX_DEFAULT = 8;
  const MAX_CURVES = 3;
  const AXIS_W = 58;
  const ZONE_W = 22;
  const BAND_GAP = 44;
  const MIN_PANEL = 104;
  const HEAD_H = 54;
  const READ_ROW = 15;
  const MAX_SAMPLES = 3000;

  const s = $derived(project.summary!);
  const corr = $derived(logs.corr);

  // ------------------------------------------------------------ wells / curves / order
  const defaultWells = $derived(
    filter.activeWells.filter((w) => (project.well(w)?.nSamples ?? 0) > 0).slice(0, MAX_DEFAULT),
  );
  const chosen = $derived((corr.wells ?? defaultWells).filter((w) => project.well(w)));
  const nLoggedInFilter = $derived(filter.activeWells.filter((w) => (project.well(w)?.nSamples ?? 0) > 0).length);
  const ordered = $derived(orderWells(chosen, corr.order, (n) => project.well(n), ui.highlightedWell));
  const curves = $derived(corr.curves.filter((c) => project.curve(c)?.kind === 'continuous').slice(0, MAX_CURVES));

  /** shared scale per curve: the single-well layout's scale when the curve is there, else the default */
  const scales = $derived.by(() => {
    const m = new Map<string, TrackCurve>();
    for (const c of curves) {
      const fromLayout = logs.tracks.flatMap((t) => t.curves).find((tc) => tc.curve === c);
      const ci = project.curve(c)!;
      m.set(c, fromLayout ?? defaultCurve(ci));
    }
    return m;
  });

  const wellItems = $derived(
    s.wells.map((w) => ({
      value: w.name,
      label: w.name,
      hint: w.nSamples > 0 ? (filter.activeWells.includes(w.name) ? undefined : 'not in filter') : 'no logs',
    })),
  );
  const curveItems = $derived(
    s.curves.filter((c) => c.kind === 'continuous').map((c) => ({ value: c.name, label: c.name, hint: c.unit || undefined, color: curveColor(c) })),
  );
  function setCurves(v: string[]) {
    // keep the most recent choices when more than 3 are ticked
    logs.setCorr({ curves: v.slice(-MAX_CURVES) });
  }

  // ------------------------------------------------------------ data
  let data = $state.raw<Map<string, WellLogs>>(new Map());
  let loading = $state(false);
  let error = $state.raw<ApiCallError | null>(null);
  let seq = 0;
  $effect(() => {
    const wells = [...chosen];
    const cs = [...curves];
    const id = ++seq;
    loading = true;
    const timer = setTimeout(async () => {
      try {
        const res = await Promise.all(
          wells.map((w) => call<WellLogs>('well_logs', { well: w, curves: cs, maxSamples: MAX_SAMPLES })),
        );
        if (id !== seq) return;
        data = new Map(res.map((r) => [r.well, r]));
        error = null;
      } catch (e) {
        if (id === seq) error = toApiError(e, 'well_logs');
      } finally {
        if (id === seq) loading = false;
      }
    }, 120);
    return () => clearTimeout(timer);
  });
  // ---- "Selected zones only": panels show just the selected zones; wells without them are skipped
  const zoneOnly = $derived(
    logs.zoneOnlyPref ?? (filter.zones !== null && filter.activeZones.length < s.zones.length),
  );
  const selectedZones = $derived(new Set(filter.activeZones));
  const keepZone = (z: string) => !zoneOnly || selectedZones.has(z);
  const hasSelected = (w: string) => !!data.get(w)?.zoneIntervals.some((iv) => selectedZones.has(iv.zone));
  const shownWells = $derived(ordered.filter((w) => data.has(w) && (!zoneOnly || hasSelected(w))));
  const skippedWells = $derived(zoneOnly ? ordered.filter((w) => data.has(w) && !hasSelected(w)) : []);
  /**
   * Datum in use: the chosen one, except that a zone-top datum outside the selected zones
   * (hidden in zone-only mode) falls back to the top of the first selected zone.
   */
  const datum = $derived(
    zoneOnly && corr.datum.startsWith('zone:') && !selectedZones.has(corr.datum.slice(5)) && filter.activeZones.length
      ? `zone:${filter.activeZones[0]}`
      : corr.datum,
  );
  /** zone runs drawn for a well */
  const ivsOf = (d: WellLogs) => d.zoneIntervals.filter((iv) => keepZone(iv.zone));

  // ------------------------------------------------------------ what the analyses use
  const showFilter = $derived(logs.showFilterPref ?? filterIsActive());
  const intervalsQ = createQuery<FilterIntervals>(() =>
    showFilter && shownWells.length
      ? { method: 'filter_intervals', params: { filter: filter.value, wells: [...shownWells] } }
      : null,
  );
  /** per well, per shown row: 1 = used by the analyses */
  const passMasks = $derived.by(() => {
    const m = new Map<string, Uint8Array>();
    if (!showFilter || !intervalsQ.data) return m;
    for (const w of intervalsQ.data.wells) {
      const d = data.get(w.name);
      if (d) m.set(w.name, mdPassMask(d.md, w.pass));
    }
    return m;
  });
  /** linked views - per well, per shown row: 1 = the sample is marked */
  const markMasks = $derived.by(() => {
    const m = new Map<string, Uint8Array>();
    if (!marking.active) return m;
    for (const well of shownWells) {
      const d = data.get(well);
      const runs = marking.runsOf(well);
      if (d && runs) m.set(well, maskByRuns(d.md, runs));
    }
    return m;
  });
  /** laterals: a TVDSS / flattened panel folds the log and is easily misread */
  const isSteep = (w: string) => {
    const t = quality.wellType(w);
    return t === 'horizontal' || t === 'highAngle';
  };

  // ------------------------------------------------------------ datum
  const datumOptions = $derived.by(() => {
    const zones = new Set<string>();
    const picks = new Set<string>();
    for (const d of data.values()) {
      for (const iv of d.zoneIntervals) zones.add(iv.zone);
      for (const t of d.tops) picks.add(t.name);
    }
    const zs = s.zones.map((z) => z.name).filter((z) => zones.has(z) || `zone:${z}` === datum);
    return [
      { value: 'tvdss', label: 'TVDSS (no flattening)' },
      ...zs.map((z) => ({ value: `zone:${z}`, label: `Flatten on top ${z}` })),
      ...[...picks].map((p) => ({ value: `pick:${p}`, label: `Flatten on pick ${p}` })),
    ];
  });
  const hangs = $derived<Map<string, Hang>>(hangWells(datum, data));
  const flattened = $derived(datum !== 'tvdss');
  /** depth on the display axis, per well */
  const rel = $derived.by(() => {
    const m = new Map<string, Float32Array>();
    const codes = new Set(filter.activeZones.map((z) => project.zone(z)?.code));
    for (const [w, d] of data) {
      const h = hangs.get(w)?.datum ?? 0;
      // rows outside the selected zones are not drawn (NaN breaks the curve) in zone-only mode
      m.set(w, d.tvdss.map((z, i) => (zoneOnly && !codes.has(d.zone[i]) ? NaN : z - h)));
    }
    return m;
  });

  /** vertical extent: all data, and the default window = zones in the global filter */
  const extents = $derived.by(() => {
    let lo = Infinity;
    let hi = -Infinity;
    let zlo = Infinity;
    let zhi = -Infinity;
    const zs = new Set(filter.activeZones);
    for (const w of shownWells) {
      const d = data.get(w)!;
      const h = hangs.get(w)?.datum ?? 0;
      for (const z of rel.get(w)!) {
        if (z < lo) lo = z;
        if (z > hi) hi = z;
      }
      for (const [z, [a, b]] of zoneExtents(ivsOf(d))) {
        if (!zs.has(z)) continue;
        zlo = Math.min(zlo, a - h);
        zhi = Math.max(zhi, b - h);
      }
    }
    if (!(hi > lo)) return null;
    const all: [number, number] = [lo, hi];
    const focus: [number, number] = zhi > zlo ? [zlo, zhi] : all;
    return { all, focus };
  });
  let win = $state<{ key: string; top: number; base: number } | null>(null);
  const winKey = $derived(
    `${datum}|${shownWells.join(',')}|${project.generation}|${zoneOnly ? filter.activeZones.join(',') : 'all'}`,
  );
  const view = $derived.by(() => {
    if (win && win.key === winKey) return win;
    if (!extents) return null;
    const [a, b] = extents.focus;
    const pad = Math.max((b - a) * 0.08, 2);
    return { key: winKey, top: a - pad, base: b + pad };
  });
  function setView(top: number, base: number) {
    if (!extents) return;
    const [lo, hi] = extents.all;
    const span = Math.max(1, Math.min(base - top, (hi - lo) * 1.3 + 20));
    const slack = span * 0.25;
    const t = Math.max(lo - slack, Math.min(top, hi + slack - span));
    win = { key: winKey, top: t, base: t + span };
  }
  function fitAll() {
    if (!extents) return;
    const [a, b] = extents.all;
    setView(a - (b - a) * 0.02, b + (b - a) * 0.02);
  }

  // ------------------------------------------------------------ layout
  let areaW = $state(0);
  let areaH = $state(0);
  const readH = $derived((curves.length + 1) * READ_ROW + 12);
  const bodyH = $derived(Math.max(160, areaH - HEAD_H - readH));
  const panels = $derived.by(() => {
    const n = shownWells.length;
    const avail = Math.max(0, areaW - AXIS_W);
    // correlation gaps shrink a little when many wells share the width; below MIN_PANEL it scrolls
    const gap = n > 6 ? BAND_GAP - 12 : BAND_GAP;
    const pw = n ? Math.max(MIN_PANEL, Math.floor((avail - gap * (n - 1)) / n)) : 0;
    const trackW = curves.length ? Math.floor((pw - ZONE_W) / curves.length) : 0;
    const out = shownWells.map((w, i) => ({ well: w, x: AXIS_W + i * (pw + gap), w: ZONE_W + trackW * curves.length }));
    const width = out.length ? out[out.length - 1].x + out[out.length - 1].w + 2 : areaW;
    return { list: out, trackW, width: Math.max(width, 0) };
  });

  // ------------------------------------------------------------ interaction
  let canvas = $state<HTMLCanvasElement>();
  let cursor = $state<number | null>(null);
  let drag = $state.raw<{ y: number; top: number; base: number } | null>(null);
  const depthAtY = (y: number) => (view ? view.top + (y / bodyH) * (view.base - view.top) : 0);
  function local(e: PointerEvent | WheelEvent) {
    const r = canvas!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function onMove(e: PointerEvent) {
    const p = local(e);
    if (drag) {
      const k = (drag.base - drag.top) / bodyH;
      const dy = p.y - drag.y;
      setView(drag.top - dy * k, drag.base - dy * k);
    }
    cursor = depthAtY(p.y);
  }
  const wheel = (node: HTMLElement) => {
    const fn = (e: WheelEvent) => {
      if (!view) return;
      e.preventDefault();
      const a = depthAtY(local(e).y);
      const f = Math.exp(e.deltaY * 0.0015);
      setView(a - (a - view.top) * f, a + (view.base - a) * f);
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
      '+': [span * 0.2, -span * 0.2],
      '=': [span * 0.2, -span * 0.2],
      '-': [-span * 0.25, span * 0.25],
    };
    const d = m[e.key];
    if (!d) return;
    e.preventDefault();
    setView(view.top + d[0], view.base + d[1]);
  }

  // ------------------------------------------------------------ drawing
  let raf = 0;
  $effect(() => {
    const t = chartTheme();
    const input = {
      t,
      v: view,
      panels: panels,
      wells: shownWells,
      zc: new Map(s.zones.map((z) => [z.name, zoneColor(z.name)])),
      sc: scales,
      curves: [...curves],
      cursor,
      hl: ui.highlightedWell,
      cutoffs: filter.value.cutoffs ?? [],
      h: bodyH,
      datum: flattened,
      masks: passMasks,
      marks: markMasks,
    };
    for (const c of curves) curveColor(c);
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      if (!canvas || !input.v) return;
      const ctx = setupCanvas(canvas, input.panels.width, input.h);
      paint(ctx, input.t, input.v, input.h, input.zc, input.sc, input.curves, input.cursor, input.cutoffs, input.datum, input.masks, input.marks);
    });
    return () => cancelAnimationFrame(raf);
  });

  function paint(
    ctx: CanvasRenderingContext2D,
    t: ChartTheme,
    v: { top: number; base: number },
    H: number,
    zc: Map<string, string>,
    sc: Map<string, TrackCurve>,
    cs: string[],
    cur: number | null,
    cutoffs: { curve: string; min?: number | null; max?: number | null }[],
    isFlat: boolean,
    masks: Map<string, Uint8Array>,
    marks: Map<string, Uint8Array>,
  ) {
    const scale = { top: v.top, base: v.base, height: H };
    const y = yOf(scale);
    const st = depthStep(scale);
    const list = panels.list;
    const zcol = (z: string) => zc.get(z) ?? t.other;

    // correlation bands between neighbours (drawn first, under the panels' edges)
    for (let i = 0; i + 1 < list.length; i++) {
      const A = list[i];
      const B = list[i + 1];
      const ea = zoneExtents(ivsOf(data.get(A.well)!));
      const eb = zoneExtents(ivsOf(data.get(B.well)!));
      const ha = hangs.get(A.well)?.datum ?? 0;
      const hb = hangs.get(B.well)?.datum ?? 0;
      const xa = A.x + A.w;
      const xb = B.x;
      for (const [z, [ta, ba]] of ea) {
        const e = eb.get(z);
        if (!e) continue;
        const [tb, bb] = e;
        const col = zcol(z);
        ctx.beginPath();
        ctx.moveTo(xa, y(ta - ha));
        ctx.lineTo(xb, y(tb - hb));
        ctx.lineTo(xb, y(bb - hb));
        ctx.lineTo(xa, y(ba - ha));
        ctx.closePath();
        ctx.fillStyle = withAlpha(col, 0.22);
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(xa, y(ta - ha));
        ctx.lineTo(xb, y(tb - hb));
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }

    // depth axis
    ctx.font = `11px ${t.fontFamily}`;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    const lo = Math.min(v.top, v.base);
    const hi = Math.max(v.top, v.base);
    for (let d = Math.ceil(lo / st.major) * st.major; d <= hi; d += st.major) {
      const yy = y(d);
      if (yy < 7 || yy > H - 7) continue;
      ctx.fillStyle = t.ink2;
      ctx.fillText(fmt.num(d === 0 ? 0 : d), AXIS_W - 10, yy);
      ctx.strokeStyle = t.axis;
      ctx.beginPath();
      ctx.moveTo(AXIS_W - 6, crisp(yy));
      ctx.lineTo(AXIS_W - 2, crisp(yy));
      ctx.stroke();
    }

    for (const P of list) {
      const d = data.get(P.well)!;
      const h = hangs.get(P.well)?.datum ?? 0;
      const ys = rel.get(P.well)!.map((z) => y(z));
      // panel background + grid
      ctx.fillStyle = t.surface;
      ctx.fillRect(P.x, 0, P.w, H);
      ctx.strokeStyle = t.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let dd = Math.ceil(lo / st.major) * st.major; dd <= hi; dd += st.major) {
        ctx.moveTo(P.x + ZONE_W, crisp(y(dd)));
        ctx.lineTo(P.x + P.w, crisp(y(dd)));
      }
      cs.forEach((c, k) => {
        const tx = P.x + ZONE_W + k * panels.trackW;
        for (const f of gridFractions(sc.get(c)).major) {
          ctx.moveTo(crisp(tx + f * panels.trackW), 0);
          ctx.lineTo(crisp(tx + f * panels.trackW), H);
        }
      });
      ctx.stroke();

      // zone track with rotated labels where they fit
      ctx.save();
      ctx.beginPath();
      ctx.rect(P.x, 0, ZONE_W, H);
      ctx.clip();
      for (const iv of ivsOf(d)) {
        const a = y(Math.min(iv.topTvdss, iv.baseTvdss) - h);
        const b = y(Math.max(iv.topTvdss, iv.baseTvdss) - h);
        const col = zcol(iv.zone);
        ctx.fillStyle = col;
        ctx.fillRect(P.x, a, ZONE_W, Math.max(1, b - a));
        const va = Math.max(a, 0);
        const vb = Math.min(b, H);
        if (vb - va > 40) {
          ctx.save();
          ctx.translate(P.x + ZONE_W / 2, (va + vb) / 2);
          ctx.rotate(-Math.PI / 2);
          ctx.font = `500 10px ${t.fontFamily}`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          haloText(ctx, ellipsize(ctx, iv.zone, vb - va - 8), 0, 0, col);
          ctx.restore();
        }
      }
      ctx.restore();

      // curves
      cs.forEach((c, k) => {
        const tc = sc.get(c)!;
        const tx = P.x + ZONE_W + k * panels.trackW;
        ctx.save();
        ctx.beginPath();
        ctx.rect(tx, 0, panels.trackW, H);
        ctx.clip();
        drawCurveTrack(
          ctx,
          { track: { id: c, kind: 'curves', curves: [tc], crossover: false, weight: 1 }, x: tx, w: panels.trackW },
          d,
          ys,
          H,
          t,
          (n) => project.curve(n),
        );
        // cutoffs of the global filter
        ctx.setLineDash([5, 3]);
        ctx.strokeStyle = t.ink2;
        ctx.lineWidth = 1;
        const f = valueToFrac(tc);
        for (const cut of cutoffs) {
          if (cut.curve !== c) continue;
          for (const val of [cut.min, cut.max]) {
            if (val == null) continue;
            const fr = f(val);
            if (!(fr >= 0 && fr <= 1)) continue;
            ctx.beginPath();
            ctx.moveTo(crisp(tx + fr * panels.trackW), 0);
            ctx.lineTo(crisp(tx + fr * panels.trackW), H);
            ctx.stroke();
          }
        }
        ctx.setLineDash([]);
        ctx.restore();
      });

      // sections the analyses do not use (global filter, data-quality rules, exclusions)
      const mask = masks.get(P.well);
      if (mask && cs.length) {
        ctx.fillStyle = withAlpha(t.surface, 0.72);
        veilRows(ctx, ys, mask, P.x + ZONE_W, P.x + P.w);
      }
      // linked views: the marked samples of this well, as bands with a flag strip
      const mk = marks.get(P.well);
      if (mk && cs.length) markRows(ctx, ys, mk, P.x + ZONE_W, P.x + P.w, t);

      // borders: track separators and panel frame (highlighted well in ink, 2px)
      ctx.strokeStyle = t.axis;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let k = 0; k <= cs.length; k++) {
        const xx = crisp(P.x + ZONE_W + k * panels.trackW) - 1;
        ctx.moveTo(xx, 0);
        ctx.lineTo(xx, H);
      }
      ctx.stroke();
      const isHl = ui.highlightedWell === P.well;
      ctx.strokeStyle = isHl ? t.highlight : t.axis;
      ctx.lineWidth = isHl ? 2 : 1;
      ctx.strokeRect(crisp(P.x) - 1, 0.5, P.w + 1, H - 1);
      if (hangs.get(P.well)?.inferred) {
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = t.status.warning;
        ctx.beginPath();
        ctx.moveTo(P.x, crisp(y(0)));
        ctx.lineTo(P.x + P.w, crisp(y(0)));
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    // datum line
    if (isFlat) {
      const yy = crisp(y(0));
      ctx.strokeStyle = t.ink;
      ctx.lineWidth = 1;
      ctx.setLineDash([8, 4]);
      ctx.beginPath();
      ctx.moveTo(AXIS_W - 2, yy);
      ctx.lineTo(panels.width, yy);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // cursor
    if (cur !== null) {
      const yy = crisp(y(cur));
      ctx.strokeStyle = t.ink;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(AXIS_W - 2, yy);
      ctx.lineTo(panels.width, yy);
      ctx.stroke();
    }
  }

  // ------------------------------------------------------------ read-out
  function readAt(well: string) {
    if (cursor === null || !view) return null;
    const d = data.get(well);
    const r = rel.get(well);
    if (!d || !r) return null;
    const i = nearestRow(r, cursor, false);
    const tol = Math.max((3 * (view.base - view.top)) / bodyH, 0.5);
    const ok = i >= 0 && Math.abs(r[i] - cursor) <= tol;
    const zcode = ok ? d.zone[i] : -1;
    return {
      ok,
      md: ok ? d.md[i] : NaN,
      tvdss: ok ? d.tvdss[i] : NaN,
      zone: s.zones.find((z) => z.code === zcode)?.name ?? null,
      values: curves.map((c) => (ok ? (d.curves[c]?.[i] ?? NaN) : NaN)),
    };
  }

  // ------------------------------------------------------------ table of zone tops
  let showTable = $state(false);
  const tableRows = $derived.by(() => {
    const rows: Record<string, unknown>[] = [];
    for (const w of shownWells) {
      const d = data.get(w)!;
      const hg = hangs.get(w);
      for (const [z, [a, b]] of zoneExtents(ivsOf(d))) {
        rows.push({
          key: `${w}|${z}`,
          well: w,
          zone: z,
          top: a,
          base: b,
          tvt: b - a,
          rel: flattened ? a - (hg?.datum ?? 0) : null,
          hang: hg?.inferred ? 'inferred' : flattened ? 'datum pick' : '',
        });
      }
    }
    return rows;
  });
  const tableCols = [
    { key: 'well', label: 'Well' },
    { key: 'zone', label: 'Zone', swatch: (r: Record<string, unknown>) => zoneColor(r.zone as string) },
    { key: 'top', label: 'Top TVDSS', unit: 'm', format: (v: unknown) => fmt.fixed(v as number, 1) },
    { key: 'base', label: 'Base TVDSS', unit: 'm', format: (v: unknown) => fmt.fixed(v as number, 1) },
    { key: 'tvt', label: 'Vertical thickness', unit: 'm', format: (v: unknown) => fmt.fixed(v as number, 1),
      title: 'Base minus top TVDSS (true vertical thickness for a vertical well)' },
    { key: 'rel', label: 'Top below datum', unit: 'm', format: (v: unknown) => fmt.fixed(v as number, 1) },
    { key: 'hang', label: 'Hung on' },
  ];

  /** zones present in the loaded wells (offered as chips) */
  const dataZones = $derived(
    s.zones.map((z) => z.name).filter((z) => [...data.values()].some((d) => d.zoneIntervals.some((iv) => iv.zone === z))),
  );
  const zoneLegend = $derived(
    s.zones
      .filter((z) => [...data.values()].some((d) => d.zoneIntervals.some((iv) => iv.zone === z.name)))
      .map((z) => ({ label: z.name, color: zoneColor(z.name) })),
  );
  const nInferred = $derived(shownWells.filter((w) => hangs.get(w)?.inferred).length);
  const orderOptions: { value: WellOrder; label: string }[] = [
    { value: 'project', label: 'Project order' },
    { value: 'easting', label: 'West → east' },
    { value: 'northing', label: 'North → south' },
    { value: 'distance', label: 'Distance from first well' },
  ];

  // plots lying over the view in a narrow window start below this toolbar (UX-06)
  let toolbarH = $state(0);
  $effect(() => {
    dock.overlayTop = toolbarH;
    return () => (dock.overlayTop = 0);
  });
</script>

<div class="corr">
  <div class="toolbar" bind:clientHeight={toolbarH}>
    {@render modeSwitch()}
    <span class="sep"></span>
    <MultiSelect
      label="Wells"
      noun="wells"
      items={wellItems}
      value={chosen}
      width="170px"
      onchange={(v) => logs.setCorr({ wells: v })}
    />
    <MultiSelect label="Curves" noun="curves" items={curveItems} value={curves} width="150px" onchange={setCurves} />
    <Select label="Order" hideLabel value={corr.order} options={orderOptions} width="170px" onchange={(v) => logs.setCorr({ order: v })} />
    <Select label="Datum" hideLabel value={datum} options={datumOptions} width="180px" onchange={(v) => { logs.setCorr({ datum: v }); win = null; }} />
    <IconButton icon="expand" label="Fit the whole wells" onclick={fitAll} disabled={!extents} />
    <ViewMenu>
      <Toggle label="Dim what the filter drops" checked={showFilter} onchange={(c) => (logs.showFilterPref = c)} />
      <Toggle label="Selected zones only" checked={zoneOnly} onchange={(c) => (logs.zoneOnlyPref = c)} />
      {#if dataZones.length}<ZoneChips zones={dataZones} compact label="Zones" />{/if}
    </ViewMenu>
    <span class="grow"></span>
    {#if corr.wells}
      <Button size="sm" variant="ghost" onclick={() => logs.setCorr({ wells: null })}>Use filter wells</Button>
    {/if}
    <IconButton icon="table" label="Show zone tops as a table" pressed={showTable} onclick={() => (showTable = !showTable)} />
  </div>

  <div class="area" use:resize={(sz) => ((areaW = sz.width), (areaH = sz.height))}>
    {#if error && !data.size}
      <ErrorNotice {error} />
    {:else if !chosen.length}
      <EmptyState title="No wells to correlate" message="The global filter has no wells with logs. Pick wells in the Wells menu above." icon="well" />
    {:else if zoneOnly && data.size && !shownWells.length}
      <EmptyState title="No well penetrates the selected zones" message="None of the chosen wells has an interval in {filter.activeZones.join(', ')}." icon="layers">
        <Button size="sm" onclick={() => (logs.zoneOnlyPref = false)}>Show whole wells</Button>
      </EmptyState>
    {:else if showTable}
      <DataTable rows={tableRows} columns={tableCols} rowKey="key" maxHeight="{Math.max(200, areaH - 8)}px" exportName="zone-tops"
        onrowclick={(r) => (ui.highlightedWell = r.well as string)} selectedKey={null} />
    {:else}
      <div class="scroll">
        <div class="inner" style:width="{panels.width}px" class:stale={loading && data.size > 0}>
          <div class="heads" style:height="{HEAD_H}px">
            <span class="axlbl" style:width="{AXIS_W - 6}px">{flattened ? 'm below datum' : 'TVDSS m'}</span>
            {#each panels.list as P (P.well)}
              {@const hg = hangs.get(P.well)}
              <button
                type="button"
                class="phead"
                class:hl={ui.highlightedWell === P.well}
                style:left="{P.x}px"
                style:width="{P.w}px"
                title={hg?.note ?? `${P.well}: click to highlight in every view`}
                onclick={() => (ui.highlightedWell = P.well)}
              >
                <span class="wname">{P.well}</span>
                {#if isSteep(P.well)}<span class="flag" title="High-angle / horizontal well: in TVDSS the lateral folds onto a few metres, so curves and zone tops overlap. Check it in the single-well view (MD)."><Icon name="warning" size={12} />{quality.wellType(P.well) === 'horizontal' ? 'horizontal' : 'high-angle'}</span>{/if}
                {#if hg?.inferred}<span class="flag"><Icon name="warning" size={12} />datum inferred</span>
                {:else if (project.well(P.well)?.nSamples ?? 0) === 0}<span class="flag plain">no logs</span>{/if}
              </button>
            {/each}
          </div>
          <canvas
            bind:this={canvas}
            tabindex="0"
            aria-label="Well correlation: wheel to zoom, drag to pan"
            use:wheel
            onpointermove={onMove}
            onpointerdown={(e) => {
              if (!view) return;
              drag = { y: local(e).y, top: view.top, base: view.base };
              capture(canvas!, e.pointerId);
            }}
            onpointerup={() => (drag = null)}
            onpointerleave={() => { if (!drag) cursor = null; }}
            onkeydown={onKey}
          ></canvas>
          <div class="readout num" style:height="{readH}px">
            <span class="axlbl" style:width="{AXIS_W - 6}px">{#if cursor !== null}<b>{fmt.fixed(cursor, 1)}</b>{/if}</span>
            {#each panels.list as P (P.well)}
              {@const r = readAt(P.well)}
              <div class="rcell" style:left="{P.x}px" style:width="{P.w}px">
                {#if r}
                  <span class="rv"><span class="chip" style:background={r.zone ? zoneColor(r.zone) : 'transparent'}></span><b>{r.zone ?? (r.ok ? 'no zone' : '–')}</b>{#if r.ok}<i>MD {fmt.num(r.md)}</i>{/if}</span>
                  {#each curves as c, k (c)}
                    <span class="rv"><svg width="10" height="4" aria-hidden="true"><line x1="0" x2="10" y1="2" y2="2" stroke={curveColor(c)} stroke-width="2" /></svg><b>{logValue(r.values[k])}</b><i>{c}</i></span>
                  {/each}
                {:else if cursor === null && P === panels.list[0]}
                  <span class="hint">Hover for values</span>
                {/if}
              </div>
            {/each}
          </div>
        </div>
      </div>
      <LoadingVeil show={loading && !data.size} />
    {/if}
  </div>
  <div class="legend">
    {#if zoneLegend.length && !showTable}
      {#each curves as c (c)}
        {@const tc = scales.get(c)}
        {#if tc}
          <span class="key">
            <svg width="16" height="4" aria-hidden="true"><line x1="0" x2="16" y1="2" y2="2" stroke={curveColor(c)} stroke-width="2" /></svg>
            <b>{c}</b> {fmt.num(tc.left)} – {fmt.num(tc.right)}{tc.log ? ' log' : ''} {project.curve(c)?.unit ?? ''}
          </span>
        {/if}
      {/each}
      <span class="sep"></span>
      <Legend items={zoneLegend} shape="rect" />
    {/if}
    <div class="status muted">
      <span>{fmt.plural(shownWells.length, 'well')}</span>
      {#if !corr.wells && nLoggedInFilter > MAX_DEFAULT}<span title="Choose others in Wells">· first {MAX_DEFAULT} of {nLoggedInFilter} logged wells</span>{/if}
            {#if skippedWells.length}<span class="warn" title={skippedWells.join(', ')}><Icon name="info" size={12} /> skipped (no selected zone): {skippedWells.length <= 3 ? skippedWells.join(', ') : `${skippedWells.length} wells`}</span>{/if}
      {#if nInferred}<span class="warn"><Icon name="warning" size={12} /> {nInferred} hung at an inferred datum (dashed amber line; hover the well name)</span>{/if}
      {#if showFilter && intervalsQ.data}<span title="Samples of these wells used by the analyses under the global filter; the rest is dimmed">· {fmt.pct(intervalsQ.data.nTotal ? intervalsQ.data.nPass / intervalsQ.data.nTotal : NaN)} of samples pass the filter</span>{/if}
      {#if [...data.values()].some((d) => d.decimated)}<span title="At most {fmt.int(MAX_SAMPLES)} rows per well are drawn; each depth bucket keeps its min and max">· decimated for display</span>{/if}
    </div>
  </div>
</div>

<style>
  .corr {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 16px;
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
  .status {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    margin-left: auto;
    font-size: var(--fs-sm);
  }
  .warn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    color: var(--ink);
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-left: 10px;
    color: var(--ink-2);
  }
  .key b {
    color: var(--ink);
  }
  .area {
    position: relative;
    flex: 1;
    min-height: 0;
    margin: 8px 16px 0;
  }
  .scroll {
    position: absolute;
    inset: 0;
    overflow-x: auto;
    overflow-y: hidden;
  }
  .inner {
    position: relative;
    transition: opacity 0.15s;
  }
  .inner.stale {
    opacity: 0.6;
  }
  .heads,
  .readout {
    position: relative;
  }
  .axlbl {
    position: absolute;
    left: 0;
    bottom: 4px;
    text-align: right;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.2;
  }
  .readout .axlbl {
    top: 6px;
    bottom: auto;
  }
  .phead {
    position: absolute;
    bottom: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: flex-end;
    padding: 0 2px 4px;
    border: 0;
    background: transparent;
    text-align: left;
    color: var(--ink-2);
    cursor: pointer;
    overflow: hidden;
  }
  .phead:hover {
    color: var(--ink);
  }
  .phead.hl {
    color: var(--ink);
  }
  .phead.hl .wname {
    font-weight: 700;
  }
  .wname {
    font-weight: 600;
    font-size: var(--fs);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .flag {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    font-size: var(--fs-xs);
    color: var(--ink);
    white-space: nowrap;
  }
  .flag :global(svg) {
    color: var(--status-warning);
  }
  .flag.plain {
    color: var(--ink-2);
  }
  canvas {
    display: block;
    cursor: crosshair;
    touch-action: none;
  }
  canvas:focus-visible {
    box-shadow: inset 0 0 0 2px var(--accent);
    border-radius: 0;
  }
  .rcell {
    position: absolute;
    top: 0;
    bottom: 0;
    padding: 6px 4px;
    font-size: var(--fs-xs);
    overflow: hidden;
  }
  .rv {
    display: flex;
    align-items: center;
    gap: 4px;
    line-height: 15px;
    white-space: nowrap;
  }
  .rv b {
    color: var(--ink);
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .rv i {
    color: var(--ink-2);
    font-style: normal;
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
  .legend {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px 12px;
    padding: 6px 16px 10px calc(16px + 58px);
    font-size: var(--fs-sm);
  }
  .legend .key {
    margin-left: 0;
  }
  /* the bar stays one row down to a 1100 px window */
  @container view (max-width: 1080px) {
    .toolbar {
      gap: 5px;
      padding: 6px 10px;
    }
    .sep {
      display: none;
    }
  }
</style>
