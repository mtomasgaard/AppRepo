<!--
  Discrete pair (facies): proportion of each code in the three populations as grouped
  horizontal bars (population = categorical slots 1-3, the code's own colour as a chip by its
  name). Each code row is one hover target listing the three proportions and their differences.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { GridCompareDiscrete } from '$lib/api/types.grid';
  import { codeColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import { POPS, POP_SHORT, popColor, finite, signed, type Pop } from './qc.svelte';

  interface Props {
    data: GridCompareDiscrete;
    show: Record<Pop, boolean>;
  }
  let { data, show }: Props = $props();

  const BAR = 8;
  const GAP = 2;
  const PAD = 12;
  const NAME_W = 150;
  const M = { top: 4, right: 20, bottom: 30 };

  let width = $state(0);
  let hover = $state<{ c: number; px: number; py: number } | null>(null);
  const pops = $derived(POPS.filter((p) => show[p] && data.populations[p].n > 0));
  const rowH = $derived(pops.length * (BAR + GAP) - GAP + PAD * 2);
  const height = $derived(M.top + data.codes.length * rowH + M.bottom);
  const maxF = $derived(Math.max(0.05, ...pops.flatMap((p) => data.populations[p].fraction.map((f) => f ?? 0))));
  const x = $derived(scaleLinear().domain([0, maxF]).nice().range([NAME_W, Math.max(NAME_W + 20, width - M.right)]));
  const ticks = $derived(x.ticks(Math.max(2, Math.floor((width - NAME_W) / 80))));

  function barPath(x0: number, y0: number, w: number, h: number, r = 3) {
    if (w <= 0.5) return '';
    const rr = Math.min(r, w, h / 2);
    return `M${x0},${y0}H${x0 + w - rr}Q${x0 + w},${y0} ${x0 + w},${y0 + rr}V${y0 + h - rr}Q${x0 + w},${y0 + h} ${x0 + w - rr},${y0 + h}H${x0}Z`;
  }
  function f(p: Pop, c: number) {
    return data.populations[p].fraction[c];
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const c = hover.c;
    const rows: TipRow[] = pops.map((p) => ({ label: POP_SHORT[p], value: fmt.pct(f(p, c)), color: popColor(p), key: 'rect' }));
    const pp = (a: number | null, b: number | null) =>
      finite(a) && finite(b) ? signed((a - b) * 100, (v) => v.toFixed(1)) + ' pp' : '–';
    rows.push({ label: 'blocked − logs', value: pp(f('blocked', c), f('logs', c)) });
    rows.push({ label: 'grid − blocked', value: pp(f('grid', c), f('blocked', c)) });
    return { title: data.codes[c].name, rows };
  });
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    <svg {width} {height} role="list" aria-label="Proportion of each {data.curve} code in logs, blocked wells and grid">
      {#each ticks as v (v)}
        <line class="grid" x1={x(v)} x2={x(v)} y1={M.top} y2={height - M.bottom} />
        <text class="tick" x={x(v)} y={height - M.bottom + 15} text-anchor="middle">{fmt.pct(v).replace('.0%', '%')}</text>
      {/each}
      <text class="axlabel" x={(NAME_W + width - M.right) / 2} y={height - 2} text-anchor="middle">Proportion of population</text>
      {#each data.codes as code, c (code.code)}
        {@const y0 = M.top + c * rowH}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <g
          role="listitem"
          tabindex="0"
          aria-label="{code.name}: {pops.map((p) => `${POP_SHORT[p]} ${fmt.pct(f(p, c))}`).join(', ')}"
          onpointermove={(e) => {
            const box = (e.currentTarget as SVGGElement).ownerSVGElement!.getBoundingClientRect();
            hover = { c, px: e.clientX - box.left, py: e.clientY - box.top };
          }}
          onfocus={() => (hover = { c, px: x(maxF) - 40, py: y0 + rowH / 2 })}
          onblur={() => (hover = null)}
        >
          <rect class="hit" class:on={hover?.c === c} x="0" y={y0} {width} height={rowH} rx="4" />
          <rect x="4" y={y0 + rowH / 2 - 5} width="10" height="10" rx="2" fill={codeColor(data.curve, code.code)} />
          <text class="name" x="20" y={y0 + rowH / 2} dy="0.35em">{code.name}</text>
          {#each pops as p, k (p)}
            <path d={barPath(NAME_W, y0 + PAD + k * (BAR + GAP), x(f(p, c) ?? 0) - NAME_W, BAR)} fill={popColor(p)} />
          {/each}
        </g>
      {/each}
      <line class="axis" x1={NAME_W} x2={NAME_W} y1={M.top} y2={height - M.bottom} />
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
  }
  g {
    outline: none;
  }
  .hit {
    fill: transparent;
  }
  .hit.on,
  g:focus-visible .hit {
    fill: var(--surface-hover);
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
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs);
  }
</style>
