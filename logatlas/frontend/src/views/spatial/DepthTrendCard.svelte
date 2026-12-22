<!--
  Depth trend: property vs TVDSS (depth down) for the zone: binned mean with the P10-P90 band,
  per-well mean markers (highlighted well in ink) and the fitted linear / exponential
  (compaction) lines with their equations.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import { createQuery } from '$lib/api/query.svelte';
  import type { DepthTrendResult } from '$lib/api/types.stats';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { curveColor, withAlpha } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import { sig } from './numfmt';

  interface Props {
    curve: string;
    zone: string | null;
  }
  let { curve, zone }: Props = $props();

  let fit = $state<'auto' | 'linear' | 'exponential' | 'both'>('auto');
  const info = $derived(project.curve(curve));
  const discrete = $derived(info?.kind === 'discrete');
  const q = createQuery<DepthTrendResult>(() =>
    discrete
      ? null
      : {
          method: 'depth_trend',
          params: { curve, filter: zone ? { ...filter.value, zones: [zone] } : filter.value, fit, maxPoints: 1 },
        },
  );
  const res = $derived(q.data);
  const color = $derived(curveColor(curve));
  const hl = $derived(ui.highlightedWell);

  interface Bin {
    centre: number;
    top: number;
    base: number;
    mean: number | null;
    p10: number | null;
    p90: number | null;
    n: number;
    nWells: number;
  }
  const bins = $derived.by<Bin[]>(() => {
    if (!res) return [];
    const b = res.bins;
    return b.centre.map((c, i) => ({ centre: c, top: b.top[i], base: b.base[i], mean: b.mean[i], p10: b.p10[i], p90: b.p90[i], n: b.n[i], nWells: b.nWells[i] }));
  });
  const zRange = $derived.by<[number, number] | null>(() => {
    if (!bins.length) return null;
    return [Math.min(...bins.map((b) => b.top)), Math.max(...bins.map((b) => b.base))];
  });
  const lines = $derived.by(() => {
    if (!res || !zRange) return { linear: [] as { z: number; v: number }[], exponential: [] as { z: number; v: number }[] };
    const zs = Array.from({ length: 41 }, (_, i) => zRange[0] + ((zRange[1] - zRange[0]) * i) / 40);
    const lin = res.fits.linear;
    const ex = res.fits.exponential;
    return {
      linear:
        lin && lin.slope != null && lin.intercept != null
          ? zs.map((z) => {
              const v = lin.intercept! + lin.slope! * z;
              return { z, v: lin.transform === 'log10' ? 10 ** v : v };
            })
          : [],
      exponential: ex && ex.phi0 != null && ex.c != null ? zs.map((z) => ({ z, v: ex.phi0! * Math.exp(-ex.c! * z) })) : [],
    };
  });
  const logX = $derived(!!res?.log);
  const wellPts = $derived(res?.perWell.filter((w) => Number.isFinite(w.mean) && (!logX || w.mean > 0)) ?? []);

  const tableRows = $derived(bins.map((b) => ({ ...b })));
</script>

