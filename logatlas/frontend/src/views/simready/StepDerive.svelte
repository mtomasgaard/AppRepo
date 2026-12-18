<!--
  Step 4 - derived properties: the fixed recipes of simready_derive (no expression evaluation),
  each with a one-line statement of what it does, and a poro-perm transform fitted to the logs
  for a grid without permeability. Each result is assigned to its simulator role.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { SimreadyPoropermFit } from '$lib/api/types.simready';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { sr } from './store.svelte';
  import { pnum } from './units';

  const grid = $derived(project.summary!.grid!);
  const gridProps = $derived(grid.properties);
  const cont = $derived(gridProps.filter((p) => p.kind === 'continuous').map((p) => p.name));
  const disc = $derived(gridProps.filter((p) => p.kind === 'discrete'));
  const curves = $derived(sr.setup?.defaults.curves);
  const hasZones = $derived(grid.zones.length > 0);
  function propInfo(name: string | number | null | undefined) {
    return typeof name === 'string' ? gridProps.find((p) => p.name === name) : undefined;
  }
  function stats(name: string | number | null | undefined) {
    const p = propInfo(name);
    if (!p) return '';
    if (p.kind === 'discrete') return `${p.codes.length} codes: ${p.codes.map((c) => `${c.code} ${c.name}`).join(', ')}`;
    return `range ${fmt.num(p.min)} – ${fmt.num(p.max)}, mean ${fmt.num(p.mean)} over ${fmt.int(p.nDefined)} cells`;
  }

  // ---------------------------------------------------------------- poro-perm
  const initCurves = sr.setup?.defaults.curves;
  let ppBy = $state<'all' | 'zone' | 'curve'>(initCurves?.discreteCurves.length ? 'curve' : 'all');
  let ppCurve = $state(initCurves?.discreteCurves[0] ?? '');
  let ppMethod = $state<'rma' | 'linear'>('linear');
  let ppName = $state('PERMX');
  let ppMax = $state<number | null>(20000);
  const ppProperty = $derived(disc.find((p) => p.curve === ppCurve)?.name ?? disc[0]?.name ?? null);
  const pp = createQuery<SimreadyPoropermFit>(() =>
    curves?.porosity && curves.permeability
      ? {
          method: 'simready_poroperm_fit',
          params: {
            porosityCurve: sr.porosityCurve ?? curves.porosity,
            permeabilityCurve: sr.permeabilityCurve ?? curves.permeability,
            by: ppBy,
            ...(ppBy === 'curve' ? { curve: ppCurve } : {}),
            method: ppMethod,
            filter: filter.value,
          },
        }
      : null,
  );
  async function derivePerm() {
    const f = pp.data;
    if (!f || !sr.gridPorosity) return;
    const params: Record<string, unknown> = {
      porosity: sr.gridPorosity,
      table: f.table.map((t) => ({ key: t.key, a: t.a, b: t.b })),
      default: f.default ? { a: f.default.a, b: f.default.b } : null,
    };
    if (ppMax != null) params.max = ppMax;
    if (ppBy === 'zone') params.by = 'zone';
    else if (ppBy === 'curve' && ppProperty) Object.assign(params, { by: 'property', property: ppProperty });
    else params.by = 'all';
    const r = await sr.derive({ name: ppName, operation: 'poroperm', params, curve: f.permeabilityCurve }, 'PERMX');
    if (r && !sr.gridPermeability) sr.gridPermeability = r.created;
    else if (r) sr.gridPermeability = r.created;
  }

  // ---------------------------------------------------------------- Kv/Kh
  let kvMode = $state<'one' | 'zone'>('one');
  let kvRatio = $state<number | null>(0.1);
  let kvZone = $state<Record<string, number | null>>({});
  const kSource = $derived((typeof sr.roles.PERMX === 'string' ? sr.roles.PERMX : null) ?? sr.gridPermeability);
  async function derivePermz() {
    if (!kSource) return;
    const params: Record<string, unknown> = { permeability: kSource };
    if (kvMode === 'one') params.ratio = kvRatio ?? 0.1;
    else {
      params.by = 'zone';
      params.table = grid.zones.map((z) => ({ key: z.name, ratio: kvZone[z.name] ?? kvRatio ?? 0.1 }));
      params.default = { ratio: kvRatio ?? 0.1 };
    }
    await sr.derive({ name: 'PERMZ', operation: 'kvkh', params }, 'PERMZ');
  }
  async function derivePermy() {
    if (!kSource) return;
    await sr.derive({ name: 'PERMY', operation: 'linear', params: { source: kSource, scale: 1 } }, 'PERMY');
  }

  // ---------------------------------------------------------------- N/G
  let ntgMode = $state<'none' | 'constant' | 'lookup' | 'property'>(
    sr.roles.NTG == null ? 'none' : typeof sr.roles.NTG === 'number' ? 'constant' : 'property',
  );
  let ntgConst = $state<number | null>(typeof sr.roles.NTG === 'number' ? sr.roles.NTG : 0.85);
  let ntgProp = $state(typeof sr.roles.NTG === 'string' ? sr.roles.NTG : '');
  const initGrid = project.summary?.grid;
  let ntgLookupBy = $state<string>(initGrid?.properties.find((p) => p.kind === 'discrete')?.name ?? (initGrid?.zones.length ? '__zone' : ''));
  let ntgTable = $state<Record<string, number | null>>({});
  const lookupKeys = $derived.by<{ key: string | number; label: string }[]>(() => {
    if (ntgLookupBy === '__zone') return grid.zones.map((z) => ({ key: z.name, label: z.name }));
    return (gridProps.find((p) => p.name === ntgLookupBy)?.codes ?? []).map((c) => ({ key: c.code, label: c.name }));
  });
  function applyNtg() {
    if (ntgMode === 'none') sr.roles.NTG = null;
    else if (ntgMode === 'constant') sr.roles.NTG = ntgConst;
    else if (ntgMode === 'property') sr.roles.NTG = ntgProp || null;
    sr.volNtg = sr.roles.NTG ?? null;
  }
  async function deriveNtg() {
    const params: Record<string, unknown> = {
      table: lookupKeys.map((k) => ({ key: k.key, value: ntgTable[String(k.key)] ?? 1 })),
      default: { value: 1 },
      min: 0,
      max: 1,
    };
    if (ntgLookupBy === '__zone') params.by = 'zone';
    else Object.assign(params, { by: 'property', property: ntgLookupBy });
    const r = await sr.derive({ name: 'NTG', operation: 'lookup', params }, 'NTG');
    if (r) sr.volNtg = r.created;
  }

  // ---------------------------------------------------------------- activity mask
  let maskPoro = $state<number | null>(0.01);
  let maskPv = $state<number | null>(1);
  async function deriveMask() {
    const params: Record<string, unknown> = { names: ['Inactive', 'Active'] };
    if (maskPoro != null && sr.gridPorosity) params.conditions = [{ property: sr.gridPorosity, min: maskPoro }];
    if (maskPv != null && sr.gridPorosity) Object.assign(params, { minPoreVolume: maskPv, porosity: sr.gridPorosity, ntg: sr.roles.NTG ?? 1 });
    await sr.derive({ name: 'ACTNUM_MASK', operation: 'cutoff', params }, 'ACTNUM');
  }

  // ---------------------------------------------------------------- regions
  const modelSaved = $derived(!!sr.setup?.model);
  async function deriveRegions(name: string, source: 'zones' | 'contactRegions' | 'rockTypes', role: 'FIPNUM' | 'EQLNUM' | 'SATNUM') {
    const params: Record<string, unknown> = { source };
    if (source === 'rockTypes') {
      if (sr.gridRockType) params.property = sr.gridRockType;
      if (sr.gridPermeability) params.permeability = sr.gridPermeability;
    }
    await sr.derive({ name, operation: 'regions', params }, role);
  }
