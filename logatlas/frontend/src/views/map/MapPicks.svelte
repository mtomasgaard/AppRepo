<!--
  The Map's main choices as a compact strip over the canvas (top left): map settings toggle,
  zone, variable, curve, and how many wells give a value. Everything else is in the settings
  column (ControlPanel), which opens on demand so the map keeps the window.
-->
<script lang="ts">
  import { project } from '$lib/state/project.svelte';
  import Select from '$lib/ui/Select.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { settings } from './mapState.svelte';
  import { VARIABLES, variableDef } from './variables';

  interface Props {
    /** wells with a value in the mapped zone (after the filter), and wells in the zone */
    valued: number;
    total: number;
    busy: boolean;
  }
  let { valued, total, busy }: Props = $props();

  const s = $derived(project.summary!);
  const def = $derived(variableDef(settings.variable));
  const zoneOpts = $derived(s.zones.map((z) => ({ value: z.name, label: z.name })));
  const varOpts = VARIABLES.map((v) => ({ value: v.value, label: v.label }));
  const curves = $derived(
    s.curves.filter((c) => c.kind === 'continuous').map((c) => ({ value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name })),
  );
</script>

<div class="picks" data-map-picks>
  <IconButton icon="settings" label={settings.controlsOpen ? 'Hide map settings' : 'Map settings (background, method, display)'}
    pressed={settings.controlsOpen} onclick={() => (settings.controlsOpen = !settings.controlsOpen)} data-map-settings />
  <Select label="Map zone" hideLabel bind:value={settings.zone} options={zoneOpts} />
  <Select label="Variable" hideLabel bind:value={settings.variable} options={varOpts} />
  {#if def.curve}
    <Select label="Curve" hideLabel bind:value={settings.curve} options={curves} />
  {/if}
  <span class="n" title="Wells with a value in {settings.zone} (after the filter) of the wells in the zone">
    {fmt.int(valued)}/{fmt.int(total)} wells{busy ? ' · updating…' : ''}
  </span>
</div>

<style>
  .picks {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    padding: 4px;
    background: color-mix(in srgb, var(--surface) 90%, transparent);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    pointer-events: auto;
  }
  .n {
    padding: 0 6px 0 2px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
</style>
