/**
 * State of the plot dock (the collapsible plot panel under the Map, 3D view, Log viewer and
 * Spatial analysis): which plots are shown, how tall it is and what each plot is set to.
 * Module level, so the same plots - curves, brushes and all - follow the user from view to
 * view. Kept in memory only; curve choices are re-made for every project.
 */
import { defaultCurve, isLogCurve } from '$lib/plots/curves';
import { project } from '$lib/state/project.svelte';

export type PanelId = 'dist' | 'xplot' | 'depth';
export const PANELS: { id: PanelId; label: string; hint: string }[] = [
  { id: 'dist', label: 'Distribution', hint: 'Histogram, CDF or raincloud of a curve: drag along the axis to mark a value range' },
  { id: 'xplot', label: 'Crossplot', hint: 'Two curves against each other: lasso or box points to mark them' },
  { id: 'depth', label: 'Depth', hint: 'A curve against depth: mark where in the column' },
];
/** narrower than this a plot is not worth showing side by side with another */
export const MIN_PANEL_W = 380;
/** ... and shorter than this not worth stacking with another (plots beside the view) */
export const MIN_PANEL_H = 250;
export const MIN_DOCK_H = 190;
export const MAX_DOCK_H = 560;

class DockState {
  open = $state(false);
  /** height of the plot area, px, once the user has dragged the dock's top edge; null = automatic */
  height = $state<number | null>(null);
  /** panels switched on, oldest first: when not all fit, the most recent are shown */
  order = $state<PanelId[]>(['dist', 'xplot']);
  /** how many plots fit at once where the dock is shown now (set by the dock itself) */
  fit = $state(2);

  // distribution
  curve = $state('');
  distKind = $state<'hist' | 'cdf' | 'raincloud'>('hist');
  distGroup = $state<'none' | 'zone'>('none');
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
  /** panels to draw given how many fit side by side, in their fixed left-to-right order */
  visible(fit: number): PanelId[] {
    const shown = this.order.slice(-Math.max(1, fit));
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
  setHeight(h: number, max = MAX_DOCK_H) {
    this.height = Math.round(Math.max(MIN_DOCK_H, Math.min(max, h)));
  }
  /** plot-area height for a window `windowH` px tall: the user's, else about a third of the window */
  heightFor(windowH: number): number {
    const max = Math.min(MAX_DOCK_H, Math.round(windowH * 0.55));
    const auto = Math.min(300, Math.round(windowH * 0.34));
    return Math.max(MIN_DOCK_H, Math.min(this.height ?? auto, max));
  }
}

export const dock = new DockState();