<Card title="Depth trend" subtitle={res ? `${zone ?? 'filtered samples'} · n = ${fmt.int(res.nTotal)} samples · ${fmt.plural(res.perWell.length, 'well')} · ${fmt.num(res.binSize)} m bins` : (zone ?? '')} stale={q.stale}>
  {#snippet actions()}
    <Segmented label="Fit" size="sm" bind:value={fit}
      options={[{ value: 'auto', label: 'Auto' }, { value: 'linear', label: 'Linear' }, { value: 'exponential', label: 'Exp.' }, { value: 'both', label: 'Both' }]} />
  {/snippet}
  {#snippet table()}
    <DataTable
      rows={tableRows}
      rowKey="centre"
      dense
      maxHeight="380px"
      exportName="depth-trend-{curve}"
      columns={[
        { key: 'top', label: 'TVDSS top', unit: 'm' },
        { key: 'base', label: 'TVDSS base', unit: 'm' },
        { key: 'mean', label: 'Mean', unit: info?.unit },
        { key: 'p10', label: 'P10' },
        { key: 'p90', label: 'P90' },
        { key: 'n', label: 'Samples', format: (v) => fmt.int(v as number) },
        { key: 'nWells', label: 'Wells' },
      ]}
    />
  {/snippet}

  {#if discrete}
    <EmptyState compact title="Needs a continuous curve" message="{curve} is discrete; the depth trend fits a continuous property against TVDSS." />
  {:else if q.error && !res}
    <ErrorNotice error={q.error} onretry={q.refetch} />
  {:else if res && res.nTotal === 0}
    <EmptyState compact title="No samples" message="No {curve} samples with a TVDSS in this zone with the current filter." />
  {:else if res}
    <PlotFigure
      height={380}
      stale={q.stale}
      label="Property against depth"
      plot={(ctx) => ({
        marginLeft: 60,
        marginBottom: 40,
        marginTop: 26,
        r: { type: 'identity' },
        x: { label: `${curve}${info?.unit ? ` (${info.unit})` : ''}`, grid: true, type: logX ? 'log' : 'linear', nice: true },
        y: { label: 'TVDSS (m)', reverse: true, grid: true, nice: true },
        marks: [
          Plot.areaX(bins.filter((b) => b.p10 != null && b.p90 != null && (!logX || b.p10 > 0)), {
            y: 'centre',
            x1: 'p10',
            x2: 'p90',
            fill: withAlpha(color, 0.12),
            curve: 'step',
          }),
          Plot.lineX(bins.filter((b) => b.mean != null), { y: 'centre', x: 'mean', stroke: color, strokeWidth: 2, curve: 'step' }),
          Plot.lineX(lines.linear, { x: 'v', y: 'z', stroke: ctx.theme.cat[1], strokeWidth: 2, clip: true }),
          Plot.lineX(lines.exponential, { x: 'v', y: 'z', stroke: ctx.theme.cat[2], strokeWidth: 2, clip: true }),
          Plot.dot(wellPts, {
            x: 'mean',
            y: 'tvdss',
            r: (d: { well: string }) => (d.well === hl ? 6 : 5),
            fill: (d: { well: string }) => (d.well === hl ? ctx.theme.highlight : ctx.theme.ink2),
            stroke: ctx.theme.surface,
            strokeWidth: 2,
          }),
          Plot.tip(
            [
              ...wellPts.map((w) => ({ kind: 'well', x: w.mean, y: w.tvdss, text: `${w.well}\nmean ${fmt.value(w.mean, info)} at ${fmt.depth(w.tvdss)} TVDSS\nn = ${fmt.int(w.n)} samples` })),
              ...bins
                .filter((b) => b.mean != null)
                .map((b) => ({ kind: 'bin', x: b.mean!, y: b.centre, text: `${fmt.num(b.top)} – ${fmt.num(b.base)} m TVDSS\nmean ${fmt.value(b.mean, info)} · P10–P90 ${sig(b.p10)} – ${sig(b.p90)}\nn = ${fmt.int(b.n)} · ${b.nWells} wells` })),
            ],
            Plot.pointer({ x: 'x', y: 'y', title: 'text', maxRadius: 30 }),
          ),
        ],
      })}
    />
    <div class="foot">
      <Legend
        shape="line"
        items={[
          { label: 'Binned mean', color },
          ...(lines.linear.length ? [{ label: 'Linear fit', color: 'var(--cat-2)' }] : []),
          ...(lines.exponential.length ? [{ label: 'Exponential fit', color: 'var(--cat-3)' }] : []),
        ]}
      />
      <span class="key"><i class="band" style:background={withAlpha(color, 0.2)}></i>P10 – P90</span>
      <span class="key"><i class="dot"></i>well mean</span>
    </div>
    <div class="eqs">
      {#if res.fits.linear}
        <div><span class="k">Linear</span> <span class="mono">{res.fits.linear.equation || '–'}</span> <span class="muted">r² {fmt.fixed(res.fits.linear.r2, 2)} · n {fmt.int(res.fits.linear.n)}</span></div>
      {/if}
      {#if res.fits.exponential}
        <div>
          <span class="k">Exponential</span> <span class="mono">{res.fits.exponential.equation || '–'}</span>
          <span class="muted">r² {fmt.fixed(res.fits.exponential.r2, 2)} · {fmt.value(res.fits.exponential.phiRef, info)} at {fmt.depth(res.fits.exponential.zRef)}</span>
        </div>
      {/if}
    </div>
  {/if}
  <LoadingVeil show={q.loading && !res} />
</Card>

<style>
  .foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 16px;
    margin-top: 6px;
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-sm);
  }
  .band {
    width: 12px;
    height: 10px;
    border-radius: 2px;
  }
  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--ink-2);
  }
  .eqs {
    margin-top: 8px;
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-sm);
  }
  .k {
    color: var(--ink-2);
    display: inline-block;
    min-width: 82px;
  }
  .mono {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
  }
  .muted {
    color: var(--ink-2);
    margin-left: 8px;
  }
</style>
