<!--
  Hero number: one aggregate of a column, with a sparkline and the change from the previous
  step when an x (date) column is bound. `at: 'last'` shows the latest step (field rate today),
  `at: 'all'` aggregates every row (cumulative totals).
-->
<script lang="ts">
  import { dash, type Widget } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { chartTheme, themed } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { fdate, fnum } from '$lib/plots/kit';
  import { app } from '$lib/state/app.svelte';
  import { aggregate, ensureFor, rowsOf, type Agg } from './common';

  let { w }: { w: Widget } = $props();
  const ds = $derived(w.dataset ?? '');
  const vName = $derived(typeof w.bind?.value === 'string' ? w.bind.value : '');
  const xName = $derived(typeof w.bind?.x === 'string' ? w.bind.x : '');
  const agg = $derived((w.opts?.agg as Agg) ?? 'sum');
  const at = $derived((w.opts?.at as string) ?? (xName ? 'last' : 'all'));

  $effect(() => ensureFor(ds, [vName, xName], w.where));

  const stat = $derived.by(() => {
    void data.version;
    const vc = data.col(ds, vName);
    const xc = data.col(ds, xName);
    if (!data.meta(ds)) return null;
    if (vName && !vc) return null;
    const rows = rowsOf(ds, !!w.limit, w.where);
    let series: [number, number][] = [];
    if (xc) {
      const groups = new Map<number, number[]>();
      for (let k = 0; k < rows.length; k++) {
        const x = xc.data[rows[k]];
        if (!Number.isFinite(x)) continue;
        let g = groups.get(x);
        if (!g) groups.set(x, (g = []));
        g.push(rows[k]);
      }
      series = [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([x, rs]) => [x, aggregate(vc, rs, agg)]);
    }
    const last = series.at(-1);
    const prev = series.at(-2);
    const value = at === 'last' && last ? last[1] : aggregate(vc, rows, agg);
    // change from the previous step: a share, or for counts the difference
    const counted = agg === 'count' || agg === 'distinct';
    const delta = at === 'last' && last && prev && (counted || prev[1]) ? (counted ? last[1] - prev[1] : (last[1] - prev[1]) / Math.abs(prev[1])) : null;
    return { value, unit: vc?.unit ?? null, series, when: at === 'last' && last ? last[0] : null, prevWhen: prev?.[0] ?? null, xDate: xc?.kind === 'date', delta, counted, n: rows.length };
  });

  const color = $derived((void app.theme, themed(chartTheme(), dash.doc.palette).cat[0]));

  const spark = $derived.by(() => {
    const s = stat?.series ?? [];
    if (s.length < 2) return '';
    const step = Math.max(1, Math.floor(s.length / 240));
    const pts = s.filter((_, i) => i % step === 0 || i === s.length - 1).filter(([, v]) => Number.isFinite(v));
    const x0 = pts[0][0], x1 = pts.at(-1)![0];
    let lo = Infinity, hi = -Infinity;
    for (const [, v] of pts) {
      lo = Math.min(lo, v);
      hi = Math.max(hi, v);
    }
    if (hi === lo) hi = lo + 1;
    return pts.map(([x, v]) => `${(((x - x0) / (x1 - x0 || 1)) * 100).toFixed(2)},${(36 - ((v - lo) / (hi - lo)) * 32 - 2).toFixed(2)}`).join(' ');
  });

  const format = $derived(String(w.opts?.format ?? 'auto'));
  /** the number as the `format` option says (pct: a fraction shown as a percentage) */
  function big(v: number): string {
    if (!Number.isFinite(v)) return '–';
    if (format === 'int') return Math.round(v).toLocaleString('en-US');
    if (format === 'dec1') return v.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    if (format === 'dec2') return v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (format === 'pct') return fmt.pct(v);
    if (format === 'compact') return fmt.compact(v);
    return Math.abs(v) >= 10_000 ? fmt.compact(v) : fnum(v);
  }
  const unit = $derived(typeof w.opts?.unit === 'string' ? w.opts.unit : format === 'pct' || agg === 'count' || agg === 'distinct' ? null : stat?.unit);
  const caption = $derived(typeof w.opts?.caption === 'string' && w.opts.caption ? w.opts.caption : null);
</script>

<div class="kpi" data-kpi>
  {#if !stat}
    <div class="v muted">–</div>
  {:else}
    <div class="main">
      <span class="v">{big(stat.value)}</span>
      {#if unit}<span class="u">{unit}</span>{/if}
    </div>
    <div class="sub">
      {#if stat.delta !== null && Number.isFinite(stat.delta) && w.opts?.delta !== 'off'}
        <span class="d" title={`Change from the previous step${stat.prevWhen !== null ? ` (${stat.xDate ? fdate(stat.prevWhen) : fnum(stat.prevWhen)})` : ''}`}>
          {stat.delta > 0 ? '▲' : stat.delta < 0 ? '▼' : '='} {stat.counted ? fnum(Math.abs(stat.delta)) : fmt.pct(Math.abs(stat.delta))}
        </span>
      {/if}
      {#if caption}
        <span>{caption}{stat.when !== null ? ` · ${stat.xDate ? fdate(stat.when) : fnum(stat.when)}` : ''}</span>
      {:else}
        <span>{agg}{vName ? ` of ${vName}` : ''}{stat.when !== null ? ` · ${stat.xDate ? fdate(stat.when) : fnum(stat.when)}` : ` · ${fmt.plural(stat.n, 'row')}`}</span>
      {/if}
    </div>
    {#if spark}
      <svg class="spark" viewBox="0 0 100 36" preserveAspectRatio="none" aria-hidden="true">
        <polyline points={spark} fill="none" stroke={color} stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round" />
      </svg>
    {/if}
  {/if}
</div>

<style>
  .kpi {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    padding: 0 14px 10px;
    min-height: 0;
  }
  .main {
    display: flex;
    align-items: baseline;
    gap: 6px;
  }
  .v {
    font-size: var(--fs-hero);
    font-weight: 650;
    line-height: 1.1;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.01em;
  }
  .muted {
    color: var(--ink-3);
  }
  .u {
    font-size: var(--fs-md);
    color: var(--ink-2);
  }
  .sub {
    display: flex;
    gap: 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin-top: 2px;
    white-space: nowrap;
    overflow: hidden;
  }
  .d {
    color: var(--ink);
    font-weight: 600;
  }
  .spark {
    flex: 1;
    min-height: 0;
    width: 100%;
    margin-top: 6px;
  }
</style>
