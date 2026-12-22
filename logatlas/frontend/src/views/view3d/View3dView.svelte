<!--
  3D view: well trajectories (plain / by zone / by a log curve), zone-top markers,
  optional "wells only" pick surfaces and the reservoir grid shell, in a box with
  easting / northing / TVDSS ticks. Rendered with three.js on demand.

  Scene layers are rebuilt from Svelte $effects (one per layer); the overlay (well
  names, tick labels, gizmo) is recomputed after every rendered frame.

  Linked views: the marked stretches of every path (lib/state/marking.svelte.ts) are drawn
  thicker, in their own colour, inside a marking-colour silhouette while the rest of the used
  path recedes. Shift-click a well, or drag a lasso with Shift (add) / Alt (subtract) / the
  Mark tool, to mark wells from here.
-->
<script lang="ts">
  import * as THREE from 'three';
  import { untrack } from 'svelte';
  import { call, toApiError } from '$lib/api/client';
  import { PERF } from '$lib/perf';
  import { createQuery } from '$lib/api/query.svelte';
  import type { Trajectories, WellsCurve } from '$lib/api/types';
  import type { FilterIntervals } from '$lib/api/types.quality';
  import { quality } from '$lib/state/quality.svelte';
  import type { GridMeshParams, GridSummary } from '$lib/api/types.grid';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import { createMeshLoader } from './gridmesh.svelte';
  import {
    codeColorIn,
    chartTheme,
    codeColor,
    colouredZones,
    propertyMap,
    propertyScale,
    sequential,
    withAlpha,
    zoneColorByCode,
    type Interpolator,
  } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { resize } from '$lib/charts/resize';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { brushMode, marking, type BrushMode } from '$lib/state/marking.svelte';
  import { inRuns, mergeRuns, padRuns } from '$lib/link/runs';
  import { pointInPolygon, polygonPath, simplify } from '$lib/plots/lasso';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { probeWebGL, Scene3D, type CameraPreset } from './scene';
  import { clipPath, linearLUT, linearRGB, splitPiece, sx, sy, sz, tvdssOf, valueAtMd, type Frame, type PathPiece } from './geometry';
  import {
    buildFrame,
    buildGrid,
    buildMarkers,
    buildSurfaces,
    buildUncertainty,
    buildWells,
    logRuns,
    splitRunByMark,
    zoneEntries,
    type LogRun,
    type Tick,
    type UncertaintyStrip,
    type WellGeom,
    type ZoneEntry,
  } from './builders';
  import {
    gizmoAxes,
    placeAxisLabels,
    placeWellLabels,
    type Box,
    type GizmoAxis,
    type PlacedLabel,
    type Rect,
    type WellAnchor,
  } from './overlay';
  import { prefs } from './prefs.svelte';
  import Panel from './Panel.svelte';

  // ------------------------------------------------------------ project reset
  if (prefs.generation !== project.generation) prefs.resetForProject(project.generation);
  const summary = $derived(project.summary!);
  const theme = $derived(chartTheme());

  // ------------------------------------------------------------------ queries
  const traj = createQuery<Trajectories>(() => ({ method: 'trajectories', params: {} }));

  const curveOptions = $derived(
    summary.curves.filter((c) => c.nSamples > 0).map((c) => ({ value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name })),
  );
  const defaultCurve = $derived(
    summary.curves.find((c) => c.family === 'porosity' && c.nSamples > 0)?.name ?? curveOptions[0]?.value ?? '',
  );
  const curveName = $derived(prefs.curve && project.curve(prefs.curve) ? prefs.curve : defaultCurve);
  const curveInfo = $derived(project.curve(curveName));
  const curveMode = $derived(prefs.colorMode === 'curve' && !!curveName);
  const logQ = createQuery<WellsCurve>(() =>
    curveMode ? { method: 'wells_curve', params: { curve: curveName, filter: filter.value, maxPointsPerWell: 2000, maxPoints: PERF.view3dCurvePoints } } : null,
  );

  const gridCapable = $derived(project.info?.capabilities.grid ?? false);
  const gridSumQ = createQuery<GridSummary | null>(() => (gridCapable ? { method: 'grid_summary', params: {} } : null));
  let gridLoaded = $state.raw<GridSummary | null>(null);
  const grid = $derived(gridLoaded ?? gridSumQ.data ?? summary.grid ?? null);
  const gridProp = $derived.by(() => {
    if (!grid || prefs.gridProperty === '') return null;
    if (prefs.gridProperty) return grid.properties.find((p) => p.name === prefs.gridProperty) ?? null;
    // automatic: the property linked to the colouring curve, else the first one
    return grid.properties.find((p) => p.curve && p.curve === curveName) ?? grid.properties[0] ?? null;
  });
  const showGrid = $derived(!!grid && prefs.gridShow);

  /**
   * "Follow zone filter": the grid zones matching the filter's zones (by name or project
   * zone code), merged into contiguous K blocks (one grid_mesh request each). null = not
   * following (the panel's zone / K controls apply); blocks null = the whole grid.
   */
  const gridFollow = $derived.by(() => {
    if (!grid || !prefs.gridFollow) return null;
    if (!filter.zones || !grid.zones.length) return { blocks: null, shown: [] as string[], missing: [] as string[], unzoned: !grid.zones.length };
    const sel = new Set(filter.activeZones);
    const match = grid.zones.filter((gz) => sel.has(gz.name) || (gz.code !== null && activeCodes.has(gz.code)));
    const missing = filter.activeZones.filter(
      (z) => !match.some((gz) => gz.name === z || (gz.code !== null && gz.code === zoneCode.get(z))),
    );
    const blocks: [number, number][] = [];
    for (const gz of [...match].sort((a, b) => a.k0 - b.k0)) {
      const last = blocks[blocks.length - 1];
      if (last && gz.k0 <= last[1] + 1) last[1] = Math.max(last[1], gz.k1);
      else blocks.push([gz.k0, gz.k1]);
    }
    return { blocks, shown: match.map((gz) => gz.name), missing, unzoned: false };
  });

  const meshParams = $derived.by<GridMeshParams[]>(() => {
    const p: GridMeshParams = {};
    if (gridProp) p.property = gridProp.name;
    if (!gridFollow) {
      if (prefs.gridZone && !prefs.gridZone.startsWith('#')) p.zone = prefs.gridZone;
      else if (prefs.kRange) p.kRange = [...prefs.kRange];
    }
    if (prefs.iRange) p.iRange = [...prefs.iRange];
    if (prefs.jRange) p.jRange = [...prefs.jRange];
    if (gridProp?.kind === 'continuous' && (prefs.gridMin !== null || prefs.gridMax !== null))
      p.valueRange = [prefs.gridMin, prefs.gridMax];
    if (gridProp?.kind === 'discrete' && prefs.gridCodes) p.codes = prefs.gridCodes.map(Number);
    if (gridFollow?.blocks) return gridFollow.blocks.map((k) => ({ ...p, kRange: [...k] as [number, number] }));
    return [p];
  });
  const meshQ = createMeshLoader(() => (showGrid ? meshParams : null));
  /** TVDSS range of the grid shell on screen (drives the depth window and the box) */
  const gridZRange = $derived.by<[number, number] | null>(() => {
    const m = meshQ.data;
    if (!showGrid || !m || !m.nFaces) return null;
    let lo = Infinity, hi = -Infinity;
    for (let i = 2; i < m.vertices.length; i += 3) {
      const z = m.vertices[i];
      if (z < lo) lo = z;
      if (z > hi) hi = z;
    }
    return Number.isFinite(lo) ? [lo, hi] : null;
  });

  async function loadGrid() {
    // the project's loader (also runs by itself after opening, UX-10): one action, one name
    if (await project.loadGrid()) prefs.gridShow = true;
  }

  // a project opened while this view is visible: drop project-specific state
  // (queries refetch by themselves: the project generation is part of their identity)
  let seenGeneration = project.generation;
  $effect(() => {
    const g = project.generation;
    if (g === seenGeneration) return;
    seenGeneration = g;
    untrack(() => {
      prefs.resetForProject(g);
      gridLoaded = null;
    });
  });

  // -------------------------------------------------------- zones and colours
  const zoneCode = $derived(new Map(summary.zones.map((z) => [z.name, z.code])));
  const zoneName = $derived(new Map(summary.zones.map((z) => [z.code, z.name])));
  const activeCodes = $derived(new Set(filter.activeZones.map((z) => zoneCode.get(z)!)));
  /** zone colour, gray for zones outside the filter / without a colour slot / none */
  function zoneCss(code: number): string {
    return activeCodes.has(code) ? zoneColorByCode(code) : theme.other;
  }

  /** linear colour scale over a domain; log when the curve displays on a log scale */
  function scaleT(domain: [number, number], log: boolean): (v: number) => number {
    const [a, b] = domain;
    if (log && a > 0 && b > 0) {
      const la = Math.log10(a), lb = Math.log10(b);
      return (v) => (v > 0 ? (Math.log10(v) - la) / (lb - la || 1) : 0);
    }
    return (v) => (v - a) / (b - a || 1);
  }

  const curveLog = $derived(curveInfo?.scale === 'log');
  /**
   * Colour range of the log curve: 2nd-98th percentile of the samples on screen, so one
   * spike (GR 1,000 API) does not wash out the scale; values outside clamp to the ends.
   * Percentiles in log space for log-scaled curves (permeability).
   */
  const curveDomain = $derived.by<[number, number] | null>(() => {
    const d = logQ.data;
    if (!curveMode || !d || d.min === null || d.max === null || curveInfo?.kind !== 'continuous') return null;
    const vals: number[] = [];
    for (const w of d.wells) for (const v of w.value) if (Number.isFinite(v) && (!curveLog || v > 0)) vals.push(curveLog ? Math.log10(v) : v);
    if (vals.length < 2) return null;
    vals.sort((a, b) => a - b);
    const q = (p: number) => vals[Math.min(vals.length - 1, Math.round(p * (vals.length - 1)))];
    let lo = q(0.02), hi = q(0.98);
    if (hi <= lo) [lo, hi] = [vals[0], vals[vals.length - 1]];
    if (hi <= lo) hi = lo + (curveLog ? 1 : Math.abs(lo) * 0.1 || 1);
    return curveLog ? [10 ** lo, 10 ** hi] : [lo, hi];
  });
  /** grid property linked to the colouring curve: share one scale so colours compare */
  const sharedScale = $derived(
    curveMode && showGrid && !!gridProp && gridProp.kind === 'continuous' && curveInfo?.kind === 'continuous' &&
      gridProp.curve === curveName && !!curveDomain && gridProp.min !== null && gridProp.max !== null,
  );
  const logDomain = $derived.by<[number, number] | null>(() => {
    if (!curveDomain) return null;
    if (!sharedScale || !gridProp) return curveDomain;
    // shared with the grid: widen to the grid's P10-P90 so both read on one scale
    const lo = Math.min(curveDomain[0], gridProp.p10 ?? gridProp.min!);
    const hi = Math.max(curveDomain[1], gridProp.p90 ?? gridProp.max!);
    return [curveLog ? Math.max(lo, curveDomain[0] / 10) : lo, hi];
  });
  const gridLog = $derived(
    !!gridProp && (gridProp.curve ? project.curve(gridProp.curve)?.scale === 'log' : /^k|perm/i.test(gridProp.name)),
  );
  const gridDomain = $derived.by<[number, number] | null>(() => {
    if (!gridProp || gridProp.kind !== 'continuous' || gridProp.min === null || gridProp.max === null) return null;
    if (sharedScale && logDomain) return logDomain;
    let lo = gridProp.min;
    if (gridLog) lo = Math.max(lo, gridProp.max / 1e5);
    return [lo, gridProp.max];
  });
  /**
   * The property's colour map without its two extremes: thin tubes in the palest or darkest step
   * vanish against the background. The Colorbar gets the same interpolator, so they agree.
   */
  const trimmed = (f: Interpolator): Interpolator => (t) => f(0.08 + 0.86 * t);
  const logInterp = $derived<Interpolator>(trimmed(propertyScale(curveName)));
  // two scales on screen that would share one map: the grid's takes the amber ramp
  const gridKey = $derived(gridProp ? (gridProp.curve ?? gridProp.name) : null);
  const gridInterp = $derived<Interpolator>(
    trimmed(
      curveMode && curveInfo?.kind === 'continuous' && !sharedScale && propertyMap(gridKey) === propertyMap(curveName)
        ? sequential('orange')
        : propertyScale(gridKey),
    ),
  );

  function gridCodeCss(code: number): string {
    if (!gridProp) return theme.other;
    const linked = gridProp.curve ? project.curve(gridProp.curve) : undefined;
    if (linked?.kind === 'discrete' && linked.codes.some((c) => c.code === code)) return codeColor(linked.name, code);
    return codeColorIn(gridProp.codes, code);
  }

  // ------------------------------------------------------------- geometry data
  const shownWells = $derived(new Set(filter.activeWells));
  const pathWells = $derived((traj.data?.wells ?? []).filter((w) => w.md.length >= 2));
  const trajWells = $derived(pathWells.filter((w) => shownWells.has(w.name)));
  const nNoPath = $derived(filter.activeWells.length - trajWells.length);

  // ---- data quality: which parts of each path the filter uses
  /** INCL / TVDUNC along every well (geometry curves; hover read-out, ribbons, look-along) */
  const hasGeometryCurves = $derived(!!project.curve('INCL') && !!project.curve('TVDUNC'));
  const inclQ = createQuery<WellsCurve>(() =>
    hasGeometryCurves ? { method: 'wells_curve', params: { curve: 'INCL', maxPointsPerWell: 800, maxPoints: PERF.view3dCurvePoints } } : null,
  );
  const uncQ = createQuery<WellsCurve>(() =>
    hasGeometryCurves ? { method: 'wells_curve', params: { curve: 'TVDUNC', maxPointsPerWell: 800, maxPoints: PERF.view3dCurvePoints } } : null,
  );
  const byWell = (d: WellsCurve | undefined) => new Map((d?.wells ?? []).map((w) => [w.name, w]));
  const inclByWell = $derived(byWell(inclQ.data));
  const uncByWell = $derived(byWell(uncQ.data));

  /**
   * Rules that can reject parts of a path inside the zones: cutoffs (incl. the inclination /
   * uncertainty limits), manual exclusions. Without any, nothing is demoted and the
   * intervals are not fetched.
   */
  const rulesActive = $derived(!!filter.value.cutoffs?.length || (filter.applyExclusions && quality.exclusions.length > 0));
  const intervalsQ = createQuery<FilterIntervals>(() =>
    rulesActive && project.has('filter_intervals') ? { method: 'filter_intervals', params: { filter: filter.value } } : null,
  );
  const intervals = $derived(rulesActive ? new Map((intervalsQ.data?.wells ?? []).map((w) => [w.name, w])) : null);
  /**
   * Linked views: marked MD runs per well, at the resolution a tube can show. Runs closer
   * than half a tube radius are merged and none is drawn shorter than two radii, so a single
   * outlier stays visible without a scattered marking becoming thousands of tube pieces. The
   * lengths are measured as a vertical hole shows them (depth is exaggerated, the tube is not);
   * along a lateral a short run is then a narrow collar.
   */
  const markRuns = $derived.by(() => {
    const m = new Map<string, Float64Array>();
    if (!marking.active || !marking.intervals) return m;
    const unit = Math.max(0.25, tubeRadius / ve);
    for (const w of marking.intervals.wells) {
      if (!w.nRuns) continue;
      let gap = Math.max(0.5, unit * 0.5);
      let runs = mergeRuns(w.runs, gap);
      while (runs.length > 2 * 300) runs = mergeRuns(w.runs, (gap *= 2));
      m.set(w.name, padRuns(runs, unit * 2));
    }
    return m;
  });
  const nMarkedWells = $derived(marking.active ? markRuns.size : 0);

  /** samples are ~0.1-1 m apart: a run end within this of a path point counts as inside */
  const RUN_TOL = 1;
  function passes(well: string, md: number): boolean {
    const runs = intervals?.get(well)?.pass;
    if (!runs) return true;
    return runs.some(([a, b]) => md >= a - RUN_TOL && md <= b + RUN_TOL);
  }

  /**
   * What part of the paths is drawn: 'zones' = only inside the filter's zones; 'window' =
   * the zones' depth range with context above / below; 'full' = whole paths. Automatic:
   * 'zones' whenever the zone filter is narrower than all zones.
   */
  const zonesNarrowed = $derived(!!filter.zones && filter.activeZones.length < summary.zones.length);
  const pathScope = $derived(prefs.pathScope ?? (zonesNarrowed ? 'zones' : 'window'));
  const zonesOnly = $derived(pathScope === 'zones');
  /** deepest selected zone (its base gets markers too) */
  const deepestCode = $derived(filter.activeZones.length ? zoneCode.get(filter.activeZones[filter.activeZones.length - 1])! : -1);

  /** keep only the parts of pieces inside the selected zones (zones-only scope) */
  function inZones(pieces: PathPiece[]): PathPiece[] {
    if (!zonesOnly) return pieces;
    return pieces.flatMap((p) =>
      splitPiece(p, [], (_md, zone) => (activeCodes.has(zone) ? 'in' : 'out'))
        .filter((q) => q.cls === 'in')
        .map((q) => q.piece),
    );
  }

  /** depth window: the zones in scope +- a margin (or the whole paths) */
  const depthWindow = $derived.by(() => {
    let top = Infinity, base = -Infinity, zTop = Infinity, zBase = -Infinity;
    for (const w of trajWells) {
      for (let i = 0; i < w.tvdss.length; i++) {
        const z = w.tvdss[i];
        if (!Number.isFinite(z)) continue;
        top = Math.min(top, z);
        base = Math.max(base, z);
        if (activeCodes.has(w.zone[i])) {
          zTop = Math.min(zTop, z);
          zBase = Math.max(zBase, z);
        }
      }
    }
    const gz = gridZRange;
    if (gz) {
      zTop = Math.min(zTop, gz[0]);
      zBase = Math.max(zBase, gz[1]);
      top = Math.min(top, gz[0]);
      base = Math.max(base, gz[1]);
    }
    if (!Number.isFinite(top)) return null;
    if (pathScope === 'full' || !Number.isFinite(zTop)) return { top, base, zoned: false };
    // zones only: the box hugs what is drawn; window: room for context above and below
    const margin = zonesOnly ? Math.max(0.03 * (zBase - zTop), 3) : Math.max(0.1 * (zBase - zTop), 15);
    return { top: Math.max(top, zTop - margin), base: Math.min(base, zBase + margin), zoned: true };
  });

  const runsByWell = $derived.by(() => {
    const m = new Map<string, LogRun[]>();
    const d = logQ.data;
    if (!curveMode || !d || !depthWindow || d.curve !== curveName) return m;
    for (const w of d.wells) m.set(w.name, logRuns(w.md, w.x, w.y, w.tvdss, w.value, depthWindow.top, depthWindow.base));
    return m;
  });

  /** selected wells clipped to the depth window (before splitting by use) */
  const clipped = $derived.by(() => {
    const win = depthWindow;
    if (!win) return [];
    return trajWells
      .map((w) => ({ name: w.name, pieces: inZones(clipPath(w.md, w.x, w.y, w.tvdss, w.zone, win.top, win.base)) }))
      .filter((g) => g.pieces.length > 0);
  });
  /** selected wells hidden because they do not reach the selected zones */
  const nOutsideZones = $derived(zonesOnly ? trajWells.length - clipped.length : 0);

  /**
   * Selected wells, each path split into what the filter uses (or context outside the
   * zones, drawn as before) and what it rejects inside the zones (demoted).
   */
  const wellGeoms = $derived.by<WellGeom[]>(() =>
    clipped.map((g) => {
      const pieces: PathPiece[] = [];
      const demoted: PathPiece[] = [];
      const info = intervals?.get(g.name);
      const breaks = info ? info.pass.flatMap(([a, b]) => [a - RUN_TOL, b + RUN_TOL]) : [];
      for (const p of g.pieces) {
        if (!info) {
          pieces.push(p);
          continue;
        }
        for (const part of splitPiece(p, breaks, (md, zone) =>
          activeCodes.has(zone) && !passes(g.name, md) ? 'demoted' : 'used',
        ))
          (part.cls === 'demoted' ? demoted : pieces).push(part.piece);
      }
      // linked views: lift the marked parts of the used path out of `pieces`
      let runs = runsByWell.get(g.name) ?? [];
      let marked: PathPiece[] = [];
      let plain = pieces;
      if (marking.active) {
        const mk = markRuns.get(g.name) ?? null;
        const isMarked = (md: number) => inRuns(mk, md);
        plain = [];
        const breaks = mk ? Array.from(mk) : [];
        for (const p of pieces) {
          if (!mk) {
            plain.push(p);
            continue;
          }
          for (const part of splitPiece(p, breaks, (md) => (isMarked(md) ? 'marked' : 'plain'))) (part.cls === 'marked' ? marked : plain).push(part.piece);
        }
        runs = runs.flatMap((r) => splitRunByMark(r, isMarked));
      }
      return { name: g.name, pieces: plain, marked, demoted: prefs.showUnused ? demoted : [], runs };
    }),
  );

  /** deselected wells (well list / path type), drawn demoted for context */
  const unselectedGeoms = $derived.by<WellGeom[]>(() => {
    const win = depthWindow;
    if (!win || !prefs.showUnused) return [];
    return pathWells
      .filter((w) => !shownWells.has(w.name))
      .map((w) => ({ name: w.name, pieces: [], demoted: inZones(clipPath(w.md, w.x, w.y, w.tvdss, w.zone, win.top, win.base)), runs: [] }))
      .filter((g) => g.demoted.length > 0);
  });
  const nDemoted = $derived(wellGeoms.filter((g) => g.demoted.length).length + unselectedGeoms.length);

  /**
   * Zone tops of the selected zones (from the unsplit paths, so the entry into the top
   * selected zone is kept in zones-only scope), plus the base of the deepest selected zone.
   */
  const entries = $derived.by<ZoneEntry[]>(() => {
    const win = depthWindow;
    if (!win) return [];
    const out: ZoneEntry[] = [];
    for (const w of trajWells) {
      if (zonesOnly && !clipped.some((c) => c.name === w.name)) continue;
      for (const p of clipPath(w.md, w.x, w.y, w.tvdss, w.zone, win.top - 1, win.base + 1)) {
        out.push(...zoneEntries(w.name, p.md, p.x, p.y, p.tvdss, p.zone).filter((e) => activeCodes.has(e.zone)));
        for (let i = 1; i < p.md.length; i++)
          if (p.zone[i - 1] === deepestCode && p.zone[i] !== deepestCode)
            out.push({
              well: w.name,
              zone: deepestCode,
              base: true,
              md: (p.md[i] + p.md[i - 1]) / 2,
              x: (p.x[i] + p.x[i - 1]) / 2,
              y: (p.y[i] + p.y[i - 1]) / 2,
              tvdss: (p.tvdss[i] + p.tvdss[i - 1]) / 2,
            });
      }
    }
    return out;
  });

  /** content extent in project coordinates */
  const extent = $derived.by(() => {
    const win = depthWindow;
    if (!win) return null;
    let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
    for (const g of clipped)
      for (const p of g.pieces)
        for (let i = 0; i < p.x.length; i++) {
          xmin = Math.min(xmin, p.x[i]);
          xmax = Math.max(xmax, p.x[i]);
          ymin = Math.min(ymin, p.y[i]);
          ymax = Math.max(ymax, p.y[i]);
        }
    if (gridZRange && grid) {
      xmin = Math.min(xmin, grid.bounds.xmin);
      xmax = Math.max(xmax, grid.bounds.xmax);
      ymin = Math.min(ymin, grid.bounds.ymin);
      ymax = Math.max(ymax, grid.bounds.ymax);
    }
    if (!Number.isFinite(xmin)) return null;
    const pad = Math.max(0.04 * Math.max(xmax - xmin, ymax - ymin), 50);
    return { xmin: xmin - pad, xmax: xmax + pad, ymin: ymin - pad, ymax: ymax + pad, ztop: win.top, zbase: win.base };
  });

  /**
   * The part the default camera frames: the grid when shown, else the logged wells plus
   * the wells near the well cluster (centre within 2x the median distance from the
   * median well centre). Volve: the platform wells, not exploration wells 5-10 km away.
   */
  const core = $derived.by(() => {
    const e = extent;
    if (!e) return null;
    if (gridZRange && grid) return { ...e, xmin: grid.bounds.xmin, xmax: grid.bounds.xmax, ymin: grid.bounds.ymin, ymax: grid.bounds.ymax };
    const centres = clipped.map((g) => {
      let sxv = 0, syv = 0, n = 0;
      for (const p of g.pieces)
        for (let i = 0; i < p.x.length; i++) {
          sxv += p.x[i];
          syv += p.y[i];
          n++;
        }
      return [sxv / n, syv / n];
    });
    const med = (a: number[]) => [...a].sort((p, q) => p - q)[Math.floor(a.length / 2)];
    const mx = med(centres.map((c) => c[0])), my = med(centres.map((c) => c[1]));
    const dist = centres.map((c) => Math.hypot(c[0] - mx, c[1] - my));
    const limit = Math.max(2 * med(dist), 500);
    // frame the zone part of the paths (UX-21): the context drawn above and below may run
    // off-frame; all drawn points when no path enters the selected zones
    const frameOf = (inZone: boolean) => {
      let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
      clipped.forEach((g, k) => {
        if (dist[k] > limit && !project.well(g.name)?.nSamples) return;
        for (const p of g.pieces)
          for (let i = 0; i < p.x.length; i++) {
            if (inZone && !activeCodes.has(p.zone[i])) continue;
            xmin = Math.min(xmin, p.x[i]);
            xmax = Math.max(xmax, p.x[i]);
            ymin = Math.min(ymin, p.y[i]);
            ymax = Math.max(ymax, p.y[i]);
          }
      });
      return { xmin, xmax, ymin, ymax };
    };
    let { xmin, xmax, ymin, ymax } = frameOf(pathScope !== 'full');
    if (!Number.isFinite(xmin)) ({ xmin, xmax, ymin, ymax } = frameOf(false));
    if (!Number.isFinite(xmin)) return e;
    const pad = Math.max(0.04 * Math.max(xmax - xmin, ymax - ymin), 50);
    return { ...e, xmin: xmin - pad, xmax: xmax + pad, ymin: ymin - pad, ymax: ymax + pad };
  });

  /** automatic exaggeration: the framed part roughly half as tall as it is wide */
  const autoVe = $derived.by(() => {
    const e = core;
    if (!e) return 1;
    const h = Math.max(e.xmax - e.xmin, e.ymax - e.ymin);
    const v = Math.max(e.zbase - e.ztop, 1);
    return Math.min(10, Math.max(1, Math.round(((0.5 * h) / v) * 2) / 2));
  });
  const ve = $derived(prefs.ve ?? autoVe);

  /** scene origin: centre of the project, rounded; stable while the project is open */
  const frame = $derived<Frame>({
    x0: Math.round((summary.bounds.xmin + summary.bounds.xmax) / 200) * 100,
    y0: Math.round((summary.bounds.ymin + summary.bounds.ymax) / 200) * 100,
    z0: 0,
    ve,
  });
  /** tube radius scales with the framed part, so wells read as tubes at the default zoom */
  const coreSpan = $derived(core ? Math.max(core.xmax - core.xmin, core.ymax - core.ymin) : 1000);
  // with uncertainty bands on, tubes get thinner so the +-1 sigma band is not hidden inside them
  const tubeRadius = $derived(Math.min(40, Math.max(1.5, 0.004 * coreSpan)) * (prefs.uncertainty ? 0.4 : 1));

  // -------------------------------------------------------------------- scene
  let canvas = $state<HTMLCanvasElement>();
  let scene = $state.raw<Scene3D | null>(null);
  let glError = $state<string | null>(null);
  let contextLost = $state(false);
  /** WebGL renderer string when it runs on the CPU (software rendering), else null */
  let softwareGl = $state<string | null>(null);
  let stageSize = $state({ width: 0, height: 0 });

  $effect(() => {
    if (!canvas) return;
    let s: Scene3D;
    if (probeWebGL().kind === 'none') {
      glError = 'WebGL is not available'; // known before three.js tries (and logs errors)
      return;
    }
    try {
      s = new Scene3D(canvas, {
        afterRender: () => updateOverlay(),
        contextLost: (lost) => (contextLost = lost),
      });
    } catch (e) {
      glError = (e as Error)?.message ?? String(e);
      return;
    }
    scene = s;
    softwareGl = s.software ? s.glRenderer : null;
    const hook = {
      prefs,
      scene: s,
      gl: () => ({ software: s.software, renderer: s.glRenderer, lost: contextLost }),
      preset: (p: CameraPreset) => s.preset(p, true),
      /** e2e: fit the camera to one well's drawn path */
      frameWell: (name: string) => {
        const g = lassoPaths.find((w) => w.name === name);
        if (!g) return false;
        const box = new THREE.Box3();
        for (const p of g.pieces) for (let i = 0; i < p.md.length; i++) box.expandByPoint(new THREE.Vector3(sx(frame, p.x[i]), sy(frame, p.y[i]), sz(frame, p.tvdss[i])));
        s.frame(box.expandByScalar(tubeRadius * 4));
        return true;
      },
    };
    (window as unknown as { __view3d?: typeof hook }).__view3d = hook;
    return () => {
      s.dispose();
      scene = null;
      delete (window as unknown as { __view3d?: typeof hook }).__view3d;
    };
  });

  $effect(() => {
    const { width, height } = stageSize;
    scene?.resize(width, height);
  });
  $effect(() => {
    scene?.setBackground(theme.surface);
  });

  // pick data for hover (screen-space nearest segment)
  interface PickPath {
    well: string;
    pts: Float32Array;
    md: Float64Array;
    tvdss: Float64Array;
    zone: Int16Array;
  }
  let pickPaths: PickPath[] = [];
  let anchors: WellAnchor[] = [];
  let ticks: Tick[] = [];
  let box: Box | null = null;

  // wells layer
  $effect(() => {
    if (!scene) return;
    const f = frame;
    const hi = ui.highlightedWell;
    const valueColor = curveValueColor();
    const t = logDomain && curveInfo?.kind === 'continuous' && prefs.scaleRadius ? scaleT(logDomain, curveLog) : null;
    const group = buildWells(f, [...unselectedGeoms, ...wellGeoms], {
      mode: curveMode ? 'curve' : prefs.colorMode === 'zone' ? 'zone' : 'neutral',
      zoneColor: zoneCss,
      valueColor,
      valueT: t ? (v) => Math.min(1, Math.max(0, t(v))) : null,
      radius: tubeRadius,
      // plain mode: wells are the subject (ink-2); under logs the path recedes (gray)
      neutral: curveMode ? theme.other : theme.ink2,
      highlightColor: theme.highlight,
      highlighted: hi,
      marking: marking.active,
      markColor: theme.mark,
    });
    scene.setLayer('wells', group);
    const logged = new Set(summary.wells.filter((w) => w.nSamples > 0).map((w) => w.name));
    const toPick = [...clipped, ...unselectedGeoms.map((g) => ({ name: g.name, pieces: g.demoted }))];
    lassoPaths = clipped;
    pickPaths = toPick.flatMap((g) =>
      g.pieces.map((p) => {
        const pts = new Float32Array(p.md.length * 3);
        for (let i = 0; i < p.md.length; i++) pts.set([sx(f, p.x[i]), sy(f, p.y[i]), sz(f, p.tvdss[i])], 3 * i);
        return { well: g.name, pts, md: p.md, tvdss: p.tvdss, zone: p.zone };
      }),
    );
    anchors = clipped.map((g) => {
      // the label sits where the path enters the selected zones (UX-21), else at its drawn top
      let p = g.pieces[0];
      let i0 = 0;
      found: for (const pc of g.pieces)
        for (let i = 0; i < pc.zone.length; i++)
          if (activeCodes.has(pc.zone[i])) {
            p = pc;
            i0 = i;
            break found;
          }
      const type = quality.wellType(g.name);
      return {
        name: g.name,
        pos: new THREE.Vector3(sx(f, p.x[i0]), sy(f, p.y[i0]), sz(f, p.tvdss[i0])),
        rank: g.name === hi ? 0 : logged.has(g.name) ? 1 : 2,
        badge: type === 'horizontal' ? 'H' : type === 'highAngle' ? 'HA' : undefined,
      };
    });
  });

  function curveValueColor(): (v: number) => [number, number, number] | null {
    if (!curveInfo) return () => null;
    if (curveInfo.kind === 'discrete') {
      const name = curveInfo.name;
      const cache = new Map<number, [number, number, number]>();
      return (v) => {
        if (!Number.isFinite(v)) return null;
        let c = cache.get(v);
        if (!c) cache.set(v, (c = linearRGB(codeColor(name, Math.round(v)))));
        return c;
      };
    }
    if (!logDomain) return () => null;
    const lut = linearLUT(logInterp);
    const t = scaleT(logDomain, curveLog);
    return (v) => {
      if (!Number.isFinite(v)) return null;
      const i = Math.round(Math.min(1, Math.max(0, t(v))) * 255);
      return [lut[3 * i], lut[3 * i + 1], lut[3 * i + 2]];
    };
  }

  // markers layer
  $effect(() => {
    if (!scene) return;
    scene.setLayer(
      'markers',
      prefs.markers && entries.length
        ? buildMarkers(frame, entries, zoneCss, theme.surface, tubeRadius * 2.4, ui.highlightedWell)
        : null,
    );
  });

  // position-uncertainty ribbons along high-angle stretches (INCL >= 60 deg)
  const HIGH_ANGLE = 60;
  const uncertaintyStrips = $derived.by<UncertaintyStrip[]>(() => {
    if (!prefs.uncertainty) return [];
    const out: UncertaintyStrip[] = [];
    for (const g of clipped) {
      const inc = inclByWell.get(g.name), unc = uncByWell.get(g.name);
      if (!inc || !unc) continue;
      for (const p of g.pieces) {
        let cur: UncertaintyStrip | null = null;
        // densify: ribbons need the sigma growth along long straight segments
        for (let i = 0; i < p.md.length; i++) {
          const steps = i === 0 ? 1 : Math.max(1, Math.ceil((p.md[i] - p.md[i - 1]) / 25));
          for (let k = 1; k <= steps; k++) {
            const t = i === 0 ? 1 : k / steps;
            const at = (a: Float64Array) => (i === 0 ? a[0] : a[i - 1] + t * (a[i] - a[i - 1]));
            const md = at(p.md);
            const incl = valueAtMd(inc.md, inc.value, md);
            const sig = valueAtMd(unc.md, unc.value, md);
            if (incl !== null && incl >= HIGH_ANGLE && sig !== null) {
              cur ??= { x: [], y: [], tvdss: [], sigma: [] };
              cur.x.push(at(p.x));
              cur.y.push(at(p.y));
              cur.tvdss.push(at(p.tvdss));
              cur.sigma.push(sig);
            } else if (cur) {
              out.push(cur);
              cur = null;
            }
          }
        }
        if (cur) out.push(cur);
      }
    }
    return out;
  });
  $effect(() => {
    if (!scene) return;
    scene.setLayer('uncertainty', uncertaintyStrips.length ? buildUncertainty(frame, uncertaintyStrips, theme.ink2) : null);
  });

  /** "Look along well": the highlighted well's high-angle stretch (else its shown path) */
  const alongTarget = $derived.by(() => {
    const name = ui.highlightedWell;
    const g = name ? clipped.find((c) => c.name === name) : undefined;
    if (!g) return null;
    const inc = inclByWell.get(g.name);
    let first: number[] | null = null, last: number[] | null = null;
    for (const p of g.pieces)
      for (let i = 0; i < p.md.length; i++) {
        const v = inc ? valueAtMd(inc.md, inc.value, p.md[i]) : null;
        if (v !== null && v >= HIGH_ANGLE) {
          first ??= [p.x[i], p.y[i], p.tvdss[i]];
          last = [p.x[i], p.y[i], p.tvdss[i]];
        }
      }
    if (!first || !last || Math.hypot(last[0] - first[0], last[1] - first[1]) < 50) {
      const a = g.pieces[0], b = g.pieces[g.pieces.length - 1];
      first = [a.x[0], a.y[0], a.tvdss[0]];
      last = [b.x[b.x.length - 1], b.y[b.y.length - 1], b.tvdss[b.tvdss.length - 1]];
    }
    return { name: g.name, from: first, to: last };
  });
  function lookAlong() {
    const t = alongTarget;
    if (!scene || !t) return;
    const v = (p: number[]) => new THREE.Vector3(sx(frame, p[0]), sy(frame, p[1]), sz(frame, p[2]));
    scene.lookAlong(v(t.from), v(t.to));
  }

  // surfaces layer
  /** zones that can carry a surface (coloured and in the filter) and the chosen ones */
  const surfaceCandidates = $derived(colouredZones().filter((z) => filter.activeZones.includes(z)));
  const surfaceZones = $derived(
    (prefs.surfaceZones ? surfaceCandidates.filter((z) => prefs.surfaceZones!.includes(z)) : surfaceCandidates.slice(0, 1)).map(
      (z) => zoneCode.get(z)!,
    ),
  );
  let surfaceStats = $state.raw<Map<number, { nWells: number; nTriangles: number }>>(new Map());
  $effect(() => {
    if (!scene) return;
    if (!prefs.surfaces) {
      scene.setLayer('surfaces', null);
      return;
    }
    const r = buildSurfaces(frame, entries.filter((e) => !e.base), surfaceZones, zoneCss);
    scene.setLayer('surfaces', r.group);
    surfaceStats = r.stats;
  });
  const surfaceNotes = $derived(
    surfaceZones.map((code) => {
      const s = surfaceStats.get(code);
      return { zone: zoneName.get(code) ?? String(code), nWells: s?.nWells ?? 0, ok: (s?.nTriangles ?? 0) > 0 };
    }),
  );

  // grid layer
  $effect(() => {
    if (!scene) return;
    const m = meshQ.data;
    if (!showGrid || !m) {
      scene.setLayer('grid', null);
      return;
    }
    let faceColor: (v: number) => [number, number, number] | null = () => null;
    if (gridProp && m.property === gridProp.name) {
      if (gridProp.kind === 'discrete') {
        const cache = new Map<number, [number, number, number]>();
        faceColor = (v) => {
          if (!Number.isFinite(v)) return null;
          let c = cache.get(v);
          if (!c) cache.set(v, (c = linearRGB(gridCodeCss(Math.round(v)))));
          return c;
        };
      } else if (gridDomain) {
        const lut = linearLUT(gridInterp);
        const t = scaleT(gridDomain, gridLog);
        faceColor = (v) => {
          if (!Number.isFinite(v)) return null;
          const i = Math.round(Math.min(1, Math.max(0, t(v))) * 255);
          return [lut[3 * i], lut[3 * i + 1], lut[3 * i + 2]];
        };
      }
    }
    scene.setLayer(
      'grid',
      buildGrid(frame, m, {
        faceColor,
        neutral: theme.mode === 'dark' ? '#6f6f6f' : '#c9c9c9',
        opacity: prefs.gridOpacity,
        edges: prefs.gridEdges,
        edgeColor: theme.mode === 'dark' ? '#0b0b0b' : '#4a4a4a',
      }),
    );
  });

  // frame layer (box, ground grid, ticks)
  $effect(() => {
    if (!scene || !extent) {
      scene?.setLayer('frame', null);
      box = null;
      return;
    }
    const f = frame;
    const r = buildFrame(f, extent, { axis: theme.axis, grid: theme.grid });
    scene.setLayer('frame', r.group);
    ticks = r.ticks;
    box = {
      X0: sx(f, extent.xmin), X1: sx(f, extent.xmax),
      Y0: sy(f, extent.ymin), Y1: sy(f, extent.ymax),
      Zt: sz(f, extent.ztop), Zb: sz(f, extent.zbase),
    };
    // the camera frames the whole box, so its axes stay on screen, unless far-off wells make it much
    // wider than the part of interest
    const span = (e: { xmin: number; xmax: number; ymin: number; ymax: number }) => Math.max(e.xmax - e.xmin, e.ymax - e.ymin);
    const c = core && span(extent) > 1.6 * span(core) ? core : extent;
    scene.setBox(
      new THREE.Box3(new THREE.Vector3(box.X0, box.Y0, box.Zb), new THREE.Vector3(box.X1, box.Y1, box.Zt)),
      new THREE.Box3(
        new THREE.Vector3(sx(f, c.xmin), sy(f, c.ymin), box.Zb),
        new THREE.Vector3(sx(f, c.xmax), sy(f, c.ymax), box.Zt),
      ),
    );
  });

  // camera: frame the content on first data, new project and full-path toggle
  let fittedKey = '';
  let fittedOn = '';
  let fittedMoves = 0;
  let lastVe = 0;
  $effect(() => {
    const key = `${project.generation}|${pathScope}|${showGrid}|${filter.activeZones.join(',')}`;
    // the box the camera frames; it grows as the paths and the grid arrive
    const c = core;
    const on = c ? [c.xmin, c.xmax, c.ymin, c.ymax, c.ztop, c.zbase].map(Math.round).join(',') : '';
    if (!scene || !extent || !stageSize.width) return;
    if (key === fittedKey && on === fittedOn) return;
    const first = fittedKey === '' || !fittedKey.startsWith(`${project.generation}|`);
    // Content arriving later (the grid after the paths, or the other way round) re-frames, so the
    // default view is the same whichever answer comes first - unless the user has moved the camera
    // meanwhile: then it stays where they put it.
    const sourceOnly = key === fittedKey;
    const late = sourceOnly && untrack(() => scene!.userMoves !== fittedMoves);
    fittedKey = key;
    fittedOn = on;
    if (late) return;
    untrack(() => {
      scene!.preset('home', first || sourceOnly);
      fittedMoves = scene!.userMoves;
      lastVe = ve; // the fit already uses the current exaggeration
    });
  });
  // keep the view when the exaggeration changes
  $effect(() => {
    const v = ve;
    if (scene && fittedKey && lastVe && v !== lastVe) untrack(() => scene!.rescaleZ(v / lastVe));
    lastVe = v;
  });
  // overlay-only changes need a redraw too
  $effect(() => {
    void prefs.labels;
    void theme;
    void [tbW, tbH, stW, stH, lgW, lgH];
    scene?.requestRender();
  });

  // ------------------------------------------------------------------ overlay
  let wellLabels = $state.raw<PlacedLabel[]>([]);
  let axisLabels = $state.raw<{ ticks: PlacedLabel[]; titles: PlacedLabel[] }>({ ticks: [], titles: [] });
  let gizmo = $state.raw<GizmoAxis[]>([]);

  // sizes of the HTML controls floating over the canvas (corners), so labels avoid them
  let tbW = $state(0), tbH = $state(0), stW = $state(0), stH = $state(0), lgW = $state(0), lgH = $state(0);
  function controlRects(): Rect[] {
    const { width, height } = stageSize;
    const m = 10;
    return [
      { x: m, y: m, w: tbW, h: tbH },
      { x: width - m - stW, y: m, w: stW, h: stH },
      { x: m, y: height - m - lgH, w: lgW, h: lgH },
      { x: width - 90, y: height - 90, w: 80, h: 80 }, // gizmo
    ].filter((r) => r.w > 0 && r.h > 0);
  }
  const kmFmt = (v: number) => (v / 1000).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  function updateOverlay() {
    const s = scene;
    if (!s) return;
    const axes = box
      ? placeAxisLabels(
          s,
          box,
          ticks,
          { x: kmFmt, y: kmFmt, z: (v) => fmt.int(v) },
          { x: 'Easting, km', y: 'Northing, km', z: 'TVDSS, m' },
          controlRects(),
        )
      : { ticks: [], titles: [] };
    axisLabels = axes;
    wellLabels = prefs.labels
      ? placeWellLabels(s, anchors, ui.highlightedWell, [...axes.ticks, ...axes.titles, ...controlRects()])
      : [];
    gizmo = gizmoAxes(s.camera);
  }

  // -------------------------------------------------------------------- hover
  let tip = $state<{ x: number; y: number; title: string; subtitle?: string; rows: TipRow[] } | null>(null);
  let hoverWell = $state<string | null>(null);
  let pending: { x: number; y: number } | null = null;
  let hoverRaf = 0;
  const raycaster = new THREE.Raycaster();

  function onMove(e: PointerEvent) {
    if (e.buttons) {
      tip = null; // dragging: orbit, no read-out
      return;
    }
    const r = canvas!.getBoundingClientRect();
    pending = { x: e.clientX - r.left, y: e.clientY - r.top };
    if (!hoverRaf) hoverRaf = requestAnimationFrame(runHover);
  }
  function onLeave() {
    pending = null;
    tip = null;
    hoverWell = null;
  }

  function runHover() {
    hoverRaf = 0;
    const s = scene;
    const p = pending;
    if (!s || !p) return;
    const w = pickWell(s, p.x, p.y);
    if (w) {
      hoverWell = w.well;
      tip = { x: p.x, y: p.y, title: w.well, rows: wellRows(w) };
      return;
    }
    hoverWell = null;
    const g = pickGrid(s, p.x, p.y);
    tip = g ? { x: p.x, y: p.y, ...g } : null;
  }

  /** nearest projected path segment within 12 px; interpolates MD / TVDSS */
  function pickWell(s: Scene3D, px: number, py: number) {
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    let best: { well: string; md: number; tvdss: number; zone: number; d: number } | null = null;
    for (const path of pickPaths) {
      let prev = s.project(a.fromArray(path.pts, 0));
      for (let i = 1; i < path.md.length; i++) {
        const cur = s.project(b.fromArray(path.pts, 3 * i));
        if (prev && cur) {
          const dx = cur.x - prev.x, dy = cur.y - prev.y;
          const l2 = dx * dx + dy * dy;
          const t = l2 > 0 ? Math.min(1, Math.max(0, ((px - prev.x) * dx + (py - prev.y) * dy) / l2)) : 0;
          const d = Math.hypot(prev.x + t * dx - px, prev.y + t * dy - py);
          if (d < 12 && (!best || d < best.d)) {
            best = {
              well: path.well,
              md: path.md[i - 1] + t * (path.md[i] - path.md[i - 1]),
              tvdss: path.tvdss[i - 1] + t * (path.tvdss[i] - path.tvdss[i - 1]),
              zone: t < 0.5 ? path.zone[i - 1] : path.zone[i],
              d,
            };
          }
        }
        prev = cur;
      }
    }
    return best;
  }

  /** curve value at an MD: nearest sample of the well's logged runs (none across gaps) */
  function valueAt(well: string, md: number): number | null {
    for (const r of runsByWell.get(well) ?? []) {
      if (md < r.md[0] - 0.5 || md > r.md[r.md.length - 1] + 0.5) continue;
      let lo = 0, hi = r.md.length - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (r.md[mid] < md) lo = mid;
        else hi = mid;
      }
      return Math.abs(r.md[lo] - md) < Math.abs(r.md[hi] - md) ? r.value[lo] : r.value[hi];
    }
    return null;
  }

  function wellRows(w: { well: string; md: number; tvdss: number; zone: number }): TipRow[] {
    const rows: TipRow[] = [
      { label: 'MD', value: fmt.depth(w.md) },
      { label: 'TVDSS', value: fmt.depth(w.tvdss) },
      {
        label: 'zone',
        value: zoneName.get(w.zone) ?? 'none',
        color: w.zone >= 0 ? zoneCss(w.zone) : undefined,
        key: 'rect',
      },
    ];
    if (curveMode && curveInfo) {
      const v = valueAt(w.well, w.md);
      rows.push({ label: curveInfo.name, value: v === null ? 'no value' : fmt.value(v, curveInfo) });
    }
    const inc = inclByWell.get(w.well), unc = uncByWell.get(w.well);
    const incl = inc ? valueAtMd(inc.md, inc.value, w.md) : null;
    const sig = unc ? valueAtMd(unc.md, unc.value, w.md) : null;
    if (incl !== null) rows.push({ label: 'inclination', value: fmt.deg(incl) });
    if (sig !== null) rows.push({ label: 'TVD uncertainty (1σ)', value: `±${fmt.fixed(sig, 1)} m` });
    const why = unusedReason(w.well, w.md, w.zone, incl, sig);
    if (why) rows.push({ label: 'not used', value: why });
    if (marking.active) {
      const on = inRuns(marking.runsOf(w.well), w.md);
      rows.push({ label: 'marking', value: on ? 'marked here' : 'not marked here', color: on ? theme.mark : undefined });
    }
    return rows;
  }

  /** why the filter does not use this point (null = used, or outside the zones) */
  function unusedReason(well: string, md: number, zone: number, incl: number | null, sig: number | null): string | null {
    if (!shownWells.has(well)) return 'well not selected';
    if (!activeCodes.has(zone) || passes(well, md)) return null;
    const ex = intervals?.get(well)?.excluded.find((e) => md >= e.mdMin && md <= e.mdMax && !e.curves.length);
    if (ex) return ex.reason ? `excluded: ${ex.reason}` : 'excluded by hand';
    if (filter.maxInclination !== null && incl !== null && incl > filter.maxInclination) return `steeper than ${filter.maxInclination}°`;
    if (filter.maxTvdUncertainty !== null && sig !== null && sig > filter.maxTvdUncertainty)
      return `uncertainty above ${filter.maxTvdUncertainty} m`;
    return 'fails a cutoff';
  }

  function pickGrid(s: Scene3D, px: number, py: number) {
    const m = meshQ.data;
    const mesh = s.layer('grid')?.getObjectByName('gridShell');
    if (!m || !mesh || !grid) return null;
    const { width, height } = s.size;
    raycaster.setFromCamera(new THREE.Vector2((px / width) * 2 - 1, -(py / height) * 2 + 1), s.camera);
    const hit = raycaster.intersectObject(mesh, false)[0];
    if (!hit || hit.faceIndex == null) return null;
    const face = hit.faceIndex >> 1;
    const c = m.faceCell[face];
    const [ncol, nrow] = grid.dimensions;
    const i = (c % ncol) + 1, j = (Math.floor(c / ncol) % nrow) + 1, k = Math.floor(c / (ncol * nrow)) + 1;
    const gz = grid.zones.find((z) => k >= z.k0 && k <= z.k1);
    const rows: TipRow[] = [];
    if (m.values && gridProp) {
      const v = m.values[face];
      const label =
        gridProp.kind === 'discrete' ? (gridProp.codes.find((cc) => cc.code === Math.round(v))?.name ?? fmt.num(v)) : fmt.num(v);
      rows.push({
        label: gridProp.name,
        value: Number.isFinite(v) ? label : 'undefined',
        color: gridProp.kind === 'discrete' && Number.isFinite(v) ? gridCodeCss(Math.round(v)) : undefined,
        key: 'rect',
      });
    }
    rows.push({ label: 'TVDSS', value: fmt.depth(tvdssOf(frame, hit.point.z)) });
    if (gz) rows.push({ label: 'grid zone', value: gz.name });
    return { title: `Grid cell ${i}, ${j}, ${k}`, subtitle: 'I, J, K', rows };
  }

  // click a well -> highlight it everywhere (click on nothing clears)
  let downAt: { x: number; y: number } | null = null;
  function onDown(e: PointerEvent) {
    downAt = lasso ? null : { x: e.clientX, y: e.clientY };
  }
  function onUp(e: PointerEvent) {
    if (!downAt || Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 4) return;
    downAt = null;
    const s = scene;
    if (!s) return;
    const r = canvas!.getBoundingClientRect();
    const w = pickWell(s, e.clientX - r.left, e.clientY - r.top);
    ui.highlightedWell = w ? (ui.highlightedWell === w.well ? null : w.well) : null;
  }

  // ------------------------------------------------------ marking gestures
  /** the Mark tool is armed: a plain drag draws a lasso instead of orbiting */
  let markTool = $state(false);
  let lasso = $state.raw<{ pts: [number, number][]; mode: BrushMode; moved: boolean } | null>(null);
  /** paths a lasso can catch: the selected wells as drawn */
  let lassoPaths: { name: string; pieces: PathPiece[] }[] = [];
  const stagePoint = (e: PointerEvent): [number, number] => {
    const r = canvas!.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  };
  /**
   * Runs before the orbit controls see the event (capture phase on the stage): a Shift / Alt
   * drag, or any drag with the Mark tool, is a marking gesture and the camera stays put.
   */
  function onStageDown(e: PointerEvent) {
    if (e.button !== 0 || e.target !== canvas || !scene || !(markTool || e.shiftKey || e.altKey)) return;
    scene.controls.enabled = false;
    lasso = { pts: [stagePoint(e)], mode: markTool ? brushMode(e) : e.altKey ? 'subtract' : 'add', moved: false };
    tip = null;
    try {
      canvas!.setPointerCapture(e.pointerId);
    } catch {
      /* synthetic pointer */
    }
  }
  function onStageMove(e: PointerEvent) {
    if (!lasso) return;
    const p = stagePoint(e);
    const last = lasso.pts[lasso.pts.length - 1];
    const first = lasso.pts[0];
    const moved = lasso.moved || Math.hypot(p[0] - first[0], p[1] - first[1]) > 4;
    if (Math.hypot(p[0] - last[0], p[1] - last[1]) >= 2.5) lasso = { ...lasso, pts: [...lasso.pts, p], moved };
  }
  function onStageUp(e: PointerEvent) {
    const l = lasso;
    if (!l) return;
    lasso = null;
    const s = scene;
    if (!s) return;
    s.controls.enabled = true;
    if (!l.moved) {
      // a click: add / remove that well; empty space with the tool clears the picked wells
      const [px, py] = stagePoint(e);
      const w = pickWell(s, px, py);
      if (w) marking.toggleWell(w.well);
      else if (markTool) marking.setWells([]);
      return;
    }
    const poly = simplify(l.pts, 1.5, 200);
    if (poly.length < 3) return;
    const v = new THREE.Vector3();
    const caught = lassoPaths
      .filter((g) =>
        g.pieces.some((p) => {
          for (let i = 0; i < p.md.length; i++) {
            const q = s.project(v.set(sx(frame, p.x[i]), sy(frame, p.y[i]), sz(frame, p.tvdss[i])));
            if (q && pointInPolygon(q.x, q.y, poly)) return true;
          }
          return false;
        }),
      )
      .map((g) => g.name);
    marking.setWells(caught, l.mode);
  }

  // --------------------------------------------------------------- screenshot
  let exportMsg = $state<string | null>(null);
  function savePng() {
    const s = scene;
    if (!s || !canvas) return;
    s.renderNow();
    const out = document.createElement('canvas');
    out.width = canvas.width;
    out.height = canvas.height;
    const g = out.getContext('2d');
    if (!g) return;
    const k = canvas.width / Math.max(1, s.size.width);
    g.drawImage(canvas, 0, 0);
    g.scale(k, k);
    g.textBaseline = 'middle';
    const draw = (l: PlacedLabel, bold: boolean, color: string) => {
      g.font = `${bold ? 600 : 400} 12px ${theme.fontFamily}`;
      g.fillStyle = color;
      g.textAlign = 'center';
      g.strokeStyle = theme.surface;
      g.lineWidth = 3;
      g.lineJoin = 'round';
      g.strokeText(l.text + (l.more ? ` +${l.more}` : ''), l.x + l.w / 2, l.y + l.h / 2);
      g.fillText(l.text + (l.more ? ` +${l.more}` : ''), l.x + l.w / 2, l.y + l.h / 2);
    };
    for (const l of axisLabels.ticks) draw(l, false, theme.ink2);
    for (const l of axisLabels.titles) draw(l, true, theme.ink2);
    for (const l of wellLabels) {
      g.fillStyle = theme.surface;
      g.globalAlpha = 0.8;
      g.fillRect(l.x, l.y, l.w, l.h);
      g.globalAlpha = 1;
      draw(l, !!l.strong, theme.ink);
    }
    g.font = `400 11px ${theme.fontFamily}`;
    g.fillStyle = theme.ink2;
    g.textAlign = 'left';
    g.fillText(`${summary.name} · ${statusLine} · LogAtlas`, 12, s.size.height - 12);
    const name = `${summary.name.replace(/[^\w.-]+/g, '_')}-3d.png`;
    exportMsg = 'Saving…';
    call<{ path: string | null }>('export_file', {
      defaultName: name,
      dataBase64: out.toDataURL('image/png'),
      fileTypes: ['PNG images (*.png)'],
    })
      .then((r) => (exportMsg = r.path ? `Saved ${r.path}` : null))
      .catch((e) => (exportMsg = `Could not save: ${toApiError(e).message}`));
    setTimeout(() => (exportMsg = null), 6000);
  }

  // ------------------------------------------------------------------ legends
  const zoneLegend = $derived(
    prefs.colorMode === 'zone' || prefs.markers || prefs.surfaces
      ? (() => {
          const coloured = new Set(colouredZones());
          const items = filter.activeZones.filter((z) => coloured.has(z)).map((z) => ({ label: z, color: zoneCss(zoneCode.get(z)!) }));
          if (filter.activeZones.some((z) => !coloured.has(z)) || (prefs.colorMode === 'zone' && !zonesOnly))
            items.push({ label: prefs.colorMode === 'zone' ? 'Other / no zone' : 'Other zones', color: theme.other });
          return items;
        })()
      : [],
  );
  const pathLegend = $derived([
    ...(nDemoted
      ? [{ label: 'Not used by the filter', color: withAlpha(theme.other, 0.45), hint: fmt.plural(nDemoted, 'well') }]
      : []),
    ...(nOutsideZones
      ? [{ label: 'Hidden: outside the selected zones', color: 'transparent', hint: fmt.plural(nOutsideZones, 'well') }]
      : []),
    ...(uncertaintyStrips.length ? [{ label: '±1σ TVD uncertainty, ≥ 60° sections', color: withAlpha(theme.ink2, 0.4) }] : []),
    ...(marking.active ? [{ label: 'Marked (outlined, thicker); the rest recedes', color: theme.mark, hint: fmt.plural(nMarkedWells, 'well') }] : []),
  ]);
  const curveLegend = $derived(
    curveMode && curveInfo?.kind === 'discrete'
      ? curveInfo.codes.map((c) => ({ label: c.name, color: codeColor(curveInfo.name, c.code) }))
      : [],
  );
  const gridLegend = $derived(
    showGrid && gridProp?.kind === 'discrete' && meshQ.data?.property === gridProp.name
      ? gridProp.codes.map((c) => ({ label: c.name, color: gridCodeCss(c.code) }))
      : [],
  );


  const statusLine = $derived.by(() => {
    const parts = [fmt.plural(wellGeoms.length, 'well')];
    if (depthWindow) parts.push(`TVDSS ${fmt.range(depthWindow.top, depthWindow.base, 'm')}`);
    parts.push(`vertical ×${ve}`);
    return parts.join(' · ');
  });
  const firstLoad = $derived(traj.loading && !traj.data);
