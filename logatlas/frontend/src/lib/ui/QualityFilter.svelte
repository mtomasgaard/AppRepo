<!--
  "Data quality" part of the global filter: which wells / hole sections / intervals are
  trusted enough to use, and how samples are weighted. Horizontal and high-angle sections
  are where this matters most. State lives in $lib/state/filter.svelte and quality.svelte.
-->
<script lang="ts">
  import { filter } from '$lib/state/filter.svelte';
  import { quality, WELL_TYPES } from '$lib/state/quality.svelte';
  import { fmt } from '$lib/charts/fmt';
  import type { WellType } from '$lib/api/types.quality';
  import NumberField from './NumberField.svelte';
  import Segmented from './Segmented.svelte';
  import Toggle from './Toggle.svelte';
  import IconButton from './IconButton.svelte';
  import Button from './Button.svelte';
  import Icon from './Icon.svelte';
  import ErrorNotice from './ErrorNotice.svelte';
  import { keepInViewport } from './popover';

  let open = $state(false);
  let root = $state<HTMLDivElement>();
  let advanced = $state(false);

  const counts = $derived(quality.typeCounts);
  const typesOn = $derived(new Set<WellType>(filter.wellTypes ?? WELL_TYPES.map((t) => t.type)));
  function toggleType(t: WellType) {
    const next = new Set(typesOn);
    if (next.has(t)) next.delete(t);
    else next.add(t);
    // an empty selection would silently empty every chart: treat it as "all"
    filter.wellTypes = next.size === 0 || next.size === WELL_TYPES.length ? null : WELL_TYPES.map((x) => x.type).filter((x) => next.has(x));
  }

  const maxUncInProject = $derived(
    Math.max(0, ...(quality.geometry?.wells ?? []).map((w) => w.maxTvdUncertainty ?? 0)),
  );
  const steepWells = $derived((counts?.highAngle ?? 0) + (counts?.horizontal ?? 0));

  const WEIGHTS = [
    { value: 'md', label: 'Along hole' },
    { value: 'tvd', label: 'Vertical thickness' },
    { value: 'equal', label: 'Equal' },
  ] as const;
  const weightHint = $derived(
    filter.weighting === 'md'
      ? 'Each sample counts by the length of hole it represents. A long lateral counts for its full length and can dominate pooled statistics - the filter bar warns when it does.'
      : filter.weighting === 'tvd'
        ? 'Each sample counts by its vertical thickness, so a horizontal section adds almost nothing to averages.'
        : 'Every sample counts once, whatever its spacing.',
  );

  // survey-error assumptions behind TVDUNC (edited as a draft, applied on demand)
  let inclDraft = $state<number | null>(null);
  let depthPctDraft = $state<number | null>(null);
  $effect(() => {
    const pu = quality.edits?.positionUncertainty;
    inclDraft = pu ? pu.inclinationDeg : null;
    depthPctDraft = pu ? +(pu.depthFraction * 100).toFixed(4) : null;
  });
  const draftDirty = $derived.by(() => {
    const pu = quality.edits?.positionUncertainty;
    if (!pu || inclDraft == null || depthPctDraft == null) return false;
    return Math.abs(inclDraft - pu.inclinationDeg) > 1e-9 || Math.abs(depthPctDraft / 100 - pu.depthFraction) > 1e-12;
  });
  function applyUncertainty() {
    if (inclDraft == null || depthPctDraft == null) return;
    void quality.setPositionUncertainty({ inclinationDeg: inclDraft, depthFraction: depthPctDraft / 100 });
  }

  const chips = $derived.by(() => {
    const out: string[] = [];
    if (filter.wellTypes) out.push(filter.wellTypes.map((t) => WELL_TYPES.find((x) => x.type === t)!.label).join(' + '));
    if (filter.maxInclination != null) out.push(`≤ ${fmt.num(filter.maxInclination)}°`);
    if (filter.maxTvdUncertainty != null) out.push(`± ${fmt.num(filter.maxTvdUncertainty)} m`);
    if (filter.weighting !== 'md') out.push(filter.weighting === 'tvd' ? 'Vertical weighting' : 'Equal weighting');
    const nEx = quality.exclusions.length;
    if (nEx) out.push(filter.applyExclusions ? fmt.plural(nEx, 'exclusion') : `${fmt.plural(nEx, 'exclusion')} off`);
    return out;
  });

  function onWindowPointer(e: PointerEvent) {
    if (open && root && !root.contains(e.target as Node)) open = false;
  }
