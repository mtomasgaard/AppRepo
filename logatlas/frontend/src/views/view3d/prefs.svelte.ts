/**
 * View-local settings of the 3D view. Module-level so they survive navigating away
 * and back (the view component is unmounted when hidden). Project-specific choices
 * (curve, grid selection, exaggeration) reset when another project is opened.
 */
export type ColorMode = 'neutral' | 'zone' | 'curve';

class View3dPrefs {
  colorMode = $state<ColorMode>('zone');
  /** the settings column (wells, zones, grid, view): on demand so the scene has the window */
  panelOpen = $state(false);
  /** curve used by colour mode 'curve' */
  curve = $state('');
  /** tube radius grows with the curve value */
  scaleRadius = $state(false);
  labels = $state(true);
  /**
   * drawn part of the paths: 'zones' only inside the filter's zones, 'window' their depth
   * range with context, 'full' whole paths; null = automatic ('zones' when the zone
   * filter is narrowed)
   */
  pathScope = $state<'zones' | 'window' | 'full' | null>(null);
  markers = $state(true);
  /** draw the path parts the filter does not use (demoted) */
  showUnused = $state(true);
  /** +-1 sigma TVD uncertainty ribbons along high-angle sections */
  uncertainty = $state(false);
  surfaces = $state(false);
  /** zones that get a pick surface; null = the first coloured zone in the filter */
  surfaceZones = $state<string[] | null>(null);
  /** vertical exaggeration; null = automatic for the content */
  ve = $state<number | null>(null);

  gridShow = $state(true);
  /** grid shell restricted to the grid zones matching the global zone filter */
  gridFollow = $state(true);
  /** grid property to colour by; '' = geometry only, null = automatic (first property) */
  gridProperty = $state<string | null>(null);
  /** grid zone name; '' = use kRange */
  gridZone = $state('');
  kRange = $state<[number, number] | null>(null);
  iRange = $state<[number, number] | null>(null);
  jRange = $state<[number, number] | null>(null);
  /** threshold filter on a continuous property */
  gridMin = $state<number | null>(null);
  gridMax = $state<number | null>(null);
  /** discrete property: codes to keep; null = all */
  gridCodes = $state<string[] | null>(null);
  gridOpacity = $state(1);
  gridEdges = $state(false);

  /** project generation the project-specific settings belong to */
  generation = -1;

  resetForProject(generation: number) {
    this.generation = generation;
    this.curve = '';
    this.ve = null;
    this.surfaceZones = null;
    this.resetGridSelection();
    this.gridProperty = null;
  }

  resetGridSelection() {
    this.gridZone = '';
    this.kRange = null;
    this.iRange = null;
    this.jRange = null;
    this.gridMin = null;
    this.gridMax = null;
    this.gridCodes = null;
  }
}

export const prefs = new View3dPrefs();
