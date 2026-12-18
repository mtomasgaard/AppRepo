<!--
  Vertical profile of one zone: grid layer means with the P10-P90 band of the layer's cells,
  blocked-well cell means per layer, and the wells' vertical trend of the linked curve
  (samples positioned proportionally between zone top and base, as many bins as the zone
  has grid layers) on the same axes. y = relative position in the zone, top at the top.
-->
<script lang="ts">
  import { scaleLinear, scaleLog } from 'd3-scale';
  import type { GridVerticalProfile } from '$lib/api/types.grid';
  import type { VerticalTrendContinuousResult } from '$lib/api/types.stats';
  import type { CurveInfo } from '$lib/api/types';
  import { chartTheme, withAlpha } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { popColor, popDash, finite } from './qc.svelte';

  interface Props {
    zone: string;
    profile: GridVerticalProfile;
    trend: VerticalTrendContinuousResult | null;
    curve: CurveInfo | undefined;
    domain: [number, number];
    log: boolean;
    height?: number;
    showYLabels?: boolean;
  }
  let { zone, profile, trend, curve, domain, log, height = 300, showYLabels = true }: Props = $props();

  const M = $derived({ top: 8, right: 12, bottom: 36, left: showYLabels ? 44 : 12 });
  let width = $state(0);
  let hover = $state<{ i: number; px: number; py: number } | null>(null);
  const t = $derived(chartTheme());
  const nL = $derived(profile.k.length);
  const unit = $derived(curve?.unit ?? '');

  const x = $derived(
    (log ? scaleLog() : scaleLinear()).domain(domain).range([M.left, Math.max(M.left + 10, width - M.right)]),
  );
  const y = $derived(scaleLinear().domain([0, 1]).range([M.top, height - M.bottom]));
  const pos = (i: number, n: number) => (i + 0.5) / n;
  const xTicks = $derived.by(() => {
    const tv = x.ticks(log ? 3 : Math.max(2, Math.floor(width / 70))) as number[];
    return log ? tv.filter((v) => Math.abs(Math.log10(v) - Math.round(Math.log10(v))) < 1e-9) : tv;
  });
  const xf = $derived(log ? (v: number) => fmt.num(v) : tickFormat(domain[1]));
  const ok = (v: number | null | undefined) => finite(v) && (!log || v > 0);
  const cx = (v: number) => x(log ? Math.max(v, domain[0]) : v);

  function linePath(vals: ArrayLike<number | null>, n: number): string {
    let d = '';
    let pen = false;
    for (let i = 0; i < n; i++) {
      const v = vals[i];
      if (!ok(v)) {
        pen = false;
        continue;
      }
      d += `${pen ? 'L' : 'M'}${cx(v as number)},${y(pos(i, n))}`;
      pen = true;
    }
    return d;
  }
  /** P10-P90 band, split where a layer has no cells */
  const band = $derived.by(() => {
    const p10 = profile.p10, p90 = profile.p90;
    if (!p10 || !p90) return '';
    const parts: string[] = [];
    let run: number[] = [];
    const flush = () => {
      if (run.length) {
        const fwd = run.map((i) => `${cx(p10[i])},${y(pos(i, nL))}`);
        const back = [...run].reverse().map((i) => `${cx(p90[i])},${y(pos(i, nL))}`);
        parts.push('M' + fwd.join('L') + 'L' + back.join('L') + 'Z');
      }
      run = [];
    };
    for (let i = 0; i < nL; i++) {
      if (ok(p10[i]) && ok(p90[i])) run.push(i);
      else flush();
    }
    flush();
    return parts.join('');
  });
  const blockedPts = $derived.by(() => {
    const b = profile.blocked;
    if (!b?.mean) return [];
    const out: { i: number; v: number }[] = [];
    for (let i = 0; i < nL; i++) if (b.n[i] > 0 && ok(b.mean[i])) out.push({ i, v: b.mean[i] });
    return out;
  });
  const trendN = $derived(trend?.mean.length ?? 0);

  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const py = e.clientY - box.top;
    const f = y.invert(py);
    if (f < -0.02 || f > 1.02) {
      hover = null;
      return;
    }
    const i = Math.max(0, Math.min(nL - 1, Math.floor(f * nL)));
    hover = { i, px: e.clientX - box.left, py: y(pos(i, nL)) };
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const i = hover.i;
    const f = pos(i, nL);
    const rows: TipRow[] = [
      { label: 'grid mean', value: fmt.unit(profile.mean?.[i], unit), color: popColor('grid'), key: 'line' },
      { label: 'grid P10 – P90', value: fmt.range(profile.p10?.[i], profile.p90?.[i]) },
      { label: 'grid cells', value: fmt.int(profile.n[i]) },
    ];
    if (profile.blocked?.mean)
      rows.push({
        label: `blocked mean (${fmt.plural(profile.blocked.n[i], 'cell')})`,
        value: fmt.unit(profile.blocked.mean[i], unit),
        color: popColor('blocked'),
        key: 'dot' as const,
      });
    if (trend && trendN) {
      const j = Math.max(0, Math.min(trendN - 1, Math.floor(f * trendN)));
      rows.push({
        label: `wells mean (${fmt.plural(trend.nWells[j], 'well')})`,
        value: fmt.unit(trend.mean[j], unit),
        color: popColor('logs'),
        key: 'line' as const,
      });
    }
    return { title: `K ${profile.k[i]} · ${fmt.pct(f).replace('.0%', '%')} down the zone`, rows };
  });
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    <svg {width} {height} role="img" aria-label="Vertical profile of {zone}" onpointermove={move}>
      {#each [0, 0.25, 0.5, 0.75, 1] as f (f)}
        <line class="grid" x1={M.left} x2={width - M.right} y1={y(f)} y2={y(f)} />
        {#if showYLabels}
          <text class="tick" x={M.left - 6} y={y(f)} dy="0.32em" text-anchor="end">{f === 0 ? 'top' : f === 1 ? 'base' : f.toFixed(2)}</text>
        {/if}
      {/each}
      {#each xTicks as v (v)}
        <line class="grid" x1={x(v)} x2={x(v)} y1={M.top} y2={height - M.bottom} />
        <text class="tick" x={x(v)} y={height - M.bottom + 15} text-anchor="middle">{xf(v)}</text>
      {/each}
      <line class="axis" x1={M.left} x2={width - M.right} y1={height - M.bottom} y2={height - M.bottom} />
      <text class="axlabel" x={(M.left + width - M.right) / 2} y={height - 4} text-anchor="middle">{zone} · K {profile.kRange[0]}–{profile.kRange[1]}</text>

      {#if hover}
        <rect class="hl" x={M.left} y={y(hover.i / nL)} width={Math.max(0, width - M.right - M.left)} height={Math.max(1, y(1 / nL) - y(0))} />
      {/if}
      <path d={band} fill={withAlpha(popColor('grid'), 0.14)} />
      {#if profile.mean}
        <path class="line" d={linePath(profile.mean, nL)} stroke={popColor('grid')} />
      {/if}
      {#if trend}
        <path class="line" d={linePath(trend.mean, trendN)} stroke={popColor('logs')} stroke-dasharray={popDash('logs')} />
      {/if}
      {#each blockedPts as b (b.i)}
        <circle cx={cx(b.v)} cy={y(pos(b.i, nL))} r="4" fill={popColor('blocked')} stroke={t.surface} stroke-width="1.5" />
      {/each}
    </svg>
  {/if}
  <Tooltip open={!!tip} x={hover?.px} y={hover?.py} title={tip?.title} rows={tip?.rows ?? []} />
</div>

<style>
  .wrap {
    position: relative;
    min-width: 0;
  }
  svg {
    display: block;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .axis {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axlabel {
    fill: var(--ink);
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  .line {
    fill: none;
    stroke-width: 2;
    stroke-linejoin: round;
    stroke-linecap: round;
  }
  .hl {
    fill: var(--surface-hover);
  }
</style>