</script>

<svelte:window onpointerdown={onWindowPointer} />

{#if quality.available}
  <div class="q" bind:this={root}>
    <button type="button" class="q-btn" aria-expanded={open} aria-haspopup="dialog" onclick={() => (open = !open)}>
      <span class="pre">Data quality</span>
      {#if chips.length === 0}
        <span class="none">All data</span>
      {:else}
        {#each chips as c (c)}<span class="chip num">{c}</span>{/each}
      {/if}
      <Icon name="chevronDown" size={14} />
    </button>

    {#if open}
      <div class="pop" use:keepInViewport role="dialog" aria-label="Data quality" tabindex="-1" onkeydown={(e) => e.key === 'Escape' && (open = false)}>
        <p class="lead">
          Choose which data every statistic, variogram, map and model may use. Logs from high-angle and
          horizontal hole are the least reliable, and their vertical position the least certain.
        </p>

        <section>
          <h4>Well path</h4>
          <div class="types" role="group" aria-label="Well path types">
            {#each WELL_TYPES as t (t.type)}
              {@const n = counts?.[t.type] ?? 0}
              <button
                type="button"
                class="type"
                class:on={typesOn.has(t.type)}
                aria-pressed={typesOn.has(t.type)}
                disabled={n === 0}
                title={t.hint}
                onclick={() => toggleType(t.type)}
              >
                {t.label}<span class="n num">{n}</span>
              </button>
            {/each}
          </div>
          <p class="hint">A well's type is the steepest kind of hole that makes up a real part of its path.</p>
        </section>

        <section>
          <h4>Hole inclination</h4>
          <div class="line">
            <NumberField label="Maximum inclination" bind:value={filter.maxInclination} min={0} max={180} placeholder="no limit" unit="°" width="104px" />
            <div class="presets" role="group" aria-label="Inclination presets">
              {#each [45, 60, 75] as p (p)}
                <button type="button" class="preset" class:on={filter.maxInclination === p} onclick={() => (filter.maxInclination = filter.maxInclination === p ? null : p)}>≤ {p}°</button>
              {/each}
            </div>
          </div>
          <p class="hint">
            Drops samples from hole steeper than this (0° vertical, 90° horizontal){steepWells ? ` — ${fmt.plural(steepWells, 'well')} here ${steepWells === 1 ? 'has' : 'have'} high-angle or horizontal sections` : ''}.
            The wells stay in; only their steep sections go.
          </p>
        </section>

        <section>
          <h4>Vertical position uncertainty</h4>
          <div class="line">
            <NumberField label="Maximum uncertainty (1σ)" bind:value={filter.maxTvdUncertainty} min={0} placeholder="no limit" unit="m" width="104px" />
            {#if maxUncInProject > 0}<span class="note num">up to {fmt.fixed(maxUncInProject, 1)} m in this project</span>{/if}
          </div>
          <p class="hint">
            Drops samples whose depth is known less well than this (1σ, relative to a perfect reference;
            survey ellipses are usually quoted at 2σ or more). The estimate grows along the hole with
            lateral reach: inclination error × horizontal displacement, plus a depth-proportional term.
            Wells whose path is only approximated from picks add 10 % of the distance to the nearest pick,
            so their uncertainty is not misleadingly small. Compare it with the zone and layer thickness.
          </p>
          <button type="button" class="link" aria-expanded={advanced} onclick={() => (advanced = !advanced)}>
            <Icon name={advanced ? 'chevronDown' : 'chevronRight'} size={12} /> Survey error assumptions
          </button>
          {#if advanced}
            <div class="line">
              <NumberField label="Inclination error (1σ)" bind:value={inclDraft} min={0} max={5} unit="°" width="96px" />
              <NumberField label="Depth error (1σ)" bind:value={depthPctDraft} min={0} max={5} unit="%" width="96px" />
              <Button size="sm" disabled={!draftDirty || quality.saving} onclick={applyUncertainty}>Apply</Button>
            </div>
            <p class="hint">
              Recomputes the TVDUNC curve of every well. Defaults: 0.22° and 0.056 % of depth, indicative of a
              basic MWD survey including BHA sag (ISCWSA MWD model: sag 0.2°, misalignment 0.1°, depth scale 5.6e-4).
            </p>
          {/if}
        </section>

        <section>
          <h4>Sample weighting</h4>
          <Segmented label="Sample weighting" bind:value={filter.weighting} options={WEIGHTS} size="sm" />
          <p class="hint">{weightHint}</p>
        </section>

        <section>
          <h4>Manual exclusions</h4>
          {#if quality.exclusions.length === 0}
            <p class="hint">None. Mark an interval in the Log viewer to exclude it from all analysis.</p>
          {:else}
            <Toggle label="Apply the {fmt.plural(quality.exclusions.length, 'exclusion')}" bind:checked={filter.applyExclusions} />
            <ul class="ex">
              {#each quality.exclusions as ex, i (i)}
                <li class:off={!filter.applyExclusions}>
                  <span class="w">{ex.well}</span>
                  <span class="num">{fmt.num(ex.mdMin)}–{fmt.num(ex.mdMax)} m MD</span>
                  <span class="what">{ex.curves.length ? ex.curves.join(', ') : 'all curves'}</span>
                  <span class="why" title={ex.reason}>{ex.reason || '—'}</span>
                  <IconButton icon="x" label="Remove exclusion on {ex.well}" size="sm" onclick={() => void quality.removeExclusion(i)} />
                </li>
              {/each}
            </ul>
          {/if}
        </section>

        {#if quality.error}<ErrorNotice error={quality.error} />{/if}

        <div class="foot">
          <span class="saved">{quality.edits?.savedTo ? 'Exclusions are saved with the project' : ''}</span>
          <Button size="sm" onclick={() => (open = false)}>Done</Button>
        </div>
      </div>
    {/if}
  </div>
{/if}

<style>
  .q {
    position: relative;
  }
  .q-btn {
    display: flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 8px 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    cursor: pointer;
    max-width: 460px;
    overflow: hidden;
  }
  .q-btn:hover {
    border-color: var(--axis);
  }
  .q-btn :global(svg) {
    color: var(--ink-2);
    flex: none;
  }
  .pre {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .none {
    color: var(--ink);
    white-space: nowrap;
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
    width: 468px;
    max-height: min(78vh, 720px);
    overflow-y: auto;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .lead,
  .hint {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    line-height: 1.45;
  }
  section {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
  }
  h4 {
    margin: 0;
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
  }
  .line {
    display: flex;
    align-items: flex-end;
    gap: 10px;
    flex-wrap: wrap;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    padding-bottom: 6px;
  }
  .types,
  .presets {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .type,
  .preset {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink-2);
    cursor: pointer;
    font: inherit;
  }
  .type.on,
  .preset.on {
    background: var(--accent-wash);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .type:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .type .n {
    font-size: var(--fs-sm);
    opacity: 0.8;
  }
  .link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    align-self: flex-start;
    border: 0;
    background: none;
    padding: 0;
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .link:hover {
    color: var(--ink);
  }
  .ex {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
  }
  .ex li {
    display: grid;
    grid-template-columns: minmax(70px, auto) auto minmax(60px, auto) 1fr auto;
    align-items: center;
    gap: 10px;
    padding: 4px 0;
    border-top: 1px solid var(--border);
    font-size: var(--fs-sm);
  }
  .ex li.off {
    opacity: 0.5;
  }
  .ex .w {
    font-weight: 600;
  }
  .ex .what,
  .ex .why {
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 0 12px;
    margin-bottom: -12px;
    border-top: 1px solid var(--border);
    /* Done stays in reach while the body scrolls (UX-19) */
    position: sticky;
    bottom: -12px;
    background: var(--surface);
  }
  .saved {
    color: var(--ink-3);
    font-size: var(--fs-sm);
  }
</style>
