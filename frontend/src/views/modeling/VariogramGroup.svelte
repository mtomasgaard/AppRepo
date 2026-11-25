<!--
  Variogram of the normal-score variable in the zone's simulation box: type, nugget, the three
  practical ranges and the azimuth. Each number carries where it came from (fitted to the data,
  a rule-of-thumb default, or edited). The Spatial analysis view's fitted horizontal model can be
  taken over in one click when it describes the same curve and zone.
-->
<script lang="ts">
  import type { ModelingData, ModelingDescription, VariogramType } from '$lib/api/types.modeling';
  import { horizontalModel } from '$views/spatial/horizontalModel.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Segmented from '$lib/ui/Segmented.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Group from './Group.svelte';
  import Slider from './Slider.svelte';
  import AzimuthDial from './AzimuthDial.svelte';
  import { modeling, type SourcedField } from './store.svelte';

  interface Props {
    desc: ModelingDescription;
    data: ModelingData | undefined;
    isFacies: boolean;
  }
  let { desc, data, isFacies }: Props = $props();

  const s = $derived(modeling.steps[modeling.step]);
  const v = $derived(s.params!.variogram);
  const sb = $derived(data?.simbox ?? s.defaults?.simbox ?? desc.intervals.find((i) => i.zone === modeling.zone)?.simbox ?? null);
  const lateralMax = $derived(sb ? Math.max(sb.extent[0], sb.extent[1]) * 1.5 : 10000);
  const verticalMax = $derived(sb ? Math.max(sb.extent[2] * 1.5, (sb.thickness?.p90 ?? 0) * 1.5, 2) : 50);

  function badge(f: SourcedField): 'data' | 'default' | 'edited' | null {
    if (s.edited[f]) return 'edited';
    return s.defaults?.sources[f] ?? null;
  }
  const BADGE_TITLE = {
    data: 'fitted to the blocked well data',
    default: 'rule of thumb: the data do not resolve it',
    edited: 'changed by you',
  };
  function set(f: 'majorRange' | 'minorRange' | 'verticalRange' | 'nugget' | 'azimuth', value: number) {
    const vg = s.params!.variogram;
    if (f === 'majorRange') {
      vg.majorRange = Math.max(1, value);
      if ((vg.minorRange ?? vg.majorRange) > vg.majorRange) vg.minorRange = vg.majorRange;
    } else if (f === 'minorRange') {
      vg.minorRange = Math.max(1, Math.min(value, vg.majorRange));
    } else if (f === 'verticalRange') vg.verticalRange = Math.max(0.01, value);
    else if (f === 'nugget') vg.nugget = Math.max(0, Math.min(0.95, value));
    else vg.azimuth = value;
    if (f !== 'azimuth') s.edited = { ...s.edited, [f]: true };
  }
  const minor = $derived(v.minorRange ?? v.majorRange);
  const ratio = $derived(v.majorRange > 0 ? minor / v.majorRange : 1);

  // ---- the Spatial analysis view's fitted horizontal model, same curve and zone
  const spatial = $derived.by(() => {
    const c = horizontalModel.current;
    if (!c || isFacies || !s.params?.curve || c.curve !== s.params.curve || c.zone !== modeling.zone) return null;
    return c;
  });
  function useSpatial() {
    const c = spatial;
    if (!c) return;
    const m = c.model;
    const vg = s.params!.variogram;
    vg.type = m.type as VariogramType;
    vg.majorRange = Math.max(1, m.range);
    vg.minorRange = Math.max(1, m.range * (m.ratio ?? 1));
    vg.azimuth = Math.round(m.azimuth ?? 0) % 180;
    vg.nugget = m.sill > 0 ? Math.max(0, Math.min(0.95, m.nugget / m.sill)) : 0;
    s.edited = { ...s.edited, majorRange: true, minorRange: true, nugget: true };
  }

  const TYPES: { value: VariogramType; label: string }[] = [
    { value: 'spherical', label: 'Spherical' },
    { value: 'exponential', label: 'Exponential' },
    { value: 'gaussian', label: 'Gaussian' },
  ];
  const summary = $derived(`${v.type.slice(0, 3)} · ${fmt.metres(v.majorRange)} / ${fmt.metres(minor)} / ${fmt.num(v.verticalRange)} m`);
