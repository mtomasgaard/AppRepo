/**
 * Wire types of the AI assistant panel (logatlas/api/endpoints_assistant.py; the service is
 * logatlas/assistant/service.py; the contract is described in docs/assistant.md, "Wire contract").
 *
 * The panel is a polling client - no port, no push:
 *
 *   assistant_status()                      -> AssistantStatus        (open the panel; what is missing)
 *   assistant_send({text, context})         -> {turnId, seq}          (returns at once)
 *   assistant_poll({after: seq, waitMs})    -> AssistantPoll          (every ~300 ms while busy; waitMs <= 1000)
 *   assistant_respond({id, decision})       -> {ok, id}               (approval: 'once' | 'session' | 'deny')
 *   assistant_respond({id, answer})         -> {ok, id}               (question: text, or null = no answer)
 *   assistant_cancel() / assistant_reset()
 *   assistant_settings({patch?})            -> {settings, status}     (patch: run-time settable keys only)
 *   assistant_models() / assistant_tools() / assistant_system()
 *   assistant_chart({chartId, theme}) / assistant_report({reportId}) / assistant_report_save({reportId, path?})
 *
 * All of them are lock-free on the Python side: they answer while a change the assistant
 * started holds the project lock. `ui_action` events are for the panel to APPLY (navigate,
 * filter, marking, view settings, dock) and to offer Undo; `refresh` events tell it which app
 * state to re-fetch after a change. A backend labelled 'Simulated - no language model' is the
 * scripted stand-in: the panel must show that label.
 */
import type { Filter } from './types';
import type { Marking } from './types.marking';
import type { PanelId } from '../link/dock.svelte';

/** off: switched off; unavailable: something is missing (see `missing`); waiting: an approval or question is open */
export type AssistantState = 'off' | 'unavailable' | 'idle' | 'starting' | 'running' | 'waiting' | 'error';
export type AssistantBackend = 'copilot' | 'simulated' | null;
export type ToolKind = 'read' | 'view' | 'change';

/** Sent with every message: what the user is looking at, so "this view", "these wells" resolve. */
export interface AssistantContext {
  view?: string;
  /** the API filter in force (filter.value) */
  filter?: Filter;
  marking?: { active: boolean; label?: string | null; totals?: { nSamples?: number; nWells?: number } | null };
  selection?: { well?: string | null; zone?: string | null; curve?: string | null };
  theme?: 'light' | 'dark';
}

export interface PendingApproval {
  kind: 'approval';
  id: string;
  approvalId: string;
  turnId: string;
  callId: string;
  tool: string;
  args: Record<string, unknown>;
  /** one sentence of what will change, for the approval card */
  sentence: string;
  /** what 'allow for this conversation' remembers (a tool, or 'api_change:<endpoint>') */
  grantKey: string;
  /** false = show only Allow once / Deny: this change names a file or folder, replaces the project or
   *  removes something, so it is approved one call at a time ('session' is then taken as 'once') */
  sessionAllowed: boolean;
  /** seconds until no answer counts as 'deny' */
  expiresIn: number;
}

export interface PendingQuestion {
  kind: 'question';
  id: string;
  questionId: string;
  turnId: string;
  question: string;
  choices: string[];
  allowFreeform: boolean;
}

export type Pending = PendingApproval | PendingQuestion;

export interface AssistantStatus {
  state: AssistantState;
  backend: AssistantBackend;
  /** show it: e.g. 'GitHub Copilot (default model)', 'Company model endpoint (...)', 'Simulated - no language model' */
  label: string;
  simulated?: boolean;
  mode: 'off' | 'auto' | 'copilot' | 'simulated';
  /** what to install / configure, one line each (state 'unavailable') */
  missing: string[];
  error: string | null;
  sdkVersion: string | null;
  runtimeVersion: string | null;
  runtimePath: string | null;
  auth?: { configured?: boolean; how?: string | null; hint?: string } | null;
  transport: 'stdio' | 'inprocess';
  model: string | null;
  web: boolean;
  turn: { turnId: string; text: string } | null;
  pending: Pending[];
  /** last event seq */
  seq: number;
  grants: string[];
  /** the service's models with what choosing one needs (null = unknown): tool calling, context
   *  window in tokens, relative cost of a request, the organisation's policy for the model */
  models:
    | {
        id: string;
        name: string;
        note?: string;
        toolCalls?: boolean | null;
        vision?: boolean | null;
        reasoningEffort?: boolean | null;
        contextWindow?: number | null;
        maxPrompt?: number | null;
        maxOutput?: number | null;
        multiplier?: number | null;
        policy?: 'enabled' | 'disabled' | 'unconfigured' | string | null;
      }[]
    | null;
  loopStarted: boolean;
}

interface EventBase {
  seq: number;
  /** unix seconds */
  t: number;
}

/** Undo: the panel snapshots what it replaces before applying an action (previous = context of the message). */
export type UiAction =
  | { kind: 'navigate'; view: string }
  | {
      kind: 'set_filter';
      /** keys as window.__logatlas.setFilter takes them; reset=true first returns to the project defaults */
      patch: {
        reset?: boolean;
        zones?: string[] | null;
        wells?: string[] | null;
        cutoffs?: { curve: string; min?: number | null; max?: number | null }[];
        maxInclination?: number | null;
        maxTvdUncertainty?: number | null;
        weighting?: 'md' | 'tvd' | 'equal';
        applyExclusions?: boolean;
      };
    }
  | { kind: 'set_marking'; marking: Marking | null }
  | { kind: 'view_state'; view: 'statistics' | 'logs' | 'map' | 'spatial'; patch: Record<string, unknown> }
  | { kind: 'dock'; patch: { open?: boolean; panels?: PanelId[]; curve?: string; x?: string; y?: string; colorBy?: string; distKind?: 'hist' | 'cdf' | 'raincloud'; depthCurve?: string } }
  | { kind: 'highlight_well'; well: string | null };

