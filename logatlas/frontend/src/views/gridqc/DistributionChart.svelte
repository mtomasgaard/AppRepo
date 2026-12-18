<!--
  THE chart of Grid QC: the three populations (logs, blocked wells, grid) as overlaid step
  histograms on the backend's shared bins, or as CDFs. Vertical reference lines at the three
  means carry direct labels in a band above the plot (staggered when they collide); the
  crosshair snaps to a bin (histogram) or bin edge (CDF) and lists every population.
-->
<script lang="ts">
  import { scaleLinear, scaleLog } from 'd3-scale';
  import type { GridCompareContinuous } from '$lib/api/types.grid';
  import type { CurveInfo } from '$lib/api/types';
  import { chartTheme, withAlpha } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { POPS, POP_SHORT, popColor, popDash, finite, type Pop } from './qc.svelte';

  interface Props {
    data: GridCompareContinuous;
    show: Record<Pop, boolean>;
    mode: 'hist' | 'cdf';
    curve: CurveInfo | undefined;
    height?: number;
  }
  let { data, show, mode, curve, height = 300 }: Props = $props();

  const LABEL_ROW = 16;
  const M = { left: 52, right: 18, bottom: 38 };

  let width = $state(0);
  let hover = $state<{ i: number; px: number; py: number } | null>(null);

  const pops = $derived(POPS.filter((p) => show[p] && data.populations[p].stats.n > 0));
  const unit = $derived(curve?.unit ?? '');
  const edges = $derived(data.edges);
  const logX = $derived(data.scale === 'log' && edges[0] > 0);

  // mean labels: greedy rows so labels never overlap
  const labels = $derived.by(() => {
    const items = pops
      .map((p) => ({ p, v: data.populations[p].stats.mean, text: `${POP_SHORT[p]} mean ${fmt.num(data.populations[p].stats.mean)}` }))
      .filter((d) => finite(d.v))
      .map((d) => ({ ...d, x: x(d.v as number), w: d.text.length * 6.3 + 16 }))
      .sort((a, b) => a.x - b.x);
    const rowsEnd: number[] = [];
    return items.map((d) => {
      // anchor the label at the line, flip to the left near the right edge
      const left = d.x + d.w > width - 4 ? d.x - d.w : d.x;
      let row = rowsEnd.findIndex((end) => end + 6 <= left);
      if (row < 0) {
        row = rowsEnd.length;
        rowsEnd.push(0);
      }
      rowsEnd[row] = left + d.w;
      return { ...d, left, row };
    });
  });
  const nRows = $derived(Math.max(1, ...labels.map((l) => l.row + 1)));
  const top = $derived(nRows * LABEL_ROW + 10);
  const plotH = $derived(Math.max(60, height - top - M.bottom));

  const x = $derived.by(() => {
    const dom: [number, number] = [edges[0], edges[edges.length - 1]];
    const r: [number, number] = [M.left, Math.max(M.left + 10, width - M.right)];
    return logX ? scaleLog().domain(dom).range(r) : scaleLinear().domain(dom).range(r);
  });
  const yMax = $derived(
    mode === 'cdf' ? 1 : Math.max(0.01, ...pops.flatMap((p) => data.populations[p].fraction)) * 1.08,
  );
  const y = $derived(scaleLinear().domain([0, yMax]).range([top + plotH, top]).nice());
  const xTicks = $derived(logX ? (x.ticks(6) as number[]).filter((_, i, a) => a.length <= 7 || i % 2 === 0) : x.ticks(Math.max(3, Math.floor(width / 90))));
  const yTicks = $derived(y.ticks(4));
  const xf = $derived(logX ? (v: number) => fmt.num(v) : tickFormat(Math.max(Math.abs(edges[0]), Math.abs(edges[edges.length - 1]))));

  function stepPath(f: number[]): string {
    let d = `M${x(edges[0])},${y(0)}`;
    for (let i = 0; i < f.length; i++) d += `V${y(f[i])}H${x(edges[i + 1])}`;
    return d + `V${y(0)}`;
  }
  function cdfPath(c: number[]): string {
    return c.map((v, i) => `${i ? 'L' : 'M'}${x(edges[i])},${y(v)}`).join('');
  }

  // ---- hover: snap to bin (hist) / edge (cdf)
  function locate(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    if (px < M.left - 8 || px > width - M.right + 8) {
      hover = null;
      return;
    }
    const v = x.invert(px);
    let i: number;
    if (mode === 'hist') {
      i = edges.findIndex((ed, k) => k > 0 && v <= ed) - 1;
      if (i < 0) i = v < edges[0] ? 0 : edges.length - 2;
    } else {
      i = 0;
      let best = Infinity;
      edges.forEach((ed, k) => {
        const d = Math.abs(x(ed) - px);
        if (d < best) {
          best = d;
          i = k;
        }
      });
    }
    hover = { i, px, py };
  }
  function keynav(e: KeyboardEvent) {
    const last = mode === 'hist' ? edges.length - 2 : edges.length - 1;
    const cur = hover?.i ?? -1;
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const i = Math.max(0, Math.min(last, cur + step));
    hover = { i, px: hoverX(i), py: top + 20 };
  }
  function hoverX(i: number) {
    return mode === 'hist' ? (x(edges[i]) + x(edges[i + 1])) / 2 : x(edges[i]);
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const i = hover.i;
    if (mode === 'hist') {
      return {
        title: `${fmt.range(edges[i], edges[i + 1], unit || undefined)}`,
        rows: pops.map((p) => ({
          label: POP_SHORT[p],
          value: fmt.pct(data.populations[p].fraction[i]),
          color: popColor(p),
          key: 'line' as const,
        })),
      };
    }
    return {
      title: `≤ ${fmt.unit(edges[i], unit)}`,
      rows: pops.map((p) => ({
        label: POP_SHORT[p],
        value: fmt.pct(data.populations[p].cdf[i]),
        color: popColor(p),
        key: 'line' as const,
      })),
    };
  });
  const t = $derived(chartTheme());
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    <!-- keyboard: arrow keys step through bins; same readout as hover -->
    <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
    <svg
      {width}
      {height}
      role="img"
      tabindex="0"
      aria-label="{mode === 'hist' ? 'Histograms' : 'Cumulative distributions'} of {data.curve} for logs, blocked wells and grid; use the arrow keys to read bins"
      onpointermove={locate}
      onkeydown={keynav}
      onblur={() => (hover = null)}
    >
      <!-- grid + axes -->
      {#each yTicks as v (v)}
        <line class="grid" x1={M.left} x2={width - M.right} y1={y(v)} y2={y(v)} />
        <text class="tick" x={M.left - 6} y={y(v)} dy="0.32em" text-anchor="end">{mode === 'hist' ? fmt.pct(v).replace('.0%', '%') : fmt.pct(v).replace('.0%', '%')}</text>
      {/each}
      {#each xTicks as v (v)}
        <line class="tickmark" x1={x(v)} x2={x(v)} y1={top + plotH} y2={top + plotH + 4} />
        <text class="tick" x={x(v)} y={top + plotH + 16} text-anchor="middle">{xf(v)}</text>
      {/each}
      <line class="axis" x1={M.left} x2={width - M.right} y1={top + plotH} y2={top + plotH} />
      <text class="axlabel" x={(M.left + width - M.right) / 2} y={height - 4} text-anchor="middle">
        {data.curve}{unit ? ` (${unit})` : ''}{logX ? ' · log scale' : ''} · grid property {data.property}
      </text>
      <text class="axlabel" transform="translate(12,{top + plotH / 2}) rotate(-90)" text-anchor="middle">
        {mode === 'hist' ? 'Fraction of population' : 'Cumulative fraction'}
      </text>

      {#if hover && mode === 'hist'}
        <rect class="band" x={x(edges[hover.i])} y={top} width={Math.max(1, x(edges[hover.i + 1]) - x(edges[hover.i]))} height={plotH} />
      {/if}

      <!-- series: grid first (widest, behind), logs last -->
      {#each [...pops].reverse() as p (p)}
        {#if mode === 'hist'}
          <path d={stepPath(data.populations[p].fraction)} fill={withAlpha(popColor(p), 0.08)} stroke={popColor(p)} stroke-dasharray={popDash(p) || undefined} class="series" />
        {:else}
          <path d={cdfPath(data.populations[p].cdf)} fill="none" stroke={popColor(p)} stroke-dasharray={popDash(p) || undefined} class="series" />
        {/if}
      {/each}

      <!-- mean reference lines with direct labels in the band above -->
      {#each labels as l (l.p)}
        <line class="mean" x1={l.x} x2={l.x} y1={(l.row + 1) * LABEL_ROW - 2} y2={top + plotH} stroke={popColor(l.p)} />
        <g transform="translate({l.left},{l.row * LABEL_ROW})">
          <rect class="lblbg" x="-2" y="1" width={l.w} height={LABEL_ROW - 2} rx="3" />
          <line x1="2" x2="12" y1={LABEL_ROW / 2} y2={LABEL_ROW / 2} stroke={popColor(l.p)} stroke-dasharray={popDash(l.p) || undefined} stroke-width="2" stroke-linecap="round" />
          <text class="lbl" x="16" y={LABEL_ROW / 2} dy="0.34em">{l.text}</text>
        </g>
      {/each}

      {#if hover}
        <line class="cross" x1={hoverX(hover.i)} x2={hoverX(hover.i)} y1={top} y2={top + plotH} />
        {#if mode === 'cdf'}
          {#each pops as p (p)}
            <circle cx={x(edges[hover.i])} cy={y(data.populations[p].cdf[hover.i])} r="4" fill={popColor(p)} stroke={t.surface} stroke-width="2" />
          {/each}
        {/if}
      {/if}
    </svg>
  {/if}
  <Tooltip open={!!tip} x={hover?.px} y={hover?.py} title={tip?.title} rows={tip?.rows ?? []} />
</div>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    outline: none;
  }
  svg:focus-visible {
    box-shadow: var(--focus-ring);
    border-radius: 4px;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .axis,
  .tickmark {
    stroke: var(--axis);
    stroke-width: 1;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axlabel {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .series {
    stroke-width: 2;
    stroke-linejoin: round;
    stroke-linecap: round;
  }
  .mean {
    stroke-width: 1.5;
  }
  .lblbg {
    fill: var(--surface);
  }
  .lbl {
    fill: var(--ink);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .band {
    fill: var(--surface-hover);
  }
  .cross {
    stroke: var(--ink-2);
    stroke-width: 1;
  }
</style>
