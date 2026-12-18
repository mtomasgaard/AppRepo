<!--
  Facies fractions: per facies, one thin bar per population (wells, target, model) in the
  populations' colours of the distribution QC, value at the bar's tip. Facies are told apart by
  their swatch and name.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { GridCode } from '$lib/api/types.grid';
  import { fmt } from '$lib/charts/fmt';

  interface Props {
    codes: GridCode[];
    colors: string[];
    series: { label: string; color: string; values: ArrayLike<number> | null }[];
  }
  let { codes, colors, series }: Props = $props();

  const shown = $derived(series.filter((s) => s.values));
  const BAR = 7;
  const GAP = 2;
  const rowH = $derived(shown.length * (BAR + GAP) + 10);
  const L = 104;
  let width = $state(0);
  const max = $derived(Math.max(0.05, ...shown.flatMap((s) => Array.from(s.values!))));
  const x = $derived(scaleLinear().domain([0, max]).range([L, Math.max(L + 20, width - 48)]));
  const sColor = $derived(shown.map((s) => s.color));
</script>

<div class="fb" bind:clientWidth={width}>
  <div class="legend">
    {#each shown as s, i (s.label)}<span class="li"><span class="key" style:background={sColor[i]}></span>{s.label}</span>{/each}
  </div>
  {#if width > 0}
    <svg {width} height={codes.length * rowH + 4} role="img" aria-label="Facies fractions">
      {#each codes as c, ci (c.code)}
        {@const y0 = ci * rowH + 4}
        <rect x="0" y={y0 + (rowH - 10) / 2 - 5} width="10" height="10" rx="2" fill={colors[ci]} />
        <text class="name" x="16" y={y0 + (rowH - 10) / 2} dy="0.32em">{c.name}</text>
        {#each shown as s, si (s.label)}
          {@const v = s.values![ci]}
          {@const by = y0 + si * (BAR + GAP)}
          {#if Number.isFinite(v)}
            <path
              d="M{x(0)},{by}H{Math.max(x(0), x(v) - 3)}a3,3 0 0 1 3,3v{BAR - 6}a3,3 0 0 1 -3,3H{x(0)}Z"
              fill={sColor[si]}
            ><title>{s.label}: {fmt.pct(v)}</title></path>
            <text class="val" x={x(v) + 4} y={by + BAR / 2} dy="0.32em">{fmt.pct(v)}</text>
          {/if}
        {/each}
      {/each}
      <line class="axis" x1={x(0)} x2={x(0)} y1="0" y2={codes.length * rowH + 4} />
    </svg>
  {/if}
</div>

<style>
  .fb {
    min-width: 0;
  }
  svg {
    display: block;
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs-xs);
  }
  .val {
    fill: var(--ink-2);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
  }
  .axis {
    stroke: var(--axis);
  }
  .legend {
    display: flex;
    gap: 10px;
    font-size: var(--fs-xs);
    margin-bottom: 4px;
  }
  .li {
    display: inline-flex;
    gap: 4px;
    align-items: center;
  }
  .key {
    width: 10px;
    height: 10px;
    border-radius: 2px;
  }
</style>
