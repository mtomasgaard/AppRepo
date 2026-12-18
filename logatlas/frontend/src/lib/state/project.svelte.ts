/**
 * The open project and app-level info.
 *
 *   import { project } from '$lib/state/project.svelte';
 *   project.summary        // ProjectSummary | null  (reactive)
 *   project.info           // AppInfo (samples, capabilities) once loaded
 *   project.well('A-1')    // WellInfo | undefined
 *   project.curve('PHIT')  // CurveInfo | undefined
 *   project.has('variogram') // is that API method available in this backend?
 *   project.generation     // increments whenever a (new) project is loaded -
 *                          // include it in query params if a view caches per project
 *   project.loadGrid()     // load the project's declared grid ("Load grid"); also started by
 *                          // itself in the background when such a project opens
 *   project.gridBusy / project.gridError
 */
import { bridgeReady, call, toApiError, type ApiCallError } from '$lib/api/client';
import type { AppInfo, CurveInfo, ProjectSummary, WellInfo, ZoneInfo } from '$lib/api/types';

export type BridgeStatus = 'waiting' | 'ready' | 'missing';
const BRIDGE_TIMEOUT_MS = 4000;

class ProjectState {
  /** bridge to Python: 'missing' after a few seconds without one (plain browser) */
  bridge = $state<BridgeStatus>('waiting');
  info = $state.raw<AppInfo | null>(null);
  summary = $state.raw<ProjectSummary | null>(null);
  /** true while a project is being opened / imported */
  opening = $state(false);
  /** error of the last open / import attempt */
  openError = $state.raw<ApiCallError | null>(null);
  /** error during startup (app_info failed) */
  startupError = $state.raw<ApiCallError | null>(null);
  /** bumps on every successful open */
  generation = $state(0);
  /** the declared grid is being read (in the background after opening, or on request) */
  gridBusy = $state(false);
  gridStartedAt = $state(0);
  gridError = $state.raw<ApiCallError | null>(null);
  #gridRun: Promise<boolean> | null = null;
  #gridRunGen = -1;
  #methods = $state.raw<Set<string>>(new Set());

  #wellIndex = $derived(new Map((this.summary?.wells ?? []).map((w) => [w.name, w])));
  #curveIndex = $derived(new Map((this.summary?.curves ?? []).map((c) => [c.name, c])));
  #zoneIndex = $derived(new Map((this.summary?.zones ?? []).map((z) => [z.name, z])));

  well(name: string): WellInfo | undefined {
    return this.#wellIndex.get(name);
  }
  curve(name: string): CurveInfo | undefined {
    return this.#curveIndex.get(name);
  }
  zone(name: string): ZoneInfo | undefined {
    return this.#zoneIndex.get(name);
  }
  /** Is this API method registered in the running backend? */
  has(method: string): boolean {
    return this.#methods.has(method);
  }

  /** Startup sequence: app_info -> open project | startup project/sample | chooser. */
  async init() {
    const timer = setTimeout(() => {
      if (this.bridge === 'waiting') this.bridge = 'missing';
    }, BRIDGE_TIMEOUT_MS);
    await bridgeReady(); // keeps waiting: if the bridge shows up late we recover
    clearTimeout(timer);
    this.bridge = 'ready';
    try {
      const methods = await call<Record<string, unknown>>('api_methods');
      this.#methods = new Set(Object.keys(methods));
      const info = await call<AppInfo>('app_info');
      this.info = info;
      if (info.project) {
        this.#setSummary(info.project);
      } else if (info.startup?.project) {
        await this.openProject(info.startup.project);
      } else if (info.startup?.sample) {
        await this.openSample(info.startup.sample);
      }
    } catch (e) {
      this.startupError = toApiError(e);
    }
  }

  openSample(id: string) {
    return this.#open(() => call<ProjectSummary>('open_sample', { id }));
  }
  openProject(path: string) {
    return this.#open(() => call<ProjectSummary>('open_project', { path }));
  }
  importData(paths: string[]) {
    return this.#open(() => call<ProjectSummary>('import_data', { paths }));
  }

