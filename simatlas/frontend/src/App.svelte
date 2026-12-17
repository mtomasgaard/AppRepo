<script lang="ts">
  import { onMount } from 'svelte';
  import { VIEWS } from './views/index';
  import { app } from '$lib/state/app.svelte';
  import Shell from '$lib/ui/Shell.svelte';
  import NoBridge from '$lib/ui/NoBridge.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';

  const active = $derived(VIEWS.find((v) => v.id === app.view) ?? VIEWS[0]);
  const blocked = $derived(active.id !== 'overview' && !app.summary);

  $effect(() => {
    document.documentElement.dataset.theme = app.theme;
  });

  onMount(() => {
    app.init().finally(() => {
      if (window.__simatlas) window.__simatlas.ready = true;
    });
  });
</script>

{#if app.bridge === 'missing'}
  <NoBridge />
{:else if app.bridge === 'waiting'}
  <div class="boot" aria-busy="true"></div>
{:else}
  <Shell view={active}>
    {#if blocked}
      <EmptyState icon={active.icon} title="{active.label} needs a project">
        <Button variant="primary" onclick={() => (app.view = 'overview')}>Choose a project</Button>
      </EmptyState>
    {:else}
      {#if app.error && active.id !== 'overview'}
        <div class="err"><ErrorNotice error={app.error} compact /></div>
      {/if}
      {#key active.id}
        <active.component />
      {/key}
    {/if}
  </Shell>
{/if}

<style>
  .boot { height: 100%; background: var(--page); }
  .err { position: absolute; top: 8px; right: 8px; z-index: 30; max-width: 420px; }
</style>
