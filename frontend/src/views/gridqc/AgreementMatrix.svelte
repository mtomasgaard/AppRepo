<!--
  Discrete pair at the wells: blocked code (rows) against the grid code in the same cell
  (columns). Cells are shaded by the row share (sequential); the diagonal is agreement.
-->
<script lang="ts">
  import type { GridCompareDiscrete } from '$lib/api/types.grid';
  import { codeColor, labelInk, sequential } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';

  interface Props {
    data: GridCompareDiscrete;
  }
  let { data }: Props = $props();

  const NAME_W = 118;
  const HEAD_H = 96;
  let width = $state(0);
  let hover = $state<{ r: number; c: number; px: number; py: number } | null>(null);

  // only codes that occur in the pairs
  const used = $derived.by(() => {
    const m = data.pairs.matrix;
    return data.codes
      .map((_, i) => i)
      .filter((i) => (m[i]?.some((v) => v > 0) ?? false) || m.some((row) => (row[i] ?? 0) > 0));
  });
  const cell = $derived(Math.max(22, Math.min(40, Math.floor((width - NAME_W - 72) / Math.max(1, used.length)))));
  const height = $derived(HEAD_H + used.length * cell + 4);
  const rowTot = $derived(data.pairs.matrix.map((row) => row.reduce((a, v) => a + v, 0)));
  const seq = $derived(sequential());
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0 && used.length}
    <svg {width} {height} role="img" aria-label="Blocked {data.curve} code against grid {data.property} code at the wells">
      <text class="axlabel" x={NAME_W + (used.length * cell) / 2} y="12" text-anchor="middle">Grid {data.property}</text>
      {#each used as gi, c (gi)}
        <g transform="translate({NAME_W + c * cell + cell / 2},{HEAD_H - 6}) rotate(-50)">
          <rect x="0" y="-5" width="8" height="8" rx="2" fill={codeColor(data.curve, data.codes[gi].code)} />
          <text class="name" x="12" y="0" dy="0.1em">{data.codes[gi].name}</text>
        </g>
      {/each}
      {#each used as bi, r (bi)}
        {@const y0 = HEAD_H + r * cell}
        <rect x="2" y={y0 + cell / 2 - 4} width="8" height="8" rx="2" fill={codeColor(data.curve, data.codes[bi].code)} />
        <text class="name" x="14" y={y0 + cell / 2} dy="0.35em">{data.codes[bi].name}</text>
        {#each used as gi, c (gi)}
          {@const v = data.pairs.matrix[bi]?.[gi] ?? 0}
          {@const f = rowTot[bi] ? v / rowTot[bi] : 0}
          {@const fill = v ? seq(0.08 + 0.92 * f) : 'var(--surface-2)'}
          <rect
            role="presentation"
            class="cell"
            class:diag={bi === gi}
            x={NAME_W + c * cell + 1}
            y={y0 + 1}
            width={cell - 2}
            height={cell - 2}
            rx="3"
            {fill}
            onpointermove={(e) => {
              const box = (e.currentTarget as SVGRectElement).ownerSVGElement!.getBoundingClientRect();
              hover = { r: bi, c: gi, px: e.clientX - box.left, py: e.clientY - box.top };
            }}
          />
          {#if v && cell >= 28}
            <text class="val" x={NAME_W + c * cell + cell / 2} y={y0 + cell / 2} dy="0.35em" text-anchor="middle" fill={labelInk(fill)}>{v}</text>
          {/if}
        {/each}
      {/each}
    </svg>
    <div class="foot">
      <span class="muted">Rows: blocked {data.curve} · shade = share of the row</span>
      <Colorbar domain={[0, 1]} interpolator={(t) => seq(0.08 + 0.92 * t)} length={120} ticks={2} format={(v) => fmt.pct(v).replace('.0%', '%')} />
    </div>
  {/if}
  <Tooltip
    open={!!hover}
    x={hover?.px}
    y={hover?.py}
    title={hover ? `${data.codes[hover.r].name} → ${data.codes[hover.c].name}` : ''}
    rows={hover
      ? [
          { label: 'cells', value: fmt.int(data.pairs.matrix[hover.r]?.[hover.c] ?? 0) },
          { label: `of blocked ${data.codes[hover.r].name}`, value: fmt.pct(rowTot[hover.r] ? (data.pairs.matrix[hover.r]?.[hover.c] ?? 0) / rowTot[hover.r] : NaN) },
        ]
      : []}
  />
</div>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
  }
  .cell.diag {
    stroke: var(--ink);
    stroke-width: 1.5;
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .axlabel {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .val {
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
    pointer-events: none;
  }
  .foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    font-size: var(--fs-xs);
    margin-top: 6px;
    flex-wrap: wrap;
  }
</style>
