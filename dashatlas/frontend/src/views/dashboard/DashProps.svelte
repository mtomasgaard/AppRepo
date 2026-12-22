<!--
  Dashboard settings (nothing selected): name, description, the palette theme (one per
  dashboard), fixed colours of category labels (colour follows the entity on every page),
  calculated columns and the active filters.
-->
<script lang="ts">
  import { LAYOUTS, dash } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { DEFAULT_PALETTE, HUES, PALETTES, chartTheme, fixedCss, paletteHues } from '$lib/charts/colors';
  import { fdate, fnum } from '$lib/plots/kit';
  import { app } from '$lib/state/app.svelte';
  import Select from '$lib/ui/Select.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';

  const LAYOUT_HELP: Record<string, string> = {
    free: 'Tiles stay where you put them; gaps are kept. Tiles in the way move down.',
    packed: 'Tiles float up to close gaps.',
    layered: 'Tiles may overlap; right-click to bring to front or send to back.',
  };

  const th = $derived((void app.theme, chartTheme()));
  const cur = $derived(dash.doc.palette ?? DEFAULT_PALETTE);

  // category columns over all datasets, by name
  const catCols = $derived.by(() => {
    const m = new Map<string, Set<string>>();
    for (const d of data.metas)
      for (const c of d.columns)
        if (c.kind === 'cat' && c.labels?.length && c.labels.length <= 60) {
          const s = m.get(c.name) ?? new Set<string>();
          c.labels.forEach((l) => s.add(l));
          m.set(c.name, s);
        }
    return [...m.entries()].map(([name, s]) => ({ name, labels: [...s].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })) })).sort((a, b) => a.name.localeCompare(b.name));
  });
  let colorCol = $state('');
  $effect(() => {
    if (!colorCol && catCols.length) colorCol = Object.keys(dash.doc.colors ?? {})[0] ?? (catCols.find((c) => c.name === 'platform')?.name ?? catCols[0].name);
  });
  const labels = $derived(catCols.find((c) => c.name === colorCol)?.labels ?? []);
  let picking = $state<string | null>(null);

  // calculated columns
  let cDs = $state('');
  let cName = $state('');
  let cExpr = $state('');
  $effect(() => {
    if (!cDs && data.metas.length) cDs = data.metas[0].id;
  });
  function addCalc() {
    if (!cDs || !cName.trim() || !cExpr.trim()) return;
    dash.setCalc([...(dash.doc.calc ?? []).filter((d) => !(d.dataset === cDs && d.name === cName.trim())), { dataset: cDs, name: cName.trim(), expr: cExpr.trim() }]);
    cName = '';
    cExpr = '';
  }

  const isDate = (col: string) => data.metas.some((m) => m.columns.some((c) => c.name === col && c.kind === 'date'));
</script>

