<!--
  QC strip under the canvas, in tabs:
    Distribution   histogram / CDF of logs, blocked cells and the model (live from the preview
                   slice, or the whole zone after a run); facies: fractions
    Variograms     data (blocked normal scores) and model curves; the result along I/J/K after a run
    Profile        per-layer means (continuous) or vertical proportion curves (facies)
    Conditioning   match at the wells, the FFT lattice, normal-score moments, engine notes
    Realisations   spread of a realisation set: means, stdOfMeans, summary maps at this layer
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import type { GridLayer } from '$lib/api/types.grid';
  import type {
    DistributionQc,
    GroupData,
    ModelingData,
    ModelingDescription,
    ModelingParams,
    ModelingPreview,
    ModelingRealizations,
    ModelingRun,
    VariogramParams,
  } from '$lib/api/types.modeling';
  import { chartTheme } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { ui } from '$lib/state/ui.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Select from '$lib/ui/Select.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import StatTile from '$lib/ui/StatTile.svelte';
  import DistChart from './DistChart.svelte';
  import VgPanel, { type VgSeries } from './VgPanel.svelte';
  import ProfileChart from './ProfileChart.svelte';
  import ProportionChart from './ProportionChart.svelte';
  import FractionBars from './FractionBars.svelte';
  import SummaryMaps from './SummaryMaps.svelte';
  import { gammaModel, modeling, type QcTab } from './store.svelte';
  import { faciesColor, POPS, POP_LABEL, popColor } from './palette';
  import { faciesLog } from './job';

  interface Props {
    desc: ModelingDescription;
    job: ModelingParams | null;
    preview: ModelingPreview | null;
    /** the pinned (A) preview, when comparing */
    pinned?: ModelingPreview | null;
    data: ModelingData | null;
    run: ModelingRun | null;
    set: ModelingRealizations | null;
    sliceIndex: number | null;
    geometry: GridLayer | null;
  }
  let { desc, job, preview, pinned = null, data, run, set, sliceIndex }: Props = $props();

  const H = 168;
  let qcWidth = $state(0);
  const isFacies = $derived(data?.kind === 'facies' || preview?.kind === 'facies');
  const curveInfo = $derived(job?.curve ? desc.curves.find((c) => c.name === job.curve) : undefined);
  const unit = $derived(curveInfo?.unit ?? '');
  const xLabel = $derived(`${job?.curve ?? 'net fraction'}${unit ? ` (${unit})` : ''}`);
  const t = $derived((void ui.theme, chartTheme()));

  const TABS = $derived<{ value: QcTab; label: string }[]>([
    { value: 'distribution', label: isFacies ? 'Fractions' : 'Distribution' },
    { value: 'variograms', label: 'Variograms' },
    { value: 'profile', label: isFacies ? 'Proportion curves' : 'Vertical profile' },
    { value: 'conditioning', label: 'Conditioning' },
    { value: 'realizations', label: 'Realisations' },
  ]);

  // ------------------------------------------------------------ distribution
  let distSource = $state<'slice' | 'zone'>('slice');
  const runMatches = $derived(!!run && !!data && run.interval === data.interval);
  const dist = $derived<DistributionQc | null>(
    distSource === 'zone' && runMatches && run?.distribution ? run.distribution : (preview?.distribution ?? null),
  );
  const distLabel = $derived(
    distSource === 'zone' && runMatches && run?.distribution ? `zone, last run (${run.property})` : preview ? `preview slice ${preview.axis.toUpperCase()} ${preview.index}` : '',
  );

  // facies colours by truncation order
  const fCodes = $derived(data?.facies?.codes ?? preview?.codes ?? []);
  const fColors = $derived((void ui.theme, fCodes.map((c) => faciesColor(job?.curve, fCodes, c.code))));
  const fracSeries = $derived.by(() => {
    if (!data?.facies) return [];
    const zone = distSource === 'zone' && runMatches && run?.facies;
    return [
      { label: 'Wells (declustered)', color: t.ink3, values: data.facies.declusteredFraction },
      zone
        ? { label: 'Target (zone)', color: t.ink2, values: run!.facies!.targetFraction }
        : { label: `Target (K ${preview?.axis === 'k' ? preview.index : '–'})`, color: t.ink2, values: preview?.axis === 'k' ? (preview.fractions?.target ?? null) : null },
      zone
        ? { label: 'Model (zone)', color: popColor('result'), values: run!.facies!.resultFraction }
        : { label: `Model (slice)`, color: popColor('result'), values: preview?.fractions?.result ?? null },
    ];
  });

  // ------------------------------------------------------------ variograms
  let groupIdx = $state(0);
  const groups = $derived(data?.groups ?? []);
  const group = $derived<GroupData | null>(groups[Math.min(groupIdx, groups.length - 1)] ?? null);
  const vg = $derived<VariogramParams | null>(job?.variogram ?? null);
  function modelLine(v: VariogramParams, range: number, hMax: number) {
    const n = 80;
    const h = new Float32Array(n + 1);
    const g = new Float32Array(n + 1);
    for (let i = 0; i <= n; i++) {
      h[i] = (hMax * i) / n;
      g[i] = gammaModel(v.type, v.nugget ?? 0, range, h[i]);
    }
    return { h, gamma: g };
  }
  const lateralSeries = $derived.by<VgSeries[]>(() => {
    if (!vg) return [];
    const lat = group?.variograms.data.lateral;
    let hMax = Math.max(vg.majorRange * 1.25, 100);
    if (lat) for (const h of lat.h) if (Number.isFinite(h)) hMax = Math.max(hMax, h);
    const out: VgSeries[] = [];
    if (lat) out.push({ label: 'Wells, same layer', color: popColor('blocked'), kind: 'points', h: lat.h, gamma: lat.gamma, nPairs: lat.nPairs });
    out.push({ label: `Model major (${fmt.deg(vg.azimuth ?? 0)})`, color: t.ink, kind: 'line', ...modelLine(vg, vg.majorRange, hMax) });
    if ((vg.minorRange ?? vg.majorRange) !== vg.majorRange)
      out.push({ label: 'Model minor', color: t.ink2, kind: 'line', ...modelLine(vg, vg.minorRange ?? vg.majorRange, hMax) });
    // co-simulation: the variogram the property is expected to have with this secondary and correlation
    const sv = group?.secondary?.variogram;
    if (sv) out.push({ label: 'Expected with secondary (I)', color: popColor('logs'), kind: 'line', h: sv.axes.i.h, gamma: sv.axes.i.expected });
    return out;
  });
  const verticalSeries = $derived.by<VgSeries[]>(() => {
    if (!vg) return [];
    const ver = group?.variograms.data.vertical;
    let hMax = Math.max(vg.verticalRange * 1.6, 1);
    if (ver) for (const h of ver.h) if (Number.isFinite(h)) hMax = Math.max(hMax, h);
    const out: VgSeries[] = [];
    if (ver) out.push({ label: 'Wells, along hole', color: popColor('blocked'), kind: 'points', h: ver.h, gamma: ver.gamma, nPairs: ver.nPairs });
    out.push({ label: 'Model vertical', color: t.ink, kind: 'line', ...modelLine(vg, vg.verticalRange, hMax) });
    const sv = group?.secondary?.variogram;
    if (sv) out.push({ label: 'Expected with secondary (K)', color: popColor('logs'), kind: 'line', h: sv.axes.k.h, gamma: sv.axes.k.expected });
    return out;
  });
  const resultSeries = $derived.by<{ axis: string; series: VgSeries[] }[]>(() => {
    // per facies: the selected facies' own field against its own expected model
    const perFacies = run?.variograms?.groups?.find((g) => g.facies === group?.facies);
    const r = perFacies?.result ?? run?.variograms?.result;
    if (!r || !runMatches) return [];
    return (['i', 'j', 'k'] as const).map((a) => {
      const rv = r[a];
      const s: VgSeries[] = [{ label: 'Model field', color: popColor('result'), kind: 'points', h: rv.h, gamma: rv.gamma, nPairs: rv.nPairs }];
      if (rv.model) s.push({ label: rv.entered ? 'Expected (with secondary)' : 'Variogram model', color: t.ink, kind: 'line', h: rv.h, gamma: rv.model });
      if (rv.entered) s.push({ label: 'Entered model', color: t.ink2, kind: 'line', h: rv.h, gamma: rv.entered });
      return { axis: a, series: s };
    });
  });

  // ------------------------------------------------------------ profile
  const kRange = $derived<[number, number] | null>(data ? data.simbox.kRange : null);
  const profile = $derived.by(() => {
    if (!data || isFacies || !kRange) return null;
    const nk = kRange[1] - kRange[0] + 1;
    const sw = new Float64Array(nk);
    const sv = new Float64Array(nk);
    const n = new Int32Array(nk);
    const c = data.cells;
    for (let i = 0; i < c.k.length; i++) {
      const r = c.k[i] - kRange[0];
      if (r < 0 || r >= nk || !Number.isFinite(c.value[i])) continue;
      sw[r] += c.weight[i];
      sv[r] += c.weight[i] * c.value[i];
      n[r]++;
    }
    const k = Int32Array.from({ length: nk }, (_, i) => kRange[0] + i);
    const mean = Float32Array.from({ length: nk }, (_, i) => (sw[i] > 0 ? sv[i] / sw[i] : NaN));
    const series: { label: string; color: string; kind: 'points' | 'line'; k: ArrayLike<number>; v: ArrayLike<number>; n?: ArrayLike<number> }[] = [
      { label: 'Blocked, declustered layer mean', color: popColor('blocked'), kind: 'points', k, v: mean, n },
    ];
    const vt = data.groups.length === 1 ? data.groups[0].transform.verticalTrend : null;
    if (vt?.values) series.push({ label: `Vertical trend (${vt.mode})`, color: t.ink2, kind: 'line', k: vt.k, v: vt.values });
    if (runMatches && run?.verticalTrend) series.push({ label: `Model layer mean (${run.property})`, color: popColor('result'), kind: 'line', k: run.verticalTrend.k, v: run.verticalTrend.result });
    return series;
  });

  // ------------------------------------------------------------ realisations
  const setStats = $derived(set && 'realizations' in set.stats ? set.stats : null);
  const setFacies = $derived(set && 'meanFraction' in set.stats ? set.stats.meanFraction : null);
  const summaryItems = $derived.by(() => {
    if (!set) return [];
    const sm = set.summaries;
    if (set.kind === 'facies') {
      const items: { key: string; label: string; property: string; scale: 'shared' | 'own' | 'prob' | 'codes' }[] = [];
      if (sm.mode) items.push({ key: 'mode', label: 'Most probable', property: sm.mode, scale: 'codes' });
      for (const [key, prop] of Object.entries(sm)) {
        if (!key.startsWith('prob_') || items.length >= 4) continue;
        const code = Number(key.slice(5));
        items.push({ key, label: `P(${fCodes.find((c) => c.code === code)?.name ?? code})`, property: prop, scale: 'prob' });
      }
      return items;
    }
    return (
      [
        ['mean', 'Mean', 'shared'],
        ['std', 'Std', 'own'],
        ['p10', 'P10 (low: 10 % lower)', 'shared'],
        ['p90', 'P90 (high: 90 % lower)', 'shared'],
      ] as const
    )
      .filter(([k]) => sm[k])
      .map(([k, label, scale]) => ({ key: k, label, property: sm[k], scale }));
  });
  const meanRange = $derived.by(() => {
    if (!setStats) return null;
    const m = setStats.realizations.map((r) => r.mean).filter((v): v is number => v !== null);
    return m.length ? [Math.min(...m), Math.max(...m)] : null;
  });
  const faciesCurve = $derived(faciesLog(desc));
