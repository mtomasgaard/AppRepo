<script lang="ts">
  import { onMount } from 'svelte';
  import { VIEWS, type ViewDef } from './views/index';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import AppShell from '$lib/ui/AppShell.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Button from '$lib/ui/Button.svelte';
  import NoBridge from '$lib/ui/NoBridge.svelte';
  import { assistant } from '$lib/assistant/store.svelte';

  const active = $derived(VIEWS.find((v) => v.id === ui.view) ?? VIEWS[0]);
  const blocked = $derived(active.needsProject && !project.summary);

  onMount(() => {
    project.init().finally(() => {
      if (window.__logatlas) window.__logatlas.ready = true;
      // one cheap assistant_status after start-up (state 'off' = no button, nothing else)
      if (project.bridge === 'ready') void assistant.init();
    });
  });
</script>

{#if project.bridge === 'missing'}
  <NoBridge />
{:else if project.bridge === 'waiting'}
  <div class="boot" aria-busy="true"></div>
{:else}
  <AppShell showFilter={active.usesFilter && !blocked} linked={blocked ? undefined : (active as ViewDef).linked}>
    {#if project.startupError}
      <div class="view-page"><ErrorNotice error={project.startupError} title="LogAtlas could not start" /></div>
    {:else if blocked}
      <EmptyState icon={active.icon} title="{active.label} needs a project" message={active.description}>
        <Button variant="primary" onclick={() => (ui.view = 'overview')}>Choose a project</Button>
      </EmptyState>
    {:else}
      {#key active.id}
        <active.component />
      {/key}
    {/if}
  </AppShell>
{/if}

<style>
  .boot {
    height: 100%;
    background: var(--page);
  }
</style>
