<!--
  Injection what-if with a capacitance-resistance model fitted on a run: injector -> producer
  connectivities on a map, a multiplier per injector, and the field liquid / oil forecast for the
  scenario against injection held at its recent average.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import LineChart, { type Series } from '$lib/charts/LineChart.svelte';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import StatTile from '$lib/ui/StatTile.svelte';

  interface Fit {
    injectors: string[];
    producers: string[];
    injXY: Float32Array;
    prodXY: Float32Array;
    f: Float32Array; // ni x np
    tau: (number | null)[];
    r2: (number | null)[];
    endMs: number | null;
  }
  interface Fc {
    t: Float64Array;
    base: { liquid: Float32Array; oil: Float32Array; cumOil: number };
    scenario: { liquid: Float32Array; oil: Float32Array; cumOil: number };
    dOil: number[];
    producers: string[];
    injectors: string[];
    baseInjection: number[];
  }

  const s = $derived(app.summary!);
  let horizon = $state(5);
  let mult = $state<Record<string, number>>({});
  let hoverWell = $state<string | null>(null);
  const fitQ = createQuery<Fit>(() => (app.runA ? { method: 'crm_fit', params: { run: app.runA } } : null));
  const multP = $derived(Object.fromEntries(Object.entries(mult).filter(([, v]) => Math.abs(v - 1) > 1e-6)));
  const fcQ = createQuery<Fc>(() => (app.runA ? { method: 'crm_forecast', params: { run: app.runA, multipliers: multP, horizonYears: horizon } } : null), {
    debounceMs: 120,
  });
  const histQ = createQuery<{ runs: Record<string, { t: Float64Array; vectors: Record<string, { v: Float32Array }> }>; units: Record<string, string> }>(
    () => (app.runA ? { method: 'series', params: { vectors: ['FOPR', 'FWPR'], runs: [app.runA], history: false } } : null),
  );

  const medianR2 = $derived.by(() => {
    const r = (fitQ.data?.r2 ?? []).filter((x): x is number => x !== null).sort((a, b) => a - b);
    return r.length ? r[Math.floor(r.length / 2)] : null;
  });

  const series = $derived.by(() => {
    const th = chartTheme();
    const h = histQ.data?.runs[app.runA ?? ''];
    const fc = fcQ.data;
    const liq: Series[] = [];
    const oil: Series[] = [];
    if (h?.vectors.FOPR) {
      const o = h.vectors.FOPR.v;
      const w = h.vectors.FWPR?.v;
      const l = new Float32Array(o.length);
      for (let i = 0; i < o.length; i++) l[i] = o[i] + (w ? w[i] : 0);
      liq.push({ t: h.t, v: l, color: th.ink2, label: 'Simulated', width: 1.2 });
      oil.push({ t: h.t, v: o, color: th.ink2, label: 'Simulated', width: 1.2 });
    }
    if (fc) {
      liq.push({ t: fc.t, v: fc.base.liquid, color: th.ink3, label: 'Injection held', width: 1.6, dash: [6, 4] });
      liq.push({ t: fc.t, v: fc.scenario.liquid, color: th.accent, label: 'Scenario', width: 2 });
      oil.push({ t: fc.t, v: fc.base.oil, color: th.ink3, label: 'Injection held', width: 1.6, dash: [6, 4] });
      oil.push({ t: fc.t, v: fc.scenario.oil, color: th.fluid.oil, label: 'Scenario', width: 2 });
    }
    return { liq, oil };
  });

  // ---- connectivity map -------------------------------------------------------------------
  let canvas = $state<HTMLCanvasElement>();
  let MW = $state(300);
  const MH = $derived(Math.round(MW * 0.85));
  const mapView = $derived.by(() => {
    const f = fitQ.data;
    if (!f) return null;
    const xs: number[] = [];
    const ys: number[] = [];
    for (const a of [f.injXY, f.prodXY]) for (let i = 0; i < a.length; i += 2) (xs.push(a[i]), ys.push(a[i + 1]));
    if (!xs.length) return null;
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const sc = Math.min((MW - 40) / (x1 - x0 || 1), (MH - 40) / (y1 - y0 || 1));
    return { sc, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
  });
  const P = (x: number, y: number): [number, number] => {
    const v = mapView!;
    return [MW / 2 + (x - v.cx) * v.sc, MH / 2 - (y - v.cy) * v.sc];
  };
  $effect(() => {
    const c = canvas;
    const f = fitQ.data;
    const v = mapView;
    if (!c || !f || !v) return;
    const th = chartTheme();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    c.width = Math.round(MW * dpr);
    c.height = Math.round(MH * dpr);
    c.style.width = `${MW}px`;
    c.style.height = `${MH}px`;
    const ctx = c.getContext('2d')!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, MW, MH);
    const ni = f.injectors.length;
    const np = f.producers.length;
    let fmax = 1e-9;
    for (let k = 0; k < f.f.length; k++) fmax = Math.max(fmax, f.f[k]);
    ctx.lineCap = 'round';
    for (let i = 0; i < ni; i++)
      for (let j = 0; j < np; j++) {
        const w = f.f[i * np + j];
        if (w < 0.02 * fmax) continue;
        const focus = hoverWell === null || hoverWell === f.injectors[i] || hoverWell === f.producers[j];
        const m = mult[f.injectors[i]] ?? 1;
        ctx.strokeStyle = m > 1.001 ? th.fluid.water : m < 0.999 ? th.cat[1] : th.fluid.inj;
        ctx.globalAlpha = (focus ? 0.25 + 0.65 * (w / fmax) : 0.06) * (m === 0 ? 0.3 : 1);
        ctx.lineWidth = 1 + 6 * (w / fmax);
        const [ax, ay] = P(f.injXY[i * 2], f.injXY[i * 2 + 1]);
        const [bx, by] = P(f.prodXY[j * 2], f.prodXY[j * 2 + 1]);
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.lineTo(bx, by);
        ctx.stroke();
      }
    ctx.globalAlpha = 1;
    ctx.font = `10px ${th.fontFamily}`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    for (let j = 0; j < np; j++) {
      const [x, y] = P(f.prodXY[j * 2], f.prodXY[j * 2 + 1]);
      ctx.fillStyle = th.fluid.oil;
      ctx.beginPath();
      ctx.arc(x, y, 4, 0, Math.PI * 2);
      ctx.fill();
      if (hoverWell === f.producers[j] || np <= 30) {
        ctx.fillStyle = th.ink2;
        ctx.fillText(f.producers[j], x + 6, y);
      }
    }
    for (let i = 0; i < ni; i++) {
      const [x, y] = P(f.injXY[i * 2], f.injXY[i * 2 + 1]);
      ctx.fillStyle = th.fluid.water;
      ctx.beginPath();
      ctx.moveTo(x, y - 6);
      ctx.lineTo(x + 5.5, y + 4);
      ctx.lineTo(x - 5.5, y + 4);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = th.ink;
      ctx.fillText(f.injectors[i], x + 7, y);
    }
  });
  function mapHover(e: PointerEvent) {
    const f = fitQ.data;
    if (!f || !mapView) return;
    const r = canvas!.getBoundingClientRect();
    const mx = e.clientX - r.left;
    const my = e.clientY - r.top;
    let best: string | null = null;
    let bd = 10;
    const test = (names: string[], xy: Float32Array) =>
      names.forEach((n, i) => {
        const [x, y] = P(xy[i * 2], xy[i * 2 + 1]);
        const d = Math.hypot(x - mx, y - my);
        if (d < bd) ((bd = d), (best = n));
      });
    test(f.injectors, f.injXY);
    test(f.producers, f.prodXY);
    hoverWell = best;
  }
  const prodRows = $derived.by(() => {
    const f = fitQ.data;
    const fc = fcQ.data;
    if (!f) return [];
    return f.producers
      .map((name, j) => ({ name, tau: f.tau[j], r2: f.r2[j], d: fc?.dOil[j] ?? 0 }))
      .sort((a, b) => Math.abs(b.d) - Math.abs(a.d));
  });
  const dCum = $derived(fcQ.data ? fcQ.data.scenario.cumOil - fcQ.data.base.cumOil : null);
  let H = $state(700);
  const oilUnit = $derived(histQ.data?.units?.FOPR ?? '');
