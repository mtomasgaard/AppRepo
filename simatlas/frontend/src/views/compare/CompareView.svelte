<!--
  Compare runs: a KPI table (click a row for run A, Shift-click for B), field vectors for every run
  with A − B below, and fluids in place per region at the time bar's date (bars) and over time.
  With an ensemble on, the table gains a distribution row (P90–P10, P50, one dot per realisation;
  click a dot for run A) and the chart a P90–P10 fan; realisations are listed only when picked.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { EnsembleKpis, EnsembleSeries, SeriesResponse } from '$lib/api/types';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import { runColor, chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { pickStep } from '$lib/state/time';
  import Segmented from '$lib/ui/Segmented.svelte';

  type K = Record<string, number | null>;
  interface Kpis { runs: { id: string; name: string; kpis: K }[]; units: Record<string, string> }
  interface Inplace {
    region: string;
    ids: number[];
    labels: string[];
    unit: string;
    phase: string;
    regionProps: string[];
    runs: Record<string, { t: Float64Array; v: Float64Array; source: string }>;
  }

  const s = $derived(app.summary!);
  const allIds = $derived(s.runs.map((r) => r.id));
  const ensembles = $derived(s.ensembles ?? []);
  const ens = $derived(app.ens && ensembles.some((e) => e.name === app.ens) ? app.ens : null);
  /** Runs listed: every run without ensembles, else the plain runs plus a picked realisation. */
  const runIds = $derived.by(() => {
    if (!ensembles.length) return allIds;
    const picked = [app.runA, app.runB].filter((id): id is string => !!id);
    return s.runs.filter((r) => !r.ensemble || picked.includes(r.id)).map((r) => r.id);
  });
  const colorOf = (id: string) => runColor(Math.max(0, allIds.indexOf(id)));
  const kq = createQuery<Kpis>(() => ({ method: 'run_kpis', params: { runs: runIds } }));
  const ekq = createQuery<EnsembleKpis>(() => (ens ? { method: 'ensemble_kpis', params: { ensemble: ens } } : null));
  const ek = $derived(ens && ekq.data?.ensemble === ens ? ekq.data : null);
  const ensColor = $derived(chartTheme().cat[6]);

  // ---- KPI table -------------------------------------------------------------------------
  const COLS: { key: string; label: string; unit?: string; fmt: (v: number) => string; best: 'max' | 'min' | null }[] = [
    { key: 'RF', label: 'Recovery', fmt: (v) => fmt.pct(v), best: 'max' },
    { key: 'FOPT', label: 'Oil produced', unit: 'FOPT', fmt: (v) => fmt.compact(v), best: 'max' },
    { key: 'FWPT', label: 'Water produced', unit: 'FWPT', fmt: (v) => fmt.compact(v), best: 'min' },
    { key: 'FGPT', label: 'Gas produced', unit: 'FGPT', fmt: (v) => fmt.compact(v), best: null },
    { key: 'FWIT', label: 'Water injected', unit: 'FWIT', fmt: (v) => fmt.compact(v), best: null },
    { key: 'FOPRmax', label: 'Peak oil rate', unit: 'FOPR', fmt: (v) => fmt.compact(v), best: 'max' },
    { key: 'FWCT', label: 'Final water cut', fmt: (v) => fmt.pct(v), best: 'min' },
    { key: 'FPR', label: 'Final pressure', unit: 'FPR', fmt: (v) => fmt.num(v), best: 'max' },
    { key: 'misfit', label: 'Misfit', fmt: (v) => fmt.fixed(v, 3), best: 'min' },
  ];
  const cols = $derived(
    COLS.filter((c) => kq.data?.runs.some((r) => r.kpis[c.key] !== null && r.kpis[c.key] !== undefined) || (ek && ek.kpis[c.key])),
  );
  /** Per column: the span of the realisations and listed runs, for the distribution strip. */
  const dist = $derived.by(() => {
    if (!ek) return null;
    const out: Record<string, { lo: number; hi: number; x: (v: number) => number }> = {};
    for (const c of cols) {
      const k = ek.kpis[c.key];
      if (!k) continue;
      let lo = k.min;
      let hi = k.max;
      for (const r of kq.data?.runs ?? []) {
        const v = r.kpis[c.key];
        if (v !== null && v !== undefined && Number.isFinite(v)) (lo = Math.min(lo, v)), (hi = Math.max(hi, v));
      }
      const w = hi - lo || 1;
      out[c.key] = { lo, hi, x: (v: number) => ((v - lo) / w) * 100 };
    }
    return out;
  });
  const colMax = $derived(
    Object.fromEntries(cols.map((c) => [c.key, Math.max(...(kq.data?.runs ?? []).map((r) => Math.abs(r.kpis[c.key] ?? 0)), 1e-12)])),
  );
  const colBest = $derived(
    Object.fromEntries(
      cols.map((c) => {
        const vals = (kq.data?.runs ?? []).map((r) => r.kpis[c.key]).filter((v): v is number => v !== null && v !== undefined);
        if (!c.best || vals.length < 2) return [c.key, null];
        return [c.key, c.best === 'max' ? Math.max(...vals) : Math.min(...vals)];
      }),
    ),
  );
  /** A or B for a run; picking the other one's run swaps the two */
  function setRun(which: 'A' | 'B', id: string) {
    const a = app.runA;
    const b = app.runB;
    if (which === 'A') {
      if (id === a) return;
      if (id === b) app.runB = a;
      app.setRunA(id);
    } else {
      if (id === b) return;
      if (id === a && b) app.setRunA(b);
      app.runB = id;
    }
  }
  function pickRun(e: MouseEvent, id: string) {
    setRun(e.shiftKey || e.ctrlKey || e.metaKey ? 'B' : 'A', id);
  }
  /** regions take the palette colours no run on this page uses, so a colour means one thing */
  const regionPool = $derived.by(() => {
    const c = chartTheme().cat;
    const runs = Math.min(ensembles.length ? regRuns.length : allIds.length, 4);
    const free = c.filter((_, i) => i >= runs && !(ens && i === 6));
    return free;
  });
  const regionColor = (r: number) => regionPool[r % regionPool.length];

  // ---- field vectors ------------------------------------------------------------------------
  const VECS = ['FOPT', 'FOPR', 'FPR', 'FWCT', 'FGOR', 'FWIT', 'FWPT'];
  let vec = $state('FOPR');
  const sq = createQuery<SeriesResponse>(() => ({ method: 'series', params: { vectors: [vec], runs: runIds, history: true } }));
  const esq = createQuery<EnsembleSeries>(() => (ens ? { method: 'ensemble_series', params: { ensemble: ens, vectors: [vec], members: false } } : null));
  let zoom = $state<[number, number] | null>(null);
  const runSeries = $derived.by((): Series[] => {
    const d = sq.data;
    if (!d) return [];
    const out: Series[] = [];
    const e = ens && esq.data?.ensemble === ens ? esq.data : null;
    const f = e?.vectors[vec];
    if (e && f) {
      out.push({ t: e.t, v: f.p10, band: f.p90, color: ensColor, label: `${ens} P90 – P10`, alpha: 0.2 });
      out.push({ t: e.t, v: f.p50, color: ensColor, label: `${ens} P50`, width: 1.8, alpha: 0.9 });
    }
    runIds
      .filter((id) => d.runs[id]?.vectors[vec])
      .map((id) => ({
        t: d.runs[id].t,
        v: d.runs[id].vectors[vec].v,
        color: colorOf(id),
        label: s.runs.find((r) => r.id === id)?.name ?? id,
        width: id === app.runA ? 2.2 : id === app.runB ? 1.6 : 1.1,
        alpha: id === app.runA || id === app.runB ? 1 : 0.55,
        dash: id === app.runB ? [5, 3] : undefined,
      }))
      .forEach((x) => out.push(x));
    const h = d.history[vec] ?? e?.history[vec];
    if (h) out.push({ t: h.t, v: h.v, color: chartTheme().ink3, label: 'History', dots: true });
    return out;
  });
  /** A − B on A's time base (B interpolated). */
  const diffSeries = $derived.by((): Series[] => {
    const d = sq.data;
    const a = app.runA;
    const b = app.runB;
    if (!d || !a || !b || a === b || !d.runs[a]?.vectors[vec] || !d.runs[b]?.vectors[vec]) return [];
    const ta = d.runs[a].t;
    const va = d.runs[a].vectors[vec].v;
    const tb = d.runs[b].t;
    const vb = d.runs[b].vectors[vec].v;
    const out = new Float32Array(ta.length);
    let j = 0;
    for (let i = 0; i < ta.length; i++) {
      const t = ta[i];
      while (j + 1 < tb.length && tb[j + 1] <= t) j++;
      let y: number;
      if (t <= tb[0]) y = vb[0];
      else if (j + 1 >= tb.length) y = vb[tb.length - 1];
      else y = vb[j] + ((vb[j + 1] - vb[j]) * (t - tb[j])) / (tb[j + 1] - tb[j] || 1);
      out[i] = va[i] - y;
    }
    return [{ t: ta, v: out, color: chartTheme().ink2, label: 'A − B', width: 1.8 }];
  });

  // ---- regions ---------------------------------------------------------------------------
  let region = $state('FIPNUM');
  let phase = $state<'oil' | 'water' | 'gas'>('oil');
  const regRuns = $derived([app.runA, ...(app.runB && app.runB !== app.runA ? [app.runB] : [])].filter(Boolean) as string[]);
  const rq = createQuery<Inplace>(() => ({ method: 'region_inplace', params: { region, runs: regRuns, phase } }));
  $effect(() => {
    const props = rq.data?.regionProps;
    if (props && props.length && !props.includes(region)) region = props[0];
  });
  function at(t: Float64Array, v: Float64Array, nreg: number, r: number, ms: number) {
    const nt = t.length;
    let i = 0;
    while (i + 1 < nt && t[i + 1] <= ms) i++;
    return { now: v[r * nt + i], init: v[r * nt] };
  }
  const bars = $derived.by(() => {
    const d = rq.data;
    const ms = app.dateMs;
    if (!d || ms === null) return [];
    const n = d.ids.length;
    return d.ids.map((id, r) => {
      const per = regRuns.map((rid) => {
        const x = d.runs[rid];
        return x ? { rid, ...at(x.t, x.v, n, r, ms) } : null;
      });
      return { id, label: d.labels[r], per };
    });
  });
  const barMax = $derived(Math.max(1e-12, ...bars.flatMap((b) => b.per.map((p) => Math.max(p?.init ?? 0, p?.now ?? 0)))));
  let regPick = $state<number[]>([]);
  const regSeries = $derived.by((): Series[] => {
    const d = rq.data;
    if (!d) return [];
    const th = chartTheme();
    const n = d.ids.length;
    const order = d.ids.map((_, r) => r);
    const chosen = regPick.length ? order.filter((r) => regPick.includes(d.ids[r])) : order.slice(0, 8);
    const out: Series[] = [];
    regRuns.forEach((rid, ri) => {
      const x = d.runs[rid];
      if (!x) return;
      const nt = x.t.length;
      for (const r of chosen)
        out.push({
          t: x.t,
          v: x.v.subarray(r * nt, (r + 1) * nt),
          color: regionColor(r),
          label: `${d.labels[r]}${regRuns.length > 1 ? (ri ? ' (B)' : ' (A)') : ''}`,
          width: ri ? 1.3 : 1.8,
          dash: ri ? [5, 3] : undefined,
        });
      void n;
    });
    return out;
  });
  const th = $derived(chartTheme());
  let rowH = $state(500);
  const leftH = $derived(Math.max(180, (rowH - 70) * (diffSeries.length ? 0.6 : 0.92)));
  const diffH = $derived(Math.max(120, (rowH - 70) * 0.4 - 8));
  // up to five regions are shown whole in any window; more of them scroll
  const barsH = $derived(Math.min(bars.length * 44 + 8, Math.max(Math.min(bars.length, 5) * 40 + 4, (rowH - 60) * 0.42)));
  const regH = $derived(Math.max(160, rowH - 70 - barsH));
  const PHASES = [
    { value: 'oil', label: 'Oil' },
    { value: 'water', label: 'Water' },
    { value: 'gas', label: 'Gas' },
  ] as const;
</script>

<div class="cmp">
  <section class="card kpi">
    <table>
      <thead>
        <tr>
          <th class="rn">Run</th>
          {#each cols as c (c.key)}<th>{c.label}{#if c.unit && kq.data?.units[c.unit]}<span class="u">{kq.data.units[c.unit]}</span>{/if}</th>{/each}
        </tr>
      </thead>
      <tbody>
        {#each kq.data?.runs ?? [] as r (r.id)}
          <tr class:a={r.id === app.runA} class:b={r.id === app.runB} onclick={(e) => pickRun(e, r.id)}>
            <td class="rn">
              <span class="ab" role="group" aria-label="Compare {r.name} as">
                {#each ['A', 'B'] as const as w (w)}
                  {@const on = r.id === (w === 'A' ? app.runA : app.runB)}
                  <button class:on aria-pressed={on} title="{r.name} is run {w}" disabled={runIds.length < 2 && w === 'B'}
                    onclick={(e) => (e.stopPropagation(), setRun(w, r.id))}>{w}</button>
                {/each}
              </span>
              <span class="sw" style:background={colorOf(r.id)}></span>{r.name}
            </td>
            {#each cols as c (c.key)}
              {@const v = r.kpis[c.key]}
              <td class:best={v !== null && v !== undefined && colBest[c.key] === v} title={v !== null && v !== undefined && colBest[c.key] === v ? 'Best of these runs' : undefined}>
                {#if v !== null && v !== undefined}
                  <span class="bar" style:width="{(Math.abs(v) / colMax[c.key]) * 100}%"></span>
                  <span class="val">{c.fmt(v)}</span>
                {:else}<span class="val muted">–</span>{/if}
              </td>
            {/each}
          </tr>
        {/each}
        {#if ek && dist}
          <tr class="ens">
            <td class="rn"><span class="sw" style:background={ensColor}></span>{ek.ensemble}<span class="n">{ek.members.length}</span></td>
            {#each cols as c (c.key)}
              {@const k = ek.kpis[c.key]}
              {@const d = dist[c.key]}
              <td title={k ? `P90 ${c.fmt(k.p90)} · P50 ${c.fmt(k.p50)} · P10 ${c.fmt(k.p10)}` : ''}>
                {#if k && d}
                  <span class="val">{c.fmt(k.p50)}</span>
                  <span class="dist">
                    <span class="band" style:left="{d.x(k.p90)}%" style:width="{Math.max(0.5, d.x(k.p10) - d.x(k.p90))}%" style:background={ensColor}></span>
                    {#each ek.members as m, i (m)}
                      {@const v = k.values[i]}
                      {#if Number.isFinite(v)}
                        <button class="dot" class:on={m === app.runA} style:left="{d.x(v)}%" title="{ek.names[i]}: {c.fmt(v)}"
                          aria-label="{ek.names[i]}" onclick={() => app.setRunA(m)}></button>
                      {/if}
                    {/each}
                    <span class="p50" style:left="{d.x(k.p50)}%"></span>
                    {#each kq.data?.runs ?? [] as r (r.id)}
                      {@const v = r.kpis[c.key]}
                      {#if v !== null && v !== undefined && r.id === app.runA && !ek.members.includes(r.id)}
                        <span class="mark" style:left="{d.x(v)}%" title="{r.name}: {c.fmt(v)}"></span>
                      {/if}
                    {/each}
                  </span>
                {:else}<span class="val muted">–</span>{/if}
              </td>
            {/each}
          </tr>
        {/if}
      </tbody>
    </table>
  </section>

  <div class="row2" bind:clientHeight={rowH}>
    <section class="card">
      <div class="chips">
        {#each VECS as v (v)}<button class="chip" class:on={v === vec} onclick={() => (vec = v)}>{v}</button>{/each}
      </div>
      <LineChart series={runSeries} height={leftH} title={sq.data?.labels[vec] ?? vec} unit={sq.data?.units[vec] ?? ''} cursorMs={app.dateMs}
        xDomain={zoom} onpick={(ms) => pickStep(ms)} onzoom={(z) => (zoom = z)} />
      {#if diffSeries.length}
        <LineChart series={diffSeries} height={diffH} title="{s.runs.find((r) => r.id === app.runA)?.name} − {s.runs.find((r) => r.id === app.runB)?.name}" unit={sq.data?.units[vec] ?? ''} cursorMs={app.dateMs} xDomain={zoom}
          refs={[{ v: 0, label: 'A = B' }]}
          onpick={(ms) => pickStep(ms)} onzoom={(z) => (zoom = z)} />
      {:else if runIds.length > 1}
        <p class="hint">Pick a run as B in the table to see A − B.</p>
      {/if}
    </section>

    <section class="card">
      <div class="rhead">
        <select bind:value={region} aria-label="Regions">
          {#each rq.data?.regionProps ?? [region] as r (r)}<option value={r}>{r}</option>{/each}
        </select>
        <Segmented label="Phase" bind:value={phase} options={PHASES} size="sm" />
        <span class="src">{rq.data ? `${rq.data.unit} · ${Object.values(rq.data.runs)[0]?.source === 'summary' ? 'simulator in place' : 'pore volume × saturation'}` : ''}</span>
      </div>
      <div class="bars" style:max-height="{barsH}px">
        {#each bars as b (b.id)}
          <button class="brow" class:on={regPick.includes(b.id)} onclick={() => (regPick = regPick.includes(b.id) ? regPick.filter((x) => x !== b.id) : [...regPick, b.id])}>
            <span class="bl">{b.label}</span>
            <span class="track">
              {#each b.per as p, i (i)}
                {#if p}
                  <span class="lane" class:thin={i > 0}>
                    <span class="init" style:width="{(p.init / barMax) * 100}%"></span>
                    <span class="now" style:width="{(p.now / barMax) * 100}%" style:background={regionColor(bars.indexOf(b))}
                      style:opacity={i ? 0.55 : 1}></span>
                  </span>
                {/if}
              {/each}
            </span>
            <span class="rf">
              {#each b.per as p, i (i)}
                {#if p && p.init > 0}<span class:muted={i > 0}>{phase === 'oil' || phase === 'gas' ? fmt.pct(1 - p.now / p.init) : fmt.compact(p.now)}</span>{/if}
              {/each}
            </span>
          </button>
        {/each}
      </div>
      <LineChart series={regSeries} height={regH} title="In place over time" unit={rq.data?.unit ?? ''} cursorMs={app.dateMs} xDomain={zoom}
        onpick={(ms) => pickStep(ms)} onzoom={(z) => (zoom = z)} />
    </section>
  </div>
</div>

<style>
  .cmp { height: 100%; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 14px; box-sizing: border-box; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 12px; min-width: 0; }
  .row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; flex: 1; min-height: 420px; }
  .row2 > .card { overflow: hidden; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
  th { text-align: right; font-weight: 500; color: var(--ink-2); padding: 4px 8px 6px; border-bottom: 1px solid var(--border); white-space: nowrap; }
  th .u { display: block; font-size: 10px; color: var(--ink-3); font-weight: 400; }
  th.rn, td.rn { text-align: left; }
  td { position: relative; text-align: right; padding: 6px 8px; border-bottom: 1px solid var(--border); white-space: nowrap; }
  tbody tr { cursor: pointer; }
  tbody tr:hover { background: var(--surface-hover); }
  tr.b td { background: color-mix(in srgb, var(--ink) 4%, transparent); }
  tr.a td { background: color-mix(in srgb, var(--accent) 9%, transparent); }
  td .bar { position: absolute; right: 8px; bottom: 3px; height: 3px; border-radius: 2px; background: var(--ink-3); opacity: 0.45; max-width: calc(100% - 16px); }
  td.best .val { color: var(--accent-ink); font-weight: 600; }
  td .val { position: relative; }
  .muted { color: var(--ink-3); }
  .sw { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 7px; vertical-align: -1px; }
  .ab { display: inline-flex; gap: 2px; margin-right: 10px; vertical-align: 1px; }
  .ab button { font: inherit; font-size: 11px; font-weight: 600; width: 24px; height: 20px; padding: 0; border: 1px solid var(--border-strong); border-radius: 4px; background: transparent; color: var(--ink-2); cursor: pointer; }
  .ab button:hover:not(:disabled):not(.on) { background: var(--surface-hover); color: var(--ink); }
  .ab button.on { background: var(--accent); border-color: var(--accent); color: var(--on-accent); }
  .ab button.on + button.on, .ab button.on:last-child { background: var(--ink-2); border-color: var(--ink-2); color: var(--surface); }
  .ab button:disabled { opacity: 0.4; cursor: default; }
  .ab button:focus-visible { outline: none; box-shadow: var(--focus-ring); }
  tr.ens { cursor: default; }
  tr.ens:hover { background: transparent; }
  tr.ens td { padding-bottom: 20px; }
  tr.ens .n { margin-left: 6px; font-size: 10px; color: var(--ink-3); }
  .dist { position: absolute; left: 8px; right: 8px; bottom: 5px; height: 11px; }
  .dist .band { position: absolute; top: 3px; height: 5px; border-radius: 3px; opacity: 0.35; }
  .dist .dot { position: absolute; top: 3px; width: 5px; height: 5px; margin-left: -2.5px; padding: 0; border: 0; border-radius: 50%;
    background: var(--ink-2); opacity: 0.55; cursor: pointer; }
  .dist .dot:hover, .dist .dot.on { opacity: 1; background: var(--accent); transform: scale(1.5); }
  .dist .p50 { position: absolute; top: 0; height: 11px; width: 2px; margin-left: -1px; background: var(--ink); border-radius: 1px; }
  .dist .mark { position: absolute; top: -1px; width: 0; height: 0; margin-left: -4px; border: 4px solid transparent; border-top: 6px solid var(--accent); }
  .chips { display: flex; gap: 4px; flex-wrap: wrap; margin-bottom: 6px; }
  .chip { font: inherit; font-size: 11px; padding: 2px 8px; border-radius: 10px; border: 1px solid var(--border); background: transparent; color: var(--ink-2); cursor: pointer; }
  .chip.on { border-color: var(--accent); color: var(--accent-ink); background: color-mix(in srgb, var(--accent) 12%, transparent); }
  .hint { font-size: 11.5px; color: var(--ink-3); margin: 8px 0 0; }
  .rhead { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
  .rhead select { font: inherit; font-size: 12px; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: 4px; padding: 2px 4px; }
  .src { margin-left: auto; font-size: 11px; color: var(--ink-3); }
  .bars { display: flex; flex-direction: column; gap: 3px; margin-bottom: 8px; overflow-y: auto; }
  .brow { display: grid; grid-template-columns: 110px 1fr 86px; align-items: center; gap: 8px; font: inherit; font-size: 12px; color: var(--ink); background: transparent; border: 0; padding: 3px 4px; border-radius: 4px; cursor: pointer; text-align: left; }
  .brow:hover { background: var(--surface-hover); }
  .brow.on { background: color-mix(in srgb, var(--accent) 10%, transparent); }
  .bl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .track { display: flex; flex-direction: column; gap: 2px; }
  .lane { position: relative; height: 12px; }
  .lane.thin { height: 6px; }
  .init { position: absolute; left: 0; top: 0; bottom: 0; border: 1px solid var(--ink-3); border-radius: 2px; box-sizing: border-box; }
  .now { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 2px; }
  .rf { display: flex; flex-direction: column; align-items: flex-end; font-variant-numeric: tabular-nums; font-size: 11.5px; }
</style>
