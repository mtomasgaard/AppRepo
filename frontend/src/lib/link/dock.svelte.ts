/**
 * State of the plot dock (the collapsible plot panel under the Map, 3D view, Log viewer and
 * Spatial analysis): which plots are shown, how tall it is and what each plot is set to.
 * Module level, so the same plots - curves, brushes and all - follow the user from view to
 * view. Kept in memory only; curve choices are re-made for every project.
 */
import { defaultCurve, isLogCurve } from '$lib/plots/curves';
import { project } from '$lib/state/project.svelte';
import { ui } from '$lib/state/ui.svelte';

export type PanelId = 'dist' | 'xplot' | 'depth' | 'log';
export const PANELS: { id: PanelId; label: string; hint: string }[] = [
  { id: 'dist', label: 'Distribution', hint: 'Histogram, CDF or raincloud of a curve: drag along the axis to mark a value range' },
  { id: 'xplot', label: 'Crossplot', hint: 'Two curves against each other: lasso or box points to mark them' },
  { id: 'depth', label: 'Depth', hint: 'A curve against depth: mark where in the column' },
  { id: 'log', label: 'Log', hint: "The focus well's log tracks: click a well on the map or in 3D to show it" },
];
/** narrower than this a plot is not worth showing side by side with another */
export const MIN_PANEL_W = 380;
/** ... and shorter than this not worth stacking with another (plots beside the view) */
export const MIN_PANEL_H = 250;
export const MIN_DOCK_H = 190;
export const MAX_DOCK_H = 560;
/** the view above the dock keeps at least this much (a map under its overlays needs it) ... */
export const MIN_VIEW_H = 320;
/** ... below the filter bar and above the marking bar (px of the window they take, about) */
const CHROME_H = 110;
/** below this plot height one plot at a time is shown (the bar's plot buttons switch it) */
export const ONE_PLOT_H = 230;

class DockState {
  open = $state(false);
  /** height of the plot area as a fraction of the window, once the user has dragged the dock's top
   *  edge (a fraction, so it scales with the window: UX-06); null = automatic */
  frac = $state<number | null>(null);
  /** px the plots beside the view keep free at the top when they lie over it (its toolbar) */
  overlayTop = $state(0);
  /** panels switched on, oldest first: when not all fit, the most recent are shown */
  order = $state<PanelId[]>(['dist', 'xplot']);
  /** how many plots fit at once where the dock is shown now (set by the dock itself) */
  fit = $state(2);

  // distribution
  curve = $state('');
  distKind = $state<'hist' | 'cdf' | 'raincloud'>('hist');
  distGroup = $state<'none' | 'zone'>('none');
  /** marked vs rest in the histogram: null = automatic (under 20 % marked), true / false = the user's */
  distCompare = $state<boolean | null>(null);
  // crossplot
  x = $state('');
  y = $state('');
  logX = $state(false);
  logY = $state(false);
  colorBy = $state('zone');
  tool = $state<'lasso' | 'box'>('lasso');
  // depth plot
  depthCurve = $state('');
  depthAxis = $state<'TVDSS' | 'MD'>('TVDSS');
  depthLog = $state(false);

  #gen = -1;

  /** Choose sensible curves for the open project (once per project load). */
  ensureDefaults() {
    const s = project.summary;
    if (!s || this.#gen === project.generation) return;
    this.#gen = project.generation;
    this.curve = defaultCurve(['porosity', 'gr', 'vsh']);
    this.x = defaultCurve(['porosity', 'gr']);
    this.y = defaultCurve(['perm', 'sw', 'vsh', 'density'], this.x) || this.x;
    this.logX = isLogCurve(this.x);
    this.logY = isLogCurve(this.y);
    this.colorBy = s.zones.length ? 'zone' : 'none';
    this.depthCurve = defaultCurve(['porosity', 'sw', 'gr']);
    this.depthLog = isLogCurve(this.depthCurve);
    this.distGroup = 'none';
  }

  has(id: PanelId): boolean {
    return this.order.includes(id);
  }
  /** panels to draw given how many fit side by side, in their fixed left-to-right order (the Log
   *  panel not beside the Log viewer itself) */
  visible(fit: number): PanelId[] {
    const order = ui.view === 'logs' ? this.order.filter((p) => p !== 'log') : this.order;
    const shown = (order.length ? order : (['dist'] as PanelId[])).slice(-Math.max(1, fit));
    return PANELS.map((p) => p.id).filter((id) => shown.includes(id));
  }
  /** Switch a panel on / off; with room for one only, choosing a panel replaces the one shown. */
  toggle(id: PanelId, fit: number) {
    if (!this.open) {
      this.open = true;
      if (!this.has(id)) this.order = [...this.order, id];
      else this.order = [...this.order.filter((p) => p !== id), id];
      return;
    }
    const shown = this.visible(fit);
    if (shown.includes(id)) {
      const rest = this.order.filter((p) => p !== id);
      if (rest.length) this.order = rest;
      else this.open = false;
    } else this.order = [...this.order.filter((p) => p !== id), id];
  }
  /** Set the plot height (px) in a window `windowH` px tall; kept as a fraction of the window. */
  setHeight(h: number, windowH: number) {
    this.frac = Math.max(MIN_DOCK_H, Math.min(this.maxFor(windowH), h)) / windowH;
  }
  /** the tallest the plots may be: the view keeps MIN_VIEW_H */
  maxFor(windowH: number): number {
    return Math.max(MIN_DOCK_H, Math.min(MAX_DOCK_H, windowH - CHROME_H - MIN_VIEW_H));
  }
  /** plot-area height for a window `windowH` px tall: the user's share of it, else about a third */
  heightFor(windowH: number): number {
    const auto = Math.min(300, Math.round(windowH * 0.34));
    const want = this.frac != null ? Math.round(this.frac * windowH) : auto;
    return Math.max(MIN_DOCK_H, Math.min(want, this.maxFor(windowH)));
  }
}

export const dock = new DockState();
