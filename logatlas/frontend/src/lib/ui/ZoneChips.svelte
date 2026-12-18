<!--
  Zone chips: a compact, always-visible way to change the GLOBAL zone selection from inside
  a view (same state as the filter bar's Zones control - $lib/state/filter.svelte).

    <ZoneChips />                         all project zones
    <ZoneChips zones={zonesInThisWell} /> only these (stratigraphic order is kept)

  Click toggles a zone; Alt-click (or double-click) keeps only that zone; "All" selects every
  listed zone. The last selected zone cannot be switched off (an empty selection would blank
  every view).
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import { zoneColor } from '$lib/charts/colors';

  interface Props {
    /** zone names to offer; default: every zone of the project */
    zones?: string[];
    label?: string;
    /** smaller chips for tight panels */
    compact?: boolean;
  }
  let { zones, label = 'Zones', compact = false }: Props = $props();

  const all = $derived((project.summary?.zones ?? []).map((z) => z.name));
  const listed = $derived(zones ? all.filter((z) => zones.includes(z)) : all);
  const selected = $derived(new Set(filter.zones ?? all));
  const allListedOn = $derived(listed.every((z) => selected.has(z)));

  function commit(next: Set<string>) {
    if (next.size === 0) return;
    filter.zones = next.size === all.length ? null : all.filter((z) => next.has(z));
  }
  function toggle(z: string, only: boolean) {
    if (only) return commit(new Set([z]));
    const next = new Set(selected);
    if (next.has(z)) next.delete(z);
    else next.add(z);
    commit(next);
  }
  function selectAllListed() {
    commit(new Set([...selected, ...listed]));
  }
</script>

{#if listed.length}
  <div class="zc" class:compact role="group" aria-label={label}>
    {#if label}<span class="lbl">{label}</span>{/if}
    {#each listed as z (z)}
      <button
        type="button"
        class="chip"
        class:on={selected.has(z)}
        aria-pressed={selected.has(z)}
        title="{z} - click to toggle, Alt-click or double-click to show only this zone"
        onclick={(e) => toggle(z, e.altKey)}
        ondblclick={() => toggle(z, true)}
      >
        <span class="sw" style:background={zoneColor(z)}></span>{z}
      </button>
    {/each}
    {#if !allListedOn}
      <button type="button" class="all" onclick={selectAllListed}>All</button>
    {/if}
  </div>
{/if}

<style>
  .zc {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 4px 6px;
  }
  .lbl {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    margin-right: 2px;
  }
  .chip,
  .all {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 24px;
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: 12px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    white-space: nowrap;
    cursor: pointer;
  }
  .compact .chip,
  .compact .all {
    height: 20px;
    padding: 0 6px;
    gap: 5px;
  }
  .chip:not(.on) {
    color: var(--ink-3);
    border-color: var(--border);
    background: transparent;
  }
  .chip:not(.on) .sw {
    opacity: 0.35;
  }
  .chip:hover,
  .all:hover {
    border-color: var(--axis);
  }
  .sw {
    width: 8px;
    height: 8px;
    border-radius: 2px;
    flex: none;
  }
  .all {
    color: var(--ink-2);
    border-style: dashed;
  }
</style>
