<!--
  Decline curves: an Arps fit of the field's or a well's oil / gas rate for every chosen run over a
  fit window, forecast to a horizon or an economic limit; ultimate recovery per run.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { WellsResponse } from '$lib/api/types';
  import { call } from '$lib/api/client';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import { runColor, chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import RangeSlider from '$lib/ui/RangeSlider.svelte';

  interface Dca {
    run: string;
    vector: string;
    unit: string;
    cumUnit: string;
    window: [number, number];
    params: { qi: number; di: number; b: number; rmsLog: number; diYear: number };
    fit: { t: Float64Array; q: Float32Array };
    forecast: { t: Float64Array; q: Float32Array; cum: Float64Array };
    cumAtEnd: number;
    eur: number;
    remaining: number;
  }

  const s = $derived(app.summary!);
  let entity = $state('FIELD');
  let phase = $state<'O' | 'G'>('O');
  let useHistory = $state(false);
  let fitB = $state(true);
  let b = $state(0.5);
  let horizon = $state(10);
  let qLimit = $state<number | null>(null);
  let runs = $state<string[]>([]);
  let win = $state<[number, number] | null>(null);
  let log = $state(true);

  $effect(() => {
    if (!runs.length && s.runs.length) runs = s.runs.map((r) => r.id);
  });
  const wellsQ = createQuery<WellsResponse>(() => (app.runA ? { method: 'wells', params: { run: app.runA } } : null));
  const producers = $derived((wellsQ.data?.wells ?? []).filter((w) => w.type === 'prod').map((w) => w.name));
  const rate = $derived(entity === 'FIELD' ? `F${phase}PR` : `W${phase}PR:${entity}`);
  const cum = $derived(entity === 'FIELD' ? `F${phase}PT` : `W${phase}PT:${entity}`);

  // series of the rate and cumulative for all runs (chart background)
  const sq = createQuery<{ runs: Record<string, { t: Float64Array; vectors: Record<string, { v: Float32Array }> }>; history: Record<string, { t: Float64Array; v: Float32Array }>; units: Record<string, string> }>(
    () => ({ method: 'series', params: { vectors: [rate, cum], runs, history: true } }),
  );

  // one dca call per run (cached by the engine); results keyed by run
  let results = $state<Record<string, Dca | { error: string }>>({});
  let seq = 0;
  $effect(() => {
    const params = { vector: rate, useHistory, b: fitB ? null : b, horizonYears: horizon, qLimit: qLimit || null, start: win?.[0] ?? null, end: win?.[1] ?? null };
    const rs = [...runs];
    const my = ++seq;
    void Promise.all(
      rs.map((run) =>
        call<Dca>('dca', { run, ...params })
          .then((d) => [run, d] as const)
          .catch((e: unknown) => [run, { error: e instanceof Error ? e.message : String(e) }] as const),
      ),
    ).then((pairs) => {
      if (my === seq) results = Object.fromEntries(pairs);
    });
  });
  // the window the server chose, for the slider
  const firstOk = $derived(Object.values(results).find((r): r is Dca => !('error' in r)));
  const tMin = $derived(s.runs[0] ? Date.parse(s.runs[0].dates[0]) : 0);
  const tMax = $derived(Math.max(...s.runs.map((r) => Date.parse(r.dates[r.dates.length - 1]))));
  const winShown = $derived<[number, number]>(win ?? firstOk?.window ?? [tMin, tMax]);

  const colorOf = (id: string) => runColor(Math.max(0, s.runs.findIndex((r) => r.id === id)));
  const nameOf = (id: string) => s.runs.find((r) => r.id === id)?.name ?? id;

  const rateSeries = $derived.by((): Series[] => {
    const out: Series[] = [];
    const d = sq.data;
    const th = chartTheme();
    if (d?.history[rate] && useHistory) out.push({ t: d.history[rate].t, v: d.history[rate].v, color: th.ink3, label: 'History', dots: true });
    for (const id of runs) {
      const x = d?.runs[id]?.vectors[rate];
      if (x && !useHistory) out.push({ t: d!.runs[id].t, v: x.v, color: colorOf(id), label: nameOf(id), width: 1, alpha: 0.5 });
      const r = results[id];
      if (r && !('error' in r)) {
        out.push({ t: r.fit.t, v: r.fit.q, color: colorOf(id), label: `${nameOf(id)} fit`, width: 2.4 });
        out.push({ t: r.forecast.t, v: r.forecast.q, color: colorOf(id), label: `${nameOf(id)} forecast`, width: 1.8, dash: [6, 4] });
      }
    }
    return out;
  });
  const cumSeries = $derived.by((): Series[] => {
    const out: Series[] = [];
    const d = sq.data;
    for (const id of runs) {
      const x = d?.runs[id]?.vectors[cum];
      if (x) out.push({ t: d!.runs[id].t, v: x.v, color: colorOf(id), label: nameOf(id), width: 1.4 });
      const r = results[id];
      if (r && !('error' in r)) out.push({ t: r.forecast.t, v: r.forecast.cum, color: colorOf(id), label: `${nameOf(id)} forecast`, width: 1.6, dash: [6, 4] });
    }
    return out;
  });
  let H = $state(700);
  const unit = $derived(firstOk?.unit ?? '');
  const dateF = (ms: number) => new Date(ms).toISOString().slice(0, 7);
</script>

<div class="dca">
  <aside class="side">
    <label class="fl">Well
      <select bind:value={entity}>
        <option value="FIELD">Field</option>
        {#each producers as w (w)}<option value={w}>{w}</option>{/each}
      </select>
    </label>
    <Segmented label="Phase" bind:value={phase} options={[{ value: 'O', label: 'Oil' }, { value: 'G', label: 'Gas' }]} size="sm" />
    <div class="runs">
      {#each s.runs as r (r.id)}
        <button class="chip" class:on={runs.includes(r.id)} style:--c={colorOf(r.id)}
          onclick={() => (runs = runs.includes(r.id) ? runs.filter((x) => x !== r.id) : [...runs, r.id])}>{r.name}</button>
      {/each}
    </div>
    <Toggle label="Fit the history" bind:checked={useHistory} />
    <div class="grp">
      <span class="h">Fit window</span>
      <RangeSlider label="Fit window" hideLabel width="100%" min={tMin} max={tMax} step={86400e3 * 15} value={winShown}
        onchange={(v) => (win = v)} format={dateF} />
      {#if win}<button class="link" onclick={() => (win = null)}>automatic window</button>{/if}
    </div>
    <Toggle label="Fit b" bind:checked={fitB} />
    {#if !fitB}
      <label class="fl">b = {b.toFixed(2)}<input type="range" min="0" max="1.5" step="0.05" bind:value={b} /></label>
    {/if}
    <label class="fl">Horizon {horizon} years<input type="range" min="1" max="30" step="1" bind:value={horizon} /></label>
    <label class="fl">Economic limit
      <input class="num" type="number" min="0" placeholder="none" value={qLimit ?? ''} oninput={(e) => (qLimit = e.currentTarget.value ? +e.currentTarget.value : null)} />
    </label>
    <Toggle label="Log rate axis" bind:checked={log} />
  </aside>

  <div class="main" bind:clientHeight={H}>
    <LineChart series={rateSeries} height={Math.max(220, (H - 190) * 0.58)} title="Rate" {unit} {log} yMin={log ? undefined : 0} />
    <LineChart series={cumSeries} height={Math.max(160, (H - 190) * 0.42)} title="Cumulative" unit={firstOk?.cumUnit ?? ''} />
    <table>
      <thead>
        <tr><th class="l">Run</th><th>qi</th><th>Di / year</th><th>b</th><th>Cum. at fit end</th><th>Remaining</th><th>Ultimate</th><th>Fit error</th></tr>
      </thead>
      <tbody>
        {#each runs as id (id)}
          {@const r = results[id]}
          <tr>
            <td class="l"><span class="sw" style:background={colorOf(id)}></span>{nameOf(id)}</td>
            {#if r && !('error' in r)}
              <td>{fmt.compact(r.params.qi)}</td>
              <td>{fmt.pct(r.params.diYear)}</td>
              <td>{r.params.b.toFixed(2)}</td>
              <td>{fmt.compact(r.cumAtEnd)}</td>
              <td class="hi">{fmt.compact(r.remaining)}</td>
              <td>{fmt.compact(r.eur)}</td>
              <td>{fmt.pct(r.params.rmsLog)}</td>
            {:else if r}
              <td colspan="7" class="err">{r.error}</td>
            {:else}
              <td colspan="7" class="muted">…</td>
            {/if}
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
</div>

<style>
  .dca { display: flex; height: 100%; min-height: 0; }
  .side { width: 250px; flex: none; padding: 12px; display: flex; flex-direction: column; gap: 10px; border-right: 1px solid var(--border); overflow-y: auto; font-size: 12px; }
  .fl { display: flex; flex-direction: column; gap: 4px; color: var(--ink-2); }
  .fl select, .num { font: inherit; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: 4px; padding: 3px 5px; }
  .fl input[type='range'] { accent-color: var(--accent); }
  .grp { display: flex; flex-direction: column; gap: 4px; }
  .h { color: var(--ink-2); }
  .link { align-self: flex-start; border: 0; background: none; color: var(--accent-ink); font: inherit; font-size: 11px; padding: 0; cursor: pointer; }
  .runs { display: flex; flex-wrap: wrap; gap: 4px; }
  .chip { font: inherit; font-size: 11px; padding: 2px 8px; border-radius: 10px; border: 1px solid var(--border); background: transparent; color: var(--ink-3); cursor: pointer; }
  .chip.on { color: var(--ink); border-color: var(--c); background: color-mix(in srgb, var(--c) 16%, transparent); }
  .main { flex: 1; min-width: 0; padding: 12px 16px; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  table { border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; margin-top: 4px; }
  th { text-align: right; font-weight: 500; color: var(--ink-2); padding: 4px 10px; border-bottom: 1px solid var(--border); }
  td { text-align: right; padding: 5px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }
  .l { text-align: left; }
  .hi { font-weight: 600; color: var(--accent-ink); }
  .err { color: var(--danger, #e66); text-align: left; }
  .muted { color: var(--ink-3); text-align: left; }
  .sw { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 7px; vertical-align: -1px; }
</style>
