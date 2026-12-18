/**
 * View-local settings of the Map view. Module-level so they survive navigating away and
 * back; reset to sensible defaults whenever a different project is opened.
 */
import type { Cutoff } from '$lib/api/types';
import type { InterpolationAlgorithm, ModelType, ZoneVariable } from '$lib/api/types.spatial';
import type { GridLayerStat } from '$lib/api/types.grid';
import { project } from '$lib/state/project.svelte';

/** What is drawn under the wells. Only one at a time: the map carries one colour scale. */
export type Background = 'none' | 'interp' | 'trend' | 'grid';
/** Interpolated surface display: the estimate, the kriging std, or the estimate faded by std. */
export type SurfaceShow = 'estimate' | 'std' | 'faded';
export type MarkerMode = 'value' | 'residual';

class MapSettings {
  zone = $state<string>('');
  variable = $state<ZoneVariable>('mean');
  curve = $state<string>('');
  /** net definition used when the global filter has no cutoffs */
  netLocal = $state<Cutoff[]>([]);
  valueLabels = $state(false);

  background = $state<Background>('interp');
  algorithm = $state<InterpolationAlgorithm>('kriging');
  show = $state<SurfaceShow>('estimate');
  banded = $state(false);
  contours = $state(true);
  /** kriging drift (0 = ordinary) / trend-algorithm order */
  trendOrder = $state<0 | 1 | 2>(0);
  power = $state(2);
  /** cells along the longer side of the map grid */
  resolution = $state(100);
  /** mask cells farther than this from a well (m); null = no mask */
  maxDistance = $state<number | null>(null);
  variogramMode = $state<'auto' | 'manual'>('auto');
  /** truncate the surface to the variable's physical limits (thickness >= 0, fractions in [0, 1]) */
  clip = $state(false);
  /** kriging: rescale the std so the cross-validation MSSE is 1 (explicit, never automatic) */
  calibrateStd = $state(false);
  /** manual variogram; azimuth / ratio (minor/major) only when taken from an anisotropic Spatial analysis model */
  model = $state<{ type: ModelType; nugget: number | null; sill: number | null; range: number | null; azimuth: number | null; ratio: number | null }>({
    type: 'spherical',
    nugget: null,
    sill: null,
    range: null,
    azimuth: null,
    ratio: null,
  });

  trendSurfaceOrder = $state<1 | 2>(1);
  markerMode = $state<MarkerMode>('value');

  gridStat = $state<GridLayerStat>('isochore');
  gridProperty = $state<string>('');
  /** grid zone name, or '' for a single layer / all layers */
  gridZone = $state<string>('');
  /** single layer (1-based) when gridZone is '' ; null = all layers */
  gridK = $state<number | null>(null);

  /** draw only the path parts inside the filter's zones; null = automatic (on when zones are narrowed) */
  zonesOnly = $state<boolean | null>(null);
  /** surface locations as markers; null = automatic (off in zones-only mode) */
  wellheads = $state<boolean | null>(null);
  /** grid layers = the grid zones matching the global filter's zones */
  gridFilterZones = $state(false);

  showTrajectories = $state(true);
  showLabels = $state(true);
  showPolylines = $state(true);
  showGridOutline = $state(true);
  /** the results column (surface, cross-validation, wells): on demand; null = closed */
  resultsOpen = $state<boolean | null>(null);
  /** the settings column (background, method, variogram, display): on demand, closed at start so
   *  the map has the window (zone / variable / curve are on the map itself, MapPicks) */
  controlsOpen = $state(false);
  spacingOpen = $state(false);

  /** project generation the defaults were chosen for */
  generation = -1;

  /** paint the zone part of each path with the curve's values along hole */
  colourLaterals = $state(true);

  /** Pick defaults for the open project (its primary zone, a porosity curve). */
  ensureDefaults() {
    const s = project.summary;
    if (!s || this.generation === project.generation) return;
    this.generation = project.generation;
    const zones = s.zones.map((z) => z.name);
    const primary = project.primaryZone;
    this.zone = (primary && zones.includes(primary) ? primary : zones[0]) ?? '';
    const cont = s.curves.filter((c) => c.kind === 'continuous' && c.family !== 'geometry');
    const poro = cont.find((c) => c.name === 'PHIT') ?? cont.find((c) => c.family === 'porosity') ?? cont[0];
    this.curve = poro?.name ?? '';
    this.variable = this.curve ? 'mean' : 'thickness';
    const has = (n: string) => cont.some((c) => c.name === n);
    this.netLocal = [
      ...(has('VSH') ? [{ curve: 'VSH', max: 0.5 }] : []),
      ...(poro ? [{ curve: poro.name, min: 0.1 }] : []),
    ];
    this.background = 'interp';
    this.variogramMode = 'auto';
    this.clip = false;
    this.calibrateStd = false;
    this.model = { type: 'spherical', nugget: null, sill: null, range: null, azimuth: null, ratio: null };
    this.gridStat = 'isochore';
    this.gridProperty = '';
    this.gridZone = '';
    this.gridK = null;
    this.gridFilterZones = false;
    this.zonesOnly = null;
    this.wellheads = null;
    this.markerMode = 'value';
  }
}

export const settings = new MapSettings();
