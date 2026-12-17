/** Cross-section settings (module level, so they survive switching views). */
import { app } from '$lib/state/app.svelte';

export type SectionMode = 'index' | 'line' | 'wells';

class SectionState {
  mode = $state<SectionMode>('index');
  axis = $state<'i' | 'j'>('i');
  index = $state(-1); // -1: middle of the grid
  points = $state<[number, number][]>([]); // local map coordinates
  draft = $state<[number, number][]>([]); // line being drawn
  wells = $state<string[]>([]);
  vex = $state(0); // vertical exaggeration; 0 = fit
  layers = $state(true);
  showWells = $state(true);

  /** The path parameters of the section endpoints, or null when no section is defined yet. */
  get params(): Record<string, unknown> | null {
    const g = app.summary?.grid;
    if (!g) return null;
    if (this.mode === 'index') {
      const n = this.axis === 'i' ? g.ny : g.nx;
      const index = this.index < 0 ? Math.floor(n / 2) : Math.min(this.index, n - 1);
      return { mode: 'index', axis: this.axis, index, run: app.runA };
    }
    if (this.mode === 'line') return this.points.length >= 2 ? { mode: 'line', points: this.points, run: app.runA } : null;
    return this.wells.length >= 2 ? { mode: 'wells', wells: this.wells, run: app.runA } : null;
  }
}

export const sec = new SectionState();

// e2e / screenshots: window.__simatlasSection.mode = 'wells'; ...wells = ['P001', 'P002']
if (typeof window !== 'undefined') (window as unknown as { __simatlasSection: SectionState }).__simatlasSection = sec;
