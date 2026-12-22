<!--
  Map view: where the wells are, what one zone looks like across the field, and what a map
  of it looks like with honest uncertainty.

  Layout: slim control panel | full-height map canvas | results panel (surface model,
  cross-validation or trend statistics, per-well values, data spacing).
  Data: trajectories, zone_table (per-well zone values -> markers), interpolate_map /
  lateral_trend (surface under the wells), well_spacing, grid_summary / grid_layer /
  grid_outline when a 3D grid is loaded.

  Linked views: the shared marking (lib/state/marking.svelte.ts) is drawn along the paths and
  around the markers; Shift-clicking wells and lassoing an area here mark from the map (a lasso
  is a polygon over X, Y: the samples inside the area, so it can take part of a lateral).
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { ticks as d3ticks } from 'd3-array';
  import { call } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { Cutoff, Filter, Trajectories, WellsCurve } from '$lib/api/types';
  import type { FilterIntervals } from '$lib/api/types.quality';
  import type { MarkClause } from '$lib/api/types.marking';
  import { quality, WELL_TYPES } from '$lib/state/quality.svelte';
  import type { ZoneTableResult } from '$lib/api/types.stats';
  import type { InterpolateMapResult, LateralTrendResult, WellSpacingResult } from '$lib/api/types.spatial';
  import type { GridLayer, GridOutline, GridSummary } from '$lib/api/types.grid';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { marking, MAP_KEY, WELLS_KEY, type BrushMode } from '$lib/state/marking.svelte';
  import { maskByRuns, mergeRuns } from '$lib/link/runs';
  import { chartTheme, codeColorIn, diverging, propertyScale, sequential, zoneColor, colouredZones } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { resize } from '$lib/charts/resize';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import MapCanvas, { type Contour, type GridCells, type Hit, type Lateral, type MarkArea, type Marker, type TipContent, type TrajectoryPath } from './MapCanvas.svelte';
  import MapPicks from './MapPicks.svelte';
  import ControlPanel from './ControlPanel.svelte';
  import InterpolationCards from './InterpolationCards.svelte';
  import TrendCard from './TrendCard.svelte';
  import WellValuesCard from './WellValuesCard.svelte';
  import SpacingCard from './SpacingCard.svelte';
  import Warnings from './Warnings.svelte';
  import { settings } from './mapState.svelte';
  import { sv } from '$views/spatial/state.svelte';
  import { buildRaster, contourSegments, sampleGrid, type Raster } from './geo';
  import { formatValue, rowValue, variableDef, variableTitle, variableUnit, type WellValue } from './variables';

  settings.ensureDefaults();
  $effect(() => {
    void project.generation;
    settings.ensureDefaults();
  });
  // UX-04: the Map and Spatial analysis look at the same curve and zone (each opens on the other's last choice)
  untrack(() => {
    const sm = project.summary!;
    if (sv.zone && sm.zones.some((z) => z.name === sv.zone)) settings.zone = sv.zone;
    if (sv.curve && project.curve(sv.curve)?.kind === 'continuous') settings.curve = sv.curve;
  });
  $effect(() => {
    const z = settings.zone;
    const c = settings.curve;
    untrack(() => {
      if (z) sv.zone = z;
      if (c) sv.curve = c;
    });
  });

  const s = $derived(project.summary!);
  /** local origin: coordinates are drawn relative to it (UTM northings overflow float32) */
  const origin = $derived<[number, number]>([
    Math.round((s.bounds.xmin + s.bounds.xmax) / 2000) * 1000,
    Math.round((s.bounds.ymin + s.bounds.ymax) / 2000) * 1000,
  ]);

  // ------------------------------------------------------------ zone display modes
  /** the global zone filter is narrower than "all zones" */
  const zonesNarrow = $derived(filter.activeZones.length < s.zones.length);
  const zonesOnly = $derived(zonesNarrow && (settings.zonesOnly ?? true));
  const wellheads = $derived(settings.wellheads ?? !zonesOnly);
  /** the mapped zone left the global selection: follow it, and say so */
  let zoneSwitchNote = $state<string | null>(null);
  $effect(() => {
    const active = filter.activeZones;
    const cur = settings.zone;
    if (!filter.zones || !active.length || !cur || active.includes(cur)) return;
    const primary = project.primaryZone;
    const next = primary && active.includes(primary) ? primary : active[0];
    untrack(() => {
      settings.zone = next;
      zoneSwitchNote = `${cur} is no longer in the zone selection: now mapping ${next}.`;
    });
  });
  $effect(() => {
    if (!zoneSwitchNote) return;
    const t = setTimeout(() => (zoneSwitchNote = null), 6000);
    return () => clearTimeout(t);
  });

  // ------------------------------------------------------------ request inputs
  const def = $derived(variableDef(settings.variable));
  const curveInfo = $derived(def.curve ? project.curve(settings.curve) : undefined);
  /** the derived geometry curves: their cutoffs are data-quality rules, never a net definition */
  const GEOMETRY = new Set(['INCL', 'TVDUNC']);
  const allCuts = $derived(filter.value.cutoffs ?? []);
  const qualityCuts = $derived(allCuts.filter((c) => GEOMETRY.has(c.curve)));
  const globalCuts = $derived(allCuts.filter((c) => !GEOMETRY.has(c.curve)));
  const localNet = $derived<Cutoff[]>(
    settings.netLocal
      .filter((c) => c.curve && (Number.isFinite(c.min ?? NaN) || Number.isFinite(c.max ?? NaN)))
      .map((c) => ({ curve: c.curve, ...(c.min != null ? { min: c.min } : {}), ...(c.max != null ? { max: c.max } : {}) })),
  );
  /** net definition: the global cutoffs (then they are not also a sample filter), else the local editor */
  const net = $derived<Cutoff[] | null>(def.net ? (globalCuts.length ? globalCuts : localNet) : null);
  const baseFilter = $derived.by<Filter>(() => {
    const f: Filter = { ...filter.value };
    if (def.net && globalCuts.length) {
      // the property cutoffs define net; the data-quality limits stay a sample filter
      if (qualityCuts.length) f.cutoffs = qualityCuts;
      else delete f.cutoffs;
    }
    return f;
  });
  const netMissing = $derived(def.net && !net?.length);
  const ready = $derived(!!settings.zone && (!def.curve || !!settings.curve) && !netMissing);
  const common = $derived(
    ready
      ? {
          variable: settings.variable,
          zone: settings.zone,
          curve: def.curve ? settings.curve : null,
          filter: baseFilter,
          ...(net?.length ? { net } : {}),
        }
      : null,
  );

  // ------------------------------------------------------------------- queries
  const traj = createQuery<Trajectories>(() => ({ method: 'trajectories', params: { maxPointsPerWell: 800 } }));
  const zt = createQuery<ZoneTableResult>(() =>
    settings.zone
      ? {
          method: 'zone_table',
          params: {
            ...(settings.curve ? { curves: [settings.curve] } : {}),
            filter: { ...baseFilter, zones: [settings.zone] },
            ...(net?.length ? { net } : {}),
          },
        }
      : null,
  );

  // data quality: which parts of each path pass the filter
  const qualityActive = $derived(!!allCuts.length || (filter.applyExclusions && quality.exclusions.length > 0));
  /** pass runs inside the filter's zones (for drawing used / excluded path parts) */
  const intervals = createQuery<FilterIntervals>(() =>
    qualityActive && filter.activeWells.length
      ? { method: 'filter_intervals', params: { filter: filter.value, wells: filter.activeWells } }
      : null,
  );
  /** pass runs inside the mapped zone (for "x of y m excluded" in the tooltip) */
  const zoneIntervals = createQuery<FilterIntervals>(() =>
    qualityActive && settings.zone && filter.activeWells.length
      ? { method: 'filter_intervals', params: { filter: { ...baseFilter, zones: [settings.zone] }, wells: filter.activeWells } }
      : null,
  );
  /** zone geometry along the path, ignoring cutoffs: inclination and position uncertainty in the zone */
  const ztGeom = createQuery<ZoneTableResult>(() => {
    if (!settings.zone || !project.curve('INCL')) return null;
    const f: Filter = { ...baseFilter, zones: [settings.zone] };
    delete f.cutoffs;
    return { method: 'zone_table', params: { curves: ['INCL', ...(project.curve('TVDUNC') ? ['TVDUNC'] : [])], filter: f } };
  });
  const geomByWell = $derived(new Map((ztGeom.data?.rows ?? []).filter((r) => r.zone === settings.zone).map((r) => [r.well, r])));
  /** along-hole curve values inside the mapped zone (samples passing the filter) */
  const alongHole = createQuery<WellsCurve>(() =>
    settings.colourLaterals && def.curve && settings.curve && settings.zone
      ? { method: 'wells_curve', params: { curve: settings.curve, filter: { ...baseFilter, zones: [settings.zone] } } }
      : null,
  );

  // --------------------------------------------------------------- well values
  /** the active rules that remove samples, in a few words (named where they empty a well, UX-16) */
  const rules = $derived.by(() => {
    const out: string[] = [];
    if (filter.maxInclination != null) out.push(`incl. ≤ ${fmt.deg(filter.maxInclination)}`);
    if (filter.maxTvdUncertainty != null) out.push(`TVDUNC ≤ ${fmt.num(filter.maxTvdUncertainty)} m`);
    for (const c of baseFilter.cutoffs ?? []) {
      if (GEOMETRY.has(c.curve)) continue;
      if (c.min != null) out.push(`${c.curve} ≥ ${fmt.num(c.min)}`);
      if (c.max != null) out.push(`${c.curve} ≤ ${fmt.num(c.max)}`);
    }
    if (filter.applyExclusions && quality.exclusions.length) out.push('exclusions');
    return out.length ? out.join(', ') : null;
  });
  /** wells without a surface location cannot be placed (own data without wellheads, UX-26) */
  const unlocated = $derived(s.wells.filter((w) => w.x == null || w.y == null || !Number.isFinite(w.x) || !Number.isFinite(w.y)).map((w) => w.name));
  const wellValues = $derived<WellValue[]>(
    zt.data
      ? zt.data.rows
          .filter((r) => r.zone === settings.zone)
          .map((r) => rowValue(r, settings.variable, settings.curve, rules))
      : [],
  );
  const valueByWell = $derived(new Map(wellValues.map((v) => [v.well, v])));
  /** values that can be drawn and mapped: wells with a location */
  const valued = $derived(wellValues.filter((v) => v.value != null && Number.isFinite(v.x) && Number.isFinite(v.y)));
  const valuedCount = $derived(valued.length);

  /** a surface from fewer wells is not a map: the request is not even sent (counted from zone_table) */
  const MIN_WELLS = 3;
  const tooFew = $derived(!!zt?.data && !zt.loading && valuedCount < MIN_WELLS);

  const manualModel = $derived(
    settings.algorithm === 'kriging' && settings.variogramMode === 'manual' && settings.model.sill != null && settings.model.range != null
      ? { type: settings.model.type, nugget: settings.model.nugget ?? 0, sill: settings.model.sill, range: settings.model.range, ...(settings.model.ratio != null ? { azimuth: settings.model.azimuth ?? 0, ratio: settings.model.ratio } : {}) }
      : null,
  );
  /** orientation of the last map grid (plain variable, deliberately not reactive) */
  let surfWide = true;
  const surf = createQuery<InterpolateMapResult>(() => {
    if (settings.background !== 'interp' || !common || tooFew) return null;
    const a = settings.algorithm;
    // resolution = cells along the longer side (the backend default is 100)
    const grid = settings.resolution === 100 ? undefined : surfWide ? { nx: settings.resolution } : { ny: settings.resolution };
    return {
      method: 'interpolate_map',
      params: {
        ...common,
        algorithm: a,
        ...(grid ? { grid } : {}),
        ...(manualModel ? { model: manualModel } : {}),
        ...(a === 'idw' ? { power: settings.power || 2 } : {}),
        ...(a === 'kriging' ? { trendOrder: settings.trendOrder } : a === 'trend' ? { trendOrder: settings.trendOrder === 2 ? 2 : 1 } : {}),
        ...(settings.maxDistance ? { maxDistance: settings.maxDistance } : {}),
        ...(settings.clip ? { clip: true } : {}),
        ...(a === 'kriging' && settings.calibrateStd ? { calibrateStd: true } : {}),
      },
    };
  });
  $effect(() => {
    if (surf.data) surfWide = surf.data.grid.nx >= surf.data.grid.ny;
  });
  const trend = createQuery<LateralTrendResult>(() =>
    settings.background === 'trend' && common && !tooFew
      ? { method: 'lateral_trend', params: { ...common, order: settings.trendSurfaceOrder, nPermutations: 499 } }
      : null,
  );
  const spacing = createQuery<WellSpacingResult>(() =>
    settings.zone ? { method: 'well_spacing', params: { zone: settings.zone, filter: filter.value } } : null,
  );

  // grid (only when loaded)
  const gridCapable = $derived(!!project.info?.capabilities.grid);
  // re-read when the project's grid changes (loaded in the background after opening, UX-10)
  const gridSum = createQuery<GridSummary | null>(() => (gridCapable ? { method: 'grid_summary' } : null));
  let seenGrid = untrack(() => project.summary?.grid?.name ?? null);
  $effect(() => {
    const g = project.summary?.grid?.name ?? null;
    if (g === seenGrid) return;
    seenGrid = g;
    untrack(() => gridSum.refetch());
  });
  const grid = $derived(gridCapable && project.summary?.grid ? (gridSum.data ?? null) : null);
  // the grid background's property: the first one until the user picks (the settings column is
  // usually closed, so the default is chosen here)
  $effect(() => {
    if (grid && !settings.gridProperty && grid.properties.length) settings.gridProperty = grid.properties[0].name;
  });
  /** grid zones matching the global zone filter, aggregated as one K range (spans any gap between them) */
  const gridFilterZones = $derived((grid?.zones ?? []).filter((z) => filter.activeZones.includes(z.name)));
  const gridFilterRange = $derived<[number, number] | null>(
    gridFilterZones.length ? [Math.min(...gridFilterZones.map((z) => z.k0)), Math.max(...gridFilterZones.map((z) => z.k1))] : null,
  );
  const gridLayer = createQuery<GridLayer>(() =>
    settings.background === 'grid' && grid
      ? {
          method: 'grid_layer',
          params: {
            stat: settings.gridStat,
            ...(settings.gridStat === 'mean' && settings.gridProperty ? { property: settings.gridProperty } : {}),
            ...(settings.gridFilterZones && gridFilterRange
              ? { kRange: gridFilterRange }
              : settings.gridZone ? { zone: settings.gridZone } : settings.gridK != null ? { k: Number(settings.gridK) } : {}),
          },
        }
      : null,
  );
  const gridOutline = createQuery<GridOutline>(() => (grid && settings.showGridOutline ? { method: 'grid_outline', params: {} } : null));
  $effect(() => {
    if (settings.background === 'grid' && !grid && !gridSum.loading) settings.background = 'interp';
  });

  // a different project: refetch the parameterless queries
  let seenGeneration = project.generation;
  $effect(() => {
    const g = project.generation;
    if (g === seenGeneration) return;
    seenGeneration = g;
    untrack(() => {
      traj.refetch();
      gridSum.refetch();
    });
  });

  // ------------------------------------------------------------- colour scale
  const unit = $derived(variableUnit(settings.variable, curveInfo));
  /** grid stat comparable with the mapped well variable -> markers share the grid's scale */
  const gridComparable = $derived.by(() => {
    const L = gridLayer.data;
    if (!L) return false;
    if (L.stat === 'isochore') return settings.variable === 'thickness';
    if (L.stat === 'top') return settings.variable === 'top_depth';
    const p = grid?.properties.find((pp) => pp.name === L.property);
    return L.kind === 'continuous' && settings.variable === 'mean' && !!p?.curve && p.curve === settings.curve;
  });
  const bg = $derived(settings.background);

  function finiteRange(a: ArrayLike<number>): [number, number] | null {
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = 0; i < a.length; i++) {
      const v = a[i];
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    return lo <= hi ? [lo, hi] : null;
  }

  /** P2-P98 of the along-hole values painted on the paths (they share the colour scale) */
  const showAlongHole = $derived(settings.colourLaterals && def.curve && !!alongHole.data && !(bg === 'trend' && settings.markerMode === 'residual'));
  const alongHoleRange = $derived.by<[number, number] | null>(() => {
    if (!showAlongHole || !alongHole.data) return null;
    const all: number[] = [];
    for (const w of alongHole.data.wells) for (const v of w.value) if (Number.isFinite(v)) all.push(v);
    if (all.length < 2) return null;
    all.sort((a, b) => a - b);
    return [all[Math.floor(all.length * 0.02)], all[Math.min(all.length - 1, Math.floor(all.length * 0.98))]];
  });
  const logScale = $derived(
    curveInfo?.scale === 'log' && ['mean', 'mean_net', 'min', 'max'].includes(settings.variable) && valued.every((v) => v.value! > 0),
  );
  const domain = $derived.by<[number, number] | null>(() => {
    const vals: number[] = [];
    const add = (r: [number, number] | null | undefined) => r && vals.push(r[0], r[1]);
    const markersOnScale = bg !== 'grid' || gridComparable;
    if (markersOnScale) for (const v of valued) vals.push(v.value!);
    if (markersOnScale && alongHoleRange) add(alongHoleRange);
    if (bg === 'interp' && surf.data) add(finiteRange(surf.data.estimate));
    if (bg === 'trend' && trend.data) add(finiteRange(trend.data.surface));
    if (bg === 'grid' && gridLayer.data?.kind === 'continuous') {
      const [a, b] = gridLayer.data.valueRange;
      if (a != null && b != null) vals.push(a, b);
    }
    const ok = vals.filter((v) => Number.isFinite(v) && (!logScale || v > 0));
    if (!ok.length) return null;
    let lo = Math.min(...ok);
    let hi = Math.max(...ok);
    if (lo === hi) {
      const d = Math.abs(lo) * 0.05 || 1;
      lo -= logScale ? 0 : d;
      hi += d;
    }
    return [lo, hi];
  });
  const toT = $derived.by(() => {
    const d = domain;
    if (!d) return (_v: number) => 0.5;
    if (logScale) {
      const a = Math.log10(d[0]);
      const b = Math.log10(d[1]);
      return (v: number) => (Math.log10(v) - a) / (b - a || 1);
    }
    return (v: number) => (v - d[0]) / (d[1] - d[0] || 1);
  });

  // ---------------------------------------------------------------- surfaces
  const surfShow = $derived(bg === 'interp' && settings.algorithm === 'kriging' && surf.data?.std ? settings.show : 'estimate');
  const stdRange = $derived(surf.data?.std ? finiteRange(surf.data.std) : null);
  const gridKey = $derived(
    gridLayer.data?.stat === 'top' ? 'depth' : gridLayer.data?.stat === 'isochore' ? null : (grid?.properties.find((p) => p.name === gridLayer.data?.property)?.curve ?? gridLayer.data?.property ?? null),
  );
  /** the colour map of what the map shows: the curve's own (porosity, Sw, ...), N/G's, or the plain ramp (thickness) */
  const mapScale = $derived(
    propertyScale(
      bg === 'grid' && gridLayer.data && !gridComparable ? gridKey : def.curve ? settings.curve : settings.variable === 'ntg' ? 'ntg' : /_depth$/.test(settings.variable) ? 'depth' : null,
    ),
  );
  /** the field drawn as the background raster, with its colour mapping */
  const field = $derived.by(() => {
    if (bg === 'interp' && surf.data) {
      const d = surf.data;
      if (surfShow === 'std' && d.std && stdRange) {
        const mx = stdRange[1] || 1;
        return { values: d.std, grid: d.grid, interp: sequential('orange'), toT: (v: number) => v / mx, lo: 0, hi: mx, isStd: true };
      }
      return { values: d.estimate, grid: d.grid, interp: mapScale, toT, lo: domain?.[0] ?? 0, hi: domain?.[1] ?? 1, isStd: false };
    }
    if (bg === 'trend' && trend.data) {
      const d = trend.data;
      return { values: d.surface, grid: d.grid, interp: mapScale, toT, lo: domain?.[0] ?? 0, hi: domain?.[1] ?? 1, isStd: false };
    }
    return null;
  });
  /** contour levels / band edges inside the field's own range */
  const levels = $derived.by(() => {
    if (!field) return [];
    const r = finiteRange(field.values);
    if (!r || r[0] === r[1]) return [];
    return d3ticks(r[0], r[1], 7).filter((v) => v > r[0] && v < r[1]);
  });
  const raster = $derived.by<Raster | null>(() => {
    if (!field) return null;
    let alpha: Float32Array | null = null;
    if (surfShow === 'faded' && surf.data?.std && stdRange) {
      const sd = surf.data.std;
      const mx = stdRange[1] || 1;
      alpha = new Float32Array(sd.length);
      for (let i = 0; i < sd.length; i++) alpha[i] = Number.isFinite(sd[i]) ? 1 - 0.85 * Math.min(1, sd[i] / mx) : 1;
    }
    return buildRaster(field.values, field.grid, origin, field.interp, field.toT, {
      bands: settings.banded && levels.length > 1 ? levels : null,
      alpha,
    });
  });
  /** compact value text for colour-bar ticks, contour and marker labels (N/G in whole-ish percent) */
  const shortFmt = (v: number) => (settings.variable === 'ntg' && !field?.isStd ? `${+(v * 100).toFixed(1)}%` : fmt.num(v));
  const contours = $derived.by<Contour[]>(() => {
    if (!field || !settings.contours) return [];
    return levels.map((level) => ({ level, segs: contourSegments(field.values, field.grid, origin, level), label: shortFmt(level) }));
  });

  // grid layer as coloured cell polygons (batched into colour bins)
  const GRID_BINS = 48;
  const gridCells = $derived.by<GridCells | null>(() => {
    const L = gridLayer.data;
    if (bg !== 'grid' || !L || !L.n) return null;
    const ox = L.origin[0] - origin[0];
    const oy = L.origin[1] - origin[1];
    const quads = new Float32Array(L.quads.length);
    for (let i = 0; i < quads.length; i += 2) {
      quads[i] = L.quads[i] + ox;
      quads[i + 1] = L.quads[i + 1] + oy;
    }
    const color = new Uint8Array(L.n);
    let palette: string[];
    if (L.kind === 'discrete') {
      const codes = L.codes.map((c) => c.code);
      palette = codes.map((c) => codeColorIn(L.codes, c));
      for (let i = 0; i < L.n; i++) {
        const k = codes.indexOf(L.values[i]);
        color[i] = k < 0 ? 255 : k;
      }
    } else {
      const seq = mapScale;
      palette = Array.from({ length: GRID_BINS }, (_, b) => seq((b + 0.5) / GRID_BINS));
      for (let i = 0; i < L.n; i++) {
        const v = L.values[i];
        color[i] = Number.isFinite(v) ? Math.max(0, Math.min(GRID_BINS - 1, Math.floor(toT(v) * GRID_BINS))) : 255;
      }
    }
    return { quads, color, palette };
  });
  const gridRings = $derived(gridOutline.data?.rings ?? []);

  // ---------------------------------------------------------------- markers
  const residualMode = $derived(bg === 'trend' && settings.markerMode === 'residual' && !!trend.data);
  const residuals = $derived(new Map((trend.data?.wells ?? []).map((w) => [w.well, w])));
  const maxAbsResidual = $derived(Math.max(1e-12, ...(trend.data?.wells ?? []).map((w) => Math.abs(w.residual))));
  /** signed residual with decimals matched to the largest residual (no exponent notation) */
  function residualText(r: number): string {
    if (settings.variable === 'ntg') return `${r > 0 ? '+' : ''}${+(r * 100).toFixed(1)}%`;
    const dec = Math.max(0, Math.min(6, 1 - Math.floor(Math.log10(maxAbsResidual))));
    return `${r > 0 ? '+' : ''}${r.toFixed(dec)}`;
  }
  const markersNeutral = $derived(bg === 'grid' && !!gridLayer.data && !gridComparable);
  const markers = $derived.by<Marker[]>(() => {
    const t = chartTheme();
    const seq = mapScale;
    const div = diverging();
    return wellValues.filter((v) => Number.isFinite(v.x) && Number.isFinite(v.y)).map((v) => {
      let fill: string | null = null;
      let text: string | null = null;
      if (v.value != null) {
        if (residualMode) {
          const r = residuals.get(v.well);
          fill = r ? div(0.5 + r.residual / (2 * maxAbsResidual)) : null;
          text = r ? residualText(r.residual) : null;
        } else {
          fill = markersNeutral ? t.ink2 : seq(toT(v.value));
          text = shortFmt(v.value);
        }
      }
      return { well: v.well, x: v.x - origin[0], y: v.y - origin[1], fill, text: settings.valueLabels ? text : null };
    });
  });

  // ------------------------------------------------------------ base layers
  const trajectories = $derived<TrajectoryPath[]>(
    (traj.data?.wells ?? []).map((w) => {
      const x = new Float64Array(w.x.length);
      const y = new Float64Array(w.y.length);
      for (let i = 0; i < x.length; i++) {
        x[i] = w.x[i] - origin[0];
        y[i] = w.y[i] - origin[1];
      }
      // runs closer than a couple of metres cannot be told apart on a map: merge them
      const mark = marking.active ? mergeRuns(marking.runsOf(w.name), 2) : null;
      return { name: w.name, x, y, zone: w.zone, md: w.md, pass: passByWell?.get(w.name) ?? null, mark: mark?.length ? mark : null };
    }),
  );

  // ------------------------------------------------------------ linked views: the marking
  /** marked share of each well's samples in the filter (ring gauges) */
  const markShare = $derived(
    marking.active && marking.intervals ? new Map(marking.intervals.wells.map((w) => [w.name, w.nPass ? w.nMarked / w.nPass : 0])) : null,
  );
  /** lassos drawn on the map that are part of the marking */
  const markAreas = $derived.by<MarkArea[]>(() => {
    const g = marking.group(MAP_KEY);
    const area = (c: MarkClause, kind: 'in' | 'out'): MarkArea[] =>
      c.kind === 'polygon' ? [{ kind, points: c.points.map(([x, y]) => [x - origin[0], y - origin[1]] as [number, number]) }] : [];
    const own = g ? [...g.include.flatMap((c) => area(c, 'in')), ...g.exclude.flatMap((c) => area(c, 'out'))] : [];
    // a "Keep only" / "Exclude" rule pointed at in the filter bar: its map areas (UX-27)
    const rule = marking.previewRule?.marking.groups.find((gg) => gg.key === MAP_KEY);
    const preview = rule ? [...rule.include.flatMap((c) => area(c, marking.previewRule!.mode === 'keep' ? 'in' : 'out'))] : [];
    return [...own, ...preview];
  });
  function onLasso(points: [number, number][], mode: BrushMode) {
    // whole metres are plenty for a hand-drawn outline
    const pts = points.map(([x, y]) => [Math.round(x + origin[0]), Math.round(y + origin[1])] as [number, number]);
    marking.brush(MAP_KEY, { kind: 'polygon', x: 'X', y: 'Y', points: pts }, mode);
  }
  function clearMapMarks() {
    marking.clearGroup(MAP_KEY);
    marking.clearGroup(WELLS_KEY);
  }
  /** pass runs per well when a data-quality / cutoff rule is active; null = everything is used */
  const passByWell = $derived(
    qualityActive && intervals.data ? new Map(intervals.data.wells.map((w) => [w.name, w.pass])) : null,
  );
  const anyExcluded = $derived(!!intervals.data && qualityActive && intervals.data.nPass < intervals.data.nTotal);
  /** curve values along the zone part of each path, coloured on the shared scale */
  const laterals = $derived.by<Lateral[]>(() => {
    if (!showAlongHole || !alongHole.data || markersNeutral) return [];
    const seq = mapScale;
    return alongHole.data.wells
      .filter((w) => activeWells.has(w.name) && w.md.length > 1)
      .map((w) => {
        const n = w.md.length;
        const x = new Float64Array(n);
        const y = new Float64Array(n);
        const color: string[] = new Array(n);
        const steps: number[] = [];
        for (let i = 0; i < n; i++) {
          x[i] = w.x[i] - origin[0];
          y[i] = w.y[i] - origin[1];
          color[i] = Number.isFinite(w.value[i]) ? seq(toT(w.value[i])) : '';
          if (i) steps.push(w.md[i] - w.md[i - 1]);
        }
        steps.sort((a, b) => a - b);
        // a gap of several sample steps (excluded / missing samples) breaks the painted path
        const maxGap = Math.max(1, 4 * (steps[Math.floor(steps.length / 2)] ?? 1));
        return { name: w.name, x, y, md: w.md, color, maxGap, mark: marking.active ? maskByRuns(w.md, marking.runsOf(w.name)) : null };
      });
  });
  const activeWells = $derived(new Set(filter.activeWells));
  const zoneCodes = $derived(new Set(filter.activeZones.map((z) => project.zone(z)?.code ?? -99)));
  /** where each active well first enters the selected zones (local coords) */
  const entries = $derived.by(() => {
    const out = new Map<string, { x: number; y: number }>();
    for (const t of trajectories) {
      if (!activeWells.has(t.name)) continue;
      for (let i = 0; i < t.zone.length; i++) {
        if (zoneCodes.has(t.zone[i])) {
          out.set(t.name, { x: t.x[i], y: t.y[i] });
          break;
        }
      }
    }
    return out;
  });
  /** zones-only mode: wells that never enter a selected zone are hidden */
  const hiddenWells = $derived(
    zonesOnly ? filter.activeWells.filter((w) => !entries.has(w) && !valueByWell.has(w)) : [],
  );
  const shownTrajectories = $derived(
    zonesOnly ? trajectories.filter((t) => entries.has(t.name) || valueByWell.has(t.name)) : trajectories,
  );
  /** surface locations of the wells in scope (wellheads / platform slots) */
  const heads = $derived(
    wellheads ? trajectories.filter((t) => activeWells.has(t.name) && t.x.length).map((t) => ({ well: t.name, x: t.x[0], y: t.y[0] })) : [],
  );
  /**
   * What "fit" shows: the wells that carry a value in the mapped zone, with a margin about the
   * size of the interpolation padding; with fewer than two such wells, the whole project
   * (wells and outlines). Taken once per (project, zone) - later data updates never move the
   * view under the user.
   */
  function dataExtent() {
    let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
    const add = (x: number, y: number) => {
      if (!Number.isFinite(x) || !Number.isFinite(y)) return;
      xmin = Math.min(xmin, x);
      xmax = Math.max(xmax, x);
      ymin = Math.min(ymin, y);
      ymax = Math.max(ymax, y);
    };
    for (const v of valued) add(v.x, v.y);
    const withValue = new Set(valued.map((v) => v.well));
    if (zonesOnly || withValue.size >= 2) {
      // the zone part of the paths; with two or more wells carrying a value only theirs (Volve: the
      // 7 logged wells, not the 26 picks-only wellbores around them)
      for (const t of trajectories) {
        if (!activeWells.has(t.name) || (withValue.size >= 2 && !withValue.has(t.name))) continue;
        for (let i = 0; i < t.zone.length; i++) if (zoneCodes.has(t.zone[i])) add(t.x[i] + origin[0], t.y[i] + origin[1]);
      }
    }
    if ((valued.length >= 2 || zonesOnly) && xmin < xmax) {
      const m = Math.max(xmax - xmin, ymax - ymin) * 0.15 + 200;
      xmin -= m; xmax += m; ymin -= m; ymax += m;
    } else {
      const b = s.bounds;
      add(b.xmin, b.ymin);
      add(b.xmax, b.ymax);
      for (const pl of s.polylines) for (let i = 0; i < pl.x.length; i++) add(pl.x[i], pl.y[i]);
    }
    return minSpan({ xmin: xmin - origin[0], xmax: xmax - origin[0], ymin: ymin - origin[1], ymax: ymax - origin[1] });
  }
  /** at least 1 km across (one located well, or wells at one spot): never a frame of "0 m / 1 m" */
  function minSpan(e: { xmin: number; xmax: number; ymin: number; ymax: number }) {
    if (!Number.isFinite(e.xmin) || !Number.isFinite(e.ymin)) return { xmin: -500, xmax: 500, ymin: -500, ymax: 500 };
    const MIN = 1000;
    const cx = (e.xmin + e.xmax) / 2, cy = (e.ymin + e.ymax) / 2;
    const hx = Math.max(MIN, e.xmax - e.xmin) / 2, hy = Math.max(MIN, e.ymax - e.ymin) / 2;
    return { xmin: cx - hx, xmax: cx + hx, ymin: cy - hy, ymax: cy + hy };
  }
  /** every well and outline of the project: the second "fit" */
  function allExtent() {
    const b = s.bounds;
    let xmin = b.xmin, xmax = b.xmax, ymin = b.ymin, ymax = b.ymax;
    for (const t of trajectories) for (let i = 0; i < t.x.length; i++) {
      if (!Number.isFinite(t.x[i]) || !Number.isFinite(t.y[i])) continue;
      xmin = Math.min(xmin, t.x[i] + origin[0]); xmax = Math.max(xmax, t.x[i] + origin[0]);
      ymin = Math.min(ymin, t.y[i] + origin[1]); ymax = Math.max(ymax, t.y[i] + origin[1]);
    }
    return minSpan({ xmin: xmin - origin[0], xmax: xmax - origin[0], ymin: ymin - origin[1], ymax: ymax - origin[1] });
  }
  let dataFit = $state(untrack(dataExtent));
  let fitAll = $state(false);
  const extent = $derived(fitAll ? allExtent() : dataFit);
  let extentKey = '';
  $effect(() => {
    const key = `${project.generation}|${settings.zone}|${zonesOnly ? filter.activeZones.join(',') : 'all'}`;
    if (!traj.data) return;
    if (key === extentKey || !zt.data || zt.loading) return;
    extentKey = key;
    untrack(() => {
      fitAll = false;
      dataFit = dataExtent();
    });
  });
  const arrow = $derived.by(() => {
    const d = trend.data;
    if (bg !== 'trend' || !d?.gradient) return null;
    const u = settings.variable === 'ntg' ? '/km' : `${unit ? ' ' + unit : ''}/km`;
    return { x: d.centre.x - origin[0], y: d.centre.y - origin[1], azimuth: d.gradient.azimuth, label: `+${fmt.num(d.gradient.perKm)}${u}` };
  });

  // ---------------------------------------------------------------- tooltip
  const title = $derived(variableTitle(settings.variable, def.curve ? settings.curve : undefined));
  const cvByWell = $derived(new Map((surf.data?.crossValidation?.points ?? []).flatMap((p) => p.well.split(' + ').map((w) => [w, p] as const))));
  const fv = (v: number | null | undefined) => formatValue(v, settings.variable, curveInfo);
  const fe = (v: number | null | undefined) => (settings.variable === 'ntg' ? fmt.num(v) : fv(v));

  function tooltip(hit: Hit): TipContent | null {
    if (hit.kind === 'well') {
      const w = project.well(hit.well);
      const v = valueByWell.get(hit.well);
      const m = markers.find((mm) => mm.well === hit.well);
      const rows: TipContent['rows'] = [];
      let subtitle: string | undefined;
      if (v) {
        rows.push({ label: title, value: v.value != null ? fv(v.value) : 'no value', color: m?.fill ?? undefined, key: 'dot' });
        if (v.value != null && def.curve) rows.push({ label: 'samples (n)', value: fmt.int(v.n) });
        subtitle = v.reason ?? undefined;
        const r = residuals.get(hit.well);
        if (bg === 'trend' && r) {
          rows.push({ label: 'trend', value: fv(r.fitted) });
          rows.push({ label: 'residual', value: (r.residual > 0 ? '+' : '') + fe(r.residual) });
        }
        const c = cvByWell.get(hit.well);
        if (bg === 'interp' && c) rows.push({ label: 'CV error (pred. − obs.)', value: (c.error > 0 ? '+' : '') + fe(c.error) });
      } else if (activeWells.has(hit.well)) {
        subtitle = `does not penetrate ${settings.zone}`;
      } else {
        subtitle = 'not in the filter';
      }
      const type = quality.wellType(hit.well);
      if (type !== 'unknown') rows.push({ label: 'well type', value: WELL_TYPES.find((t) => t.type === type)?.label ?? type });
      const mw = marking.well(hit.well);
      if (marking.active && mw) {
        rows.unshift({
          label: 'marked',
          value: mw.nMarked ? `${fmt.int(mw.nMarked)} of ${fmt.int(mw.nPass)} samples · ${fmt.metres(mw.mdMarked)}` : 'none of its samples',
          color: mw.nMarked ? chartTheme().mark : undefined,
        });
      }
      if (v) {
        rows.push({ label: `along hole in ${settings.zone}`, value: fmt.metres(v.row.mdThickness) });
        const ex = excludedInZone(hit.well, v.row.mdThickness);
        if (ex) rows.push({ label: 'excluded by the filter', value: ex });
      }
      const g = geomByWell.get(hit.well);
      const incl = g?.curves.INCL;
      if (incl?.max != null) rows.push({ label: `max incl. in ${settings.zone}`, value: fmt.deg(incl.max) });
      const wmax = quality.geometry?.wells.find((q) => q.name === hit.well)?.maxInclination ?? w?.maxInclination;
      if (wmax != null) rows.push({ label: 'max incl. of the well', value: fmt.deg(wmax) });
      const unc = g?.curves.TVDUNC;
      if (unc?.mean != null) rows.push({ label: 'TVDUNC at zone (1σ, mean)', value: `±${fmt.num(unc.mean)} m` });
      if (w) {
        rows.push({ label: 'MD', value: fmt.range(w.mdMin, w.mdMax, 'm') });
        rows.push({ label: 'TVDSS', value: fmt.range(w.tvdssMin, w.tvdssMax, 'm') });
        const inScope = w.zones.filter((z) => filter.activeZones.includes(z));
        rows.push({ label: 'zones', value: zoneSummary(inScope.length ? inScope : w.zones) });
      }
      return { title: hit.well, subtitle, rows };
    }
    if (hit.kind === 'grid') {
      const L = gridLayer.data;
      if (!L) return null;
      const val = L.values[hit.index];
      const label = L.stat === 'isochore' ? 'isochore' : L.stat === 'top' ? 'top TVDSS' : (L.property ?? 'value');
      const value = L.kind === 'discrete'
        ? (L.codes.find((c) => c.code === val)?.name ?? String(val))
        : L.stat === 'mean' ? fmt.num(val) : fmt.depth(val);
      return {
        title: `Cell I ${L.ij[2 * hit.index]}, J ${L.ij[2 * hit.index + 1]}`,
        subtitle: L.zone ? `${L.zone} · K ${L.kRange[0]}–${L.kRange[1]}` : `K ${L.kRange[0]}–${L.kRange[1]}`,
        rows: [{ label, value, color: gridCells ? gridCells.palette[gridCells.color[hit.index]] : undefined, key: 'rect' }],
      };
    }
    const at = `E ${fmt.coord(hit.wx + origin[0])} · N ${fmt.coord(hit.wy + origin[1])}`;
    if (bg === 'interp' && surf.data) {
      const d = surf.data;
      const est = sampleGrid(d.estimate, d.grid, origin, hit.wx, hit.wy);
      if (!Number.isFinite(est)) return null;
      const rows: TipContent['rows'] = [{ label: 'estimate', value: fv(est), color: mapScale(toT(est)), key: 'rect' }];
      if (d.std) rows.push({ label: d.stdCalibrated === false ? 'kriging std (not calibrated)' : 'kriging std', value: fe(sampleGrid(d.std, d.grid, origin, hit.wx, hit.wy)) });
      return { title, subtitle: at, rows };
    }
    if (bg === 'trend' && trend.data) {
      const d = trend.data;
      const est = sampleGrid(d.surface, d.grid, origin, hit.wx, hit.wy);
      if (!Number.isFinite(est)) return null;
      return { title: `${title} trend`, subtitle: at, rows: [{ label: 'trend', value: fv(est), color: mapScale(toT(est)), key: 'rect' }] };
    }
    return null;
  }
  /** "412 of 806 m" when the filter dropped part of the well's zone interval, else null */
  function excludedInZone(well: string, gross: number): string | null {
    if (!qualityActive || !zoneIntervals.data || !(gross > 0)) return null;
    const w = zoneIntervals.data.wells.find((ww) => ww.name === well);
    if (!w || !w.nTotal) return null;
    const used = w.pass.reduce((acc, [a, b]) => acc + Math.max(0, b - a), 0);
    const excluded = Math.max(0, gross - used);
    if (excluded < Math.max(1, 0.02 * gross)) return null;
    return `${fmt.int(excluded)} of ${fmt.int(gross)} m`;
  }
  function zoneSummary(z: string[]): string {
    if (z.length <= 3) return z.join(', ') || '–';
    return `${z[0]} … ${z[z.length - 1]} (${z.length})`;
  }

  // -------------------------------------------------------------- notices
  const notice = $derived.by<{ text: string; tone: 'warn' | 'info'; short?: string } | null>(() => {
    if (zoneSwitchNote) return { text: zoneSwitchNote, tone: 'info' };
    if (netMissing) return { text: 'Define net (a cutoff in the panel or in the filter bar) to map a net variable.', tone: 'info' };
    if (!settings.zone) return { text: 'The project has no zones: zone values cannot be mapped.', tone: 'info' };
    if (zt.data && !wellValues.length) return { text: `No well in the filter penetrates ${settings.zone}.`, tone: 'info' };
    const err = bg === 'interp' ? surf.error : bg === 'trend' ? trend.error : null;
    if (err) return { text: err.message, tone: err.kind === 'user' ? 'info' : 'warn' };
    if (zt.data && valued.length && tooFew && (bg === 'interp' || bg === 'trend'))
      return { text: `A ${bg === 'trend' ? 'trend surface' : 'map'} needs at least ${MIN_WELLS} wells with a value in ${settings.zone}; ${fmt.plural(valued.length, 'well')} ${valued.length === 1 ? 'has' : 'have'} one.`, tone: 'info' };
    if (zt.data && !valued.length) return { text: rules ? `${rules} leaves no ${title} in ${settings.zone}` : `No well has a value for ${title} in ${settings.zone}${wellValues[0]?.reason ? ` (e.g. ${wellValues[0].reason})` : ''}.`, tone: 'info' };
    if (bg === 'interp' && surf.data && (surf.data.warnings.length || surf.data.modelSource === 'fallback')) {
      const d = surf.data;
      const parts = [d.modelSource === 'fallback' ? 'assumed variogram' : null, d.stdCalibrated === false ? 'std not calibrated' : null].filter(Boolean);
      const extra = d.warnings.length - parts.length;
      return {
        text: d.warnings.join('\n') || `Few wells: ${d.modelNote ?? 'fallback variogram'}`,
        short: (parts.length ? parts.join(' · ') : `${fmt.plural(d.warnings.length, 'note')}`) + (parts.length && extra > 0 ? ` · +${extra}` : ''),
        tone: 'warn',
      };
    }
    if (bg === 'trend' && trend.data?.warnings.length) return { text: trend.data.warnings.join('\n'), short: fmt.plural(trend.data.warnings.length, 'trend note'), tone: 'warn' };
    return null;
  });
  let noticeOpen = $state(false);
  $effect(() => {
    void notice?.text;
    noticeOpen = false;
  });
  const busy = $derived(
    (bg === 'interp' && surf.loading) || (bg === 'trend' && trend.loading) || (bg === 'grid' && gridLayer.loading) || zt.loading || traj.loading,
  );

  // ---------------------------------------------------- data-quality notices
  const WEIGHTING: Record<string, string> = {
    tvd: 'Zone means and statistics are weighted by vertical (TVD) sample thickness, not along-hole length.',
    equal: 'Zone means and statistics weight every sample equally (not by along-hole length).',
  };
  const qualityNotes = $derived.by<string[]>(() => {
    const out: string[] = [];
    if (filter.weighting !== 'md') out.push(WEIGHTING[filter.weighting]);
    if (filter.wellTypes && quality.geometry) {
      const selected = filter.wells ?? s.wells.map((w) => w.name);
      const dropped = selected.filter((w) => !activeWells.has(w));
      if (dropped.length) {
        const kept = filter.wellTypes.map((t) => WELL_TYPES.find((d) => d.type === t)?.label.toLowerCase() ?? t).join(', ');
        out.push(`${fmt.plural(dropped.length, 'well')} dropped by the well-type selection (keeping ${kept}): ${dropped.slice(0, 6).join(', ')}${dropped.length > 6 ? ', …' : ''}.`);
      }
    }
    if (filter.maxInclination != null) out.push(`Samples steeper than ${fmt.deg(filter.maxInclination)} from vertical are excluded.`);
    if (filter.maxTvdUncertainty != null) out.push(`Samples with vertical position uncertainty above ±${fmt.num(filter.maxTvdUncertainty)} m (1σ) are excluded.`);
    if (filter.applyExclusions && quality.exclusions.length) out.push(`${fmt.plural(quality.exclusions.length, 'manual exclusion interval')} applied.`);
    if (!filter.applyExclusions && quality.exclusions.length) out.push('Manual exclusion intervals are switched off.');
    return out;
  });

  // --------------------------------------------------------- legend content
  const filterZonesColoured = $derived(filter.activeZones.filter((z) => colouredZones().includes(z)));
  const colourbar = $derived.by(() => {
    if (!domain) return null;
    if (residualMode) return { label: `${title} trend`, unit: unit === 'fraction' ? '' : unit };
    if (markersNeutral && bg === 'grid' && gridLayer.data?.kind === 'continuous') {
      const L = gridLayer.data;
      return { label: L.stat === 'isochore' ? 'Grid isochore' : L.stat === 'top' ? 'Grid top' : `Grid ${L.property}`, unit: L.stat === 'mean' ? '' : 'm' };
    }
    if (bg === 'grid' && gridLayer.data?.kind === 'discrete') return null;
    return { label: title, unit: unit === 'fraction' ? '' : unit };
  });

  // -------------------------------------------------------------- layout
  let topbarH = $state(0);
  let legendW = $state(0);
  let legendH = $state(0);
  /** px the overlays take from the canvas edges (top bar from 10 px, legend 10 px from the right and
   *  32 px from the bottom, i.e. 10 px above the 22 px tick band); rounded so a one-pixel change of
   *  a legend line does not move the map */
  const insets = $derived({
    top: Math.ceil((topbarH + 10) / 8) * 8,
    right: legendW ? Math.ceil((legendW + 14) / 8) * 8 : 0,
    bottom: legendH ? Math.ceil((legendH + 14) / 8) * 8 : 0,
  });
  let rootW = $state(0);
  let rootH = $state(0);
  const narrow = $derived(rootW > 0 && rootW < 1180);
  /** little height (plot dock open): the legend keeps to what the map needs to be read. The limit
   *  sits below the height of the view in a 1100x700 window with the dock closed (about 590 px). */
  const short = $derived(rootH > 0 && rootH < 570);
  const resultsOpen = $derived(settings.resultsOpen ?? false);
  /** Esc closes one thing at a time: the opened warning, the results, then the settings drawer. It
      runs before the marking bar's Esc, which would clear the marking (that is the next press). */
  function onEsc(e: KeyboardEvent) {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    const t = e.target as HTMLElement | null;
    if (t?.closest('input:not([type=checkbox]):not([type=radio]):not([type=range]), textarea, [role=dialog], [role=menu], [role=listbox]')) return;
    if (document.querySelector('[role=menu]')) return; // an open menu closes first, by itself
    if (marking.cancelLive()) return e.preventDefault(); // a brush being dragged
    if (noticeOpen) noticeOpen = false;
    else if (resultsOpen) settings.resultsOpen = false;
    else if (settings.controlsOpen) settings.controlsOpen = false;
    else return;
    e.preventDefault();
  }
  const highlight = (w: string | null) => (ui.highlightedWell = w);
