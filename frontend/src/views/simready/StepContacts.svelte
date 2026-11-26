<!--
  Step 1 - contacts & fluids. Regions with their FWL / OWC / GOC and fluid factors, the stated
  source of the suggested numbers, and the interactive aid: log Sw against depth with the contact
  lines (drag the FWL: the fit, the grid Sw and the volumes follow) beside the FWL scan.
-->
<script lang="ts">
  import { createQuery } from '$lib/api/query.svelte';
  import type { SatFwlScan } from '$lib/api/types.saturation';
  import { fmt } from '$lib/charts/fmt';
  import { filter } from '$lib/state/filter.svelte';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import ZoneChips from '$lib/ui/ZoneChips.svelte';
  import DepthSwPlot, { type ContactLine } from './DepthSwPlot.svelte';
  import FwlScanChart from './FwlScanChart.svelte';
  import FluidsCard from './FluidsCard.svelte';
  import { sr, type DraftRegion } from './store.svelte';
  import type { SimQueries } from './queries.svelte';
  import { refetchOnRev } from './queries.svelte';
  import { su } from './units';

  let { q }: { q: SimQueries } = $props();
  const setup = $derived(sr.setup!);
  const grid = $derived(project.summary?.grid ?? null);
  const discreteProps = $derived((grid?.properties ?? []).filter((p) => p.kind === 'discrete'));

  // ---------------------------------------------------------------- regions
  const ORIGIN: Record<string, string> = {
    saved: 'Saved with the project',
    manifest: 'From the project manifest',
    sample: 'Suggested for this sample',
    empty: 'Nothing set yet',
  };
  const regionByOptions = $derived([
    { value: 'all', label: 'One system (+ per-well regions)' },
    { value: 'zone', label: 'By zone' },
    ...(discreteProps.length ? [{ value: 'property', label: 'By grid property' }] : []),
  ]);
  const zoneNames = $derived(setup.gridZones.length ? setup.gridZones : setup.zones);
  const regionCodes = $derived(discreteProps.find((p) => p.name === sr.regionProperty)?.codes ?? []);
  const wellItems = $derived((project.summary?.wells ?? []).map((w) => ({ value: w.name })));

  function addRegion() {
    const n = sr.regions.length + 1;
    sr.regions.push({ name: `Region ${n}`, zones: [], codes: [], wells: [], fwl: sr.fluid.fwl, owc: null, goc: null, bo: null, rs: null });
  }
  function membership(r: DraftRegion): string {
    const parts: string[] = [];
    if (r.zones.length) parts.push(r.zones.join(', '));
    if (r.codes.length) parts.push('codes ' + r.codes.join(', '));
    if (r.wells.length) parts.push(fmt.plural(r.wells.length, 'well'));
    return parts.join(' · ') || 'nothing yet';
  }

  // ---------------------------------------------------------------- depth plot
  const points = $derived(q.fit.data?.points);
  const domain = $derived.by<[number, number]>(() => {
    let lo = Infinity, hi = -Infinity;
    const p = points;
    if (p) {
      for (let i = 0; i < p.tvdss.length; i++) {
        const d = p.tvdss[i];
        if (Number.isFinite(d)) { if (d < lo) lo = d; if (d > hi) hi = d; }
      }
    }
    const c = setup.contacts;
    for (const v of [c.default.fwl, c.default.owc, c.default.goc, ...c.regions.flatMap((r) => [r.fwl, r.owc, r.goc])])
      if (v != null) { lo = Math.min(lo, v - 10); hi = Math.max(hi, v + 10); }
    if (!Number.isFinite(lo)) return [0, 100];
    const pad = (hi - lo) * 0.03 + 2;
    return [Math.floor(lo - pad), Math.ceil(hi + pad)];
  });
  const lines = $derived.by<ContactLine[]>(() => {
    const out: ContactLine[] = [];
    const add = (i: number, region: string, f: { fwl: number | null; owc: number | null; goc: number | null }, secondary: boolean) => {
      for (const kind of ['goc', 'owc', 'fwl'] as const) {
        const d = f[kind];
        if (d != null) out.push({ key: `${i}:${kind}`, kind, region, depth: d, editable: true, secondary });
      }
    };
    add(-1, sr.regions.length ? 'Default' : 'all wells', sr.fluid, false);
    sr.regions.forEach((r, i) => add(i, r.name, r, true));
    return out;
  });
  function setContact(key: string, depth: number) {
    const [is, kind] = key.split(':') as [string, 'fwl' | 'owc' | 'goc'];
    const i = Number(is);
    if (i < 0) sr.fluid[kind] = depth;
    else sr.regions[i][kind] = depth;
  }
  let showPredicted = $state(true);

  // ---------------------------------------------------------------- FWL scan
  $effect(() => {
    if (!sr.scanRange) {
      const f = setup.contacts.default.fwl ?? domain[1] - 50;
      sr.scanRange = [Math.round(f - 40), Math.round(f + 40)];
    }
  });
  let scanFrozen = $state<{ contacts: typeof sr.contacts; model: typeof q.model } | null>(null);
  // the scan holds the contacts / model of the last drop: dragging does not re-run it
  $effect(() => {
    if (sr.dragging) return;
    const c = sr.contacts;
    const m = q.model;
    const t = setTimeout(() => (scanFrozen = { contacts: c, model: m }), 300);
    return () => clearTimeout(t);
  });
  const scan = createQuery<SatFwlScan>(() => {
    if (!scanFrozen || !sr.scanRange) return null;
    const p: Record<string, unknown> = {
      ...sr.fitSpec,
      by: sr.scanBy,
      fwlMin: sr.scanRange[0],
      fwlMax: sr.scanRange[1],
      steps: 41,
      filter: filter.value,
      contacts: scanFrozen.contacts,
    };
    if (sr.scanFixed && scanFrozen.model) {
      p.fixedModel = true;
      p.model = scanFrozen.model;
    }
    return { method: 'sat_fwl_scan', params: p };
  }, { debounceMs: 250 });
  refetchOnRev(scan);
  const scanDomain = $derived<[number, number]>(
    sr.scanRange ? [Math.min(domain[0], sr.scanRange[0]), Math.max(domain[1], sr.scanRange[1])] : domain,
  );
  const scanRows = $derived(
    (scan.data?.units ?? []).map((u) => ({
      name: u.name,
      currentFwl: u.currentFwl,
      bestFwl: u.bestFwl,
      shift: u.bestFwl != null && u.currentFwl != null ? u.bestFwl - u.currentFwl : null,
      bestRmse: u.bestRmse,
      n: u.n,
      edge: u.atEdge ? 'at range end' : '',
    })),
  );
  function useBest(name: string, best: number | null) {
    if (best == null) return;
    if (name === 'Default') sr.fluid.fwl = best;
    else {
      const r = sr.regions.find((x) => x.name === name);
      if (r) r.fwl = best;
    }
  }
  const fitN = $derived(q.fit.data?.counts);
