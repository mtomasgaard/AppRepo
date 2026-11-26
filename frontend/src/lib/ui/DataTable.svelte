<!--
  Sortable table with sticky header, numeric formatting, row hover/click and CSV export.

  <DataTable
    rows={wells}
    columns={[
      { key: 'name', label: 'Well' },
      { key: 'mdMax', label: 'TD', unit: 'm', format: fmt.num },
      { key: 'zone', label: 'Zone', swatch: (r) => zoneColor(r.zone) },
    ]}
    rowKey="name"
    maxHeight="360px"
    onrowclick={(r) => (ui.highlightedWell = r.name)}
    exportName="wells"
  />

  Columns: numbers right-align with tabular figures automatically; `format(value, row)`
  turns a cell into text (default: fmt.num for numbers). `sortValue` overrides the sort key.
  Rendering is capped at `maxRows` (default 1,000); the export always has every row.
  `exportName` adds an "Export CSV" button (uses the `export_csv` endpoint).
-->
<script lang="ts" module>
  export interface Column<R> {
    key: string;
    label: string;
    unit?: string;
    align?: 'left' | 'right' | 'center';
    format?: (value: unknown, row: R) => string;
    sortValue?: (row: R) => number | string | null | undefined;
    sortable?: boolean;
    /** colour chip before the cell text (zone colour, curve colour...) */
    swatch?: (row: R) => string | null | undefined;
    width?: string;
    /** let the cell text wrap (notes) instead of widening the table */
    wrap?: boolean;
    /** short explanation shown as header tooltip */
    title?: string;
  }
</script>

<script lang="ts" generics="R extends Record<string, any>">
  import { untrack } from 'svelte';
  import { fmt } from '$lib/charts/fmt';
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import { project } from '$lib/state/project.svelte';
  import Button from './Button.svelte';
  import ErrorNotice from './ErrorNotice.svelte';

  interface Props {
    rows: R[];
    columns: Column<R>[];
    rowKey?: string | ((row: R) => string);
    maxHeight?: string;
    maxRows?: number;
    onrowclick?: (row: R) => void;
    /** key of a row to mark as selected/highlighted */
    selectedKey?: string | null;
    exportName?: string;
    initialSort?: { key: string; dir: 'asc' | 'desc' };
    dense?: boolean;
    caption?: string;
  }
  let {
    rows,
    columns,
    rowKey,
    maxHeight,
    maxRows = 1000,
    onrowclick,
    selectedKey = null,
    exportName,
    initialSort,
    dense = false,
    caption,
  }: Props = $props();

  let sortKey = $state<string | null>(untrack(() => initialSort?.key ?? null));
  let sortDir = $state<'asc' | 'desc'>(untrack(() => initialSort?.dir ?? 'asc'));
  let exporting = $state(false);
  let exportMsg = $state<string | null>(null);
  let exportErr = $state<ApiCallError | null>(null);

  const keyOf = (r: R, i: number): string =>
    typeof rowKey === 'function' ? rowKey(r) : rowKey ? String(r[rowKey]) : String(i);

  const numericCols = $derived(
    new Set(columns.filter((c) => rows.some((r) => typeof r[c.key] === 'number')).map((c) => c.key)),
  );

  const sorted = $derived.by(() => {
    if (!sortKey) return rows;
    const col = columns.find((c) => c.key === sortKey);
    if (!col) return rows;
    const val = (r: R) => (col.sortValue ? col.sortValue(r) : r[col.key]);
    const dir = sortDir === 'asc' ? 1 : -1;
    return [...rows].sort((a, b) => {
      const va = val(a);
      const vb = val(b);
      const na = va == null || (typeof va === 'number' && Number.isNaN(va));
      const nb = vb == null || (typeof vb === 'number' && Number.isNaN(vb));
      if (na || nb) return na === nb ? 0 : na ? 1 : -1; // missing always last
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir;
      return String(va).localeCompare(String(vb), undefined, { numeric: true }) * dir;
    });
  });
  const visible = $derived(sorted.length > maxRows ? sorted.slice(0, maxRows) : sorted);

  function text(c: Column<R>, r: R): string {
    const v = r[c.key];
    if (c.format) return c.format(v, r);
    if (typeof v === 'number') return fmt.num(v);
    if (v == null) return '–';
    if (Array.isArray(v)) return v.join(', ');
    return String(v);
  }
  function align(c: Column<R>) {
    return c.align ?? (numericCols.has(c.key) ? 'right' : 'left');
  }
  function sortBy(c: Column<R>) {
    if (c.sortable === false) return;
    if (sortKey === c.key) sortDir = sortDir === 'asc' ? 'desc' : 'asc';
    else {
      sortKey = c.key;
      sortDir = numericCols.has(c.key) ? 'desc' : 'asc';
    }
  }

  async function exportCsv() {
    exporting = true;
    exportMsg = null;
    exportErr = null;
    try {
      const header = columns.map((c) => (c.unit ? `${c.label} (${c.unit})` : c.label));
      const body = sorted.map((r) =>
        columns.map((c) => {
          const v = r[c.key];
          if (typeof v === 'number') return Number.isFinite(v) ? v : null;
          if (Array.isArray(v)) return v.join('; ');
          return v == null ? null : c.format ? c.format(v, r) : String(v);
        }),
      );
      // desktop: save dialog; stdio/tests: written to ~/Downloads under a unique name
      const res = await call<{ path: string | null }>('export_csv', {
        defaultName: `${exportName}.csv`,
        columns: header,
        rows: body,
      });
      const path = res?.path;
      exportMsg = path ? `Saved ${path}` : 'Export cancelled';
    } catch (e) {
      exportErr = toApiError(e);
    } finally {
      exporting = false;
    }
  }
