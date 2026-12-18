/**
 * Log viewer state that survives navigating away from the view (module-level, in memory
 * only). Track layouts and correlation settings are remembered per project name.
 */
import { project } from '$lib/state/project.svelte';
import { autoLayout, GEOMETRY_ID, type Track } from './tracks';

export type Mode = 'single' | 'correlation';
export type DepthAxis = 'md' | 'tvdss';
export type WellOrder = 'project' | 'easting' | 'northing' | 'distance';

export interface CorrelationSettings {
  /** chosen wells; null = default (wells in the global filter that have logs, first 8) */
  wells: string[] | null;
  curves: string[];
  order: WellOrder;
  /** 'tvdss' (no flattening), 'zone:<name>' (zone top) or 'pick:<name>' */
  datum: string;
}

class LogsStore {
  mode = $state<Mode>('single');
  well = $state<string | null>(null);
  /** the single-well plot's well list; collapsed, a slim strip keeps previous / next */
  listOpen = $state(true);
  axis = $state<DepthAxis>('md');
  /** dim samples the analyses do not use: null = automatic (on while a cutoff or data-quality rule is active) */
  showFilterPref = $state<boolean | null>(null);
  showPicks = $state(true);
  /** geometry (inclination) track: null = automatic (shown for wells whose path is not vertical) */
  showGeometryPref = $state<boolean | null>(null);
  /** draw only the selected zones' intervals: null = automatic (on while the zone filter is narrower than all zones) */
  zoneOnlyPref = $state<boolean | null>(null);
  #geom = $state<Record<string, Track>>({});
  #layouts = $state<Record<string, Track[]>>({});
  #corr = $state<Record<string, CorrelationSettings>>({});

  /** track layout of the open project (created from its curves the first time) */
  get tracks(): Track[] {
    const key = project.summary?.name ?? '';
    const have = this.#layouts[key];
    if (have) return have;
    // Not stored yet: build once (plain cache, so reading never writes reactive state).
    let auto = this.#auto.get(key);
    if (!auto) {
      auto = autoLayout(project.summary?.curves ?? []);
      this.#auto.set(key, auto);
    }
    return auto;
  }
  #auto = new Map<string, Track[]>();
  set tracks(t: Track[]) {
    this.#layouts[project.summary?.name ?? ''] = t;
  }
  resetLayout() {
    const key = project.summary?.name ?? '';
    this.#auto.delete(key);
    delete this.#layouts[key];
  }

  /** the slim geometry track (INCL, optionally TVDUNC), editable like any other track */
  get geomTrack(): Track {
    return this.#geom[project.summary?.name ?? ''] ?? GEOMETRY_TRACK;
  }
  set geomTrack(t: Track) {
    this.#geom[project.summary?.name ?? ''] = t;
  }

  get corr(): CorrelationSettings {
    const key = project.summary?.name ?? '';
    return this.#corr[key] ?? defaultCorrelation();
  }
  setCorr(patch: Partial<CorrelationSettings>) {
    this.#corr[project.summary?.name ?? ''] = { ...this.corr, ...patch };
  }
}

function defaultCorrelation(): CorrelationSettings {
  const s = project.summary;
  const curves = s?.curves ?? [];
  const pick = (fams: string[]) => curves.find((c) => c.kind === 'continuous' && fams.includes(c.family))?.name;
  const chosen = [pick(['gr']) ?? pick(['vsh']), pick(['porosity'])].filter((c): c is string => !!c);
  const firstFocus = project.primaryZone;
  return {
    wells: null,
    curves: chosen.length ? chosen : curves.filter((c) => c.kind === 'continuous').slice(0, 1).map((c) => c.name),
    order: 'project',
    datum: firstFocus ? `zone:${firstFocus}` : 'tvdss',
  };
}

/** Inclination 0-90 deg: where the hole builds angle and goes horizontal. */
const GEOMETRY_TRACK: Track = {
  id: GEOMETRY_ID,
  kind: 'curves',
  curves: [{ curve: 'INCL', left: 0, right: 90, log: false, fill: 'left', cut: null }],
  crossover: false,
  weight: 0.8,
};

export const logs = new LogsStore();
