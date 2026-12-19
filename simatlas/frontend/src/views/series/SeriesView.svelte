<!--
  Time series: stacked panels (one per keyword), every selected run overlaid, history as dots.
  Brush a panel to zoom all panels in time; double-click to reset; click to move the time bar.
-->
<script lang="ts" module>
  // kept across navigation
  const st = $state({
    kind: 'field' as string,
    keywords: ['FOPR', 'FWCT', 'FGOR', 'FPR'] as string[],
    wellKeywords: ['WOPR', 'WWCT', 'WBHP'] as string[],
    wells: [] as string[],
    runs: [] as string[],
    history: true,
    zoom: null as [number, number] | null,
    log: false,
    members: false,
  });
</script>

<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { Catalogue, EnsembleSeries, SeriesResponse } from '$lib/api/types';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import { runColor, vectorColor, chartTheme } from '$lib/charts/colors';
  import { pickStep } from '$lib/state/time';

  const s = $derived(app.summary!);
  const cat = createQuery<Catalogue>(() => ({ method: 'vector_catalogue', params: { run: app.runA } }));
  const ORDER = ['field', 'well', 'group', 'region', 'aquifer', 'other'];
  const kinds = $derived(ORDER.filter((k) => k in (cat.data?.groups ?? {})));
  const groups = $derived(cat.data?.groups ?? {});
  const runIds = $derived(st.runs.length ? st.runs.filter((r) => s.runs.some((x) => x.id === r)) : [app.runA!]);
  const isWell = $derived(st.kind === 'well' || st.kind === 'group' || st.kind === 'region' || st.kind === 'aquifer');
  const entities = $derived.by(() => {
    if (!isWell) return [];
    const g = groups[st.kind] ?? {};
    const set = new Set<string>();
    for (const kw of Object.keys(g)) for (const e of g[kw]) set.add(e);
    return [...set].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  });
  const kwList = $derived(Object.keys(groups[st.kind] ?? {}).filter((k) => !/H$/.test(k) || !(groups[st.kind] ?? {})[k.slice(0, -1)]));
  const chosenKw = $derived(isWell ? st.wellKeywords.filter((k) => kwList.includes(k)) : st.keywords.filter((k) => kwList.includes(k)));
  const chosenEnt = $derived.by(() => {
    if (!isWell) return [''];
    const ok = st.wells.filter((w) => entities.includes(w));
    if (ok.length) return ok;
    if (app.well && entities.includes(app.well)) return [app.well];
    return entities.slice(0, 1);
  });
  const vectors = $derived(chosenKw.flatMap((kw) => chosenEnt.map((e) => (e ? `${kw}:${e}` : kw))));
  const q = createQuery<SeriesResponse>(() => (vectors.length ? { method: 'series', params: { vectors, runs: runIds, history: st.history } } : null));
  const ensembles = $derived(s.ensembles ?? []);
  const plainRuns = $derived(ensembles.length ? s.runs.filter((r) => !r.ensemble) : s.runs);
  const ens = $derived(app.ens && ensembles.some((e) => e.name === app.ens) ? app.ens : null);
  const ensQ = createQuery<EnsembleSeries>(() =>
    ens && vectors.length ? { method: 'ensemble_series', params: { ensemble: ens, vectors, members: st.members } } : null,
  );

  function toggle<T>(arr: T[], v: T): T[] {
    return arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v];
  }
  function toggleKw(kw: string) {
    if (isWell) st.wellKeywords = toggle(st.wellKeywords, kw);
    else st.keywords = toggle(st.keywords, kw);
  }
  function toggleRun(id: string) {
    const cur = st.runs.length ? st.runs : [app.runA!];
    const next = toggle(cur, id);
    st.runs = next.length ? next : [id];
  }
  const runIdx = (id: string) => Math.max(0, s.runs.findIndex((r) => r.id === id));
  const panels = $derived.by(() => {
    const d = q.data;
    if (!d) return [];
    const th = chartTheme();
    const multiEnt = chosenEnt.length > 1;
    const ed = ens && ensQ.data?.ensemble === ens ? ensQ.data : null;
    return chosenKw.map((kw) => {
      const series: Series[] = [];
      chosenEnt.forEach((e, ei) => {
        const name = e ? `${kw}:${e}` : kw;
        const f = ed?.vectors[name];
        if (f && ed) {
          // ensemble fan: P10-P90 band, P50, mean, optionally every realisation
          const c = multiEnt ? th.cat[ei % 8] : th.cat[6];
          const pre = `${multiEnt ? e + ' · ' : ''}${ens}`;
          if (f.members && st.members) {
            const nt = ed.t.length;
            for (let m = 0; m < ed.members.length; m++)
              series.push({ t: ed.t, v: f.members.subarray(m * nt, (m + 1) * nt), color: c, label: ed.members[m], width: 0.8, alpha: 0.28, noTip: true });
          }
          series.push({ t: ed.t, v: f.p10, band: f.p90, color: c, label: `${pre} P90 – P10`, alpha: st.members ? 0.1 : 0.2 });
          series.push({ t: ed.t, v: f.mean, color: c, label: `${pre} mean`, width: 1, dash: [4, 3] });
          series.push({ t: ed.t, v: f.p50, color: c, label: `${pre} P50`, width: 1.9 });
        }
        runIds.forEach((rid, ri) => {
          const r = d.runs[rid];
          const v = r?.vectors[name];
          if (!v) return;
          const color = multiEnt ? th.cat[ei % 8] : ed ? runColor(runIdx(rid)) : vectorColor(kw, runIdx(rid), runIds.length);
          series.push({
            t: v.t ?? r.t,
            v: v.v,
            color,
            label: `${multiEnt ? e + ' · ' : ''}${s.runs[runIdx(rid)].name}`,
            width: ri === 0 ? 1.8 : 1.4,
            dash: multiEnt && ri > 0 ? [5, 3] : undefined,
          });
        });
        const h = d.history[name] ?? ed?.history[name];
        if (h && st.history) series.push({ t: h.t, v: h.v, color: multiEnt ? th.cat[ei % 8] : th.ink2, label: `${e ? e + ' · ' : ''}history`, dots: true, alpha: 0.8 });
      });
      const first = chosenEnt[0] ? `${kw}:${chosenEnt[0]}` : kw;
      return { kw, series, unit: d.units[first] ?? '', label: cat.data?.labels[kw] ?? kw };
    });
  });
  const panelH = $derived(Math.max(150, Math.min(260, Math.floor(640 / Math.max(1, panels.length)))));