</script>

<div class="dt">
  {#if exportName && project.has('export_csv')}
    <div class="toolbar">
      {#if exportMsg}<span class="msg">{exportMsg}</span>{/if}
      <Button size="sm" variant="ghost" icon="download" disabled={exporting || !rows.length} onclick={exportCsv}>
        Export CSV
      </Button>
    </div>
  {/if}
  {#if exportErr}<ErrorNotice error={exportErr} compact />{/if}
  <div class="scroll" style:max-height={maxHeight}>
    <table class:dense>
      {#if caption}<caption class="sr-only">{caption}</caption>{/if}
      <thead>
        <tr>
          {#each columns as c (c.key)}
            <th
              style:text-align={align(c)}
              style:width={c.width}
              aria-sort={sortKey === c.key ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}
              title={c.title}
            >
              {#if c.sortable !== false}
                <button type="button" onclick={() => sortBy(c)} class:active={sortKey === c.key}>
                  <span>{c.label}</span>{#if c.unit}<span class="unit">{c.unit}</span>{/if}
                  <span class="arrow" aria-hidden="true">{sortKey === c.key ? (sortDir === 'asc' ? '↑' : '↓') : ''}</span>
                </button>
              {:else}
                <span class="plain">{c.label}{#if c.unit}<span class="unit">{c.unit}</span>{/if}</span>
              {/if}
            </th>
          {/each}
        </tr>
      </thead>
      <tbody>
        {#each visible as r, i (keyOf(r, i))}
          <tr
            class:clickable={!!onrowclick}
            class:selected={selectedKey != null && keyOf(r, i) === selectedKey}
            onclick={onrowclick ? () => onrowclick(r) : undefined}
            onkeydown={onrowclick ? (e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onrowclick(r)) : undefined}
            tabindex={onrowclick ? 0 : undefined}
          >
            {#each columns as c (c.key)}
              <td style:text-align={align(c)} class:num={numericCols.has(c.key)} class:wrap={c.wrap} style:min-width={c.wrap ? c.width : undefined}>
                {#if c.swatch}
                  {@const sw = c.swatch(r)}
                  {#if sw}<span class="sw" style:background={sw}></span>{/if}
                {/if}{text(c, r)}
              </td>
            {/each}
          </tr>
        {:else}
          <tr><td class="none" colspan={columns.length}>No rows</td></tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if sorted.length > maxRows}
    <div class="more">Showing {fmt.int(maxRows)} of {fmt.int(sorted.length)} rows{exportName ? ' - export for all' : ''}.</div>
  {/if}
</div>

<style>
  .dt {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .toolbar {
    display: flex;
    justify-content: flex-end;
    align-items: center;
    gap: 8px;
    margin: -4px 0 4px;
  }
  .msg {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .scroll {
    overflow: auto;
    min-height: 0;
    border-top: 1px solid var(--border);
  }
  table {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: var(--fs);
  }
  thead th {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--surface);
    border-bottom: 1px solid var(--border-strong);
    font-weight: 500;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    padding: 0;
    white-space: nowrap;
  }
  th button,
  th .plain {
    display: inline-flex;
    align-items: baseline;
    gap: 4px;
    width: 100%;
    justify-content: inherit;
    border: 0;
    background: none;
    padding: 7px 10px;
    color: inherit;
    font-size: inherit;
    font-weight: inherit;
    cursor: pointer;
    text-align: inherit;
  }
  th[style*='right'] button,
  th[style*='right'] .plain {
    justify-content: flex-end;
  }
  th button:hover,
  th button.active {
    color: var(--ink);
  }
  .unit {
    color: var(--ink-3);
    font-size: var(--fs-xs);
  }
  .arrow {
    width: 8px;
    display: inline-block;
  }
  td {
    padding: 6px 10px;
    border-bottom: 1px solid var(--grid);
    white-space: nowrap;
    max-width: 320px;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  td.wrap {
    white-space: normal;
    max-width: none;
    line-height: 1.35;
  }
  .dense td {
    padding: 3px 10px;
  }
  td.num {
    font-variant-numeric: tabular-nums;
  }
  tbody tr:hover td {
    background: var(--surface-hover);
  }
  tr.clickable {
    cursor: pointer;
  }
  tr.selected td {
    background: var(--accent-wash);
  }
  tr:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
    box-shadow: none;
  }
  .sw {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 8px;
    vertical-align: -1px;
  }
  .none,
  .more {
    color: var(--ink-2);
    text-align: center;
    padding: 12px;
    font-size: var(--fs-sm);
  }
</style>
