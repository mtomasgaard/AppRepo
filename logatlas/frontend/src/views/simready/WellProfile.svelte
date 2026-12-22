<!--
  Per-well profile in a slim log-track style: log Sw and function Sw against TVDSS with the
  contacts of the well's fluid regions. Samples that do not calibrate (filtered out, below the
  contact) are drawn faint. The well follows ui.highlightedWell.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SatWellProfile } from '$lib/api/types.saturation';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import { curveColor, withAlpha } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { sr } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { su } from './units';

  let { q }: { q: SimQueries } = $props();

  // wells with calibrating samples, most first
  const wells = $derived.by(() => {
    const p = q.qc?.residuals.byWell ?? [];
    return [...p].sort((a, b) => b.n - a.n).map((w) => w.well);
  });
  const well = $derived(ui.highlightedWell && wells.includes(ui.highlightedWell) ? ui.highlightedWell : (wells[0] ?? null));

  const prof = createQuery<SatWellProfile>(() =>
    well && q.model
      ? {
          method: 'sat_well_profile',
          params: {
            well,
            model: q.model,
            contacts: sr.contacts,
            filter: filter.value,
            maxSamples: 3000,
            ...(sr.swCurve ? { swCurve: sr.swCurve } : {}),
            ...(sr.porosityCurve ? { porosityCurve: sr.porosityCurve } : {}),
            ...(sr.permeabilityCurve && sr.needsPermeability ? { permeabilityCurve: sr.permeabilityCurve } : {}),
          },
        }
      : null,
  );

  interface R {
    d: number;
    sw: number;
    pred: number;
    used: boolean;
    h: number;
  }
  const rows = $derived.by<R[]>(() => {
    const p = prof.data;
    if (!p) return [];
    const out: R[] = [];
    for (let i = 0; i < p.tvdss.length; i++)
      out.push({ d: p.tvdss[i], sw: p.sw[i], pred: p.swPredicted[i], used: p.used[i] === 1, h: p.height[i] });
    return out;
  });
  // depth window: the logged Sw interval plus the contacts
  const dom = $derived.by<[number, number]>(() => {
    let lo = Infinity, hi = -Infinity;
    for (const r of rows) if (Number.isFinite(r.sw)) { lo = Math.min(lo, r.d); hi = Math.max(hi, r.d); }
    for (const c of prof.data?.contacts ?? []) for (const v of [c.fwl, c.owc, c.goc]) if (v != null && v < hi + 40 && v > lo - 40) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
    if (!Number.isFinite(lo)) return [0, 1];
    return [lo - 3, hi + 3];
  });
  const contactMarks = $derived(
    (prof.data?.contacts ?? []).flatMap((c) =>
      (['goc', 'owc', 'fwl'] as const).filter((k) => c[k] != null).map((k) => ({ kind: k, d: c[k] as number, label: `${k.toUpperCase()} ${fmt.num(c[k])}${prof.data!.contacts.length > 1 ? ' ' + c.region : ''}` })),
    ),
  );
  const s = $derived(prof.data?.stats);
</script>

<Card title="Well profile" subtitle={s ? `RMSE ${su(s.rmse)} · n ${fmt.int(s.n)}` : 'Log and function Sw against depth'} stale={prof.stale}>
  {#snippet actions()}
    <Select label="Well" hideLabel value={well ?? ''} options={wells} onchange={(v) => (ui.highlightedWell = v)} width="140px" />
  {/snippet}
  {#if prof.error}
    <ErrorNotice error={prof.error} compact onretry={prof.refetch} />
  {:else if !well}
    <p class="muted">No well has calibrating samples under the current filter.</p>
  {:else}
    <PlotFigure
      height={560}
      plot={(ctx) => ({
        marginLeft: 50,
        marginTop: 22,
        marginRight: 8,
        x: { domain: [0, 1], label: 'Sw (v/v)', grid: true, ticks: 5 },
        y: { domain: dom, reverse: true, label: 'TVDSS (m)', grid: true },
        marks: [
          Plot.line(rows, { x: 'sw', y: 'd', stroke: withAlpha(curveColor('SW'), 0.35), strokeWidth: 1.5, curve: 'linear' }),
          Plot.line(rows.map((r) => (r.used ? r : { ...r, sw: NaN })), { x: 'sw', y: 'd', stroke: curveColor('SW'), strokeWidth: 2 }),
          Plot.line(rows, { x: 'pred', y: 'd', stroke: ctx.theme.ink, strokeWidth: 1.25 }),
          Plot.ruleY(contactMarks, { y: 'd', stroke: (c: { kind: string }) => (c.kind === 'fwl' ? ctx.theme.ink : c.kind === 'owc' ? ctx.theme.fluid.water : ctx.theme.fluid.gas), strokeWidth: 1.5 }),
          Plot.text(contactMarks, { y: 'd', x: 1, text: 'label', textAnchor: 'end', dy: -6, fill: ctx.theme.ink, fontWeight: 600 }),
          Plot.tip(rows, Plot.pointerY({ x: 'sw', y: 'd', title: (r: R) => `${fmt.num(r.d)} m TVDSS · ${fmt.num(r.h)} m above FWL\nlog Sw ${su(r.sw)} · function ${su(r.pred)}${r.used ? '' : '\nnot calibrating'}` })),
        ],
      })}
    />
    <div class="legend">
      <span><i style:background={curveColor('SW')}></i>log Sw (faint: not calibrating)</span>
      <span><i class="ink"></i>function Sw</span>
    </div>
    {#if prof.data?.decimated}<p class="muted">Thinned to {fmt.int(prof.data.md.length)} of {fmt.int(prof.data.n)} samples for display.</p>{/if}
  {/if}
</Card>

<style>
  .muted {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    margin: 4px 0 0;
  }
  .legend {
    display: flex;
    gap: 14px;
    font-size: var(--fs-xs);
    flex-wrap: wrap;
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .legend i {
    width: 16px;
    height: 2px;
    display: inline-block;
  }
  .legend i.ink {
    background: var(--ink);
  }
</style>
