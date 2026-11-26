/**
 * The live model chain, shared by every view (module-level state).
 *
 *   import { chain } from '$lib/workflow/chain.svelte';
 *   await chain.ran('PHIT_model', 'Porosity');  // after a view ran a step itself: refresh, and with
 *                                               // "Update downstream" on, re-run what depends on it
 *   chain.status / chain.node(id) / chain.byStage('porosity')
 *   chain.running / chain.queue / chain.round   // progress of an update, per step
 *   await chain.update()                        // re-run every out-of-date step (one click)
 *   await chain.rebuild()                       // regenerate the whole model (after reopening)
 *   chain.revision                              // bumps after an update re-ran something: refetch
 *
 * The backend records every run of a chain endpoint by itself (logatlas/workflow); this store only
 * reads the graph and drives updates ONE STEP PER CALL, so the strip can show progress per step.
 * The global data filter is an input of the modelling steps and is sent with every call.
 */
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type {
  WorkflowNode,
  WorkflowRan,
  WorkflowStage,
  WorkflowStatus,
  WorkflowUpdate,
} from '$lib/api/types.workflow';
import { filter } from '$lib/state/filter.svelte';
import { project } from '$lib/state/project.svelte';
import { ui } from '$lib/state/ui.svelte';

/** One update round: what triggered it, and per step what happened. */
export interface ChainRound {
  trigger: string;
  /** the step whose run started the round (it is not "not affected") */
  origin: string | null;
  /** step ids planned, in order */
  planned: string[];
  ran: WorkflowRan[];
  skipped: { id: string; reason: string }[];
  startedAt: number;
  finishedAt: number | null;
  error: ApiCallError | null;
}

/** Which view owns a stage (for "open this step"). */
export const STAGE_VIEW: Record<WorkflowStage, 'modeling' | 'simready'> = {
  facies: 'modeling', porosity: 'modeling', permeability: 'modeling', ntg: 'modeling', property: 'modeling',
  sw: 'simready', derived: 'simready', volumes: 'simready',
};

class ChainStore {
  status = $state.raw<WorkflowStatus | null>(null);
  error = $state.raw<ApiCallError | null>(null);
  /** step being re-run right now, and the steps still to come in this round */
  running = $state<string | null>(null);
  queue = $state<string[]>([]);
  round = $state.raw<ChainRound | null>(null);
  /** bumps whenever an update re-ran something (views refetch what they show) */
  revision = $state(0);
  /** a step to open, set by the strip; the owning view selects it and clears this */
  focus = $state<{ stage: WorkflowStage; id: string } | null>(null);
  #seq = 0;
  #again: { trigger: string; from?: string } | null = null;

  get autoUpdate(): boolean {
    return this.status?.autoUpdate ?? true;
  }
  get nodes(): WorkflowNode[] {
    return this.status?.nodes ?? [];
  }
  get busy(): boolean {
    return this.running !== null || this.queue.length > 0;
  }
  /** steps not current (stale, failed or never run) */
  get outOfDate(): WorkflowNode[] {
    return this.nodes.filter((n) => n.state !== 'current');
  }
  /** steps whose outputs are not in the grid (a reopened project): "Rebuild model" */
  get missing(): WorkflowNode[] {
    return this.nodes.filter((n) => n.missing.length > 0);
  }

  node(id: string | null | undefined): WorkflowNode | null {
    return (id && this.nodes.find((n) => n.id === id)) || null;
  }
  byStage(stage: WorkflowStage): WorkflowNode[] {
    return this.nodes.filter((n) => n.stage === stage);
  }
  /** the step that writes property (or set) `name` */
  producing(name: string | null | undefined): WorkflowNode | null {
    if (!name) return null;
    return this.nodes.find((n) => n.outputs.includes(name) || n.set === name) ?? null;
  }

  async refresh(): Promise<WorkflowStatus | null> {
    if (!project.summary || !project.has('workflow_status')) return null;
    const id = ++this.#seq;
    try {
      const s = await call<WorkflowStatus>('workflow_status', { filter: filter.value });
      if (id === this.#seq && !this.busy) this.status = s;
      this.error = null;
      return s;
    } catch (e) {
      if (id === this.#seq) this.error = toApiError(e, 'workflow_status');
      return null;
    }
  }

  async setAutoUpdate(on: boolean) {
    if (this.status) this.status = { ...this.status, autoUpdate: on };
    try {
      await call('workflow_settings', { autoUpdate: on });
    } catch (e) {
      this.error = toApiError(e, 'workflow_settings');
    }
  }

  /** A view ran step `id` itself. With "Update downstream" on, bring what depends on it up to date. */
  async ran(id: string, trigger?: string) {
    const s = await this.refresh();
    if (!s) return;
    if (!s.autoUpdate) {
      this.round = null; // the last round's report no longer describes the model
      return;
    }
    await this.update({ from: id, trigger: trigger ?? `${id} was run` });
  }

  /** Re-run the out-of-date steps (downstream of `from`, or all of them), one call per step. */
  async update(opts: { from?: string; trigger?: string } = {}) {
    const trigger = opts.trigger ?? (opts.from ? `update after ${opts.from}` : 'update');
    if (this.busy) {
      // a run finished while an update was going: do another round when this one ends
      this.#again = { trigger, from: opts.from };
      return;
    }
    const s = await this.refresh();
    if (!s) return;
    const scope = opts.from ? downstreamOf(s.nodes, opts.from) : null;
    const planned = s.nodes.filter((n) => n.state !== 'current' && (!scope || scope.has(n.id))).map((n) => n.id);
    if (!planned.length) return;
    const round: ChainRound = {
      trigger, origin: opts.from ?? null, planned, ran: [], skipped: [], startedAt: performance.now(), finishedAt: null, error: null,
    };
    this.round = round;
    this.queue = [...planned];
    let changed = false;
    try {
      for (const id of planned) {
        this.queue = this.queue.filter((q) => q !== id);
        this.running = id;
        const r = await call<WorkflowUpdate>('workflow_update', { ids: [id], filter: filter.value });
        this.status = r;
        round.ran = [...round.ran, ...r.ran];
        round.skipped = [...round.skipped, ...r.skipped];
        changed ||= r.ran.some((x) => x.ok);
        this.round = { ...round };
      }
    } catch (e) {
      round.error = toApiError(e, 'workflow_update');
    } finally {
      this.running = null;
      this.queue = [];
      round.finishedAt = performance.now();
      this.round = { ...round };
    }
    if (changed) {
      await project.refreshSummary();
      this.revision++;
    }
    const again = this.#again;
    this.#again = null;
    if (again) await this.update(again);
  }

  /** Regenerate every out-of-date step (after reopening a project: all computed properties). */
  rebuild() {
    return this.update({ trigger: 'rebuild of the model' });
  }

  /** Open a step in the view that owns it. */
  open(n: WorkflowNode) {
    this.focus = { stage: n.stage, id: n.id };
    ui.view = STAGE_VIEW[n.stage];
  }

  reset() {
    this.status = null;
    this.round = null;
    this.running = null;
    this.queue = [];
    this.focus = null;
    this.error = null;
  }
}

/** `id` and every step downstream of it. */
export function downstreamOf(nodes: WorkflowNode[], id: string): Set<string> {
  const out = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const n of nodes) {
      if (!out.has(n.id) && n.upstream.some((u) => out.has(u))) {
        out.add(n.id);
        grew = true;
      }
    }
  }
  return out;
}

export const chain = new ChainStore();
project.onLoad(() => {
  chain.reset();
  void chain.refresh();
});