/** App state to re-fetch after a change the assistant made. */
export type RefreshScope = 'project' | 'grid' | 'exclusions' | 'quality' | 'workflow' | 'modelProperties' | 'saturation' | 'volumes';

export type AssistantEvent = EventBase &
  (
    | { type: 'status'; state: AssistantState; backend: AssistantBackend; label: string }
    /** context = the exact app-context block sent to the model with the text */
    | { type: 'turn_start'; turnId: string; text: string; context: string }
    | { type: 'message_delta'; turnId: string; text: string }
    /** a complete answer (or text before tool calls); replaces the deltas collected so far */
    | { type: 'message'; turnId: string; text: string }
    | { type: 'tool_start'; turnId: string; callId: string; tool: string; args: Record<string, unknown>; kind: ToolKind }
    /** sent = exactly what went to the model (the activity view shows it) */
    | { type: 'tool_end'; turnId: string; callId: string; tool: string; status: 'ok' | 'error' | 'denied'; summary: string; sent: string; bytes: number; truncated: boolean; ms: number | null }
    | { type: 'approval_request'; turnId: string; approvalId: string; callId: string; tool: string; args: Record<string, unknown>; sentence: string; grantKey: string; sessionAllowed: boolean; timeout: number }
    | { type: 'approval_result'; approvalId: string; decision: 'once' | 'session' | 'deny' | 'timeout' | 'cancelled' }
    | { type: 'question'; turnId: string; questionId: string; question: string; choices: string[]; allowFreeform: boolean }
    | { type: 'question_answer'; questionId: string; answer: string | null }
    | { type: 'ui_action'; turnId: string; callId: string; action: UiAction; undoable: boolean; previous: { view?: string; filter?: Filter; marking?: string | null } }
    | { type: 'refresh'; turnId: string; callId: string; scopes: RefreshScope[]; generation: number; changedGeneration: boolean; method: string }
    /** svg uses the app's CSS variables (--ink, --grid, --cat-1 ...): insert it as markup in the chat */
    | { type: 'chart'; turnId: string; callId: string; chartId: string; title: string; svg: string; provenance: { filter: string; source: string; n?: number }; marks: number }
    /** drafted in the app's own folder; the user saves it with assistant_report_save */
    | { type: 'report'; turnId: string; callId: string; reportId: string; title: string; path: string; bytes: number }
    | { type: 'error'; turnId: string | null; kind: 'model' | 'tool' | 'internal' | 'timeout' | 'unavailable'; message: string; missing?: string[] }
    /** one per call to the model (Copilot backend only; the simulated backend has none) */
    | { type: 'usage'; turnId: string | null; model: string | null; inputTokens: number | null; outputTokens: number | null; cacheReadTokens: number | null; reasoningTokens: number | null; cost: number | null; requestBytes: number | null; ms: number | null }
    /** how full the model's context window is (Copilot backend only) */
    | { type: 'context'; turnId: string | null; tokens: number | null; limit: number | null; messages: number | null; systemTokens: number | null; toolDefinitionsTokens: number | null; conversationTokens: number | null }
    | { type: 'turn_end'; turnId: string; status: 'done' | 'cancelled' | 'error' | 'timeout' }
  );

export interface AssistantPoll {
  events: AssistantEvent[];
  /** pass as `after` next time */
  seq: number;
  /** events after `after` were dropped from the log: reload with after = 0 */
  gap: boolean;
  state: AssistantState;
  label: string;
  backend: AssistantBackend;
  pending: Pending[];
}

export interface AssistantSendParams {
  text: string;
  context?: AssistantContext;
}

export interface AssistantRespondParams {
  id: string;
  decision?: 'once' | 'session' | 'deny';
  answer?: string | null;
}

/** settings as the panel shows them: variable NAMES only, never secret values */
export interface AssistantSettings {
  mode: 'off' | 'auto' | 'copilot' | 'simulated';
  model: string | null;
  provider: 'github' | 'byok';
  byokType: string;
  byokBaseUrl: string | null;
  byokKeyEnv: string | null;
  githubTokenEnv: string | null;
  githubTokenSet: boolean;
  githubTokenVar: string | null;
  byokKeySet: boolean;
  transport: 'stdio' | 'inprocess';
  web: boolean;
  resultBytes: number;
  tableRows: number;
  approvalTimeout: number;
  turnTimeout: number;
  reportsDir: string | null;
  /** where each value came from: 'default' | 'file' | 'env' | 'panel' */
  sources: Record<string, string>;
  configFile: string | null;
  /** keys assistant_settings({patch}) accepts (camelCase) */
  runtimeSettable: string[];
  warnings: string[];
}

export interface AssistantToolInfo {
  name: string;
  kind: ToolKind;
  builtinInCopilot: boolean;
  description: string;
  endpoints: string[];
}

export interface AssistantTools {
  tools: AssistantToolInfo[];
  skills: { name: string; description: string }[];
}

export interface AssistantChart {
  chartId: string;
  title: string;
  svg: string;
  provenance: { filter: string; source: string; n?: number };
  spec: Record<string, unknown>;
}

export interface AssistantReport {
  reportId: string;
  title: string;
  path: string;
  bytes: number;
  html: string;
}
