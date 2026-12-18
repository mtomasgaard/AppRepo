<!--
  Raincloud plot of the primary curve: the kit's brushable Raincloud with this view's
  controls, notes, table and PNG export. Cloud = kernel density, box = P10/P25/P50/P75/P90 +
  mean, rain = a well-stratified subsample of raw values; "Box plot" mode is the compact
  alternative (box layer only, plus an "All" row). Dragging along the value axis marks that
  range in every view. "Save image" writes a 2x PNG with title, filter scope and axis label,
  readable out of context.
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { RaincloudResult } from '$lib/api/types.stats';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Raincloud from '$lib/plots/Raincloud.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import FilterRules from '$lib/ui/FilterRules.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import { st, groupColor, scopeText, weightText, groupByLabel } from './shared.svelte';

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
          params: { curve, groupBy: st.groupBy, log, weighted: true, maxPoints: st.rcPoints, filter: filter.value },
        }
      : null,
  );
  const d = $derived(q.data);
  const theme = $derived(chartTheme());
  const mode = $derived(st.rcMode);
  let chart = $state<ReturnType<typeof Raincloud>>();
  let width = $state(0);

  // ------------------------------------------------------------------ text
  /** the groups drawn as rows (the single "all" row when ungrouped) */
  const shown = $derived(d ? (d.groupBy === 'none' ? [d.overall] : d.groups) : []);
  const nShown = $derived(shown.reduce((a, r) => a + r.nShown, 0));
  const nTotal = $derived(shown.reduce((a, r) => a + r.stats.n, 0));
  const decimated = $derived(shown.some((r) => r.decimated));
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
    const nonPos = shown.reduce((a, r) => a + r.nNonPositive, 0);
    if (nonPos) out.push(`${fmt.plural(nonPos, 'sample')} ≤ 0 not on the log axis`);
    const oor = shown.reduce((a, r) => a + r.nOutOfRange, 0);
    if (oor) out.push(`${fmt.plural(oor, 'extreme value')} beyond the axis range (in the statistics)`);
    const noCloud = shown.filter((r) => !r.density).map((r) => r.label);
    if (mode === 'raincloud' && noCloud.length) out.push(`no cloud (fewer than 3 values or no spread): ${noCloud.join(', ')}`);
    if (d.groupBy !== 'none' && d.nUngrouped) out.push(`${fmt.plural(d.nUngrouped, 'sample')} in no group`);
    return out;
  });
  const keyText = $derived(
    mode === 'raincloud'
      ? `Cloud: kernel density · box P25–P75 with gap at the median, whiskers P10–P90, dot = mean${st.rcRain ? ' · rain: raw samples' : ''}`
      : 'Whisker P10–P90 · box P25–P75 · gap = median · dot = mean',
  );
  const hint = $derived(
    [mode === 'raincloud' && st.rcRain ? 'click a dot to focus its well' : d?.groupBy === 'well' ? 'click a row to focus the well' : '', 'drag along the axis to mark a value range']
      .filter(Boolean)
      .join(' · '),
  );
  const title = $derived(`${mode === 'raincloud' ? 'Raincloud' : 'Box plots'} · ${curve}${d && d.groupBy !== 'none' ? ` by ${groupByLabel(d.groupBy)}` : ''}`);

  // ------------------------------------------------------------------ table
  const tableRows = $derived(
    (d ? [{ ...d.overall, label: d.groupBy === 'none' ? 'All samples' : 'All groups', color: '' }, ...d.groups.map((g) => ({ ...g, color: groupColor(g, d.groupBy, d.curve) }))] : []).map((r) => ({
      key: r.key,
      group: r.label,
      color: r.color,
      n: r.stats.n,
      mean: r.stats.mean,
      p10: r.stats.p10,
      p25: r.stats.p25,
      p50: r.stats.p50,
      p75: r.stats.p75,
      p90: r.stats.p90,
      std: r.stats.std,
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
    if (!chart || !d) return;
    saveMsg = null;
    saveErr = null;
    const W = Math.max(width, 960);
    const PAD = 24;
    const S = 2;
    const plotH = chart.measure(W);
    const measure = document.createElement('canvas').getContext('2d')!;
    const font = (px: number, wgt = 400) => `${wgt} ${px}px ${theme.fontFamily}`;
    measure.font = font(13);
    const subLines = wrap(measure, subtitle, W);
    measure.font = font(11);
    const footLines = [...wrap(measure, keyText, W), ...notes.flatMap((n) => wrap(measure, n, W)), `${project.summary?.name ?? ''} · LogAtlas`];
    const headH = 26 + subLines.length * 18 + 14;
    const footH = footLines.length * 16 + 8;
    const H = PAD + headH + plotH + footH + PAD;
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
    chart.render(ctx, W);
    ctx.restore();
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = theme.ink2;
    ctx.font = font(11);
    footLines.forEach((l, i) => ctx.fillText(l, PAD, PAD + headH + plotH + 14 + i * 16));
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
        <IconButton icon="download" label="Save image (PNG, 2x)" disabled={!d || !shown.length} onclick={saveImage} />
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
      <EmptyState compact title="The filter leaves no {curve} values" icon="filter"><FilterRules /></EmptyState>
    {:else if d}
      <div bind:clientWidth={width}>
        <Raincloud bind:this={chart} data={d} {mode} rain={st.rcRain} scaling={st.rcScaling} />
      </div>
      <div class="foot">
        <span>How to read <Info text="{keyText}{hint ? ` · ${hint}` : ''}" />{notes.length ? ` · ${notes.join(' · ')}` : ''}</span>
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
  .foot {
    margin-top: 6px;
    display: flex;
    flex-wrap: wrap;
    gap: 2px 14px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
