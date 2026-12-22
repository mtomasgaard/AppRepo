<!--
  The global filter row: wells, zones, cutoffs, and a live summary. Scopes every
  analysis view below it (state lives in $lib/state/filter.svelte).
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { createQuery } from '$lib/api/query.svelte';
  import { zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import type { Cutoff, FilterSummary } from '$lib/api/types';
  import MultiSelect from './MultiSelect.svelte';
  import Select from './Select.svelte';
  import NumberField from './NumberField.svelte';
  import IconButton from './IconButton.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import QualityFilter from './QualityFilter.svelte';
  import SelectionChips from '$lib/link/SelectionChips.svelte';
  import { keepInViewport } from './popover';

  const s = $derived(project.summary!);

  const wellItems = $derived(
    s.wells.map((w) => ({ value: w.name, hint: w.nSamples ? undefined : 'no logs' })),
  );
  const zoneItems = $derived(
    s.zones.map((z) => ({ value: z.name, color: zoneColor(z.name), hint: fmt.plural(z.nWells, 'well') })),
  );
  const continuous = $derived(s.curves.filter((c) => c.kind === 'continuous'));
  /** cutoffs typed by the user (the Data quality control adds its own INCL / TVDUNC limits) */
  const userCuts = $derived(
    filter.cutoffs.filter((c) => c.curve && (Number.isFinite(c.min as number) || Number.isFinite(c.max as number))),
  );

  // MultiSelect works on explicit lists; null in the filter means "all".
  const wellsValue = $derived(filter.wells ?? s.wells.map((w) => w.name));
  const zonesValue = $derived(filter.zones ?? s.zones.map((z) => z.name));
  function setWells(v: string[]) {
    filter.wells = v.length === s.wells.length ? null : v;
  }
  function setZones(v: string[]) {
    filter.zones = v.length === s.zones.length ? null : v;
  }

  let cutOpen = $state(false);
  let cutRoot = $state<HTMLDivElement>();
  function addCutoff() {
    const used = new Set(filter.cutoffs.map((c) => c.curve));
    const pick = continuous.find((c) => c.family === 'vsh' && !used.has(c.name)) ?? continuous.find((c) => !used.has(c.name));
    filter.cutoffs.push({ curve: pick?.name ?? '', min: null, max: null });
  }
  function cutLabel(c: Cutoff) {
    const unit = project.curve(c.curve)?.unit;
    const hasMin = c.min != null && Number.isFinite(c.min);
    const hasMax = c.max != null && Number.isFinite(c.max);
    if (hasMin && hasMax) return `${fmt.num(c.min)} ≤ ${c.curve} ≤ ${fmt.num(c.max)}`;
    if (hasMin) return `${c.curve} ≥ ${fmt.num(c.min)}${unit && unit !== 'v/v' ? ' ' + unit : ''}`;
    if (hasMax) return `${c.curve} ≤ ${fmt.num(c.max)}${unit && unit !== 'v/v' ? ' ' + unit : ''}`;
    return null;
  }
  const validCuts = $derived(userCuts);

  const isDefault = $derived.by(() => {
    const dz = filter.defaultZones();
    return (
      filter.wells === null &&
      JSON.stringify(filter.zones) === JSON.stringify(dz) &&
      validCuts.length === 0 &&
      filter.wellTypes === null &&
      filter.maxInclination === null &&
      filter.maxTvdUncertainty === null &&
      filter.weighting === 'md' &&
      filter.applyExclusions &&
      filter.selections.length === 0
    );
  });

  // Live sample count when the backend offers it (`filter_summary`), else from the summary.
  const counts = createQuery<Partial<FilterSummary> & { nSamples: number }>(() =>
    project.has('filter_summary') ? { method: 'filter_summary', params: { filter: filter.value } } : null,
  );
  const nWells = $derived(counts.data?.nWells ?? filter.activeWells.length);

  /**
   * With along-hole (or per-sample) weighting a lateral can carry most of every pooled statistic.
   * Say so when high-angle hole or a single well holds more than `dominanceWarning` of the weight,
   * and offer the switch to vertical-thickness weighting.
   */
  const dominance = $derived.by(() => {
    const c = counts.data;
    if (!c || filter.weighting === 'tvd' || c.dominanceWarning == null) return null;
    const lim = c.dominanceWarning;
    const high = c.highAngleShare ?? 0;
    const top = (c.nWells ?? 0) > 1 ? c.topWell : null;
    if (high <= lim && !(top && top.share > lim)) return null;
    const parts: string[] = [];
    if (high > lim) parts.push(`${fmt.pct(high)} of the weight is high-angle hole (> ${c.highAngleDeg ?? 60}°)`);
    if (top && top.share > lim) parts.push(`${fmt.pct(top.share)} comes from ${top.well}`);
    return {
      short: top && top.share > lim ? `${fmt.pct(top.share)} from ${top.well}` : `${fmt.pct(high)} high-angle`,
      text: `${parts.join('; ')} - with ${filter.weighting === 'md' ? 'along-hole' : 'per-sample'} weighting it dominates every pooled statistic, trend and histogram. Click to weight samples by vertical thickness instead (horizontal hole then counts little), or add an INCL cutoff in Data quality.`,
    };
  });

  function onWindowPointer(e: PointerEvent) {
    if (cutOpen && cutRoot && !cutRoot.contains(e.target as Node)) cutOpen = false;
  }
</script>

<svelte:window onpointerdown={onWindowPointer} />

<div class="bar" role="toolbar" aria-label="Global filter">
  <span class="fic" title="These filters apply to every analysis view"><Icon name="filter" size={15} /></span>
  <MultiSelect label="Wells" noun="wells" items={wellItems} value={wellsValue} onchange={setWells} width="190px" />
  <MultiSelect label="Zones" noun="zones" items={zoneItems} value={zonesValue} onchange={setZones} width="210px" />

  <div class="cuts" bind:this={cutRoot}>
    <button
      type="button"
      class="cut-btn"
      aria-expanded={cutOpen}
      aria-haspopup="dialog"
      onclick={() => {
        cutOpen = !cutOpen;
        if (cutOpen && filter.cutoffs.length === 0) addCutoff();
      }}
    >
      <span class="pre">Cutoffs</span>
      {#if validCuts.length === 0}
        <span class="none">None</span>
      {:else}
        {#each validCuts as c, i (i)}
          <span class="chip num">{cutLabel(c)}</span>
        {/each}
      {/if}
      <Icon name="chevronDown" size={14} />
    </button>
    {#if cutOpen}
      <div class="pop" use:keepInViewport role="dialog" aria-label="Cutoffs" tabindex="-1" onkeydown={(e) => e.key === 'Escape' && (cutOpen = false)}>
        <p class="hint">Keep samples whose curve value lies within the limits. Leave a limit empty for none.</p>
        {#each filter.cutoffs as cut, i (i)}
          {@const info = project.curve(cut.curve)}
          <div class="row">
            <Select label="Curve" hideLabel bind:value={cut.curve} options={continuous.map((c) => c.name)} width="110px" />
            <NumberField label="Minimum {cut.curve}" hideLabel bind:value={cut.min} placeholder="min" unit={info?.unit} width="96px" />
            <span class="le">≤ {cut.curve} ≤</span>
            <NumberField label="Maximum {cut.curve}" hideLabel bind:value={cut.max} placeholder="max" unit={info?.unit} width="96px" />
            <IconButton icon="x" label="Remove cutoff" size="sm" onclick={() => filter.cutoffs.splice(i, 1)} />
          </div>
        {/each}
        <div class="pop-foot">
          <Button size="sm" icon="plus" variant="ghost" onclick={addCutoff}>Add cutoff</Button>
          <Button size="sm" onclick={() => (cutOpen = false)}>Done</Button>
        </div>
      </div>
    {/if}
  </div>

  <QualityFilter />
  <SelectionChips />

  {#if !isDefault}
    <Button size="sm" variant="ghost" icon="refresh" onclick={() => filter.reset()} title="Back to the project defaults">Reset</Button>
  {/if}

  <!-- warning, grid progress and counts share one right-hand group that may shrink but never adds
       a row: the bar keeps its height when the warning comes and goes (UX-18) -->
  <div class="right">
    {#if project.gridBusy}
      <span class="gridchip" role="status" title="Reading the project's 3D grid in the background; the grid views use it when it is in" data-grid-loading>
        <span class="spinner" aria-hidden="true"></span>grid loading
      </span>
    {/if}
    {#if dominance}
      <button type="button" class="dominance" title={dominance.text} aria-label="{dominance.short}: weight by vertical thickness" onclick={() => (filter.weighting = 'tvd')}>
        <Icon name="warning" size={14} />
        <span class="dt">{dominance.short}</span>
        <span class="act">TVD weight</span>
      </button>
    {/if}
    <div class="summary num" aria-live="polite" class:stale={counts.stale}>
      {fmt.plural(nWells, 'well')}
      <span class="sep">·</span>
      {fmt.plural(filter.activeZones.length, 'zone')}
      {#if counts.data}
        <span class="sep">·</span>
        {fmt.plural(counts.data.nSamples, 'sample')}
      {/if}
    </div>
  </div>
</div>

<style>
  .bar {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 48px;
    padding: 8px 20px 8px 16px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
    position: relative;
    z-index: 20;
  }
  .fic {
    color: var(--ink-2);
    display: grid;
    place-items: center;
    width: 20px;
  }
  .cuts {
    position: relative;
  }
  .cut-btn {
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 8px 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    cursor: pointer;
    max-width: 420px;
    overflow: hidden;
  }
  .cut-btn:hover {
    border-color: var(--axis);
  }
  .cut-btn :global(svg) {
    color: var(--ink-2);
    flex: none;
  }
  .pre {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .none {
    color: var(--ink);
  }
  .chip {
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--accent-wash);
    color: var(--accent-ink);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .pop {
    position: absolute;
    top: calc(100% + 4px);
    left: 0;
    z-index: 50;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: max-content;
  }
  .hint {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    max-width: 440px;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .le {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    min-width: 76px;
    text-align: center;
    white-space: nowrap;
  }
  .pop-foot {
    display: flex;
    justify-content: space-between;
    padding-top: 6px;
    border-top: 1px solid var(--border);
  }
  .right {
    margin-left: auto;
    flex: 1 1 260px;
    min-width: 0;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    overflow: hidden;
    container-type: inline-size;
  }
  /* little room: the warning keeps its icon and its short text, then the icon alone (the title and the
     click stay), and the counts are never drawn over */
  @container (max-width: 400px) {
    .dominance .act {
      display: none;
    }
  }
  @container (max-width: 310px) {
    .dominance .dt {
      display: none;
    }
  }
  .gridchip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .spinner {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .dt {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .dominance {
    min-width: 0;
    flex: 0 1 auto;
    overflow: hidden;
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--status-warning);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-sm);
    cursor: pointer;
    white-space: nowrap;
  }
  .dominance :global(svg) {
    color: var(--status-warning);
    flex: none;
  }
  .dominance .act {
    color: var(--accent-ink);
    text-decoration: underline;
  }
  .dominance:hover {
    background: var(--surface-hover);
  }
  .summary {
    flex: none;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
    transition: opacity 0.2s;
  }
  .summary.stale {
    opacity: 0.55;
  }
  .sep {
    margin: 0 4px;
    color: var(--ink-3);
  }
</style>
