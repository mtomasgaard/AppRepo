<!--
  Wells: history-match misfit per well and keyword (colour = signed misfit: red simulated too high,
  blue too low), small multiples of one keyword for every well (simulated runs vs history dots),
  and the detail of the picked well (rates, water cut, GOR, BHP, completions per layer over time).
-->
<script lang="ts" module>
  const st = $state({
    kw: 'WOPR',
    sort: 'misfit' as 'misfit' | 'name' | 'cum',
    filter: 'all' as 'all' | 'prod' | 'inj',
    tab: 'rates' as 'rates' | 'rft' | 'plt',
    phase: 'liquid' as 'liquid' | 'gas',
  });
</script>

<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import type { Misfit, SeriesResponse, WellProfile, WellsResponse, ZoneFlow } from '$lib/api/types';
  import { chartTheme, colormap, runColor, vectorColor } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import { pickStep } from '$lib/state/time';
  import Segmented from '$lib/ui/Segmented.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import Completions from './Completions.svelte';
  import RftChart from './RftChart.svelte';
  import PltChart from './PltChart.svelte';

  const s = $derived(app.summary!);
  const KWS = ['WOPR', 'WWPR', 'WGPR', 'WBHP', 'WWIR'];
  const KWNAME: Record<string, string> = { WOPR: 'Oil rate', WWPR: 'Water rate', WGPR: 'Gas rate', WBHP: 'Bottom-hole pressure', WWIR: 'Water injection rate' };
  const mis = createQuery<Misfit>(() => ({ method: 'hm_misfit', params: { run: app.runA, keywords: KWS } }));
  const wq = createQuery<WellsResponse>(() => ({ method: 'wells', params: { run: app.runA } }));
  const typeOf = $derived(new Map((wq.data?.wells ?? []).map((w) => [w.name, w.type])));
  const runIds = $derived(app.compare === 'run' && app.runB ? [app.runA!, app.runB] : [app.runA!]);
  const allWells = $derived(mis.data?.wells ?? []);
  const sparkQ = createQuery<SeriesResponse>(() =>
    allWells.length ? { method: 'series', params: { vectors: allWells.map((w) => `${st.kw}:${w}`), runs: runIds, maxPoints: 90 } } : null,
  );

  const score = (wi: number) => {
    const d = mis.data!;
    let acc = 0;
    let n = 0;
    for (let k = 0; k < d.keywords.length; k++) {
      const v = d.nrms[wi * d.keywords.length + k];
      if (Number.isFinite(v)) (acc += v), n++;
    }
    return n ? acc / n : -1;
  };
  const rows = $derived.by(() => {
    const d = mis.data;
    if (!d) return [];
    let idx = d.wells.map((_, i) => i);
    if (st.filter !== 'all') idx = idx.filter((i) => (st.filter === 'prod') === (typeOf.get(d.wells[i]) === 'prod'));
    if (st.sort === 'misfit') idx.sort((a, b) => score(b) - score(a));
    else idx.sort((a, b) => d.wells[a].localeCompare(d.wells[b], undefined, { numeric: true }));
    return idx;
  });

  // ---- misfit heatmap (canvas, virtualised by the scroll container) ----
  const RH = 18;
  let hmBox = $state<HTMLDivElement>();
  let hmCanvas = $state<HTMLCanvasElement>();
  let hmW = $state(300);
  let hmH = $state(400);
  let hmScroll = $state(0);
  const NAMEW = 74;
  let tip = $state<{ x: number; y: number; title: string; rows: TipRow[] } | null>(null);
  $effect(() => {
    const c = hmCanvas;
    const d = mis.data;
    if (!c || !d) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, hmW, hmH);
    const lut = colormap('diverging');
    const nk = d.keywords.length;
    const cw = (hmW - NAMEW - 6) / nk;
    ctx.font = `11px ${th.fontFamily}`;
    ctx.textBaseline = 'middle';
    // header
    ctx.fillStyle = th.ink2;
    ctx.textAlign = 'center';
    d.keywords.forEach((k, j) => ctx.fillText(k === 'RFT' ? 'RFT' : k.slice(1), NAMEW + cw * (j + 0.5), 9));
    const first = Math.floor(hmScroll / RH);
    const last = Math.min(rows.length, first + Math.ceil(hmH / RH) + 1);
    for (let r = first; r < last; r++) {
      const wi = rows[r];
      const y = 20 + r * RH - hmScroll;
      const name = d.wells[wi];
      if (name === app.well) {
        ctx.fillStyle = th.surface2;
        ctx.fillRect(0, y, hmW, RH);
      }
      ctx.fillStyle = name === app.well ? th.ink : th.ink2;
      ctx.textAlign = 'left';
      ctx.fillText(name, 4, y + RH / 2);
      for (let k = 0; k < nk; k++) {
        const v = d.nrms[wi * nk + k];
        const b = d.bias[wi * nk + k];
        const x = NAMEW + k * cw;
        if (!Number.isFinite(v)) {
          ctx.fillStyle = th.grid;
          ctx.fillRect(x + 1, y + 1, cw - 2, RH - 2);
          continue;
        }
        const signed = Math.sign(b || 0) * Math.min(1, v / 0.6);
        const li = Math.round((0.5 + 0.5 * signed) * 255) * 3;
        ctx.fillStyle = `rgb(${lut[li]},${lut[li + 1]},${lut[li + 2]})`;
        ctx.fillRect(x + 1, y + 1, cw - 2, RH - 2);
      }
    }
  });
  function hmEvent(e: PointerEvent, click: boolean) {
    const d = mis.data;
    if (!d) return;
    const r = hmCanvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top;
    const row = Math.floor((y - 20 + hmScroll) / RH);
    if (row < 0 || row >= rows.length) return void (tip = null);
    const wi = rows[row];
    const nk = d.keywords.length;
    const k = Math.floor((x - NAMEW) / ((hmW - NAMEW - 6) / nk));
    if (click) {
      app.well = d.wells[wi];
      if (k >= 0 && k < nk && d.keywords[k] === 'RFT') st.tab = 'rft';
      else if (k >= 0 && k < nk) (st.kw = d.keywords[k]), (st.tab = 'rates');
      return;
    }
    if (k < 0 || k >= nk) return void (tip = { x, y, title: d.wells[wi], rows: [{ label: 'mean misfit', value: fmt.num(score(wi)) }] });
    const v = d.nrms[wi * nk + k];
    const b = d.bias[wi * nk + k];
    if (d.keywords[k] === 'RFT') {
      const sc = d.rftScale ?? 1;
      tip = { x, y, title: `${d.wells[wi]} · RFT`, rows: Number.isFinite(v) ? [{ label: 'RMS', value: fmt.num(v * sc) }, { label: 'bias', value: fmt.num(b * sc) }] : [{ label: 'no survey', value: '' }] };
      return;
    }
    tip = { x, y, title: `${d.wells[wi]} · ${d.keywords[k]}`, rows: [{ label: 'nRMS', value: fmt.num(v) }, { label: 'bias', value: fmt.pct(b) }] };
  }

  // ---- small multiples ----
  let smBox = $state<HTMLDivElement>();
  let smCanvas = $state<HTMLCanvasElement>();
  let smW = $state(600);
  let smH = $state(400);
  let smScroll = $state(0);
  const CW = 200;
  const ncol = $derived(Math.max(1, Math.floor((smW - 8) / CW)));
  /** the wells that have the vector (an injector has no oil rate): simulated or measured above zero */
  const tiles = $derived.by(() => {
    const d = mis.data;
    const sp = sparkQ.data;
    if (!d || !sp || !d.wells.some((w) => sp.runs[runIds[0]]?.vectors[`${st.kw}:${w}`])) return rows;
    const some = (v?: ArrayLike<number>) => {
      for (let i = 0; v && i < v.length; i++) if (v[i] > 0) return true;
      return false;
    };
    return rows.filter((wi) => {
      const n = `${st.kw}:${d.wells[wi]}`;
      return runIds.some((r) => some(sp.runs[r]?.vectors[n]?.v)) || some(sp.history[n]?.v);
    });
  });
  const smRows = $derived(Math.ceil(tiles.length / ncol));
  /** few wells: the tiles grow to fill the window instead of leaving it empty */
  const CH = $derived(Math.max(86, Math.min(190, Math.floor(smH / Math.max(1, smRows)))));
  $effect(() => {
    const c = smCanvas;
    const d = mis.data;
    const sp = sparkQ.data;
    if (!c || !d) return;
    const th = chartTheme();
    const ctx = setupCanvas(c, smW, smH);
    ctx.font = `11px ${th.fontFamily}`;
    const cw = (smW - 8) / ncol;
    const first = Math.floor(smScroll / CH);
    const last = Math.min(smRows, first + Math.ceil(smH / CH) + 1);
    let t0 = Infinity;
    let t1 = -Infinity;
    if (sp) for (const rid of runIds) {
      const t = sp.runs[rid]?.t;
      if (t?.length) (t0 = Math.min(t0, t[0])), (t1 = Math.max(t1, t[t.length - 1]));
    }
    for (let rr = first; rr < last; rr++) {
      for (let cc = 0; cc < ncol; cc++) {
        const n = rr * ncol + cc;
        if (n >= tiles.length) break;
        const wi = tiles[n];
        const name = d.wells[wi];
        const x0 = 4 + cc * cw;
        const y0 = rr * CH - smScroll;
        const sel = name === app.well;
        ctx.fillStyle = sel ? th.surface2 : th.surface;
        ctx.strokeStyle = sel ? th.accent : th.border;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(x0 + 2, y0 + 2, cw - 4, CH - 4, 6);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = th.ink;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(name, x0 + 9, y0 + 7);
        const sc = score(wi);
        if (sc >= 0) {
          ctx.fillStyle = th.ink2;
          ctx.textAlign = 'right';
          ctx.fillText(`misfit ${fmt.fixed(sc, 2)}`, x0 + cw - 9, y0 + 7);
        }
        if (!sp) continue;
        const vname = `${st.kw}:${name}`;
        const px0 = x0 + 9;
        const px1 = x0 + cw - 9;
        const py0 = y0 + 22;
        const py1 = y0 + CH - 9;
        let hi = 0;
        const h = sp.history[vname];
        const ser: { t: ArrayLike<number>; v: ArrayLike<number>; color: string; dash?: boolean }[] = [];
        runIds.forEach((rid, ri) => {
          const v = sp.runs[rid]?.vectors[vname];
          if (v) ser.push({ t: v.t ?? sp.runs[rid].t, v: v.v, color: vectorColor(st.kw, Math.max(0, s.runs.findIndex((r) => r.id === rid)), runIds.length), dash: ri > 0 });
        });
        for (const q of ser) for (let i = 0; i < q.v.length; i++) if (q.v[i] > hi) hi = q.v[i];
        if (h) for (let i = 0; i < h.v.length; i++) if (h.v[i] > hi) hi = h.v[i];
        if (!(hi > 0)) {
          ctx.fillStyle = th.ink3;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText('—', x0 + cw / 2, (py0 + py1) / 2);
          continue;
        }
        const X = (t: number) => px0 + ((t - t0) / (t1 - t0 || 1)) * (px1 - px0);
        const Y = (v: number) => py1 - (v / hi) * (py1 - py0);
        if (h) {
          ctx.fillStyle = th.ink3;
          for (let i = 0; i < h.v.length; i += Math.max(1, Math.floor(h.v.length / 90))) if (h.v[i] > 0) ctx.fillRect(X(h.t[i]) - 1, Y(h.v[i]) - 1, 2, 2);
        }
        for (const q of ser) {
          ctx.strokeStyle = q.color;
          ctx.lineWidth = 1.4;
          ctx.setLineDash(q.dash ? [4, 3] : []);
          ctx.beginPath();
          for (let i = 0; i < q.v.length; i++) {
            const x = X(q.t[i]);
            const y = Y(q.v[i]);
            if (i) ctx.lineTo(x, y);
            else ctx.moveTo(x, y);
          }
          ctx.stroke();
          ctx.setLineDash([]);
        }
        const cm = app.dateMs;
        if (cm !== null) {
          ctx.fillStyle = th.ink2;
          ctx.globalAlpha = 0.4;
          ctx.fillRect(Math.round(X(cm)), py0, 1, py1 - py0);
          ctx.globalAlpha = 1;
        }
      }
    }
  });
  function smClick(e: PointerEvent) {
    const r = smCanvas!.getBoundingClientRect();
    const x = e.clientX - r.left;
    const y = e.clientY - r.top + smScroll;
    const cw = (smW - 8) / ncol;
    const n = Math.floor(y / CH) * ncol + Math.floor((x - 4) / cw);
    if (n >= 0 && n < tiles.length) app.well = mis.data!.wells[tiles[n]];
  }

  // ---- detail ----
  const dq = createQuery<SeriesResponse>(() =>
    app.well ? { method: 'series', params: { vectors: ['WOPR', 'WWPR', 'WWCT', 'WGOR', 'WBHP', 'WWIR'].map((k) => `${k}:${app.well}`), runs: runIds } } : null,
  );
  function detail(kw: string): Series[] {
    const d = dq.data;
    if (!d || !app.well) return [];
    const name = `${kw}:${app.well}`;
    const out: Series[] = [];
    runIds.forEach((rid, n) => {
      const r = d.runs[rid];
      const v = r?.vectors[name];
      if (v) out.push({ t: r.t, v: v.v, color: vectorColor(kw, Math.max(0, s.runs.findIndex((x) => x.id === rid)), runIds.length), label: s.runs.find((x) => x.id === rid)?.name ?? rid, dash: n ? [5, 3] : undefined });
    });
    const h = d.history[name];
    if (h) out.push({ t: h.t, v: h.v, color: chartTheme().ink2, label: 'history', dots: true });
    return out;
  }
  const profQ = createQuery<WellProfile>(() =>
    app.well && st.tab !== 'rates' ? { method: 'well_profile', params: { well: app.well, runs: runIds, step: app.step } } : null,
  );
  const flowQ = createQuery<ZoneFlow>(() => (app.well && st.tab === 'plt' ? { method: 'well_zone_flow', params: { well: app.well, run: app.runA } } : null));
  const prof = $derived(profQ.data?.well === app.well ? profQ.data : undefined);
  /** the survey shown: the latest on or before the time bar's report interval */
  const survey = $derived.by(() => {
    const sv = prof?.surveys ?? [];
    const dates = app.run?.dates ?? [];
    const next = app.step + 1 < dates.length ? Date.parse(dates[app.step + 1] + 'T00:00:00Z') : Infinity;
    let best: number | null = null;
    for (const t of sv) if (t < next) best = t;
    return best;
  });
  /** RMS of simulated - measured at the shown survey, per run */
  const surveyRms = $derived.by(() => {
    const o = prof?.observed;
    if (!prof || !o || survey == null) return [];
    return prof.runs.map((r) => {
      let acc = 0;
      let n = 0;
      for (let i = 0; i < o.t.length; i++)
        if (o.t[i] === survey && r.atObs && Number.isFinite(r.atObs[i])) (acc += (r.atObs[i] - o.pressure[i]) ** 2), n++;
      return { id: r.id, rms: n ? Math.sqrt(acc / n) : NaN };
    });
  });
  const runIdx = (id: string) => Math.max(0, s.runs.findIndex((x) => x.id === id));
  const ym = (ms: number) => new Date(ms).toISOString().slice(0, 7);

  const detailPanels = $derived.by(() => {
    if (!dq.data || !app.well) return [];
    const inj = typeOf.get(app.well) !== 'prod';
    const kws = inj ? ['WWIR', 'WBHP'] : ['WOPR', 'WWCT', 'WGOR', 'WBHP'];
    return kws.map((kw) => ({ kw, series: detail(kw), unit: dq.data!.units[`${kw}:${app.well}`] ?? '', label: dq.data!.labels[`${kw}:${app.well}`] ?? kw }));
  });
