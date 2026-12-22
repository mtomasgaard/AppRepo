<script lang="ts">
  import { onMount } from 'svelte';
  import { onHostEvent, type HostEvent } from '$lib/api/client';
  import { app, type ViewId } from '$lib/state/app.svelte';
  import { data } from '$lib/data/store.svelte';
  import { dash } from '$lib/dash/model.svelte';
  import Shell from '$lib/ui/Shell.svelte';
  import NoBridge from '$lib/ui/NoBridge.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LibraryView from './views/library/LibraryView.svelte';
  import DashboardView from './views/dashboard/DashboardView.svelte';
  import DataView from './views/data/DataView.svelte';

  let error = $state<unknown>(null);

  /** what the host app may ask of the page (C#: DashboardControl) */
  async function host(e: HostEvent) {
    if (e.event === 'datasets') {
      for (const id of e.ids ?? []) data.forget(id);
      await data.refresh();
    } else if (e.event === 'dashboard') {
      if (e.id) await dash.load(e.id);
      else dash.newBlank();
      app.view = 'dashboard';
    } else if (e.event === 'theme' && (e.value === 'light' || e.value === 'dark')) app.setTheme(e.value);
    else if (e.event === 'view' && e.id) app.view = e.id as ViewId;
  }

  onMount(() => {
    app
      .init()
      .then(async () => {
        await data.refresh();
        await dash.refreshList();
        const start = new URLSearchParams(location.search).get('dashboard') ?? dash.list.find((d) => d.source === 'example')?.id;
        if (start) await dash.load(start);
        onHostEvent((e) => void host(e).catch((x) => (data.error = (x as Error).message)));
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