</script>

<svelte:window onkeydowncapture={onEsc} />

<div class="mapview" class:narrow class:controls={settings.controlsOpen} use:resize={(sz) => ((rootW = sz.width), (rootH = sz.height))}>
  {#if settings.controlsOpen}
  <ControlPanel
    {globalCuts}
    {grid}
    gridLoadable={gridCapable && s.gridDeclared}
    surface={surf.data}
    {zonesOnly}
    {zonesNarrow}
    {wellheads}
    contributing={zt.data ? valuedCount : null}
  />
  {/if}

  <div class="canvaswrap">
    <MapCanvas
      {origin}
      {extent}
      {insets}
      onfitagain={() => (fitAll = !fitAll)}
      polylines={settings.showPolylines ? s.polylines : []}
      trajectories={shownTrajectories}
      {activeWells}
      {zoneCodes}
      {markers}
      {raster}
      {laterals}
      {contours}
      grid={gridCells}
      gridOutline={grid && settings.showGridOutline ? gridRings : []}
      {arrow}
      highlighted={ui.highlightedWell}
      showTrajectories={settings.showTrajectories}
      {zonesOnly}
      entries={zonesOnly ? entries : null}
      {heads}
      showLabels={settings.showLabels}
      {tooltip}
      onpick={highlight}
      stale={busy && !!(raster || gridCells)}
      marking={marking.active}
      {markShare}
      {markAreas}
      onmarkwell={(w) => marking.toggleWell(w)}
      onlasso={onLasso}
      onclearmark={clearMapMarks}
    >
      <div class="topbar" bind:clientHeight={topbarH}>
        <MapPicks valued={valued.length} total={wellValues.length} {busy} />
        {#if unlocated.length}
          <span class="notice info" title="These wells have no surface location: add them to a wellheads.csv in the project folder (columns well, x, y, kb)." data-map-unlocated>
            <Icon name="info" size={14} /><span>{fmt.plural(unlocated.length, 'well')} without location · add wellheads.csv</span>
          </span>
        {/if}
        {#if notice}
          <button class="notice {notice.tone}" class:open={noticeOpen} title={noticeOpen ? undefined : notice.text}
            onclick={() => (noticeOpen = !noticeOpen)} aria-expanded={noticeOpen} data-map-notice>
            <Icon name={notice.tone === 'warn' ? 'warning' : 'info'} size={14} />
            <span>{noticeOpen ? notice.text : (notice.short ?? notice.text)}</span>
          </button>
        {/if}
      </div>

      <div class="legend" bind:clientWidth={legendW} bind:clientHeight={legendH}>
        {#if colourbar && domain}
          <Colorbar label={colourbar.unit ? `${colourbar.label} (${colourbar.unit})` : colourbar.label} domain={domain} interpolator={mapScale}
            scale={logScale ? 'log' : 'linear'} length={170} format={shortFmt} />
        {/if}
        {#if residualMode}
          <Colorbar label="Residual (value − trend)" domain={[-maxAbsResidual, maxAbsResidual]} interpolator={diverging()} length={170} format={(v) => (v > 0 ? '+' : '') + shortFmt(v)} />
        {/if}
        {#if field?.isStd && stdRange}
          <Colorbar label={`Kriging std${unit && unit !== 'fraction' ? ` (${unit})` : ''}${surf.data?.stdCalibrated === false ? ' – not calibrated' : ''}`} domain={[0, stdRange[1]]} interpolator={sequential('orange')} length={170} format={fmt.num} />
        {/if}
        {#if bg === 'grid' && gridLayer.data?.kind === 'discrete'}
          <div class="keys">
            {#each gridLayer.data.codes.slice(0, 8) as c (c.code)}
              <span class="key"><span class="sw rect" style:background={codeColorIn(gridLayer.data.codes, c.code)}></span>{c.name}</span>
            {/each}
          </div>
        {/if}
        <div class="keys">
          {#if !short}
            <span class="key"><span class="sw dot" style:background={mapScale(0.55)}></span>value</span>
            <span class="key"><span class="sw dot hollow"></span>no value (see tooltip)</span>
          {/if}
          {#if hiddenWells.length}<span class="key note">{fmt.plural(hiddenWells.length, 'well')} outside the selected zones hidden</span>{/if}
          {#if anyExcluded}<span class="key"><span class="sw line excl"></span>excluded by data-quality filter</span>{/if}
          {#if showAlongHole && laterals.length}<span class="key"><span class="sw line grad" style:background="linear-gradient(to right, {mapScale(0.1)}, {mapScale(0.5)}, {mapScale(0.9)})"></span>{settings.curve} along hole</span>{/if}
          {#if markersNeutral}<span class="key note">markers not on the grid's scale</span>{/if}
        </div>
        {#if marking.active}
          <div class="keys">
            <span class="key"><span class="sw line mk"></span>marked</span>
            <span class="key"><span class="sw ring"></span>marked share of the well</span>
          </div>
        {/if}
        {#if settings.showTrajectories && filterZonesColoured.length && !narrow && !short}
          <div class="keys">
            {#each filterZonesColoured as z (z)}
              <span class="key"><span class="sw line" style:background={zoneColor(z)}></span>{z}</span>
            {/each}
          </div>
        {/if}
        {#if s.crs && !narrow && !short}<div class="crs">{s.crs}</div>{/if}
      </div>

      <div class="rtoggle">
        <IconButton icon="chart" label={resultsOpen ? 'Hide results panel' : 'Show results panel'} pressed={resultsOpen}
          onclick={() => (settings.resultsOpen = !resultsOpen)} />
      </div>
    </MapCanvas>
  </div>

  {#if resultsOpen}
    <aside class="results" aria-label="Map results">
      {#if narrow}
        <div class="rhead">
          <span>Results</span>
          <IconButton icon="x" label="Hide results panel" onclick={() => (settings.resultsOpen = false)} />
        </div>
      {/if}
      {#if qualityNotes.length}
        <details class="qnotes" aria-label="Data-quality filter in force">
          <summary>Data-quality filter ({qualityNotes.length})</summary>
          <Warnings tone="info" items={qualityNotes} />
        </details>
      {/if}
      {#if bg === 'interp'}
        <InterpolationCards data={surf.data} loading={surf.loading} stale={surf.stale} error={surf.error} onretry={surf.refetch} curve={curveInfo} />
      {:else if bg === 'trend'}
        <TrendCard data={trend.data} loading={trend.loading} stale={trend.stale} error={trend.error} onretry={trend.refetch} curve={curveInfo} />
      {/if}
      <WellValuesCard values={wellValues} variable={settings.variable} curve={curveInfo} zone={settings.zone} stale={zt.stale} />
      <SpacingCard data={spacing.data} stale={spacing.stale} error={spacing.error} />
    </aside>
  {/if}
</div>

<style>
  .mapview {
    height: 100%;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    position: relative;
  }
  .mapview.controls {
    grid-template-columns: 252px minmax(0, 1fr) auto;
  }
  .canvaswrap {
    position: relative;
    min-width: 0;
    min-height: 0;
  }
  .results {
    width: 328px;
    overflow-y: auto;
    min-height: 0;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    background: var(--page);
    border-left: 1px solid var(--border);
  }
  .qnotes summary {
    font-size: var(--fs-sm);
    font-weight: 600;
    cursor: pointer;
    margin: 0 0 6px;
  }
  .rhead {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-weight: 600;
    margin-bottom: -4px;
  }
  .narrow .results {
    position: absolute;
    right: 0;
    top: 0;
    bottom: 0;
    width: 340px;
    z-index: 20;
    box-shadow: var(--shadow-pop);
  }
  .topbar {
    position: absolute;
    top: 10px;
    left: 64px;
    right: 96px;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
    pointer-events: none;
  }
  .notice {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    max-width: min(560px, 100%);
    padding: 3px 10px;
    border-radius: 999px;
    font: inherit;
    font-size: var(--fs-sm);
    line-height: 1.4;
    text-align: left;
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    box-shadow: var(--shadow-pop);
    pointer-events: auto;
    cursor: pointer;
  }
  .notice span {
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .notice.open {
    border-radius: var(--radius-sm);
    padding: 6px 10px;
  }
  .notice.open span {
    white-space: pre-line;
  }
  .notice.warn {
    border-color: color-mix(in srgb, var(--status-warning) 70%, transparent);
    background: color-mix(in srgb, var(--status-warning) 12%, var(--surface));
  }
  .notice :global(svg) {
    margin-top: 2px;
    color: var(--ink-2);
    flex: none;
  }
  .legend {
    position: absolute;
    right: 10px;
    bottom: 32px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    max-width: 260px;
    padding: 10px 12px 8px;
    background: color-mix(in srgb, var(--surface) 92%, transparent);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-size: var(--fs-xs);
    color: var(--ink);
  }
  .keys {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
  }
  .key.note {
    color: var(--ink-2);
  }
  .sw {
    display: inline-block;
    flex: none;
  }
  .sw.dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
  }
  .sw.hollow {
    width: 7px;
    height: 7px;
    margin: 0 1.5px;
    background: var(--cat-other);
  }
  .sw.line {
    width: 12px;
    height: 3px;
    border-radius: 1px;
  }
  .sw.line.excl {
    height: 2px;
    background: repeating-linear-gradient(to right, var(--ink-2) 0 4px, transparent 4px 7px);
  }
  .sw.line.grad {
    height: 4px;
  }
  .sw.rect {
    width: 10px;
    height: 10px;
    border-radius: 2px;
  }
  .sw.line.mk {
    width: 16px;
    height: 4px;
    background: var(--ink-2);
    outline: 2px solid var(--mark);
    outline-offset: 1px;
    border-radius: 3px;
    margin: 0 3px;
  }
  .sw.ring {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    border: 2.5px solid color-mix(in srgb, var(--mark) 28%, transparent);
    border-top-color: var(--mark);
    border-right-color: var(--mark);
  }
  .crs {
    color: var(--ink-2);
  }
  .rtoggle {
    position: absolute;
    top: 10px;
    right: 48px;
    padding: 3px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    box-shadow: var(--shadow-pop);
  }
</style>
