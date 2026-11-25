<!--
  Step 6 - the simulator property set (role -> grid property), the readiness checklist with the
  numbers behind each item and a pointer to the step that fixes it, then the export of Eclipse
  GRDECL includes / ROFF with an index file.
-->
<script lang="ts">
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { createQuery } from '$lib/api/query.svelte';
  import type { SimRole, SimreadyCheck, SimreadyCheckItem, SimreadyExport, SwatinitMode } from '$lib/api/types.simready';
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Card from '$lib/ui/Card.svelte';
  import DataTable from '$lib/ui/DataTable.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import LoadingVeil from '$lib/ui/LoadingVeil.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Select from '$lib/ui/Select.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import { sr, STEPS, type StepId } from './store.svelte';
  import { refetchOnRev } from './queries.svelte';
  import { lastCheck } from './summary.svelte';

  const grid = $derived(project.summary!.grid!);
  const roles = $derived(sr.defaults?.roles ?? []);
  function optionsFor(kind: 'continuous' | 'discrete') {
    return [{ value: '', label: 'unassigned' }, ...grid.properties.filter((p) => p.kind === kind).map((p) => ({ value: p.name, label: p.name }))];
  }
  function roleValue(r: SimRole): string {
    const v = sr.roles[r];
    return v == null ? '' : String(v);
  }
  function setRole(r: SimRole, v: string) {
    sr.roles[r] = v === '' ? null : Number.isFinite(Number(v)) ? Number(v) : v;
  }

  // ---------------------------------------------------------------- checklist
  /** how the export writes SWATINIT; the checklist looks at the same array */
  let swatinitMode = $state<SwatinitMode>('conserve');
  const MODE_TEXT: Record<SwatinitMode, string> = {
    conserve: 'Default. The simulator honours SWATINIT at cell centres and ignores it where the centre is at or below the FWL; the hydrocarbon of those cells is moved into the cell above, so the simulator starts with the volumes of step 5.',
    cellAverage: 'The Sw property unchanged. A cell-average Sw then loses the hydrocarbon of FWL-cut cells whose centre is below the FWL in the simulator.',
    centre: 'Sw re-evaluated at the cell centres (needs an Sw applied in step 3). The simulator reproduces it exactly, i.e. the cell-centre volumes, not those of step 5.',
  };
  const check = createQuery<SimreadyCheck>(() =>
    sr.defaults ? { method: 'simready_check', params: { properties: { ...sr.roles }, contacts: sr.contacts, swatinitMode } } : null,
    { debounceMs: 300 },
  );
  refetchOnRev(check);
  $effect(() => {
    if (check.data) lastCheck.value = check.data;
  });
  const ORDER = { fail: 0, warn: 1, info: 2, pass: 3 } as const;
  const items = $derived([...(check.data?.items ?? [])].sort((a, b) => ORDER[a.status] - ORDER[b.status]));
  function fixStep(it: SimreadyCheckItem): StepId {
    const id = it.id.toLowerCase();
    if (id === 'eqlnum-contacts') return 1;
    if (/sw|swl|swatinit|hc-below|water-above|contact-cells/.test(id)) return 3;
    return 4;
  }
  function valueText(v: Record<string, unknown> | null): string {
    if (!v) return '';
    return Object.entries(v)
      .filter(([, x]) => !(Array.isArray(x) && x.some((e) => typeof e === 'object')))
      .map(([k, x]) =>
        x != null && typeof x === 'object' && !Array.isArray(x)
          ? `${k}: ${valueText(x as Record<string, unknown>)}`
          : `${k} ${typeof x === 'number' ? fmt.num(x) : Array.isArray(x) ? x.join(', ') : String(x)}`,
      )
      .join(' · ');
  }
  let showPass = $state(false);

  // ---------------------------------------------------------------- export
  const dialogs = $derived(project.info?.capabilities.dialogs ?? false);
  let folder = $state('simulation_export');
  let grdecl = $state(true);
  let roff = $state(true);
  let geometry = $state(true);
  let force = $state(false);
  let datumDepth = $state<number | null>(null);
  let datumPressure = $state<number | null>(null);
  let include = $state<Record<string, boolean>>({});
  const assigned = $derived(roles.filter((r) => sr.roles[r.role] != null && sr.roles[r.role] !== ''));
  let exporting = $state(false);
  let exportError = $state<ApiCallError | null>(null);
  let result = $state.raw<SimreadyExport | null>(null);
  let started = $state(0);
  let now = $state(0);
  async function browse() {
    const p = await project.pickPath('folder');
    if (p[0]) folder = p[0];
  }
  async function doExport() {
    exporting = true;
    exportError = null;
    started = Date.now();
    const tick = setInterval(() => (now = Date.now()), 500);
    try {
      const properties: Record<string, unknown> = {};
      for (const r of assigned) if (include[r.role] !== false) properties[r.role] = sr.roles[r.role];
      const formats = [...(grdecl ? ['grdecl'] : []), ...(roff ? ['roff'] : [])];
      const equilDatum: Record<string, number> = {};
      if (datumDepth != null) equilDatum.depth = datumDepth;
      if (datumPressure != null) equilDatum.pressure = datumPressure;
      result = await call<SimreadyExport>('simready_export', { folder, properties, formats, geometry, force, contacts: sr.contacts, swatinitMode, equilDatum });
    } catch (e) {
      exportError = toApiError(e, 'simready_export');
    } finally {
      clearInterval(tick);
      exporting = false;
    }
  }
  const failing = $derived(check.data?.counts.fail ?? 0);
  /** the index file and the small text files (EQUIL.inc, JFUNC.inc, JTABLES.txt) exactly as written */
  const texts = $derived<[string, string | null][]>(result ? [['INCLUDES.txt', result.indexText], ...Object.entries(result.texts ?? {})] : []);