</script>

<div class="sv">
  <aside class="pick">
    <div class="tabs">
      {#each kinds as k (k)}
        <button class:on={st.kind === k} onclick={() => (st.kind = k)}>{k}</button>
      {/each}
    </div>
    <div class="sec">
      <span class="h">Runs</span>
      <div class="chips">
        {#each plainRuns as r (r.id)}
          <button class="chip" class:on={runIds.includes(r.id)} style:--c={runColor(runIdx(r.id))} onclick={() => toggleRun(r.id)}>
            <span class="sw"></span>{r.name}
          </button>
        {/each}
        {#each ensembles as e (e.name)}
          <button class="chip ens" class:on={ens === e.name} style:--c={chartTheme().cat[6]} title="Ensemble: P10 / P50 / P90 fan"
            onclick={() => (app.ens = ens === e.name ? null : e.name)}>
            <span class="sw"></span>{e.name} <em>{e.members.length}</em>
          </button>
        {/each}
      </div>
      {#if ens}
        <label><input type="checkbox" bind:checked={st.members} /> Realisations</label>
      {/if}
    </div>
    <div class="sec">
      <span class="h">Vectors</span>
      <div class="chips">
        {#each kwList as kw (kw)}
          <button class="chip" class:on={chosenKw.includes(kw)} title={cat.data?.labels[kw]} onclick={() => toggleKw(kw)}>{kw}</button>
        {/each}
      </div>
    </div>
    {#if isWell}
      <div class="sec grow">
        <span class="h">{st.kind === 'well' ? 'Wells' : st.kind === 'region' ? 'Regions' : 'Names'} <em>{chosenEnt.length}/{entities.length}</em></span>
        <div class="list">
          {#each entities as e (e)}
            <button class:on={chosenEnt.includes(e)} onclick={(ev) => (st.wells = ev.shiftKey || ev.ctrlKey || ev.metaKey ? toggle(chosenEnt, e) : [e])}>{e}</button>
          {/each}
        </div>
        <span class="hint">Click: one · Ctrl/Shift-click: several</span>
      </div>
    {/if}
    <div class="sec">
      <label><input type="checkbox" bind:checked={st.history} /> History</label>
      <label><input type="checkbox" bind:checked={st.log} /> Log scale</label>
    </div>
  </aside>
  <div class="panels">
    {#each panels as p (p.kw)}
      <div class="panel">
        <LineChart series={p.series} height={panelH} title={p.label} unit={p.unit} cursorMs={app.dateMs} xDomain={st.zoom} log={st.log}
          onpick={(ms) => pickStep(ms)} onzoom={(z) => (st.zoom = z)} />
      </div>
    {:else}
      <div class="empty">Pick vectors on the left</div>
    {/each}
  </div>
</div>

<style>
  .sv { display: flex; height: 100%; }
  .pick {
    width: 250px;
    flex: none;
    border-right: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 10px;
    overflow: hidden;
    font-size: 12px;
  }
  .tabs { display: flex; flex-wrap: wrap; gap: 2px; background: var(--surface-2); border-radius: var(--radius-sm); padding: 2px; }
  .tabs button {
    flex: 1;
    font: inherit;
    text-transform: capitalize;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    padding: 3px 6px;
    border-radius: 4px;
    cursor: pointer;
  }
  .tabs button.on { background: var(--surface); color: var(--ink); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.15); }
  .sec { display: flex; flex-direction: column; gap: 5px; min-height: 0; }
  .sec.grow { flex: 1; }
  .h { color: var(--ink-2); font-size: 11px; display: flex; justify-content: space-between; }
  .h em { font-style: normal; color: var(--ink-3); }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; }
  .chip {
    font: inherit;
    font-size: 11px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--ink-2);
    border-radius: 999px;
    padding: 2px 8px;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .chip.on { border-color: var(--accent); color: var(--ink); background: var(--accent-wash); }
  .sw { width: 8px; height: 8px; border-radius: 50%; background: var(--c, var(--accent)); }
  .chip.ens .sw { border-radius: 2px; }
  .chip em { font-style: normal; color: var(--ink-3); }
  .list { overflow-y: auto; flex: 1; display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: var(--radius-sm); }
  .list button {
    font: inherit;
    text-align: left;
    border: 0;
    background: transparent;
    color: var(--ink-2);
    padding: 3px 8px;
    cursor: pointer;
  }
  .list button.on { background: var(--accent-wash); color: var(--ink); }
  .list button:hover { background: var(--surface-hover); }
  .hint { font-size: 10px; color: var(--ink-3); }
  label { display: flex; gap: 6px; align-items: center; cursor: pointer; }
  .panels { flex: 1; min-width: 0; overflow-y: auto; padding: 10px 14px; display: flex; flex-direction: column; gap: 8px; }
  .panel { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 6px 8px; }
  .empty { color: var(--ink-3); margin: auto; }
</style>
