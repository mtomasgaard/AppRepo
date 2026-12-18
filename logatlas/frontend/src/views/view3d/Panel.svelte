<!--
  Slim control panel of the 3D view: wells, zones, grid and view settings.
  Settings live in `prefs` (module state); derived facts come in as props.
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import type { ApiCallError } from '$lib/api/client';
  import type { CurveInfo } from '$lib/api/types';
  import type { GridMesh, GridPropertyInfo, GridSummary } from '$lib/api/types.grid';
  import { fmt } from '$lib/charts/fmt';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import RangeSlider from '$lib/ui/RangeSlider.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import Slider from './Slider.svelte';
  import { prefs, type ColorMode } from './prefs.svelte';

  interface Props {
    curveOptions: { value: string; label: string }[];
    curveName: string;
    curveInfo: CurveInfo | undefined;
    gridCapable: boolean;
    gridDeclared: boolean;
    grid: GridSummary | null;
    gridProp: GridPropertyInfo | null;
    gridLoading: boolean;
    gridLoadError: ApiCallError | null;
    onloadgrid: () => void;
    mesh: GridMesh | undefined;
    meshError: ApiCallError | null;
    meshLoading: boolean;
    surfaceNotes: { zone: string; nWells: number; ok: boolean }[];
    surfaceItems: { value: string; color: string }[];
    surfaceSelected: string[];
    autoVe: number;
    ve: number;
    codeColor: (code: number) => string;
    pathScope: 'zones' | 'window' | 'full';
    gridFollow: { blocks: [number, number][] | null; shown: string[]; missing: string[]; unzoned: boolean } | null;
  }
  let {
    curveOptions,
    curveName,
    curveInfo,
    gridCapable,
    gridDeclared,
    grid,
    gridProp,
    gridLoading,
    gridLoadError,
    onloadgrid,
    mesh,
    meshError,
    meshLoading,
    surfaceNotes,
    surfaceItems,
    surfaceSelected,
    autoVe,
    ve,
    codeColor,
    pathScope,
    gridFollow,
  }: Props = $props();

  const scopes: { value: 'zones' | 'window' | 'full'; label: string }[] = [
    { value: 'zones', label: 'Zones only' },
    { value: 'window', label: 'Context' },
    { value: 'full', label: 'Full' },
  ];

  const modes: { value: ColorMode; label: string }[] = [
    { value: 'neutral', label: 'Plain' },
    { value: 'zone', label: 'Zone' },
    { value: 'curve', label: 'Log' },
  ];

  const dims = $derived(grid?.dimensions ?? [1, 1, 1]);
  const zoneOptions = $derived([
    { value: '', label: 'All layers / K range' },
    ...(grid?.zones ?? []).map((z) => ({ value: z.name, label: `${z.name} (K ${z.k0}–${z.k1})` })),
    ...(grid?.zones.length ? [] : (grid?.subgrids ?? []).map((z) => ({ value: `#${z.name}`, label: `${z.name} (K ${z.k0}–${z.k1})` }))),
  ]);
  const propOptions = $derived([
    { value: '', label: 'None (geometry)' },
    ...(grid?.properties ?? []).map((p) => ({ value: p.name, label: p.curve ? `${p.name} (${p.curve})` : p.name })),
  ]);
  const kVal = $derived<[number, number]>(prefs.kRange ?? zoneK(prefs.gridZone) ?? [1, dims[2]]);
  const iVal = $derived<[number, number]>(prefs.iRange ?? [1, dims[0]]);
  const jVal = $derived<[number, number]>(prefs.jRange ?? [1, dims[1]]);

  function zoneK(name: string): [number, number] | null {
    if (!name || !grid) return null;
    const z = name.startsWith('#')
      ? grid.subgrids.find((s) => s.name === name.slice(1))
      : grid.zones.find((s) => s.name === name);
    return z ? [z.k0, z.k1] : null;
  }
  function setZone(name: string) {
    prefs.gridZone = name;
    // subgrid presets have no zone name on the backend: send them as a K range
    prefs.kRange = name.startsWith('#') ? zoneK(name) : null;
  }
  function setK(v: [number, number]) {
    prefs.gridZone = '';
    prefs.kRange = v[0] === 1 && v[1] === dims[2] ? null : v;
  }
  const fullOrNull = (v: [number, number], n: number): [number, number] | null => (v[0] === 1 && v[1] === n ? null : v);

  const codeItems = $derived(
    (gridProp?.codes ?? []).map((c) => ({
      value: String(c.code),
      label: c.name,
      color: codeColor(c.code),
      hint: fmt.pct(c.fraction),
    })),
  );
  const selectedCodes = $derived(prefs.gridCodes ?? codeItems.map((c) => c.value));
