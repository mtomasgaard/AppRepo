<!--
  Per-zone statistics of the three populations with the two differences that matter:
  Blocked − Logs (what upscaling did) on the blocked row and Grid − Blocked (what the model
  did away from the wells) on the grid row. Differences are signed and sit on a subtle
  diverging background scaled by the zone's log standard deviation (discrete: by 10 pp).
-->
<script lang="ts">
  import { call, toApiError, type ApiCallError } from '$lib/api/client';
  import type { GridCompare, GridCompareContinuous, GridCompareDiscrete } from '$lib/api/types.grid';
  import type { CurveInfo } from '$lib/api/types';
  import { codeColor, zoneColor } from '$lib/charts/colors';
  import { fmt } from '$lib/charts/fmt';
  import { project } from '$lib/state/project.svelte';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import Info from '$lib/ui/Info.svelte';
  import { POPS, POP_SHORT, popColor, deltaFill, finite, signed, fmtDelta, type Pop } from './qc.svelte';

  interface Group {
    zone: string;
    total: boolean;
    cmp: GridCompare;
  }
  interface Props {
    groups: Group[];
    curve: CurveInfo | undefined;
  }
  let { groups, curve }: Props = $props();

  const unit = $derived(curve?.unit ?? '');
  const discrete = $derived(groups[0]?.cmp.kind === 'discrete');
  const prev: Record<Pop, Pop | null> = { logs: null, blocked: 'logs', grid: 'blocked' };

  // ------------------------------------------------ continuous rows
  interface CRow {
    zone: string;
    total: boolean;
    pop: Pop;
    n: number;
    mean: number | null;
    std: number | null;
    p10: number | null;
    p50: number | null;
    p90: number | null;
    dMean: number | null;
    dP50: number | null;
    scale: number | null;
  }
  const cRows = $derived.by<CRow[]>(() => {
    if (discrete) return [];
    const out: CRow[] = [];
    for (const g of groups) {
      const c = g.cmp as GridCompareContinuous;
      const scale = c.populations.logs.stats.std ?? c.populations.grid.stats.std;
      for (const p of POPS) {
        const s = c.populations[p].stats;
        const q = prev[p] ? c.populations[prev[p]!].stats : null;
        const d = (a: number | null, b: number | null | undefined) => (finite(a) && finite(b) && s.n > 0 && q && q.n > 0 ? a - b : null);
        out.push({
          zone: g.zone,
          total: g.total,
          pop: p,
          n: s.n,
          mean: s.mean,
          std: s.std,
          p10: s.p10,
          p50: s.p50,
          p90: s.p90,
          dMean: q ? d(s.mean, q.mean) : null,
          dP50: q ? d(s.p50, q.p50) : null,
          scale,
        });
      }
    }
    return out;
  });

  // ------------------------------------------------ discrete rows
  interface DRow {
    zone: string;
    total: boolean;
    code: number;
    name: string;
    first: boolean;
    /** rows of this zone group (codes present in it) */
    span: number;
    n: Record<Pop, number>;
    f: Record<Pop, number | null>;
    dUp: number | null;
    dMod: number | null;
  }
  const dRows = $derived.by<DRow[]>(() => {
    if (!discrete) return [];
    const out: DRow[] = [];
    for (const g of groups) {
      const c = g.cmp as GridCompareDiscrete;
      c.codes.forEach((code, i) => {
        const f = {
          logs: c.populations.logs.fraction[i] ?? null,
          blocked: c.populations.blocked.fraction[i] ?? null,
          grid: c.populations.grid.fraction[i] ?? null,
        };
        const sub = (a: number | null, b: number | null) => (finite(a) && finite(b) ? a - b : null);
        out.push({
          zone: g.zone,
          total: g.total,
          code: code.code,
          name: code.name,
          first: i === 0,
          span: c.codes.length,
          n: { logs: c.populations.logs.n, blocked: c.populations.blocked.n, grid: c.populations.grid.n },
          f,
          dUp: sub(f.blocked, f.logs),
          dMod: sub(f.grid, f.blocked),
        });
      });
    }
    return out;
  });

  // ------------------------------------------------ export
  let exporting = $state(false);
  let msg = $state<string | null>(null);
  let err = $state.raw<ApiCallError | null>(null);
  async function exportCsv() {
    exporting = true;
    msg = null;
    err = null;
    try {
      let columns: string[];
      let rows: (string | number | null)[][];
      const u = unit ? ` (${unit})` : '';
      if (!discrete) {
        columns = ['Zone', 'Population', 'n', `Mean${u}`, `Std${u}`, `P10${u}`, `P50${u}`, `P90${u}`, 'Difference', `Delta mean${u}`, `Delta P50${u}`];
        rows = cRows.map((r) => [r.zone, POP_SHORT[r.pop], r.n, r.mean, r.std, r.p10, r.p50, r.p90,
          r.pop === 'logs' ? '' : r.pop === 'blocked' ? 'Blocked - Logs' : 'Grid - Blocked', r.dMean, r.dP50]);
      } else {
        columns = ['Zone', 'Code', 'Name', 'Logs fraction', 'Blocked fraction', 'Grid fraction', 'Blocked - Logs', 'Grid - Blocked', 'Logs n', 'Blocked n', 'Grid n'];
        rows = dRows.map((r) => [r.zone, r.code, r.name, r.f.logs, r.f.blocked, r.f.grid, r.dUp, r.dMod, r.n.logs, r.n.blocked, r.n.grid]);
      }
      const g = groups[0]?.cmp;
      const res = await call<{ path: string | null }>('export_csv', {
        defaultName: `grid-qc-${g?.property ?? 'property'}-vs-${g?.curve ?? 'curve'}.csv`,
        columns,
        rows,
      });
      msg = res.path ? `Saved ${res.path}` : 'Export cancelled';
    } catch (e) {
      err = toApiError(e);
    } finally {
      exporting = false;
    }
  }
  const pp = (v: number | null) => signed(finite(v) ? v * 100 : null, (x) => x.toFixed(1)) + (finite(v) ? ' pp' : '');
