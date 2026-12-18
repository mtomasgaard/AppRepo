<!--
  The classic saturation-height QC plots, coloured by rock type:
  (a) Sw vs height above FWL with the fitted family of curves, (b) Sw vs the predictor on log-log
  axes with the fitted line, (c) predicted vs log Sw with the 1:1 line, (d) residual vs depth.
  Samples that do not calibrate the function (below the contact, unknown rock type) are grey.
-->
<script lang="ts">
  import * as Plot from '@observablehq/plot';
  import type { SatFitResult } from '$lib/api/types.saturation';
  import PlotFigure from '$lib/charts/PlotFigure.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { withAlpha } from '$lib/charts/colors';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import { chartTheme, categorical } from '$lib/charts/colors';
  import { PREDICTOR_LABEL, sdiff, su } from './units';

  let { fit, stale = false }: { fit: SatFitResult; stale?: boolean } = $props();

  interface Pt {
    well: string;
    rt: string;
    used: boolean;
    h: number;
    x: number;
    sw: number;
    pred: number;
    res: number;
    tvd: number;
  }
  const labelOf = $derived(new Map(fit.rockType.labels.map((l) => [l.code, l.name])));
  // rock types that have a group (fixed slot order = group order)
  const domain = $derived([...new Set(fit.groups.map((g) => g.label))]);
  const colorOf = $derived.by(() => {
    void ui.theme;
    const m = new Map<string, string>();
    domain.forEach((d, i) => m.set(d, categorical(i)));
    return m;
  });
  const rows = $derived.by<Pt[]>(() => {
    const p = fit.points;
    const out: Pt[] = [];
    for (let i = 0; i < p.sw.length; i++) {
      const sw = p.sw[i];
      if (!Number.isFinite(sw)) continue;
      const code = p.rockType[i];
      const rt = fit.rockType.by === 'all' ? (domain[0] ?? 'All') : (labelOf.get(code) ?? (code < 0 ? 'unknown' : String(code)));
      out.push({
        well: p.wells[p.well[i]],
        rt,
        used: p.used[i] === 1,
        h: p.height[i],
        x: p.x[i],
        sw,
        pred: p.swPredicted[i],
        res: p.swPredicted[i] - sw,
        tvd: p.tvdss[i],
      });
    }
    return out;
  });
  const used = $derived(rows.filter((r) => r.used));
  const unused = $derived(rows.filter((r) => !r.used));
  const hl = $derived(ui.highlightedWell);
  const hMax = $derived(Math.max(5, ...used.map((r) => r.h)));
  const hMin = $derived(-Math.min(30, hMax * 0.15));

  function fill(r: Pt) {
    return colorOf.get(r.rt) ?? chartTheme().other;
  }
  const legendItems = $derived(domain.map((d) => ({ label: d, color: colorOf.get(d) ?? '' })));

  // fitted families: one line per (group, curve label)
  const curveRows = $derived.by(() => {
    const out: { key: string; rt: string; sw: number; h: number; main: boolean }[] = [];
    for (const g of fit.groups) {
      if (!g.curves) continue;
      const nc = g.curves.labels.length;
      g.curves.sw.forEach((arr, j) => {
        const key = `${g.code}:${g.fluid}:${j}`;
        arr.forEach((sw, i) => {
          if (sw != null) out.push({ key, rt: g.label, sw, h: g.curves!.height[i], main: nc === 1 || j === Math.floor(nc / 2) });
        });
      });
    }
    return out;
  });
  const lineRows = $derived.by(() => {
    const out: { key: string; rt: string; x: number; sw: number }[] = [];
    for (const g of fit.groups)
      g.line?.x.forEach((x, i) => {
        const sw = g.line!.sw[i];
        if (x > 0 && sw > 0) out.push({ key: `${g.code}:${g.fluid}`, rt: g.label, x, sw });
      });
    return out;
  });
  const logRows = $derived(used.filter((r) => r.x > 0 && r.sw > 0));
  const curveNote = $derived(fit.groups.find((g) => g.curves)?.curves?.labels ?? []);

  /** label decades (and 2 / 5 within them) only, plain numbers */
  function logTick(d: number): string {
    const m = d / 10 ** Math.floor(Math.log10(d) + 1e-9);
    const r = Math.round(m * 100) / 100;
    return r === 1 || r === 2 || r === 5 ? String(Number(d.toPrecision(2))) : '';
  }
  const tipFmt = { x: false, y: false, fill: false, stroke: false } as const;
  function tipTitle(r: Pt) {
    return `${r.well} · ${r.rt}\nlog Sw ${su(r.sw)} · function ${su(r.pred)}\n${fmt.num(r.h)} m above FWL · ${fmt.num(r.tvd)} m TVDSS`;
  }
  const pLabel = $derived(PREDICTOR_LABEL[fit.predictor]);
  const resStats = $derived(fit.residuals.byWell.map((w) => ({ ...w })));
