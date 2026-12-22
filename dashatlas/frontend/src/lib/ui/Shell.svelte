<!--
  Window frame: a 52 px icon rail (views, theme) and the view filling the rest. Views bring
  their own top bars; visuals get the space.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon, { type IconName } from './Icon.svelte';
  import { app, type ViewId } from '$lib/state/app.svelte';
  import { data } from '$lib/data/store.svelte';

  let { children }: { children: Snippet } = $props();
  const NAV: { id: ViewId; label: string; icon: IconName }[] = [
    { id: 'dashboard', label: 'Dashboard', icon: 'overview' },
    { id: 'library', label: 'Plot library', icon: 'chart' },
    { id: 'data', label: 'Data and sources', icon: 'table' },
  ];
</script>

<div class="shell">
  <nav class="rail" aria-label="Views">
    <div class="logo" title="DashAtlas">D</div>
    {#each NAV as n (n.id)}
      <button class="nav" class:on={app.view === n.id} aria-current={app.view === n.id ? 'page' : undefined} onclick={() => (app.view = n.id)} data-view={n.id}>
        <Icon name={n.icon} size={18} />
        <span class="tip">{n.label}</span>
      </button>
    {/each}
    <div class="grow"></div>
    {#if data.loading > 0}<div class="busy" title="Loading data"></div>{/if}
    <button class="nav" onclick={() => app.setTheme(app.theme === 'dark' ? 'light' : 'dark')} data-theme-toggle>
      <Icon name={app.theme === 'dark' ? 'sun' : 'moon'} size={18} />
      <span class="tip">{app.theme === 'dark' ? 'Light theme' : 'Dark theme'}</span>
    </button>
    <div class="host" title={app.info ? `${app.info.backend === 'dotnet' ? 'C# host' : 'Python host'} · ${app.info.version}` : ''}>{app.info?.backend === 'dotnet' ? 'C#' : 'Py'}</div>
  </nav>
  <main class="main">{@render children()}</main>
</div>

<style>
  .shell { display: grid; grid-template-columns: 52px 1fr; height: 100%; background: var(--page); }
  .rail { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 10px 0; border-right: 1px solid var(--border); background: var(--surface); }
  .logo { width: 30px; height: 30px; border-radius: 8px; background: var(--accent); color: var(--on-accent); font-weight: 700; display: grid; place-items: center; margin-bottom: 10px; }
  .nav { position: relative; width: 38px; height: 38px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--ink-2); display: grid; place-items: center; cursor: pointer; }
  .nav:hover { background: var(--surface-hover); color: var(--ink); }
  .nav.on { background: var(--accent-wash); color: var(--accent-ink); }
  .nav:focus-visible { outline: none; box-shadow: var(--focus-ring); }
  .tip { position: absolute; left: 46px; top: 50%; transform: translateY(-50%); white-space: nowrap; background: var(--ink); color: var(--surface); font-size: 12px; padding: 4px 8px; border-radius: 4px; opacity: 0; pointer-events: none; transition: opacity 0.1s; z-index: 50; }
  .nav:hover .tip, .nav:focus-visible .tip { opacity: 1; }
  .nav.on:hover .tip { opacity: 0; } /* the open view needs no name, and the tip would cover its panel */
  .grow { flex: 1; }
  .busy { width: 14px; height: 14px; border: 2px solid var(--grid); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.8s linear infinite; margin-bottom: 6px; }
  .host { font-size: 10px; color: var(--ink-3); margin-top: 4px; }
  .main { min-width: 0; min-height: 0; position: relative; overflow: hidden; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