</script>

<div class="v3d">
  <div
    class="stage"
    use:resize={(s) => (stageSize = s)}
    role="presentation"
    onpointerdowncapture={onStageDown}
    onpointermovecapture={onStageMove}
    onpointerupcapture={onStageUp}
    onpointercancelcapture={() => { lasso = null; if (scene) scene.controls.enabled = true; }}
  >
    <canvas
      bind:this={canvas}
      class:pointer={!!hoverWell}
      class:marktool={markTool}
      onpointermove={onMove}
      onpointerleave={onLeave}
      onpointerdown={onDown}
      onpointerup={onUp}
      aria-label="3D scene of wells, zones and grid"
    ></canvas>

    {#if !glError}
      <div class="labels" aria-hidden="true">
        {#each axisLabels.titles as l (l.key)}
          <span class="axis-title" style:left="{l.x}px" style:top="{l.y}px" style:width="{l.w}px">{l.text}</span>
        {/each}
        {#each axisLabels.ticks as l (l.key)}
          <span class="tick num" style:left="{l.x}px" style:top="{l.y}px" style:width="{l.w}px">{l.text}</span>
        {/each}
        {#each wellLabels as l (l.key)}
          <span class="wl" class:strong={l.strong} class:hover={hoverWell === l.key} style:left="{l.x}px" style:top="{l.y}px">
            {l.text}{#if l.badge}<span class="badge" title={l.badge === 'H' ? 'Horizontal well' : 'High-angle well'}>{l.badge}</span>{/if}{#if l.more}<span class="more">+{l.more}</span>{/if}
          </span>
        {/each}
      </div>

      <div class="toolbar" role="toolbar" aria-label="Camera" bind:offsetWidth={tbW} bind:offsetHeight={tbH}>
        <button type="button" onclick={() => scene?.preset('home')} title="Perspective view from the south-west">Home</button>
        <button type="button" onclick={() => scene?.preset('top')} title="Map view, north up">Top</button>
        <button type="button" onclick={() => scene?.preset('south')} title="Look north from the south">South</button>
        <button type="button" onclick={() => scene?.preset('east')} title="Look west from the east">East</button>
        <button type="button" onclick={() => scene?.preset('fit')} title="Fit the content, keep the direction">Fit</button>
        <button
          type="button"
          onclick={lookAlong}
          disabled={!alongTarget}
          title={alongTarget ? `Look along ${alongTarget.name} from heel to toe` : 'Click a well first to look along it'}
        >Along well</button>
        <span class="sep"></span>
        <button
          type="button"
          class:armed={markTool}
          aria-pressed={markTool}
          onclick={() => (markTool = !markTool)}
          title={markTool
            ? 'Mark tool on: drag a lasso over wells or click one to mark it (Shift adds, Alt subtracts). Click to switch off.'
            : 'Mark tool: lasso or click wells to mark them in every view (or hold Shift and click / drag without the tool)'}
        >Mark</button>
        <span class="sep"></span>
        <IconButton icon="download" label="Save view as PNG" size="sm" onclick={savePng} />
        <IconButton icon="settings" label={prefs.panelOpen ? 'Hide 3D settings' : '3D settings (wells, zones, grid, view)'} size="sm"
          pressed={prefs.panelOpen} onclick={() => (prefs.panelOpen = !prefs.panelOpen)} data-v3d-settings />
      </div>

      <div class="status num" style:max-width="calc(100% - {tbW + 32}px)" bind:offsetWidth={stW} bind:offsetHeight={stH}>
        {#if softwareGl}<span class="glchip" title="WebGL runs on the CPU ({softwareGl}): no GPU in use, so the view draws at a lower resolution while the camera moves">Software 3D</span>{/if}
        {statusLine}
        {#if nNoPath > 0}<span class="warn"> · {fmt.plural(nNoPath, 'well')} without a path</span>{/if}
        {#if showGrid && meshQ.loading}<span> · loading grid…</span>{/if}
        {#if exportMsg}<span> · {exportMsg}</span>{/if}
      </div>

      <svg class="gizmo" viewBox="-44 -44 88 88" width="80" height="80" aria-label="Orientation">
        <circle r="40" class="gz-bg" />
        {#each [...gizmo].sort((a, b) => Number(a.front) - Number(b.front)) as a (a.key)}
          <line x1="0" y1="0" x2={a.dx * 22} y2={a.dy * 22} class="gz-{a.key}" class:back={!a.front} />
          {#if Math.hypot(a.dx, a.dy) > 0.3}
            <text x={a.dx * 30} y={a.dy * 30} dy="0.35em" class="gz-t gz-t-{a.key}" class:back={!a.front}>{a.key}</text>
          {/if}
        {/each}
      </svg>

      <div class="legends" bind:offsetWidth={lgW} bind:offsetHeight={lgH}>
        {#if curveMode && curveInfo}
          {#if curveInfo.kind === 'continuous'}
            {#if logDomain}
              <Colorbar
                domain={logDomain}
                interpolator={logInterp}
                label={sharedScale && gridProp ? `${curveInfo.name} logs · ${gridProp.name} grid` : `${curveInfo.name} logs`}
                unit={curveInfo.unit}
                scale={curveLog ? 'log' : 'linear'}
                length={200}
              />
            {:else if logQ.data}
              <span class="lg-note">No {curveInfo.name} samples pass the filter.</span>
            {/if}
          {:else if curveLegend.length}
            <Legend title={curveInfo.name} items={curveLegend} shape="line" />
          {/if}
          {#if logQ.data}
            <span class="lg-note num">
              n = {fmt.int(logQ.data.n)} samples in {fmt.plural(logQ.data.wells.length, 'well')}{curveInfo.kind === 'continuous' ? ' · colours span P2–P98' : ''}{logQ.data.wells.some((w) => w.md.length >= 2000) ? ' · display decimated' : ''}
            </span>
          {/if}
          {#if logQ.error}<ErrorNotice error={logQ.error} compact />{/if}
        {/if}
 {#if pathLegend.length}
          <Legend title="Paths" items={pathLegend} shape="line" />
        {/if}
        {#if zoneLegend.length}
          <Legend title="Zones" items={zoneLegend} shape={prefs.colorMode === 'zone' ? 'line' : 'dot'} />
        {/if}
        {#if showGrid && gridProp && meshQ.data?.property === gridProp.name}
          {#if gridProp.kind === 'continuous' && gridDomain && !sharedScale}
            <Colorbar domain={gridDomain} interpolator={gridInterp} label="{gridProp.name} grid" unit={gridProp.curve ? project.curve(gridProp.curve)?.unit : undefined} scale={gridLog ? 'log' : 'linear'} length={200} />
          {:else if gridLegend.length}
            <Legend title="{gridProp.name} grid" items={gridLegend} shape="rect" />
          {/if}
        {/if}
      </div>

      {#if lasso?.moved}
        <svg class="lasso" aria-hidden="true">
          <path d={polygonPath(lasso.pts)} class:out={lasso.mode === 'subtract'} />
        </svg>
      {/if}
      <Tooltip open={!!tip && !lasso} x={tip?.x} y={tip?.y} title={tip?.title} subtitle={tip?.subtitle} rows={tip?.rows ?? []} />
    {/if}

    {#if glError}
      <div class="cover">
        <EmptyState
          title="The 3D view needs WebGL"
          message="This window could not create a WebGL context ({glError}). Other views are unaffected; try updating the graphics driver or the webview runtime."
          icon="warning"
        />
      </div>
    {:else if contextLost}
      <div class="cover veil">
        <EmptyState title="Graphics context lost" message="The GPU reset the 3D view; it is being restored…" icon="refresh" />
      </div>
    {:else if traj.error}
      <div class="cover"><ErrorNotice error={traj.error} onretry={traj.refetch} /></div>
    {:else if traj.data && !wellGeoms.length && !gridZRange && !(showGrid && meshQ.loading)}
      <div class="cover">
        <EmptyState
          title={!filter.activeWells.length ? 'No wells selected' : nOutsideZones ? 'No well reaches the selected zones' : 'No well paths to show'}
          message={!filter.activeWells.length
            ? 'Select wells in the filter bar to see them in 3D.'
            : nOutsideZones
              ? `None of the ${fmt.plural(trajWells.length, 'selected well')} penetrates ${filter.activeZones.join(', ')}. Add zones, or show the depth window with context.`
              : 'None of the selected wells has a trajectory with coordinates. Select other wells in the filter.'}
          icon="well"
        />
      </div>
    {/if}
    <LoadingVeil show={firstLoad} label="Loading well paths" />
  </div>

  {#if prefs.panelOpen}
  <Panel
    {curveOptions}
    {curveName}
    {curveInfo}
    {gridCapable}
    gridDeclared={summary.gridDeclared}
    {grid}
    {gridProp}
    gridLoading={project.gridBusy}
    gridLoadError={project.gridError}
    onloadgrid={loadGrid}
    mesh={showGrid ? meshQ.data : undefined}
    meshError={meshQ.error}
    meshLoading={meshQ.loading}
    {surfaceNotes}
    surfaceItems={surfaceCandidates.map((z) => ({ value: z, color: zoneCss(zoneCode.get(z)!) }))}
    surfaceSelected={surfaceZones.map((c) => zoneName.get(c)!)}
    {autoVe}
    {ve}
    codeColor={gridCodeCss}
    {pathScope}
    {gridFollow}
  />
  {/if}
</div>

<style>
  .v3d {
    height: 100%;
    display: flex;
    min-height: 0;
  }
  .stage {
    position: relative;
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    background: var(--surface);
  }
  canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    display: block;
    outline: none;
    touch-action: none;
  }
  canvas.pointer {
    cursor: pointer;
  }
  canvas.marktool {
    cursor: crosshair;
  }
  .lasso {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }
  .lasso path {
    fill: var(--mark-wash);
    stroke: var(--mark);
    stroke-width: 1.25;
  }
  .lasso path.out {
    fill: color-mix(in srgb, var(--surface) 50%, transparent);
    stroke-dasharray: 4 3;
  }
  .toolbar button.armed:not(:global(.ibtn)) {
    background: var(--accent-wash);
    color: var(--accent-ink);
  }
  .labels {
    position: absolute;
    inset: 0;
    pointer-events: none;
    overflow: hidden;
    font-size: var(--fs-sm);
  }
  .tick,
  .axis-title {
    position: absolute;
    height: 16px;
    line-height: 16px;
    text-align: center;
    color: var(--ink-2);
    white-space: nowrap;
    /* readable where the label falls on a surface or the grid */
    text-shadow: 0 0 2px var(--surface), 0 0 2px var(--surface), 0 0 3px var(--surface), 0 0 4px var(--surface);
  }
  .axis-title {
    font-weight: 600;
  }
  .wl {
    position: absolute;
    height: 18px;
    line-height: 18px;
    padding: 0 6px;
    border-radius: 4px;
    white-space: nowrap;
    color: var(--ink);
    background: color-mix(in srgb, var(--surface) 78%, transparent);
  }
  .wl.strong {
    font-weight: 600;
    box-shadow: inset 0 0 0 1px var(--ink);
  }
  .wl.hover {
    box-shadow: inset 0 0 0 1px var(--axis);
  }
  .badge {
    margin-left: 5px;
    padding: 0 4px;
    border-radius: 3px;
    font-size: 10px;
    font-weight: 600;
    line-height: 14px;
    display: inline-block;
    vertical-align: 1px;
    color: var(--surface);
    background: var(--ink-2);
  }
  .more {
    margin-left: 4px;
    color: var(--ink-2);
  }
  .glchip {
    display: inline-block;
    margin-right: 6px;
    padding: 0 6px;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    color: var(--ink-2);
  }
  .toolbar {
    position: absolute;
    top: 10px;
    left: 10px;
    display: flex;
    align-items: center;
    gap: 2px;
    padding: 3px;
    border-radius: var(--radius);
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: var(--shadow-pop);
  }
  .toolbar button:not(:global(.ibtn)) {
    border: 0;
    background: none;
    color: var(--ink);
    font-size: var(--fs-sm);
    height: 24px;
    padding: 0 8px;
    border-radius: var(--radius-xs);
    cursor: pointer;
  }
  .toolbar button:disabled {
    color: var(--ink-3);
    cursor: default;
  }
  .toolbar button:not(:global(.ibtn)):not(:disabled):hover {
    background: var(--surface-hover);
  }
  .toolbar button:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .sep {
    width: 1px;
    height: 16px;
    background: var(--border);
    margin: 0 3px;
  }
  .status {
    position: absolute;
    top: 10px;
    right: 10px;
    padding: 4px 8px;
    border-radius: var(--radius-sm);
    background: color-mix(in srgb, var(--surface) 88%, transparent);
    font-size: var(--fs-sm);
    color: var(--ink-2);
    text-align: right;
    max-width: 50%;
    pointer-events: none;
  }
  .warn {
    color: var(--ink);
  }
  .gizmo {
    position: absolute;
    right: 10px;
    bottom: 10px;
    pointer-events: none;
  }
  .gz-bg {
    fill: color-mix(in srgb, var(--surface) 85%, transparent);
    stroke: var(--border);
  }
  .gizmo line {
    stroke: var(--ink-2);
    stroke-width: 1.5;
    stroke-linecap: round;
  }
  .gizmo line.gz-N {
    stroke: var(--ink);
    stroke-width: 2.5;
  }
  .gizmo .back {
    opacity: 0.45;
  }
  .gz-t {
    font-size: 10px;
    text-anchor: middle;
    fill: var(--ink-2);
  }
  .gz-t-N {
    fill: var(--ink);
    font-weight: 700;
    font-size: 11px;
  }
  .legends {
    position: absolute;
    left: 10px;
    bottom: 10px;
    max-width: min(560px, calc(100% - 120px));
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 8px 10px;
    border-radius: var(--radius);
    background: color-mix(in srgb, var(--surface) 88%, transparent);
    border: 1px solid var(--border);
  }
  .legends:empty {
    display: none;
  }
  .lg-note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .cover {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    padding: 24px;
  }
  .cover.veil {
    background: var(--veil);
  }
</style>
