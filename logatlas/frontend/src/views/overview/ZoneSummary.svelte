<!--
  EXAMPLE CHART (custom SVG pattern): zones in stratigraphic order, each with its
  colour chip and a thin bar of how many wells penetrate it.

  Pattern to copy for hand-drawn charts:
    - measure the container (bind:clientWidth), compute scales with d3-scale
    - marks follow the house specs (bars <= 24px, 4px rounded data-end, square at baseline)
    - colours only from $lib/charts/colors; text in ink tokens, never series colours
    - the whole row is the hover target (generous hit area) -> <Tooltip>; focusable rows
      give the same readout on keyboard focus
    - the data is reachable as a table (Card `table` snippet)
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import type { ZoneInfo } from '$lib/api/types';
  import { zoneColor, colouredZones } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';

  interface Props {
    zones: ZoneInfo[];
    totalWells: number;
    focus: string[];
  }
  let { zones, totalWells, focus }: Props = $props();

  const ROW = 30;
  const BAR = 10;
  const NAME_W = 150;
  const VALUE_W = 64;

  let width = $state(0);
  let hover = $state<{ z: ZoneInfo; x: number; y: number } | null>(null);

  const x = $derived(
    scaleLinear()
      .domain([0, Math.max(1, totalWells, ...zones.map((z) => z.nWells))])
      .range([0, Math.max(10, width - NAME_W - VALUE_W)]),
  );
  const coloured = $derived(new Set(colouredZones()));
  const height = $derived(zones.length * ROW + 8);

  /** horizontal bar path: square at the baseline, 4px rounded data-end */
  function barPath(x0: number, y0: number, w: number, h: number, r = 4) {
    const rr = Math.min(r, w / 2, h / 2);
    if (w <= 0) return '';
    return `M${x0},${y0}H${x0 + w - rr}Q${x0 + w},${y0} ${x0 + w},${y0 + rr}V${y0 + h - rr}Q${x0 + w},${y0 + h} ${x0 + w - rr},${y0 + h}H${x0}Z`;
  }
  function tipRows(z: ZoneInfo) {
    return [
      { label: 'wells penetrate it', value: fmt.int(z.nWells), color: zoneColor(z.name), key: 'rect' as const },
      { label: 'of all wells', value: fmt.pct(totalWells ? z.nWells / totalWells : NaN) },
    ];
  }
  function point(e: PointerEvent, z: ZoneInfo) {
    const box = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
    hover = { z, x: e.clientX - box.left, y: e.clientY - box.top };
  }
  function focusRow(z: ZoneInfo, i: number) {
    hover = { z, x: NAME_W + x(z.nWells), y: i * ROW + ROW / 2 };
  }
</script>

<Card
  title="Zones"
  subtitle="Stratigraphic order · wells penetrating each zone, of {fmt.int(totalWells)}{coloured.size < zones.length
    ? (focus.length ? ' · focus zones in colour' : ' · first 8 selected zones in colour')
    : ''}"
>
  {#snippet table()}
    <DataTable
      rows={zones.map((z, i) => ({ order: i + 1, name: z.name, nWells: z.nWells, focus: focus.includes(z.name) ? 'yes' : '' }))}
      columns={[
        { key: 'order', label: '#' },
        { key: 'name', label: 'Zone', swatch: (r) => zoneColor(r.name) },
        { key: 'nWells', label: 'Wells', format: (v) => fmt.int(v as number) },
        { key: 'focus', label: 'Focus zone' },
      ]}
      rowKey="name"
    />
  {/snippet}

  <div class="wrap" bind:clientWidth={width} role="presentation" onpointerleave={() => (hover = null)}>
    {#if width > 0}
      <svg {width} {height} role="list" aria-label="Wells per zone">
        {#each zones as z, i (z.name)}
          {@const y = i * ROW}
          {@const on = hover?.z.name === z.name}
          <!-- focusable so keyboard users get the same readout as hover -->
          <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
          <g
            role="listitem"
            tabindex="0"
            aria-label="{z.name}: {z.nWells} wells"
            onpointermove={(e) => point(e, z)}
            onfocus={() => focusRow(z, i)}
            onblur={() => (hover = null)}
          >
            <rect class="hit" class:on x="0" {y} {width} height={ROW} rx="4" />
            <rect x="8" y={y + ROW / 2 - 5} width="10" height="10" rx="2" fill={zoneColor(z.name)} />
            <text class="name" class:dim={!coloured.has(z.name)} x="26" y={y + ROW / 2} dy="0.35em">{z.name}</text>
            <line class="track" x1={NAME_W} x2={NAME_W + x.range()[1]} y1={y + ROW / 2} y2={y + ROW / 2} />
            <path d={barPath(NAME_W, y + ROW / 2 - BAR / 2, x(z.nWells), BAR)} fill={zoneColor(z.name)} />
            <text class="val num" x={NAME_W + x(z.nWells) + 8} y={y + ROW / 2} dy="0.35em">{fmt.int(z.nWells)}</text>
          </g>
        {/each}
      </svg>
    {/if}
    <Tooltip open={!!hover} x={hover?.x} y={hover?.y} title={hover?.z.name} rows={hover ? tipRows(hover.z) : []} />
  </div>
</Card>

<style>
  .wrap {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
  }
  g {
    outline: none;
    cursor: default;
  }
  .hit {
    fill: transparent;
  }
  .hit.on,
  g:focus-visible .hit {
    fill: var(--surface-hover);
  }
  g:focus-visible .hit {
    stroke: var(--accent);
    stroke-width: 1.5;
  }
  .name {
    fill: var(--ink);
    font-size: var(--fs);
  }
  .name.dim {
    fill: var(--ink-2);
  }
  .track {
    stroke: var(--grid);
    stroke-width: 1;
  }
  .val {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
    font-variant-numeric: tabular-nums;
  }
</style>