</script>

<div class="inj">
  <aside class="side">
    <div class="mapbox" bind:clientWidth={MW}>
      <canvas bind:this={canvas} onpointermove={mapHover} onpointerleave={() => (hoverWell = null)}></canvas>
    </div>
    {#if medianR2 !== null && medianR2 < 0.5}
      <p class="warn">The model fits this run poorly (median R² {medianR2.toFixed(2)}): producers on pressure control or few injectors. Treat the forecast with care.</p>
    {/if}
    <div class="ihead">
      <span>Injection rate ×</span>
      <button class="link" onclick={() => (mult = {})} disabled={!Object.keys(multP).length}>reset</button>
    </div>
    <label class="all">All injectors
      <input type="range" min="0" max="2" step="0.05" value={1}
        oninput={(e) => (mult = Object.fromEntries((fitQ.data?.injectors ?? []).map((n) => [n, +e.currentTarget.value])))} />
    </label>
    <div class="ilist">
      {#each fitQ.data?.injectors ?? [] as n, i (n)}
        <label class="irow" class:hot={hoverWell === n}>
          <span class="in">{n}</span>
          <input type="range" min="0" max="2" step="0.05" value={mult[n] ?? 1} oninput={(e) => (mult = { ...mult, [n]: +e.currentTarget.value })} />
          <span class="iv">{(mult[n] ?? 1).toFixed(2)}×</span>
          <span class="ib">{fmt.compact(fcQ.data?.baseInjection[i] ?? 0)}</span>
        </label>
      {/each}
    </div>
    <label class="all">Horizon {horizon} years<input type="range" min="1" max="20" step="1" bind:value={horizon} /></label>
  </aside>

  <div class="main" bind:clientHeight={H}>
    <div class="tiles">
      <StatTile label="Oil over the horizon, scenario" value={fmt.compact(fcQ.data?.scenario.cumOil)} detail={oilUnit.replace('/DAY', '')} />
      <StatTile label="Change against injection held" value={dCum === null ? '–' : `${dCum >= 0 ? '+' : ''}${fmt.compact(dCum)}`}
        detail={dCum !== null && fcQ.data?.base.cumOil ? fmt.pct(dCum / fcQ.data.base.cumOil) : ''} />
      <StatTile label="Model fit, median R²" value={medianR2 === null ? '–' : medianR2.toFixed(2)} detail={`${fitQ.data?.producers.length ?? 0} producers`} />
    </div>
    <LineChart series={series.oil} height={Math.max(180, (H - 330) * 0.5)} title="Oil rate" unit={oilUnit} />
    <LineChart series={series.liq} height={Math.max(160, (H - 330) * 0.5)} title="Liquid rate" unit={oilUnit} />
    <table>
      <thead><tr><th class="l">Producer</th><th>τ days</th><th>R²</th><th>Δ oil</th></tr></thead>
      <tbody>
        {#each prodRows.slice(0, 12) as r (r.name)}
          <tr onpointerenter={() => (hoverWell = r.name)} onpointerleave={() => (hoverWell = null)}>
            <td class="l">{r.name}</td>
            <td>{r.tau === null ? '–' : Math.round(r.tau)}</td>
            <td class:bad={r.r2 !== null && r.r2 < 0.5}>{r.r2 === null ? '–' : r.r2.toFixed(2)}</td>
            <td class:pos={r.d > 0} class:neg={r.d < 0}>{r.d >= 0 ? '+' : ''}{fmt.compact(r.d)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    <p class="note">Capacitance-resistance model (liquid from injection, time constant per producer, nearest {8} injectors); oil from a water-oil ratio
      extrapolated against cumulative liquid. Fitted on {s.runs.find((r) => r.id === app.runA)?.name ?? app.runA}.</p>
  </div>
</div>

<style>
  .inj { display: flex; height: 100%; min-height: 0; }
  .side { width: 320px; flex: none; padding: 12px; display: flex; flex-direction: column; gap: 8px; border-right: 1px solid var(--border); overflow-y: auto; font-size: 12px; }
  .mapbox { width: 100%; }
  canvas { display: block; background: var(--page); border-radius: var(--radius-sm); }
  .warn { margin: 0; font-size: 11.5px; color: var(--warning, #d9a441); }
  .ihead { display: flex; justify-content: space-between; color: var(--ink-2); }
  .link { border: 0; background: none; color: var(--accent-ink); font: inherit; font-size: 11px; padding: 0; cursor: pointer; }
  .link:disabled { color: var(--ink-3); cursor: default; }
  .all { display: flex; flex-direction: column; gap: 3px; color: var(--ink-2); }
  input[type='range'] { accent-color: var(--accent); }
  .ilist { display: flex; flex-direction: column; gap: 2px; }
  .irow { display: grid; grid-template-columns: 54px 1fr 40px 48px; gap: 6px; align-items: center; padding: 1px 3px; border-radius: 4px; }
  .irow.hot { background: var(--surface-hover); }
  .in { font-weight: 600; }
  .iv { text-align: right; font-variant-numeric: tabular-nums; }
  .ib { text-align: right; color: var(--ink-3); font-variant-numeric: tabular-nums; }
  .main { flex: 1; min-width: 0; padding: 12px 16px; display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
  .tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 4px; }
  table { border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
  th { text-align: right; font-weight: 500; color: var(--ink-2); padding: 4px 10px; border-bottom: 1px solid var(--border); }
  td { text-align: right; padding: 4px 10px; border-bottom: 1px solid var(--border); }
  .l { text-align: left; }
  .bad { color: var(--warning, #d9a441); }
  .pos { color: var(--success, #4caf7d); }
  .neg { color: var(--danger, #e66); }
  .note { font-size: 11px; color: var(--ink-3); margin: 6px 0 0; }
</style>
