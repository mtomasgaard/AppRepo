<!--
  Crossplot of two continuous curves. Points on canvas (the backend returns a stratified
  subsample of at most 8,000), binned density shading of ALL samples when the cloud is
  decimated (or density only), quiet marginal histograms, colour by zone / discrete curve /
  continuous curve, and straight-line fits (OLS or reduced major axis) per group and overall,
  computed by the backend on all samples in transformed (log10) space where an axis is log.
  Nearest-point hover; click a point to highlight its well.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { CrossplotResult } from '$lib/api/types.stats';
  import { chartTheme, codeColor, colorLUT, sequential, withAlpha, zoneColorByCode } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { color as d3color } from 'd3-color';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import Colorbar from '$lib/ui/Colorbar.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { st, continuousCurves, discreteCurves, isLogCurve, makeScale, scopeText, weightText, axisLabel, val, type Scale } from './shared.svelte';

  const curveOpts = $derived(continuousCurves().map((c) => c.name));
  const colorOpts = $derived([
    { value: 'none', label: 'No colour' },
    ...(project.summary?.zones.length ? [{ value: 'zone', label: 'Zone' }] : []),
    ...discreteCurves().map((c) => ({ value: c.name, label: c.name })),
    ...continuousCurves().map((c) => ({ value: c.name, label: c.name })),
  ]);
  const colorKind = $derived(
    st.colorBy === 'none' ? 'none' : st.colorBy === 'zone' || project.curve(st.colorBy)?.kind === 'discrete' ? 'discrete' : 'continuous',
  );
  const groupBy = $derived(colorKind === 'discrete' ? st.colorBy : 'none');

  function setX(v: string) {
    st.logX = isLogCurve(v);
  }
  function setY(v: string) {
    st.logY = isLogCurve(v);
  }

  const q = createQuery<CrossplotResult>(() =>
    st.xCurve && st.yCurve
      ? {
          method: 'crossplot',
          params: {
            x: st.xCurve,
            y: st.yCurve,
            ...(st.colorBy !== 'none' ? { color: st.colorBy } : {}),
            groupBy,
            logX: st.logX,
            logY: st.logY,
            fit: st.fit,
            weighted: st.weighted,
            filter: filter.value,
          },
        }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());

  // ------------------------------------------------------------------ layout
  let width = $state(0);
  const H = 430;
  const L = 60;
  const B = 42;
  const MT = 30; // marginal band (top)
  const MR = 30; // marginal band (right)
  const rect = $derived({ x0: L, x1: Math.max(L + 60, width - MR - 6), y0: MT + 6, y1: H - B });

  const sx = $derived<Scale | null>(
    d && d.density.xEdges.length > 1 ? makeScale([d.density.xEdges[0], d.density.xEdges[d.density.xEdges.length - 1]], [rect.x0, rect.x1], d.x.log) : null,
  );
  const sy = $derived<Scale | null>(
    d && d.density.yEdges.length > 1 ? makeScale([d.density.yEdges[0], d.density.yEdges[d.density.yEdges.length - 1]], [rect.y1, rect.y0], d.y.log) : null,
  );

  // ------------------------------------------------------------------ colours
  const NBIN = 32;
  const contDomain = $derived.by<[number, number] | null>(() => {
    if (!d?.color || d.color.kind !== 'continuous' || !d.points.color) return null;
    const v = Array.from(d.points.color).filter((a) => Number.isFinite(a) && (!d.color!.log || a > 0));
    if (!v.length) return null;
    v.sort((a, b) => a - b);
    const lo = v[Math.floor(v.length * 0.02)];
    const hi = v[Math.min(v.length - 1, Math.floor(v.length * 0.98))];
    return hi > lo ? [lo, hi] : [v[0], v[v.length - 1] + 1e-9];
  });
  /** colour per point: index into `palette` */
  const coloring = $derived.by(() => {
    if (!d) return null;
    const n = d.nShown;
    const idx = new Uint8Array(n);
    const palette: string[] = [];
    const c = d.color;
    const vals = d.points.color;
    if (!c || !vals) {
      palette.push(theme.cat[0]);
      return { idx, palette };
    }
    if (c.kind === 'discrete') {
      const codes = c.codes ?? [];
      const map = new Map<number, number>();
      codes.forEach((cc) => {
        map.set(cc.code, palette.length);
        palette.push(c.name === 'zone' ? zoneColorByCode(cc.code) : codeColor(c.name, cc.code));
      });
      const missing = palette.length;
      palette.push(theme.other);
      for (let i = 0; i < n; i++) idx[i] = map.get(vals[i]) ?? missing;
      return { idx, palette };
    }
    const interp = sequential();
    for (let k = 0; k < NBIN; k++) palette.push(interp(k / (NBIN - 1)));
    palette.push(theme.other);
    const [lo, hi] = contDomain ?? [0, 1];
    const lg = !!c.log;
    const t0 = lg ? Math.log10(lo) : lo;
    const t1 = lg ? Math.log10(hi) : hi;
    for (let i = 0; i < n; i++) {
      const v = vals[i];
      if (!Number.isFinite(v) || (lg && v <= 0)) {
        idx[i] = NBIN;
        continue;
      }
      const t = ((lg ? Math.log10(v) : v) - t0) / (t1 - t0 || 1);
      idx[i] = Math.max(0, Math.min(NBIN - 1, Math.round(t * (NBIN - 1))));
    }
    return { idx, palette };
  });

  // ------------------------------------------------------------------ drawing
  let canvas = $state<HTMLCanvasElement>();
  let pxs: Float32Array = new Float32Array(0);
  let pys: Float32Array = new Float32Array(0);
  let cells = new Map<number, number[]>();
  const CELL = 14;
  const showDensity = $derived(!!d && (st.cloud === 'density' || d.decimated));
  const densityMax = $derived(d ? Math.max(1, ...Array.from(d.density.counts)) : 1);

  $effect(() => {
    if (!canvas || !d || !sx || !sy || !coloring || width < 80) return;
    const w = rect.x1 - rect.x0;
    const h = rect.y1 - rect.y0;
    const ctx = setupCanvas(canvas, w, h);
    const hl = ui.highlightedWell;
    const hlIdx = hl ? d.wells.indexOf(hl) : -1;
    // density shading (all samples), behind the points
    if (showDensity) {
      const lut = colorLUT(sequential());
      const only = st.cloud === 'density';
      const gray = d3color(theme.ink2)?.rgb();
      const xe = d.density.xEdges;
      const ye = d.density.yEdges;
      const nx = xe.length - 1;
      const ny = ye.length - 1;
      const lmax = Math.log1p(densityMax);
      for (let iy = 0; iy < ny; iy++) {
        const ya = sy(ye[iy]) - rect.y0;
        const yb = sy(ye[iy + 1]) - rect.y0;
        for (let ix = 0; ix < nx; ix++) {
          const c = d.density.counts[iy * nx + ix];
          if (!(c > 0)) continue;
          const t = 0.15 + 0.85 * (Math.log1p(c) / lmax);
          const k = Math.round(t * 255) * 4;
          // density only: one-hue ramp; behind points: a quiet gray wash so it never competes with point colours
          ctx.fillStyle = only || !gray
            ? `rgba(${lut[k]},${lut[k + 1]},${lut[k + 2]},1)`
            : `rgba(${gray.r},${gray.g},${gray.b},${(0.05 + 0.25 * t).toFixed(3)})`;
          const xa = sx(xe[ix]) - rect.x0;
          const xb = sx(xe[ix + 1]) - rect.x0;
          ctx.fillRect(xa, Math.min(ya, yb), xb - xa + 0.5, Math.abs(yb - ya) + 0.5);
        }
      }
    }
    const n = d.nShown;
    pxs = new Float32Array(n);
    pys = new Float32Array(n);
    cells = new Map();
    for (let i = 0; i < n; i++) {
      const a = sx(d.points.x[i]) - rect.x0;
      const b = sy(d.points.y[i]) - rect.y0;
      pxs[i] = a;
      pys[i] = b;
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
      const key = Math.floor(a / CELL) * 10000 + Math.floor(b / CELL);
      const arr = cells.get(key);
      if (arr) arr.push(i);
      else cells.set(key, [i]);
    }
    if (st.cloud === 'points') {
      const r = n > 3000 ? 1.8 : n > 800 ? 2.4 : 3;
      ctx.globalAlpha = n > 3000 ? 0.7 : 0.85;
      const { idx, palette } = coloring;
      for (let p = 0; p < palette.length; p++) {
        ctx.fillStyle = palette[p];
        ctx.beginPath();
        for (let i = 0; i < n; i++) {
          if (idx[i] !== p || d.points.well[i] === hlIdx) continue;
          const a = pxs[i];
          const b = pys[i];
          if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
          ctx.moveTo(a + r, b);
          ctx.arc(a, b, r, 0, Math.PI * 2);
        }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    if (hlIdx >= 0) {
      // the highlighted well on top, in ink, with a surface ring
      ctx.fillStyle = theme.surface;
      ctx.beginPath();
      for (let i = 0; i < n; i++) if (d.points.well[i] === hlIdx) {
        ctx.moveTo(pxs[i] + 3.8, pys[i]);
        ctx.arc(pxs[i], pys[i], 3.8, 0, Math.PI * 2);
      }
      ctx.fill();
      ctx.fillStyle = theme.highlight;
      ctx.beginPath();
      for (let i = 0; i < n; i++) if (d.points.well[i] === hlIdx) {
        ctx.moveTo(pxs[i] + 2.2, pys[i]);
        ctx.arc(pxs[i], pys[i], 2.2, 0, Math.PI * 2);
      }
      ctx.fill();
    }
  });

  // ------------------------------------------------------------------ marginals
  const marg = $derived.by(() => {
    if (!d || !sx || !sy) return null;
    const nx = d.density.xEdges.length - 1;
    const ny = d.density.yEdges.length - 1;
    const mx = new Float64Array(nx);
    const my = new Float64Array(ny);
    for (let iy = 0; iy < ny; iy++)
      for (let ix = 0; ix < nx; ix++) {
        const c = d.density.counts[iy * nx + ix] || 0;
        mx[ix] += c;
        my[iy] += c;
      }
    return { mx, my, mxMax: Math.max(1, ...mx), myMax: Math.max(1, ...my) };
  });

  // ------------------------------------------------------------------ hover
  let hover = $state<{ i: number; x: number; y: number } | null>(null);
  function nearest(e: MouseEvent): number {
    if (!d) return -1;
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const a = e.clientX - box.left - rect.x0;
    const b = e.clientY - box.top - rect.y0;
    const cx = Math.floor(a / CELL);
    const cy = Math.floor(b / CELL);
    let best = -1;
    let bd = 20 * 20;
    const hlIdx = ui.highlightedWell ? d.wells.indexOf(ui.highlightedWell) : -1;
    for (let i = -1; i <= 1; i++)
      for (let j = -1; j <= 1; j++) {
        const arr = cells.get((cx + i) * 10000 + (cy + j));
        if (!arr) continue;
        for (const k of arr) {
          if (st.cloud === 'density' && d.points.well[k] !== hlIdx) continue;
          const dd = (pxs[k] - a) ** 2 + (pys[k] - b) ** 2;
          if (dd < bd) {
            bd = dd;
            best = k;
          }
        }
      }
    return best;
  }
  function onMove(e: PointerEvent) {
    const i = nearest(e);
    hover = i >= 0 ? { i, x: pxs[i] + rect.x0, y: pys[i] + rect.y0 } : null;
  }
  function onClick(e: MouseEvent) {
    const i = nearest(e);
    if (i < 0 || !d) return;
    const w = d.wells[d.points.well[i]];
    ui.highlightedWell = ui.highlightedWell === w ? null : w;
  }
  const tip = $derived.by(() => {
    if (!hover || !d) return null;
    const i = hover.i;
    const zc = d.points.zone[i];
    const zone = project.summary?.zones.find((z) => z.code === zc)?.name ?? 'no zone';
    const rows = [
      { label: d.x.curve, value: val(d.points.x[i], d.x.curve) },
      { label: d.y.curve, value: val(d.points.y[i], d.y.curve) },
      { label: 'MD', value: fmt.depth(d.points.md[i]) },
      { label: 'zone', value: zone, color: zoneColorByCode(zc), key: 'rect' as const },
    ];
    if (d.color && d.points.color && d.color.name !== 'zone') {
      const v = d.points.color[i];
      const label = d.color.kind === 'discrete' ? (d.color.codes?.find((c) => c.code === v)?.name ?? '–') : val(v, d.color.name);
      rows.push({ label: d.color.name, value: label, color: coloring!.palette[coloring!.idx[i]], key: 'rect' as const });
    }
    return { title: d.wells[d.points.well[i]], rows };
  });

  // ------------------------------------------------------------------ fits
  interface FitRow {
    key: string;
    label: string;
    color: string;
    n: number;
    equation: string;
    r2: number | null;
    r: number | null;
    line: { x: [number, number]; y: [number, number] } | null;
  }
  const fits = $derived.by<FitRow[]>(() => {
    if (!d || !d.fit) return [];
    const out: FitRow[] = d.groups
      .filter((g) => g.fit)
      .map((g) => ({
        key: g.key,
        label: g.label,
        color: g.zone ? zoneColorByCode(project.zone(g.zone)?.code ?? -1) : g.code != null ? codeColor(d.groupBy, g.code) : theme.other,
        n: g.fit!.n,
        equation: g.fit!.equation,
        r2: g.fit!.r2,
        r: g.fit!.r,
        line: g.fit!.line,
      }));
    out.push({ key: 'all', label: 'All samples', color: theme.ink, n: d.fit.n, equation: d.fit.equation, r2: d.fit.r2, r: d.fit.r, line: d.fit.line });
    return out;
  });
  let hoverFit = $state<string | null>(null);

  const legendItems = $derived.by(() => {
    if (!d?.color || d.color.kind !== 'discrete' || !coloring) return [];
    const present = new Set(coloring.idx);
    return (d.color.codes ?? []).map((c, k) => ({ label: c.name, color: coloring.palette[k], k })).filter((it) => present.has(it.k));
  });

  const subtitle = $derived([scopeText(), d ? weightText(d.weighted) + ' fits' : ''].filter(Boolean).join(' · '));
  const tableRows = $derived.by(() => {
    if (!d) return [];
    const out = [];
    const n = Math.min(d.nShown, 5000);
    for (let i = 0; i < n; i++)
      out.push({ i, well: d.wells[d.points.well[i]], md: d.points.md[i], x: d.points.x[i], y: d.points.y[i], zone: project.summary?.zones.find((z) => z.code === d.points.zone[i])?.name ?? '' });
    return out;
  });
</script>

<Card title="Crossplot · {st.yCurve} vs {st.xCurve}" {subtitle} stale={q.stale}>
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey={(r) => String(r.i)}
      dense
      maxHeight="420px"
      maxRows={5000}
      exportName="crossplot-{st.xCurve}-{st.yCurve}"
      columns={[
        { key: 'well', label: 'Well' },
        { key: 'md', label: 'MD', unit: 'm', format: (v) => fmt.fixed(v as number, 1) },
        { key: 'zone', label: 'Zone' },
        { key: 'x', label: st.xCurve, unit: d?.x.unit },
        { key: 'y', label: st.yCurve, unit: d?.y.unit },
      ]}
    />
    {#if d}<p class="foot">Displayed points{d.decimated ? ` (decimated: ${fmt.int(d.nShown)} of ${fmt.int(d.nTotal)})` : ''}; the table shows at most 5,000.</p>{/if}
  {/snippet}

  <div class="tools">
    <Select label="X" bind:value={st.xCurve} options={curveOpts} onchange={setX} width="112px" />
    <Select label="Y" bind:value={st.yCurve} options={curveOpts} onchange={setY} width="112px" />
    <Select label="Colour" bind:value={st.colorBy} options={colorOpts} width="130px" />
    <Segmented label="Fit" size="sm" bind:value={st.fit} options={[{ value: 'none', label: 'No fit' }, { value: 'linear', label: 'Linear' }, { value: 'rma', label: 'RMA' }]} />
    <Toggle label="Log X" bind:checked={st.logX} />
    <Toggle label="Log Y" bind:checked={st.logY} />
    <Segmented label="Cloud" size="sm" bind:value={st.cloud} options={[{ value: 'points', label: 'Points' }, { value: 'density', label: 'Density' }]} />
  </div>

  {#if q.error && !d}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if d && d.nTotal === 0}
    <EmptyState
      title="No samples with both {st.xCurve} and {st.yCurve}"
      message={d.nNonPositive ? `${fmt.plural(d.nNonPositive, 'sample')} were dropped as ≤ 0 on a log axis.` : 'Widen the global filter or pick other curves.'}
      icon="filter"
    />
  {:else if d && sx && sy}
    <div
      class="plot"
      bind:clientWidth={width}
      style:height="{H}px"
      role="presentation"
      onpointermove={onMove}
      onpointerleave={() => (hover = null)}
      onclick={onClick}
    >
      {#if width > 0}
        <svg {width} height={H} class="under" aria-hidden="true">
          {#each sx.ticks as t (t)}<line class="grid" x1={sx(t)} x2={sx(t)} y1={rect.y0} y2={rect.y1} />{/each}
          {#each sy.ticks as t (t)}<line class="grid" x1={rect.x0} x2={rect.x1} y1={sy(t)} y2={sy(t)} />{/each}
        </svg>
        <canvas bind:this={canvas} style:left="{rect.x0}px" style:top="{rect.y0}px"></canvas>
        <svg {width} height={H} class="over" role="img" aria-label="Crossplot of {d.y.curve} against {d.x.curve}">
          <defs>
            <clipPath id="xp-clip"><rect x={rect.x0} y={rect.y0} width={rect.x1 - rect.x0} height={rect.y1 - rect.y0} /></clipPath>
          </defs>
          <line class="axis" x1={rect.x0} x2={rect.x1} y1={rect.y1} y2={rect.y1} />
          <line class="axis" x1={rect.x0} x2={rect.x0} y1={rect.y0} y2={rect.y1} />
          {#each sx.ticks as t (t)}<text class="tick" x={sx(t)} y={rect.y1 + 15} text-anchor="middle">{sx.format(t)}</text>{/each}
          {#each sy.ticks as t (t)}<text class="tick" x={rect.x0 - 6} y={sy(t)} dy="0.32em" text-anchor="end">{sy.format(t)}</text>{/each}
          <text class="axis-label" x={(rect.x0 + rect.x1) / 2} y={H - 4} text-anchor="middle">{axisLabel(d.x.curve)}{d.x.log ? ' · log' : ''}</text>
          <text class="axis-label" transform="translate(12,{(rect.y0 + rect.y1) / 2}) rotate(-90)" text-anchor="middle">{axisLabel(d.y.curve)}{d.y.log ? ' · log' : ''}</text>
          {#if marg}
            {@const xe = d.density.xEdges}
            {@const ye = d.density.yEdges}
            {#each marg.mx as c, i (i)}
              {#if c > 0}
                {@const a = sx(xe[i])}
                {@const b = sx(xe[i + 1])}
                {@const hh = (c / marg.mxMax) * (MT - 4)}
                <rect x={a + 0.5} y={rect.y0 - 3 - hh} width={Math.max(0.5, b - a - 1)} height={hh} fill={withAlpha(theme.ink2, 0.3)} />
              {/if}
            {/each}
            {#each marg.my as c, i (i)}
              {#if c > 0}
                {@const a = sy(ye[i + 1])}
                {@const b = sy(ye[i])}
                {@const ww = (c / marg.myMax) * (MR - 4)}
                <rect x={rect.x1 + 3} y={a + 0.5} width={ww} height={Math.max(0.5, b - a - 1)} fill={withAlpha(theme.ink2, 0.3)} />
              {/if}
            {/each}
          {/if}
          <g clip-path="url(#xp-clip)">
            {#each fits as f (f.key)}
              {#if f.line}
                <line
                  x1={sx(f.line.x[0])}
                  x2={sx(f.line.x[1])}
                  y1={sy(f.line.y[0])}
                  y2={sy(f.line.y[1])}
                  stroke={theme.surface}
                  stroke-width="5"
                  stroke-linecap="round"
                  opacity={hoverFit && hoverFit !== f.key ? 0.2 : 0.9}
                />
                <line
                  x1={sx(f.line.x[0])}
                  x2={sx(f.line.x[1])}
                  y1={sy(f.line.y[0])}
                  y2={sy(f.line.y[1])}
                  stroke={f.color}
                  stroke-width={f.key === 'all' ? 2.5 : 2}
                  stroke-linecap="round"
                  opacity={hoverFit && hoverFit !== f.key ? 0.25 : 1}
                />
              {/if}
            {/each}
          </g>
          {#if hover}
            <circle cx={hover.x} cy={hover.y} r="6" fill="none" stroke={theme.ink} stroke-width="2" />
          {/if}
        </svg>
        <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
      {/if}
    </div>

    <div class="below">
      <p class="stats">
        n = <strong>{fmt.int(d.nTotal)}</strong>
        <span class="sep">·</span>Pearson r <strong>{fmt.fixed(d.pearson, 3)}</strong>{d.x.log || d.y.log ? ' (log space)' : ''}
        <span class="sep">·</span>Spearman ρ <strong>{fmt.fixed(d.spearman, 3)}</strong>
        {#if d.decimated}<span class="sep">·</span>decimated: showing {fmt.int(d.nShown)} of {fmt.int(d.nTotal)} points{showDensity && st.cloud === 'points' ? ', shading = all samples' : ''}{/if}
        {#if d.nNonPositive}<span class="sep">·</span>{fmt.plural(d.nNonPositive, 'sample')} ≤ 0 off the log axis{/if}
      </p>
      <div class="legend-row">
        {#if legendItems.length && st.cloud === 'points'}<Legend items={legendItems} shape="dot" />{/if}
        {#if d.color?.kind === 'continuous' && contDomain}
          <Colorbar domain={contDomain} interpolator={sequential()} label={d.color.name} unit={d.color.unit} scale={d.color.log ? 'log' : 'linear'} length={160} ticks={3} />
        {/if}
        {#if st.cloud === 'density' || d.decimated}
          <span class="dens"><span class="dens-sw" style:background={st.cloud === 'density' ? sequential()(0.7) : withAlpha(theme.ink2, 0.25)}></span>{st.cloud === 'density' ? 'samples per cell (log scale)' : 'gray shading: all samples per cell'}</span>
        {/if}
        {#if ui.highlightedWell && d.wells.includes(ui.highlightedWell)}
          <span class="dens"><span class="dot" style:background={theme.highlight}></span>{ui.highlightedWell} (highlighted)</span>
        {/if}
      </div>
      {#if fits.length}
        <table class="fits">
          <thead><tr><th></th><th class="l" title={d.fit?.method === 'rma' ? 'Reduced major axis describes the relation when both axes carry error; it is not a predictor. Use Linear to predict y from x (e.g. a perm transform).' : 'Ordinary least squares predicts y from x (conditional mean). In log10(y) the back-transform is the conditional median, not the mean.'}>Fit ({d.fit?.method === 'rma' ? 'reduced major axis: describes the relation' : 'least squares: predicts y from x'})</th><th>n</th><th>r²</th><th class="l">Equation</th></tr></thead>
          <tbody>
            {#each fits as f (f.key)}
              <tr onpointerenter={() => (hoverFit = f.key)} onpointerleave={() => (hoverFit = null)}>
                <td><svg width="18" height="8" aria-hidden="true"><line x1="1" x2="17" y1="4" y2="4" stroke={f.color} stroke-width="2.5" stroke-linecap="round" /></svg></td>
                <td class="l" class:strong={f.key === 'all'}>{f.label}</td>
                <td>{fmt.int(f.n)}</td>
                <td>{f.r2 == null ? '–' : fmt.fixed(f.r2, 3)}</td>
                <td class="l mono">{f.equation || 'undefined (too few samples or no spread)'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>
  {/if}
  <LoadingVeil show={q.loading && !d} />
</Card>

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    align-items: center;
    margin-bottom: 8px;
  }
  .plot {
    position: relative;
    cursor: crosshair;
  }
  .plot svg,
  .plot canvas {
    position: absolute;
    left: 0;
    top: 0;
    overflow: visible;
  }
  .plot .over {
    pointer-events: none;
  }
  .grid {
    stroke: var(--grid);
  }
  .axis {
    stroke: var(--axis);
  }
  .tick {
    fill: var(--ink-2);
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .axis-label {
    fill: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .below {
    margin-top: 6px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .stats {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .stats strong {
    color: var(--ink);
    font-weight: 600;
  }
  .sep {
    margin: 0 6px;
    color: var(--ink-3);
  }
  .legend-row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 20px;
    align-items: center;
  }
  .dens {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .dens-sw {
    width: 12px;
    height: 12px;
    border-radius: 2px;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .fits {
    border-collapse: collapse;
    font-size: var(--fs-sm);
    width: 100%;
  }
  .fits th {
    font-weight: 500;
    color: var(--ink-2);
    text-align: right;
    padding: 4px 8px;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  .fits td {
    padding: 3px 8px;
    text-align: right;
    border-bottom: 1px solid var(--grid);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .fits .l {
    text-align: left;
  }
  .fits td:first-child {
    width: 20px;
    padding-right: 0;
  }
  .fits .strong {
    font-weight: 600;
  }
  .fits tr:hover td {
    background: var(--surface-hover);
  }
  .mono {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
  }
  .foot {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin-top: 6px;
  }
</style>