<div class="dp" data-dash-props>
  <fieldset data-page-props>
    <legend>This page</legend>
    <Segmented label="Layout" hideLabel={false} size="sm" value={dash.layout} options={LAYOUTS} onchange={(v) => dash.setPage({ layout: v })} />
    <p class="help">{LAYOUT_HELP[dash.layout]}</p>
    <Toggle label="Fit to window (no scrolling)" checked={!!dash.cur.fit} onchange={(v) => dash.setPage({ fit: v })} />
    <div class="arr" role="group" aria-label="Arrange">
      <span>Arrange</span>
      <button onclick={() => dash.tidy()} title="Float every tile up once">Tidy</button>
      {#each [1, 2, 3, 4] as n (n)}
        <button onclick={() => dash.tile(n)} title="{n} equal column{n > 1 ? 's' : ''}" data-arrange={n}>{n} col</button>
      {/each}
    </div>
  </fieldset>

  <label class="f"><span>Name</span><input type="text" value={dash.doc.name} onchange={(e) => dash.setDoc({ name: e.currentTarget.value || 'Untitled dashboard' })} /></label>
  <label class="f"><span>Description</span><textarea rows="2" value={dash.doc.description ?? ''} onchange={(e) => dash.setDoc({ description: e.currentTarget.value })}></textarea></label>

  <fieldset>
    <legend>Colour theme</legend>
    <div class="themes" role="radiogroup" aria-label="Colour theme">
      {#each PALETTES as p (p.id)}
        {@const hues = paletteHues(th, p.id)}
        <button role="radio" aria-checked={cur === p.id} class:on={cur === p.id} onclick={() => dash.setDoc({ palette: p.id === DEFAULT_PALETTE ? undefined : p.id })} data-palette={p.id}>
          <span class="sw">{#each p.order.slice(0, 6) as k (k)}<i style:background={hues[k]}></i>{/each}</span>
          <span>{p.label}</span>
        </button>
      {/each}
    </div>
    <span title="Oil green, water blue, gas red; sand yellow, shale grey-green"><Toggle label="Fluid and rock colours" checked={dash.doc.semantic !== false} onchange={(v) => dash.setDoc({ semantic: v ? undefined : false })} /></span>
  </fieldset>

  <fieldset>
    <legend>Category colours</legend>
    {#if catCols.length}
      <Select label="Column" value={colorCol} options={catCols.map((c) => ({ value: c.name, label: `${data.title(c.name)}${dash.doc.colors?.[c.name] ? ' •' : ''}` }))} onchange={(v) => ((colorCol = v), (picking = null))} />
      <ul class="labs">
        {#each labels as l (l)}
          {@const fixed = dash.doc.colors?.[colorCol]?.[l]}
          <li>
            <button class="chip" class:auto={!fixed} style:background={fixed ? fixedCss(th, paletteHues(th, dash.doc.palette), fixed) : 'transparent'} aria-label="Colour of {l}" onclick={() => (picking = picking === l ? null : l)}></button>
            <span>{l}</span>
            {#if fixed}<small>{fixed}</small>{/if}
          </li>
          {#if picking === l}
            <li class="pick">
              {#each HUES as h, k (h)}
                <button class="chip" style:background={paletteHues(th, dash.doc.palette)[k]} aria-label={h} title={h} onclick={() => ((picking = null), dash.setColor(colorCol, l, h))}></button>
              {/each}
              <button class="txt" onclick={() => ((picking = null), dash.setColor(colorCol, l, null))}>Auto</button>
            </li>
          {/if}
        {/each}
      </ul>
    {/if}
  </fieldset>

  <fieldset>
    <legend>Calculated columns</legend>
    {#each dash.doc.calc ?? [] as c, i (c.dataset + c.name)}
      {@const err = data.calcError(c.dataset, c.name)}
      <div class="calc" class:bad={!!err}>
        <div><b>{c.name}</b> <small>{c.dataset}</small><br /><code>{c.expr}</code>{#if err}<br /><em>{err}</em>{/if}</div>
        <IconButton icon="trash" size="sm" label="Remove {c.name}" onclick={() => dash.setCalc((dash.doc.calc ?? []).filter((_, k) => k !== i))} />
      </div>
    {/each}
    <Select label="Dataset" value={cDs} options={data.metas.map((m) => ({ value: m.id, label: m.name }))} onchange={(v) => (cDs = v)} />
    <label class="f"><span>Name</span><input type="text" bind:value={cName} placeholder="hcpv" /></label>
    <label class="f"><span>Expression</span><input type="text" bind:value={cExpr} placeholder="PHIE * (1 - SW)" onkeydown={(e) => e.key === 'Enter' && addCalc()} /></label>
    <button class="add" onclick={addCalc} disabled={!cName.trim() || !cExpr.trim()}>Add column</button>
  </fieldset>

  {#if data.filters.length}
    <fieldset>
      <legend>Active filters</legend>
      {#each data.filters as f (f.col)}
        <div class="flt">
          <span><b>{data.title(f.col)}</b> {f.kind === 'set' ? f.values.join(', ') : isDate(f.col) ? `${fdate(f.min)} – ${fdate(f.max)}` : `${fnum(f.min)} – ${fnum(f.max)}`}</span>
          <IconButton icon="x" size="sm" label="Remove filter on {data.title(f.col)}" onclick={() => data.setFilter(null, f.col)} />
        </div>
      {/each}
    </fieldset>
  {/if}
</div>

<style>
  .dp {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  fieldset {
    border: 0;
    border-top: 1px solid var(--grid);
    margin: 0;
    padding: 8px 0 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
  }
  legend {
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-2);
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 0 6px 0 0;
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  input[type='text'],
  textarea {
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 5px 8px;
    font: inherit;
    font-size: var(--fs-sm);
  }
  .themes {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }
  .themes button {
    all: unset;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 6px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .themes button.on {
    border-color: var(--accent);
    box-shadow: 0 0 0 1px var(--accent);
    color: var(--ink);
  }
  .themes button:focus-visible {
    box-shadow: var(--focus-ring);
  }
  .sw {
    display: flex;
    gap: 2px;
  }
  .sw i {
    flex: 1;
    height: 12px;
    border-radius: 2px;
  }
  .labs {
    list-style: none;
    margin: 0;
    padding: 0;
    max-height: 260px;
    overflow: auto;
    font-size: var(--fs-sm);
  }
  .labs li {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 2px 0;
    color: var(--ink);
  }
  .labs small {
    color: var(--ink-3);
    margin-left: auto;
  }
  .chip {
    all: unset;
    cursor: pointer;
    width: 16px;
    height: 16px;
    border-radius: 4px;
    flex: none;
  }
  .chip.auto {
    border: 1.5px dashed var(--ink-3);
    box-sizing: border-box;
  }
  .chip:focus-visible {
    box-shadow: var(--focus-ring);
  }
  .pick {
    padding-left: 24px !important;
    flex-wrap: wrap;
  }
  .txt {
    all: unset;
    cursor: pointer;
    font-size: var(--fs-xs);
    color: var(--accent-ink);
  }
  .calc,
  .flt {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    justify-content: space-between;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .calc small {
    color: var(--ink-3);
  }
  .calc code {
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .calc em {
    color: var(--status-critical);
    font-style: normal;
    font-size: var(--fs-xs);
  }
  .add {
    align-self: flex-start;
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink);
    border-radius: var(--radius-sm);
    height: 28px;
    padding: 0 12px;
    cursor: pointer;
    font-size: var(--fs-sm);
  }
  .add:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .help {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .arr {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-wrap: wrap;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .arr span {
    margin-right: 2px;
  }
  .arr button {
    all: unset;
    cursor: pointer;
    font-size: var(--fs-xs);
    padding: 3px 7px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--ink);
  }
  .arr button:hover {
    background: var(--surface-hover);
  }
</style>
