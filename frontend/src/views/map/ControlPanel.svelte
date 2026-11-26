<!--
  Slim control panel of the Map view: zone variable, background surface (interpolated /
  trend / grid) and its parameters, display toggles. Edits the module-level `settings`.
-->
<script lang="ts">
  import type { Cutoff } from '$lib/api/types';
  import type { GridSummary } from '$lib/api/types.grid';
  import type { InterpolateMapResult, ModelType } from '$lib/api/types.spatial';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import Info from '$lib/ui/Info.svelte';
  import { horizontalModel } from '$views/spatial/horizontalModel.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Select from '$lib/ui/Select.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Button from '$lib/ui/Button.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import { settings, type Background } from './mapState.svelte';
  import { VARIABLES, variableDef } from './variables';

  interface Props {
    /** cutoffs of the global filter (used as the net definition when present) */
    globalCuts: Cutoff[];
    grid: GridSummary | null;
    /** the grid can be loaded (declared by the project, xtgeo available) */
    gridLoadable: boolean;
    gridLoading: boolean;
    gridError: unknown;
    onloadgrid: () => void;
    /** last interpolation result: model actually used, to prefill manual variogram fields */
    surface: InterpolateMapResult | undefined;
    /** effective display modes (automatic defaults resolved by the view) */
    zonesOnly: boolean;
    zonesNarrow: boolean;
    wellheads: boolean;
    /** wells with a value in the mapped zone (after the filter) - "8 of 9 wells" (UX-32) */
    contributing: number | null;
  }
  let { globalCuts, grid, gridLoadable, gridLoading, gridError, onloadgrid, surface, zonesOnly, zonesNarrow, wellheads, contributing }: Props = $props();

  const s = $derived(project.summary!);
  const def = $derived(variableDef(settings.variable));
  const curves = $derived(s.curves.filter((c) => c.kind === 'continuous').map((c) => ({ value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name })));
  const zoneOpts = $derived(
    s.zones.map((z) => ({
      value: z.name,
      label: z.name === settings.zone && contributing != null && contributing !== z.nWells ? `${z.name} · ${contributing} of ${z.nWells} wells` : `${z.name} · ${z.nWells} wells`,
    })),
  );

  // ---- UX-04: the Spatial analysis view's horizontal model for the same curve and zone
  const spatial = $derived.by(() => {
    const c = horizontalModel.current;
    if (!c || c.transform !== 'none' || c.curve !== settings.curve || c.zone !== settings.zone || settings.variable !== 'mean') return null;
    return c;
  });
  /** Spatial analysis fits the samples (pseudo-block); the map krigs zone means, whose variance is
   *  smaller: keep its type, range, anisotropy and nugget share, take the sill of the values mapped. */
  function useSpatial() {
    const c = spatial;
    const m = horizontalModel.forKriging();
    if (!c || !m) return;
    const sill = surface?.model?.sill ?? m.sill;
    const share = m.sill > 0 ? m.nugget / m.sill : 0;
    settings.variogramMode = 'manual';
    settings.model = {
      type: m.type, nugget: round3(share * sill), sill: round3(sill), range: Math.round(m.range),
      azimuth: (m.ratio ?? 1) < 1 ? Math.round(m.azimuth ?? 0) : null, ratio: (m.ratio ?? 1) < 1 ? round3(m.ratio ?? 1) : null,
    };
  }

  const bgOpts = $derived<{ value: Background; label: string }[]>([
    { value: 'none', label: 'None' },
    { value: 'interp', label: 'Map' },
    { value: 'trend', label: 'Trend' },
    ...(grid ? [{ value: 'grid' as const, label: 'Grid' }] : []),
  ]);

  const algoOpts = [
    { value: 'kriging', label: 'Kriging' },
    { value: 'idw', label: 'Inverse distance' },
    { value: 'trend', label: 'Polynomial trend' },
    { value: 'nearest', label: 'Nearest well' },
  ] as const;
  const showOpts = [
    { value: 'estimate', label: 'Estimate' },
    { value: 'std', label: 'Std' },
    { value: 'faded', label: 'Fade by std' },
  ] as const;

  const modelTypes: ModelType[] = ['spherical', 'exponential', 'gaussian'];

  function setVariogramMode(m: 'auto' | 'manual') {
    settings.variogramMode = m;
    // prefill the manual model with the one used last, so "manual" starts from something sane
    const used = surface?.model;
    if (m === 'manual' && used && settings.model.sill == null) {
      settings.model = { type: used.type, nugget: round3(used.nugget), sill: round3(used.sill), range: Math.round(used.range), azimuth: null, ratio: null };
    }
  }
  function round3(v: number) {
    return Number(v.toPrecision(3));
  }

  function setCut(i: number, patch: Partial<Cutoff>) {
    settings.netLocal = settings.netLocal.map((c, k) => (k === i ? { ...c, ...patch } : c));
  }
  const cutText = (c: Cutoff) =>
    [c.min != null ? `${c.curve} ≥ ${fmt.num(c.min)}` : '', c.max != null ? `${c.curve} ≤ ${fmt.num(c.max)}` : '']
      .filter(Boolean)
      .join(', ');

  const gridProps = $derived((grid?.properties ?? []).map((p) => ({ value: p.name, label: p.curve ? `${p.name} (${p.curve})` : p.name })));
  const nLayers = $derived(grid?.dimensions[2] ?? 1);
  $effect(() => {
    if (grid && !settings.gridProperty && grid.properties.length) settings.gridProperty = grid.properties[0].name;
  });
  const gridSel = $derived(
    settings.gridFilterZones ? 'filter' : settings.gridZone ? `zone:${settings.gridZone}` : settings.gridK != null ? 'layer' : 'all',
  );
  function setGridSel(v: string) {
    settings.gridFilterZones = v === 'filter';
    if (v === 'filter') {
      settings.gridZone = '';
      settings.gridK = null;
    } else if (v.startsWith('zone:')) {
      settings.gridZone = v.slice(5);
      settings.gridK = null;
    } else if (v === 'layer') {
      settings.gridZone = '';
      settings.gridK = settings.gridK ?? 1;
    } else {
      settings.gridZone = '';
      settings.gridK = null;
    }
  }
  const filterGridZones = $derived((grid?.zones ?? []).filter((z) => filter.activeZones.includes(z.name)).map((z) => z.name).join(', '));