</script>

<div class="view-page">
  <div class="view-grid">
    <Card title="Simulator property set" subtitle="Which grid property each keyword is written from" class="span-4">
      <table class="roles">
        <tbody>
          {#each roles as r (r.role)}
            <tr>
              <td class="kw" title={r.description}>{r.role}<span class="sec">{r.section}</span></td>
              <td>
                {#if r.role === 'NTG' && typeof sr.roles.NTG === 'number'}
                  <span class="const">constant {sr.roles.NTG}</span>
                  <Button size="sm" variant="ghost" onclick={() => (sr.roles.NTG = null)}>clear</Button>
                {:else}
                  <Select label={r.role} hideLabel value={roleValue(r.role)} options={optionsFor(r.kind)} onchange={(v) => setRole(r.role, v)} width="170px" />
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="small">Unassigned PERMY = copy of PERMX; unassigned NTG = 1. Make missing properties in step 4.</p>
    </Card>

    <Card
      title="Readiness checklist"
      subtitle={check.data ? `${fmt.int(check.data.nActive)} active cells checked · ${check.data.counts.fail} fail · ${check.data.counts.warn} warn · ${check.data.counts.info} info · ${check.data.counts.pass} pass` : 'Running the checks…'}
      stale={check.stale}
      class="span-8"
    >
      {#snippet actions()}<Toggle label="Show passed" bind:checked={showPass} />{/snippet}
      {#if check.error}
        <ErrorNotice error={check.error} onretry={check.refetch} />
      {:else if !check.data}
        <div class="ph"><LoadingVeil show={true} /></div>
      {:else}
        <ul class="items">
          {#each items.filter((i) => showPass || i.status !== 'pass') as it (it.id)}
            <li class={it.status}>
              <span class="ic"><Icon name={it.status === 'pass' ? 'check' : it.status === 'info' ? 'info' : it.status === 'warn' ? 'warning' : 'error'} size={14} /></span>
              <div class="body">
                <div class="head">
                  <span class="lbl">{it.label}</span>
                  {#if it.n != null}<span class="num">{fmt.int(it.n)} cells{it.fraction != null ? ` (${fmt.pct(it.fraction)})` : ''}</span>{/if}
                  {#if it.status === 'fail' || it.status === 'warn'}
                    {@const s = fixStep(it)}
                    <button class="fix" onclick={() => (sr.step = s)}>Fix in step {s}: {STEPS[s - 1].label}</button>
                  {/if}
                </div>
                {#if it.detail}<div class="detail">{it.detail}</div>{/if}
                {#if it.value}<div class="vals">{valueText(it.value)}</div>{/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </Card>
  </div>

  <Card title="Export" subtitle="Eclipse GRDECL includes and / or ROFF, with an index file (INCLUDES.txt). Each file is read back and verified.">
    <div class="row">
      <label class="txt grow"><span>Folder (a relative path is taken inside the project folder)</span><input bind:value={folder} /></label>
      {#if dialogs}<Button icon="folder" onclick={browse}>Choose…</Button>{/if}
    </div>
    <div class="row">
      <Toggle label="Eclipse GRDECL" bind:checked={grdecl} />
      <Toggle label="ROFF" bind:checked={roff} />
      <Toggle label="Grid geometry (SPECGRID, COORD, ZCORN, ACTNUM)" bind:checked={geometry} />
      {#if failing > 0}<Toggle label="Export despite {failing} failing checks" bind:checked={force} />{/if}
    </div>
    <div class="row">
      <Select
        label="SWATINIT written as"
        value={swatinitMode}
        options={(sr.defaults?.swatinitModes ?? ['conserve', 'cellAverage', 'centre']).map((m) => ({ value: m, label: m === 'conserve' ? 'conserve (simulator = step 5 volumes)' : m === 'cellAverage' ? 'cell average, unchanged' : 'cell-centre Sw' }))}
        onchange={(x) => (swatinitMode = x as SwatinitMode)}
        width="280px"
      />
      <NumberField label="EQUIL datum depth" bind:value={datumDepth} unit="m" width="100px" />
      <NumberField label="Datum pressure" bind:value={datumPressure} unit="bar" width="100px" />
    </div>
    <p class="small">{MODE_TEXT[swatinitMode]} {datumDepth == null || datumPressure == null ? 'Without a datum depth and pressure EQUIL is written as a template with <DATUM_DEPTH> / <DATUM_PRESSURE> placeholders.' : ''}</p>
    {#if geometry && grdecl}<p class="small">The GRDECL geometry of this grid is large (about {fmt.int((grid.nCells * 150) / 1e6)} MB) and takes several seconds.</p>{/if}
    <div class="kws">
      <span class="small">Keywords:</span>
      {#each assigned as r (r.role)}
        <label class="kw-check"><input type="checkbox" checked={include[r.role] !== false} onchange={(e) => (include[r.role] = (e.currentTarget as HTMLInputElement).checked)} />{r.role} <span class="small">{sr.roles[r.role]}</span></label>
      {/each}
    </div>
    <div class="row">
      <Button variant="primary" icon="download" disabled={exporting || !folder.trim() || (!grdecl && !roff) || (failing > 0 && !force)} onclick={doExport}>
        {exporting ? `Exporting… ${Math.max(0, Math.round((now - started) / 1000))} s` : 'Export'}
      </Button>
      {#if failing > 0 && !force}<span class="small">The checklist has failing items: fix them, or export anyway.</span>{/if}
    </div>
    {#if exportError}<ErrorNotice error={exportError} />{/if}
    {#if result}
      <div class="done">
        <p class="ok">
          <Icon name={result.verified ? 'check' : 'warning'} size={14} />
          Wrote {fmt.plural(result.files.length, 'file')} to <b>{result.folder}</b> — {result.verified ? 'every file read back and verified' : 'some files did not verify'}. Index: {result.index}
        </p>
        <DataTable
          rows={result.files}
          rowKey="file"
          exportName="export-files"
          columns={[
            { key: 'file', label: 'File' },
            { key: 'keywords', label: 'Keywords', format: (v) => (v as string[]).join(' ') },
            { key: 'section', label: 'Section' },
            { key: 'source', label: 'From' },
            { key: 'min', label: 'Min', format: (v) => fmt.num(v as number) },
            { key: 'max', label: 'Max', format: (v) => fmt.num(v as number) },
            { key: 'activeMean', label: 'Active mean', format: (v) => fmt.num(v as number) },
            { key: 'verified', label: 'Verified', format: (v) => (v == null ? '–' : v ? 'yes' : 'NO') },
            { key: 'note', label: 'Note' },
          ]}
        />
        {#if result.swatinit?.simulator}
          {@const t = result.swatinit.simulator.total}
          <p class="small">SWATINIT ({result.swatinit.mode}): simulator-equivalent HCPV {fmt.num(t.hcpvSimulator)} rm3 against {fmt.num(t.hcpvTool)} rm3 in LogAtlas{t.relative != null ? ` (${(t.relative * 100).toFixed(3)} %)` : ''}. {result.swatinit.note}</p>
        {/if}
        {#each texts as [name, text] (name)}
          <h4>{name}</h4>
          <pre>{text ?? ''}</pre>
        {/each}
      </div>
    {/if}
  </Card>
</div>

<style>
  .roles {
    width: 100%;
    border-collapse: collapse;
  }
  .roles td {
    padding: 3px 0;
    border-bottom: 1px solid var(--border);
  }
  .kw {
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
    font-weight: 600;
  }
  .sec {
    font-family: var(--font-sans);
    font-weight: 400;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin-left: 6px;
  }
  .const {
    font-size: var(--fs-sm);
  }
  .small {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    margin: 6px 0 0;
  }
  .ph {
    position: relative;
    height: 240px;
  }
  .items {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .items li {
    display: flex;
    gap: 10px;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }
  .ic {
    flex: none;
    margin-top: 2px;
  }
  .pass .ic {
    color: var(--success-ink);
  }
  .info .ic {
    color: var(--ink-2);
  }
  .warn .ic {
    color: var(--status-warning);
  }
  .fail .ic {
    color: var(--status-critical);
  }
  .body {
    min-width: 0;
    flex: 1;
  }
  .head {
    display: flex;
    gap: var(--space-3);
    align-items: baseline;
    flex-wrap: wrap;
  }
  .lbl {
    font-weight: 500;
    font-size: var(--fs-sm);
  }
  .num {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .fix {
    margin-left: auto;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    font-size: var(--fs-xs);
    cursor: pointer;
    padding: 0;
  }
  .fix:hover {
    text-decoration: underline;
  }
  .detail,
  .vals {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
    margin-top: 2px;
  }
  .vals {
    font-variant-numeric: tabular-nums;
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: flex-end;
    margin-bottom: var(--space-3);
  }
  .txt {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .txt.grow {
    flex: 1;
    max-width: 640px;
  }
  .txt input {
    height: var(--control-h);
    font: inherit;
    font-size: var(--fs-sm);
    color: var(--ink);
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    padding: 0 8px;
  }
  .kws {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 16px;
    align-items: center;
    margin-bottom: var(--space-3);
  }
  .kw-check {
    display: inline-flex;
    gap: 5px;
    align-items: center;
    font-size: var(--fs-sm);
    font-family: var(--font-mono);
  }
  .kw-check .small {
    font-family: var(--font-sans);
    margin: 0;
  }
  .done {
    margin-top: var(--space-3);
  }
  .ok {
    display: flex;
    gap: 6px;
    align-items: center;
    font-size: var(--fs-sm);
    flex-wrap: wrap;
  }
  h4 {
    font-size: var(--fs-sm);
    margin: var(--space-3) 0 var(--space-2);
  }
  pre {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: var(--space-3);
    max-height: 360px;
    overflow: auto;
    margin: 0;
  }
</style>