</script>

<div class="view-page">
  {#if sr.actionError}<ErrorNotice error={sr.actionError} title="The property could not be made" />{/if}
  <div class="view-grid">
    <Card title="Permeability from porosity" subtitle="log10 K[mD] = a + b · φ, fitted to the logs and applied to the grid porosity ({sr.gridPorosity ?? 'none chosen'})" stale={pp.stale} class="span-7">
      {#snippet actions()}
        <Segmented label="Regression" size="sm" bind:value={ppMethod} options={[{ value: 'linear', label: 'Least squares' }, { value: 'rma', label: 'RMA' }]} />
      {/snippet}
      <p class="what">
        A deterministic transform: every cell gets the permeability its porosity predicts, without scatter, so it understates
        permeability heterogeneity compared with a simulated permeability. {ppMethod === 'rma'
          ? 'Reduced major axis keeps the spread of log K but is not a predictor: with a weak correlation its slope is arbitrary.'
          : 'Least squares of log K on porosity is the unbiased predictor of log K for a given porosity (the default).'}
        Groups with r² below {pp.data?.minR2 ?? 0.3} or a slope ≤ 0 are guarded: see the notes in the table.
        {#if grid.properties.some((p) => p.curve === curves?.permeability)}The grid already has a permeability property.{/if}
      </p>
      <div class="row">
        <Segmented label="Transform per" hideLabel={false} bind:value={ppBy} options={[{ value: 'all', label: 'All' }, ...(hasZones ? [{ value: 'zone' as const, label: 'Zone' }] : []), ...(curves?.discreteCurves.length ? [{ value: 'curve' as const, label: 'Discrete log' }] : [])]} />
        {#if ppBy === 'curve'}
          <Select label="Log" bind:value={ppCurve} options={curves?.discreteCurves ?? []} />
          <Select label="Same codes on the grid" value={ppProperty ?? ''} options={disc.map((p) => p.name)} onchange={() => {}} disabled />
        {/if}
        <NumberField label="Clip at" bind:value={ppMax} unit="mD" width="100px" />
        <label class="txt"><span>Property name</span><input bind:value={ppName} /></label>
        <Button variant="primary" disabled={!pp.data || !sr.gridPorosity || !!sr.busy} onclick={derivePerm}>Create {ppName}</Button>
      </div>
      {#if pp.error}<ErrorNotice error={pp.error} compact />{/if}
      {#if pp.data}
        <DataTable
          dense
          rows={[...pp.data.table, ...(pp.data.default ? [{ key: '*', label: 'All samples (default)', n: pp.data.n, ...pp.data.default, fitA: pp.data.default.a, fitB: pp.data.default.b, fallback: null, note: '' }] : [])]}
          rowKey={(r) => String(r.key)}
          exportName="poroperm-transform"
          columns={[
            { key: 'label', label: 'Group' },
            { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
            { key: 'a', label: 'a', format: (v) => pnum(v as number) },
            { key: 'b', label: 'b', format: (v) => pnum(v as number) },
            { key: 'r2', label: 'r²', format: (v) => (v == null ? '–' : (v as number).toFixed(2)) },
            { key: 'k20', label: 'K at φ 0.20', unit: 'mD', format: (_v, r) => (r.a == null || r.b == null ? 'no transform' : fmt.num(10 ** (r.a + r.b * 0.2))) },
            { key: 'fitB', label: 'own fit b', format: (v) => (v == null ? '–' : pnum(v as number)) },
            { key: 'note', label: 'Guard', format: (v, r) => (r.fallback ? `${r.fallback === 'ols' ? 'OLS used' : r.fallback === 'pooled' ? 'pooled used' : 'no transform'}: ${v}` : ((v as string) ?? '')) },
          ]}
        />
        {#each pp.data.warnings ?? [] as w (w)}<p class="small warn">{w}</p>{/each}
        <p class="small">{fmt.int(pp.data.n)} samples with porosity and permeability > 0 ({pp.data.porosityCurve}, {pp.data.permeabilityCurve}). Groups without a transform use the default.</p>
      {/if}
    </Card>

    <div class="span-5 col">
      <Card title="Vertical and J-direction permeability">
        <p class="what">PERMZ = (Kv/Kh) × {kSource ?? 'PERMX'}, one ratio or one per zone. An unassigned PERMY is exported as a copy of PERMX.</p>
        <div class="row">
          <Segmented label="Kv/Kh" hideLabel={false} bind:value={kvMode} options={[{ value: 'one', label: 'One ratio' }, ...(hasZones ? [{ value: 'zone' as const, label: 'Per zone' }] : [])]} />
          <NumberField label={kvMode === 'one' ? 'Kv/Kh' : 'Default'} bind:value={kvRatio} min={0} max={1} width="80px" />
        </div>
        {#if kvMode === 'zone'}
          <div class="row">
            {#each grid.zones as z (z.name)}
              <NumberField label={z.name} value={kvZone[z.name] ?? kvRatio} min={0} max={1} width="80px" onchange={(v) => (kvZone[z.name] = v)} />
            {/each}
          </div>
        {/if}
        <div class="row">
          <Button variant="primary" disabled={!kSource || !!sr.busy} onclick={derivePermz}>Create PERMZ</Button>
          <Button disabled={!kSource || !!sr.busy} onclick={derivePermy}>Create PERMY = {kSource ?? 'PERMX'}</Button>
        </div>
        {#if !kSource}<p class="small">Needs a permeability property (create one on the left).</p>{/if}
        {#if propInfo(sr.roles.PERMZ)}<p class="small">PERMZ: {stats(sr.roles.PERMZ)}</p>{/if}
      </Card>

      <Card title="Net-to-gross">
        <p class="what">
          {ntgMode === 'none'
            ? 'No N/G: porosity and permeability are net values (N/G = 1).'
            : ntgMode === 'constant'
              ? 'One N/G for every cell.'
              : ntgMode === 'lookup'
                ? 'An N/G value per zone or per facies code.'
                : 'An existing N/G property (e.g. from the Modelling view).'}
        </p>
        <Segmented label="N/G" bind:value={ntgMode} options={[{ value: 'none', label: 'None' }, { value: 'constant', label: 'Constant' }, { value: 'lookup', label: 'Per class' }, { value: 'property', label: 'Property' }]} />
        <div class="row">
          {#if ntgMode === 'constant'}
            <NumberField label="N/G" bind:value={ntgConst} min={0} max={1} width="80px" />
          {:else if ntgMode === 'property'}
            <Select label="Property" bind:value={ntgProp} options={['', ...cont]} />
          {:else if ntgMode === 'lookup'}
            <Select label="Per" bind:value={ntgLookupBy} options={[...(hasZones ? [{ value: '__zone', label: 'Zone' }] : []), ...disc.map((p) => ({ value: p.name, label: p.name }))]} />
          {/if}
        </div>
        {#if ntgMode === 'lookup'}
          <div class="row">
            {#each lookupKeys as k (k.key)}
              <NumberField label={k.label} value={ntgTable[String(k.key)] ?? 1} min={0} max={1} width="70px" onchange={(v) => (ntgTable[String(k.key)] = v)} />
            {/each}
          </div>
          <Button variant="primary" disabled={!!sr.busy} onclick={deriveNtg}>Create NTG</Button>
        {:else}
          <Button variant="primary" onclick={applyNtg}>Use for NTG</Button>
        {/if}
        <p class="small">NTG role now: {sr.roles.NTG == null ? 'unassigned (N/G = 1)' : typeof sr.roles.NTG === 'number' ? `constant ${sr.roles.NTG}` : `${sr.roles.NTG} (${stats(sr.roles.NTG)})`}</p>
      </Card>
    </div>

    <Card title="Activity mask" class="span-6">
      <p class="what">
        ACTNUM-style mask: 1 where porosity reaches the cutoff and the cell holds at least the minimum pore volume
        (bulk × N/G × φ, as MINPV would remove it), else 0. Cells with 0 are treated as inactive in the checks and the export.
      </p>
      <div class="row">
        <NumberField label="Porosity at least" bind:value={maskPoro} unit="v/v" width="100px" />
        <NumberField label="Pore volume at least" bind:value={maskPv} unit="m³" width="100px" />
        <Button variant="primary" disabled={!sr.gridPorosity || !!sr.busy} onclick={deriveMask}>Create ACTNUM_MASK</Button>
      </div>
      {#if propInfo(sr.roles.ACTNUM)}<p class="small">{sr.roles.ACTNUM}: {stats(sr.roles.ACTNUM)}</p>{/if}
    </Card>

    <Card title="Region numbers" class="span-6">
      <p class="what">Integer region arrays with code names: in-place reporting by zone, equilibration by fluid region, saturation tables by rock type.</p>
      <div class="regions">
        <div>
          <Button disabled={!hasZones || !!sr.busy} onclick={() => deriveRegions('FIPNUM', 'zones', 'FIPNUM')}>FIPNUM by zone</Button>
          <span class="small">{hasZones ? '1..n by grid zone' : 'the grid has no zones'}</span>
        </div>
        <div>
          <Button disabled={!!sr.busy} onclick={() => deriveRegions('EQLNUM', 'contactRegions', 'EQLNUM')}>EQLNUM by fluid region</Button>
          <span class="small">fluid region + 1; code 1 = the default system ({sr.regions.length + 1} systems in the current contacts)</span>
        </div>
        <div>
          <Button disabled={!modelSaved || !!sr.busy} onclick={() => deriveRegions('SATNUM', 'rockTypes', 'SATNUM')}>SATNUM by rock type</Button>
          <span class="small">{modelSaved ? 'one table per rock type of the saved saturation model' : 'save the saturation model (step 2) first'}</span>
        </div>
      </div>
      {#each ['FIPNUM', 'EQLNUM', 'SATNUM'] as r (r)}
        {#if propInfo(sr.roles[r as 'FIPNUM'])}<p class="small">{r}: {stats(sr.roles[r as 'FIPNUM'])}</p>{/if}
      {/each}
    </Card>
  </div>
</div>

<style>
  .what {
    margin: 0 0 var(--space-3);
    font-size: var(--fs-sm);
    line-height: 1.45;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: flex-end;
    margin-bottom: var(--space-3);
  }
  .col {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }
  .small {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin: 6px 0 0;
    line-height: 1.4;
  }
  .small.warn {
    color: var(--status-warning);
  }
  .txt {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .txt input {
    height: var(--control-h);
    width: 110px;
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    padding: 0 8px;
  }
  .regions {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }
  .regions > div {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  .regions .small {
    margin: 0;
  }
</style>
