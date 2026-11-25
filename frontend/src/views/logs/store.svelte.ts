/**
 * Log viewer state that survives navigating away from the view (module-level, in memory
 * only). Track layouts and correlation settings are remembered per project name.
 */
import { project } from '$lib/state/project.svelte';
import { autoLayout, type Track } from './tracks';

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
  axis = $state<DepthAxis>('md');
  showFilter = $state(false);
  showPicks = $state(true);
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
  const firstFocus = s?.focusZones[0] ?? s?.zones[0]?.name;
  return {
    wells: null,
    curves: chosen.length ? chosen : curves.filter((c) => c.kind === 'continuous').slice(0, 1).map((c) => c.name),
    order: 'project',
    datum: firstFocus ? `zone:${firstFocus}` : 'tvdss',
  };
}

export const logs = new LogsStore();
