<!--
  Data and sources: every dataset the dashboards can use (imported files, visuals opened from
  LogAtlas / SimAtlas, samples), its columns, and the first rows. Import reads a table file; an
  imported dataset can be removed, after a question when tiles use it.
  The column list comes from metadata; values load only for the rows shown below it.
-->
<script lang="ts">
  import { app } from '$lib/state/app.svelte';
  import { call } from '$lib/api/client';
  import { data } from '$lib/data/store.svelte';
  import type { ColumnMeta, DatasetMeta } from '$lib/data/types';
  import { dash } from '$lib/dash/model.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { fdate, fnum, isYear } from '$lib/plots/kit';
  import TableWidget from '$lib/widgets/TableWidget.svelte';
  import Button from '$lib/ui/Button.svelte';
  import EmptyState from '$lib/ui/EmptyState.svelte';

  /** larger tables show their rows on request: a preview reads whole columns */
  const AUTO_ROWS = 500_000;

  let sel = $state<string | null>(null);
  let q = $state('');
  let path = $state('');
  let askPath = $state(false);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let confirm = $state(false);
  let shown = $state<Record<string, boolean>>({});

  const groupOf = (m: DatasetMeta) =>
    m.source === 'import' ? 'Imported' : m.source === 'sample' ? 'Samples' : (app.info?.apps?.find((a) => m.source.startsWith(a.id))?.name ?? 'From apps');
  const groups = $derived.by(() => {
    const by = new Map<string, DatasetMeta[]>();
    const want = q.trim().toLowerCase();
    for (const m of data.metas) {
      if (want && !`${m.name} ${m.id} ${m.columns.map((c) => `${c.name} ${c.title ?? ''}`).join(' ')}`.toLowerCase().includes(want)) continue;
      const g = groupOf(m);
      by.set(g, [...(by.get(g) ?? []), m]);
    }
    const rank = (g: string) => (g === 'Imported' ? 0 : g === 'Samples' ? 2 : 1);
    return [...by].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
  });
  const cur = $derived(data.meta(sel) ?? groups[0]?.[1][0] ?? data.metas[0]);
  const users = $derived(cur ? dash.doc.pages.reduce((n, p) => n + p.widgets.filter((w) => w.dataset === cur.id || w.dataset2 === cur.id).length, 0) : 0);

  function range(c: ColumnMeta): string {
    if (c.kind === 'cat') {
      const l = c.labels ?? [];
      return l.length > 4 ? `${l.slice(0, 4).join(', ')} and ${l.length - 4} more` : l.join(', ');
    }
    if (c.min === null || c.min === undefined || c.max === null || c.max === undefined) return '';
    if (isYear(c)) return `${c.min} to ${c.max}`;
    return c.kind === 'date' ? `${fdate(c.min)} to ${fdate(c.max)}` : `${fnum(c.min)} to ${fnum(c.max)}`;
  }
  const types = $derived(app.info?.importTypes ?? ['csv']);
  const KIND = { num: 'Number', cat: 'Category', date: 'Date' } as Record<string, string>;

  function choose(id: string) {
    sel = id;
    confirm = false;
  }
  async function run(paths: string[]) {
    busy = true;
    error = null;
    try {
      for (const p of paths) {
        const m = await call<DatasetMeta>('dataset_import', { path: p });
        data.forget(m.id); // a file read again: its old columns are gone
        await data.refresh();
        sel = m.id;
      }
      askPath = false;
      path = '';
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
  async function pick() {
    if (!app.info?.desktop) {
      askPath = !askPath; // no native dialog in this host: type the path
      return;
    }
    const r = await call<{ paths: string[] }>('pick_path', { kind: 'files', fileTypes: [`Tables (${types.map((t) => `*.${t}`).join(';')})`, 'All files (*.*)'] });
    if (r.paths.length) await run(r.paths);
  }
  async function remove() {
    if (!cur) return;
    if (users && !confirm) {
      confirm = true;
      return;
    }
    try {
      await call('dataset_remove', { id: cur.id });
      sel = null;
      confirm = false;
      await data.refresh();
    } catch (e) {
      error = (e as Error).message;
    }
  }
  function focus(n: HTMLElement) {
    n.focus();
  }
</script>

<div class="data">
  <header>
    <h1>Data <span>{fmt.plural(data.metas.length, 'dataset')}</span></h1>
    {#if askPath}
      <form onsubmit={(e) => (e.preventDefault(), path.trim() && run([path.trim()]))}>
        <input use:focus bind:value={path} placeholder={`Path to a file (${types.join(', ')})`} aria-label="File to import" data-import-path />
        <Button type="submit" disabled={busy || !path.trim()}>{busy ? 'Reading…' : 'Read file'}</Button>
      </form>
    {/if}
    <Button variant={askPath ? 'default' : 'primary'} icon={askPath ? undefined : 'plus'} disabled={busy} onclick={pick} data-import>{askPath ? 'Cancel' : 'Import file'}</Button>
  </header>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  <div class="cols">
    <aside aria-label="Datasets">
      <input type="search" placeholder="Find a dataset or column" aria-label="Find a dataset or column" bind:value={q} />
      <div class="list">
        {#each groups as [g, list] (g)}
          <h2>{g}</h2>
          {#each list as m (m.id)}
            <button class:on={m.id === cur?.id} aria-current={m.id === cur?.id ? 'true' : undefined} onclick={() => choose(m.id)} data-dataset={m.id}>
              <span>{m.name}</span><small>{fmt.compact(m.rows)}</small>
            </button>
          {/each}
        {:else}
          <p class="none">No dataset has “{q}”</p>
        {/each}
      </div>
    </aside>
    {#if cur}
      <section class="main" aria-label={cur.name}>
        <div class="title">
          <div>
            <h2>{cur.name}</h2>
            <p>{cur.description}</p>
          </div>
          <span class="n">{fmt.int(cur.rows)} rows · {fmt.plural(data.columns(cur.id).length, 'column')}{#if users} · used by {fmt.plural(users, 'tile')}{/if}</span>
          {#if cur.source !== 'sample'}
            {#if confirm}<span class="ask">{fmt.plural(users, 'tile')} will be empty.</span><Button onclick={() => (confirm = false)}>Keep</Button>{/if}
            {#if cur.path && !confirm}<Button icon="refresh" disabled={busy} onclick={() => run([cur.path!])} title="Read the file again" data-reload>Reload</Button>{/if}
            <Button icon="trash" onclick={remove} data-remove>{confirm ? 'Remove anyway' : 'Remove'}</Button>
          {/if}
        </div>
        <div class="card columns">
          <table>
            <thead><tr><th>Column</th><th>Type</th><th>Unit</th><th>Values</th><th class="num">Missing</th></tr></thead>
            <tbody>
              {#each data.columns(cur.id) as c (c.name)}
                <tr>
                  <td><b>{c.title ?? c.name}</b>{#if c.title && c.title !== c.name}{' '}<code>{c.name}</code>{/if}{#if c.expr}<small> = {c.expr}</small>{/if}</td>
                  <td>{KIND[c.kind] ?? c.kind}</td>
                  <td>{c.unit ?? ''}</td>
                  <td class="val" title={c.kind === 'cat' ? (c.labels ?? []).slice(0, 60).join(', ') : undefined}>{range(c)}</td>
                  <td class="num">{c.missing ? fmt.pct(c.missing / Math.max(1, cur.rows)) : ''}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        <div class="card rows">
          {#if cur.rows <= AUTO_ROWS || shown[cur.id]}
            {#key cur.id}<TableWidget w={{ id: 'preview', kind: 'table', dataset: cur.id, x: 0, y: 0, w: 1, h: 1 }} />{/key}
          {:else}
            <div class="big"><Button onclick={() => (shown[cur.id] = true)}>Show {fmt.compact(cur.rows)} rows</Button></div>
          {/if}
        </div>
      </section>
    {:else}
      <EmptyState title="No data yet" message="Import a table file, or open visuals from LogAtlas or SimAtlas in the dashboard editor." icon="table" />
    {/if}
  </div>
</div>

<style>
  .data { display: flex; flex-direction: column; height: 100%; }
  header { display: flex; align-items: center; gap: 8px; padding: 7px 16px; min-height: 46px; box-sizing: border-box; border-bottom: 1px solid var(--border); background: var(--surface); }
  h1 { font-size: var(--fs-md); margin: 0; font-weight: 600; flex: 1; white-space: nowrap; }
  h1 span { color: var(--ink-2); font-weight: 400; margin-left: 8px; font-size: var(--fs-sm); }
  form { display: flex; gap: 8px; flex: 0 1 520px; }
  form input { flex: 1; min-width: 0; }
  input { height: var(--control-h); box-sizing: border-box; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); color: var(--ink); padding: 0 10px; }
  .err { margin: 0; padding: 8px 16px; color: var(--ink); background: color-mix(in srgb, var(--status-critical) 12%, var(--surface)); font-size: var(--fs-sm); }
  .cols { flex: 1; min-height: 0; display: grid; grid-template-columns: 260px 1fr; }
  aside { display: flex; flex-direction: column; min-height: 0; padding: 10px; gap: 6px; border-right: 1px solid var(--border); background: var(--surface); }
  .list { overflow: auto; flex: 1; min-height: 0; }
  aside h2 { font-size: var(--fs-xs); color: var(--ink-2); font-weight: 600; margin: 12px 8px 4px; }
  .list button { all: unset; box-sizing: border-box; width: 100%; display: flex; gap: 8px; align-items: center; padding: 6px 8px; border-radius: var(--radius-sm); font-size: var(--fs-sm); cursor: pointer; }
  .list button span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .list button small { color: var(--ink-2); font-variant-numeric: tabular-nums; }
  .list button:hover { background: var(--surface-hover); }
  .list button.on { background: var(--accent-wash); color: var(--accent-ink); font-weight: 600; }
  .list button:focus-visible { box-shadow: inset 0 0 0 2px var(--accent); }
  .none { color: var(--ink-2); font-size: var(--fs-sm); padding: 8px; margin: 0; }
  .main { display: grid; grid-template-rows: auto minmax(120px, max-content) minmax(45%, 1fr); gap: 12px; min-height: 0; min-width: 0; padding: 14px 16px; }
  .title { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .title > div { flex: 1; min-width: 0; }
  .title h2 { margin: 0; font-size: var(--fs-md); }
  .title p { margin: 2px 0 0; color: var(--ink-2); font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .n, .ask { color: var(--ink-2); font-size: var(--fs-sm); white-space: nowrap; }
  .ask { color: var(--ink); }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; min-height: 0; min-width: 0; position: relative; }
  .columns { overflow: auto; }
  table { width: 100%; border-collapse: collapse; font-size: var(--fs-sm); }
  th { position: sticky; top: 0; background: var(--surface); text-align: left; font-weight: 600; color: var(--ink-2); padding: 8px 12px; box-shadow: inset 0 -1px var(--border); }
  td { padding: 5px 12px; border-bottom: 1px solid var(--grid); }
  td small { color: var(--ink-2); }
  td code { margin-left: 8px; color: var(--ink-2); font-size: var(--fs-xs); }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .val { color: var(--ink-2); max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .big { display: grid; place-items: center; height: 100%; }
</style>
