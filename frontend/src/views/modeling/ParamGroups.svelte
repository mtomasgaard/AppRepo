<!--
  The job's parameters in Petrel's order: Data (scale-up and data quality), Data analysis
  (transformation sequence / facies proportions), Variogram, Algorithm and seed.
  Every edit changes `modeling.steps[step].params`, which re-sends the preview.
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import type { ModelingData, ModelingDescription, ScaleUpMethod, TransformParams } from '$lib/api/types.modeling';
  import { filter } from '$lib/state/filter.svelte';
  import { quality } from '$lib/state/quality.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Select from '$lib/ui/Select.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Group from './Group.svelte';
  import VariogramGroup from './VariogramGroup.svelte';
  import { modeling } from './store.svelte';
  import { faciesColor } from './palette';

  interface Props {
    desc: ModelingDescription;
    data: ModelingData | undefined;
    /** the same data without the INCL / TVDUNC limits (when they are set) */
    base: ModelingData | undefined;
    dataStale: boolean;
    onrepropose: () => void;
  }
  let { desc, data, base, dataStale, onrepropose }: Props = $props();

  const s = $derived(modeling.steps[modeling.step]);
  const p = $derived(s.params!);
  const isFacies = $derived(!!p.curve && desc.curves.find((c) => c.name === p.curve)?.kind === 'discrete' && p.kind !== 'continuous');
  const curveInfo = $derived(p.curve ? desc.curves.find((c) => c.name === p.curve) : undefined);
  const unit = $derived(curveInfo?.unit || undefined);

  // ------------------------------------------------------------ scale-up
  const METHOD_LABEL: Record<ScaleUpMethod, string> = {
    arithmetic: 'Arithmetic',
    harmonic: 'Harmonic',
    geometric: 'Geometric',
    median: 'Median',
    rms: 'RMS',
    minimum: 'Minimum',
    maximum: 'Maximum',
  };
  // applyDefaults guarantees both objects exist
  const scaleUp = $derived(p.scaleUp!);
  const biasOptions = $derived([
    { value: '', label: 'None' },
    ...desc.curves.filter((c) => c.kind === 'discrete').map((c) => ({ value: c.name, label: c.name })),
  ]);
  const counts = $derived(data?.blocked.counts);
  function targetShare(w: { well: string; blockedShare: number; declusteredShare: number }): number | null {
    const shares = data?.groups.length === 1 ? data.groups[0].transform.distribution.wellShares : null;
    if (shares) return shares.find((x) => x.well === w.well)?.share ?? 0;
    const src = p.transform?.distribution?.source ?? 'blocked';
    if (src === 'blocked') return w.blockedShare;
    if (src === 'declustered' || src === 'logs') return w.declusteredShare;
    return null;
  }
  const wells = $derived(
    (data?.blocked.wells ?? []).map((w) => ({
      ...w,
      share: w.blockedShare ?? (counts && counts.nCells ? w.nCells / counts.nCells : 0),
      /** share in the target distribution actually in use (one population), else by the chosen source */
      target: targetShare(w),
      lateral: w.cellsPerLayer >= 2,
      before: base?.blocked.wells.find((b) => b.well === w.well)?.nCells ?? null,
    })),
  );
  /** wells the data-quality limits removed from this zone entirely */
  const goneWells = $derived(
    base ? base.blocked.wells.filter((b) => !data?.blocked.wells.some((w) => w.well === b.well)) : [],
  );
  const qualityOn = $derived(filter.maxInclination !== null || filter.maxTvdUncertainty !== null);

  // ------------------------------------------------------------ transform
  const tf = $derived<TransformParams>(p.transform ?? {});
  const DIST_LABEL: Record<string, string> = {
    blocked: 'Blocked cells',
    declustered: 'Blocked, declustered',
    logs: 'Raw logs',
    normal: 'Normal (mean, std)',
    lognormal: 'Lognormal (mean, std)',
  };
  const tinfo = $derived(data?.groups.length === 1 ? data.groups[0].transform : null);
  function setTrunc(key: 'min' | 'max', v: number | null) {
    tf.truncate = { ...(tf.truncate ?? {}), [key]: v };
  }
  function setOut(key: 'min' | 'max', v: number | null) {
    tf.outputRange = { ...(tf.outputRange ?? {}), [key]: v };
  }
  const vtMode = $derived(tf.verticalTrend?.mode ?? 'none');
  function setVt(mode: 'none' | 'data' | 'linear') {
    tf.verticalTrend = { ...(tf.verticalTrend ?? {}), mode };
  }
  const distSource = $derived(tf.distribution?.source ?? 'blocked');
  function setDist(source: string) {
    tf.distribution = { ...(tf.distribution ?? { source: 'blocked' }), source: source as 'blocked' };
  }

  // ------------------------------------------------------------ facies
  const fcodes = $derived(data?.facies?.codes ?? []);
  const order = $derived(p.truncation?.order ?? fcodes.map((c) => c.code));
  function move(i: number, d: number) {
    const o = [...order];
    const j = i + d;
    if (j < 0 || j >= o.length) return;
    [o[i], o[j]] = [o[j], o[i]];
    p.truncation = { ...(p.truncation ?? {}), order: o };
  }
  function codeOf(code: number) {
    return fcodes.find((c) => c.code === code);
  }
  function declFraction(code: number): number | null {
    const f = data?.facies;
    if (!f) return null;
    const i = f.codes.findIndex((c) => c.code === code);
    return i < 0 ? null : f.declusteredFraction[i];
  }
  function setTarget(code: number, pct: number | null) {
    const t = { ...(p.proportions?.target ?? {}) };
    if (pct === null) delete t[String(code)];
    else t[String(code)] = pct / 100;
    p.proportions = { ...(p.proportions ?? {}), target: Object.keys(t).length ? t : undefined };
  }
  const targetSum = $derived.by(() => {
    const t = p.proportions?.target;
    return t ? Object.values(t).reduce((a, b) => a + b, 0) : null;
  });

  // ------------------------------------------------------------ algorithm
  const ALG_LABEL: Record<string, string> = {
    grfs: 'Gaussian random function simulation',
    kriging: 'Kriging (estimate)',
    movingAverage: 'Moving average',
    sgs: 'Sequential Gaussian simulation',
  };
  const nCells = $derived(data?.simbox.nActive ?? 0);
  const algOptions = $derived(
    desc.options.algorithms.map((a) => ({
      value: a,
      label: ALG_LABEL[a] ?? a,
      disabled: (isFacies && a !== 'grfs') || (a === 'sgs' && nCells > desc.limits.sgsMaxCells),
    })),
  );
  const algorithm = $derived(p.algorithm ?? 'grfs');
  function newSeed() {
    p.seed = 1 + Math.floor(Math.random() * 99999);
  }

  const dataSummary = $derived(
    counts ? `${fmt.int(counts.nCells)} cells · ${fmt.plural(counts.nWells, 'well')}` : '',
  );
  const analysisSummary = $derived(
    isFacies
      ? `${p.truncation?.rule ?? 'hierarchical'} · ${p.proportions?.mode ?? 'curve'}`
      : [tf.log ? 'log10' : null, vtMode !== 'none' ? `${vtMode} trend` : null, DIST_LABEL[distSource]?.toLowerCase()].filter(Boolean).join(' · '),
  );
