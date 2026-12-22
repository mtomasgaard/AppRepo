<!--
  Blocked log value (x) vs grid value (y) in the cells the wells penetrate, with the 1:1
  line. A model conditioned to the blocked wells plots on the line; scatter means the grid
  does not honour the wells. Points are coloured by grid zone; the highlighted well is drawn
  in ink on top and the rest recede. Nearest-point hover, click to highlight a well.
-->
<script lang="ts">
  import { scaleLinear, scaleLog } from 'd3-scale';
  import type { CurveInfo } from '$lib/api/types';
  import { chartTheme, zoneColorByCode, withAlpha } from '$lib/charts/colors';
  import { fmt, tickFormat } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { signed, fmtDelta, type XPoint } from './qc.svelte';

  interface Props {
    points: XPoint[];
    curve: CurveInfo | undefined;
    curveName: string;
    property: string;
    log: boolean;
    height?: number;
  }
  let { points, curve, curveName, property, log, height = 320 }: Props = $props();

  const M = { top: 10, right: 14, bottom: 38, left: 52 };
  let width = $state(0);
  let hover = $state<{ p: XPoint; px: number; py: number } | null>(null);
  const unit = $derived(curve?.unit ?? '');
  const t = $derived(chartTheme());

  // one shared domain on both axes so the 1:1 line is the diagonal
  const domain = $derived.by<[number, number]>(() => {
    let lo = Infinity, hi = -Infinity;
    for (const p of points) {
      const a = Math.min(p.x, p.y), b = Math.max(p.x, p.y);
      if (log && a <= 0) continue;
      if (a < lo) lo = a;
      if (b > hi) hi = b;
    }
    if (!Number.isFinite(lo)) return log ? [0.1, 1000] : [0, 1];
    if (lo === hi) return log ? [lo / 2, hi * 2] : [lo - 0.5, hi + 0.5];
    if (log) return [lo / 1.3, hi * 1.3];
    const pad = (hi - lo) * 0.04;
    return [lo - pad, hi + pad];
  });
  const side = $derived(Math.max(60, Math.min(width - M.left - M.right, height - M.top - M.bottom)));
  const x0 = $derived(M.left + Math.max(0, (width - M.left - M.right - side) / 2));
  const sx = $derived((log ? scaleLog() : scaleLinear()).domain(domain).range([x0, x0 + side]));
  const sy = $derived((log ? scaleLog() : scaleLinear()).domain(domain).range([M.top + side, M.top]));
  const ticks = $derived.by(() => {
    const tv = sx.ticks(log ? 4 : 5) as number[];
    return log ? tv.filter((v) => Math.abs(Math.log10(v) - Math.round(Math.log10(v))) < 1e-9) : tv;
  });
  const tf = $derived(log ? (v: number) => fmt.num(v) : tickFormat(domain[1]));
  const hl = $derived(ui.highlightedWell);
  const visible = $derived(log ? points.filter((p) => p.x > 0 && p.y > 0) : points);
  const hidden = $derived(points.length - visible.length);
  const back = $derived(hl ? visible.filter((p) => p.well !== hl) : visible);
  const front = $derived(hl ? visible.filter((p) => p.well === hl) : []);

  function nearest(px: number, py: number): XPoint | null {
    let best: XPoint | null = null;
    let bd = 24 * 24;
    for (const p of visible) {
      const dx = sx(p.x) - px, dy = sy(p.y) - py;
      const d = dx * dx + dy * dy;
      if (d < bd) {
        bd = d;
        best = p;
      }
    }
    return best;
  }
  function move(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - box.left, py = e.clientY - box.top;
    const p = nearest(px, py);
    hover = p ? { p, px: sx(p.x), py: sy(p.y) } : null;
  }
  function click() {
    if (!hover) return;
    ui.highlightedWell = ui.highlightedWell === hover.p.well ? null : hover.p.well;
  }
  const tipRows = $derived(
    hover
      ? [
          { label: `blocked ${curveName}`, value: fmt.unit(hover.p.x, unit) },
          { label: `grid ${property}`, value: fmt.unit(hover.p.y, unit) },
          { label: 'grid − blocked', value: signed(hover.p.y - hover.p.x, fmtDelta) },
          { label: 'zone', value: hover.p.zoneName, color: zoneColorByCode(hover.p.zone), key: 'dot' as const },
          { label: 'cell I, J, K', value: `${hover.p.i}, ${hover.p.j}, ${hover.p.k}` },
          { label: 'MD', value: fmt.depth(hover.p.md) },
        ]
      : [],
  );
</script>

<div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
  {#if width > 0}
    <!-- click highlights a well; keyboard users do the same from the blocked-wells table -->
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
    <svg {width} {height} role="img" aria-label="Blocked {curveName} against grid {property} in the penetrated cells" onpointermove={move} onclick={click}>
      {#each ticks as v (v)}
        <line class="grid" x1={sx(v)} x2={sx(v)} y1={M.top} y2={M.top + side} />
        <line class="grid" x1={x0} x2={x0 + side} y1={sy(v)} y2={sy(v)} />
        <text class="tick" x={sx(v)} y={M.top + side + 15} text-anchor="middle">{tf(v)}</text>
        <text class="tick" x={x0 - 6} y={sy(v)} dy="0.32em" text-anchor="end">{tf(v)}</text>
      {/each}
      <rect class="frame" x={x0} y={M.top} width={side} height={side} />
      <line class="one" x1={sx(domain[0])} y1={sy(domain[0])} x2={sx(domain[1])} y2={sy(domain[1])} />
      <text class="onelbl" x={sx(domain[1]) - 18} y={sy(domain[1]) + 12} text-anchor="end">1:1</text>
      <text class="axlabel" x={x0 + side / 2} y={M.top + side + 32} text-anchor="middle">Blocked {curveName}{unit ? ` (${unit})` : ''}</text>
      <text class="axlabel" transform="translate(12,{M.top + side / 2}) rotate(-90)" text-anchor="middle">Grid {property}{unit ? ` (${unit})` : ''}</text>
      <g>
        {#each back as p, n (n)}
          <circle cx={sx(p.x)} cy={sy(p.y)} r="4" fill={hl ? withAlpha(zoneColorByCode(p.zone), 0.35) : zoneColorByCode(p.zone)} stroke={t.surface} stroke-width="1" />
        {/each}
        {#each front as p, n (n)}
          <circle cx={sx(p.x)} cy={sy(p.y)} r="4.5" fill={t.highlight} stroke={t.surface} stroke-width="2" />
        {/each}
      </g>
      {#if hover}
        <circle class="ring" cx={hover.px} cy={hover.py} r="7" />
      {/if}
    </svg>
  {/if}
  {#if hidden > 0}<p class="note">{fmt.plural(hidden, 'cell')} with values ≤ 0 not shown on the log axes</p>{/if}
  <Tooltip
    open={!!hover}
    x={hover?.px}
    y={hover?.py}
    title={hover?.p.well}
    subtitle={hover && hover.p.well !== hl ? 'click to highlight the well' : undefined}
    rows={tipRows}
  />
</div>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    cursor: crosshair;
  }
  .grid {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .frame {
    fill: none;
    stroke: var(--axis);
    stroke-width: 1;
  }
  .one {
    stroke: var(--ink-2);
    stroke-width: 1.5;
  }
  .onelbl,
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axlabel {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .ring {
    fill: none;
    stroke: var(--ink);
    stroke-width: 1.5;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    text-align: center;
  }
</style>
