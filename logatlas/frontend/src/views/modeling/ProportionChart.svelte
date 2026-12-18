<!--
  Vertical proportion curves of a facies model: one stacked row per layer (K down), facies in
  truncation order, cumulative fraction left to right. Small multiples: the target curves and,
  after a run, what the model achieved. Hover a row for every facies' fraction in that layer.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { GridCode } from '$lib/api/types.grid';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';

  interface Panel {
    title: string;
    /** shape [nk, nCodes], row-major */
    values: ArrayLike<number>;
  }
  interface Props {
    panels: Panel[];
    codes: GridCode[];
    colors: string[];
    /** grid layer of each row */
    k: ArrayLike<number>;
    /** blocked cells per layer (shown in the tooltip) */
    nBlocked?: ArrayLike<number> | null;
    height?: number;
    current?: number | null;
  }
  let { panels, codes, colors, k, nBlocked = null, height = 200, current = null }: Props = $props();

  const M = { top: 18, right: 8, bottom: 22, left: 34 };
  let width = $state(0);
  let hover = $state<{ x: number; y: number; row: number; p: number } | null>(null);
  const nk = $derived(k.length);
  const nc = $derived(codes.length);
  const gap = 14;
  const pw = $derived(panels.length ? (width - M.left - M.right - gap * (panels.length - 1)) / panels.length : 0);
  const y = $derived(scaleLinear().domain([0, Math.max(1, nk)]).range([M.top, height - M.bottom]));
  const rowH = $derived((height - M.top - M.bottom) / Math.max(1, nk));
  const kTicks = $derived.by(() => {
    const step = Math.max(1, Math.ceil(nk / Math.max(2, Math.floor((height - M.top - M.bottom) / 22))));
    const out: number[] = [];
    for (let r = 0; r < nk; r += step) out.push(r);
    return out;
  });

  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    const row = Math.floor(y.invert(py));
    const p = Math.floor((px - M.left) / (pw + gap));
    hover = row >= 0 && row < nk && p >= 0 && p < panels.length ? { x: px, y: py, row, p } : null;
  }
  const tip = $derived.by<TipRow[]>(() => {
    if (!hover) return [];
    const v = panels[hover.p].values;
    return codes.map((c, i) => ({ label: c.name, value: fmt.pct(v[hover!.row * nc + i]), color: colors[i], key: 'rect' as const }));
  });
</script>

<div class="pp" bind:clientWidth={width}>
  {#if width > 0 && nk > 0}
    <svg {width} {height} role="img" aria-label="Vertical proportion curves" onpointermove={move} onpointerleave={() => (hover = null)}>
      {#each kTicks as r (r)}
        <text class="tick" x={M.left - 5} y={y(r + 0.5)} dy="0.32em" text-anchor="end">{k[r]}</text>
      {/each}
      <text class="axlabel" transform="translate(9,{(M.top + height - M.bottom) / 2}) rotate(-90)" text-anchor="middle">Layer K</text>
      {#each panels as panel, pi (panel.title)}
        {@const x0 = M.left + pi * (pw + gap)}
        {@const x = scaleLinear().domain([0, 1]).range([x0, x0 + pw])}
        <text class="ptitle" x={x0} y={11}>{panel.title}</text>
        {#each Array.from({ length: nk }) as _, r (r)}
          {@const row = Array.from({ length: nc }, (_, i) => panel.values[r * nc + i])}
          {#each row as f, i (i)}
            {@const cum = row.slice(0, i).reduce((a, b) => a + (Number.isFinite(b) ? b : 0), 0)}
            {#if f > 0}
              <rect x={x(cum)} y={y(r)} width={Math.max(0, x(cum + f) - x(cum))} height={rowH + 0.4} fill={colors[i]} />
            {/if}
          {/each}
        {/each}
        {#each [0, 0.5, 1] as v (v)}
          <text class="tick" x={x(v)} y={height - M.bottom + 13} text-anchor={v === 0 ? 'start' : v === 1 ? 'end' : 'middle'}>{fmt.pct(v).replace('.0%', '%')}</text>
        {/each}
        {#if current !== null}
          {@const ri = Array.from(k).indexOf(current)}
          {#if ri >= 0}<rect class="cur" x={x0 - 3} y={y(ri)} width={pw + 6} height={rowH} />{/if}
        {/if}
      {/each}
      {#if hover}
        <rect class="hov" x={M.left + hover.p * (pw + gap)} y={y(hover.row)} width={pw} height={rowH} />
      {/if}
    </svg>
    <Tooltip
      open={!!hover}
      x={hover?.x}
      y={hover?.y}
      title="{hover ? panels[hover.p].title : ''} · K {hover ? k[hover.row] : ''}"
      subtitle={hover && nBlocked ? `${fmt.int(nBlocked[hover.row])} blocked cells in the layer` : undefined}
      rows={tip}
    />
  {/if}
</div>

<style>
  .pp {
    position: relative;
    min-width: 0;
  }
  svg {
    display: block;
  }
  .tick {
    fill: var(--ink-2);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
  }
  .axlabel {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .ptitle {
    fill: var(--ink);
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .cur {
    fill: none;
    stroke: var(--ink);
    stroke-width: 1;
  }
  .hov {
    fill: none;
    stroke: var(--ink);
    stroke-width: 1.5;
  }
</style>
