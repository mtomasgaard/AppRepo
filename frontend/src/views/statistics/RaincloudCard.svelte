<!--
  Raincloud plot of the primary curve: one row per group (zones in stratigraphic order with
  zone colours, wells in project order in one colour with the highlighted well in ink, discrete
  codes by code colour), or one row for all samples when ungrouped. Cloud = kernel density,
  box = P10/P25/P50/P75/P90 + mean, rain = a well-stratified subsample of raw values.
  "Box plot" mode is the compact alternative (box layer only, plus an "All" row).
  Hover a cloud/box for the group statistics, a rain dot for its well/MD/value; click a dot
  (or a well row) to highlight the well. "Save image" writes a 2x PNG with title, filter scope
  and axis label, readable out of context.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { RaincloudResult, RaincloudBlock } from '$lib/api/types.stats';
  import { chartTheme, curveColor } from '$lib/charts/colors';
  import { setupCanvas } from '$lib/charts/canvas';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Tooltip from '$lib/ui/Tooltip.svelte';
  import { st, groupColor, makeScale, scopeText, weightText, axisLabel, val, groupByLabel, MIN_N } from './shared.svelte';
  import { drawRaincloud, layoutRows, type RcModel, type RcRow, type RainHits } from './raincloudDraw';

  interface Props {
    curve: string;
    discrete: boolean;
    log: boolean;
  }
  let { curve, discrete, log }: Props = $props();

  const q = createQuery<RaincloudResult>(() =>
    curve && !discrete
      ? {
          method: 'raincloud',
          params: { curve, groupBy: st.groupBy, log, weighted: st.weighted, maxPoints: st.rcPoints, filter: filter.value },
        }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());
  const mode = $derived(st.rcMode);

  const rows = $derived.by<RcRow[]>(() => {
    if (!d) return [];
    const grouped = d.groupBy !== 'none';
    const out: RcRow[] = d.groups.map((g) => ({
      key: g.key,
      label: g.label,
      color: groupColor(g, d.groupBy, d.curve),
      strong: !!g.well && g.well === ui.highlightedWell,
      well: g.well,
      block: g,
    }));
    const all: RcRow = {
      key: 'all',
      label: grouped ? 'All groups' : 'All samples',
      color: grouped ? theme.ink2 : curveColor(d.curve),
      strong: true,
      block: d.overall,
    };
    if (!grouped) return [all];
    return mode === 'box' ? [all, ...out] : out;
  });
  const hlWell = $derived(d && ui.highlightedWell ? d.wells.indexOf(ui.highlightedWell) : -1);
  const model = $derived<RcModel | null>(
    d
      ? {
          rows,
          grid: d.grid,
          log: d.log,
          axisLabel: `${axisLabel(d.curve)}${d.log ? ' · log scale' : ''}`,
          mode,
          rain: st.rcRain,
          scaling: st.rcScaling,
          hlWell,
        }
      : null,
  );

  let width = $state(0);
  const lay = $derived(model && width > 0 ? layoutRows(model, width) : null);
  function scaleFor(w: number, right: number, gutter: number) {
    return d ? makeScale([d.range[0], d.range[1]], [gutter, Math.max(gutter + 60, w - right)], d.log, 6) : null;
  }
  const x = $derived(lay ? scaleFor(width, lay.right, lay.gutter) : null);

  let canvas = $state<HTMLCanvasElement>();
  let hits: RainHits = { x: [], y: [] };
  $effect(() => {
    if (!canvas || !model || !lay || !x) return;
    const ctx = setupCanvas(canvas, lay.width, lay.height);
    hits = drawRaincloud(ctx, model, lay, x, theme);
  });

  // ------------------------------------------------------------------ hover
  type Hover =
    | { kind: 'row'; i: number; x: number; y: number }
    | { kind: 'dot'; i: number; k: number; x: number; y: number };
  let hover = $state<Hover | null>(null);
  function locate(e: MouseEvent): Hover | null {
    if (!lay || !model) return null;
    const box = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    const i = lay.rows.findIndex((g) => py >= g.top && py < g.top + g.height);
    if (i < 0) return null;
    const g = lay.rows[i];
    if (mode === 'raincloud' && st.rcRain && py >= g.rainTop - 6) {
      const hx = hits.x[i];
      const hy = hits.y[i];
      let best = -1;
      let bd = 14 * 14;
      for (let k = 0; k < (hx?.length ?? 0); k++) {
        const dd = (hx[k] - px) ** 2 + (hy[k] - py) ** 2;
        if (dd < bd) {
          bd = dd;
          best = k;
        }
      }
      if (best >= 0) return { kind: 'dot', i, k: best, x: hx[best], y: hy[best] };
      return null;
    }
    return { kind: 'row', i, x: px, y: py };
  }
  function onMove(e: PointerEvent) {
    hover = locate(e);
  }
  function onClick(e: MouseEvent) {
    const h = locate(e);
    if (!h || !d) return;
    let w: string | undefined;
    if (h.kind === 'dot') w = d.wells[rows[h.i].block.points.well[h.k]];
    else w = rows[h.i].well;
    if (w) ui.highlightedWell = ui.highlightedWell === w ? null : w;
  }
  function statRows(r: RcRow) {
    const s = r.block.stats;
    const v = (n: number | null | undefined) => val(n, d?.curve ?? curve);
    return [
      { label: 'P90', value: v(s.p90) },
      { label: 'P75', value: v(s.p75) },
      { label: 'median (P50)', value: v(s.p50), color: r.color, key: 'rect' as const },
      { label: 'mean', value: v(s.mean), color: theme.ink, key: 'dot' as const },
      ...(s.geomean != null ? [{ label: 'geometric mean', value: v(s.geomean) }] : []),
      { label: 'P25', value: v(s.p25) },
      { label: 'P10', value: v(s.p10) },
      { label: 'min – max', value: fmt.range(s.min, s.max) },
      { label: 'std dev', value: v(s.std) },
      { label: 'samples', value: fmt.int(s.n) + (d?.weighted ? ` · ${fmt.metres(s.weight)}` : '') },
    ];
  }
  const tip = $derived.by(() => {
    if (!hover || !d) return null;
    const r = rows[hover.i];
    if (!r) return null;
    if (hover.kind === 'row') {
      return { title: `${r.label}${r.block.stats.n < MIN_N ? ` (only ${r.block.stats.n} samples)` : ''}`, rows: statRows(r) };
    }
    const p = r.block.points;
    const k = hover.k;
    return {
      title: d.wells[p.well[k]],
      rows: [
        { label: d.curve, value: val(p.value[k], d.curve), color: r.color, key: 'dot' as const },
        { label: 'MD', value: fmt.depth(p.md[k]) },
        ...(d.groupBy !== 'none' ? [{ label: groupByLabel(d.groupBy), value: r.label }] : []),
        { label: '', value: 'click to highlight the well' },
      ],
    };
  });

  // ------------------------------------------------------------------ text
  const shown = $derived(rows.filter((r) => r.key !== 'all' || d?.groupBy === 'none'));
  const nShown = $derived(shown.reduce((a, r) => a + r.block.nShown, 0));
  const nTotal = $derived(shown.reduce((a, r) => a + r.block.stats.n, 0));
  const decimated = $derived(shown.some((r) => r.block.decimated));
  const subtitle = $derived(
    [
      scopeText(),
      d ? weightText(d.weighted) : '',
      mode === 'raincloud' ? (st.rcScaling === 'height' ? 'clouds: same height (shape)' : 'clouds: same area (heights comparable)') : 'whiskers P10–P90 · box P25–P75',
    ]
      .filter(Boolean)
      .join(' · '),
  );
  const notes = $derived.by(() => {
    const out: string[] = [];
    if (!d) return out;
    if (mode === 'raincloud' && st.rcRain && decimated) out.push(`rain: showing ${fmt.int(nShown)} of ${fmt.int(nTotal)} samples (up to ${fmt.int(st.rcPoints)} per group, stratified by well)`);
    const nonPos = shown.reduce((a, r) => a + r.block.nNonPositive, 0);
    if (nonPos) out.push(`${fmt.plural(nonPos, 'sample')} ≤ 0 not on the log axis`);
    const oor = shown.reduce((a, r) => a + r.block.nOutOfRange, 0);
    if (oor) out.push(`${fmt.plural(oor, 'extreme value')} beyond the axis range (in the statistics)`);
    const noCloud = shown.filter((r) => !r.block.density).map((r) => r.label);
    if (mode === 'raincloud' && noCloud.length) out.push(`no cloud (fewer than 3 values or no spread): ${noCloud.join(', ')}`);
    if (d.groupBy !== 'none' && d.nUngrouped) out.push(`${fmt.plural(d.nUngrouped, 'sample')} in no group`);
    return out;
  });
  const keyText = $derived(
    mode === 'raincloud'
      ? `Cloud: kernel density · box P25–P75 with gap at the median, whiskers P10–P90, dot = mean${st.rcRain ? ' · rain: raw samples' : ''}`
      : 'Whisker P10–P90 · box P25–P75 · gap = median · dot = mean',
  );
  const hint = $derived(mode === 'raincloud' && st.rcRain ? 'click a dot to highlight its well' : d?.groupBy === 'well' ? 'click a row to highlight the well' : '');
  const title = $derived(`${mode === 'raincloud' ? 'Raincloud' : 'Box plots'} · ${curve}${d && d.groupBy !== 'none' ? ` by ${groupByLabel(d.groupBy)}` : ''}`);

  // ------------------------------------------------------------------ table
  const tableRows = $derived(
    (d ? [{ key: 'all', label: d.groupBy === 'none' ? 'All samples' : 'All groups', block: d.overall as RaincloudBlock, color: '' }, ...rows.filter((r) => r.key !== 'all')] : []).map((r) => ({
      key: r.key,
      group: r.label,
      color: r.color,
      n: r.block.stats.n,
      mean: r.block.stats.mean,
      p10: r.block.stats.p10,
      p25: r.block.stats.p25,
      p50: r.block.stats.p50,
      p75: r.block.stats.p75,
      p90: r.block.stats.p90,
      std: r.block.stats.std,
    })),
  );

  // ------------------------------------------------------------------ PNG export
  let saveMsg = $state<string | null>(null);
  let saveErr = $state<ApiCallError | null>(null);
  function wrap(ctx: CanvasRenderingContext2D, text: string, w: number): string[] {
    const words = text.split(' ');
    const lines: string[] = [];
    let cur = '';
    for (const wd of words) {
      const t = cur ? cur + ' ' + wd : wd;
      if (ctx.measureText(t).width > w && cur) {
        lines.push(cur);
        cur = wd;
      } else cur = t;
    }
    if (cur) lines.push(cur);
    return lines;
  }
  async function saveImage() {
    if (!model || !d) return;
    saveMsg = null;
    saveErr = null;
    const W = Math.max(width, 960);
    const PAD = 24;
    const S = 2;
    const L = layoutRows(model, W);
    const xs = scaleFor(W, L.right, L.gutter)!;
    const measure = document.createElement('canvas').getContext('2d')!;
    const font = (px: number, wgt = 400) => `${wgt} ${px}px ${theme.fontFamily}`;
    measure.font = font(13);
    const subLines = wrap(measure, subtitle, W);
    measure.font = font(11);
    const footLines = [...wrap(measure, keyText, W), ...notes.flatMap((n) => wrap(measure, n, W)), `${project.summary?.name ?? ''} · LogAtlas`];
    const headH = 26 + subLines.length * 18 + 14;
    const footH = footLines.length * 16 + 8;
    const H = PAD + headH + L.height + footH + PAD;
    const cv = document.createElement('canvas');
    cv.width = (W + 2 * PAD) * S;
    cv.height = H * S;
    const ctx = cv.getContext('2d')!;
    ctx.scale(S, S);
    ctx.fillStyle = theme.surface;
    ctx.fillRect(0, 0, W + 2 * PAD, H);
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = theme.ink;
    ctx.font = font(18, 600);
    ctx.fillText(title, PAD, PAD + 18);
    ctx.fillStyle = theme.ink2;
    ctx.font = font(13);
    subLines.forEach((l, i) => ctx.fillText(l, PAD, PAD + 26 + 14 + i * 18));
    ctx.save();
    ctx.translate(PAD, PAD + headH);
    drawRaincloud(ctx, model, L, xs, theme);
    ctx.restore();
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = theme.ink2;
    ctx.font = font(11);
    footLines.forEach((l, i) => ctx.fillText(l, PAD, PAD + headH + L.height + 14 + i * 16));
    try {
      const res = await call<{ path: string | null }>('export_file', {
        defaultName: `${mode}-${d.curve}${d.groupBy !== 'none' ? `-by-${d.groupBy}` : ''}.png`,
        dataBase64: cv.toDataURL('image/png'),
        fileTypes: ['PNG image (*.png)'],
      });
      saveMsg = res?.path ? `Saved ${res.path}` : 'Save cancelled';
    } catch (e) {
      saveErr = toApiError(e);
    }
  }
