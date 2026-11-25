<!--
  Results: the modelling properties and realisation sets of this session, with rename, remove,
  export (ROFF / GRDECL) and "open in" another view; and the hand-over to the Simulation model
  once porosity and permeability exist.
-->
<script lang="ts">
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { ModelingDescription, ModelingExport, ModelingProperties } from '$lib/api/types.modeling';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { stepOutput } from './job';
  import { cleanName, modeling } from './store.svelte';

  interface Props {
    desc: ModelingDescription | undefined;
    onchanged: () => Promise<void>;
  }
  let { desc, onchanged }: Props = $props();

  type PropEntry = ModelingProperties['properties'][number];
  const list = $derived(modeling.properties);
  const singles = $derived((list?.properties ?? []).filter((p) => !p.set));
  const sets = $derived(list?.sets ?? []);
  const byName = $derived(new Map((list?.properties ?? []).map((p) => [p.name, p])));

  let error = $state.raw<ApiCallError | null>(null);
  let message = $state<string | null>(null);
  let renaming = $state<string | null>(null);
  let newName = $state('');
  let confirmRemove = $state<string | null>(null);
  let selected = $state<Record<string, boolean>>({});
  let directory = $state('');
  let format = $state<'roff' | 'grdecl'>('roff');
  let busy = $state(false);
  const dialogs = $derived(project.info?.capabilities.dialogs ?? false);

  async function act(fn: () => Promise<string | null>) {
    busy = true;
    error = null;
    message = null;
    try {
      message = await fn();
      await onchanged();
    } catch (e) {
      error = toApiError(e);
    } finally {
      busy = false;
    }
  }
  function startRename(name: string) {
    renaming = name;
    newName = name;
  }
  function rename(e: SubmitEvent) {
    e.preventDefault();
    const from = renaming;
    const to = cleanName(newName);
    renaming = null;
    if (!from || !to || to === from) return;
    act(async () => {
      const r = await call<{ renamed: Record<string, string> }>('modeling_rename', { name: from, newName: to });
      // keep the steps pointing at the renamed property
      for (const s of Object.values(modeling.steps)) {
        if (s.outName === from) s.outName = to;
        if (s.existing === from) s.existing = to;
      }
      return `Renamed ${Object.keys(r.renamed).length === 1 ? from : `${Object.keys(r.renamed).length} properties`} to ${to}.`;
    });
  }
  function remove(name: string) {
    if (confirmRemove !== name) {
      confirmRemove = name;
      return;
    }
    confirmRemove = null;
    act(async () => {
      const r = await call<{ removed: string[] }>('modeling_remove', { name });
      return `Removed ${r.removed.join(', ')}.`;
    });
  }
  const exportNames = $derived(Object.entries(selected).filter(([n, on]) => on && byName.has(n)).map(([n]) => n));
  async function browse() {
    const p = await project.pickPath('folder');
    if (p[0]) directory = p[0];
  }
  function exportNow() {
    act(async () => {
      const r = await call<ModelingExport>('modeling_export', { names: exportNames, directory, format });
      return `Wrote ${fmt.plural(r.files.length, 'file')} to ${r.directory}.`;
    });
  }
  function intervalsText(p: PropEntry) {
    if (p.derivedFrom) return `from ${p.derivedFrom.facies} (codes ${p.derivedFrom.netCodes.join(', ')}) · whole grid`;
    return p.intervals.map((i) => `${i.interval}${i.algorithm ? ` · ${i.algorithm}` : ''}${i.seed !== null ? ` · seed ${i.seed}` : ''}${i.nRealizations ? ` · ${i.nRealizations} real.` : ''}`).join('; ');
  }
  const ROLE: Record<string, string> = {
    property: 'model',
    realization: 'realisation',
    mean: 'mean',
    std: 'std',
    p10: 'P10 (low) · summary',
    p50: 'P50 · summary',
    p90: 'P90 (high) · summary',
    probability: 'probability',
    mode: 'most probable',
    krigingStd: 'kriging std',
  };
  const poro = $derived(stepOutput('porosity', desc));
  const perm = $derived(stepOutput('permeability', desc));
  const ready = $derived(!!poro && !!perm);
</script>