</script>

<div class="toolbar">
  <span class="legend">
    <span class="sw" style:background={deltaFill(-1, 1)}></span>lower
    <span class="sw" style:background={deltaFill(1, 1)}></span>higher than the step before
    <Info text={discrete ? 'Δ on Blocked rows = Blocked − Logs (upscaling), on Grid rows = Grid − Blocked (modelling). The shade saturates at 10 percentage points.' : 'Δ on Blocked rows = Blocked − Logs (upscaling), on Grid rows = Grid − Blocked (modelling). The shade saturates at one log standard deviation of the zone.'} />
  </span>
  <span class="right">
    {#if msg}<span class="msg">{msg}</span>{/if}
    {#if project.has('export_csv')}
      <Button size="sm" variant="ghost" icon="download" disabled={exporting || !groups.length} onclick={exportCsv}>Export CSV</Button>
    {/if}
  </span>
</div>
{#if err}<ErrorNotice error={err} compact />{/if}

<div class="scroll">
  {#if !discrete}
    <table>
      <thead>
        <tr>
          <th class="l">Zone</th>
          <th class="l">Population</th>
          <th>n</th>
          {#each ['Mean', 'Std', 'P10', 'P50', 'P90'] as h (h)}<th>{h}{#if unit}<span class="u">{unit}</span>{/if}</th>{/each}
          <th class="sep" title="Blocked row: Blocked − Logs (upscaling). Grid row: Grid − Blocked (modelling).">Δ mean</th>
          <th title="Blocked row: Blocked − Logs (upscaling). Grid row: Grid − Blocked (modelling).">Δ P50</th>
        </tr>
      </thead>
      <tbody>
        {#each cRows as r, i (r.zone + r.pop)}
          <tr class:grp={r.pop === 'logs' && i > 0} class:total={r.total}>
            {#if r.pop === 'logs'}
              <td class="l zone" rowspan="3">
                {#if !r.total}<span class="chip" style:background={zoneColor(r.zone)}></span>{/if}{r.zone}
              </td>
            {/if}
            <td class="l"><span class="key" style:background={popColor(r.pop)}></span>{POP_SHORT[r.pop]}</td>
            <td class="num">{fmt.int(r.n)}</td>
            <td class="num">{fmtDelta(r.mean ?? NaN)}</td>
            <td class="num">{fmtDelta(r.std ?? NaN)}</td>
            <td class="num">{fmtDelta(r.p10 ?? NaN)}</td>
            <td class="num">{fmtDelta(r.p50 ?? NaN)}</td>
            <td class="num">{fmtDelta(r.p90 ?? NaN)}</td>
            <td class="num sep d" style:background={deltaFill(r.dMean, r.scale)}>{r.pop === 'logs' ? '' : signed(r.dMean, fmtDelta)}</td>
            <td class="num d" style:background={deltaFill(r.dP50, r.scale)}>{r.pop === 'logs' ? '' : signed(r.dP50, fmtDelta)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {:else}
    <table>
      <thead>
        <tr>
          <th class="l">Zone</th>
          <th class="l">Code</th>
          {#each POPS as p (p)}<th><span class="key" style:background={popColor(p)}></span>{POP_SHORT[p]}</th>{/each}
          <th class="sep">Blocked − Logs</th>
          <th>Grid − Blocked</th>
        </tr>
      </thead>
      <tbody>
        {#each dRows as r (r.zone + r.code)}
          <tr class:grp={r.first} class:total={r.total}>
            {#if r.first}
              <td class="l zone" rowspan={r.span}>
                {#if !r.total}<span class="chip" style:background={zoneColor(r.zone)}></span>{/if}{r.zone}
                <div class="ns muted">n {fmt.compact(r.n.logs)} · {fmt.int(r.n.blocked)} · {fmt.compact(r.n.grid)}</div>
              </td>
            {/if}
            <td class="l"><span class="chip" style:background={codeColor(groups[0].cmp.curve, r.code)}></span>{r.name}</td>
            {#each POPS as p (p)}<td class="num">{fmt.pct(r.f[p])}</td>{/each}
            <td class="num sep d" style:background={deltaFill(r.dUp, 0.1)}>{pp(r.dUp)}</td>
            <td class="num d" style:background={deltaFill(r.dMod, 0.1)}>{pp(r.dMod)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
</div>

<style>
  .toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 8px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .legend {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }
  .sw {
    width: 14px;
    height: 10px;
    border-radius: 2px;
    display: inline-block;
  }
  .right {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .msg {
    color: var(--ink-2);
    max-width: 380px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .scroll {
    overflow-x: auto;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--fs-sm);
  }
  th {
    text-align: right;
    font-weight: 500;
    color: var(--ink-2);
    padding: 6px 10px;
    border-bottom: 1px solid var(--border-strong);
    white-space: nowrap;
    background: var(--surface-2);
  }
  td {
    padding: 4px 10px;
    text-align: right;
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  .l {
    text-align: left;
  }
  .num {
    font-variant-numeric: tabular-nums;
  }
  .u {
    margin-left: 3px;
    font-weight: 400;
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  .sep {
    border-left: 1px solid var(--border-strong);
  }
  tr.grp td {
    border-top: 1px solid var(--border-strong);
  }
  tr.total td {
    font-weight: 600;
  }
  td.zone {
    vertical-align: top;
    font-weight: 600;
    color: var(--ink);
    padding-top: 6px;
  }
  td.d {
    font-weight: 500;
  }
  .ns {
    font-weight: 400;
    font-size: var(--fs-xs);
    margin-top: 2px;
  }
  .chip {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 2px;
    margin-right: 6px;
    vertical-align: -0.5px;
  }
  .key {
    display: inline-block;
    width: 12px;
    height: 2px;
    border-radius: 1px;
    margin-right: 6px;
    vertical-align: middle;
  }
  .muted {
    color: var(--ink-2);
  }
</style>