</script>

<section class="qc" class:narrow={qcWidth > 0 && qcWidth < 760} aria-label="Quality control" bind:clientWidth={qcWidth}>
  <div class="tabs">
    <Segmented label="QC" size="sm" bind:value={modeling.qcTab} options={TABS} />
    {#if modeling.qcTab === 'distribution'}
      {#if runMatches}
        <Segmented
          label="Population"
          size="sm"
          bind:value={distSource}
          options={[
            { value: 'slice', label: 'Slice (live)' },
            { value: 'zone', label: 'Zone (last run)' },
          ]}
        />
      {/if}
      {#if !isFacies}
        <Segmented
          label="Form"
          size="sm"
          bind:value={modeling.distMode}
          options={[
            { value: 'hist', label: 'Histogram' },
            { value: 'cdf', label: 'CDF' },
          ]}
        />
      {/if}
    {:else if modeling.qcTab === 'variograms' && groups.length > 1}
      <Select
        label="Facies"
        hideLabel
        value={groupIdx}
        options={groups.map((g, i) => ({ value: i, label: `Facies ${desc.properties.find((p) => p.name === job?.perFacies?.property)?.codes.find((c) => c.code === g.facies)?.name ?? g.facies}` }))}
        onchange={(v) => (groupIdx = v)}
      />
    {/if}
    <span class="sp"></span>
    <IconButton icon="minus" size="sm" label="Hide the QC strip" onclick={() => (modeling.qcOpen = false)} />
  </div>

  <div class="body">
    {#if !job}
      <EmptyState
        compact
        icon="info"
        title={modeling.steps[modeling.step].source === 'existing' ? 'An existing property: nothing is modelled in this step' : 'N/G from facies is a direct mapping'}
        message={modeling.steps[modeling.step].source === 'existing'
          ? 'Use Grid QC to compare it with the logs.'
          : 'N/G = 1 in net facies, 0 elsewhere; the QC of the facies model (step 1) applies.'}
      />
    {:else if modeling.qcTab === 'distribution'}
      {#if isFacies}
        {#if data?.facies}
          <div class="cols two">
            <FractionBars codes={fCodes} colors={fColors} series={fracSeries} />
            <p class="hint">How to read <Info text="Wells: blocked cells with declustering weights. Target: the vertical proportion curves {distSource === 'zone' && runMatches ? 'over the zone' : 'of this layer'} (after any target fractions). Model: {distSource === 'zone' && runMatches ? 'the zone written by the last run' : 'the previewed slice'} - one realisation, so it fluctuates around the target." /></p>
          </div>
        {:else}
          <EmptyState compact title="No facies data yet" />
        {/if}
      {:else if dist && dist.edges.length}
        <div class="cols dist">
          <DistChart data={dist} mode={modeling.distMode} {xLabel} {unit} resultLabel={distLabel} height={H} />
          <table class="mini">
            <thead><tr><th></th><th>n</th><th>mean</th><th>std</th><th>P10</th><th>P50</th><th>P90</th></tr></thead>
            <tbody>
              {#each POPS as p (p)}
                {@const st = dist.populations[p]?.stats}
                {#if st}
                  <tr>
                    <td><span class="key" style:background={popColor(p)}></span>{POP_LABEL[p]}</td>
                    <td>{fmt.int(st.n)}</td>
                    <td>{fmt.num(st.mean)}</td>
                    <td>{fmt.num(st.std)}</td>
                    <td>{fmt.num(st.p10)}</td>
                    <td>{fmt.num(st.p50)}</td>
                    <td>{fmt.num(st.p90)}</td>
                  </tr>
                {/if}
              {/each}
              {#if pinned?.distribution?.populations.result && distSource === 'slice'}
                {@const st = pinned.distribution.populations.result.stats}
                <tr class="pinrow">
                  <td><span class="key" style:background={t.ink2}></span>A · pinned</td>
                  <td>{fmt.int(st.n)}</td>
                  <td>{fmt.num(st.mean)}</td>
                  <td>{fmt.num(st.std)}</td>
                  <td>{fmt.num(st.p10)}</td>
                  <td>{fmt.num(st.p50)}</td>
                  <td>{fmt.num(st.p90)}</td>
                </tr>
              {/if}
            </tbody>
          </table>
        </div>
      {:else}
        <EmptyState compact title="No distribution yet" message="It appears with the first preview." />
      {/if}
    {:else if modeling.qcTab === 'variograms'}
      {#if !vg}
        <EmptyState compact title="No variogram" message="This step does not model anything here." />
      {:else}
        <div class="cols vgs" class:three={resultSeries.length > 0}>
          <VgPanel
            title="Lateral (normal scores)"
            series={lateralSeries}
            height={H - 20}
            empty={isFacies ? 'Facies: the Gaussian field behind the codes has no data variogram' : 'No pairs'}
          />
          <VgPanel title="Vertical" xLabel="Lag (m of simbox thickness)" series={verticalSeries} height={H - 20} />
          {#if resultSeries.length}
            <VgPanel
              title="Result along I · J · K (last run)"
              xLabel="Lag (m)"
              series={resultSeries.flatMap((r) => r.series.map((s) => ({ ...s, label: `${s.label} ${r.axis.toUpperCase()}`, color: s.kind === 'points' ? [t.ink, t.ink2, t.ink3][['i', 'j', 'k'].indexOf(r.axis)] : s.color })))}
              height={H - 20}
            />
          {/if}
        </div>
        {#if group?.secondary?.variogram}
          {@const sv = group.secondary.variogram}
          <p class="hint" class:warn={sv.admissible === false}>
            {#if sv.variogramOf === 'residual'}
              Co-simulation: the entered variogram is the residual's; the property follows ρ² × the secondary's + (1 − ρ²) × the entered one (the "expected" curve, up to {fmt.fixed(sv.maxDeviation, 2)} from the entered model).
            {:else if sv.admissible}
              Co-simulation: the entered variogram is the property's and is reached with ρ = {fmt.fixed(group.secondary.correlation, 2)} (expected curve within {fmt.fixed(sv.maxDeviation, 2)}).
            {:else}
              Co-simulation: the entered variogram cannot be reached with ρ = {fmt.fixed(group.secondary.correlation, 2)} and this secondary - the property's variogram must stay above ρ² × the secondary's.
              {sv.residualCovariance === 'projected' ? 'The closest admissible residual is used' : 'The entered model is used for the residual instead'}; the expected curve departs by up to {fmt.fixed(sv.maxDeviation, 2)}. Lengthen the range or lower ρ.
            {/if}
          </p>
        {/if}
        {#if group && !isFacies}
          <p class="hint">
            {fmt.int(group.variograms.data.n)} blocked cells{group.variograms.data.decimated ? ' (decimated)' : ''}.
            Lateral pairs come from different wells in the same layer: {fmt.int(group.variograms.data.nSameWellPairs)} same-well pairs (laterals) are left out so one horizontal well cannot define the lateral range.
          </p>
        {/if}
      {/if}
    {:else if modeling.qcTab === 'profile'}
      {#if isFacies && data?.facies && kRange}
        <div class="cols two">
          <ProportionChart
            codes={fCodes}
            colors={fColors}
            k={data.facies.k}
            nBlocked={data.facies.nBlockedPerLayer}
            current={preview?.axis === 'k' ? preview.index : null}
            height={H}
            panels={[
              { title: 'Target', values: data.facies.proportions },
              ...(runMatches && run?.facies ? [{ title: `Model (${run.property})`, values: run.facies.resultProportions }] : []),
            ]}
          />
          <p class="hint">
            Target proportion curves: declustered blocked facies per layer, smoothed over {job?.proportions?.smooth ?? 2} layers and shrunk to the global
            fractions with {job?.proportions?.prior ?? 3} pseudo-cells. Hover a row for the fractions and the number of blocked cells.
            {#if !(runMatches && run?.facies)}Run the zone to compare what the model achieved.{/if}
          </p>
        </div>
      {:else if profile && kRange}
        <div class="cols two">
          <ProfileChart series={profile} {kRange} {xLabel} {unit} height={H} current={preview?.axis === 'k' ? preview.index : sliceIndex} />
          <p class="hint">
            The trends are additive in the working variable and the residual is assumed stationary. Where the model's layer mean departs from the
            blocked means away from the trend, the stationarity assumption is strained.
            {#if !(runMatches && run?.verticalTrend)}Run the zone to add the model's layer mean.{/if}
          </p>
        </div>
      {:else}
        <EmptyState compact title="No profile yet" />
      {/if}
    {:else if modeling.qcTab === 'conditioning'}
      {#if preview || run}
        {@const c = runMatches && run ? run.conditioning : preview!.conditioning}
        {@const fields = runMatches && run ? run.fields : (preview?.fields ?? [])}
        <div class="cols cond">
          <div class="tiles">
            <StatTile label="Conditioning cells" value={fmt.int(c.n)} detail={data ? `${fmt.plural(data.blocked.counts.nWells, 'well')}` : undefined} />
            {#if isFacies}
              <StatTile label="Facies mismatches" value={fmt.int(c.nMismatchBeforeOverwrite ?? 0)} detail="well cells, before they are set" />
            {:else}
              <StatTile label="Mismatch at wells" value={c.maxAbsError === null ? '–' : c.maxAbsError.toExponential(1)} detail="before the cells are set ({unit || 'units'})" />
            {/if}
            {#if runMatches && run?.normalScores}
              <StatTile label="Simulated scores" value="{fmt.fixed(run.normalScores.mean, 2)} ± {fmt.fixed(run.normalScores.std, 2)}" detail="mean ± std, expect 0 ± 1" />
            {/if}
            {#if runMatches && run?.secondaryResult?.normalScoreCorrelation != null}
              <StatTile label="Correlation achieved" value={fmt.fixed(run.secondaryResult.normalScoreCorrelation, 2)} detail="with the secondary, normal scores" />
            {/if}
            {#if preview?.variance}
              <StatTile
                label="Kriging std"
                value={preview.variance.method === 'exact' ? 'exact' : `estimate ±${fmt.fixed(100 * preview.variance.relativeStdError, 0)} %`}
                detail={preview.variance.method === 'exact' ? 'same method as the run' : `Monte Carlo, ${fmt.int(preview.variance.nSimulations ?? 0)} simulations, per cell`}
              />
            {/if}
          </div>
          <table class="mini">
            <thead><tr><th>Field</th><th>Lattice (box + padding)</th><th>Data</th><th>Clipped spectrum</th><th>Num. nugget</th>{#if isFacies}<th title="Gibbs sampler of the well-cell Gaussian values: sweeps run and R-hat of two chains (converged when at most 3)">Gibbs</th>{/if}</tr></thead>
            <tbody>
              {#each fields as f, i (i)}
                <tr>
                  <td>{f.facies === null ? 'all' : (fCodes.find((x) => x.code === f.facies)?.name ?? desc.properties.find((p) => p.name === job?.perFacies?.property)?.codes.find((x) => x.code === f.facies)?.name ?? f.facies)}</td>
                  <td>{f.paddedDimensions.join(' × ')}{f.paddingLimited ? ' (limited)' : ''}</td>
                  <td>{fmt.int(f.nData)}</td>
                  <td>{f.spectrumClipped === 0 ? '0 (exact)' : fmt.pct(f.spectrumClipped)}</td>
                  <td>{f.jitter === null ? '–' : f.jitter.toExponential(0)}</td>
                  {#if isFacies}
                    <td class:warn={f.gibbs ? !f.gibbs.converged : false}>
                      {f.gibbs ? `${fmt.int(f.gibbs.sweepsRun)} sweeps · R̂ ${fmt.fixed(f.gibbs.rhatMax, 2)}${f.gibbs.converged ? '' : ' · not converged'}` : '–'}
                    </td>
                  {/if}
                </tr>
              {/each}
            </tbody>
          </table>
          <div class="notes">
            {#if runMatches && run}
              <p class="hint">Last run: {run.property} · {run.algorithm} · seed {run.seed} · r {run.realization} · {fmt.duration(run.ms)}</p>
              {#each run.notes as n, i (i)}<p class="hint">{n}</p>{/each}
            {:else if preview}
              {#each preview.notes as n, i (i)}<p class="hint">{n}</p>{/each}
            {/if}
            {#if preview}<p class="hint">Preview: prepare {fmt.duration(preview.ms.prepare)}, simulate {fmt.duration(preview.ms.simulate)}.</p>{/if}
            {#if fields.some((f) => f.paddingLimited)}<p class="hint warn">The FFT padding was limited to stay in memory: the long-range covariance is approximate.</p>{/if}
          </div>
        </div>
      {:else}
        <EmptyState compact title="Nothing simulated yet" />
      {/if}
    {:else if modeling.qcTab === 'realizations'}
      {#if set}
        <div class="cols real">
          <div class="tiles">
            <StatTile label="Realisations" value={fmt.int(set.n)} detail="set {set.set} · seed {set.seed} · {fmt.duration(set.ms)}" />
            {#if setStats}
              <StatTile label="Mean of means" value={fmt.unit(setStats.meanOfMeans, unit)} detail={meanRange ? `range ${fmt.range(meanRange[0], meanRange[1])}` : undefined} />
              <StatTile label="Std of means" value={fmt.num(setStats.stdOfMeans)} detail="ergodic fluctuation of the zone mean" />
            {:else if setFacies}
              <div class="ff">
                {#each Object.entries(setFacies) as [code, f] (code)}
                  <span><span class="key" style:background={faciesColor(job?.curve ?? faciesCurve, fCodes, Number(code))}></span>{fCodes.find((c) => c.code === Number(code))?.name ?? code} {fmt.pct(f)}</span>
                {/each}
              </div>
            {/if}
          </div>
          {#if sliceIndex !== null && modeling.axis === 'k'}
            <SummaryMaps items={summaryItems} k={sliceIndex} {unit} property={job?.curve} height={H - 50} codeColor={(codes, code) => faciesColor(job?.curve, codes, code)} />
          {:else}
            <p class="hint">Switch the canvas to a K layer to see the summary maps.</p>
          {/if}
        </div>
        <p class="hint warn">Cell-wise summaries, not realisations: smoother than any realisation - do not use P10 / P50 / P90 maps as low / base / high models for volumes or flow. P10 = 10 % of the realisations are lower (the low case), the opposite of the exceedance convention of reserves reporting (PRMS P90 = low). Std is the population standard deviation.</p>
        {#each set.notes.filter((n) => !n.startsWith('The summaries are cell-wise')) as n, i (i)}<p class="hint">{n}</p>{/each}
      {:else}
        <EmptyState compact icon="layers" title="No realisation set for this step and zone" message="Use “Realisations…” to simulate a set; its spread (mean, std, P10 / P90, std of the zone means) appears here." />
      {/if}
    {/if}
  </div>
</section>

<style>
  .qc {
    border-top: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    flex: none;
  }
  .tabs {
    display: flex;
    gap: 10px;
    align-items: center;
    padding: 6px 12px;
    flex-wrap: wrap;
    row-gap: 4px;
  }
  .sp {
    flex: 1;
  }
  .body {
    padding: 2px 12px 10px;
    min-height: 196px;
    position: relative;
  }
  .cols {
    display: grid;
    gap: 16px;
    align-items: start;
  }
  .cols.dist {
    grid-template-columns: minmax(0, 1.6fr) minmax(260px, 1fr);
  }
  .cols.two {
    grid-template-columns: minmax(0, 1.4fr) minmax(200px, 1fr);
  }
  .cols.vgs {
    grid-template-columns: 1fr 1fr;
  }
  .cols.vgs.three {
    grid-template-columns: 1fr 1fr 1fr;
  }
  .cols.cond {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr) minmax(0, 0.9fr);
  }
  .cols.real {
    grid-template-columns: minmax(180px, 0.5fr) minmax(0, 2fr);
  }
  @container view (max-width: 1032px) {
    .cols.dist,
    .cols.two {
      grid-template-columns: minmax(0, 1.5fr) minmax(200px, 1fr);
    }
    .cols.cond {
      grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr);
    }
    .cols.cond .notes {
      display: none;
    }
  }
  .narrow .cols.dist,
  .narrow .cols.two,
  .narrow .cols.real,
  .narrow .cols.cond {
    grid-template-columns: minmax(0, 1fr);
  }
  .narrow .cols.vgs.three {
    grid-template-columns: 1fr 1fr;
  }
  .narrow .cols.cond .notes {
    display: flex;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
    gap: 8px;
  }
  .mini {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-xs);
    font-variant-numeric: tabular-nums;
  }
  .mini th {
    text-align: right;
    font-weight: 500;
    color: var(--ink-2);
    border-bottom: 1px solid var(--border);
    padding: 3px 5px;
  }
  .mini td {
    text-align: right;
    padding: 3px 5px;
    border-bottom: 1px solid var(--border);
  }
  .mini th:first-child,
  .mini td:first-child {
    text-align: left;
  }
  .key {
    display: inline-block;
    width: 10px;
    height: 3px;
    border-radius: 2px;
    margin-right: 6px;
    vertical-align: 3px;
  }
  .ff {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: var(--fs-xs);
  }
  .ff .key {
    height: 10px;
    width: 10px;
    vertical-align: -1px;
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.45;
  }
  td.warn {
    color: var(--status-warning);
  }
  .hint.warn::before {
    content: '';
    display: inline-block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--status-warning);
    margin-right: 5px;
  }
  .notes {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
</style>
