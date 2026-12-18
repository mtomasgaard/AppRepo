<!--
  Step 5 - in-place volumes per zone / region with totals, a unit switch, the above-contact rule
  stated, a compact bar display of in-place by group, and statistics over a realisation set.
  The volumes take the draft contacts, and the applied Sw property follows the set-up, so dragging
  the FWL in step 1 changes them.
-->
<script lang="ts">
  import Info from '$lib/ui/Info.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { categorical, zoneColor as zoneColour } from '$lib/charts/colors';
  import { project } from '$lib/state/project.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import type { VolumeQuantity } from '$lib/api/types.simready';
  import { sr } from './store.svelte';
  import { realisationRole, type SimQueries } from './queries.svelte';
  import { gridSwState } from './summary.svelte';
  import { volUnit } from './units';

  let { q }: { q: SimQueries } = $props();
  const grid = $derived(project.summary!.grid!);
  const gridProps = $derived(grid.properties);
  const cont = $derived(gridProps.filter((p) => p.kind === 'continuous').map((p) => p.name));
  const v = $derived(q.vol.data);

  // defaults: grid porosity, the applied Sw (else the SWATINIT guess)
  $effect(() => {
    if (!sr.volPorosity || !cont.includes(sr.volPorosity)) sr.volPorosity = sr.gridPorosity ?? cont[0] ?? null;
    const sw = sr.applied?.name ?? (typeof sr.roles.SWATINIT === 'string' ? sr.roles.SWATINIT : null);
    if ((!sr.volSw || !cont.includes(sr.volSw)) && sw && cont.includes(sw)) sr.volSw = sw;
    if (sr.defaults && !sr.defaults.groupBy.includes(sr.volGroupBy)) sr.volGroupBy = sr.defaults.groupBy[0] ?? 'zone';
  });
  const groupOpts = $derived(
    (sr.defaults?.groupBy ?? ['zone']).map((g) => ({ value: g, label: g === 'zone' ? 'Zone' : g === 'region' ? 'Fluid region' : g })),
  );
  const ntgValue = $derived(sr.volNtg == null ? '' : String(sr.volNtg));
  const sets = $derived(sr.modeling?.sets ?? []);
  const swState = $derived(gridSwState(q));
  const ruleText = $derived(
    [
      sr.contactRule === 'partial'
        ? 'Above-contact rule: GRV, NRV and PV use the geometric fraction of each cell above the contact (the OWC where given, else the FWL).'
        : 'Above-contact rule: a cell counts in full when its centre is above the contact (OWC, else FWL), else not at all.',
      v?.swKind === 'cellAverage'
        ? `Sw (${v.properties.sw}) is a whole-cell average that already contains the water leg, so HCPV = bulk × N/G × φ × (1 − Sw): the contact fraction is not applied twice.`
        : v?.swKind === 'aboveContact'
          ? `Sw (${v.properties.sw}) is read as the saturation of the part above the contact: HCPV = PV above contact × (1 − Sw).`
          : '',
      swState === 'current' && v?.properties.sw === sr.applied?.name ? 'The Sw property follows the contacts and function of steps 1–2.' : '',
    ].filter(Boolean).join(' '),
  );

  const gas = $derived(!!v && v.totals.giipFree > 0 && v.totals.stoiip <= 0);
  const main: VolumeQuantity = $derived(gas ? 'giipFree' : 'stoiip');
  const COLS: { key: VolumeQuantity; label: string; title: string }[] = [
    { key: 'grv', label: 'GRV', title: 'gross rock volume above the contact' },
    { key: 'nrv', label: 'NRV', title: 'net rock volume (GRV × N/G)' },
    { key: 'pv', label: 'PV', title: 'pore volume above the contact' },
    { key: 'hcpv', label: 'HCPV', title: 'hydrocarbon pore volume' },
    { key: 'stoiip', label: 'STOIIP', title: 'stock-tank oil initially in place = HCPV oil / Bo' },
    { key: 'giip', label: 'GIIP', title: 'free gas / Bg + solution gas (STOIIP × Rs)' },
  ];
  function val(x: number, k: VolumeQuantity) {
    return x * volUnit(k, sr.unit).factor;
  }
  const rows = $derived(
    (v?.rows ?? []).map((r) => ({ name: Object.values(r.keys).join(' · '), ...r })),
  );
  const allRows = $derived(v ? [...rows, { name: 'Total', keys: {}, ...v.totals }] : []);
  const maxMain = $derived(Math.max(1e-9, ...rows.map((r) => r[main])));
  const zoneColor = (name: string, i: number) => (sr.volGroupBy === 'zone' ? zoneColour(name) : categorical(i));
  const stat = $derived(v?.realisations?.statistics[main]);
  const role = $derived(sr.realSet ? realisationRole(sr.realSet) : null);
