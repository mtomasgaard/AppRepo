<!--
  Spatial analysis: the geostatistics workbench. Derives the parameters for property modelling
  from the well data - variogram ranges and anisotropy, vertical / depth / lateral trends,
  declustered statistics and well spacing - for ONE curve in ONE zone at a time.

  Controls (one row): curve, zone (from the zones in the global filter; default the first focus
  zone), transform, standardise, and the section switch.
-->
<script lang="ts">
  import { untrack } from 'svelte';
  import { project } from '$lib/state/project.svelte';
  import { filter } from '$lib/state/filter.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import { sv, type Section } from './state.svelte';
  import { settings as mapSettings } from '$views/map/mapState.svelte';
  import { horizontalModel } from './horizontalModel.svelte';
  import VariogramPanel from './VariogramPanel.svelte';
  import ParamsSummary from './ParamsSummary.svelte';
  import AnisotropyCard from './AnisotropyCard.svelte';
  import VerticalTrendCard from './VerticalTrendCard.svelte';
  import DepthTrendCard from './DepthTrendCard.svelte';
  import LateralTrendCard from './LateralTrendCard.svelte';
  import DeclusteringCard from './DeclusteringCard.svelte';
  import SpacingCard from './SpacingCard.svelte';

  const s = $derived(project.summary!);
  const curves = $derived(s.curves);
  const continuous = $derived(curves.filter((c) => c.kind === 'continuous'));

  /** default: the first porosity curve (PHIT before PHIE), else the first continuous curve */
  const defaultCurve = $derived(
    continuous.find((c) => c.name === 'PHIT')?.name ?? continuous.find((c) => c.family === 'porosity')?.name ?? continuous[0]?.name ?? curves[0]?.name ?? '',
  );
  const curve = $derived(sv.curve && curves.some((c) => c.name === sv.curve) ? sv.curve : defaultCurve);
  const curveInfo = $derived(project.curve(curve));
  const discrete = $derived(curveInfo?.kind === 'discrete');

  /** zones offered: the zones in scope of the global filter (stratigraphic order) */
  const zones = $derived(filter.activeZones);
  // open on the reservoir (the focus zone with the most porosity data), not the shallowest focus zone
  const defaultZone = $derived(
    (s.primaryZone && zones.includes(s.primaryZone) ? s.primaryZone : null) ??
      s.focusZones.find((z) => zones.includes(z)) ??
      zones[0] ??
      null,
  );
  const zone = $derived(sv.zone && zones.includes(sv.zone) ? sv.zone : defaultZone);

  // UX-04: the Map and this view look at the same curve and zone (each opens on the other's last choice)
  untrack(() => {
    if (mapSettings.curve && continuous.some((c) => c.name === mapSettings.curve)) sv.curve = mapSettings.curve;
    if (mapSettings.zone) sv.zone = mapSettings.zone;
  });
  $effect(() => {
    const c = curve;
    const z = zone;
    untrack(() => {
      if (continuous.some((x) => x.name === c)) mapSettings.curve = c;
      if (z) mapSettings.zone = z;
    });
  });

  const curveOptions = $derived(
    curves.map((c) => ({ value: c.name, label: c.kind === 'discrete' ? `${c.name} (discrete)` : c.unit ? `${c.name} (${c.unit})` : c.name })),
  );
  const zoneOptions = $derived(
    zones.map((z) => ({ value: z, label: s.focusZones.includes(z) || !s.focusZones.length ? z : `${z}` })),
  );

  const sections: { value: Section; label: string }[] = [
    { value: 'variograms', label: 'Variograms' },
    { value: 'trends', label: 'Trends' },
    { value: 'data', label: 'Data configuration' },
  ];

  // Publish the horizontal model for other views (Map kriging).
  $effect(() => {
    const res = sv.hResult;
    const m = sv.horizontal.effective(res);
    const ell = sv.anisotropy?.ellipse;
    const useAn = sv.useAnisotropy && !!ell;
    const next =
      res && m
        ? {
            curve: res.curve,
            zone: res.zone,
            transform: res.transform,
            standardize: res.standardize,
            variance: res.variance,
            model: {
              ...m,
              range: useAn ? ell!.majorRange : m.range,
              azimuth: useAn ? ell!.majorAzimuth : 0,
              ratio: useAn ? ell!.ratio : 1,
            },
            source: sv.horizontal.manual ? ('manual' as const) : ('fitted' as const),
          }
        : null;
    untrack(() => (horizontalModel.current = next));
  });
</script>

<div class="view-page">
  <div class="controls" role="toolbar" aria-label="Spatial analysis settings">
    <Select label="Curve" options={curveOptions} value={curve} onchange={(v) => (sv.curve = v)} width="190px" />
    <Select label="Zone" options={zoneOptions.length ? zoneOptions : [{ value: '', label: 'No zones' }]} value={zone ?? ''}
      onchange={(v) => (sv.zone = v || null)} disabled={!zones.length} width="210px" />
    <Segmented label="Transform" hideLabel={false} size="sm" bind:value={sv.transform}
      options={[{ value: 'none', label: 'None' }, { value: 'nscore', label: 'Normal score' }, { value: 'log', label: 'Log' }]} />
    <Toggle label="Standardise" bind:checked={sv.standardize} />
    <span class="grow"></span>
    <Segmented label="Section" bind:value={sv.section} options={sections} />
  </div>

  {#if !curve}
    <EmptyState title="No curves" message="This project has no log curves to analyse." />
  {:else if sv.section === 'variograms'}
    {#if discrete}
      <EmptyState icon="info" title="Variograms need a continuous curve"
        message="{curve} is a discrete curve. Indicator variograms are not available here; pick a continuous curve, or use Trends for its vertical proportion curve." />
    {:else}
      <ParamsSummary {curve} {zone} />
      <div class="view-grid">
        <div class="span-6"><VariogramPanel direction="vertical" {curve} {zone} /></div>
        <div class="span-6"><VariogramPanel direction="horizontal" {curve} {zone} /></div>
        <div class="span-12"><AnisotropyCard {curve} {zone} /></div>
      </div>
    {/if}
  {:else if sv.section === 'trends'}
    <div class="view-grid">
      <div class="span-6"><VerticalTrendCard {curve} {zone} /></div>
      <div class="span-6"><DepthTrendCard {curve} {zone} /></div>
      <div class="span-12"><LateralTrendCard {curve} {zone} /></div>
    </div>
  {:else}
    <div class="view-grid">
      <div class="span-6"><DeclusteringCard {curve} {zone} /></div>
      <div class="span-6"><SpacingCard {zone} /></div>
    </div>
  {/if}
</div>

<style>
  .controls {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px 18px;
  }
  .grow {
    flex: 1;
  }
</style>