</script>

<div class="wv">
  <section class="hm">
    <div class="tools">
      <select bind:value={st.filter} aria-label="Well type">
        <option value="all">All wells</option>
        <option value="prod">Producers</option>
        <option value="inj">Injectors</option>
      </select>
      <select bind:value={st.sort} aria-label="Sort">
        <option value="misfit">Worst match first</option>
        <option value="name">By name</option>
      </select>
    </div>
    <div class="scroll" bind:this={hmBox} bind:clientWidth={hmW} bind:clientHeight={hmH} onscroll={() => (hmScroll = hmBox!.scrollTop)}>
      <canvas bind:this={hmCanvas} class="sticky" onpointermove={(e) => hmEvent(e, false)} onpointerdown={(e) => hmEvent(e, true)}
        onpointerleave={() => (tip = null)}></canvas>
      <div style:height="{Math.max(0, 20 + rows.length * RH - hmH)}px"></div>
      {#if tip}<Tooltip open x={tip.x} y={tip.y + hmScroll} title={tip.title} rows={tip.rows} />{/if}
    </div>
    <div class="legend"><span>sim low</span><span class="bar"></span><span>sim high</span></div>
  </section>
  <section class="sm">
    <div class="tools">
      {#each KWS as k (k)}
        <button class="chip" class:on={st.kw === k} title={KWNAME[k]} onclick={() => (st.kw = k)}>{k}</button>
      {/each}
      {#if tiles.length < rows.length}<span class="left">{fmt.plural(tiles.length, 'well')} of {rows.length}</span>{/if}
    </div>
    <div class="scroll" bind:this={smBox} bind:clientWidth={smW} bind:clientHeight={smH} onscroll={() => (smScroll = smBox!.scrollTop)}>
      <canvas bind:this={smCanvas} class="sticky" onpointerdown={smClick}></canvas>
      <div style:height="{Math.max(0, smRows * CH - smH)}px"></div>
    </div>
  </section>
  {#if app.well}
    <aside class="detail">
      <header>
        <strong>{app.well}</strong>
        <span>{typeOf.get(app.well) === 'prod' ? 'producer' : 'injector'}</span>
        <IconButton icon="x" label="Close" size="sm" onclick={() => (app.well = null)} />
      </header>
      <Segmented label="Detail" size="sm" bind:value={st.tab}
        options={[{ value: 'rates', label: 'Rates' }, { value: 'rft', label: 'RFT' }, { value: 'plt', label: 'PLT' }]} />
      {#if st.tab === 'rates'}
        {#each detailPanels as p (p.kw)}
          <LineChart series={p.series} height={128} compact title={p.label} unit={p.unit} cursorMs={app.dateMs} onpick={(ms) => pickStep(ms)} />
        {/each}
        <Completions well={app.well} />
      {:else if st.tab === 'rft'}
        {#if prof}
          {#if prof.surveys.length}
            <div class="chips">
              {#each prof.surveys as t (t)}
                <button class="chip" class:on={t === survey} onclick={() => pickStep(t)}>{ym(t)}</button>
              {/each}
            </div>
          {/if}
          <div class="head">
            <strong>Pressure</strong>
            <span>{survey != null ? ym(survey) : `grid ${app.date ?? ''}`}</span>
            {#each surveyRms as r (r.id)}
              {#if Number.isFinite(r.rms)}
                <span class="rms" title="RMS simulated − measured"><i style:background={runColor(runIdx(r.id))}></i>{fmt.num(r.rms)} {prof.unit}</span>
              {/if}
            {/each}
          </div>
          <RftChart profile={prof} {survey} height={380} />
        {:else if profQ.error}
          <EmptyState compact title="No profile" message={profQ.error.message} />
        {/if}
      {:else if prof}
        {#if prof.runs[0]?.plt}
          <div class="head">
            <strong>Flow per connection</strong>
            <span>{app.date ?? ''}</span>
            <Segmented label="Phase" size="sm" bind:value={st.phase} options={[{ value: 'liquid', label: 'Oil + water' }, { value: 'gas', label: 'Gas' }]} />
          </div>
          <PltChart profile={prof} flow={flowQ.data} phase={st.phase} />
        {:else}
          <EmptyState compact title="No connection rates" message="This run has no flow per connection." />
        {/if}
      {/if}
    </aside>
  {/if}
</div>

<style>
  .left { margin-left: auto; font-size: 11px; color: var(--ink-2); }
  .wv { display: flex; height: 100%; }
  section { display: flex; flex-direction: column; min-height: 0; }
  .hm { width: 330px; flex: none; border-right: 1px solid var(--border); background: var(--surface); }
  .sm { flex: 1; min-width: 0; }
  .tools { display: flex; gap: 6px; padding: 8px 10px; flex-wrap: wrap; align-items: center; font-size: 12px; }
  .tools select { font: inherit; background: var(--surface-2); color: var(--ink); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 2px 6px; }
  .scroll { position: relative; flex: 1; overflow-y: auto; overflow-x: hidden; }
  .sticky { position: sticky; top: 0; display: block; }
  .legend { display: flex; gap: 6px; align-items: center; padding: 6px 10px; font-size: 10px; color: var(--ink-2); }
  .legend .bar { flex: 1; height: 6px; border-radius: 3px; background: linear-gradient(90deg, #1757ac, #efefef, #c62f30); }
  .chip {
    font: inherit;
    font-size: 11px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--ink-2);
    border-radius: 999px;
    padding: 2px 9px;
    cursor: pointer;
  }
  .chip.on { border-color: var(--accent); color: var(--ink); background: var(--accent-wash); }
  .detail { width: 360px; flex: none; border-left: 1px solid var(--border); background: var(--surface); overflow-y: auto; padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; }
  header { display: flex; gap: 8px; align-items: center; font-size: 12px; }
  header span { flex: 1; color: var(--ink-2); }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; }
  .head { display: flex; gap: 8px; align-items: center; font-size: 11px; color: var(--ink-2); flex-wrap: wrap; }
  .head strong { color: var(--ink); font-weight: 600; }
  .rms { display: inline-flex; align-items: center; gap: 4px; font-variant-numeric: tabular-nums; }
  .rms i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
</style>