</script>

<div class="view-page">
  <Card title="Volume inputs">
    <div class="row">
      <Select label="Porosity" value={sr.volPorosity ?? ''} options={cont} onchange={(x) => (sr.volPorosity = x)} width="210px" />
      <Select
        label="N/G"
        value={ntgValue}
        options={[{ value: '', label: 'none (= 1)' }, ...(typeof sr.volNtg === 'number' ? [{ value: String(sr.volNtg), label: `constant ${sr.volNtg}` }] : []), ...cont.map((c) => ({ value: c, label: c }))]}
        onchange={(x) => (sr.volNtg = x === '' ? null : Number.isFinite(Number(x)) ? Number(x) : x)}
        width="190px"
      />
      <Select label="Water saturation" value={sr.volSw ?? ''} options={[{ value: '', label: 'none (rock volumes only)' }, ...cont.map((c) => ({ value: c, label: c }))]} onchange={(x) => (sr.volSw = x || null)} width="290px" />
      <Select label="Group by" bind:value={sr.volGroupBy} options={groupOpts} width="190px" />
      <Segmented label="Contact rule" hideLabel={false} bind:value={sr.contactRule} options={[{ value: 'partial', label: 'Partial cells' }, { value: 'centre', label: 'Cell centre' }]} />
      <Segmented label="Units" hideLabel={false} bind:value={sr.unit} options={[{ value: 'metric', label: 'Sm³' }, { value: 'field', label: 'stb / scf' }]} />
      {#if sets.length}
        <Select label="Realisations" value={sr.realSet ?? ''} options={[{ value: '', label: 'none' }, ...sets.map((s) => ({ value: s.name, label: `${s.name} (${s.realizations.length})` }))]} onchange={(x) => (sr.realSet = x || null)} width="260px" />
      {/if}
    </div>
    <!-- the counting rule on hover (text diet); a stale Sw stays visible -->
    <p class="rule">
      How the volumes count <Info text={ruleText} />
      {#if v?.properties.sw === '(saturation-height model)'}· Sw computed live from steps 1–2 ({sr.applied?.name} {swState === 'outdated' ? 'outdated — re-apply in step 3' : 'being updated'}){:else if swState === 'outdated'}· <b>the Sw property is outdated</b> — re-apply in step 3{/if}
    </p>
  </Card>

  {#if q.vol.error}
    <ErrorNotice error={q.vol.error} onretry={q.vol.refetch} />
  {:else if !v}
    <div class="ph"><LoadingVeil show={!!q.volParams} /></div>
  {:else}
    <div class="tiles">
      {#each [{ k: 'grv' as const, l: 'GRV above contact' }, { k: 'pv' as const, l: 'Pore volume above contact' }, { k: 'hcpv' as const, l: 'HCPV' }, { k: main, l: gas ? 'Free GIIP' : 'STOIIP' }, { k: 'giip' as const, l: 'GIIP (free + solution)' }] as t (t.l)}
        {@const u = volUnit(t.k, sr.unit)}
        <div class="tile" class:fade={q.vol.loading}><span class="l">{t.l}</span><span class="v">{fmt.num(v.totals[t.k] * u.factor)} <small>{u.label}</small></span></div>
      {/each}
    </div>
    <div class="view-grid">
      <Card title="{gas ? 'Free GIIP' : 'STOIIP'} by {groupOpts.find((g) => g.value === sr.volGroupBy)?.label.toLowerCase()}" subtitle="{fmt.int(v.totals.nCells)} cells; {v.regions.map((r) => `${r.name}: FWL ${fmt.num(r.fwl)}${r.owc != null ? `, OWC ${fmt.num(r.owc)}` : ''}${r.goc != null ? `, GOC ${fmt.num(r.goc)}` : ''}, Bo ${r.bo}`).join(' · ')}" stale={q.vol.stale} class="span-12">
        <div class="bars">
          {#each rows as r, i (r.name)}
            <div class="bar">
              <span class="bl">{r.name}</span>
              <span class="track"><span class="fill" style:width="{(100 * r[main]) / maxMain}%" style:background={zoneColor(r.name, i)}></span></span>
              <span class="bv">{fmt.num(val(r[main], main))} {volUnit(main, sr.unit).label}</span>
            </div>
          {/each}
        </div>
        {#if v.simulator}
          {@const st = v.simulator.total}
          {@const u = volUnit('hcpv', sr.unit)}
          <p class="note">
            In the simulator: HCPV {fmt.num(st.hcpvSimulator * u.factor)} {u.label}{st.relative != null ? ` (${(st.relative * 100).toFixed(2)} %)` : ''}
            <Info text="The hydrocarbon pore volume a simulator holds when this Sw is exported unchanged as SWATINIT and honoured at cell centres above the FWL, against the volumes above. The export's default SWATINIT ('conserve') makes the simulator match the volumes above." />
          </p>
        {/if}
        {#if v.notes.length}
          <details class="fold">
            <summary>Notes ({v.notes.length})</summary>
            {#each v.notes as n, i (i)}<p class="note">{n}</p>{/each}
          </details>
        {/if}
      </Card>
      <Card title="Volumes" subtitle="Rock volumes in {volUnit('grv', sr.unit).label}, pore volumes in {volUnit('pv', sr.unit).label} (reservoir)" stale={q.vol.stale} class="span-12" flush>
        <DataTable
          rows={allRows}
          rowKey="name"
          exportName="volumes"
          columns={[
            { key: 'name', label: groupOpts.find((g) => g.value === sr.volGroupBy)?.label ?? 'Group' },
            { key: 'nCells', label: 'Cells', format: (x) => fmt.int(x as number) },
            ...COLS.map((c) => ({ key: c.key, label: c.label, unit: volUnit(c.key, sr.unit).label, title: c.title, format: (x: unknown) => fmt.num(val(x as number, c.key)) })),
          ]}
        />
      </Card>
    </div>
    {#if v.realisations && stat}
      <Card title="Over the realisations of {sr.realSet}" subtitle="{fmt.int(stat.n)} cases; each replaces the {role} property, everything else stays as above">
        <div class="pct">
          <div><span class="l">P10 (statistical: 10 % of cases below) = low case, “P90” in exceedance terms</span><span class="v">{fmt.num(val(stat.p10, main))} {volUnit(main, sr.unit).label}</span></div>
          <div><span class="l">P50 = median</span><span class="v">{fmt.num(val(stat.p50, main))} {volUnit(main, sr.unit).label}</span></div>
          <div><span class="l">P90 (statistical) = high case, “P10” in exceedance terms</span><span class="v">{fmt.num(val(stat.p90, main))} {volUnit(main, sr.unit).label}</span></div>
          <div><span class="l">Mean ± std</span><span class="v">{fmt.num(val(stat.mean, main))} ± {fmt.num(val(stat.std, main))}</span></div>
        </div>
        {#if role === 'porosity'}<p class="note">The Sw property stays {v.properties.sw} in every case: it was computed with the base porosity.</p>{/if}
        {#snippet table()}
          <DataTable
            rows={v.realisations!.cases.map((c) => ({ label: c.label, prop: c.properties[role ?? 'porosity'], ...c.totals }))}
            rowKey="label"
            exportName="volumes-realisations"
            columns={[
              { key: 'label', label: 'Case' },
              { key: 'prop', label: 'Property' },
              ...COLS.map((c) => ({ key: c.key, label: c.label, unit: volUnit(c.key, sr.unit).label, format: (x: unknown) => fmt.num(val(x as number, c.key)) })),
            ]}
          />
        {/snippet}
      </Card>
    {/if}
  {/if}
</div>

<style>
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: flex-end;
  }
  .rule {
    margin: var(--space-3) 0 0;
    font-size: var(--fs-sm);
    line-height: 1.45;
    color: var(--ink-2);
  }
  .ph {
    position: relative;
    height: 240px;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: var(--space-3);
  }
  .tile {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: var(--space-3) var(--space-4);
    display: flex;
    flex-direction: column;
    gap: 2px;
    transition: opacity 0.15s;
  }
  .tile.fade {
    opacity: 0.55;
  }
  .tile .l {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .tile .v {
    font-size: var(--fs-xl);
    font-weight: 600;
  }
  .tile small {
    font-size: var(--fs-sm);
    font-weight: 400;
    color: var(--ink-2);
  }
  .bars {
    max-width: 820px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .bar {
    display: grid;
    grid-template-columns: 140px minmax(0, 1fr) 120px;
    gap: var(--space-2);
    align-items: center;
    font-size: var(--fs-sm);
  }
  .bl {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .track {
    height: 18px;
  }
  .fill {
    display: block;
    height: 100%;
    border-radius: 0 4px 4px 0;
    min-width: 1px;
  }
  .bv {
    font-variant-numeric: tabular-nums;
    min-width: 96px;
    text-align: right;
  }
  .note {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin: var(--space-2) 0 0;
  }
  .pct {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: var(--space-3);
  }
  .pct > div {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .pct .l {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .pct .v {
    font-size: var(--fs-lg);
    font-weight: 600;
  }
  @container view (max-width: 1072px) {
    .tiles {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }
  .fold summary {
    cursor: pointer;
    color: var(--ink-3);
    font-size: 12px;
    margin-top: 6px;
  }
</style>
