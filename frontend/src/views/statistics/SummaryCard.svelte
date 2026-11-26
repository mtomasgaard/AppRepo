<!--
  Summary statistics per group as a sortable table with an in-cell range glyph
  (P10-P90 whisker, P25-P75 box, median tick, mean dot) on one shared scale, so the groups'
  distributions compare at a glance. Discrete primary curve: proportions per code with a thin
  segmented bar. CSV export of every number.

  Linked views: while something is marked, a "Marked samples" row gives the same statistics
  for the marked subset (the `statistics` endpoint with the filter narrowed to the marking).
-->
<script lang="ts">
  import type { Query } from '$lib/api/query.svelte';
  import type { HistogramDiscreteResult, HistogramResult, StatisticsResult, SummaryStats } from '$lib/api/types.stats';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { chartTheme, codeColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import Button from '$lib/ui/Button.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import FilterRules from '$lib/ui/FilterRules.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import { groupColor, makeScale, scopeText, weightText, MIN_N, unitOf } from './shared.svelte';

  interface Props {
    stats: Query<StatisticsResult>;
    hist: Query<HistogramResult>;
    curve: string;
    discrete: boolean;
    log: boolean;
    groupBy: string;
    /** statistics of the marked subset (ungrouped); null when nothing is marked */
    marked?: StatisticsResult | null;
  }
  let { stats, hist, curve, discrete, log, marked = null }: Props = $props();

  const sd = $derived(!discrete ? stats.data : undefined);
  const hd = $derived(discrete && hist.data?.kind === 'discrete' ? (hist.data as HistogramDiscreteResult) : undefined);
  const q = $derived(discrete ? hist : stats);
  const theme = $derived(chartTheme());

  interface Row {
    key: string;
    label: string;
    color: string;
    well?: string;
    all: boolean;
    /** the marked subset (linked views) */
    mk?: boolean;
    s?: SummaryStats;
    fr?: number[];
    nTotal?: number;
    weight?: number;
  }
  const rows = $derived.by<Row[]>(() => {
    if (sd) {
      const c = sd.curves[0]?.name ?? curve;
      const g = sd.groups.map((gr) => ({ key: gr.key, label: gr.label, well: gr.well, color: groupColor(gr, sd.groupBy, c), all: false, s: gr.stats[c] }));
      const out: Row[] = [...g, { key: 'all', label: sd.groupBy === 'none' ? 'All samples' : 'All groups', color: theme.ink2, all: true, s: sd.overall.stats[c] }];
      const ms = marked?.overall.stats[c];
      if (ms) out.push({ key: 'marked', label: 'Marked samples', color: theme.ink2, all: true, mk: true, s: ms });
      return out;
    }
    if (hd) {
      const g = hd.groups.map((gr) => ({ key: gr.key, label: gr.label, well: gr.well, color: groupColor(gr, hd.groupBy, hd.curve), all: false, fr: gr.fraction, nTotal: gr.nTotal, weight: sum(gr.weights) }));
      return [...g, { key: 'all', label: hd.groupBy === 'none' ? 'All samples' : 'All groups', color: theme.ink2, all: true, fr: hd.overall.fraction, nTotal: hd.overall.nTotal, weight: sum(hd.overall.weights) }];
    }
    return [];
  });
  function sum(a: number[]) {
    return a.reduce((x, y) => x + y, 0);
  }
  const unit = $derived(unitOf(curve));
  const hasGeo = $derived(rows.some((r) => r.s?.geomean !== undefined));
  const hasHar = $derived(rows.some((r) => r.s?.harmean !== undefined));
  const weighted = $derived((sd ?? hd)?.weighted ?? true);

  interface Col {
    key: string;
    label: string;
    unit?: string;
    title?: string;
    get: (r: Row) => number | string | null | undefined;
    format?: (v: number | null | undefined) => string;
  }
  const cols = $derived.by<Col[]>(() => {
    const u = unit;
    if (!discrete) {
      const stat = (k: keyof SummaryStats, label: string, title?: string): Col => ({ key: k, label, unit: u, title, get: (r) => r.s?.[k] as number | null });
      return [
        { key: 'n', label: 'n', title: 'valid samples', get: (r) => r.s?.n, format: fmt.int },
        ...(weighted ? [{ key: 'weight', label: 'Thickness', unit: 'm', title: 'summed along-hole sample thickness', get: (r: Row) => r.s?.weight, format: fmt.int }] : []),
        stat('mean', 'Mean', weighted ? 'thickness-weighted arithmetic mean' : 'arithmetic mean'),
        stat('std', 'Std dev', 'population standard deviation'),
        stat('min', 'Min'),
        stat('p10', 'P10', '10th percentile: 10% of values are lower (statistical convention, P10 < P90)'),
        stat('p50', 'P50', 'median'),
        stat('p90', 'P90', '90th percentile: 90% of values are lower'),
        stat('max', 'Max'),
        ...(hasGeo ? [stat('geomean', 'Geo mean', 'geometric mean of the positive values')] : []),
        ...(hasHar ? [stat('harmean', 'Harm mean', 'harmonic mean of the positive values')] : []),
      ];
    }
    if (!hd) return [];
    return [
      { key: 'n', label: 'n', title: 'samples with a code', get: (r) => r.nTotal, format: fmt.int },
      ...(weighted ? [{ key: 'weight', label: 'Thickness', unit: 'm', get: (r: Row) => r.weight, format: fmt.int }] : []),
      ...hd.codes.map((c, j) => ({ key: `c${c.code}`, label: c.name, unit: '%', get: (r: Row) => r.fr?.[j], format: fmt.pct })),
    ];
  });

  // ------------------------------------------------------------------ sort
  let sortKey = $state<string | null>(null);
  let sortDir = $state<'asc' | 'desc'>('desc');
  function sortBy(k: string) {
    if (sortKey === k) sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    else {
      sortKey = k;
      sortDir = k === 'label' ? 'asc' : 'desc';
    }
  }
  const sorted = $derived.by(() => {
    const body = rows.filter((r) => !r.all);
    const all = rows.filter((r) => r.all);
    if (!sortKey) return [...all, ...body];
    const col = cols.find((c) => c.key === sortKey);
    const get = sortKey === 'label' ? (r: Row) => r.label : col ? col.get : () => null;
    const d = sortDir === 'asc' ? 1 : -1;
    body.sort((a, b) => {
      const va = get(a);
      const vb = get(b);
      if (va == null || vb == null) return va == null ? (vb == null ? 0 : 1) : -1;
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * d;
      return String(va).localeCompare(String(vb), undefined, { numeric: true }) * d;
    });
    return [...all, ...body];
  });

  // ----------------------------------------------------------------- glyph
  const GW = 170;
  const scale = $derived.by(() => {
    const lo: number[] = [];
    const hi: number[] = [];
    for (const r of rows) {
      const s = r.s;
      if (!s || s.n === 0) continue;
      const a = log ? [s.p10, s.p25, s.mean, s.geomean].filter((v) => v != null && v > 0) : [s.p10, s.mean];
      const b = [s.p90, s.mean];
      for (const v of a) if (v != null) lo.push(v);
      for (const v of b) if (v != null) hi.push(v);
    }
    if (!lo.length || !hi.length) return null;
    let d0 = Math.min(...lo);
    let d1 = Math.max(...hi);
    if (log) {
      d0 = Math.max(d0, d1 / 1e8);
      return makeScale([d0 / 1.3, d1 * 1.3], [6, GW - 6], true);
    }
    const pad = (d1 - d0) * 0.06 || Math.abs(d1) * 0.05 || 0.5;
    return makeScale([d0 - pad, d1 + pad], [6, GW - 6], false);
  });
  function gx(v: number | null | undefined): number | null {
    if (!scale || v == null) return null;
    const p = scale(v);
    return Number.isFinite(p) ? Math.max(1, Math.min(GW - 1, p)) : null;
  }

  // ----------------------------------------------------------------- export
  let exportMsg = $state<string | null>(null);
  let exportErr = $state<ApiCallError | null>(null);
  async function exportCsv() {
    exportMsg = null;
    exportErr = null;
    try {
      const header = ['Group', ...cols.map((c) => (c.unit ? `${c.label} (${c.unit})` : c.label))];
      const body = sorted.map((r) => [r.label, ...cols.map((c) => {
        const v = c.get(r);
        return typeof v === 'number' && Number.isFinite(v) ? v : v == null ? null : String(v);
      })]);
      const res = await call<{ path: string | null }>('export_csv', { defaultName: `statistics-${curve}.csv`, columns: header, rows: body });
      exportMsg = res?.path ? `Saved ${res.path}` : 'Export cancelled';
    } catch (e) {
      exportErr = toApiError(e);
    }
  }

  const subtitle = $derived(
    [scopeText(), weightText(weighted), discrete ? 'proportions per code' : `values in ${unit || 'curve units'} · percentiles: P10 < P50 < P90`].join(' · '),
  );
  const empty = $derived(rows.length > 0 && rows.every((r) => (r.s ? r.s.n === 0 : (r.nTotal ?? 0) === 0)));
  function clickRow(r: Row) {
    if (r.well) ui.highlightedWell = ui.highlightedWell === r.well ? null : r.well;
  }
</script>

<Card title="Summary statistics · {curve}" {subtitle} stale={q.stale}>
  {#snippet actions()}
    {#if exportMsg}<span class="msg">{exportMsg}</span>{/if}
    {#if project.has('export_csv')}
      <Button size="sm" variant="ghost" icon="download" disabled={!rows.length} onclick={exportCsv}>Export CSV</Button>
    {/if}
  {/snippet}
  {#if exportErr}<ErrorNotice error={exportErr} compact />{/if}
  {#if q.error && !rows.length}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if empty}
    <EmptyState compact title="The filter leaves no {curve} values" icon="filter"><FilterRules /></EmptyState>
  {:else if rows.length}
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th class="left">
              <button type="button" class:active={sortKey === 'label'} onclick={() => sortBy('label')}>
                Group<span class="arrow">{sortKey === 'label' ? (sortDir === 'asc' ? '↑' : '↓') : ''}</span>
              </button>
            </th>
            <th class="glyph-h" title={discrete ? 'proportions' : 'whisker P10–P90 · box P25–P75 · tick median · dot mean'}>
              {#if discrete}Proportions{:else}P10 · P25–P75 · P90{#if scale && log}<span class="unit"> log</span>{/if}{/if}
            </th>
            {#each cols as c (c.key)}
              <th title={c.title}>
                <button type="button" class:active={sortKey === c.key} onclick={() => sortBy(c.key)}>
                  {c.label}{#if c.unit === 'm' || c.unit === '%'}<span class="unit">{c.unit}</span>{/if}<span class="arrow">{sortKey === c.key ? (sortDir === 'asc' ? '↑' : '↓') : ''}</span>
                </button>
              </th>
            {/each}
          </tr>
        </thead>
        <tbody>
          {#each sorted as r (r.key)}
            {@const s = r.s}
            {@const thin = s ? s.n < MIN_N : (r.nTotal ?? 0) < 1}
            <tr
              class:all={r.all}
              class:clickable={!!r.well}
              class:selected={!!r.well && r.well === ui.highlightedWell}
              class:thin
              onclick={() => clickRow(r)}
              onkeydown={(e) => r.well && (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), clickRow(r))}
              tabindex={r.well ? 0 : undefined}
            >
              <td class="left name">
                {#if r.mk}<span class="sw mk"></span>{:else if !r.all}<span class="sw" style:background={r.color}></span>{/if}{r.label}
                {#if s && s.n > 0 && s.n < MIN_N}<span class="flag" title="Too few samples for stable statistics">n &lt; {MIN_N}</span>{/if}
              </td>
              <td class="glyph">
                <svg width={GW} height="18" aria-hidden="true">
                  {#if s && scale && s.n > 0}
                    {@const a = gx(s.p10)}
                    {@const b = gx(s.p90)}
                    {@const q1 = gx(s.p25)}
                    {@const q3 = gx(s.p75)}
                    {@const m = gx(s.p50)}
                    {@const mu = gx(s.mean)}
                    {#if a != null && b != null}
                      <line x1={a} x2={b} y1="9" y2="9" stroke={r.color} stroke-width="2" stroke-linecap="round" opacity="0.55" />
                    {/if}
                    {#if q1 != null && q3 != null}
                      <rect x={q1} y="4" width={Math.max(2, q3 - q1)} height="10" rx="2" fill={r.color} />
                    {/if}
                    {#if m != null}<line x1={m} x2={m} y1="3" y2="15" stroke={theme.surface} stroke-width="2" />{/if}
                    {#if mu != null}
                      <circle cx={mu} cy="9" r="4.5" fill={theme.surface} />
                      <circle cx={mu} cy="9" r="2.5" fill={theme.ink} />
                    {/if}
                  {:else if r.fr}
                    {@const tot = r.fr.reduce((x, y) => x + y, 0)}
                    {#if tot > 0}
                      {#each r.fr as f, j (j)}
                        {#if f > 0 && hd}
                          {@const x0 = (r.fr.slice(0, j).reduce((x, y) => x + y, 0) / tot) * GW}
                          <rect x={x0 + 1} y="5" width={Math.max(0.5, (f / tot) * GW - 2)} height="8" rx="2" fill={codeColor(hd.curve, hd.codes[j].code)} />
                        {/if}
                      {/each}
                    {/if}
                  {/if}
                </svg>
              </td>
              {#each cols as c (c.key)}
                {@const v = c.get(r)}
                <td class="num">{c.format ? c.format(v as number) : fmt.num(v as number)}</td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    <div class="foot">
      {#if discrete && hd}
        <Legend items={hd.codes.filter((_, j) => rows.some((r) => (r.fr?.[j] ?? 0) > 0)).map((c) => ({ label: c.name, color: codeColor(hd.curve, c.code) }))} />
      {:else if scale}
        <span>Glyph on one shared {log ? 'log ' : ''}scale {scale.format(scale.domain[0])} – {scale.format(scale.domain[1])} {unit}: whisker P10–P90, box P25–P75, gap = median, dot = mean.</span>
      {/if}
      {#if (sd ?? hd) && (sd ?? hd)!.groupBy !== 'none' && (sd ?? hd)!.nUngrouped}
        <span>{fmt.plural((sd ?? hd)!.nUngrouped, 'sample')} belong to no group and are counted only in “All groups”.</span>
      {/if}
    </div>
  {/if}
  <LoadingVeil show={q.loading && !rows.length} />
</Card>

<style>
  .msg {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    max-width: 320px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .scroll {
    overflow: auto;
    max-height: 460px;
    border-top: 1px solid var(--border);
  }
  table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: var(--fs);
  }
  th {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--surface);
    border-bottom: 1px solid var(--border-strong);
    font-weight: 500;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    padding: 0;
    white-space: nowrap;
    text-align: right;
  }
  th button {
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    padding: 7px 10px;
    cursor: pointer;
    display: inline-flex;
    gap: 4px;
    align-items: baseline;
  }
  th button:hover,
  th button.active {
    color: var(--ink);
  }
  th.left,
  td.left {
    text-align: left;
  }
  .glyph-h {
    padding: 7px 10px;
    text-align: left;
  }
  .unit {
    color: var(--ink-3);
    font-size: var(--fs-xs);
  }
  .arrow {
    display: inline-block;
    width: 8px;
  }
  td {
    padding: 5px 10px;
    border-bottom: 1px solid var(--grid);
    white-space: nowrap;
    text-align: right;
  }
  td.num {
    font-variant-numeric: tabular-nums;
  }
  td.glyph {
    padding: 2px 10px;
    text-align: left;
    width: 190px;
  }
  td.glyph svg {
    display: block;
    overflow: visible;
  }
  tr.all td {
    font-weight: 600;
    background: var(--surface-2);
  }
  tbody tr:hover td {
    background: var(--surface-hover);
  }
  tr.clickable {
    cursor: pointer;
  }
  tr.selected td {
    background: var(--accent-wash);
  }
  tr.thin td.num {
    color: var(--ink-2);
  }
  tr:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  .sw {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 8px;
    vertical-align: -1px;
  }
  .sw.mk {
    width: 4px;
    border-radius: 2px;
    background: var(--mark);
  }
  .flag {
    margin-left: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    padding: 0 4px;
  }
  .foot {
    margin-top: 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    align-items: center;
  }
</style>
