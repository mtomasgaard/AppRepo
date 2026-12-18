/**
 * Global application state shared by every view (Svelte 5 runes, module-level).
 *
 *   app.summary            project summary (null until a project is open)
 *   app.runA / app.runB    run ids; compare: 'none' | 'run' (A - B) | 'step' (step - refStep)
 *   app.step               the report step the time bar shows (index into runA's dates)
 *   app.prop, app.k0/k1    property and layer range for map / 3D / sections
 *   app.well / app.cell    selection shared by views (linked)
 *   app.ens / app.ensStat  ensemble shown as fans / statistic maps (null: off)
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type { EnsStat, ProjectSummary, RunInfo } from '$lib/api/types';

export type ViewId = 'overview' | 'map' | 'view3d' | 'series' | 'wells' | 'section' | 'compare' | 'scenarios';
export type Compare = 'none' | 'run' | 'step';

class AppState {
  summary = $state.raw<ProjectSummary | null>(null);
  generation = $state(0);
  bridge = $state<'waiting' | 'ready' | 'missing'>('waiting');
  busy = $state<string | null>(null);
  error = $state<ApiCallError | null>(null);
  view = $state<ViewId>('overview');
  theme = $state<'light' | 'dark'>('dark');

  runA = $state<string | null>(null);
  runB = $state<string | null>(null);
  compare = $state<Compare>('none');
  refStep = $state(0);
  step = $state(0);
  playing = $state(false);
  speed = $state(3); // steps per second
  prop = $state('SOIL');
  k0 = $state(0);
  k1 = $state(0);
  agg = $state<string | null>(null);
  well = $state<string | null>(null);
  cell = $state<{ i: number; j: number; k: number | null } | null>(null);
  colormap = $state<string | null>(null);
  lockedRange = $state<[number, number] | null>(null);
  ens = $state<string | null>(null);
  ensStat = $state<EnsStat>('mean');

  get run(): RunInfo | null {
    const s = this.summary;
    return s?.runs.find((r) => r.id === this.runA) ?? s?.runs[0] ?? null;
  }
  get runBInfo(): RunInfo | null {
    return this.summary?.runs.find((r) => r.id === this.runB) ?? null;
  }
  get nsteps(): number {
    return this.run?.nsteps ?? 0;
  }
  get date(): string | null {
    return this.run?.dates[this.step] ?? null;
  }
  get dateMs(): number | null {
    const d = this.date;
    return d ? Date.parse(d + 'T00:00:00Z') : null;
  }
  get propInfo() {
    const r = this.run;
    return r?.props.find((p) => p.name === this.prop) ?? this.summary?.static.find((p) => p.name === this.prop) ?? null;
  }
  get isDynamic(): boolean {
    const k = this.propInfo?.kind;
    return k === 'dynamic' || k === 'derived';
  }
  /** compare params for engine calls */
  get diffParams(): { diff?: string; runB?: string; refStep?: number } {
    if (this.compare === 'run' && this.runB && this.runB !== this.runA) return { diff: 'run', runB: this.runB };
    if (this.compare === 'step') return { diff: 'step', refStep: this.refStep };
    return {};
  }

  async init(): Promise<void> {
    try {
      const { bridgeReady } = await import('$lib/api/client');
      const t = setTimeout(() => {
        if (this.bridge === 'waiting') this.bridge = 'missing';
      }, 6000);
      await bridgeReady();
      clearTimeout(t);
      this.bridge = 'ready';
      const info = await call<{ startup: { project?: string | null; sample?: string | null } }>('app_info');
      const st = info.startup ?? {};
      if (st.project) await this.open('open_project', { path: st.project });
      else if (st.sample) await this.open('open_sample', { id: st.sample });
    } catch (e) {
      this.error = toApiError(e);
    }
  }

  async open(method: 'open_project' | 'open_sample', params: object): Promise<void> {
    this.busy = method === 'open_sample' ? 'Preparing sample…' : 'Opening…';
    this.error = null;
    try {
      const s = await call<ProjectSummary>(method, params);
      this.apply(s);
      if (this.view === 'overview') this.view = 'map';
    } catch (e) {
      this.error = toApiError(e);
    } finally {
      this.busy = null;
    }
  }

  apply(s: ProjectSummary): void {
    this.summary = s;
    this.generation++;
    // prefer runs that are not realisations for A / B; an ensemble of 10+ starts switched on
    const plain = s.runs.filter((x) => !x.ensemble);
    const r = plain[0] ?? s.runs[0];
    this.runA = r?.id ?? null;
    this.runB = (plain[1] ?? s.runs.find((x) => x.id !== r?.id))?.id ?? null;
    const big = (s.ensembles ?? []).find((e) => e.members.length >= 10);
    this.ens = big?.name ?? null;
    this.ensStat = 'mean';
    this.compare = 'none';
    this.step = r ? r.nsteps - 1 : 0;
    this.refStep = 0;
    this.k0 = 0;
    this.k1 = s.grid.nz - 1;
    const names = new Set((r?.props ?? []).map((p) => p.name));
    this.prop = names.has('SOIL') ? 'SOIL' : names.has('PRESSURE') ? 'PRESSURE' : (r?.props[0]?.name ?? s.static[0]?.name ?? 'PORO');
    this.well = null;
    this.cell = null;
    this.lockedRange = null;
  }

  setRunA(id: string): void {
    const old = this.date;
    this.runA = id;
    const r = this.run;
    if (r && old) {
      // keep the date: the step of the new run at or before the old date
      let s = 0;
      r.dates.forEach((d, i) => {
        if (d <= old) s = i;
      });
      this.step = s;
    } else if (r) this.step = Math.min(this.step, r.nsteps - 1);
    if (this.runB === id) this.runB = this.summary?.runs.find((x) => x.id !== id)?.id ?? null;
  }

  stepBy(d: number): void {
    const n = this.nsteps;
    if (!n) return;
    this.step = Math.min(n - 1, Math.max(0, this.step + d));
  }
}

export const app = new AppState();
