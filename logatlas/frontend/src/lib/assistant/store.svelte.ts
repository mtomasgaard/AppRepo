/**
 * The assistant panel's state: the conversation built from the event log, the poll loop, and
 * everything the panel sends (docs/assistant.md section 9; wire types in types.assistant.ts).
 *
 *   import { assistant } from '$lib/assistant/store.svelte';
 *   assistant.init()            // once at start: ONE assistant_status (state 'off' = no button)
 *   assistant.toggle()          // open / close the panel
 *   assistant.send(text)        // with the view context (context.ts)
 *   assistant.respond(id, 'once' | 'session' | 'deny')  /  assistant.answer(id, text)
 *   assistant.cancel() / assistant.reset() / assistant.undo(item)
 *
 * Polling: only while a turn runs (state starting / running / waiting), whether the panel is open
 * or not - so view actions, refreshes and approval cards keep arriving - and never while idle.
 * Every assistant_* call is made with `track: false`: it is not app state, so `whenIdle()` (the
 * e2e harness's "settled") neither waits for a running conversation nor flaps with its polls.
 * What a poll triggers in the app (view actions, refreshes) goes through ordinary tracked calls.
 */
import { SvelteMap } from 'svelte/reactivity';
import { call, toApiError, type ApiCallError } from '$lib/api/client';
import type {
  AssistantEvent,
  AssistantPoll,
  AssistantSettings,
  AssistantState,
  AssistantStatus,
  AssistantTools,
  Pending,
  ToolKind,
  UiAction,
} from '$lib/api/types.assistant';
import { applyAction, restore, snapshot, type Snapshot } from '$lib/state/apply';
import { currentContext } from './context';
import { refreshAfter } from './refresh';

export interface Call {
  callId: string;
  tool: string;
  kind: ToolKind;
  args: Record<string, unknown>;
  t: number;
  status?: 'ok' | 'error' | 'denied';
  summary?: string;
  sent?: string;
  bytes?: number;
  truncated?: boolean;
  ms?: number | null;
}

type Ev<T extends AssistantEvent['type']> = Extract<AssistantEvent, { type: T }>;

export type Item = { id: number; turnId: string | null } & (
  | { k: 'user'; text: string }
  | { k: 'text'; text: string; live: boolean }
  /** read tools of a turn, folded into one row */
  | { k: 'reads'; calls: Call[] }
  /** view actions of a turn, one row with one Undo */
  | { k: 'view'; calls: Call[]; actions: UiAction[]; undone: boolean }
  /** one change; `approval` once the user was asked */
  | { k: 'change'; call: Call; sentence: string | null; decision: string | null; refreshed: boolean }
  | { k: 'question'; question: string; answer: string | null | undefined }
  | { k: 'chart'; chartId: string; title: string; svg: string; provenance: Ev<'chart'>['provenance']; marks: number }
  | { k: 'report'; reportId: string; title: string; bytes: number; saved: string | null; saving: boolean; error: string | null }
  | { k: 'error'; kind: string; message: string; missing?: string[] }
  | { k: 'end'; status: 'cancelled' | 'error' | 'timeout' }
);

type NewItem = Item extends unknown ? (Item extends infer T ? (T extends Item ? Omit<T, 'id'> : never) : never) : never;

const BUSY: AssistantState[] = ['starting', 'running', 'waiting'];
const WIDTH_KEY = 'logatlas.assistant.width';
export const MIN_W = 300;
export const MAX_W = 720;
export const DEFAULT_W = 420;

