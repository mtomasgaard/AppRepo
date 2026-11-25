<!--
  Header strip of the loaded grid: name, dimensions, active cells, zones with K ranges,
  properties with their linked log curves, and the Unload action.
-->
<script lang="ts">
  import type { GridSummary } from '$lib/api/types.grid';
  import { zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { loader, unloadGrid } from './qc.svelte';

  interface Props {
    grid: GridSummary;
  }
  let { grid }: Props = $props();

  const ZONE_SOURCE: Record<GridSummary['zoneSource'], string> = {
    manifest: 'zones from the project manifest',
    subgridNames: 'zones from ROFF subgrid names',
    subgridOrder: 'zones matched to ROFF subgrids by order',
    none: 'un-zoned grid: layers are selected by K range',
  };
  const [ni, nj, nk] = $derived(grid.dimensions);
</script>

<header class="strip">
  <div class="id">
    <span class="badge"><Icon name="layers" size={18} /></span>
    <div class="titles">
      <h1 title={grid.files.geometry ?? undefined}>{grid.name}</h1>
      <p class="meta num">
        {fmt.int(ni)} × {fmt.int(nj)} × {fmt.int(nk)} cells · {fmt.compact(grid.nActive)} active
        ({fmt.pct(grid.nActive / grid.nCells)}) · cell ≈ {fmt.num(grid.cellSize.dx)} × {fmt.num(grid.cellSize.dy)} × {fmt.num(grid.cellSize.dz)} m
      </p>
    </div>
  </div>

  <div class="group" aria-label="Grid zones">
    <span class="glabel" title={ZONE_SOURCE[grid.zoneSource]}>Zones</span>
    {#if grid.zones.length}
      <span class="chips">
        {#each grid.zones as z (z.name)}
          <span class="chip" title="{z.name}: layers {z.k0}–{z.k1}, {fmt.int(z.nActive)} active cells{z.code === null ? ' · no project zone of this name' : ''}">
            <span class="sw" style:background={zoneColor(z.code === null ? null : z.name)}></span>{z.name}
            <span class="k num">K {z.k0}–{z.k1}</span>
          </span>
        {/each}
      </span>
    {:else}
      <span class="muted small">none ({ZONE_SOURCE.none})</span>
    {/if}
  </div>

  <div class="group" aria-label="Grid properties">
    <span class="glabel">Properties</span>
    <span class="chips">
      {#each grid.properties as p (p.name)}
        <span class="chip" title={p.file ?? ''}>
          <span class="pn">{p.name}</span>
          {#if p.curve}<span class="link">↔ {p.curve}</span>{:else}<span class="link none">no linked curve</span>{/if}
          {#if p.kind === 'discrete'}<span class="k">discrete</span>{/if}
        </span>
      {/each}
    </span>
  </div>

  <div class="act">
    <Button size="sm" icon="x" disabled={!!loader.busy} onclick={unloadGrid}>
      {loader.busy === 'unload' ? 'Unloading…' : 'Unload'}
    </Button>
  </div>
</header>

<style>
  .strip {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 10px 14px;
    display: flex;
    align-items: center;
    gap: 10px 22px;
    flex-wrap: wrap;
  }
  .id {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .badge {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    background: var(--accent-wash);
    color: var(--accent-ink);
    display: grid;
    place-items: center;
    flex: none;
  }
  h1 {
    font-size: var(--fs-lg);
    font-weight: 600;
    line-height: 1.2;
  }
  .meta {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .group {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  .glabel {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .chips {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 24px;
    padding: 0 8px;
    border: 1px solid var(--border);
    border-radius: 12px;
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .sw {
    width: 9px;
    height: 9px;
    border-radius: 2px;
  }
  .k,
  .link {
    color: var(--ink-2);
  }
  .link.none {
    font-style: italic;
  }
  .pn {
    font-weight: 600;
  }
  .act {
    margin-left: auto;
  }
  .small {
    font-size: var(--fs-sm);
  }
</style>