{#snippet row(p: PropEntry)}
  <li class="prop">
    <label class="chk"><input type="checkbox" bind:checked={selected[p.name]} aria-label="Select {p.name} for export" /></label>
    <div class="main">
      {#if renaming === p.name}
        <form onsubmit={rename} class="ren">
          <!-- svelte-ignore a11y_autofocus -->
          <input class="text" bind:value={newName} autofocus aria-label="New name" onkeydown={(e) => e.key === 'Escape' && (renaming = null)} />
          <Button size="sm" type="submit">Rename</Button>
        </form>
      {:else}
        <div class="name"><span class="mono">{p.name}</span> <span class="role" title={p.label ?? undefined}>{ROLE[p.role ?? 'property'] ?? p.role}{p.kind === 'facies' ? ' · facies' : ''}{p.isSummary && !(p.role ?? '').startsWith('p') ? ' · summary' : ''}</span></div>
        <div class="sub">{p.curve ? `${p.curve} · ` : ''}{intervalsText(p)}</div>
      {/if}
    </div>
    <div class="btns">
      <Button size="sm" variant="ghost" onclick={() => startRename(p.name)} disabled={busy} aria-label="Rename {p.name}">Rename</Button>
      <IconButton icon="x" size="sm" label={confirmRemove === p.name ? `Click again to remove ${p.name}` : `Remove ${p.name}`} pressed={confirmRemove === p.name} onclick={() => remove(p.name)} disabled={busy} />
    </div>
  </li>
{/snippet}

<aside class="drawer" aria-label="Modelling results">
  <div class="head">
    <span class="t">Results</span>
    <IconButton icon="x" size="sm" label="Close results" onclick={() => (modeling.drawerOpen = false)} />
  </div>
  <div class="scroll">
    {#if error}<ErrorNotice compact {error} />{/if}
    {#if message}<p class="msg">{message}</p>{/if}

    {#if !singles.length && !sets.length}
      <p class="hint">Nothing written yet. “Run” writes the zone into a grid property; “Realisations…” writes a set and its summaries.</p>
    {/if}

    {#if singles.length}
      <h3>Properties</h3>
      <ul>{#each singles as p (p.name)}{@render row(p)}{/each}</ul>
    {/if}
    {#each sets as st (st.name)}
      <h3>Set <span class="mono">{st.name}</span> <span class="role">{st.kind} · {fmt.plural(st.realizations.length, 'stored member')}</span></h3>
      <ul>
        {#each Object.values(st.summaries).concat(st.realizations) as name (name)}
          {@const p = byName.get(name)}
          {#if p}{@render row(p)}{/if}
        {/each}
      </ul>
      <div class="setact">
        <Button size="sm" variant="ghost" onclick={() => remove(st.name)} disabled={busy}>{confirmRemove === st.name ? 'Click again to remove the whole set' : 'Remove the set'}</Button>
      </div>
    {/each}

    <h3>Look at the results</h3>
    <div class="open">
      <Button size="sm" icon="map" onclick={() => (ui.view = 'map')}>Map</Button>
      <Button size="sm" icon="view3d" onclick={() => (ui.view = 'view3d')}>3D</Button>
      <Button size="sm" icon="gridqc" onclick={() => (ui.view = 'gridqc')}>Grid QC</Button>
    </div>
    <p class="hint">Results are ordinary grid properties: pick them there by name.</p>

    <h3>Export</h3>
    <div class="exp">
      <Segmented label="Format" size="sm" bind:value={format} options={[{ value: 'roff', label: 'ROFF' }, { value: 'grdecl', label: 'GRDECL' }]} />
      <span class="path">
        <input class="text mono" bind:value={directory} placeholder="folder (relative = project folder)" spellcheck="false" aria-label="Export folder" />
        {#if dialogs}<IconButton icon="folder" size="sm" label="Choose a folder" onclick={browse} />{/if}
      </span>
      <Button size="sm" icon="download" disabled={busy || !exportNames.length || !directory.trim()} onclick={exportNow}>
        Export {exportNames.length ? fmt.plural(exportNames.length, 'property', 'properties') : 'selected'}
      </Button>
      <p class="hint">One file per property. Tick the properties above.</p>
    </div>
  </div>
  <div class="foot">
    <Button variant="primary" icon="simready" disabled={!ready} onclick={() => (ui.view = 'simready')}>Continue to Simulation model</Button>
    <p class="hint">
      {#if ready}Porosity {poro} and permeability {perm} are ready for contacts, saturation and volumes.{:else}Needs a porosity (step 2) and a permeability (step 3) property.{/if}
    </p>
  </div>
</aside>

<style>
  .drawer {
    width: 330px;
    flex: none;
    border-left: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
  }
  .t {
    font-weight: 600;
  }
  .scroll {
    flex: 1;
    overflow-y: auto;
    padding: 8px 12px 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  h3 {
    font-size: var(--fs-sm);
    font-weight: 600;
    margin: 8px 0 0;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .prop {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    padding: 5px 0;
    border-bottom: 1px solid var(--border);
  }
  .chk {
    padding-top: 2px;
  }
  .main {
    flex: 1;
    min-width: 0;
  }
  .name {
    font-size: var(--fs-sm);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .role {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    font-weight: 400;
  }
  .sub {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .btns {
    display: flex;
    gap: 2px;
  }
  .ren {
    display: flex;
    gap: 4px;
  }
  .text {
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-xs);
    background: var(--surface);
    color: var(--ink);
    padding: 0 6px;
    font-size: var(--fs-sm);
    min-width: 0;
    flex: 1;
    width: 100%;
  }
  .text:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .open,
  .setact {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .exp {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
  }
  .path {
    display: flex;
    gap: 4px;
    width: 100%;
  }
  .hint,
  .msg {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .msg {
    color: var(--ink);
    background: var(--surface-2);
    padding: 6px 8px;
    border-radius: var(--radius-sm);
  }
  .foot {
    border-top: 1px solid var(--border);
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
</style>
