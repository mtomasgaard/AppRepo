<!-- Project chooser and a compact overview of the open project. -->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { call } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SeriesResponse } from '$lib/api/types';
  import { fmt } from '$lib/charts/fmt';
  import { chartTheme, runColor, vectorColor } from '$lib/charts/colors';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { pickStep } from '$lib/state/time';

  let samples = $state<{ id: string; label: string }[]>([]);
  let path = $state('');
  $effect(() => {
    call<{ samples: { id: string; label: string }[] }>('app_info').then((i) => (samples = i.samples));
  });
  async function browse() {
    try {
      const r = await call<{ path: string | null }>('pick_folder');
      if (r.path) await app.open('open_project', { path: r.path });
    } catch (e) {
      app.error = e as never;
    }
  }
  const s = $derived(app.summary);
  const runIds = $derived(s?.runs.map((r) => r.id) ?? []);
  const q = createQuery<SeriesResponse>(() => (s ? { method: 'series', params: { vectors: ['FOPT', 'FOPR', 'FWCT', 'FPR'], runs: runIds } } : null));
  function panel(name: string): Series[] {
    const d = q.data;
    if (!d) return [];
    const out: Series[] = [];
    runIds.forEach((rid, n) => {
      const r = d.runs[rid];
      const v = r?.vectors[name];
      if (v) out.push({ t: r.t, v: v.v, color: vectorColor(name, n, runIds.length), label: s!.runs[n].name, width: 1.8 });
    });
    const h = d.history[name];
    if (h) out.push({ t: h.t, v: h.v, color: chartTheme().ink2, label: 'history', dots: true });
    return out;
  }
  const g = $derived(s?.grid);
  const hasHistory = $derived(Object.keys(q.data?.history ?? {}).length > 0);
  // the four charts share the window height that is left, never less than they need to be read
  let boxH = $state(600);
  const chartH = $derived(Math.max(190, Math.floor((boxH - 12) / 2) - 18));
  const KEY_MAX = 8;
</script>

<div class="ov">
  {#if !s}
    <div class="choose">
      <h1>SimAtlas</h1>
      <p class="sub">Simulation results: maps, 3D, sections, time series, wells</p>
      <div class="samples">
        {#each samples as x (x.id)}
          <button class="sample" onclick={() => app.open('open_sample', { id: x.id })}>{x.label}</button>
        {/each}
      </div>
      <div class="open">
        <input placeholder="Path to a .simatlas store" bind:value={path} onkeydown={(e) => e.key === 'Enter' && path && app.open('open_project', { path })} />
        <Button onclick={() => path && app.open('open_project', { path })}>Open</Button>
        <Button icon="folder" onclick={browse}>Browse…</Button>
      </div>
      {#if app.error}<ErrorNotice error={app.error} />{/if}
    </div>
  {:else}
    <div class="tiles">
      <div class="tile"><span>Grid</span><strong>{g!.nx}×{g!.ny}×{g!.nz}</strong><em>{fmt.int(g!.nactive)} active</em></div>
      <div class="tile"><span>Runs</span><strong>{s.runs.length}</strong><em>{s.ensembles?.length ? `${s.ensembles.length} ensemble${s.ensembles.length > 1 ? 's' : ''}` : ''}</em></div>
      <div class="tile"><span>Wells</span><strong>{Math.max(...s.runs.map((r) => r.wells))}</strong><em>{fmt.int(s.runs[0]?.nvectors ?? 0)} vectors</em></div>
      <div class="tile"><span>Period</span><strong>{s.runs[0]?.dates[0]?.slice(0, 4)}–{s.runs[0]?.dates.at(-1)?.slice(0, 4)}</strong><em>{s.runs[0]?.nsteps} report steps</em></div>
      <div class="tile grow"><span>Store</span><strong class="path" title={s.path}>{s.name}</strong><em>{s.crs ?? ''} {s.units}</em></div>
      <Button size="sm" onclick={() => (app.summary = null)}>Open another…</Button>
    </div>
    <div class="key" aria-label="Runs in the charts">
      {#if s.runs.length > 1}
        {#each s.runs.slice(0, KEY_MAX) as r, n (r.id)}<span><i style:background={runColor(n)}></i>{r.name}</span>{/each}
        {#if s.runs.length > KEY_MAX}<span class="more">and {s.runs.length - KEY_MAX} more</span>{/if}
      {/if}
      {#if hasHistory}<span><i class="dot"></i>History</span>{/if}
    </div>
    <div class="charts" bind:clientHeight={boxH}>
      {#each [['FOPR', 'Field oil rate'], ['FOPT', 'Field cum. oil'], ['FWCT', 'Field water cut'], ['FPR', 'Field pressure']] as [v, l] (v)}
        <div class="card">
          <LineChart series={panel(v)} height={chartH} title={l} unit={q.data?.units[v]} cursorMs={app.dateMs} onpick={(ms) => pickStep(ms)} />
        </div>
      {/each}
    </div>
  {/if}
</div>

<style>
  .ov { height: 100%; box-sizing: border-box; overflow: auto; padding: 14px 16px; display: flex; flex-direction: column; }
  .key { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 0 2px 10px; font-size: 12px; color: var(--ink); }
  .key span { display: inline-flex; align-items: center; gap: 6px; }
  .key i { width: 14px; height: 3px; border-radius: 2px; }
  .key i.dot { width: 5px; height: 5px; border-radius: 50%; background: var(--ink-2); }
  .key .more { color: var(--ink-2); }
  .choose { width: 100%; max-width: 640px; margin: 8vh auto 0; display: flex; flex-direction: column; gap: 16px; }
  h1 { margin: 0; font-size: 26px; }
  .sub { margin: 0; color: var(--ink-2); }
  .samples { display: flex; gap: 10px; flex-wrap: wrap; }
  .sample {
    font: inherit;
    padding: 14px 18px;
    border-radius: var(--radius);
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
    min-width: 180px;
    text-align: left;
    font-weight: 600;
  }
  .sample:hover { border-color: var(--accent); }
  .open { display: flex; gap: 8px; }
  .open input {
    flex: 1;
    font: inherit;
    padding: 6px 10px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--ink);
  }
  .tiles { display: flex; gap: 10px; align-items: stretch; flex-wrap: wrap; margin-bottom: 14px; }
  .tile {
    display: flex;
    flex-direction: column;
    padding: 10px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    min-width: 130px;
  }
  .tile.grow { flex: 1; min-width: 200px; }
  .tile span { font-size: 11px; color: var(--ink-2); }
  .tile strong { font-size: 18px; font-variant-numeric: tabular-nums; }
  .tile em { font-style: normal; font-size: 11px; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 320px; }
  .path { font-size: 14px !important; }
  .charts { flex: 1; min-height: 430px; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-auto-rows: min-content; gap: 12px; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 8px 10px; }
</style>