  /**
   * Re-read the summary after something changed the project in place (a grid was loaded or
   * unloaded, a property was computed or removed, zonation changed). Unlike opening a project
   * this keeps the filter and `generation` as they are.
   */
  async refreshSummary(): Promise<boolean> {
    try {
      this.summary = await call<ProjectSummary>('project_summary');
      return true;
    } catch (e) {
      this.openError = toApiError(e);
      return false;
    }
  }

  /**
   * Something outside the views (the assistant, after the user approved it) opened another
   * project or imported data: take it over exactly as if the app had opened it (filter, marking
   * and chain reset, `generation` bumps, every query re-sent).
   */
  async reloadOpened(): Promise<boolean> {
    try {
      this.#setSummary(await call<ProjectSummary>('project_summary'));
      return true;
    } catch (e) {
      this.openError = toApiError(e);
      return false;
    }
  }

  /** The zone a single-zone view should open on (the reservoir), falling back to the first zone. */
  get primaryZone(): string | null {
    const s = this.summary;
    return s?.primaryZone ?? s?.focusZones?.[0] ?? s?.zones?.[0]?.name ?? null;
  }

  /** Native file dialog (desktop only: check `info.capabilities.dialogs`). Returns [] when cancelled. */
  async pickPath(kind: 'folder' | 'files'): Promise<string[]> {
    const r = await call<{ paths: string[] }>('pick_path', { kind });
    return r?.paths ?? [];
  }

  async #open(fn: () => Promise<ProjectSummary>) {
    this.opening = true;
    this.openError = null;
    try {
      this.#setSummary(await fn());
      return true;
    } catch (e) {
      this.openError = toApiError(e);
      return false;
    } finally {
      this.opening = false;
    }
  }

  #setSummary(s: ProjectSummary) {
    this.summary = s;
    this.generation++;
    this.gridError = null;
    for (const fn of this.#listeners) fn(s);
    // UX-10: a project that declares a grid gets it without asking - read in the background
    // (grid_prefetch is not state-changing, so the wells views do not wait for it)
    if (s.gridDeclared && !s.grid && this.info?.capabilities.grid && this.has('grid_prefetch')) {
      const gen = this.generation;
      setTimeout(() => {
        if (gen === this.generation && !this.summary?.grid) void this.loadGrid();
      }, 400);
    }
  }

  /**
   * Load the project's declared grid: read it ahead (beside other calls), then attach it (a
   * moment) and refresh the summary. One run at a time; a second call waits for the first.
   */
  loadGrid(): Promise<boolean> {
    const gen = this.generation;
    if (this.#gridRun && this.#gridRunGen === gen) return this.#gridRun;
    // a run for a project opened before this one ends by itself; this one starts after it
    const before = this.#gridRun ?? Promise.resolve(false);
    this.#gridRunGen = gen;
    this.gridBusy = true;
    this.gridStartedAt = performance.now();
    this.gridError = null;
    const run = (async () => {
      await before;
      try {
        if (gen !== this.generation) return false;
        if (this.has('grid_prefetch')) await call('grid_prefetch');
        if (gen !== this.generation) return false; // another project was opened meanwhile
        await call('grid_load', {});
        if (gen !== this.generation) return false;
        return await this.refreshSummary();
      } catch (e) {
        if (gen === this.generation) this.gridError = toApiError(e, 'grid_load');
        return false;
      } finally {
        if (this.#gridRunGen === gen) {
          this.gridBusy = false;
          this.#gridRun = null;
        }
      }
    })();
    this.#gridRun = run;
    return run;
  }

  #listeners: ((s: ProjectSummary) => void)[] = [];
  /** Run `fn` whenever a project is (re)loaded - used by the filter to reset itself. */
  onLoad(fn: (s: ProjectSummary) => void) {
    this.#listeners.push(fn);
  }
}

export const project = new ProjectState();
