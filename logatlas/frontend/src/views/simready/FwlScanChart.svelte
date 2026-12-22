<!--
  FWL scan: Sw misfit (RMSE) of each well / region against the trial free-water level.
  Trial depth on y (shared with the depth plot beside it), RMSE on x; one line per unit,
  the minimum marked with a ringed dot (hollow when it sits at the end of the range: the logs
  do not bracket the contact there). The highlighted well is drawn in ink, the others recede.
-->
<script lang="ts">
  import { scaleLinear } from 'd3-scale';
  import { line } from 'd3-shape';
  import type { SatFwlScan } from '$lib/api/types.saturation';
  import { chartTheme, withAlpha } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { su } from './units';

  interface Props {
    scan: SatFwlScan;
    domain: [number, number];
    /** the FWL currently set (default region), drawn as a reference line */
    current: number | null;
    height?: number;
    stale?: boolean;
  }
  let { scan, domain, current, height = 460, stale = false }: Props = $props();

  const M = { top: 12, right: 16, bottom: 38, left: 52 };
  let width = $state(0);
  let hover = $state<{ u: number; x: number; y: number } | null>(null);
  const t = $derived(chartTheme());
  const iw = $derived(Math.max(40, width - M.left - M.right));
  const ih = $derived(Math.max(40, height - M.top - M.bottom));
  const xMax = $derived.by(() => {
    let m = 0.01;
    for (const u of scan.units) for (const r of u.rmse) if (r != null && Number.isFinite(r)) m = Math.max(m, r);
    return m;
  });
  const x = $derived(scaleLinear().domain([0, xMax]).range([0, iw]).nice());
  const y = $derived(scaleLinear().domain(domain).range([0, ih]));
  const xTicks = $derived(x.ticks(Math.max(2, Math.min(5, Math.floor(iw / 60)))));
  const hl = $derived(ui.highlightedWell);
  const order = $derived(
    scan.units.map((u, i) => i).sort((a, b) => (scan.units[a].name === hl ? 1 : scan.units[b].name === hl ? -1 : 0)),
  );

  function path(ui_: number) {
    const u = scan.units[ui_];
    const pts: [number, number][] = [];
    scan.fwl.forEach((d, i) => {
      const r = u.rmse[i];
      if (r != null && Number.isFinite(r)) pts.push([x(r), y(d)]);
    });
    return line()(pts) ?? '';
  }
  function emph(name: string) {
    return scan.by === 'region' || name === hl || !hl;
  }

  function move(e: PointerEvent) {
    const box = (e.currentTarget as Element).getBoundingClientRect();
    const mx = e.clientX - box.left - M.left, my = e.clientY - box.top - M.top;
    // nearest unit at the hovered trial depth
    let k = 0;
    for (let i = 1; i < scan.fwl.length; i++) if (Math.abs(y(scan.fwl[i]) - my) < Math.abs(y(scan.fwl[k]) - my)) k = i;
    let best = -1, bd = Infinity;
    scan.units.forEach((u, i) => {
      const r = u.rmse[k];
      if (r == null) return;
      const dd = Math.abs(x(r) - mx);
      if (dd < bd) { bd = dd; best = i; }
    });
    hover = best >= 0 && bd < 40 ? { u: best, x: e.clientX - box.left, y: e.clientY - box.top } : null;
  }
  const tip = $derived.by(() => {
    if (!hover) return null;
    const u = scan.units[hover.u];
    return {
      title: u.name,
      rows: [
        { label: 'best FWL', value: u.bestFwl != null ? `${fmt.num(u.bestFwl)} m` : '–' },
        { label: 'RMSE there', value: su(u.bestRmse) },
        { label: 'current FWL', value: u.currentFwl != null ? `${fmt.num(u.currentFwl)} m` : '–' },
        { label: 'valid samples', value: fmt.int(u.n) },
        ...(u.atEdge ? [{ label: 'minimum at the end of the range', value: 'not bracketed' }] : []),
      ],
    };
  });
</script>

<div class="wrap" class:stale bind:clientWidth={width} style:height="{height}px">
  {#if width > 0}
    <!-- svelte-ignore a11y_click_events_have_key_events (clicking a sample only highlights its well; the table twin covers keyboard users) -->
    <svg
      {width}
      {height}
      role="presentation"
      aria-label="FWL scan: Sw misfit against trial free-water level"
      onpointermove={move}
      onpointerleave={() => (hover = null)}
      onclick={() => {
        if (hover && scan.by === 'well') {
          const n = scan.units[hover.u].name;
          ui.highlightedWell = ui.highlightedWell === n ? null : n;
        }
      }}
    >
      <g transform="translate({M.left},{M.top})">
        {#each y.ticks(8) as d (d)}
          <line class="grid" x1={0} x2={iw} y1={y(d)} y2={y(d)} />
          <text class="tick" x={-6} y={y(d)} dy="0.32em" text-anchor="end">{fmt.num(d)}</text>
        {/each}
        {#each xTicks as r (r)}
          <line class="grid" x1={x(r)} x2={x(r)} y1={0} y2={ih} />
          <text class="tick" x={x(r)} y={ih + 16} text-anchor="middle">{r}</text>
        {/each}
        <rect class="frame" x={0} y={0} width={iw} height={ih} />
        <text class="axl" x={iw / 2} y={ih + 32} text-anchor="middle">Sw RMSE (v/v)</text>
        <text class="axl" transform="translate({-M.left + 10},{ih / 2}) rotate(-90)" text-anchor="middle">Trial FWL (m TVDSS)</text>
        {#if current != null}
          <line x1={0} x2={iw} y1={y(current)} y2={y(current)} stroke={t.ink} stroke-width="1" opacity="0.5" />
        {/if}
        {#each order as i (scan.units[i].name)}
          {@const u = scan.units[i]}
          {@const on = emph(u.name)}
          <path d={path(i)} fill="none" stroke={u.name === hl ? t.highlight : on ? t.ink2 : withAlpha(t.ink3, 0.55)} stroke-width={u.name === hl ? 2.5 : on ? 1.5 : 1.25} />
        {/each}
        {#each order as i (scan.units[i].name)}
          {@const u = scan.units[i]}
          {#if u.bestFwl != null && u.bestRmse != null}
            {@const on = u.name === hl}
            <circle
              cx={x(u.bestRmse)}
              cy={y(u.bestFwl)}
              r={on ? 5 : 4}
              fill={u.atEdge ? t.surface : on ? t.highlight : t.cat[0]}
              stroke={u.atEdge ? (on ? t.highlight : t.cat[0]) : t.surface}
              stroke-width="2"
            />
          {/if}
        {/each}
      </g>
    </svg>
    <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
  {/if}
</div>

<style>
  .wrap {
    position: relative;
    transition: opacity 0.15s;
  }
  .wrap.stale {
    opacity: 0.55;
  }
  svg {
    display: block;
    overflow: visible;
    cursor: crosshair;
  }
  .grid {
    stroke: var(--grid);
  }
  .frame {
    fill: none;
    stroke: var(--axis);
  }
  .tick,
  .axl {
    font-size: var(--fs-xs);
    fill: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
</style>