</script>

<aside class="panel" aria-label="Map controls">
  <section>
    <div class="fld">
      <span class="fl">Map zone <Info text="The zone whose values are mapped." /></span>
      <Select label="Map zone" hideLabel bind:value={settings.zone} options={zoneOpts} width="100%" />
    </div>
    <div class="fld">
      <span class="fl">Variable</span>
      <Select label="Variable" hideLabel bind:value={settings.variable} options={VARIABLES.map((v) => ({ value: v.value, label: v.label }))} width="100%" />
    </div>
    {#if def.curve}
      <div class="fld">
        <span class="fl">Curve</span>
        <Select label="Curve" hideLabel bind:value={settings.curve} options={curves} width="100%" />
      </div>
    {/if}
    {#if def.net}
      <div class="net">
        <span class="fl">Net definition</span>
        {#if globalCuts.length}
          <p class="note">Cutoffs of the global filter: {globalCuts.map(cutText).join(', ')}. Gross = all samples of the zone.</p>
        {:else}
          {#each settings.netLocal as c, i (i)}
            <div class="cut">
              <Select label="Net curve {i + 1}" hideLabel value={c.curve} options={curves.map((o) => o.value)} width="84px"
                onchange={(v) => setCut(i, { curve: v })} />
              <NumberField label="Min" hideLabel value={c.min} placeholder="min" width="58px" onchange={(v) => setCut(i, { min: v })} />
              <NumberField label="Max" hideLabel value={c.max} placeholder="max" width="58px" onchange={(v) => setCut(i, { max: v })} />
              <IconButton icon="x" size="sm" label="Remove cutoff" onclick={() => (settings.netLocal = settings.netLocal.filter((_, k) => k !== i))} />
            </div>
          {/each}
          <Button size="sm" variant="ghost" icon="plus" onclick={() => (settings.netLocal = [...settings.netLocal, { curve: curves[0]?.value ?? '', min: null, max: null }])}>
            Add cutoff
          </Button>
          <p class="note">Or set cutoffs in the filter bar; they then define net here.</p>
        {/if}
      </div>
    {/if}
    <Toggle label="Values next to markers" bind:checked={settings.valueLabels} />
    {#if def.curve}
      <span class="tl"><Toggle label="Colour paths along hole" bind:checked={settings.colourLaterals} /><Info text="Paints the zone part of each path with {settings.curve || 'the curve'} values along hole: the variation along a lateral that a single marker averages away." /></span>
    {/if}
  </section>

  <section>
    <h4>Filter: zones <Info text="The global zone filter (every view). Click toggles a zone; Alt-click or double-click keeps only that zone." /></h4>
    <ZoneChips compact label="" />
  </section>

  <section>
    <h4>Background</h4>
    <Segmented label="Background" bind:value={settings.background} options={bgOpts} size="sm" />

    {#if settings.background === 'interp'}
      <div class="fld">
        <span class="fl">Method</span>
        <Select label="Method" hideLabel bind:value={settings.algorithm} options={algoOpts} width="100%" />
      </div>
      {#if settings.algorithm === 'kriging'}
        <div class="fld">
          <span class="fl">Show (kriging standard deviation)</span>
          <Segmented label="Show" bind:value={settings.show} options={showOpts} size="sm" />
        </div>
        <div class="fld">
          <span class="fl">Drift</span>
          <Segmented label="Drift" bind:value={settings.trendOrder}
            options={[{ value: 0, label: 'None (OK)' }, { value: 1, label: 'Linear' }, { value: 2, label: 'Quadratic' }]} size="sm" />
        </div>
        <div class="fld">
          <span class="fl">Variogram</span>
          <Segmented label="Variogram" value={settings.variogramMode} onchange={setVariogramMode}
            options={[{ value: 'auto', label: 'Auto-fit' }, { value: 'manual', label: 'Manual' }]} size="sm" />
          {#if spatial}
            <Button size="sm" variant="ghost" icon="spatial" onclick={useSpatial} data-map-use-spatial
              title="Spatial analysis {spatial.source === 'manual' ? 'set' : 'fitted'} a {spatial.model.type} model for {spatial.curve} in {spatial.zone}: range {fmt.metres(spatial.model.range)}. Its type, range, anisotropy and nugget share are used; the sill is that of the zone values mapped here (zone means vary less than samples).">
              Use Spatial analysis model
            </Button>
          {/if}
        </div>
        {#if settings.variogramMode === 'manual'}
          <div class="grid2">
            <div class="fld span2">
              <span class="fl">Model</span>
              <Select label="Model type" hideLabel bind:value={settings.model.type} options={modelTypes} width="100%" />
            </div>
            <div class="fld"><span class="fl">Nugget</span><NumberField label="Nugget" hideLabel bind:value={settings.model.nugget} width="100%" /></div>
            <div class="fld"><span class="fl">Sill (total)</span><NumberField label="Sill" hideLabel bind:value={settings.model.sill} width="100%" /></div>
            <div class="fld span2"><span class="fl">Range (practical)</span><NumberField label="Range" hideLabel bind:value={settings.model.range} unit="m" width="100%" /></div>
          </div>
          {#if settings.model.sill == null || settings.model.range == null}
            <p class="note">Needs sill and range (auto-fit until then).</p>
          {:else if settings.model.ratio != null}
            <p class="note">Anisotropic: azimuth {settings.model.azimuth}°, minor/major {settings.model.ratio}</p>
          {/if}
        {/if}
        <Toggle label="Calibrate std to cross-validation" bind:checked={settings.calibrateStd} />
      {:else if settings.algorithm === 'trend'}
        <div class="fld">
          <span class="fl">Order</span>
          <Segmented label="Trend order" value={settings.trendOrder === 2 ? 2 : 1} onchange={(v) => (settings.trendOrder = v)}
            options={[{ value: 1, label: 'Linear' }, { value: 2, label: 'Quadratic' }]} size="sm" />
        </div>
      {:else if settings.algorithm === 'idw'}
        <div class="fld">
          <span class="fl">Power</span>
          <NumberField label="Power" hideLabel bind:value={settings.power} min={0.5} max={6} width="100%" />
        </div>
      {/if}
      <div class="grid2">
        <div class="fld">
          <span class="fl">Resolution</span>
          <Select label="Resolution" hideLabel bind:value={settings.resolution}
            options={[{ value: 50, label: 'Coarse' }, { value: 100, label: 'Medium' }, { value: 160, label: 'Fine' }, { value: 240, label: 'Very fine' }]} width="100%" />
        </div>
        <div class="fld">
          <span class="fl">Mask beyond</span>
          <NumberField label="Mask cells farther than this from a well" hideLabel bind:value={settings.maxDistance} placeholder="none" unit="m" width="100%" />
        </div>
      </div>
      <Toggle label="Clip to physical limits" bind:checked={settings.clip} />
    {:else if settings.background === 'trend'}
      <div class="fld">
        <span class="fl">Trend order</span>
        <Segmented label="Trend order" bind:value={settings.trendSurfaceOrder}
          options={[{ value: 1, label: 'Linear (plane)' }, { value: 2, label: 'Quadratic' }]} size="sm" />
      </div>
      <div class="fld">
        <span class="fl">Markers show</span>
        <Segmented label="Markers show" bind:value={settings.markerMode}
          options={[{ value: 'value', label: 'Values' }, { value: 'residual', label: 'Residuals' }]} size="sm" />
      </div>
    {:else if settings.background === 'grid' && grid}
      <div class="fld">
        <span class="fl">Grid map</span>
        <Segmented label="Grid map" bind:value={settings.gridStat}
          options={[{ value: 'isochore', label: 'Isochore' }, { value: 'mean', label: 'Property' }, { value: 'top', label: 'Top depth' }]} size="sm" />
      </div>
      {#if settings.gridStat === 'mean'}
        <div class="fld">
          <span class="fl">Property</span>
          <Select label="Grid property" hideLabel bind:value={settings.gridProperty} options={gridProps} width="100%" />
        </div>
      {/if}
      <div class="fld">
        <span class="fl">Layers</span>
        <Select label="Grid layers" hideLabel value={gridSel} onchange={setGridSel} width="100%"
          options={[
            { value: 'all', label: `All layers (1–${nLayers})` },
            ...(grid.zones.length ? [{ value: 'filter', label: `Selected zones (filter: ${filterGridZones || 'none in the grid'})` }] : []),
            ...grid.zones.map((z) => ({ value: `zone:${z.name}`, label: `${z.name} (K ${z.k0}–${z.k1})` })),
            { value: 'layer', label: 'Single layer…' },
          ]} />
      </div>
      {#if settings.gridK != null}
        <div class="fld">
          <span class="fl">Layer K (1–{nLayers})</span>
          <input class="range" type="range" min="1" max={nLayers} step="1" bind:value={settings.gridK} aria-label="Grid layer K" />
        </div>
      {/if}

    {/if}

    {#if !grid && gridLoadable}
      <div class="gridload">
        <Button size="sm" icon="gridqc" onclick={onloadgrid} disabled={gridLoading}>{gridLoading ? 'Loading grid…' : 'Load 3D grid'}</Button>
        <span class="note">The project declares a grid; load it to map its layers and outline.</span>
      </div>
      {#if gridError}<ErrorNotice error={gridError} compact />{/if}
    {/if}

    {#if settings.background === 'interp' || settings.background === 'trend'}
      <div class="row2">
        <Toggle label="Contours" bind:checked={settings.contours} />
        <Toggle label="Bands" bind:checked={settings.banded} />
      </div>
    {/if}
  </section>

  <section>
    <h4>Display</h4>
    <span class="tl"><Toggle label="Selected zones only" checked={zonesOnly} disabled={!zonesNarrow}
      onchange={(v) => (settings.zonesOnly = v)} /><Info text="On: only path parts inside the filter's zones are drawn, a small ring where each well enters them. Off: full paths, gray outside the zones." /></span>
    <Toggle label="Wellheads / platform" checked={wellheads} onchange={(v) => (settings.wellheads = v)} />
    <Toggle label="Well paths" bind:checked={settings.showTrajectories} />
    <Toggle label="Well labels" bind:checked={settings.showLabels} />
    {#if s.polylines.length}<Toggle label="Outlines ({s.polylines.length})" bind:checked={settings.showPolylines} />{/if}
    {#if grid}<Toggle label="Grid outline" bind:checked={settings.showGridOutline} />{/if}
  </section>
</aside>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    gap: 0;
    overflow-y: auto;
    min-height: 0;
    background: var(--surface);
    border-right: 1px solid var(--border);
  }
  section {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 14px 14px 16px;
    border-bottom: 1px solid var(--border);
  }
  section:last-child {
    border-bottom: none;
  }
  h4 {
    font-size: var(--fs-sm);
    font-weight: 600;
    color: var(--ink);
    text-transform: none;
  }
  .fld {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .fl {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .grid2 {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }
  .span2 {
    grid-column: span 2;
  }
  .net {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
  }
  .cut {
    display: flex;
    gap: 4px;
    align-items: center;
  }
  .tl {
    display: flex;
    align-items: center;
    gap: 2px;
  }
  .note {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.4;
  }
  .row2 {
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
  }
  .gridload {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-start;
  }
  .range {
    width: 100%;
    accent-color: var(--accent);
  }
  .panel :global(.seg-field),
  .panel :global(.seg) {
    width: 100%;
  }
  .panel :global(.seg button) {
    flex: 1;
  }
</style>