</script>

<aside class="panel" aria-label="3D view settings">
  <section>
    <h3>Zones in view <Info text="Same selection as the Zones filter. Alt-click or double-click a zone to show only it." /></h3>
    <ZoneChips compact label="" />
  </section>

  <section>
    <h3>Wells</h3>
    <Segmented label="Colour wells by" bind:value={prefs.colorMode} options={modes} />
    {#if prefs.colorMode === 'curve'}
      {#if curveOptions.length}
        <div class="fld">
          <span class="lbl">Log curve</span>
          <Select label="Log curve" hideLabel value={curveName} options={curveOptions} onchange={(v) => (prefs.curve = v)} width="100%" />
        </div>
        {#if curveInfo?.kind === 'continuous'}
          <Toggle label="Tube radius follows value" bind:checked={prefs.scaleRadius} />
        {/if}
      {:else}
        <p class="note">No log curves in this project.</p>
      {/if}
    {/if}
    <Toggle label="Well names" bind:checked={prefs.labels} />
    <div class="fld">
      <span class="lbl">Paths drawn</span>
      <Segmented label="Paths drawn" value={pathScope} options={scopes} size="sm" onchange={(v) => (prefs.pathScope = v)} />
    </div>
    <Toggle label="Show parts the filter does not use" bind:checked={prefs.showUnused} />
    <span class="tl"><Toggle label="Position uncertainty (±1σ TVD)" bind:checked={prefs.uncertainty} /><Info text="Vertical bands along sections steeper than 60°, scaled with the vertical exaggeration; well tubes are drawn thinner meanwhile." /></span>
  </section>

  <section>
    <h3>Zones</h3>
    <Toggle label="Zone top markers" bind:checked={prefs.markers} />
    <span class="tl"><Toggle label="Surfaces from well picks" bind:checked={prefs.surfaces} /><Info text="Triangulated between the wells' zone tops only (no seismic, no gridding); long hull triangles are trimmed." /></span>
    {#if prefs.surfaces}
      {#if surfaceItems.length}
        <MultiSelect
          label="Surfaces for zones"
          noun="zone tops"
          items={surfaceItems}
          value={surfaceSelected}
          onchange={(v) => (prefs.surfaceZones = v)}
          width="100%"
        />
      {/if}

      {#if surfaceNotes.length}
        <ul class="notes">
          {#each surfaceNotes as s (s.zone)}
            <li class:off={!s.ok}>
              <span>{s.zone}</span>
              <span class="num">{s.ok ? fmt.plural(s.nWells, 'well') : `${s.nWells} of 3 wells needed`}</span>
            </li>
          {/each}
        </ul>
      {:else if !surfaceItems.length}
        <p class="note">No coloured zones in the filter.</p>
      {/if}
    {/if}
  </section>

  <section>
    <h3>Grid</h3>
    {#if !gridCapable}
      <p class="note">3D grids need the optional xtgeo package on the Python side.</p>
    {:else if !grid}
      {#if gridDeclared}
        <p class="note">This project declares a 3D grid that is not loaded yet.</p>
        <Button icon="layers" onclick={onloadgrid} disabled={gridLoading}>
          {gridLoading ? 'Loading grid…' : 'Load grid'}
        </Button>
        {#if gridLoadError}<ErrorNotice error={gridLoadError} compact />{/if}
      {:else}
        <p class="note">No grid in this project.</p>
      {/if}
    {:else}
      <Toggle label="Show grid · {grid.name}" bind:checked={prefs.gridShow} />
      {#if prefs.gridShow}
        <div class="fld">
          <span class="lbl">Colour by property</span>
          <Select
            label="Colour grid by property"
            hideLabel
            value={gridProp?.name ?? ''}
            options={propOptions}
            onchange={(v) => {
              prefs.gridProperty = v;
              prefs.gridMin = prefs.gridMax = null;
              prefs.gridCodes = null;
            }}
            width="100%"
          />
        </div>
        <Toggle label="Follow zone filter" bind:checked={prefs.gridFollow} />
        {#if gridFollow}
          <p class="note">
            {#if gridFollow.unzoned}
              The grid has no zones: showing all layers.
            {:else if !gridFollow.blocks}
              All zones selected: showing all layers.
            {:else if gridFollow.shown.length}
              Showing grid {gridFollow.shown.length === 1 ? 'zone' : 'zones'} {gridFollow.shown.join(', ')}
              (K {gridFollow.blocks.map((b) => `${b[0]}–${b[1]}`).join(', ')}).
            {:else}
              No grid zone matches the selected zones.
            {/if}
            {#if gridFollow.missing.length && gridFollow.blocks}
              <br />Not in the grid: {gridFollow.missing.join(', ')}.
            {/if}
          </p>
        {:else}
          <div class="fld">
            <span class="lbl">Grid zone</span>
            <Select label="Grid zone" hideLabel value={prefs.gridZone} options={zoneOptions} onchange={setZone} width="100%" />
          </div>
          <RangeSlider label="K layers" min={1} max={dims[2]} value={kVal} onchange={setK} width="100%" />
        {/if}
        <RangeSlider label="I columns" min={1} max={dims[0]} value={iVal} onchange={(v) => (prefs.iRange = fullOrNull(v, dims[0]))} width="100%" />
        <RangeSlider label="J rows" min={1} max={dims[1]} value={jVal} onchange={(v) => (prefs.jRange = fullOrNull(v, dims[1]))} width="100%" />
        {#if gridProp?.kind === 'continuous'}
          <div class="thr">
            <span class="lbl">Show cells with {gridProp.name}</span>
            <div class="pair">
              <NumberField label="Minimum" hideLabel bind:value={prefs.gridMin} placeholder="≥ min" width="100%" />
              <span class="dash">–</span>
              <NumberField label="Maximum" hideLabel bind:value={prefs.gridMax} placeholder="≤ max" width="100%" />
            </div>
            <span class="hint num">range {fmt.range(gridProp.min, gridProp.max)}</span>
          </div>
        {:else if gridProp?.kind === 'discrete' && codeItems.length}
          <div class="thr">
            <span class="lbl">Show {gridProp.name} codes</span>
            <MultiSelect
              label="{gridProp.name} codes"
              noun="codes"
              items={codeItems}
              value={selectedCodes}
              onchange={(v) => (prefs.gridCodes = v.length === codeItems.length ? null : v)}
              width="100%"
            />
          </div>
        {/if}
        <Slider label="Opacity" min={0.15} max={1} step={0.05} bind:value={prefs.gridOpacity} format={(v) => fmt.pct(v)} />
        <Toggle label="Cell edges" bind:checked={prefs.gridEdges} />
        <div class="meshinfo" class:stale={meshLoading}>
          {#if meshError}
            <ErrorNotice error={meshError} compact />
          {:else if mesh}
            <span class="num">{fmt.int(mesh.nCells)} cells</span> ·
            <span class="num">{fmt.compact(mesh.nTriangles)} triangles</span>
            {#if mesh.nCells === 0}<br />No active cells match this selection.{/if}
          {:else if meshLoading}
            Loading grid shell…
          {/if}
        </div>
        <button class="link" type="button" onclick={() => prefs.resetGridSelection()}>Reset grid selection</button>
      {/if}
    {/if}
  </section>

  <section>
    <h3>View</h3>
    <Slider
      label="Vertical exaggeration"
      min={1}
      max={10}
      step={0.5}
      value={ve}
      format={(v) => `${v}×${prefs.ve === null ? ' (auto)' : ''}`}
      onchange={(v) => (prefs.ve = v)}
    />
    {#if prefs.ve !== null}
      <button class="link" type="button" onclick={() => (prefs.ve = null)}>Automatic ({autoVe}×)</button>
    {/if}
  </section>
</aside>

<style>
  .tl {
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .panel {
    width: 272px;
    flex: 0 0 272px;
    border-left: 1px solid var(--border);
    background: var(--surface);
    overflow-y: auto;
    padding: 4px 16px 16px;
    display: flex;
    flex-direction: column;
  }
  section {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px 0 14px;
    border-bottom: 1px solid var(--border);
  }
  section:last-child {
    border-bottom: 0;
  }
  h3 {
    margin: 0;
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    letter-spacing: 0.01em;
  }
  .note {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .notes {
    list-style: none;
    margin: 0;
    padding: 0;
    font-size: var(--fs-sm);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .notes li {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    color: var(--ink);
  }
  .notes li.off {
    color: var(--ink-2);
  }
  .notes li .num {
    color: var(--ink-2);
  }
  .fld {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .pair :global(.nf) {
    width: 100%;
    min-width: 0;
  }
  .pair :global(.nf .box) {
    width: 100%;
    min-width: 0;
  }
  .thr {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .lbl {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .hint {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .pair {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: center;
    gap: 6px;
  }
  .dash {
    color: var(--ink-2);
  }
  .meshinfo {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    transition: opacity 0.2s;
  }
  .meshinfo.stale {
    opacity: 0.55;
  }
  .link {
    align-self: flex-start;
    border: 0;
    background: none;
    padding: 0;
    color: var(--accent-ink);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .link:hover {
    text-decoration: underline;
  }
</style>
