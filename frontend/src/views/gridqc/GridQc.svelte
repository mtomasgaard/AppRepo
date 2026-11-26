<!--
  Grid QC with a grid loaded: property <-> curve pair, zones and population toggles, then
  the QC loop raw logs -> blocked wells -> grid property, per zone:
  distribution comparison, statistics table, blocked-vs-grid at the wells, vertical profiles,
  per-well blocking table and a compact layer preview.
-->
<script lang="ts">
  import type {
    GridBlockedWells,
    GridCompare,
    GridCompareContinuous,
    GridCompareDiscrete,
    GridLayer,
    GridSummary,
    GridVerticalProfile,
  } from '$lib/api/types.grid';
  import type { VerticalTrendContinuousResult, VerticalTrendDiscreteResult, VerticalTrendResult } from '$lib/api/types.stats';
  import { createQuery } from '$lib/api/query.svelte';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { zoneColor, zoneColorByCode } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import Select from '$lib/ui/Select.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Legend from '$lib/ui/Legend.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Button from '$lib/ui/Button.svelte';
  import { createMultiQuery } from './multiQuery.svelte';
  import {
    qc,
    POPS,
    POP_LABEL,
    POP_SHORT,
    POP_NOTE,
    popColor,
    pairStats,
    finite,
    signed,
    fmtDelta,
    withoutZones,
    deltaFill,
    type XPoint,
    type Pop,
  } from './qc.svelte';
  import GridHeader from './GridHeader.svelte';
  import DistributionChart from './DistributionChart.svelte';
  import BlockedCrossplot from './BlockedCrossplot.svelte';
  import SummaryTable from './SummaryTable.svelte';
  import VerticalProfile from './VerticalProfile.svelte';
  import ProportionBars from './ProportionBars.svelte';
  import AgreementMatrix from './AgreementMatrix.svelte';
  import VerticalProportions from './VerticalProportions.svelte';
  import LayerPreview from './LayerPreview.svelte';

  interface Props {
    grid: GridSummary;
  }
  let { grid }: Props = $props();

  const s = $derived(project.summary!);

  // ------------------------------------------------------------ pair selection
  const gridKey = $derived(`${grid.name}|${grid.files.geometry}|${grid.properties.map((p) => p.name).join(',')}`);
  const curvesOfKind = (kind: 'continuous' | 'discrete') => s.curves.filter((c) => c.kind === kind).map((c) => c.name);
  function defaultCurve(propName: string): string | null {
    const p = grid.properties.find((pp) => pp.name === propName);
    if (!p) return null;
    if (p.curve && project.curve(p.curve)) return p.curve;
    return curvesOfKind(p.kind)[0] ?? null;
  }
  // reset the pair when the grid changes or the selection does not exist in it
  $effect.pre(() => {
    const key = gridKey;
    const ok = qc.gridKey === key && grid.properties.some((p) => p.name === qc.property);
    if (ok) return;
    const linked = grid.properties.find((p) => p.curve && project.curve(p.curve));
    qc.property = (linked ?? grid.properties[0])?.name ?? null;
    qc.curve = qc.property ? defaultCurve(qc.property) : null;
    qc.layerK = null;
    qc.gridKey = key;
  });
  const prop = $derived(grid.properties.find((p) => p.name === qc.property) ?? null);
  const discrete = $derived(prop?.kind === 'discrete');
  const curveName = $derived(qc.curve && project.curve(qc.curve)?.kind === prop?.kind ? qc.curve : null);
  const curveInfo = $derived(curveName ? project.curve(curveName) : undefined);
  const logScale = $derived(!discrete && curveInfo?.scale === 'log');

  const propOptions = $derived(
    grid.properties.map((p) => ({ value: p.name, label: p.curve ? `${p.name} ↔ ${p.curve}` : `${p.name} (not linked)` })),
  );
  const curveOptions = $derived(
    prop
      ? curvesOfKind(prop.kind).map((c) => ({ value: c, label: c === prop.curve ? `${c} · linked` : c }))
      : [],
  );
  function onProperty(v: string) {
    qc.property = v;
    qc.curve = defaultCurve(v);
  }

  // ------------------------------------------------------------ zones
  const zoned = $derived(grid.zones.length > 0);
  const gridZoneNames = $derived(grid.zones.map((z) => z.name));
  const selZones = $derived(
    zoned ? gridZoneNames.filter((z) => filter.zones === null || filter.activeZones.includes(z)) : [],
  );
  const zoneBlocked = $derived(zoned && selZones.length === 0);
  const selZoneInfo = $derived(grid.zones.filter((z) => selZones.includes(z.name)));
  /** Write the grid-zone choice back to the global filter (non-grid zones keep their state). */
  function setZones(v: string[]) {
    const all = s.zones.map((z) => z.name);
    const base = filter.zones ?? all;
    const gz = new Set(gridZoneNames);
    const keep = new Set([...base.filter((z) => !gz.has(z)), ...v]);
    filter.zones = all.filter((z) => keep.has(z));
  }

  // ------------------------------------------------------------ queries
  const ready = $derived(!!prop && !!curveName && !zoneBlocked);
  const base = $derived(filter.value);
  const cmpFilter = $derived(zoned ? { ...base, zones: selZones } : withoutZones(base));

  const cmp = createQuery<GridCompare>(
    () => ready && { method: 'grid_compare', params: { property: prop!.name, curve: curveName, filter: cmpFilter, bins: 40 } },
    { debounceMs: 250 },
  );
  const perZone = createMultiQuery<GridCompare>(
    () =>
      ready &&
      selZones.length > 1 &&
      selZones.map((z) => ({
        method: 'grid_compare',
        params: { property: prop!.name, curve: curveName, filter: { ...base, zones: [z] }, bins: 5 },
      })),
    { debounceMs: 300 },
  );
  const bw = createQuery<GridBlockedWells>(
    () => ready && { method: 'grid_blocked_wells', params: { curves: [curveName], filter: withoutZones(base) } },
    { debounceMs: 250 },
  );
  const profiles = createMultiQuery<GridVerticalProfile>(
    () =>
      !!prop &&
      !zoneBlocked &&
      (zoned
        ? selZones.map((z) => ({ method: 'grid_vertical_profile', params: { property: prop!.name, zone: z, filter: withoutZones(base) } }))
        : [{ method: 'grid_vertical_profile', params: { property: prop!.name, filter: withoutZones(base) } }]),
    { debounceMs: 250 },
  );
  const trends = createMultiQuery<VerticalTrendResult | null>(
    () =>
      ready &&
      zoned &&
      project.has('vertical_trend') &&
      selZoneInfo.map((z) => ({
        method: 'vertical_trend',
        params: { curve: curveName, zone: z.name, filter: withoutZones(base), nLayers: Math.min(200, z.k1 - z.k0 + 1) },
      })),
    { debounceMs: 300, settle: true },
  );

  // ------------------------------------------------------------ blocked cells -> points, wells
  const zoneName = (code: number) => s.zones.find((z) => z.code === code)?.name ?? 'no zone';
  const selCodes = $derived(new Set(selZoneInfo.map((z) => z.code).filter((c): c is number => c !== null)));
  const anyUnmapped = $derived(selZoneInfo.some((z) => z.code === null));
  /** indices of blocked cells inside the selected grid zones */
  const cellIdx = $derived.by(() => {
    const d = bw.data;
    if (!d) return [];
    const out: number[] = [];
    const gz = d.cells.gridZone;
    for (let c = 0; c < d.nCells; c++) {
      if (zoned && !(selCodes.has(gz[c]) || (anyUnmapped && gz[c] < 0))) continue;
      out.push(c);
    }
    return out;
  });
  const pairArrays = $derived.by(() => {
    const d = bw.data;
    if (!d || !curveName || !prop) return null;
    const lx = d.logs[curveName], gy = d.grid[prop.name];
    return lx && gy ? { lx, gy } : null;
  });
  const pairIdx = $derived(
    pairArrays ? cellIdx.filter((c) => Number.isFinite(pairArrays.lx[c]) && Number.isFinite(pairArrays.gy[c])) : [],
  );
  const points = $derived.by<XPoint[]>(() => {
    const d = bw.data;
    if (!d || !pairArrays) return [];
    return pairIdx.map((c) => ({
      x: pairArrays.lx[c],
      y: pairArrays.gy[c],
      well: d.wells[d.cells.well[c]],
      i: d.cells.i[c],
      j: d.cells.j[c],
      k: d.cells.k[c],
      zone: d.cells.gridZone[c],
      zoneName: zoneName(d.cells.gridZone[c]),
      md: d.cells.md[c],
    }));
  });
  const pstats = $derived(pairArrays ? pairStats(pairArrays.lx, pairArrays.gy, pairIdx) : null);
  const discreteAgree = $derived.by(() => {
    if (!discrete || !pairArrays) return null;
    let n = 0;
    for (const c of pairIdx) if (Math.round(pairArrays.lx[c]) === Math.round(pairArrays.gy[c])) n++;
    return pairIdx.length ? n / pairIdx.length : null;
  });

  interface WellRow {
    well: string;
    samples: number;
    cells: number;
    zoneAgree: number | null;
    logMean: number | null;
    gridMean: number | null;
    diff: number | null;
    codeAgree: number | null;
  }
  const wellRows = $derived.by<WellRow[]>(() => {
    const d = bw.data;
    if (!d) return [];
    const acc = new Map<number, { samples: number; cells: number; zN: number; zA: number; lS: number; gS: number; pN: number; cA: number }>();
    for (const c of cellIdx) {
      const w = d.cells.well[c];
      let a = acc.get(w);
      if (!a) acc.set(w, (a = { samples: 0, cells: 0, zN: 0, zA: 0, lS: 0, gS: 0, pN: 0, cA: 0 }));
      a.samples += d.cells.nSamples[c];
      a.cells++;
      const lz = d.cells.logZone[c], gz = d.cells.gridZone[c];
      if (lz >= 0 && gz >= 0) {
        a.zN++;
        if (lz === gz) a.zA++;
      }
      if (pairArrays && Number.isFinite(pairArrays.lx[c]) && Number.isFinite(pairArrays.gy[c])) {
        a.pN++;
        a.lS += pairArrays.lx[c];
        a.gS += pairArrays.gy[c];
        if (Math.round(pairArrays.lx[c]) === Math.round(pairArrays.gy[c])) a.cA++;
      }
    }
    return [...acc.entries()].map(([w, a]) => {
      const lm = a.pN ? a.lS / a.pN : null, gm = a.pN ? a.gS / a.pN : null;
      return {
        well: d.wells[w],
        samples: a.samples,
        cells: a.cells,
        zoneAgree: a.zN ? a.zA / a.zN : null,
        logMean: discrete ? null : lm,
        gridMean: discrete ? null : gm,
        diff: !discrete && finite(lm) && finite(gm) ? gm - lm : null,
        codeAgree: discrete && a.pN ? a.cA / a.pN : null,
      };
    });
  });
  /** wells in the filter that carry the curve but have no blocked cell in the selected zones */
  const wellsOutside = $derived.by(() => {
    if (!bw.data || !curveName) return [];
    const inGrid = new Set(wellRows.map((r) => r.well));
    return filter.activeWells.filter((w) => !inGrid.has(w) && (project.well(w)?.curves.includes(curveName) ?? false));
  });
  const wellPositions = $derived.by(() => {
    const d = bw.data;
    if (!d) return [];
    const acc = new Map<number, { x: number; y: number; n: number }>();
    for (const c of cellIdx) {
      const w = d.cells.well[c];
      const a = acc.get(w) ?? { x: 0, y: 0, n: 0 };
      a.x += d.cells.x[c];
      a.y += d.cells.y[c];
      a.n++;
      acc.set(w, a);
    }
    return [...acc.entries()].map(([w, a]) => ({ name: d.wells[w], x: a.x / a.n, y: a.y / a.n }));
  });

  // ------------------------------------------------------------ summary groups
  const groups = $derived.by(() => {
    const c = cmp.data;
    if (!c) return [];
    const out: { zone: string; total: boolean; cmp: GridCompare }[] = [];
    const pz = perZone.data;
    if (selZones.length > 1 && pz && pz.length === selZones.length && pz[0]?.kind === c.kind) {
      selZones.forEach((z, i) => out.push({ zone: z, total: false, cmp: pz[i] }));
      out.push({ zone: 'All selected zones', total: true, cmp: c });
    } else {
      out.push({ zone: selZones.length === 1 ? selZones[0] : 'All layers', total: selZones.length !== 1, cmp: c });
    }
    return out;
  });

  // ------------------------------------------------------------ vertical: shared x domain
  const vDomain = $derived.by<[number, number]>(() => {
    let lo = Infinity, hi = -Infinity;
    const take = (v: number | null | undefined) => {
      if (!finite(v) || (logScale && v <= 0)) return;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    };
    for (const p of profiles.data ?? []) {
      p.p10?.forEach(take);
      p.p90?.forEach(take);
      p.blocked?.mean?.forEach(take);
    }
    for (const t of trends.data ?? []) if (t && t.kind === 'continuous') t.mean.forEach(take);
    if (!Number.isFinite(lo)) return logScale ? [0.1, 1000] : [0, 1];
    if (logScale) return [lo / 1.2, hi * 1.2];
    const pad = (hi - lo) * 0.05 || 0.5;
    return [lo - pad, hi + pad];
  });
  const vHeight = $derived(Math.max(260, Math.min(380, 140 + 4 * Math.max(...selZoneInfo.map((z) => z.k1 - z.k0 + 1), 30))));
  const trendFor = (i: number) => trends.data?.[i] ?? null;
  const trendErr = (i: number) => trends.itemErrors[i]?.message ?? null;

  // ------------------------------------------------------------ layer preview
  const kSpan = $derived.by<[number, number]>(() => {
    if (selZoneInfo.length) return [Math.min(...selZoneInfo.map((z) => z.k0)), Math.max(...selZoneInfo.map((z) => z.k1))];
    return [1, grid.dimensions[2]];
  });
  const layerK = $derived(
    qc.layerK !== null && qc.layerK >= kSpan[0] && qc.layerK <= kSpan[1]
      ? qc.layerK
      : Math.round((kSpan[0] + (selZoneInfo[0]?.k1 ?? kSpan[1])) / 2),
  );
  let layerZoneSel = $state<string | null>(null);
  const layerZone = $derived(layerZoneSel && selZones.includes(layerZoneSel) ? layerZoneSel : (selZones[0] ?? null));
  const layerQ = createQuery<GridLayer>(
    () =>
      !!prop &&
      !zoneBlocked && {
        method: 'grid_layer',
        params:
          qc.layerMode === 'zone' && layerZone
            ? { property: prop.name, zone: layerZone }
            : qc.layerMode === 'zone'
              ? { property: prop.name, kRange: kSpan }
              : { property: prop.name, k: layerK },
      },
    { debounceMs: 150 },
  );
  const zoneOfK = (k: number) => grid.zones.find((z) => k >= z.k0 && k <= z.k1)?.name ?? null;

  // ------------------------------------------------------------ table twins
  const cc = $derived(cmp.data?.kind === 'continuous' ? (cmp.data as GridCompareContinuous) : null);
  const cd = $derived(cmp.data?.kind === 'discrete' ? (cmp.data as GridCompareDiscrete) : null);
  const binRows = $derived(
    cc
      ? cc.edges.slice(0, -1).map((e, i) => ({
          bin: i + 1,
          lo: e,
          hi: cc.edges[i + 1],
          logs: cc.populations.logs.fraction[i],
          blocked: cc.populations.blocked.fraction[i],
          grid: cc.populations.grid.fraction[i],
          cdfLogs: cc.populations.logs.cdf[i + 1],
          cdfBlocked: cc.populations.blocked.cdf[i + 1],
          cdfGrid: cc.populations.grid.cdf[i + 1],
        }))
      : [],
  );
  const pct = (v: unknown) => fmt.pct(v as number);
  const num = (v: unknown) => fmt.num(v as number);
  const profileRows = $derived.by(() => {
    const out: Record<string, unknown>[] = [];
    (profiles.data ?? []).forEach((p, zi) => {
      const t = trendFor(zi);
      const tc = t && t.kind === 'continuous' ? (t as VerticalTrendContinuousResult) : null;
      for (let i = 0; i < p.k.length; i++) {
        const f = (i + 0.5) / p.k.length;
        const j = tc ? Math.min(tc.mean.length - 1, Math.floor(f * tc.mean.length)) : -1;
        out.push({
          key: `${p.kRange[0]}-${i}`,
          zone: p.zone[i] ?? '',
          k: p.k[i],
          pos: f,
          n: p.n[i],
          mean: p.mean?.[i],
          p10: p.p10?.[i],
          p90: p.p90?.[i],
          bn: p.blocked?.n[i] ?? null,
          bmean: p.blocked?.mean?.[i],
          wmean: tc && j >= 0 ? tc.mean[j] : null,
        });
      }
    });
    return out;
  });

  // ------------------------------------------------------------ misc
  const loc = $derived(cmp.data?.location);
  const meanDelta = (a: Pop, b: Pop) => {
    if (!cc) return null;
    const x = cc.populations[a].stats, y = cc.populations[b].stats;
    return x.n && y.n && finite(x.mean) && finite(y.mean) ? x.mean - y.mean : null;
  };
  const dUp = $derived(meanDelta('blocked', 'logs'));
  const dMod = $derived(meanDelta('grid', 'blocked'));
  const dScale = $derived(cc?.populations.logs.stats.std ?? cc?.populations.grid.stats.std ?? null);
  const unit = $derived(curveInfo?.unit ?? '');
  const legendItems = $derived(
    POPS.filter((p) => qc.show[p]).map((p) => {
      const n = cc ? cc.populations[p].stats.n : cd ? cd.populations[p].n : null;
      return { label: POP_LABEL[p], color: popColor(p), hint: n === null ? undefined : `n ${fmt.compact(n)}` };
    }),
  );
  const emptyPops = $derived(
    POPS.filter((p) => (cc ? cc.populations[p].stats.n === 0 : cd ? cd.populations[p].n === 0 : false)),
  );
  const zoneLegend = $derived(selZoneInfo.map((z) => ({ label: z.name, color: zoneColor(z.code === null ? null : z.name) })));
