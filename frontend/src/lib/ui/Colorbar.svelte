<!--
  Scale legend for a continuous colour scale.
  <Colorbar label="PHIT" unit="v/v" domain={[0, 0.35]} interpolator={sequential()} />
  <Colorbar label="Residual" domain={[-0.05, 0.05]} interpolator={diverging()} />
  `scale: 'log'` for log-scaled quantities (permeability). Horizontal by default;
  `orientation="vertical"` for a tall legend beside a map.
-->
<script lang="ts">
  import { scaleLinear, scaleLog } from 'd3-scale';
  import { ramp, type Interpolator } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';

  interface Props {
    domain: [number, number];
    interpolator: Interpolator;
    label?: string;
    unit?: string;
    scale?: 'linear' | 'log';
    orientation?: 'horizontal' | 'vertical';
    /** length of the bar in px */
    length?: number;
    ticks?: number;
    format?: (v: number) => string;
  }
  let {
    domain,
    interpolator,
    label,
    unit,
    scale = 'linear',
    orientation = 'horizontal',
    length = 180,
    ticks = 4,
    format = fmt.num,
  }: Props = $props();

  const vertical = $derived(orientation === 'vertical');
  const gradient = $derived(
    `linear-gradient(${vertical ? 'to top' : 'to right'}, ${ramp(interpolator, 24).join(', ')})`,
  );
  const tickList = $derived.by(() => {
    const [a, b] = domain;
    if (!Number.isFinite(a) || !Number.isFinite(b) || a === b) return [];
    const s =
      scale === 'log' && a > 0 && b > 0
        ? scaleLog().domain([a, b]).range([0, length])
        : scaleLinear().domain([a, b]).range([0, length]);
    const tv = scale === 'log' ? s.ticks(ticks).filter((_, i, arr) => arr.length <= 6 || i % 2 === 0) : s.ticks(ticks);
    return tv.map((v) => ({ v, p: s(v) }));
  });
</script>

<div class="cb" class:vertical role="img" aria-label="{label ?? 'Colour scale'}: {format(domain[0])} to {format(domain[1])}{unit ? ' ' + unit : ''}">
  {#if label || unit}
    <div class="lbl">{label ?? ''}{#if unit}<span class="unit"> {unit}</span>{/if}</div>
  {/if}
  <div class="barwrap" style:width={vertical ? undefined : `${length}px`} style:height={vertical ? `${length}px` : undefined}>
    <div class="bar" style:background={gradient}></div>
    <div class="ticks">
      {#each tickList as t (t.v)}
        <span class="tick num" style={vertical ? `bottom:${t.p}px` : `left:${t.p}px`}>{format(t.v)}</span>
      {/each}
    </div>
  </div>
</div>

<style>
  .cb {
    display: inline-flex;
    flex-direction: column;
    gap: 4px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .lbl {
    color: var(--ink);
    font-size: var(--fs-sm);
  }
  .unit {
    color: var(--ink-2);
    margin-left: 0.35em; /* the template's leading space inside the span is collapsed */
  }
  .barwrap {
    position: relative;
    padding-bottom: 16px;
    margin: 0 14px; /* end tick labels are centred on the bar ends */
  }
  .bar {
    height: 10px;
    border-radius: 2px;
    box-shadow: inset 0 0 0 1px var(--border);
  }
  .ticks {
    position: absolute;
    left: 0;
    right: 0;
    top: 12px;
    height: 14px;
  }
  .tick {
    position: absolute;
    transform: translateX(-50%);
    white-space: nowrap;
  }
  .tick::before {
    content: '';
    position: absolute;
    left: 50%;
    top: -3px;
    width: 1px;
    height: 3px;
    background: var(--axis);
  }
  .vertical .barwrap {
    padding: 0 0 0 0;
    width: 60px;
  }
  .vertical .bar {
    width: 10px;
    height: 100%;
  }
  .vertical .ticks {
    left: 14px;
    top: 0;
    bottom: 0;
    height: auto;
  }
  .vertical .tick {
    transform: translateY(50%);
  }
  .vertical .tick::before {
    left: -4px;
    top: 50%;
    width: 3px;
    height: 1px;
  }
</style>