</script>

<Card {title} {subtitle} stale={q.stale}>
  {#snippet actions()}
    {#if !discrete}
      <Segmented label="Plot" size="sm" bind:value={st.rcMode} options={[{ value: 'raincloud', label: 'Raincloud' }, { value: 'box', label: 'Box plot' }]} />
      {#if project.has('export_file')}
        <IconButton icon="download" label="Save image (PNG, 2x)" disabled={!model || !rows.length} onclick={saveImage} />
      {/if}
    {/if}
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="key"
      dense
      maxHeight="420px"
      exportName="raincloud-{curve}-by-{st.groupBy}"
      columns={[
        { key: 'group', label: 'Group', swatch: (r) => r.color || null },
        { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
        { key: 'p10', label: 'P10' },
        { key: 'p25', label: 'P25' },
        { key: 'p50', label: 'P50' },
        { key: 'mean', label: 'Mean' },
        { key: 'p75', label: 'P75' },
        { key: 'p90', label: 'P90' },
        { key: 'std', label: 'Std dev' },
      ]}
    />
  {/snippet}

  {#if discrete}
    <EmptyState compact title="Rainclouds need a continuous curve" message="{curve} is discrete: its proportions per group are in the distribution and summary cards." />
  {:else}
    <div class="tools">
      {#if mode === 'raincloud'}
        <Toggle label="Rain" bind:checked={st.rcRain} />
        <Select
          label="Points"
          bind:value={st.rcPoints}
          options={[{ value: 200, label: '200' }, { value: 500, label: '500' }, { value: 1500, label: '1,500' }]}
          width="130px"
        />
        <Segmented label="Cloud scaling" size="sm" bind:value={st.rcScaling} options={[{ value: 'height', label: 'Same height' }, { value: 'area', label: 'Same area' }]} />
      {/if}
      <div class="spacer"></div>
      {#if saveMsg}<span class="msg" title={saveMsg}>{saveMsg}</span>{/if}
    </div>
    {#if saveErr}<ErrorNotice error={saveErr} compact />{/if}
    {#if q.error && !d}
      <ErrorNotice error={q.error} onretry={q.refetch} />
    {:else if d && d.overall.stats.n === 0}
      <EmptyState compact title="No {curve} values in the current selection" message="Widen the global filter or pick another curve." icon="filter" />
    {:else if d}
      <div
        class="plot"
        class:pointer={hover?.kind === 'dot' || (hover?.kind === 'row' && !!rows[hover.i]?.well)}
        bind:clientWidth={width}
        style:height="{lay?.height ?? 200}px"
        role="presentation"
        onpointermove={onMove}
        onpointerleave={() => (hover = null)}
        onclick={onClick}
      >
        <canvas bind:this={canvas} aria-label="{title}: {rows.length} rows"></canvas>
        {#if hover?.kind === 'dot'}
          <svg class="ring" width={width} height={lay?.height ?? 0} aria-hidden="true">
            <circle cx={hover.x} cy={hover.y} r="5" fill="none" stroke={theme.ink} stroke-width="1.5" />
          </svg>
        {:else if hover?.kind === 'row' && lay}
          {@const g = lay.rows[hover.i]}
          <div class="rowband" style:top="{g.top}px" style:height="{g.height}px"></div>
        {/if}
        <Tooltip open={!!tip} x={hover?.x} y={hover?.y} title={tip?.title} rows={tip?.rows ?? []} />
      </div>
      <div class="foot">
        <span>{keyText}{hint ? ` · ${hint}` : ''}</span>
        {#each notes as n (n)}<span class="note">{n}</span>{/each}
      </div>
    {/if}
  {/if}
  <LoadingVeil show={q.loading && !d} />
</Card>

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    align-items: center;
    margin-bottom: 6px;
  }
  .spacer {
    flex: 1;
  }
  .msg {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    max-width: 260px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .plot {
    position: relative;
  }
  .plot.pointer {
    cursor: pointer;
  }
  canvas,
  .ring {
    position: absolute;
    left: 0;
    top: 0;
    z-index: 1;
  }
  .ring {
    pointer-events: none;
    overflow: visible;
  }
  .rowband {
    position: absolute;
    left: 0;
    right: 0;
    background: var(--surface-hover);
    border-radius: 4px;
    pointer-events: none;
  }
  .foot {
    margin-top: 6px;
    display: flex;
    flex-wrap: wrap;
    gap: 2px 14px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