</script>

<Group id="variogram" title="Variogram" {summary}>
  <Segmented label="Variogram type" size="sm" bind:value={s.params!.variogram.type} options={TYPES} />
  {#if spatial}
    <div class="spatial">
      <span>
        Spatial analysis fitted a {spatial.model.type} model for {spatial.curve}{spatial.transform !== 'none' ? ` (${spatial.transform})` : ''}:
        range {fmt.metres(spatial.model.range)}{(spatial.model.ratio ?? 1) < 1 ? `, minor ${fmt.metres(spatial.model.range * (spatial.model.ratio ?? 1))}, azimuth ${fmt.deg(spatial.model.azimuth ?? 0)}` : ''},
        nugget {fmt.pct(spatial.model.sill > 0 ? spatial.model.nugget / spatial.model.sill : 0)} of the sill.
      </span>
      <Button size="sm" onclick={useSpatial}>Use the fitted model</Button>
    </div>
  {/if}
  <Slider
    label="Nugget"
    value={v.nugget ?? 0}
    min={0}
    max={0.9}
    step={0.01}
    badge={badge('nugget')}
    badgeTitle={BADGE_TITLE[badge('nugget') ?? 'default']}
    onchange={(x) => set('nugget', x)}
  />
  <Slider
    label="Major range"
    unit="m"
    value={v.majorRange}
    min={0}
    max={lateralMax}
    step={10}
    sqrt
    badge={badge('majorRange')}
    badgeTitle={BADGE_TITLE[badge('majorRange') ?? 'default']}
    onchange={(x) => set('majorRange', x)}
  />
  <Slider
    label="Minor range"
    unit="m"
    value={minor}
    min={0}
    max={lateralMax}
    step={10}
    sqrt
    badge={badge('minorRange')}
    badgeTitle={BADGE_TITLE[badge('minorRange') ?? 'default']}
    onchange={(x) => set('minorRange', x)}
  />
  <Slider
    label="Vertical range"
    unit="m"
    value={v.verticalRange}
    min={0}
    max={verticalMax}
    step={0.1}
    badge={badge('verticalRange')}
    badgeTitle={BADGE_TITLE[badge('verticalRange') ?? 'default']}
    onchange={(x) => set('verticalRange', x)}
  />
  <AzimuthDial
    value={v.azimuth ?? 0}
    {ratio}
    iAzimuth={sb?.iAzimuth ?? null}
    jAzimuth={sb?.jAzimuth ?? null}
    onchange={(x) => set('azimuth', x)}
  />
  <div class="pair">
    <NumberField label="Dip" unit="°" value={v.dip ?? 0} min={-90} max={90} width="60px" onchange={(x) => (s.params!.variogram.dip = x ?? 0)} />
    <span class="hint">plunge of the major axis below the layering (rarely wanted: the box already follows the layers)</span>
  </div>
  {#if sb}
    <p class="hint">
      Simulation box {sb.dimensions.join(' × ')} cells, {fmt.metres(sb.dx)} × {fmt.metres(sb.dy)} × {fmt.fixed(sb.dz, 2)} m;
      zone thickness P10 / P50 / P90 {fmt.num(sb.thickness?.p10)} / {fmt.num(sb.thickness?.p50)} / {fmt.num(sb.thickness?.p90)} m.
      The vertical range is honoured in layers, so it stretches with the zone's thickness.
    </p>
  {/if}
  {#if isFacies}
    <p class="hint">The variogram belongs to the Gaussian field behind the facies; the facies bodies look shorter and rougher.</p>
  {:else if (data?.groups.length ?? 0) > 1}
    <p class="hint">The same variogram is used for every facies.</p>
  {/if}
  {#if s.defaults?.diagnostics.lateralResolution}
    <p class="hint">Wells resolve lateral ranges above about {fmt.metres(s.defaults.diagnostics.lateralResolution)} (shortest well-to-well separation with enough pairs).</p>
  {/if}
</Group>

<style>
  .pair {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .spatial {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 6px;
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--accent-wash);
    font-size: var(--fs-xs);
    color: var(--ink);
    line-height: 1.4;
  }
</style>
