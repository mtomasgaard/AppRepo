<!--
  App frame: icon sidebar (views), a context bar (run, compare, property, layers - only what the
  view uses), the view, and the global time bar for time-aware views.
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { ViewDef } from '../../views/index';
  import { VIEWS } from '../../views/index';
  import { app, type Compare } from '$lib/state/app.svelte';
  import { resetTheme } from '$lib/charts/colors';
  import Icon from './Icon.svelte';
  import TimeBar from './TimeBar.svelte';
  import LoadingVeil from './LoadingVeil.svelte';
  import RangeSlider from './RangeSlider.svelte';

  let { view, children }: { view: ViewDef; children: Snippet } = $props();
  const s = $derived(app.summary);
  const c = $derived(view.controls);

  const propGroups = $derived.by(() => {
    const r = app.run;
    const all = [...(r?.props ?? []), ...(s?.static ?? []).filter((p) => !(r?.props ?? []).some((q) => q.name === p.name))];
    return [
      { label: 'Dynamic', items: all.filter((p) => p.kind === 'dynamic') },
      { label: 'Derived', items: all.filter((p) => p.kind === 'derived') },
      { label: 'Static', items: all.filter((p) => p.kind === 'static') },
      { label: 'Regions', items: all.filter((p) => p.kind === 'region') },
    ].filter((g) => g.items.length);
  });
  const zones = $derived(s?.zones ?? []);
  const zoneActive = (z: { k0: number; k1: number }) => app.k0 === z.k0 && app.k1 === z.k1;

  function setTheme() {
    app.theme = app.theme === 'dark' ? 'light' : 'dark';
    queueMicrotask(resetTheme);
  }
  $effect(() => {
    app.theme;
    resetTheme();
  });
  const plainRuns = $derived((s?.runs ?? []).filter((r) => !r.ensemble));
  const ensembles = $derived(s?.ensembles ?? []);
  const runName = (id: string) => s?.runs.find((r) => r.id === id)?.name ?? id;
  const ensMode = $derived(!!(c.ens && app.ens && ensembles.some((e) => e.name === app.ens)));
  const STATS = [
    { value: 'mean', label: 'Mean' },
    { value: 'p10', label: 'P10 (high)' },
    { value: 'p50', label: 'P50' },
    { value: 'p90', label: 'P90 (low)' },
    { value: 'spread', label: 'P10 − P90' },
    { value: 'std', label: 'Std dev' },
  ] as const;
  const compares: { value: Compare; label: string; title: string }[] = [
    { value: 'none', label: 'Value', title: 'Show values' },
    { value: 'run', label: 'A − B', title: 'Difference to another run at the same date' },
    { value: 'step', label: 'Δt', title: 'Change since the reference step (Shift-click the time bar to set it)' },
  ];
</script>

