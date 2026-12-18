<!--
  Vertical proportion curves of a discrete pair for one zone, side by side: wells (log
  samples positioned proportionally in the zone), blocked cells per grid layer, and grid cells
  per layer. Each layer is a full-width stack of code proportions; top of the zone at the top.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { GridVerticalProfile } from '$lib/api/types.grid';
  import type { VerticalTrendDiscreteResult } from '$lib/api/types.stats';
  import { codeColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { POP_SHORT, popColor, type Pop } from './qc.svelte';

  interface Props {
    zone: string;
    curve: string;
    profile: GridVerticalProfile;
    trend: VerticalTrendDiscreteResult | null;
    height?: number;
  }
  let { zone, curve, profile, trend, height = 280 }: Props = $props();

  const M = { top: 22, bottom: 24, left: 36, gap: 10 };
  let width = $state(0);
  let hover = $state<{ col: number; i: number; px: number; py: number } | null>(null);

  interface Column {
    pop: Pop;
    n: number;
    nLayers: number;
    /** code -> fraction for layer i (NaN when the layer is empty) */
    at: (i: number, code: number) => number;
    count: (i: number) => number;
  }
  const columns = $derived.by<Column[]>(() => {
    const cols: Column[] = [];
    const nG = profile.k.length;
    const gIdx = new Map((profile.codes ?? []).map((c, j) => [c.code, j]));
    const nc = profile.codes?.length ?? 0;
    if (trend) {
      const tIdx = new Map(trend.codes.map((c, j) => [c.code, j]));
      const nT = trend.n.length;
      cols.push({
        pop: 'logs',
        n: trend.nSamples,
        nLayers: nT,
        at: (i, code) => (tIdx.has(code) ? trend.proportions[tIdx.get(code)! * nT + i] : 0),
        count: (i) => trend.n[i],
      });
    }
    const b = profile.blocked;
    if (b?.fraction) {
      const bf = b.fraction;
      cols.push({
        pop: 'blocked',
        n: b.n.reduce((a, v) => a + v, 0),
        nLayers: nG,
        at: (i, code) => (b.n[i] > 0 && gIdx.has(code) ? bf[i * nc + gIdx.get(code)!] : NaN),
        count: (i) => b.n[i],
      });
    }
    if (profile.fraction) {
      const gf = profile.fraction;
      cols.push({
        pop: 'grid',
        n: profile.n.reduce((a, v) => a + v, 0),
        nLayers: nG,
        at: (i, code) => (profile.n[i] > 0 && gIdx.has(code) ? gf[i * nc + gIdx.get(code)!] : NaN),
        count: (i) => profile.n[i],
      });
    }
    return cols;
  });
  const codes = $derived.by(() => {
    const m = new Map<number, string>();
    for (const c of trend?.codes ?? []) m.set(c.code, c.name);
    for (const c of profile.codes ?? []) m.set(c.code, c.name);
    return [...m.entries()].sort((a, b) => a[0] - b[0]).map(([code, name]) => ({ code, name }));
  });
  const colW = $derived(Math.max(20, (width - M.left - M.gap * (columns.length - 1)) / Math.max(1, columns.length)));
  const y = $derived(scaleLinear().domain([0, 1]).range([M.top, height - M.bottom]));

  function cells(col: Column, ci: number) {
    const x0 = M.left + ci * (colW + M.gap);
    const out: { x: number; y: number; w: number; h: number; fill: string; key: string }[] = [];
    const n = col.nLayers;
    for (let i = 0; i < n; i++) {
      let acc = 0;
      const y0 = y(i / n), y1 = y((i + 1) / n);
      for (const c of codes) {
        const f = col.at(i, c.code);
        if (!(f > 0)) continue;
        out.push({ x: x0 + acc * colW, y: y0, w: f * colW, h: Math.max(0.5, y1 - y0), fill: codeColor(curve, c.code), key: `${i}-${c.code}` });
        acc += f;
      }
    }
    return out;
  }
  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left, py = e.clientY - box.top;
    const ci = Math.floor((px - M.left) / (colW + M.gap));
    const fr = y.invert(py);
    if (ci < 0 || ci >= columns.length || fr < 0 || fr > 1) {
      hover = null;
      return;
    }
    const i = Math.min(columns[ci].nLayers - 1, Math.floor(fr * columns[ci].nLayers));
    hover = { col: ci, i, px, py };
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const col = columns[hover.col];
    const rows: TipRow[] = codes
      .map((c) => ({ c, f: col.at(hover!.i, c.code) }))
      .filter((d) => d.f > 0)
      .map((d) => ({ label: d.c.name, value: fmt.pct(d.f), color: codeColor(curve, d.c.code), key: 'rect' as const }));
    const unitWord = col.pop === 'logs' ? 'sample' : 'cell';
    const where = col.pop === 'logs' ? `${fmt.pct((hover.i + 0.5) / col.nLayers)} down` : `K ${profile.k[hover.i]}`;
    return {
      title: `${POP_SHORT[col.pop]} · ${where}`,
      subtitle: fmt.plural(col.count(hover.i), unitWord),
      rows: rows.length ? rows : [{ label: 'no data in this layer', value: '' }],
    };
  });
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    <svg {width} {height} role="img" aria-label="Vertical proportion curves of {curve} in {zone}" onpointermove={move}>
      {#each [0, 0.5, 1] as f (f)}
        <text class="tick" x={M.left - 6} y={y(f)} dy="0.32em" text-anchor="end">{f === 0 ? 'top' : f === 1 ? 'base' : '0.5'}</text>
      {/each}
      {#each columns as col, ci (col.pop)}
        {@const x0 = M.left + ci * (colW + M.gap)}
        <line x1={x0} x2={x0 + 14} y1="8" y2="8" stroke={popColor(col.pop)} stroke-width="2" stroke-linecap="round" />
        <text class="head" x={x0 + 18} y="8" dy="0.34em">{POP_SHORT[col.pop]}</text>
        <rect class="track" x={x0} y={M.top} width={colW} height={y(1) - y(0)} />
        {#each cells(col, ci) as r (r.key)}
          <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={r.fill} />
        {/each}
        {#if hover?.col === ci}
          <rect class="hl" x={x0 - 1} y={y(hover.i / col.nLayers) - 0.5} width={colW + 2} height={y((hover.i + 1) / col.nLayers) - y(hover.i / col.nLayers) + 1} />
        {/if}
      {/each}
      <text class="axlabel" x={M.left} y={height - 6}>{zone}</text>
    </svg>
  {/if}
  <Tooltip open={!!tip} x={hover?.px} y={hover?.py} title={tip?.title} subtitle={tip?.subtitle} rows={tip?.rows ?? []} />
</div>

<style>
  .wrap {
    position: relative;
    min-width: 0;
  }
  svg {
    display: block;
  }
  .track {
    fill: var(--surface-2);
  }
  .hl {
    fill: none;
    stroke: var(--ink);
    stroke-width: 1.5;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .head {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .axlabel {
    fill: var(--ink);
    font-size: var(--fs-sm);
    font-weight: 600;
  }
</style>
