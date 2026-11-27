/**
 * What the user looks at, sent with every message (docs/assistant.md, section 9): the view, the
 * filter in force, the marking, the selection (highlighted well; the view's own curve and zone
 * where it has them) and the theme. "This view", "these wells" resolve against it.
 */
import type { AssistantContext } from '$lib/api/types.assistant';
import { filter } from '$lib/state/filter.svelte';
import { marking } from '$lib/state/marking.svelte';
import { ui } from '$lib/state/ui.svelte';
import { VIEW_STATE, viewState } from '$lib/state/apply';

const str = (v: unknown) => (typeof v === 'string' && v ? v : null);

export function currentContext(): AssistantContext {
  const view = ui.view;
  const vs = view in VIEW_STATE ? viewState(view) : {};
  const t = marking.totals;
  // filter.value carries `rev` (a refetch counter, not a rule): not part of what the user filtered
  const { rev: _rev, ...flt } = JSON.parse(JSON.stringify(filter.value)) as Record<string, unknown>;
  return {
    view,
    filter: flt,
    marking: {
      active: marking.active,
      label: marking.active ? marking.label : null,
      totals: t ? { nSamples: t.nMarked, nWells: t.nWells } : null,
    },
    selection: { well: ui.highlightedWell ?? str(vs.well), zone: str(vs.zone), curve: str(vs.curve) },
    theme: ui.theme,
  };
}
