<!--
  Pick a project: bundled samples, native dialogs (desktop only) and a path field
  that always works.
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import { project } from '$lib/state/project.svelte';
  import { toApiError, type ApiCallError } from '$lib/api/client';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';

  interface Props {
    oncancel?: () => void;
  }
  let { oncancel }: Props = $props();

  const info = $derived(project.info);
  const dialogs = $derived(!!info?.capabilities.dialogs);
  let path = $state('');
  let mode = $state<'folder' | 'files'>('folder');
  let pickError = $state<ApiCallError | null>(null);
  let busyId = $state<string | null>(null);

  async function openSample(id: string) {
    busyId = id;
    await project.openSample(id);
    busyId = null;
  }
  async function pick(kind: 'folder' | 'files') {
    pickError = null;
    try {
      const paths = await project.pickPath(kind);
      if (!paths.length) return;
      if (kind === 'folder') await project.openProject(paths[0]);
      else await project.importData(paths);
    } catch (e) {
      pickError = toApiError(e);
    }
  }
  async function submitPath(e: SubmitEvent) {
    e.preventDefault();
    const p = path.trim();
    if (!p) return;
    if (mode === 'folder') await project.openProject(p);
    else await project.importData(p.split(/\n|;/).map((s) => s.trim()).filter(Boolean));
  }
</script>

<div class="chooser">
  <header>
    <div>
      <h1>Open a project</h1>
      <p class="muted">Start with a bundled public sample, or point LogAtlas at your own wells.</p>
    </div>
    {#if oncancel}<Button variant="ghost" icon="x" onclick={oncancel}>Close</Button>{/if}
  </header>

  {#if project.openError}
    <ErrorNotice error={project.openError} title="The project could not be opened" />
  {/if}

  <section>
    <h2>Sample projects</h2>
    <div class="samples">
      {#each info?.samples ?? [] as s (s.id)}
        <button
          type="button"
          class="sample"
          disabled={!s.available || project.opening}
          onclick={() => openSample(s.id)}
          aria-busy={busyId === s.id}
        >
          <div class="s-head">
            <span class="s-name">{s.name}</span>
            {#if s.hasGrid}<span class="tag">3D grid</span>{/if}
            {#if !s.available}<span class="tag warn">not installed</span>{/if}
          </div>
          <p class="s-desc">{s.description}</p>
          <span class="s-act">
            {#if busyId === s.id}Opening…{:else if s.available}Open sample <Icon name="chevronRight" size={14} />{:else}Files missing - run the sample fetch script{/if}
          </span>
        </button>
      {:else}
        <p class="muted">No bundled samples in this installation.</p>
      {/each}
    </div>
  </section>

  <section>
    <h2>Your data</h2>
    <div class="own">
      {#if dialogs}
        <div class="dlg">
          <Button icon="folder" onclick={() => pick('folder')} disabled={project.opening}>Open folder…</Button>
          <Button icon="file" onclick={() => pick('files')} disabled={project.opening}>Import files…</Button>
        </div>
        {#if pickError}<ErrorNotice error={pickError} compact />{/if}
      {/if}
      <form class="pathform" onsubmit={submitPath}>
        <Segmented
          label="Path type"
          bind:value={mode}
          options={[
            { value: 'folder', label: 'Project folder' },
            { value: 'files', label: 'Files' },
          ]}
        />
        <label class="sr-only" for="proj-path">Path</label>
        <input
          id="proj-path"
          class="path"
          bind:value={path}
          placeholder={mode === 'folder' ? '/path/to/project-folder' : '/data/A-1.las; /data/A-2.las; /data/tops.csv'}
          spellcheck="false"
          autocomplete="off"
        />
        <Button type="submit" variant="primary" disabled={!path.trim() || project.opening}>
          {project.opening && !busyId ? 'Opening…' : 'Open'}
        </Button>
      </form>
      <!-- the format line under the path field always (also without native dialogs, UX-26) -->
      <span class="muted small" data-formats>
        A project folder, or LAS / CSV / RMS well files plus a tops table.
        <Info text="Conventions: depths in metres; TVDSS positive down. Tops table: well, pick name, md (tvdss optional); comma, semicolon or tab separated. Locations: wellheads.csv with well, x, y, kb (else from the LAS header). Paths: a deviation survey (md, incl, azi) or a position table (md, x, y, tvdss); else vertical. A project.json manifest can name the files and a 3D grid." />
      </span>
    </div>
  </section>
</div>

<style>
  .chooser {
    display: flex;
    flex-direction: column;
    gap: 20px;
    max-width: 980px;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
  }
  h1 {
    font-size: var(--fs-xl);
  }
  h2 {
    font-size: var(--fs-md);
    margin-bottom: 10px;
  }
  .muted {
    color: var(--ink-2);
    margin-top: 4px;
  }
  .small {
    font-size: var(--fs-sm);
  }
  .samples {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 12px;
  }
  .sample {
    display: flex;
    flex-direction: column;
    gap: 6px;
    text-align: left;
    padding: 14px 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s;
  }
  .sample:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .sample:disabled {
    cursor: default;
    opacity: 0.6;
  }
  .s-head {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .s-name {
    font-weight: 600;
    font-size: var(--fs-md);
  }
  .tag {
    font-size: var(--fs-xs);
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--surface-2);
    color: var(--ink-2);
    border: 1px solid var(--border);
  }
  .s-desc {
    color: var(--ink-2);
    line-height: 1.5;
    flex: 1;
  }
  .s-act {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    color: var(--accent-ink);
    font-weight: 500;
    font-size: var(--fs-sm);
    margin-top: 4px;
  }
  .sample:disabled .s-act {
    color: var(--ink-2);
  }
  .own {
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 16px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
  }
  .dlg {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .pathform {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .path {
    flex: 1;
    min-width: 0;
    height: var(--control-h);
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
  }
  .path::placeholder {
    color: var(--ink-3);
  }
  .path:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