function readWidth(): number {
  try {
    const v = Number(localStorage.getItem(WIDTH_KEY));
    if (Number.isFinite(v) && v >= MIN_W && v <= MAX_W) return v;
  } catch {
    /* storage unavailable (file:// in some webviews) */
  }
  return DEFAULT_W;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const untracked = <T>(method: string, params: object = {}) => call<T>(method, params, { track: false });

class AssistantStore {
  /** the last full status (assistant_status / assistant_settings) */
  status = $state.raw<AssistantStatus | null>(null);
  state = $state<AssistantState | null>(null);
  label = $state('');
  pending = $state.raw<Pending[]>([]);
  open = $state(false);
  width = $state(readWidth());
  items = $state<Item[]>([]);
  /** a call of the panel failed (send, respond, poll ...): one quiet line, details on demand */
  callError = $state.raw<ApiCallError | null>(null);
  sending = $state(false);
  settings = $state.raw<AssistantSettings | null>(null);
  tools = $state.raw<AssistantTools | null>(null);
  models = $state.raw<{ id: string; name: string }[] | null>(null);
  /** poll requests made (tests: no polling while idle) */
  polls = 0;

  #seq = 0;
  /** events up to this seq were already handled before this page existed: shown, never re-applied */
  #historyUntil = 0;
  #historyLoaded = false;
  #looping = false;
  #nextId = 1;
  /** reactive: the action can arrive a poll after its row was drawn, and the row then needs its Undo */
  #snapshots = new SvelteMap<number, Snapshot>();
  #inited: Promise<void> | null = null;

  get busy(): boolean {
    return this.state !== null && BUSY.includes(this.state);
  }
  /** the button exists */
  get available(): boolean {
    return this.state !== null && this.state !== 'off';
  }
  get conversation(): boolean {
    return this.available && this.state !== 'unavailable';
  }
  get simulated(): boolean {
    return this.status?.backend === 'simulated';
  }

  // ------------------------------------------------------------------ lifecycle
  /** One cheap assistant_status at start (no SDK import, no thread on the Python side). */
  init(): Promise<void> {
    this.#inited ??= (async () => {
      try {
        const st = await untracked<AssistantStatus>('assistant_status');
        this.#setStatus(st);
        this.#seq = this.#historyUntil = st.seq;
        // a reload of the page while a turn runs or an approval waits: catch up
        if (this.busy || st.pending.length) {
          await this.#loadHistory();
          void this.#loop();
        }
      } catch {
        this.state = null; // no assistant endpoints in this backend: no button
      }
    })();
    return this.#inited;
  }

  toggle(force?: boolean) {
    const next = force ?? !this.open;
    if (next === this.open) return;
    this.open = next;
    if (next) void this.#onOpen();
  }

  async #onOpen() {
    await this.init();
    try {
      this.#setStatus(await untracked<AssistantStatus>('assistant_status'));
      if (!this.#historyLoaded) await this.#loadHistory();
      if (this.busy) void this.#loop();
    } catch (e) {
      this.callError = toApiError(e, 'assistant_status');
    }
  }

  setWidth(w: number) {
    this.width = Math.round(Math.max(MIN_W, Math.min(MAX_W, w)));
    try {
      localStorage.setItem(WIDTH_KEY, String(this.width));
    } catch {
      /* not remembered - fine */
    }
  }

  #setStatus(st: AssistantStatus) {
    this.status = st;
    this.state = st.state;
    this.label = st.label;
    this.pending = st.pending ?? [];
  }

  /** the conversation so far (events from the log), shown but not re-applied */
  async #loadHistory() {
    const r = await untracked<AssistantPoll>('assistant_poll', { after: 0, waitMs: 0 });
    this.#historyLoaded = true;
    this.items = [];
    this.#snapshots.clear();
    // what this page already handled (or what happened before it existed) is history; anything
    // newer is applied as it comes
    this.#historyUntil = Math.max(this.#historyUntil, this.#seq);
    this.#seq = 0;
    this.#ingest(r);
  }

  // ------------------------------------------------------------------ the poll loop
  async #loop() {
    if (this.#looping) return;
    this.#looping = true;
    let failures = 0;
    try {
      while (this.busy) {
        const t0 = performance.now();
        try {
          this.polls++;
          const r = await untracked<AssistantPoll>('assistant_poll', { after: this.#seq, waitMs: 300 });
          failures = 0;
          if (r.gap) {
            // events were dropped from the log since our last one: rebuild from what is left
            this.#historyUntil = r.seq;
            await this.#loadHistory();
          } else this.#ingest(r);
        } catch (e) {
          this.callError = toApiError(e, 'assistant_poll');
          if (++failures >= 5) break; // the bridge is gone: stop, the panel says so
          await sleep(1000);
        }
        const dt = performance.now() - t0;
        if (dt < 120) await sleep(120 - dt); // a poll that returns at once never spins
      }
    } finally {
      this.#looping = false;
    }
  }

  #ingest(r: AssistantPoll) {
    for (const e of r.events) {
      if (e.seq <= this.#seq) continue;
      this.#seq = e.seq;
      this.#event(e, e.seq > this.#historyUntil);
    }
    this.state = r.state;
    this.label = r.label;
    this.pending = r.pending ?? [];
  }

  // ------------------------------------------------------------------ events -> items
  #push(item: NewItem): Item {
    const it = { ...item, id: this.#nextId++ } as Item;
    this.items.push(it);
    return this.items[this.items.length - 1];
  }
  #last(): Item | undefined {
    return this.items[this.items.length - 1];
  }
  #findCall(callId: string): { item: Item; call: Call } | null {
    for (let i = this.items.length - 1; i >= 0; i--) {
      const it = this.items[i];
      if (it.k === 'reads' || it.k === 'view') {
        const c = it.calls.find((x) => x.callId === callId);
        if (c) return { item: it, call: c };
      } else if (it.k === 'change' && it.call.callId === callId) return { item: it, call: it.call };
    }
    return null;
  }
  #closeText(turnId: string) {
    const last = this.#last();
    if (last?.k === 'text' && last.turnId === turnId) last.live = false;
  }

  #event(e: AssistantEvent, live: boolean) {
    switch (e.type) {
      case 'status':
        this.state = e.state;
        this.label = e.label;
        return;
      case 'turn_start':
        if (!this.items.some((i) => i.k === 'user' && i.turnId === e.turnId)) this.#push({ k: 'user', turnId: e.turnId, text: e.text });
        return;
      case 'message_delta': {
        const last = this.#last();
        if (last?.k === 'text' && last.live && last.turnId === e.turnId) last.text += e.text;
        else this.#push({ k: 'text', turnId: e.turnId, text: e.text, live: true });
        return;
      }
      case 'message': {
        const last = this.#last();
        if (last?.k === 'text' && last.live && last.turnId === e.turnId) {
          last.text = e.text;
          last.live = false;
        } else this.#push({ k: 'text', turnId: e.turnId, text: e.text, live: false });
        return;
      }
      case 'tool_start': {
        this.#closeText(e.turnId);
        const c: Call = { callId: e.callId, tool: e.tool, kind: e.kind, args: e.args, t: e.t };
        const last = this.#last();
        if (e.kind === 'change') this.#push({ k: 'change', turnId: e.turnId, call: c, sentence: null, decision: null, refreshed: false });
        else if (e.kind === 'view') {
          if (last?.k === 'view' && last.turnId === e.turnId && !last.undone) last.calls.push(c);
          else this.#push({ k: 'view', turnId: e.turnId, calls: [c], actions: [], undone: false });
        } else if (last?.k === 'reads' && last.turnId === e.turnId) last.calls.push(c);
        else this.#push({ k: 'reads', turnId: e.turnId, calls: [c] });
        return;
      }
      case 'tool_end': {
        const hit = this.#findCall(e.callId);
        if (!hit) return;
        Object.assign(hit.call, { status: e.status, summary: e.summary, sent: e.sent, bytes: e.bytes, truncated: e.truncated, ms: e.ms });
        return;
      }
      case 'approval_request': {
        const hit = this.#findCall(e.callId);
        if (hit?.item.k === 'change') hit.item.sentence = e.sentence;
        else this.#push({ k: 'change', turnId: e.turnId, call: { callId: e.callId, tool: e.tool, kind: 'change', args: e.args, t: e.t }, sentence: e.sentence, decision: null, refreshed: false });
        (this.#approvals[e.approvalId] = e.callId);
        return;
      }
      case 'approval_result': {
        const callId = this.#approvals[e.approvalId];
        const hit = callId ? this.#findCall(callId) : null;
        if (hit?.item.k === 'change') hit.item.decision = e.decision;
        this.pending = this.pending.filter((p) => p.id !== e.approvalId);
        return;
      }
      case 'question':
        this.#closeText(e.turnId);
        this.#push({ k: 'question', turnId: e.turnId, question: e.question, answer: undefined });
        this.#questions[e.questionId] = this.items[this.items.length - 1].id;
        return;
      case 'question_answer': {
        const id = this.#questions[e.questionId];
        const it = this.items.find((i) => i.id === id);
        if (it?.k === 'question') it.answer = e.answer;
        this.pending = this.pending.filter((p) => p.id !== e.questionId);
        return;
      }
      case 'ui_action': {
        let hit = this.#findCall(e.callId);
        if (!hit || hit.item.k !== 'view') {
          const c: Call = { callId: e.callId, tool: e.action.kind, kind: 'view', args: {}, t: e.t };
          this.#push({ k: 'view', turnId: e.turnId, calls: [c], actions: [], undone: false });
          hit = this.#findCall(e.callId)!;
        }
        const item = hit.item as Extract<Item, { k: 'view' }>;
        item.actions.push(e.action);
        if (!live) return; // shown, not applied again (it was applied when it happened)
        const snap = this.#snapshots.get(item.id) ?? {};
        try {
          snapshot(e.action, snap);
          this.#snapshots.set(item.id, snap);
          applyAction(e.action);
        } catch (err) {
          this.#push({ k: 'error', turnId: e.turnId, kind: 'tool', message: `Could not apply ${e.action.kind}: ${(err as Error).message}` });
        }
        return;
      }
      case 'refresh': {
        const hit = this.#findCall(e.callId);
        if (hit?.item.k === 'change') hit.item.refreshed = true;
        if (live) void refreshAfter(e.scopes, e.method);
        return;
      }
      case 'chart':
        this.#closeText(e.turnId);
        this.#push({ k: 'chart', turnId: e.turnId, chartId: e.chartId, title: e.title, svg: e.svg, provenance: e.provenance, marks: e.marks });
        return;
      case 'report':
        this.#closeText(e.turnId);
        this.#push({ k: 'report', turnId: e.turnId, reportId: e.reportId, title: e.title, bytes: e.bytes, saved: null, saving: false, error: null });
        return;
      case 'error':
        this.#push({ k: 'error', turnId: e.turnId, kind: e.kind, message: e.message, missing: e.missing });
        return;
      case 'turn_end':
        this.#closeText(e.turnId);
        if (e.status !== 'done') this.#push({ k: 'end', turnId: e.turnId, status: e.status });
        return;
    }
  }
  #approvals: Record<string, string> = {};
  #questions: Record<string, number> = {};

  // ------------------------------------------------------------------ what the user does
  async send(text: string): Promise<boolean> {
    text = text.trim();
    if (!text || this.sending || this.busy) return false;
    this.sending = true;
    this.callError = null;
    try {
      const r = await untracked<{ turnId: string; seq: number }>('assistant_send', { text, context: currentContext() });
      if (!this.items.some((i) => i.k === 'user' && i.turnId === r.turnId)) this.#push({ k: 'user', turnId: r.turnId, text });
      this.state = 'running';
      void this.#loop();
      return true;
    } catch (e) {
      this.callError = toApiError(e, 'assistant_send');
      return false;
    } finally {
      this.sending = false;
    }
  }

  async respond(id: string, decision: 'once' | 'session' | 'deny') {
    await this.#answer({ id, decision });
  }
  async answer(id: string, answer: string | null) {
    await this.#answer({ id, answer });
  }
  async #answer(params: { id: string; decision?: string; answer?: string | null }) {
    this.callError = null;
    const before = this.pending;
    this.pending = this.pending.filter((p) => p.id !== params.id); // the card goes at once
    try {
      await untracked('assistant_respond', params);
      void this.#loop();
    } catch (e) {
      this.pending = before;
      this.callError = toApiError(e, 'assistant_respond');
    }
  }

  async cancel() {
    try {
      await untracked('assistant_cancel');
      void this.#loop();
    } catch (e) {
      this.callError = toApiError(e, 'assistant_cancel');
    }
  }

  async reset() {
    try {
      const r = await untracked<{ reset: boolean; seq: number }>('assistant_reset');
      this.items = [];
      this.#snapshots.clear();
      this.#approvals = {};
      this.#questions = {};
      this.pending = [];
      this.callError = null;
      this.#seq = this.#historyUntil = r.seq;
      this.#setStatus(await untracked<AssistantStatus>('assistant_status'));
    } catch (e) {
      this.callError = toApiError(e, 'assistant_reset');
    }
  }

  /** Put back what the view actions of this row replaced. */
  undo(item: Item) {
    if (item.k !== 'view' || item.undone) return;
    const snap = this.#snapshots.get(item.id);
    if (snap) restore(snap);
    item.undone = true;
  }
  canUndo(item: Item): boolean {
    return item.k === 'view' && !item.undone && this.#snapshots.has(item.id);
  }

  // ------------------------------------------------------------------ reports, settings
  async report(reportId: string): Promise<string> {
    const r = await untracked<{ html: string }>('assistant_report', { reportId });
    return r.html;
  }
  async saveReport(item: Item) {
    if (item.k !== 'report') return;
    item.saving = true;
    item.error = null;
    try {
      const r = await untracked<{ saved: boolean; path: string | null }>('assistant_report_save', { reportId: item.reportId });
      if (r.saved) item.saved = r.path;
    } catch (e) {
      item.error = toApiError(e, 'assistant_report_save').message;
    } finally {
      item.saving = false;
    }
  }

  async loadSettings() {
    try {
      const [s, t] = await Promise.all([
        untracked<{ settings: AssistantSettings; status: AssistantStatus }>('assistant_settings'),
        this.tools ? Promise.resolve(this.tools) : untracked<AssistantTools>('assistant_tools'),
      ]);
      this.settings = s.settings;
      this.#setStatus(s.status);
      this.tools = t;
      this.models = s.status.models;
    } catch (e) {
      this.callError = toApiError(e, 'assistant_settings');
    }
  }
  /** the backend's model list - starts the backend, so only on request */
  async loadModels() {
    try {
      this.models = (await untracked<{ models: { id: string; name: string }[] }>('assistant_models')).models;
    } catch (e) {
      this.callError = toApiError(e, 'assistant_models');
    }
  }
  async patch(patch: Record<string, unknown>) {
    this.callError = null;
    try {
      const r = await untracked<{ settings: AssistantSettings; status: AssistantStatus }>('assistant_settings', { patch });
      this.settings = r.settings;
      this.#setStatus(r.status);
      if ('mode' in patch) this.models = null;
    } catch (e) {
      this.callError = toApiError(e, 'assistant_settings');
    }
  }
  /** The scripted stand-in (no language model): `mode: 'simulated'`; off again: back to `auto`. */
  demo(on: boolean) {
    return this.patch({ mode: on ? 'simulated' : 'auto' });
  }
}

export const assistant = new AssistantStore();
