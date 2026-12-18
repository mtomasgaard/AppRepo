<!--
  Horizontal anisotropy: the variogram map (2-D lag space, point-symmetric heat cells, sequential
  scale) with the jointly fitted geometric-anisotropy ellipse and compass labels, a directional
  ranges rose (range per azimuth, both ends of each undirected direction), and a plain statement
  of major direction / major and minor range / ratio - or why the data cannot support it.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { scaleLinear } from 'd3-scale';
  import { createQuery } from '$lib/api/query.svelte';
  import { shapeOf } from '$lib/api/client';
  import type { AnisotropyResult, VariogramMapResult } from '$lib/api/types.spatial';
  import { filter } from '$lib/state/filter.svelte';
  import { chartTheme, sequential } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Tooltip, { type TipRow } from '$lib/ui/Tooltip.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import Warnings from './Warnings.svelte';
  import { sv } from './state.svelte';
  import { axisName } from './model';
  import { sig } from './numfmt';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  const common = $derived({
    curve,
    zone,
    filter: filter.value,
    transform: sv.transform,
    standardize: sv.standardize,
    nLayers: sv.nLayers,
  });
  const aq = createQuery<AnisotropyResult>(() => ({ method: 'anisotropy', params: common }));
  const mq = createQuery<VariogramMapResult>(() => ({ method: 'variogram_map', params: common }));
  const an = $derived(aq.data);
  const vm = $derived(mq.data);
  $effect(() => {
    const a = an ?? null;
    untrack(() => (sv.anisotropy = a));
  });

  const t = $derived(chartTheme());
  const seq = $derived(sequential());
  const ell = $derived(an?.ellipse ?? null);

  // ------------------------------------------------------------------ variogram map
  const MAP = 300;
  const MM = { top: 22, right: 22, bottom: 22, left: 22 };
  interface Cell {
    i: number;
    j: number;
    dx: number;
    dy: number;
    g: number;
    n: number;
  }
  const map = $derived.by(() => {
    if (!vm) return null;
    const [ny, nx] = shapeOf(vm.gamma);
    const g = vm.grid;
    const cells: Cell[] = [];
    let gmax = 0;
    for (let j = 0; j < ny; j++)
      for (let i = 0; i < nx; i++) {
        const v = vm.gamma[j * nx + i];
        const n = vm.nPairs[j * nx + i];
        if (!Number.isFinite(v)) continue;
        cells.push({ i, j, dx: g.x0 + i * g.dx, dy: g.y0 + j * g.dy, g: v, n });
        gmax = Math.max(gmax, v);
      }
    const half = vm.nLags * vm.lag + vm.lag / 2;
    return { cells, nx, ny, half, gmax, grid: g };
  });
  // colour domain: 0 .. 1.5 x sill (high outliers saturate instead of washing out the rest)
  const cMax = $derived(map ? Math.min(map.gmax, (vm?.theoreticalSill ?? map.gmax) * 1.5) || 1 : 1);
  const mx = $derived(map ? scaleLinear().domain([-map.half, map.half]).range([0, MAP]) : null);
  const my = $derived(map ? scaleLinear().domain([-map.half, map.half]).range([MAP, 0]) : null);
  let mHover = $state<{ c: Cell; x: number; y: number } | null>(null);
  function cellTip(c: Cell): TipRow[] {
    const dist = Math.hypot(c.dx, c.dy);
    const az = ((Math.atan2(c.dx, c.dy) * 180) / Math.PI + 360) % 180;
    return [
      { label: 'gamma', value: sig(c.g), color: seq(c.g / cMax), key: 'rect' },
      { label: 'pairs', value: fmt.int(c.n) },
      { label: 'separation', value: `${fmt.int(dist)} m` },
      { label: 'direction', value: dist > 0 ? `${fmt.deg(az)} (${axisName(az)})` : '–' },
    ];
  }
  // ellipse in screen space: SVG rotate is clockwise from +x; azimuth θ (clockwise from north)
  // points along screen angle θ - 90°.
  const ellipsePx = $derived(
    ell && mx ? { rx: mx(ell.majorRange) - mx(0), ry: mx(ell.minorRange) - mx(0), rot: ell.majorAzimuth - 90 } : null,
  );

  // ------------------------------------------------------------------ rose
  const ROSE = 260;
  const RR = ROSE / 2 - 26;
  const dirs = $derived(an?.directions ?? []);
  const rMax = $derived(
    Math.max(1, ...dirs.map((d) => d.range ?? 0), ell?.majorRange ?? 0) * 1.05,
  );
  const rr = $derived(scaleLinear().domain([0, rMax]).range([0, RR]).nice());
  function polar(azDeg: number, r: number): [number, number] {
    const a = (azDeg * Math.PI) / 180;
    return [ROSE / 2 + rr(r) * Math.sin(a), ROSE / 2 - rr(r) * Math.cos(a)];
  }
  const ellipseRose = $derived.by(() => {
    if (!ell) return '';
    const pts: string[] = [];
    for (let k = 0; k <= 180; k++) {
      const az = k * 2;
      const d = ((az - ell.majorAzimuth) * Math.PI) / 180;
      const r = ell.majorRange / Math.sqrt(Math.cos(d) ** 2 + Math.sin(d) ** 2 / ell.ratio ** 2);
      const [x, y] = polar(az, r);
      pts.push(`${k ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`);
    }
    return pts.join('') + 'Z';
  });
  let rHover = $state<{ d: (typeof dirs)[number]; x: number; y: number } | null>(null);

  const tableRows = $derived(
    dirs.map((d) => ({
      azimuth: d.azimuth,
      axis: axisName(d.azimuth),
      range: d.range,
      atBound: d.rangeAtBound ? 'yes' : '',
      nPairs: d.nPairs,
      lags30: d.nLagsWith30Pairs,
    })),
  );
  const subtitle = $derived(
    an
      ? `${fmt.int(an.n)} pseudo-blocks · ${fmt.plural(an.nWells, 'well')} · ${an.modelType} model, common nugget/sill · tolerance ±${an.azimuthTolerance}°`
      : 'Directional horizontal variograms',
  );
