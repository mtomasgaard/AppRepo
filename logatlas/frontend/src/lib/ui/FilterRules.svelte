<!--
  The filter rules that can empty a result, each in a few words with a button that removes it
  (UX-28): for empty states, so "nothing here" says which rule did it.

    <EmptyState title="No PHIT values left" icon="filter"><FilterRules /></EmptyState>
-->
<script lang="ts">
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import Icon from './Icon.svelte';

  interface Rule {
    text: string;
    remove: () => void;
  }
  const rules = $derived.by<Rule[]>(() => {
    const out: Rule[] = [];
    filter.cutoffs.forEach((c, i) => {
      if (!c.curve || (c.min == null && c.max == null)) return;
      const text = c.min != null && c.max != null ? `${fmt.num(c.min)} ≤ ${c.curve} ≤ ${fmt.num(c.max)}` : c.min != null ? `${c.curve} ≥ ${fmt.num(c.min)}` : `${c.curve} ≤ ${fmt.num(c.max)}`;
      out.push({ text, remove: () => (filter.cutoffs = filter.cutoffs.filter((_, k) => k !== i)) });
    });
    if (filter.maxInclination != null) out.push({ text: `incl. ≤ ${fmt.deg(filter.maxInclination)}`, remove: () => (filter.maxInclination = null) });
    if (filter.maxTvdUncertainty != null) out.push({ text: `TVDUNC ≤ ${fmt.num(filter.maxTvdUncertainty)} m`, remove: () => (filter.maxTvdUncertainty = null) });
    if (filter.wellTypes) out.push({ text: `well types: ${filter.wellTypes.join(', ')}`, remove: () => (filter.wellTypes = null) });
    filter.selections.forEach((r, i) =>
      out.push({ text: `${r.mode === 'keep' ? 'only' : 'without'} ${r.label || 'a selection'}`, remove: () => (filter.selections = filter.selections.filter((_, k) => k !== i)) }),
    );
    const nz = project.summary?.zones.length ?? 0;
    if (filter.zones && filter.activeZones.length < nz) out.push({ text: fmt.plural(filter.activeZones.length, 'zone'), remove: () => (filter.zones = null) });
    if (filter.wells) out.push({ text: fmt.plural(filter.wells.length, 'well'), remove: () => (filter.wells = null) });
    return out;
  });
</script>

{#if rules.length}
  <div class="rules" data-filter-rules>
    {#each rules as r (r.text)}
      <span class="rule">{r.text}<button type="button" aria-label="Remove {r.text}" title="Remove this rule" onclick={r.remove}><Icon name="x" size={12} /></button></span>
    {/each}
  </div>
{/if}

<style>
  .rules {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 6px;
  }
  .rule {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 2px 1px 8px;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  button {
    display: grid;
    place-items: center;
    width: 18px;
    height: 18px;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
  }
  button:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
</style>