<div class="shell">
  <nav class="side" aria-label="Views">
    <div class="logo" title="SimAtlas">S</div>
    {#each VIEWS as v (v.id)}
      <button class="nav" class:on={v.id === view.id} title={v.label} aria-label={v.label} aria-current={v.id === view.id ? 'page' : undefined}
        disabled={!s && v.id !== 'overview'}
        onclick={() => (app.view = v.id)}>
        <Icon name={v.icon} size={18} />
      </button>
    {/each}
    <div class="grow"></div>
    <button class="nav" title="Light / dark" aria-label="Toggle theme" onclick={setTheme}>
      <Icon name={app.theme === 'dark' ? 'sun' : 'moon'} size={17} />
    </button>
  </nav>

  <div class="main">
    {#if s && (c.prop || c.compare || c.layers || view.id !== 'overview')}
      <header class="bar">
        <span class="pname" title={s.path}>{s.name}</span>
        <label class="ctl">
          <span class="lab">Run</span>
          <select value={app.runA} onchange={(e) => app.setRunA((e.target as HTMLSelectElement).value)}>
            {#if ensembles.length}
              {#if plainRuns.length}<optgroup label="Runs">{#each plainRuns as r (r.id)}<option value={r.id}>{r.name}</option>{/each}</optgroup>{/if}
              {#each ensembles as e (e.name)}
                <optgroup label="{e.name} ({e.members.length})">{#each e.members as id (id)}<option value={id}>{runName(id)}</option>{/each}</optgroup>
              {/each}
            {:else}
              {#each s.runs as r (r.id)}<option value={r.id}>{r.name}</option>{/each}
            {/if}
          </select>
        </label>
        {#if c.ens && ensembles.length}
          <label class="ctl">
            <span class="lab">Ensemble</span>
            <select value={app.ens ?? ''} onchange={(e) => (app.ens = (e.target as HTMLSelectElement).value || null)}>
              <option value="">Off</option>
              {#each ensembles as e (e.name)}<option value={e.name}>{e.name} · {e.members.length}</option>{/each}
            </select>
          </label>
          {#if ensMode && c.ensStat && app.isDynamic}
            <select class="stat" bind:value={app.ensStat} aria-label="Ensemble statistic">
              {#each STATS as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
            </select>
          {/if}
        {/if}
        {#if c.compare && s.runs.length && !(ensMode && c.ensStat && app.isDynamic)}
          <div class="seg" role="radiogroup" aria-label="Compare">
            {#each compares as o (o.value)}
              <button role="radio" aria-checked={app.compare === o.value} class:on={app.compare === o.value} title={o.title}
                disabled={o.value === 'run' && s.runs.length < 2} onclick={() => (app.compare = o.value)}>{o.label}</button>
            {/each}
          </div>
          {#if app.compare === 'run'}
            <label class="ctl">
              <span class="lab">B</span>
              <select bind:value={app.runB}>
                {#each s.runs.filter((r) => r.id !== app.runA) as r (r.id)}<option value={r.id}>{r.name}</option>{/each}
              </select>
            </label>
          {/if}
        {/if}
        {#if c.prop}
          <label class="ctl">
            <span class="lab">Property</span>
            <select bind:value={app.prop} onchange={() => (app.lockedRange = null)}>
              {#each propGroups as g (g.label)}
                <optgroup label={g.label}>
                  {#each g.items as p (p.name)}<option value={p.name}>{p.label}{p.unit ? ` (${p.unit})` : ''}</option>{/each}
                </optgroup>
              {/each}
            </select>
          </label>
        {/if}
        {#if c.layers}
          <div class="layers">
            {#each zones as z (z.name)}
              <button class="chip" class:on={zoneActive(z)} onclick={() => ((app.k0 = z.k0), (app.k1 = z.k1))}>{z.name}</button>
            {/each}
            <button class="chip" class:on={app.k0 === 0 && app.k1 === s.grid.nz - 1} onclick={() => ((app.k0 = 0), (app.k1 = s.grid.nz - 1))}>All</button>
            <RangeSlider label="Layers" inline min={0} max={s.grid.nz - 1} step={1} width="150px"
              value={[app.k0, app.k1]} format={(v) => `K${v + 1}`}
              onchange={(v) => ((app.k0 = v[0]), (app.k1 = v[1]))} />
          </div>
        {/if}
      </header>
    {/if}
    <div class="content">
      {@render children()}
      <LoadingVeil show={!!app.busy} label={app.busy ?? ''} />
    </div>
    {#if s && c.time && app.nsteps > 1}
      <TimeBar />
    {/if}
  </div>
</div>

<style>
  .shell { display: flex; height: 100%; background: var(--page); color: var(--ink); }
  .side {
    width: 52px;
    flex: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 10px 0;
    background: var(--surface);
    border-right: 1px solid var(--border);
  }
  .logo {
    width: 30px;
    height: 30px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    font-weight: 700;
    font-size: 15px;
    color: var(--on-accent);
    background: var(--accent);
    margin-bottom: 10px;
  }
  .nav {
    width: 36px;
    height: 36px;
    display: grid;
    place-items: center;
    border: 0;
    border-radius: 8px;
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
  }
  .nav:disabled { opacity: 0.35; cursor: default; }
  .nav:hover:not(:disabled) { background: var(--surface-hover); color: var(--ink); }
  .nav.on { background: var(--accent-wash); color: var(--accent-ink); }
  .grow { flex: 1; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .bar {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    min-height: 44px;
    padding: 6px 12px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    font-size: 12px;
  }
  .pname { font-weight: 600; font-size: 13px; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ctl { display: flex; align-items: center; gap: 6px; }
  .lab { color: var(--ink-2); }
  select {
    font: inherit;
    background: var(--surface-2);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 3px 6px;
    max-width: 220px;
  }
  .seg { display: flex; background: var(--surface-2); border-radius: var(--radius-sm); padding: 2px; }
  .seg button {
    font: inherit;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    padding: 2px 9px;
    border-radius: 4px;
    cursor: pointer;
  }
  .seg button.on { background: var(--surface); color: var(--ink); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.15); }
  .seg button:disabled { opacity: 0.4; cursor: default; }
  .layers { display: flex; align-items: center; gap: 4px; }
  .chip {
    font: inherit;
    font-size: 11px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--ink-2);
    border-radius: 999px;
    padding: 2px 8px;
    cursor: pointer;
  }
  .chip.on { border-color: var(--accent); color: var(--accent-ink); background: var(--accent-wash); }
  .content { position: relative; flex: 1; min-height: 0; overflow: hidden; }
</style>
