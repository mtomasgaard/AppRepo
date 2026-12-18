/**
 * After a change the assistant made (the user approved it), bring the app's own state up to
 * date - through the same paths the views use after their own changes:
 *
 *   project / grid      project.refreshSummary()  (a replaced project: project.reloadOpened(), the
 *                       full "a project was opened" path - filter, marking, chain reset)
 *   exclusions/quality  quality.refresh()          (edits + geometry, quality.revision -> every
 *                       analysis query refetches, as after an exclusion made in the Log viewer)
 *   workflow            chain.refresh()            (the model strip)
 *   modelProperties     modeling.revision++        (the Modelling view re-reads its grid listing)
 *   saturation          the Simulation model view re-reads its set-up (contacts, model)
 *   volumes             sr.rev++                   (its queries refetch)
 *   any chain scope     chain.revision++           (Modelling / Simulation model refetch what they
 *                       show, as after an update of the chain)
 *
 * The calls are ordinary tracked calls: `whenIdle()` waits for them.
 */
import type { RefreshScope } from '$lib/api/types.assistant';
import { project } from '$lib/state/project.svelte';
import { quality } from '$lib/state/quality.svelte';
import { chain } from '$lib/workflow/chain.svelte';
import { modeling } from '$views/modeling/store.svelte';
import { sr } from '$views/simready/store.svelte';

const REPLACES_PROJECT = new Set(['open_sample', 'open_project', 'import_data']);

export async function refreshAfter(scopes: RefreshScope[], method = ''): Promise<void> {
  const has = (s: RefreshScope) => scopes.includes(s);
  if (REPLACES_PROJECT.has(method)) {
    await project.reloadOpened(); // the stores reset themselves on load (filter, marking, chain, quality)
    return;
  }
  const jobs: Promise<unknown>[] = [];
  if (has('project') || has('grid') || has('modelProperties')) jobs.push(project.refreshSummary());
  if (has('exclusions') || has('quality')) jobs.push(quality.refresh());
  if (has('workflow')) jobs.push(chain.refresh());
  await Promise.all(jobs);
  if (has('modelProperties')) modeling.revision++;
  if (has('saturation') && sr.generation >= 0) {
    sr.generation = -1; // read the saved contacts / model again
    void sr.ensure();
  }
  if (has('volumes')) sr.rev++;
  if (has('workflow') || has('modelProperties') || has('saturation') || has('volumes')) chain.revision++;
}