</script>

<div class="view-page">
  <div class="view-grid">
    <Card title="Fluid contacts" subtitle="Depths in m TVDSS, positive down. Heights and capillary pressure count from the free-water level (FWL)." class="span-8">
      {#snippet actions()}
        {#if sr.contactsDirty}
          <Button variant="ghost" size="sm" onclick={() => sr.revertContacts()}>Revert</Button>
        {/if}
        <Button variant="primary" size="sm" icon="check" disabled={!sr.contactsDirty || !!sr.busy} onclick={() => sr.saveContacts()}>
          {sr.contactsDirty ? 'Save contacts' : 'Saved'}
        </Button>
      {/snippet}
      <div class="row">
        <Select label="Regions" bind:value={sr.regionBy} options={regionByOptions} width="320px" />
        {#if sr.regionBy === 'property'}
          <Select label="Region property" value={sr.regionProperty ?? ''} options={discreteProps.map((p) => p.name)} onchange={(v) => (sr.regionProperty = v)} />
        {/if}
      </div>
      <div class="tscroll"><table class="systems">
        <thead>
          <tr>
            <th>Fluid system</th>
            <th>Covers</th>
            <th class="n">FWL</th>
            <th class="n">OWC</th>
            <th class="n">GOC</th>
            <th class="n">Bo</th>
            <th class="n">Rs</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="name">Default</td>
            <td class="cov">{sr.regions.length ? 'everything no region covers' : 'everything'}</td>
            <td><NumberField label="FWL" hideLabel bind:value={sr.fluid.fwl} unit="m" width="84px" /></td>
            <td><NumberField label="OWC" hideLabel bind:value={sr.fluid.owc} unit="m" width="84px" placeholder="= FWL" /></td>
            <td><NumberField label="GOC" hideLabel bind:value={sr.fluid.goc} unit="m" width="84px" placeholder="none" /></td>
            <td><NumberField label="Bo" hideLabel bind:value={sr.fluid.bo} width="60px" /></td>
            <td><NumberField label="Rs" hideLabel bind:value={sr.fluid.rs} width="60px" placeholder="–" /></td>
            <td></td>
          </tr>
          {#each sr.regions as r, i (i)}
            <tr>
              <td class="name"><input class="rname" bind:value={r.name} aria-label="Region name" /></td>
              <td class="cov">
                {#if sr.regionBy === 'zone'}
                  <MultiSelect label="Zones" hideLabel noun="zones" items={zoneNames.map((z) => ({ value: z }))} value={r.zones} onchange={(v) => (r.zones = v)} width="150px" />
                {:else if sr.regionBy === 'property'}
                  <MultiSelect label="Codes" hideLabel noun="codes" items={regionCodes.map((c) => ({ value: String(c.code), label: c.name }))} value={r.codes.map(String)} onchange={(v) => (r.codes = v.map(Number))} width="150px" />
                {/if}
                <MultiSelect label="Wells" hideLabel noun="wells" items={wellItems} value={r.wells} onchange={(v) => (r.wells = v)} width="150px" />
              </td>
              <td><NumberField label="FWL" hideLabel bind:value={r.fwl} unit="m" width="84px" placeholder={fmt.num(sr.fluid.fwl)} /></td>
              <td><NumberField label="OWC" hideLabel bind:value={r.owc} unit="m" width="84px" placeholder="= FWL" /></td>
              <td><NumberField label="GOC" hideLabel bind:value={r.goc} unit="m" width="84px" placeholder="none" /></td>
              <td><NumberField label="Bo" hideLabel bind:value={r.bo} width="60px" placeholder={fmt.num(sr.fluid.bo)} /></td>
              <td><NumberField label="Rs" hideLabel bind:value={r.rs} width="60px" placeholder={fmt.num(sr.fluid.rs)} /></td>
              <td><IconButton icon="x" label="Remove region {r.name}" onclick={() => sr.regions.splice(i, 1)} /></td>
            </tr>
          {/each}
        </tbody>
      </table></div>
      <div class="row foot">
        <Button size="sm" icon="plus" onclick={addRegion}>Add region</Button>
        <span class="hint">
          Empty fields inherit the default. OWC (optional, not deeper than the FWL) forces Sw = 1 below it and is the depth
          volumes count from; the GOC switches buoyancy to the gas-water contrast above it. Bo in rm³/Sm³, Rs in Sm³/Sm³.
        </span>
      </div>
      {#if sr.actionError}<ErrorNotice error={sr.actionError} compact />{/if}
    </Card>

    <Card title="Where these numbers come from" class="span-4">
      <div class="origin"><span class="badge">{ORIGIN[setup.origin]}</span>{#if setup.savedTo}<span class="path" title={setup.savedTo}>{setup.savedTo}</span>{/if}</div>
      {#if setup.notes.length}
        <!-- the first source line shows; the rest of the sourcing is one click away -->
        <p class="lead-note">{setup.notes[0].split(': ')[0]}</p>
        <details class="fold">
          <summary>Sources ({setup.notes.length})</summary>
          <ul class="notes">
            {#each setup.notes as n, i (i)}<li>{n}</li>{/each}
          </ul>
        </details>
      {:else}
        <p class="muted">No source is recorded for these contacts. Use the FWL scan below to check them against the logs.</p>
      {/if}
      {#each setup.warnings as w, i (i)}<p class="warn">{w}</p>{/each}
    </Card>

    <Card
      title="Contacts against the logs"
      subtitle={fitN ? `${fmt.int(points?.nTotal)} valid samples from ${fmt.plural(fitN.wells, 'well')} with calibrating data${points?.decimated ? `, ${fmt.int(points.sw.length)} drawn` : ''} · drag a contact line (or focus it and use ↑ ↓) to move it` : 'Log Sw, the function Sw and the contacts'}
      stale={q.fit.stale}
      class="span-12"
    >
      {#snippet actions()}
        <Toggle label="Function Sw" bind:checked={showPredicted} />
        <ZoneChips compact />
      {/snippet}
      {#if q.fit.error && !points}
        <ErrorNotice error={q.fit.error} onretry={q.fit.refetch} />
      {:else}
        <div class="pair">
          <div class="depth">
            <DepthSwPlot
              {points}
              {lines}
              domain={scanDomain}
              {showPredicted}
              stale={q.fit.loading}
              onchange={setContact}
              ondrag={(a) => (sr.dragging = a)}
            />
            <div class="legend">
              <span><i class="sq gray"></i>log Sw ({setup.defaults.curves.sw ?? 'Sw'})</span>
              {#if showPredicted}<span><i class="sq aqua"></i>function Sw, refitted at these contacts</span>{/if}
              <span><i class="ln ink"></i>FWL</span><span><i class="ln owc"></i>OWC</span><span><i class="ln goc"></i>GOC</span>
              <span class="muted">click a sample to highlight its well</span>
            </div>
          </div>
          <div class="scan">
            <div class="scanhead">
              <span class="h">FWL scan</span>
              <Segmented label="Scan" size="sm" bind:value={sr.scanBy} options={[{ value: 'well', label: 'Per well' }, { value: 'region', label: 'Per region' }]} />
              <Segmented label="Function during the scan" size="sm" value={sr.scanFixed ? 'fixed' : 'refit'} onchange={(v) => (sr.scanFixed = v === 'fixed')} options={[{ value: 'refit', label: 'Refit' }, { value: 'fixed', label: 'Hold fixed' }]} />
            </div>
            {#if scan.error}
              <ErrorNotice error={scan.error} compact onretry={scan.refetch} />
            {:else if scan.data}
              <FwlScanChart scan={scan.data} domain={scanDomain} current={sr.fluid.fwl} stale={scan.loading} />
            {:else}
              <div class="ph"><LoadingVeil show={true} /></div>
            {/if}
            <div class="range">
              <NumberField label="Trial FWL from" value={sr.scanRange?.[0]} unit="m" width="92px" onchange={(v) => v != null && sr.scanRange && (sr.scanRange = [v, sr.scanRange[1]])} />
              <NumberField label="to" value={sr.scanRange?.[1]} unit="m" width="92px" onchange={(v) => v != null && sr.scanRange && (sr.scanRange = [sr.scanRange[0], v])} />
              <Button size="sm" variant="ghost" onclick={() => sr.fluid.fwl != null && (sr.scanRange = [Math.round(sr.fluid.fwl - 40), Math.round(sr.fluid.fwl + 40)])}>Centre on FWL</Button>
            </div>
          </div>
        </div>
        <p class="explain">
          The scan moves the FWL through the range and scores the logs at each trial level: <b>Refit</b> refits the
          function (log-log) at every step, so the minimum is where the logs are most self-consistent; <b>Hold fixed</b>
          keeps the current function, giving a sharper minimum that is only as good as the function. A hollow marker sits
          at the end of the range: the logs do not bracket the contact there (or the unit is all water).
        </p>
      {/if}
      {#snippet table()}
        <DataTable
          rows={scanRows}
          rowKey="name"
          exportName="fwl-scan"
          selectedKey={sr.scanBy === 'well' ? null : null}
          onrowclick={(r) => (sr.scanBy === 'region' ? useBest(r.name, r.bestFwl) : null)}
          columns={[
            { key: 'name', label: sr.scanBy === 'well' ? 'Well' : 'Region' },
            { key: 'currentFwl', label: 'Current FWL', unit: 'm' },
            { key: 'bestFwl', label: 'Best FWL', unit: 'm' },
            { key: 'shift', label: 'Shift', unit: 'm' },
            { key: 'bestRmse', label: 'RMSE at best', format: (v) => su(v as number) },
            { key: 'n', label: 'n', format: (v) => fmt.int(v as number) },
            { key: 'edge', label: 'Note' },
          ]}
        />
      {/snippet}
    </Card>

    <FluidsCard />
  </div>
  {#if !q.fit.data && !q.fit.error}
    <EmptyState compact title="Reading the logs…" />
  {/if}
</div>

<style>
  .lead-note {
    font-size: var(--fs-sm);
    color: var(--ink-2);
    margin: 6px 0;
  }
  .fold summary {
    cursor: pointer;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .row {
    display: flex;
    gap: var(--space-3);
    align-items: flex-end;
    flex-wrap: wrap;
    margin-bottom: var(--space-3);
  }
  .row.foot {
    align-items: flex-start;
    margin: var(--space-3) 0 0;
    flex-wrap: nowrap;
  }
  .hint,
  .muted,
  .explain {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.45;
  }
  .explain {
    margin: var(--space-2) 0 0;
    max-width: 980px;
  }
  .tscroll {
    overflow-x: auto;
  }
  table.systems {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-sm);
  }
  .systems th {
    text-align: left;
    font-weight: 500;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    padding: 0 6px 4px 0;
    border-bottom: 1px solid var(--border);
  }
  .systems th.n {
    padding-left: 2px;
  }
  .systems td {
    padding: 5px 6px 5px 0;
    border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }
  .name {
    font-weight: 500;
    white-space: nowrap;
  }
  .cov {
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .cov :global(.ms) {
    margin-bottom: 2px;
  }
  .rname {
    width: 110px;
    font: inherit;
    font-weight: 500;
    color: var(--ink);
    background: transparent;
    border: 1px solid transparent;
    border-radius: var(--radius-xs);
    padding: 3px 4px;
  }
  .rname:hover,
  .rname:focus {
    border-color: var(--border-strong);
    background: var(--surface);
  }
  .origin {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    margin-bottom: var(--space-2);
    min-width: 0;
  }
  .badge {
    font-size: var(--fs-xs);
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    padding: 1px 8px;
    white-space: nowrap;
  }
  .path {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .notes {
    margin: 0;
    padding-left: 18px;
    font-size: var(--fs-sm);
    line-height: 1.5;
    color: var(--ink);
  }
  .notes li + li {
    margin-top: 6px;
  }
  .warn {
    color: var(--ink);
    font-size: var(--fs-sm);
    border-left: 3px solid var(--status-warning);
    padding-left: 8px;
  }
  .pair {
    display: grid;
    grid-template-columns: minmax(0, 3fr) minmax(220px, 2fr);
    gap: var(--space-4);
  }
  .scanhead {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
    min-height: 0;
    margin-bottom: 2px;
  }
  .scanhead .h {
    font-weight: 500;
    font-size: var(--fs-sm);
    margin-right: auto;
  }
  .scan {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .ph {
    position: relative;
    height: 420px;
  }
  .range {
    display: flex;
    gap: var(--space-2);
    align-items: flex-end;
    margin-top: 4px;
    flex-wrap: wrap;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    font-size: var(--fs-xs);
    color: var(--ink);
    padding-left: 64px;
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .sq {
    width: 7px;
    height: 7px;
    border-radius: 2px;
    display: inline-block;
  }
  .sq.gray {
    background: var(--ink-3);
  }
  .sq.aqua {
    background: var(--cat-3);
  }
  .ln {
    width: 16px;
    height: 2px;
    display: inline-block;
  }
  .ln.ink {
    background: var(--ink);
  }
  .ln.owc {
    background: var(--cat-1);
  }
  .ln.goc {
    background: var(--cat-8);
  }
  @media (max-width: 1180px) {
    .pair {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