</script>

<div class="view-page">
  <GridHeader {grid} />

  <div class="controls" role="toolbar" aria-label="Grid QC controls">
    <Select label="Grid property" bind:value={() => qc.property ?? '', onProperty} options={propOptions} width="270px" />
    <Select
      label="Compared with log"
      bind:value={() => curveName ?? '', (v) => (qc.curve = v)}
      options={curveOptions.length ? curveOptions : [{ value: '', label: 'no curve of this kind' }]}
      disabled={!curveOptions.length}
      width="262px"
    />
    {#if zoned}
      <div class="ctl">
        <MultiSelect
          label="Zones"
          noun="grid zones"
          items={grid.zones.map((z) => ({ value: z.name, color: zoneColor(z.code === null ? null : z.name), hint: `K ${z.k0}–${z.k1}` }))}
          value={selZones}
          onchange={setZones}
          width="220px"
        />
      </div>
    {/if}
    <div class="ctl pops" role="group" aria-label="Populations shown">
      <span class="ctl-l">Show</span>
      {#each POPS as p (p)}
        <button
          type="button"
          class="pop"
          class:off={!qc.show[p]}
          aria-pressed={qc.show[p]}
          title={POP_NOTE[p]}
          onclick={() => (qc.show[p] = !qc.show[p])}
        >
          <span class="pk" style:background={popColor(p)}></span>{POP_SHORT[p]}
        </button>
      {/each}
    </div>
  </div>

  {#if !prop}
    <EmptyState title="The grid has no properties" message="Load the grid again with at least one property to compare with the logs." icon="layers" />
  {:else if !curveName}
    <EmptyState
      title="No {prop.kind} log curve to compare {prop.name} with"
      message="The project has no {prop.kind} curve. Choose another property, or load the grid with a property that models one of the project's curves."
    />
  {:else if zoneBlocked}
    <EmptyState title="The zone filter excludes every grid zone" message="The grid covers {gridZoneNames.join(', ')} – select at least one of them to compare." icon="filter">
      <Button variant="primary" onclick={() => setZones(gridZoneNames)}>Select the grid zones</Button>
    </EmptyState>
  {:else}
    <div class="view-grid">
      <!-- ============ distribution comparison -->
      <div class={discrete ? 'span-7' : 'span-8'}>
        <Card
          title={discrete ? `${curveName} proportions: logs, blocked wells and grid` : `Distribution of ${curveName}: logs, blocked wells and grid`}
          subtitle={selZones.length ? `${selZones.join(', ')} · shared bins · logs weighted by sample length, blocked and grid one count per cell` : 'all layers · shared bins'}
          stale={cmp.stale}
        >
          {#snippet actions()}
            {#if !discrete}
              <Segmented
                label="Distribution display"
                bind:value={qc.mode}
                size="sm"
                options={[{ value: 'hist', label: 'Histogram' }, { value: 'cdf', label: 'CDF' }]}
              />
            {/if}
          {/snippet}
          {#snippet table()}
            {#if cc}
              <DataTable
                rows={binRows}
                rowKey="bin"
                maxHeight="320px"
                dense
                exportName="grid-qc-histogram-{prop.name}"
                columns={[
                  { key: 'lo', label: 'From', unit, format: num },
                  { key: 'hi', label: 'To', unit, format: num },
                  { key: 'logs', label: 'Logs', format: pct },
                  { key: 'blocked', label: 'Blocked', format: pct },
                  { key: 'grid', label: 'Grid', format: pct },
                  { key: 'cdfLogs', label: 'Logs CDF', format: pct },
                  { key: 'cdfBlocked', label: 'Blocked CDF', format: pct },
                  { key: 'cdfGrid', label: 'Grid CDF', format: pct },
                ]}
              />
            {:else if cd}
              <DataTable
                rows={cd.codes.map((c, i) => ({ code: c.code, name: c.name, logs: cd.populations.logs.fraction[i], blocked: cd.populations.blocked.fraction[i], grid: cd.populations.grid.fraction[i] }))}
                rowKey="code"
                exportName="grid-qc-proportions-{prop.name}"
                columns={[
                  { key: 'code', label: 'Code' },
                  { key: 'name', label: 'Name' },
                  { key: 'logs', label: 'Logs', format: pct },
                  { key: 'blocked', label: 'Blocked', format: pct },
                  { key: 'grid', label: 'Grid', format: pct },
                ]}
              />
            {/if}
          {/snippet}
          <div class="chart-head">
            <Legend items={legendItems} shape={discrete ? 'rect' : 'line'} />
            {#if cc}
              <span class="deltas">
                <span class="delta" style:background={deltaFill(dUp, dScale)} title="Mean of the blocked cells minus the mean of the raw log samples: what upscaling changed">
                  Upscaling <span class="muted">Blocked − Logs</span> <b class="num">{signed(dUp, fmtDelta)}</b>
                </span>
                <span class="delta" style:background={deltaFill(dMod, dScale)} title="Mean of all grid cells minus the mean of the blocked cells: what the property model did between and away from the wells">
                  Modelling <span class="muted">Grid − Blocked</span> <b class="num">{signed(dMod, fmtDelta)}</b>
                </span>
              </span>
            {/if}
          </div>
          <div class="plotbox">
            {#if cmp.error}
              <ErrorNotice error={cmp.error} onretry={cmp.refetch} />
            {:else if cc}
              <DistributionChart data={cc} show={qc.show} mode={qc.mode} curve={curveInfo} height={300} />
            {:else if cd}
              <ProportionBars data={cd} show={qc.show} />
            {:else}
              <div class="ph" style:height="300px"></div>
            {/if}
            <LoadingVeil show={cmp.loading && !cmp.data} label="Comparing logs, blocked wells and grid" />
          </div>
          {#if cmp.data}
            <p class="note">
              {#if emptyPops.length}<span class="warn">No {emptyPops.map((p) => POP_SHORT[p].toLowerCase()).join(' or ')} values in this selection.</span>{/if}
              Blocking located {fmt.int(loc?.nActive)} of {fmt.int(loc?.nSamples)} filtered {qc.curve ?? ""} samples in active cells{loc && loc.nOutside ? `, ${fmt.int(loc.nOutside)} outside the grid` : ''}{loc && loc.nInactive ? `, ${fmt.int(loc.nInactive)} in inactive cells` : ''}{loc && loc.nNoCoordinates ? `, ${fmt.int(loc.nNoCoordinates)} without coordinates` : ''}.
              {#each cmp.data.notes as n (n)}<span> {n}</span>{/each}
            </p>
          {/if}
        </Card>
      </div>

      <!-- ============ blocked vs grid at the wells -->
      <div class={discrete ? 'span-5' : 'span-4'}>
        <Card
          title={discrete ? 'Blocked vs grid code at the wells' : 'Blocked vs grid at the wells'}
          subtitle={discrete
            ? `agreement ${fmt.pct(discreteAgree)} of ${fmt.plural(pairIdx.length, 'cell')}`
            : `n ${fmt.int(pstats?.n)} cells · r ${pstats?.r == null ? '–' : pstats.r.toFixed(2)} · bias ${signed(pstats?.bias, fmtDelta)}${unit ? ' ' + unit : ''}`}
          stale={bw.stale || cmp.stale}
        >
          {#snippet table()}
            <DataTable
              rows={points.map((p, n) => ({ ...p, key: n, diff: p.y - p.x }))}
              rowKey="key"
              maxHeight="320px"
              dense
              exportName="grid-qc-blocked-vs-grid-{prop.name}"
              selectedKey={null}
              onrowclick={(r) => (ui.highlightedWell = ui.highlightedWell === r.well ? null : r.well)}
              columns={[
                { key: 'well', label: 'Well' },
                { key: 'i', label: 'I' },
                { key: 'j', label: 'J' },
                { key: 'k', label: 'K' },
                { key: 'zoneName', label: 'Zone', swatch: (r) => zoneColorByCode(r.zone) },
                { key: 'x', label: `Blocked ${curveName}`, unit, format: num },
                { key: 'y', label: `Grid ${prop.name}`, unit, format: num },
                { key: 'diff', label: 'Grid − blocked', format: num },
              ]}
            />
          {/snippet}
          <div class="plotbox">
            {#if bw.error}
              <ErrorNotice error={bw.error} onretry={bw.refetch} />
            {:else if discrete && cd}
              <AgreementMatrix data={cd} />
            {:else if bw.data && points.length === 0}
              <EmptyState compact title="No blocked cells with both values" message="No well with {curveName} penetrates active cells of the selected zones with a {prop.name} value." />
            {:else if bw.data}
              <BlockedCrossplot {points} curve={curveInfo} {curveName} property={prop.name} log={logScale} height={316} />
              <div class="zl"><Legend items={zoneLegend} shape="dot" /></div>
            {:else}
              <div class="ph" style:height="316px"></div>
            {/if}
            <LoadingVeil show={(bw.loading && !bw.data) || (discrete && cmp.loading && !cmp.data)} label="Blocking wells" />
          </div>
        </Card>
      </div>

      <!-- ============ summary table -->
      <div class="span-12">
        <Card
          title="Statistics by zone"
          subtitle="n, mean, spread and percentiles of each population · Δ = difference to the population before it in the chain"
          stale={cmp.stale || perZone.stale}
        >
          <div class="plotbox">
            {#if perZone.error}<ErrorNotice error={perZone.error} onretry={perZone.refetch} />{/if}
            {#if groups.length}
              <SummaryTable {groups} curve={curveInfo} />
            {:else}
              <div class="ph" style:height="120px"></div>
            {/if}
            <LoadingVeil show={(cmp.loading && !cmp.data) || (perZone.loading && !perZone.data && selZones.length > 1)} label="Computing zone statistics" />
          </div>
        </Card>
      </div>

      <!-- ============ vertical profiles -->
      <div class="span-12">
        <Card
          title={discrete ? `Vertical proportions of ${curveName}: wells, blocked cells and grid` : `Vertical profile of ${prop.name} against the wells' ${curveName} trend`}
          subtitle={discrete
            ? 'per zone, top at the top · wells: samples positioned proportionally between zone top and base · blocked / grid: per grid layer'
            : 'per zone, top at the top · grid layer mean with P10–P90 band · blocked cells per layer (all wells) · wells: proportional position in the zone, one bin per grid layer'}
          stale={profiles.stale || trends.stale}
        >
          {#snippet table()}
            <DataTable
              rows={profileRows}
              rowKey="key"
              maxHeight="360px"
              dense
              exportName="grid-qc-vertical-{prop.name}"
              columns={discrete
                ? [
                    { key: 'zone', label: 'Zone' },
                    { key: 'k', label: 'K' },
                    { key: 'n', label: 'Grid cells' },
                    { key: 'bn', label: 'Blocked cells' },
                  ]
                : [
                    { key: 'zone', label: 'Zone' },
                    { key: 'k', label: 'K' },
                    { key: 'pos', label: 'Position', format: (v) => fmt.fixed(v as number, 3), title: '0 = zone top, 1 = zone base' },
                    { key: 'n', label: 'Grid cells' },
                    { key: 'mean', label: 'Grid mean', unit, format: num },
                    { key: 'p10', label: 'Grid P10', unit, format: num },
                    { key: 'p90', label: 'Grid P90', unit, format: num },
                    { key: 'bn', label: 'Blocked cells' },
                    { key: 'bmean', label: 'Blocked mean', unit, format: num },
                    { key: 'wmean', label: 'Wells mean', unit, format: num },
                  ]}
            />
          {/snippet}
          {#if !discrete}
            <div class="chart-head">
              <Legend
                shape="line"
                items={[
                  { label: 'Wells trend (logs)', color: popColor('logs') },
                  { label: 'Blocked cells per layer', color: popColor('blocked') },
                  { label: 'Grid layer mean, P10–P90 band', color: popColor('grid') },
                ]}
              />
            </div>
          {/if}
          <div class="plotbox">
            {#if profiles.error}
              <ErrorNotice error={profiles.error} onretry={profiles.refetch} />
            {:else if profiles.data}
              <div class="multiples" style:grid-template-columns="repeat({Math.max(2, Math.min(profiles.data.length, discrete ? 3 : 4))}, minmax(0, 1fr))">
                {#each profiles.data as p, i (p.kRange.join('-'))}
                  <div class="multiple">
                    {#if discrete}
                      <VerticalProportions
                        zone={selZones[i] ?? 'All layers'}
                        curve={curveName}
                        profile={p}
                        trend={trendFor(i)?.kind === 'discrete' ? (trendFor(i) as VerticalTrendDiscreteResult) : null}
                        height={vHeight}
                      />
                    {:else}
                      <VerticalProfile
                        zone={selZones[i] ?? 'All layers'}
                        profile={p}
                        trend={trendFor(i)?.kind === 'continuous' ? (trendFor(i) as VerticalTrendContinuousResult) : null}
                        curve={curveInfo}
                        domain={vDomain}
                        log={logScale}
                        height={vHeight}
                        showYLabels={i % 4 === 0}
                      />
                    {/if}
                    {#if trendErr(i)}
                      <p class="note center">Wells trend: {trendErr(i)}</p>
                    {:else if trendFor(i)}
                      {@const tr = trendFor(i)!}
                      <p class="note center">
                        wells: {fmt.plural(tr.wells.length, 'well')}, {fmt.int(tr.nSamples)} samples{tr.nWellsExcluded ? ` · ${fmt.plural(tr.nWellsExcluded, 'well')} without a low-angle top-to-base crossing left out` : ''}
                      </p>
                    {:else if !zoned}
                      <p class="note center">Un-zoned grid: no wells trend (needs a zone)</p>
                    {/if}
                  </div>
                {/each}
              </div>
            {:else}
              <div class="ph" style:height="{vHeight}px"></div>
            {/if}
            <LoadingVeil show={profiles.loading && !profiles.data} label="Reading layer statistics" />
          </div>
        </Card>
      </div>

      <!-- ============ blocked wells table -->
      <div class="span-8">
        <Card
          title="Blocked wells"
          subtitle="Per well in the selected zones · means over cells with both values · click a row to highlight the well"
          stale={bw.stale}
        >
          <div class="plotbox">
            {#if bw.error}
              <ErrorNotice error={bw.error} onretry={bw.refetch} />
            {:else if bw.data}
              <DataTable
                rows={wellRows}
                rowKey="well"
                maxHeight="330px"
                selectedKey={ui.highlightedWell}
                onrowclick={(r) => (ui.highlightedWell = ui.highlightedWell === r.well ? null : r.well)}
                exportName="grid-qc-blocked-wells-{prop.name}"
                initialSort={{ key: 'cells', dir: 'desc' }}
                columns={[
                  { key: 'well', label: 'Well' },
                  { key: 'samples', label: 'Samples', format: (v) => fmt.int(v as number), title: 'Filtered log samples located in active cells of the selected zones' },
                  { key: 'cells', label: 'Cells', format: (v) => fmt.int(v as number), title: 'Grid cells the well penetrates in the selected zones' },
                  { key: 'zoneAgree', label: 'Zone match', format: pct, title: "Cells where the well's zone log (majority in the cell) equals the grid zone of the cell's layer" },
                  ...(discrete
                    ? [{ key: 'codeAgree', label: `${curveName} = ${prop.name}`, format: pct, title: 'Cells whose blocked code equals the grid code' }]
                    : [
                        { key: 'logMean', label: `Blocked ${curveName}`, unit, format: num, title: 'Mean of the blocked log over cells that also have a grid value' },
                        { key: 'gridMean', label: `Grid ${prop.name}`, unit, format: num, title: 'Mean of the grid property in the same cells' },
                        { key: 'diff', label: 'Δ', unit, format: (v: unknown) => signed(v as number, fmtDelta), title: 'Mean grid − mean blocked log in the same cells' },
                      ]),
                ]}
              />
              {#if wellsOutside.length}
                <p class="note">
                  {fmt.plural(wellsOutside.length, 'well')} with {curveName} in the filter {wellsOutside.length === 1 ? 'has' : 'have'} no cell in the selected zones:
                  {wellsOutside.slice(0, 12).join(', ')}{wellsOutside.length > 12 ? ', …' : ''}
                </p>
              {/if}
              <p class="note" title="{bw.data.method.continuous}. {bw.data.method.discrete}. {bw.data.method.bias}. {bw.data.method.cellAssignment}.">
                Blocking: {discrete ? bw.data.method.discrete : bw.data.method.continuous}; no zone or facies bias.
              </p>
            {:else}
              <div class="ph" style:height="200px"></div>
            {/if}
            <LoadingVeil show={bw.loading && !bw.data} label="Blocking wells" />
          </div>
        </Card>
      </div>

      <!-- ============ layer preview -->
      <div class="span-4">
        <Card
          title="Layer preview"
          subtitle={qc.layerMode === 'layer'
            ? `${prop.name} · K ${layerK}${zoneOfK(layerK) ? ` (${zoneOfK(layerK)})` : ''} · full map in the Map view`
            : `${prop.name} · ${layerZone ?? 'selected layers'} ${discrete ? 'dominant code' : 'thickness-weighted mean'}`}
          stale={layerQ.stale}
        >
          {#snippet actions()}
            <Segmented
              label="Layer preview mode"
              bind:value={qc.layerMode}
              size="sm"
              options={[{ value: 'layer', label: 'Layer' }, { value: 'zone', label: 'Zone' }]}
            />
          {/snippet}
          <div class="layer-ctl">
            {#if qc.layerMode === 'layer'}
              <label class="slider">
                <span class="ctl-l num">K {layerK}</span>
                <input
                  type="range"
                  min={kSpan[0]}
                  max={kSpan[1]}
                  step="1"
                  value={layerK}
                  oninput={(e) => (qc.layerK = Number((e.currentTarget as HTMLInputElement).value))}
                  aria-label="Grid layer K"
                />
                <span class="muted num small">{kSpan[0]}–{kSpan[1]}</span>
              </label>
            {:else if selZones.length > 1}
              <Select label="Zone" hideLabel bind:value={() => layerZone ?? '', (v) => (layerZoneSel = v)} options={selZones} width="170px" />
            {/if}
          </div>
          <div class="plotbox">
            {#if layerQ.error}
              <ErrorNotice error={layerQ.error} onretry={layerQ.refetch} compact />
            {:else if layerQ.data && layerQ.data.n > 0}
              <LayerPreview layer={layerQ.data} {grid} {prop} wells={wellPositions} height={250} />
            {:else if layerQ.data}
              <EmptyState compact title="No active cells" message="This layer has no active cell with a {prop.name} value." />
            {:else}
              <div class="ph" style:height="250px"></div>
            {/if}
            <LoadingVeil show={layerQ.loading && !layerQ.data} label="Reading layer" />
          </div>
        </Card>
      </div>
    </div>
  {/if}
</div>

<style>
  .controls {
    display: flex;
    align-items: center;
    gap: 10px 18px;
    flex-wrap: wrap;
  }
  .ctl {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .ctl-l {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .pops {
    gap: 4px;
  }
  .pops .ctl-l {
    margin-right: 4px;
  }
  .pop {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .pop:hover {
    background: var(--surface-hover);
  }
  .pop:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .pop.off {
    color: var(--ink-3);
    border-style: dashed;
  }
  .pop.off .pk {
    opacity: 0.25;
  }
  .pk {
    width: 14px;
    height: 3px;
    border-radius: 2px;
  }
  .chart-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px 16px;
    flex-wrap: wrap;
    margin-bottom: 6px;
  }
  .deltas {
    display: inline-flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .delta {
    font-size: var(--fs-sm);
    padding: 3px 8px;
    border-radius: var(--radius-xs);
    border: 1px solid var(--border);
    white-space: nowrap;
  }
  .delta b {
    font-weight: 600;
    margin-left: 4px;
  }
  .plotbox {
    position: relative;
    min-height: 60px;
  }
  .ph {
    width: 100%;
  }
  .note {
    margin-top: 8px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.45;
  }
  .note.center {
    text-align: center;
    margin-top: 2px;
  }
  .warn {
    color: var(--ink);
    font-weight: 600;
    margin-right: 4px;
  }
  .zl {
    display: flex;
    justify-content: center;
    margin-top: 4px;
  }
  .multiples {
    display: grid;
    gap: 12px 20px;
  }
  .multiple {
    min-width: 0;
  }
  .layer-ctl {
    display: flex;
    align-items: center;
    min-height: var(--control-h);
    margin-bottom: 8px;
  }
  .slider {
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
  }
  .slider input {
    flex: 1;
    accent-color: var(--accent);
  }
  .small {
    font-size: var(--fs-xs);
  }
  .muted {
    color: var(--ink-2);
  }
</style>
