<!--
  Per-well, per-zone table: top/base, thickness (only where the well crosses the zone once, top to
  base, at a low angle - otherwise the reason), along-hole length, net-to-gross
  for optional net cutoffs, and the mean of selected curves. Zone chips narrow the rows; a row
  click highlights the well.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { ZoneTableResult, ZoneTableRow } from '$lib/api/types.stats';
  import { zoneColor, curveColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable, { type Column } from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Button from '$lib/ui/Button.svelte';
  import { st, continuousCurves, scopeText } from './shared.svelte';
  import { thicknessReason } from '../map/variables';

  const items = $derived(continuousCurves().map((c) => ({ value: c.name, color: curveColor(c), hint: c.family })));
  const curves = $derived(continuousCurves().map((c) => c.name).filter((c) => st.ztCurves.includes(c)));
  const curveOpts = $derived(continuousCurves().map((c) => c.name));
  const net = $derived(
    st.netOn
      ? st.netCuts
          .filter((c) => c.curve && (Number.isFinite(c.min ?? NaN) || Number.isFinite(c.max ?? NaN)))
          .map((c) => ({ curve: c.curve, ...(c.min != null ? { min: c.min } : {}), ...(c.max != null ? { max: c.max } : {}) }))
      : [],
  );

  const q = createQuery<ZoneTableResult>(() =>
    project.summary?.zones.length ? { method: 'zone_table', params: { curves, net, filter: filter.value } } : null,
  );
  const d = $derived(q.data);

  // zones present in the result (stratigraphic order) -> chip row
  const zonesPresent = $derived.by(() => {
    if (!d) return [];
    const have = new Set(d.rows.map((r) => r.zone));
    return (project.summary?.zones ?? []).map((z) => z.name).filter((z) => have.has(z));
  });
  const shownZones = $derived(st.ztZones ? zonesPresent.filter((z) => st.ztZones!.includes(z)) : zonesPresent);
  function toggleZone(z: string) {
    const cur = st.ztZones ?? zonesPresent;
    const next = cur.includes(z) ? cur.filter((c) => c !== z) : [...cur, z];
    st.ztZones = next.length === zonesPresent.length ? null : next;
  }
  function onlyZone(z: string) {
    st.ztZones = st.ztZones && st.ztZones.length === 1 && st.ztZones[0] === z ? null : [z];
  }

  type Row = ZoneTableRow & { key: string; status: string } & Record<string, unknown>;
  const rows = $derived.by<Row[]>(() => {
    if (!d) return [];
    const keep = new Set(shownZones);
    return d.rows
      .filter((r) => keep.has(r.zone))
      .map((r) => {
        const row: Row = {
          ...r,
          key: `${r.well}|${r.zone}`,
          status: r.complete ? '' : thicknessReason(r),
        };
        for (const c of Object.keys(r.curves)) {
          row[`m_${c}`] = r.curves[c].mean;
          if (r.curves[c].meanNet !== undefined) row[`mn_${c}`] = r.curves[c].meanNet;
        }
        return row;
      });
  });
  const nIncomplete = $derived(rows.filter((r) => !r.complete).length);

  const columns = $derived.by<Column<Row>[]>(() => {
    const cols: Column<Row>[] = [
      { key: 'well', label: 'Well' },
      { key: 'zone', label: 'Zone', swatch: (r) => zoneColor(r.zone), sortValue: (r) => r.zoneCode },
      { key: 'topMd', label: 'Top MD', unit: 'm', format: (v) => fmt.fixed(v as number, 1), title: 'where the well first crosses the zone top (empty: it never does)' },
      { key: 'topTvdss', label: 'Top TVDSS', unit: 'm', format: (v) => fmt.fixed(v as number, 1), title: 'TVDSS of the zone top where the well first crosses it' },
      { key: 'mdThickness', label: 'Along hole', unit: 'm', format: (v) => fmt.fixed(v as number, 1), title: 'length of hole inside the zone, summed over re-entries - not a thickness of rock' },
      { key: 'tvdThickness', label: 'TVD thick.', unit: 'm', format: (v) => fmt.fixed(v as number, 1), title: `vertical zone thickness, only from a single crossing top to base at ≤ ${d?.maxInclination ?? 60}° apparent inclination; measured along the well path, not corrected for dip (error ≈ entry-exit offset × tan dip)` },
      { key: 'offset', label: 'Offset', unit: 'm', format: (v) => fmt.fixed(v as number, 0), title: 'horizontal distance between where the well enters and leaves the zone' },
      { key: 'status', label: 'Note', wrap: true, width: '200px', format: (v, r) => (r.complete ? '' : `⚠ ${v}`), sortValue: (r) => (r.complete ? 1 : 0), title: 'why the well gives no zone thickness: partial penetration, lateral, high-angle or repeated crossing' },
    ];
    if (net.length) {
      cols.push(
        { key: 'ntg', label: 'N/G', format: (v) => fmt.pct(v as number), title: 'net / evaluated along-hole length for the net cutoffs (filtered samples)' },
        { key: 'netTvdThickness', label: 'Net TVD', unit: 'm', format: (v) => fmt.fixed(v as number, 1), title: 'N/G × TVD thickness (needs a valid thickness)' },
      );
    }
    for (const c of d?.curves ?? []) {
      const unit = c.unit && c.unit !== 'v/v' ? c.unit : undefined;
      cols.push({ key: `m_${c.name}`, label: `${c.name} mean`, unit, format: (v) => fmt.num(v as number), title: `thickness-weighted mean ${c.name} of the filtered samples in the zone` });
      if (net.length) cols.push({ key: `mn_${c.name}`, label: `${c.name} net`, unit, format: (v) => fmt.num(v as number), title: `mean ${c.name} over net samples` });
    }
    // a column empty in every row only takes width (UX-09): drop it
    const empty = (k: string) => k === 'status' ? rows.every((r) => r.complete) : rows.every((r) => r[k] == null || r[k] === '' || (typeof r[k] === 'number' && !Number.isFinite(r[k] as number)));
    return cols.filter((c) => c.key === 'well' || c.key === 'zone' || !empty(c.key));
  });

  // selected row follows the highlighted well
  let selKey = $state<string | null>(null);
  const selectedKey = $derived.by(() => {
    const w = ui.highlightedWell;
    if (!w) return null;
    if (selKey && selKey.startsWith(w + '|')) return selKey;
    return rows.find((r) => r.well === w)?.key ?? null;
  });
  function click(r: Row) {
    if (ui.highlightedWell === r.well && selKey === r.key) {
      ui.highlightedWell = null;
      selKey = null;
    } else {
      ui.highlightedWell = r.well;
      selKey = r.key;
    }
  }
  /** logged hole below a well's first zone that is in no zone (drops out of zone-filtered results) */
  function unzonedText() {
    const u = d?.unzoned ?? [];
    if (!u.length) return '';
    const metres = u.reduce((a, w) => a + w.metres, 0);
    return `${fmt.num(metres)} m of hole in no zone (${u.map((w) => w.well).join(', ')})`;
  }
  function netText() {
    return net
      .map((c) => (c.min != null && c.max != null ? `${c.min} ≤ ${c.curve} ≤ ${c.max}` : c.min != null ? `${c.curve} ≥ ${c.min}` : `${c.curve} ≤ ${c.max}`))
      .join(', ');
  }
  const subtitle = $derived(
    [scopeText(), d ? `${fmt.plural(rows.length, 'well-zone')}` : '', nIncomplete ? `${nIncomplete} without a valid thickness` : '', unzonedText(), net.length ? `net: ${netText()}` : '']
      .filter(Boolean)
      .join(' · '),
  );
</script>

<Card title="Zones per well" {subtitle} stale={q.stale}>
  {#snippet actions()}
    <MultiSelect label="Curves" noun="curves" {items} value={st.ztCurves} onchange={(v) => (st.ztCurves = v)} width="130px" />
    <Toggle label="Net cutoffs" bind:checked={st.netOn} />
  {/snippet}

  {#if !project.summary?.zones.length}
    <EmptyState compact title="The project has no zones" message="Zone tables need a zonation (well tops or a zone log)." />
  {:else}
    {#if st.netOn}
      <div class="net">
        <span class="lbl">Net when</span>
        {#each st.netCuts as c, i (i)}
          <div class="cut">
            <NumberField label="Min" hideLabel bind:value={c.min} placeholder="min" width="64px" />
            <span class="le">≤</span>
            <Select label="Net curve" hideLabel bind:value={c.curve} options={curveOpts} width="96px" />
            <span class="le">≤</span>
            <NumberField label="Max" hideLabel bind:value={c.max} placeholder="max" width="64px" />
            <IconButton icon="x" size="sm" label="Remove cutoff" onclick={() => st.netCuts.splice(i, 1)} />
          </div>
          {#if i < st.netCuts.length - 1}<span class="lbl">and</span>{/if}
        {/each}
        {#if st.netCuts.length < 4}
          <Button size="sm" variant="ghost" icon="plus" onclick={() => st.netCuts.push({ curve: curveOpts[0] ?? '', min: null, max: null })}>Add</Button>
        {/if}
        {#if !net.length}<span class="hint">set a min or max to compute N/G</span>{/if}
      </div>
    {/if}
    {#if zonesPresent.length > 1}
      <div class="chips" role="group" aria-label="Zones shown">
        {#each zonesPresent as z (z)}
          {@const on = shownZones.includes(z)}
          <button type="button" class="chip" class:on aria-pressed={on} onclick={() => toggleZone(z)} ondblclick={() => onlyZone(z)} title="Click to toggle, double-click to show only this zone">
            <span class="sw" style:background={zoneColor(z)}></span>{z}
          </button>
        {/each}
      </div>
    {/if}
    {#if q.error && !d}
      <ErrorNotice error={q.error} onretry={q.refetch} />
    {:else if d && d.rows.length === 0}
      <EmptyState compact title="No well penetrates the selected zones" message="Widen the global filter (wells, zones)." icon="filter" />
    {:else if d}
      <DataTable
        {rows}
        {columns}
        rowKey="key"
        maxHeight="440px"
        dense
        selectedKey={selectedKey}
        onrowclick={click}
        exportName="zones-per-well"
        caption="Zones per well"
      />
    {/if}
  {/if}
  <LoadingVeil show={q.loading && !d} />
</Card>

<style>
  .net {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
    margin-bottom: 10px;
  }
  .cut {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .lbl,
  .le,
  .hint {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-bottom: 10px;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 26px;
    padding: 0 10px;
    border-radius: 13px;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink-2);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .chip.on {
    color: var(--ink);
    background: var(--surface-2);
  }
  .chip:not(.on) .sw {
    opacity: 0.3;
  }
  .chip:focus-visible {
    box-shadow: var(--focus-ring);
    outline: none;
  }
  .sw {
    width: 10px;
    height: 10px;
    border-radius: 2px;
  }
</style>