</script>

<div class="view-grid">
  <Card title="Sw against height above the FWL" subtitle="{fmt.int(used.length)} calibrating samples drawn (grey: not calibrating){fit.points.decimated ? ` · ${fmt.int(fit.points.nTotal)} in total` : ''}" {stale} class="span-6">
    <PlotFigure
      height={360}
      plot={(ctx) => ({
        marginTop: 22,
        x: { domain: [0, 1], label: 'Water saturation (v/v)', grid: true },
        y: { domain: [hMin, hMax * 1.04], label: 'Height above FWL (m)', grid: true },
        marks: [
          Plot.dot(unused, { x: 'sw', y: 'h', r: 1.4, fill: withAlpha(ctx.theme.ink3, 0.35), clip: true }),
          Plot.dot(used, { x: 'sw', y: 'h', r: 1.6, fill: (d: Pt) => fill(d), fillOpacity: 0.55, clip: true }),
          Plot.dot(used.filter((r) => r.well === hl), { x: 'sw', y: 'h', r: 2, fill: ctx.theme.highlight }),
          Plot.ruleY([0], { stroke: ctx.theme.ink, strokeWidth: 1 }),
          Plot.text([0], { x: 1, y: 0, text: () => 'FWL', textAnchor: 'end', dy: -6, fill: ctx.theme.ink2 }),
          Plot.line(curveRows.filter((c) => !c.main), { x: 'sw', y: 'h', z: 'key', stroke: (d: { rt: string }) => colorOf.get(d.rt), strokeWidth: 1.25, strokeOpacity: 0.7, clip: true }),
          Plot.line(curveRows.filter((c) => c.main), { x: 'sw', y: 'h', z: 'key', stroke: (d: { rt: string }) => colorOf.get(d.rt), strokeWidth: 2.5, clip: true }),
          Plot.tip(used, Plot.pointer({ x: 'sw', y: 'h', title: tipTitle, channels: {}, format: tipFmt })),
        ],
      })}
    />
    <div class="foot">
      <Legend items={legendItems} shape="dot" />
      {#if curveNote.length > 1}<span class="note">Curves: {curveNote.join(' · ')} (thick = middle)</span>{/if}
    </div>
    {#snippet table()}
      <DataTable
        rows={fit.residuals.byHeight.map((b) => ({ ...b, range: `${fmt.num(b.h0)} – ${fmt.num(b.h1)}` }))}
        rowKey="range"
        exportName="sw-residual-by-height"
        columns={[
          { key: 'range', label: 'Height above FWL', unit: 'm' },
          { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
          { key: 'bias', label: 'Bias', format: (v) => sdiff(v as number) },
          { key: 'rmse', label: 'RMSE', format: (v) => su(v as number) },
        ]}
      />
    {/snippet}
  </Card>

  <Card title="Sw against {fit.predictor === 'J' ? 'J' : fit.predictor === 'PC' ? 'Pc' : 'height'} (log-log)" subtitle="{fmt.int(logRows.length)} calibrating samples with Sw > 0; the line is the fitted function" {stale} class="span-6">
    <PlotFigure
      height={360}
      plot={(ctx) => ({
        marginTop: 22,
        x: { type: 'log', label: 'Water saturation (v/v)', grid: true, tickFormat: logTick, domain: [Math.max(0.01, Math.min(...logRows.map((r) => r.sw), 1) * 0.9), 1.05] },
        y: { type: 'log', label: pLabel, grid: true, tickFormat: logTick },
        marks: [
          Plot.dot(logRows, { x: 'sw', y: 'x', r: 1.6, fill: (d: Pt) => fill(d), fillOpacity: 0.55, clip: true }),
          Plot.line(lineRows, { x: 'sw', y: 'x', z: 'key', stroke: (d: { rt: string }) => colorOf.get(d.rt), strokeWidth: 2.5, clip: true }),
          Plot.tip(logRows, Plot.pointer({ x: 'sw', y: 'x', title: (r: Pt) => `${tipTitle(r)}\n${fit.predictor} = ${fmt.num(r.x)}`, format: tipFmt })),
        ],
      })}
    />
    <div class="foot"><Legend items={legendItems} shape="dot" /></div>
    {#snippet table()}
      <DataTable
        rows={fit.groups.map((g) => ({ key: `${g.code}:${g.fluid}`, label: g.label, fluid: g.fluid, n: g.n, r2Log: g.r2Log, rmse: g.stats.rmse }))}
        rowKey="key"
        exportName="fit-loglog"
        columns={[
          { key: 'label', label: 'Rock type' },
          { key: 'fluid', label: 'Leg' },
          { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
          { key: 'r2Log', label: 'r² of the log-log line', format: (v) => (v == null ? '–' : (v as number).toFixed(3)) },
          { key: 'rmse', label: 'Sw RMSE', format: (v) => su(v as number) },
        ]}
      />
    {/snippet}
  </Card>

  <Card title="Predicted against log Sw" subtitle="1:1 line; n = {fmt.int(fit.overall.n)}, RMSE {su(fit.overall.rmse)}" {stale} class="span-6">
    <PlotFigure
      height={320}
      plot={(ctx) => ({
        marginTop: 22,
        x: { domain: [0, 1], label: 'Log Sw (v/v)', grid: true },
        y: { domain: [0, 1], label: 'Function Sw (v/v)', grid: true },
        marks: [
          Plot.line([[0, 0], [1, 1]], { stroke: ctx.theme.ink2, strokeWidth: 1 }),
          Plot.dot(used, { x: 'sw', y: 'pred', r: 1.6, fill: (d: Pt) => fill(d), fillOpacity: 0.55 }),
          Plot.dot(used.filter((r) => r.well === hl), { x: 'sw', y: 'pred', r: 2, fill: ctx.theme.highlight }),
          Plot.tip(used, Plot.pointer({ x: 'sw', y: 'pred', title: tipTitle, format: tipFmt })),
        ],
      })}
    />
  </Card>

  <Card title="Residual against depth" subtitle="Function − log Sw, calibrating samples; per-well numbers in the table" {stale} class="span-6">
    <PlotFigure
      height={320}
      plot={(ctx) => ({
        marginTop: 22,
        x: { label: 'Residual, predicted − log (v/v)', grid: true, domain: [-0.5, 0.5] },
        y: { reverse: true, label: 'TVDSS (m)', grid: true },
        marks: [
          Plot.ruleX([0], { stroke: ctx.theme.ink, strokeWidth: 1 }),
          Plot.dot(used, { x: 'res', y: 'tvd', r: 1.6, fill: (d: Pt) => fill(d), fillOpacity: 0.55, clip: true }),
          Plot.dot(used.filter((r) => r.well === hl), { x: 'res', y: 'tvd', r: 2, fill: ctx.theme.highlight, clip: true }),
          Plot.tip(used, Plot.pointer({ x: 'res', y: 'tvd', title: tipTitle, format: tipFmt })),
        ],
      })}
    />
    {#snippet table()}
      <DataTable
        rows={resStats}
        rowKey="well"
        exportName="sw-residual-by-well"
        onrowclick={(r) => (ui.highlightedWell = r.well)}
        selectedKey={hl}
        columns={[
          { key: 'well', label: 'Well' },
          { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
          { key: 'bias', label: 'Bias', format: (v) => sdiff(v as number) },
          { key: 'rmse', label: 'RMSE', format: (v) => su(v as number) },
          { key: 'hcLog', label: 'HC thickness, log', unit: 'm', format: (v) => fmt.num(v as number) },
          { key: 'hcPredicted', label: 'HC thickness, function', unit: 'm', format: (v) => fmt.num(v as number) },
          { key: 'hcpvRatio', label: 'Ratio', format: (v) => (v == null ? '–' : (v as number).toFixed(3)) },
        ]}
      />
    {/snippet}
  </Card>
</div>

<style>
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    align-items: center;
    margin-top: 6px;
  }
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
</style>
