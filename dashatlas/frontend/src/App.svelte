<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '$lib/state/app.svelte';
  import { data } from '$lib/data/store.svelte';
  import { dash } from '$lib/dash/model.svelte';
  import Shell from '$lib/ui/Shell.svelte';
  import NoBridge from '$lib/ui/NoBridge.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LibraryView from './views/library/LibraryView.svelte';
  import DashboardView from './views/dashboard/DashboardView.svelte';
  import DataView from './views/data/DataView.svelte';

  let error = $state<unknown>(null);

  onMount(() => {
    app
      .init()
      .then(async () => {
        await data.refresh();
        await dash.refreshList();
        const start = new URLSearchParams(location.search).get('dashboard') ?? dash.list.find((d) => d.source === 'example')?.id;
        if (start) await dash.load(start);
      })
      .catch((e) => (error = e))
      .finally(() => {
        if (window.__dashatlas) window.__dashatlas.ready = true;
      });
  });
</script>

{#if app.bridge === 'missing'}
  <NoBridge />
{:else if app.bridge === 'waiting'}
  <div class="boot" aria-busy="true"></div>
{:else}
  <Shell>
    {#if error}
      <div class="err"><ErrorNotice {error} /></div>
    {:else if app.view === 'library'}
      <LibraryView />
    {:else if app.view === 'data'}
      <DataView />
    {:else}
      <DashboardView />
    {/if}
  </Shell>
{/if}

<style>
  .boot { height: 100%; background: var(--page); }
  .err { padding: 24px; }
</style>