</script>

<Group id="data" title="Data" summary={dataSummary}>
  {#if !isFacies}
    <Select label="Scale-up method" bind:value={scaleUp.method as ScaleUpMethod} options={desc.options.scaleUpMethods.map((m) => ({ value: m, label: METHOD_LABEL[m] }))} />
  {:else}
    <p class="hint">Facies logs are blocked by the code with most length in the cell ("most of").</p>
  {/if}
  <div class="pair">
    <span class="lbl">Samples count</span>
    <Segmented
      label="Sample weighting"
      size="sm"
      value={scaleUp.weighting ?? 'length'}
      options={[
        { value: 'length', label: 'As lines' },
        { value: 'equal', label: 'As points' },
      ]}
      onchange={(v) => (scaleUp.weighting = v)}
    />
  </div>
  <div class="pair">
    <NumberField label="Min. samples" value={scaleUp.minSamples ?? 1} min={1} step={1} width="64px" onchange={(v) => (scaleUp.minSamples = v ?? 1)} />
    <NumberField label="Min. coverage" value={scaleUp.minCoverage ?? 0} min={0} max={1} step={0.05} width="64px" onchange={(v) => (scaleUp.minCoverage = v ?? 0)} />
  </div>
  {#if !isFacies}
    <Select label="Bias to facies log" value={scaleUp.biasCurve ?? ''} options={biasOptions} onchange={(v) => (scaleUp.biasCurve = v || null)} />
  {/if}
  <Toggle label="Zone match (sample zone = cell zone)" checked={scaleUp.zoneMatch ?? true} onchange={(v) => (scaleUp.zoneMatch = v)} />

  {#if counts}
    <dl class="counts" class:stale={dataStale}>
      <dt>Samples in the zone's cells</dt><dd>{fmt.int(counts.nSamples)}</dd>
      {#if counts.nMissing}<dt>without a {p.curve ?? 'value'}</dt><dd>−{fmt.int(counts.nMissing)}</dd>{/if}
      {#if counts.nZoneMismatch}<dt>other zone in the log (zone match)</dt><dd>−{fmt.int(counts.nZoneMismatch)}</dd>{/if}
      {#if counts.nBiasDropped}<dt>other facies (bias)</dt><dd>−{fmt.int(counts.nBiasDropped)}</dd>{/if}
      <dt class="strong">Used</dt><dd class="strong">{fmt.int(counts.nUsed)}</dd>
      {#if counts.nCellsDropped}<dt>cells dropped (min. samples / coverage)</dt><dd>−{fmt.int(counts.nCellsDropped)}</dd>{/if}
      <dt class="strong">Blocked cells</dt><dd class="strong">{fmt.int(counts.nCells)} in {fmt.plural(counts.nWells, 'well')}</dd>
    </dl>
  {/if}

  {#if wells.length}
    <table class="mini wells" class:stale={dataStale}>
      <caption>Blocked cells per well · declustering cell {fmt.metres(data?.blocked.declusterCell)}</caption>
      <thead>
        <tr>
          <th>Well</th>
          <th class="num" title="blocked cells (before the data-quality limits)">Cells</th>
          <th class="num" title="cells per layer: above 2 = high-angle / lateral">/layer</th>
          <th class="num" title="share of the cells, counted equally">Share</th>
          <th class="num" title="share of the declustering weight (also the share in the 'raw logs' target: the samples of a cell share its weight)">Decl.</th>
          <th class="num" title="share of the raw log samples, weighted by length only (the 'logs' histogram of the QC)">Raw</th>
          <th class="num" title="share of this well in the target distribution in use">Target</th>
        </tr>
      </thead>
      <tbody>
        {#each wells as w (w.well)}
          <tr class:hl={ui.highlightedWell === w.well} onclick={() => (ui.highlightedWell = ui.highlightedWell === w.well ? null : w.well)}>
            <td class="wname" title={w.well}>
              {w.well}
              {#if w.lateral}<span class="tag" title="places {fmt.num(w.cellsPerLayer)} cells per layer on average: high-angle or horizontal">lateral</span>{/if}
            </td>
            <td class="num">
              {fmt.int(w.nCells)}{#if w.before !== null && w.before !== w.nCells}<span class="was">&nbsp;of {fmt.int(w.before)}</span>{/if}
            </td>
            <td class="num">{fmt.fixed(w.cellsPerLayer, 1)}</td>
            <td class="num">{fmt.pct(w.share)}</td>
            <td class="num">{fmt.pct(w.declusteredShare)}</td>
            <td class="num">{fmt.pct(w.rawSampleShare)}</td>
            <td class="num strong">{w.target === null ? '–' : fmt.pct(w.target)}</td>
          </tr>
        {/each}
        {#each goneWells as w (w.well)}
          <tr class="gone"><td class="wname">{w.well}</td><td class="num">0<span class="was">&nbsp;of {fmt.int(w.nCells)}</span></td><td colspan="5" class="muted">removed by the limits</td></tr>
        {/each}
      </tbody>
    </table>
  {/if}

  <div class="quality">
    <div class="qhead">
      <span class="strong">Data quality</span>
      <span class="hint">global filter: applies to every view</span>
    </div>
    <div class="pair">
      <NumberField label="Max. inclination" unit="°" placeholder="none" min={0} max={90} bind:value={filter.maxInclination} width="64px" />
      <NumberField label="Max. TVD uncertainty" unit="m" placeholder="none" min={0} bind:value={filter.maxTvdUncertainty} width="64px" />
    </div>
    {#if qualityOn && base && data}
      {@const dc = base.blocked.counts.nCells - data.blocked.counts.nCells}
      <p class="hint">
        The limits removed {fmt.int(base.blocked.counts.nUsed - data.blocked.counts.nUsed)} samples and {fmt.int(dc)}
        {dc === 1 ? 'cell' : 'cells'} ({fmt.int(base.blocked.counts.nCells)} → {fmt.int(data.blocked.counts.nCells)}) in this zone.
      </p>
    {:else if qualityOn}
      <p class="hint">Comparing with the unfiltered data…</p>
    {:else}
      <p class="hint">
        No inclination or position-uncertainty limit is set. {#if quality.typeCounts?.horizontal || quality.typeCounts?.highAngle}This project has
          {fmt.int((quality.typeCounts?.horizontal ?? 0) + (quality.typeCounts?.highAngle ?? 0))} high-angle or horizontal wells.{/if}
      </p>
    {/if}
    {#if quality.exclusions.length}<p class="hint">{fmt.plural(quality.exclusions.length, 'exclude-interval')} {filter.applyExclusions ? 'applied' : 'not applied'} (Log viewer).</p>{/if}
  </div>
</Group>

<Group id="analysis" title="Data analysis" summary={analysisSummary}>
  {#if isFacies}
    <Segmented
      label="Truncation rule"
      size="sm"
      value={p.truncation?.rule ?? 'hierarchical'}
      options={[
        { value: 'hierarchical', label: 'Hierarchical' },
        { value: 'ordered', label: 'Ordered' },
      ]}
      onchange={(v) => (p.truncation = { ...(p.truncation ?? {}), rule: v })}
    />
    <Info text={(p.truncation?.rule ?? 'hierarchical') === 'hierarchical'
      ? 'One Gaussian field per facies but the last: bodies in a background, any facies may touch any other.'
      : 'One Gaussian field cut into consecutive bands: a succession where only neighbours in the order touch.'} />
    {#if fcodes.length}
      <table class="mini order">
        <caption>{(p.truncation?.rule ?? 'hierarchical') === 'hierarchical' ? 'Order (last = background)' : 'Order of the succession'} · target fraction</caption>
        <tbody>
          {#each order as code, i (code)}
            {@const c = codeOf(code)}
            {@const df = declFraction(code)}
            <tr>
              <td class="arrows">
                <IconButton icon="chevronDown" size="sm" label="Move {c?.name} down" disabled={i === order.length - 1} onclick={() => move(i, 1)} />
              </td>
              <td><span class="sw" style:background={faciesColor(p.curve, fcodes, code)}></span>{c?.name ?? code}</td>
              <td class="num">
                <NumberField
                  label="Target % of {c?.name}"
                  hideLabel
                  unit="%"
                  min={0}
                  max={100}
                  width="58px"
                  placeholder={df !== null ? fmt.fixed(df * 100, 0) : ''}
                  value={p.proportions?.target?.[String(code)] !== undefined ? Math.round(p.proportions.target[String(code)] * 1000) / 10 : null}
                  onchange={(v) => setTarget(code, v)}
                />
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="hint">
        {#if (p.truncation?.rule ?? 'hierarchical') === 'hierarchical' && data?.facies?.background}
          {@const bg = data.facies.background}
          Background: {bg.name}
          <Info text={`${bg.rule === 'name' ? 'Its name denotes the non-reservoir matrix' : bg.rule === 'abundance' ? 'The most abundant facies; no facies name denotes a matrix' : bg.rule === 'user' ? 'Chosen here' : 'Last in the order'}. Move another facies to the bottom to change it. An empty target is the wells' declustered fraction (the placeholder).`} />
        {/if}
        {#if targetSum !== null && Math.abs(targetSum - 1) > 0.005}Targets sum to {fmt.pct(targetSum)}: rescaled.{/if}
      </p>
    {/if}
    <Select
      label="Proportions"
      value={p.proportions?.mode ?? 'curve'}
      options={[
        { value: 'curve', label: 'Vertical proportion curves' },
        { value: 'constant', label: 'Constant (global fractions)' },
      ]}
      onchange={(v) => (p.proportions = { ...(p.proportions ?? {}), mode: v as 'curve' })}
    />
    {#if (p.proportions?.mode ?? 'curve') === 'curve'}
      <div class="pair">
        <NumberField label="Smoothing (layers)" value={p.proportions?.smooth ?? 2} min={0} step={1} width="58px" onchange={(v) => (p.proportions = { ...(p.proportions ?? {}), smooth: v ?? 2 })} />
        <NumberField label="Prior (cells)" value={p.proportions?.prior ?? 3} min={0} width="58px" onchange={(v) => (p.proportions = { ...(p.proportions ?? {}), prior: v ?? 3 })} />
      </div>
    {/if}
  {:else}
    <Toggle label="log10 transform" checked={tf.log ?? false} onchange={(v) => (tf.log = v)} />
    <div class="pair">
      <span class="lbl">Input truncation</span>
      <NumberField label="Truncate min" hideLabel placeholder="min" value={tf.truncate?.min ?? null} width="64px" onchange={(v) => setTrunc('min', v)} />
      <NumberField label="Truncate max" hideLabel placeholder="max" value={tf.truncate?.max ?? null} width="64px" onchange={(v) => setTrunc('max', v)} />
    </div>
    <div class="pair">
      <Select
        label="Vertical trend"
        value={vtMode === 'user' ? 'none' : vtMode}
        options={[
          { value: 'none', label: 'None' },
          { value: 'data', label: 'From data (smoothed)' },
          { value: 'linear', label: 'Linear' },
        ]}
        onchange={(v) => setVt(v as 'none')}
      />
      {#if vtMode === 'data'}
        <NumberField label="Smooth" value={tf.verticalTrend?.smooth ?? 2} min={0} step={1} width="52px" onchange={(v) => (tf.verticalTrend = { mode: 'data', smooth: v ?? 2 })} />
      {/if}
    </div>
    {#if s.defaults?.diagnostics.verticalTrendR2 !== undefined}
      <p class="hint">Layer means explain {fmt.pct(Math.max(0, s.defaults.diagnostics.verticalTrendR2 ?? 0))} of the variance of the blocked cells (adjusted).</p>
    {/if}
    <div class="pair">
      <span class="lbl">Lateral trend</span>
      <Segmented
        label="Lateral trend"
        size="sm"
        value={tf.lateralTrend?.order ?? 0}
        options={[
          { value: 0, label: 'None' },
          { value: 1, label: 'Plane' },
          { value: 2, label: 'Quadratic' },
        ]}
        onchange={(v) => (tf.lateralTrend = { order: v as 0 })}
      />
    </div>
    <Select label="Target distribution" value={distSource} options={desc.options.distributions.map((d) => ({ value: d, label: DIST_LABEL[d] ?? d }))} onchange={setDist} />
    {#if distSource === 'normal' || distSource === 'lognormal'}
      <div class="pair">
        <NumberField label="Mean" {unit} placeholder="data" value={tf.distribution?.mean ?? null} width="70px" onchange={(v) => (tf.distribution = { ...(tf.distribution ?? { source: distSource }), mean: v })} />
        <NumberField label="Std" {unit} placeholder="data" value={tf.distribution?.std ?? null} width="70px" onchange={(v) => (tf.distribution = { ...(tf.distribution ?? { source: distSource }), std: v })} />
      </div>
    {/if}
    {#if distSource === 'declustered' || distSource === 'logs'}
      <NumberField
        label="Declustering cell"
        unit="m"
        placeholder={data ? fmt.num(data.blocked.declusterCell) : 'auto'}
        value={tf.distribution?.declusterCell ?? null}
        min={1}
        width="80px"
        onchange={(v) => (tf.distribution = { ...(tf.distribution ?? { source: distSource }), declusterCell: v })}
      />
    {/if}
    <div class="pair">
      <span class="lbl">Output range</span>
      <NumberField label="Output min" hideLabel placeholder={tinfo ? (tinfo.outputRange.min === null ? 'none' : fmt.num(tinfo.outputRange.min)) : 'min'} value={tf.outputRange?.min ?? null} width="64px" onchange={(v) => setOut('min', v)} />
      <NumberField label="Output max" hideLabel placeholder={tinfo ? (tinfo.outputRange.max === null ? 'none' : fmt.num(tinfo.outputRange.max)) : 'max'} value={tf.outputRange?.max ?? null} width="64px" onchange={(v) => setOut('max', v)} />
    </div>
    {#if data?.groups.length}
      <table class="mini" class:stale={dataStale}>
        <caption>Fitted transform{data.groups.length > 1 ? 's per facies' : ''}</caption>
        <thead>
          <tr><th></th><th class="num">n</th><th class="num" title="naive mean of the working variable">mean</th><th class="num" title="declustered mean">decl.</th><th class="num" title="std of the blocked normal scores (1 when the data are the target)">σ score</th></tr>
        </thead>
        <tbody>
          {#each data.groups as g (g.facies)}
            {@const t = g.transform}
            <tr>
              <td>{g.facies === null ? (t.log ? 'log10 ' : '') + (p.curve ?? 'value') : (desc.properties.find((x) => x.name === p.perFacies?.property)?.codes.find((c) => c.code === g.facies)?.name ?? g.facies)}</td>
              <td class="num">{fmt.int(t.nData)}{t.nDropped ? ` (−${t.nDropped})` : ''}</td>
              <td class="num">{fmt.num(t.workingMoments.naive.mean)}</td>
              <td class="num">{fmt.num(t.workingMoments.declustered.mean)}</td>
              <td class="num">{fmt.fixed(t.normalScores.std, 2)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if tinfo?.truncate.nClipped}<p class="hint">{fmt.int(tinfo.truncate.nClipped)} blocked values truncated.</p>{/if}
    {/if}
  {/if}
</Group>

<VariogramGroup {desc} {data} {isFacies} />

<Group id="algorithm" title="Algorithm and seed" summary="{isFacies ? 'truncated Gaussian' : (ALG_LABEL[algorithm] ?? algorithm).split(' (')[0]} · seed {p.seed ?? 1}">
  {#if isFacies}
    <p class="hint">Facies: truncated Gaussian simulation (FFT moving average fields, Gibbs-sampled at the wells).</p>
    <NumberField label="Gibbs sweeps" value={p.truncation?.sweeps ?? 20} min={10} max={500} step={1} width="58px" onchange={(v) => (p.truncation = { ...(p.truncation ?? {}), sweeps: Math.min(500, Math.max(10, v ?? 20)) })} />
    <p class="hint">At least 10; doubled automatically (up to 500) while two chains disagree. A gaussian facies variogram needs a nugget of at least 0.05.</p>
  {:else}
    <Select label="Algorithm" value={algorithm} options={algOptions} onchange={(v) => (p.algorithm = v)} />
    {#if algorithm === 'kriging'}
      <div class="pair">
        <Segmented label="Kriging type" size="sm" value={p.kriging?.type ?? 'simple'} options={[{ value: 'simple', label: 'Simple' }, { value: 'ordinary', label: 'Ordinary' }]} onchange={(v) => (p.kriging = { ...(p.kriging ?? {}), type: v })} />
      </div>
      <Select
        label="Kriging variance"
        value={p.kriging?.variance ?? 'auto'}
        options={[
          { value: 'auto', label: 'Auto (exact when affordable)' },
          { value: 'exact', label: 'Exact' },
          { value: 'monteCarlo', label: 'Monte Carlo (30 errors)' },
          { value: 'none', label: 'None (fast)' },
        ]}
        onchange={(v) => (p.kriging = { ...(p.kriging ?? {}), variance: v })}
      />
      <p class="hint">Kriging returns the estimate (the conditional median after back-transform), not a realisation: smooth by design. The variance can take a few seconds.</p>
    {:else if algorithm === 'movingAverage'}
      <div class="pair">
        <NumberField label="Power" value={p.movingAverage?.power ?? 2} min={0} width="52px" onchange={(v) => (p.movingAverage = { ...(p.movingAverage ?? {}), power: v ?? 2 })} />
        <NumberField label="Radius (ranges)" value={p.movingAverage?.radius ?? 2} min={0.1} width="52px" onchange={(v) => (p.movingAverage = { ...(p.movingAverage ?? {}), radius: v ?? 2 })} />
      </div>
      <p class="hint">Inverse-distance interpolation in units of the variogram ranges: a deterministic comparison, no variance model.</p>
    {:else if algorithm === 'sgs'}
      <NumberField label="Max. neighbours" value={p.sgs?.maxNeighbours ?? 24} min={4} step={1} width="58px" onchange={(v) => (p.sgs = { maxNeighbours: v ?? 24 })} />
      <p class="hint">Reference implementation, slow (10 000 - 25 000 cells/s); limited to {fmt.int(desc.limits.sgsMaxCells)} cells.</p>
    {:else}
      <p class="hint">FFT moving-average field conditioned by kriging with all well cells: exact conditional simulation, one realisation of many.</p>
    {/if}
    {#if nCells > desc.limits.sgsMaxCells}<p class="hint">SGS is off: the zone has {fmt.int(nCells)} cells (limit {fmt.int(desc.limits.sgsMaxCells)}).</p>{/if}
  {/if}
  {#if algorithm !== 'kriging' && algorithm !== 'movingAverage'}
    <div class="pair">
      <NumberField label="Seed" value={p.seed ?? 1} min={0} step={1} width="74px" onchange={(v) => (p.seed = Math.round(v ?? 1))} />
      <Button size="sm" variant="ghost" icon="refresh" onclick={newSeed}>New seed</Button>
    </div>
    <div class="pair">
      <NumberField label="Realisation" value={modeling.realization} min={0} step={1} width="58px" onchange={(v) => (modeling.realization = Math.max(0, Math.round(v ?? 0)))} />
      <span class="hint">index r of (seed, r): r = 0 is the first member of a set</span>
    </div>
  {/if}
  <div class="pair">
    <Button size="sm" variant="ghost" onclick={onrepropose}>Re-propose all parameters from the data</Button>
  </div>
</Group>

<style>
  .pair {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .lbl {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .strong {
    font-weight: 600;
    color: var(--ink);
  }
  .muted {
    color: var(--ink-2);
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .counts {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 1px 8px;
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .counts dd {
    margin: 0;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .stale {
    opacity: 0.6;
  }
  .mini {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-xs);
  }
  .mini caption {
    text-align: left;
    color: var(--ink-2);
    padding-bottom: 3px;
  }
  .mini th {
    text-align: left;
    font-weight: 500;
    color: var(--ink-2);
    border-bottom: 1px solid var(--border);
    padding: 2px 4px;
  }
  .mini td {
    padding: 2px 4px;
    border-bottom: 1px solid var(--border);
  }
  .mini .num {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .wells tbody tr {
    cursor: pointer;
  }
  .wells tbody tr:hover {
    background: var(--surface-hover);
  }
  .wells tr.hl {
    background: var(--accent-wash);
  }
  .wname {
    max-width: 110px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .tag {
    font-size: 10px;
    padding: 0 4px;
    border-radius: 6px;
    background: var(--surface-2);
    border: 1px solid var(--status-warning);
    color: var(--ink);
    margin-left: 3px;
  }
  .was {
    color: var(--ink-2);
  }
  .gone td {
    color: var(--ink-2);
  }
  .quality {
    display: flex;
    flex-direction: column;
    gap: 6px;
    border-top: 1px solid var(--border);
    padding-top: 8px;
  }
  .qhead {
    display: flex;
    gap: 8px;
    align-items: baseline;
  }
  .sw {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 5px;
    vertical-align: -1px;
  }
  .order td {
    vertical-align: middle;
  }
  .arrows {
    width: 26px;
  }
</style>