</script>

<Card title="Horizontal anisotropy" {subtitle} stale={aq.stale || mq.stale}>
  {#snippet actions()}
    <Toggle
      label="Use in exported model"
      checked={sv.useAnisotropy}
      disabled={!ell}
      onchange={(c) => (sv.useAnisotropy = c)}
    />
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="azimuth"
      dense
      exportName="anisotropy-{curve}"
      columns={[
        { key: 'azimuth', label: 'Azimuth', unit: '°' },
        { key: 'axis', label: 'Direction' },
        { key: 'range', label: 'Range', unit: 'm', format: (v) => fmt.int(v as number) },
        { key: 'atBound', label: 'At fit limit' },
        { key: 'nPairs', label: 'Pairs', format: (v) => fmt.int(v as number) },
        { key: 'lags30', label: 'Lags with ≥ 30 pairs' },
      ]}
    />
  {/snippet}

  {#if (aq.error && !an) || (mq.error && !vm)}
    <ErrorNotice error={aq.error ?? mq.error} onretry={() => (aq.refetch(), mq.refetch())} />
  {:else if an || vm}
    <div class="layout">
      <!-- variogram map -->
      <figure class="fig">
        <figcaption>Variogram map <span class="muted">· lag cell {vm ? fmt.int(vm.lag) : '–'} m</span></figcaption>
        {#if map && mx && my}
          <div class="rel" role="presentation" onpointerleave={() => (mHover = null)}>
            <svg width={MAP + MM.left + MM.right} height={MAP + MM.top + MM.bottom} role="img" aria-label="Variogram map">
              <defs>
                <clipPath id="vmap-clip"><rect x="0" y="0" width={MAP} height={MAP} /></clipPath>
              </defs>
              <g transform="translate({MM.left},{MM.top})">
                <rect x="0" y="0" width={MAP} height={MAP} fill={t.surface2} rx="2" />
                {#each map.cells as c (c.j * map.nx + c.i)}
                  {@const w = mx(c.dx + map.grid.dx / 2) - mx(c.dx - map.grid.dx / 2)}
                  <rect
                    role="presentation"
                    x={mx(c.dx - map.grid.dx / 2) + 0.5}
                    y={my(c.dy + map.grid.dy / 2) + 0.5}
                    width={Math.max(0, w - 1)}
                    height={Math.max(0, w - 1)}
                    fill={seq(c.g / cMax)}
                    opacity={c.n < 10 ? 0.45 : 1}
                    onpointermove={(e) => {
                      const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                      mHover = { c, x: e.clientX - b.left, y: e.clientY - b.top };
                    }}
                  />
                {/each}
                {#if mHover}
                  {@const w = mx(mHover.c.dx + map.grid.dx / 2) - mx(mHover.c.dx - map.grid.dx / 2)}
                  <rect x={mx(mHover.c.dx - map.grid.dx / 2)} y={my(mHover.c.dy + map.grid.dy / 2)} width={w} height={w} fill="none" stroke={t.ink} stroke-width="1.5" pointer-events="none" />
                {/if}
                <line x1={MAP / 2} x2={MAP / 2} y1="0" y2={MAP} stroke={t.axis} stroke-width="1" pointer-events="none" />
                <line x1="0" x2={MAP} y1={MAP / 2} y2={MAP / 2} stroke={t.axis} stroke-width="1" pointer-events="none" />
                {#if ellipsePx}
                  <g clip-path="url(#vmap-clip)" pointer-events="none">
                    <ellipse cx={MAP / 2} cy={MAP / 2} rx={ellipsePx.rx} ry={ellipsePx.ry}
                      transform="rotate({ellipsePx.rot} {MAP / 2} {MAP / 2})" fill="none" stroke={t.surface} stroke-width="4" />
                    <ellipse cx={MAP / 2} cy={MAP / 2} rx={ellipsePx.rx} ry={ellipsePx.ry}
                      transform="rotate({ellipsePx.rot} {MAP / 2} {MAP / 2})" fill="none" stroke={t.cat[1]} stroke-width="2" />
                  </g>
                {/if}
                <text class="cmp" x={MAP / 2} y="-8" text-anchor="middle">N</text>
                <text class="cmp" x={MAP / 2} y={MAP + 16} text-anchor="middle">S</text>
                <text class="cmp" x={MAP + 8} y={MAP / 2} dy="0.35em">E</text>
                <text class="cmp" x="-8" y={MAP / 2} dy="0.35em" text-anchor="end">W</text>
                <text class="scale" x={MAP - 2} y={MAP - 6} text-anchor="end">±{fmt.int(map.half)} m</text>
              </g>
            </svg>
            <Tooltip open={!!mHover} x={mHover?.x} y={mHover?.y} title="Lag dx {fmt.int(mHover?.c.dx)}, dy {fmt.int(mHover?.c.dy)} m" rows={mHover ? cellTip(mHover.c) : []} />
          </div>
          <div class="cbar">
            <Colorbar domain={[0, cMax]} interpolator={seq} label="γ" length={200} ticks={3} format={(v) => sig(v, 2)} />
            <span class="muted small">faded: &lt; 10 pairs</span>
          </div>
        {/if}
      </figure>

      <!-- directional ranges -->
      <figure class="fig">
        <figcaption>Range per direction</figcaption>
        <div class="rel" role="presentation" onpointerleave={() => (rHover = null)}>
          <svg width={ROSE} height={ROSE} role="img" aria-label="Directional ranges">
            {#each rr.ticks(3).filter((v) => v > 0) as v (v)}
              <circle cx={ROSE / 2} cy={ROSE / 2} r={rr(v)} fill="none" stroke={t.grid} />
              <text class="scale" x={ROSE / 2 + 3} y={ROSE / 2 - rr(v) - 3}>{fmt.int(v)} m</text>
            {/each}
            {#each [0, 45, 90, 135] as a (a)}
              {@const p1 = polar(a, rr.domain()[1])}
              {@const p2 = polar(a + 180, rr.domain()[1])}
              <line x1={p1[0]} y1={p1[1]} x2={p2[0]} y2={p2[1]} stroke={t.grid} />
            {/each}
            <text class="cmp" x={ROSE / 2} y="12" text-anchor="middle">N</text>
            <text class="cmp" x={ROSE - 6} y={ROSE / 2} dy="0.35em" text-anchor="end">E</text>
            <text class="cmp" x={ROSE / 2} y={ROSE - 4} text-anchor="middle">S</text>
            <text class="cmp" x="6" y={ROSE / 2} dy="0.35em">W</text>
            {#if ellipseRose}
              <path d={ellipseRose} fill={t.cat[1]} fill-opacity="0.1" stroke={t.cat[1]} stroke-width="2" />
            {/if}
            {#each dirs as d (d.azimuth)}
              {#if d.range != null}
                {#each [d.azimuth, d.azimuth + 180] as az (az)}
                  {@const p = polar(az, Math.min(d.range, rr.domain()[1]))}
                  <circle
                    role="presentation"
                    cx={p[0]}
                    cy={p[1]}
                    r="4.5"
                    fill={d.rangeAtBound || d.nLagsWith30Pairs < 3 ? t.surface : t.cat[0]}
                    stroke={d.rangeAtBound || d.nLagsWith30Pairs < 3 ? t.cat[0] : t.surface}
                    stroke-width={d.rangeAtBound || d.nLagsWith30Pairs < 3 ? 1.5 : 2}
                    onpointermove={(e) => {
                      const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                      rHover = { d, x: e.clientX - b.left, y: e.clientY - b.top };
                    }}
                  />
                  <circle cx={p[0]} cy={p[1]} r="12" fill="transparent" role="presentation"
                    onpointermove={(e) => {
                      const b = (e.currentTarget as SVGElement).ownerSVGElement!.getBoundingClientRect();
                      rHover = { d, x: e.clientX - b.left, y: e.clientY - b.top };
                    }} />
                {/each}
              {/if}
            {/each}
          </svg>
          <Tooltip
            open={!!rHover}
            x={rHover?.x}
            y={rHover?.y}
            title="Azimuth {rHover?.d.azimuth}° ({rHover ? axisName(rHover.d.azimuth) : ''})"
            rows={rHover
              ? [
                  { label: 'range', value: `${fmt.int(rHover.d.range)} m${rHover.d.rangeAtBound ? ' (at fit limit)' : ''}`, color: t.cat[0], key: 'dot' },
                  { label: 'pairs', value: fmt.int(rHover.d.nPairs) },
                  { label: 'lags with ≥ 30 pairs', value: String(rHover.d.nLagsWith30Pairs) },
                ]
              : []}
          />
        </div>
        <div class="legend">
          <span><i class="dot"></i>direction range</span>
          <span><i class="dot hollow"></i>poorly constrained</span>
          <span><i class="ln"></i>fitted ellipse</span>
        </div>
      </figure>

      <!-- statement -->
      <div class="statement">
        {#if an}
          {#if ell}
            <div class="facts">
              <div><span class="lbl">Major direction</span><span class="val">{fmt.deg(ell.majorAzimuth)}</span><span class="note">{axisName(ell.majorAzimuth)}</span></div>
              <div><span class="lbl">Major range</span><span class="val">{fmt.int(ell.majorRange)} m</span></div>
              <div><span class="lbl">Minor range</span><span class="val">{fmt.int(ell.minorRange)} m</span></div>
              <div><span class="lbl">Ratio</span><span class="val">{fmt.fixed(ell.ratio, 2)}</span><span class="note">minor / major</span></div>
            </div>
          {:else}
            <p class="none">No anisotropy ellipse could be fitted.</p>
          {/if}
          {#if an.reliable}
            <p class="ok"><Icon name="check" size={14} /> Supported by the data: at least three directions have three or more well-populated lags.</p>
          {:else}
            <div class="unreliable">
              <div class="u-head"><Icon name="warning" size={14} /> Not reliable - treat as indicative only</div>
              <ul>
                {#each an.reasons as r, i (i)}<li>{r}</li>{/each}
              </ul>
              <p class="hint">With few wells, prefer an isotropic horizontal model or take anisotropy from seismic, depositional trends or an analogue.</p>
            </div>
          {/if}
          <Warnings items={vm?.warnings} tone="info" />
        {/if}
      </div>
    </div>
  {/if}
  <LoadingVeil show={(aq.loading && !an) || (mq.loading && !vm)} />
</Card>

<style>
  .layout {
    display: flex;
    flex-wrap: wrap;
    gap: 16px 32px;
    align-items: flex-start;
  }
  .fig {
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  figcaption {
    font-size: var(--fs-sm);
    color: var(--ink);
    font-weight: 600;
  }
  .muted {
    color: var(--ink-2);
    font-weight: 400;
  }
  .small {
    font-size: var(--fs-xs);
  }
  .rel {
    position: relative;
  }
  svg {
    display: block;
    overflow: visible;
  }
  .cmp {
    fill: var(--ink);
    font-size: var(--fs-xs);
    font-weight: 600;
  }
  .scale {
    fill: var(--ink-2);
    paint-order: stroke;
    stroke: var(--surface);
    stroke-width: 3px;
    stroke-linejoin: round;
    font-size: var(--fs-xs);
  }
  .cbar {
    display: flex;
    align-items: flex-end;
    gap: 16px;
    padding-left: 22px;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--cat-1);
  }
  .dot.hollow {
    background: transparent;
    border: 1.5px solid var(--cat-1);
  }
  .ln {
    width: 14px;
    height: 2px;
    background: var(--cat-2);
  }
  .statement {
    flex: 1;
    min-width: 260px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding-top: 22px;
  }
  .facts {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 24px;
  }
  .facts > div {
    display: flex;
    flex-direction: column;
  }
  .lbl,
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .val {
    font-size: var(--fs-lg);
    font-weight: 600;
  }
  .ok {
    display: flex;
    gap: 6px;
    align-items: center;
    color: var(--success-ink);
    font-size: var(--fs-sm);
  }
  .none {
    color: var(--ink-2);
  }
  .unreliable {
    border: 1px solid var(--border);
    border-left: 3px solid var(--status-warning);
    border-radius: var(--radius-sm);
    padding: 8px 12px;
    font-size: var(--fs-sm);
  }
  .u-head {
    display: flex;
    gap: 6px;
    align-items: center;
    font-weight: 600;
  }
  .u-head :global(svg) {
    color: var(--status-warning);
  }
  ul {
    margin: 4px 0 0;
    padding-left: 20px;
    color: var(--ink);
  }
  .hint {
    margin-top: 6px;
    color: var(--ink-2);
  }
</style>
