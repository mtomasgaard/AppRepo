<!--
  Code proportions of a discrete curve (facies, net flag): one 100 % bar per group.

  <Proportions data={hist} />     // `data` is a discrete `histogram` result

  Linked views: click a segment to mark that code in every view (Shift adds a code, a second
  click on the only marked code clears it). While codes are marked the others recede.
-->
<script lang="ts">
  import type { HistogramDiscreteResult } from '$lib/api/types.stats';
  import { codeColor, labelInk } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { codesKey, marking } from '$lib/state/marking.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';

  interface Props {
    data: HistogramDiscreteResult;
    compact?: boolean;
  }
  let { data: hd, compact = false }: Props = $props();

  const GUTTER = $derived(compact ? 104 : 132);
  const RIGHT = 14;
  const ROW = $derived(compact ? 18 : 24);
  const GAP = $derived(compact ? 8 : 12);
  let width = $state(0);

  const rows = $derived(hd.groupBy === 'none' ? [hd.overall] : [hd.overall, ...hd.groups]);
  const usedCodes = $derived(hd.codes.filter((_, j) => rows.some((r) => r.fraction[j] > 0)));
  const height = $derived(rows.length * (ROW + GAP) + 30);

  const key = $derived(codesKey(hd.curve));
  /** codes currently marked from this plot (null = none) */
  const markedCodes = $derived.by<Set<number> | null>(() => {
    const g = marking.group(key);
    if (!g || !g.include.length) return null;
    return new Set(g.include.flatMap((c) => (c.kind === 'codes' ? c.codes : [])));
  });
  function pick(code: number, e: MouseEvent) {
    const cur = markedCodes;
    let next: number[];
    if (e.shiftKey) next = cur?.has(code) ? [...cur].filter((c) => c !== code) : [...(cur ?? []), code];
    else next = cur && cur.size === 1 && cur.has(code) ? [] : [code];
    if (next.length) marking.brush(key, { kind: 'codes', curve: hd.curve, codes: next.sort((a, b) => a - b) });
    else marking.clearGroup(key);
  }

  let hover = $state<{ x: number; y: number; row: number; j: number } | null>(null);
  const tip = $derived.by(() => {
    if (!hover) return null;
    const r = rows[hover.row];
    const j = hover.j;
    return {
      title: `${r.label}: ${hd.codes[j].name}`,
      rows: [
        { label: 'of the group', value: fmt.pct(r.fraction[j]), color: codeColor(hd.curve, hd.codes[j].code), key: 'rect' as const },
        { label: hd.weighted ? 'thickness' : 'samples', value: hd.weighted ? fmt.metres(r.weights[j]) : fmt.int(r.n[j]) },
        { label: 'samples', value: fmt.int(r.n[j]) },
        { label: '', value: markedCodes?.has(hd.codes[j].code) ? 'marked · click to clear' : 'click to mark this code' },
      ],
    };
  });
  function segX(r: { fraction: number[] }, j: number, w: number): [number, number] {
    let acc = 0;
    for (let k = 0; k < j; k++) acc += r.fraction[k];
    return [GUTTER + acc * w, r.fraction[j] * w];
  }
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    {@const w = Math.max(40, width - GUTTER - RIGHT)}
    <svg {width} {height} role="img" aria-label="Proportions of {hd.curve}; click a segment to mark that code">
      {#each [0, 0.25, 0.5, 0.75, 1] as t (t)}
        <line class="grid" x1={GUTTER + t * w} x2={GUTTER + t * w} y1="0" y2={rows.length * (ROW + GAP)} />
        <text class="tick" x={GUTTER + t * w} y={rows.length * (ROW + GAP) + 14} text-anchor="middle">{t * 100}%</text>
      {/each}
      {#each rows as r, ri (r.key)}
        {@const y = ri * (ROW + GAP) + GAP / 2}
        <text class="fname" x="0" y={y + ROW / 2 - (compact ? -4 : 4)} class:strong={r.key === 'all'}>{r.label.length > 17 ? r.label.slice(0, 16) + '…' : r.label}</text>
        {#if !compact}<text class="fn" x="0" y={y + ROW / 2 + 10}>n = {fmt.int(r.nTotal)}</text>{/if}
        {#if r.nTotal === 0}
          <text class="fn" x={GUTTER} y={y + ROW / 2} dy="0.32em">no {hd.curve} values</text>
        {/if}
        {#each hd.codes as c, j (c.code)}
          {#if r.fraction[j] > 0}
            {@const [sx, sw] = segX(r, j, w)}
            {@const fill = codeColor(hd.curve, c.code)}
            {@const label = fmt.pct(r.fraction[j]).replace('.0%', '%')}
            {@const on = !markedCodes || markedCodes.has(c.code)}
            <!-- svelte-ignore a11y_click_events_have_key_events -->
            <g
              class="seg"
              role="button"
              tabindex="-1"
              aria-label="{c.name}, {label} of {r.label}"
              onclick={(e) => pick(c.code, e)}
              onpointermove={(e) => {
                const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                hover = { x: e.clientX - b.left, y: e.clientY - b.top, row: ri, j };
              }}
            >
              <rect x={sx + 1} {y} width={Math.max(0.5, sw - 2)} height={ROW} rx={Math.min(3, sw / 2)} {fill}
                opacity={!on ? 0.28 : hover && (hover.row !== ri || hover.j !== j) ? 0.75 : 1} />
              {#if markedCodes?.has(c.code)}
                <rect class="mk" x={sx + 1} y={y + ROW + 2} width={Math.max(0.5, sw - 2)} height="2.5" rx="1" />
              {/if}
              {#if on && !compact && sw - 2 > label.length * 6.5 + 10}
                <text class="inbar" x={sx + 6} y={y + ROW / 2} dy="0.32em" fill={labelInk(fill)}>{label}</text>
              {/if}
            </g>
          {/if}
        {/each}
      {/each}
    </svg>
    <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
  {/if}
</div>
<div class="foot">
  <Legend items={usedCodes.map((c) => ({ label: c.name, color: codeColor(hd.curve, c.code) }))} />
  {#if !compact}<span class="key">Share of each group’s {hd.weighted ? 'thickness' : 'samples'} per {hd.curve} code · click a segment to mark it</span>{/if}
</div>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
    user-select: none;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .fname {
    fill: var(--ink);
    font-size: var(--fs-sm);
  }
  .fname.strong {
    font-weight: 600;
  }
  .fn {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .seg {
    cursor: pointer;
    outline: none;
  }
  .mk {
    fill: var(--mark);
  }
  .inbar {
    font-size: var(--fs-xs);
    font-weight: 600;
    pointer-events: none;
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    align-items: center;
    margin-top: 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
