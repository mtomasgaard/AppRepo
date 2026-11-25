<!--
  The per-well values behind the markers (the table twin of the marker layer): every well
  penetrating the zone, its value and sample count, or why it has none.
-->
<script lang="ts">
  import type { CurveInfo } from '$lib/api/types';
  import type { ZoneVariable } from '$lib/api/types.spatial';
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import { formatValue, variableDef, variableTitle, type WellValue } from './variables';

  interface Props {
    values: WellValue[];
    variable: ZoneVariable;
    curve: CurveInfo | undefined;
    zone: string;
    stale: boolean;
  }
  let { values, variable, curve, zone, stale }: Props = $props();

  const nValued = $derived(values.filter((v) => v.value != null).length);
  const rows = $derived(
    values.map((v) => ({
      well: v.well,
      value: v.value,
      n: variableDef(variable).curve ? v.n : null,
      status: v.reason ?? '',
    })),
  );
  const columns = $derived([
    { key: 'well', label: 'Well' },
    { key: 'value', label: variableTitle(variable, curve?.name), format: (x: unknown) => formatValue(x as number, variable, curve) },
    ...(variableDef(variable).curve ? [{ key: 'n', label: 'n', title: 'log samples in the zone', format: (x: unknown) => fmt.int(x as number) }] : []),
    { key: 'status', label: 'Note' },
  ]);
</script>

<Card title="Wells in {zone}" subtitle="{fmt.int(nValued)} of {fmt.plural(values.length, 'penetrating well')} with a value" {stale} flush>
  {#if values.length}
    <DataTable {rows} {columns} rowKey="well" dense maxHeight="300px" exportName="map-zone-values"
      selectedKey={ui.highlightedWell} onrowclick={(r) => (ui.highlightedWell = r.well === ui.highlightedWell ? null : r.well)} />
  {:else}
    <p class="empty">No well in the filter penetrates {zone}.</p>
  {/if}
</Card>

<style>
  .empty {
    padding: 0 16px 16px;
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
</style>
