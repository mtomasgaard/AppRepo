<!--
  Properties of the selected widget: title, size and position, data binding (dataset and the
  roles of the plot, filtered to columns of the right kind), options and colour map.
-->
<script lang="ts">
  import { COLS, dash, roleFits, type Widget } from '$lib/dash/model.svelte';
  import { data, type Filter } from '$lib/data/store.svelte';
  import { PLOT_LIST, PLOTS } from '$lib/plots/registry';
  import { GROUPS, type OptDef, type RoleDef } from '$lib/plots/types';
  import Select from '$lib/ui/Select.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import RefsEditor from './RefsEditor.svelte';
  import { AGGS, names, readImage } from '$lib/widgets/common';
  import type { Spec } from '$lib/plots/custom';

  let { w }: { w: Widget } = $props();
  const def = $derived(w.kind === 'plot' && w.plot ? PLOTS[w.plot] : undefined);

  const plotOptions = $derived(
    GROUPS.flatMap(([g, gname]) => PLOT_LIST.filter((p) => p.group === g).map((p) => ({ value: p.id, label: `${p.name} · ${gname.split(' ')[0]}` }))),
  );
  const dsOptions = $derived(data.metas.map((m) => ({ value: m.id, label: m.name })));
  const NONE = { value: '', label: '—' };
  const KPI_FORMATS = [{ value: 'auto', label: 'Automatic' }, { value: 'int', label: '1,234' }, { value: 'dec1', label: '1,234.5' }, { value: 'dec2', label: '1,234.56' }, { value: 'pct', label: 'Percent (of a fraction)' }, { value: 'compact', label: '12.3K' }];

  function colsFor(ds: string | undefined, kind: RoleDef['kind']) {
    return data.columns(ds).filter((c) => roleFits(kind, c.kind)).map((c) => ({ value: c.name, label: c.unit ? `${c.title ?? c.name} (${c.unit})` : (c.title ?? c.name) }));
  }
  const one = (v: string | string[] | undefined) => (Array.isArray(v) ? (v[0] ?? '') : (v ?? ''));
  const optVal = (o: OptDef) => (w.opts && o.key in w.opts ? w.opts[o.key] : o.default);

  let title = $state('');
  $effect(() => {
    title = w.title ?? '';
  });
  const frame = $derived(w.frame ?? (w.kind === 'section' ? 'flat' : 'card'));
  let imgErr = $state<string | null>(null);
  let jsonErr = $state<string | null>(null);
  function setJson(o: OptDef, text: string) {
    let v: unknown;
    try {
      v = JSON.parse(text);
    } catch (e) {
      jsonErr = (e as Error).message;
      return;
    }
    jsonErr = null;
    if (o.key === 'spec' && v && typeof v === 'object') dash.setSpec(w.id, v as Spec);
    else dash.setOpt(w.id, o.key, v);
  }
  let file = $state<HTMLInputElement>();

  /** the tile's own filters: replace one (null removes it) */
  function setWhere(i: number, f: Filter | null) {
    const ws = [...(w.where ?? [])];
    if (f) ws[i] = f;
    else ws.splice(i, 1);
    dash.update(w.id, { where: ws.length ? ws : undefined });
  }
  function addWhere(col: string) {
    const meta = data.columns(w.dataset).find((c) => c.name === col);
    if (!meta) return;
    const f: Filter = meta.kind === 'cat' ? { col, kind: 'set', values: (meta.labels ?? []).slice(0, 1) } : { col, kind: 'range', min: meta.min ?? 0, max: meta.max ?? 0 };
    dash.update(w.id, { where: [...(w.where ?? []), f] });
  }
</script>

<div class="wp" data-props={w.id}>
  <label class="f">
    <span>Title</span>
    <input type="text" bind:value={title} onchange={() => dash.update(w.id, { title: title || undefined })} />
  </label>
  {#if w.kind !== 'image'}
    <label class="f">
      <span>Subtitle</span>
      <input type="text" value={w.subtitle ?? ''} placeholder="measure · unit · filter" onchange={(e) => dash.update(w.id, { subtitle: e.currentTarget.value || undefined })} />
    </label>
  {/if}

  <fieldset class="grid4">
    <legend>Size and position</legend>
    <NumberField label="W" value={w.w} min={1} max={COLS} step={1} onchange={(v) => v && dash.place(w.id, w.x, w.y, v, w.h)} />
    <NumberField label="H" value={w.h} min={1} max={120} step={1} onchange={(v) => v && dash.place(w.id, w.x, w.y, w.w, v)} />
    <NumberField label="X" value={w.x} min={0} max={COLS - 1} step={1} onchange={(v) => v !== null && dash.place(w.id, v, w.y)} />
    <NumberField label="Y" value={w.y} min={0} step={1} onchange={(v) => v !== null && dash.place(w.id, w.x, v)} />
  </fieldset>

  {#if w.kind === 'plot'}
    <Select label="Plot type" value={w.plot ?? ''} options={plotOptions} onchange={(v) => dash.setPlot(w.id, v)} />
  {/if}

  {#if w.kind !== 'text' && w.kind !== 'image' && w.kind !== 'section'}
    <Select label="Dataset" value={w.dataset ?? ''} options={dsOptions} onchange={(v) => dash.setDataset(w.id, v)} />
  {/if}

  {#if def}
    <fieldset>
      <legend>Data</legend>
      {#each def.roles as r (r.key)}
        {#if r.multi}
          <div class="ms">
            <span>{r.label}{r.required ? '' : ' (optional)'}</span>
            <MultiSelect label={r.label} noun="columns" width="100%" items={colsFor(w.dataset, r.kind)} value={names(w.bind?.[r.key])} onchange={(v) => dash.bindRole(w.id, r.key, v)} />
          </div>
        {:else}
          <Select label="{r.label}{r.required ? '' : ' (optional)'}" value={one(w.bind?.[r.key])} options={[NONE, ...colsFor(w.dataset, r.kind)]} onchange={(v) => dash.bindRole(w.id, r.key, v || null)} />
        {/if}
      {/each}
    </fieldset>
    {#if def.second}
      <fieldset>
        <legend>{def.second.label}</legend>
        <Select label="Dataset" value={w.dataset2 ?? ''} options={[NONE, ...dsOptions]} onchange={(v) => dash.setDataset(w.id, v || undefined, true)} />
        {#if w.dataset2}
          {#each def.second.roles as r (r.key)}
            <Select label={r.label} value={one(w.bind2?.[r.key])} options={[NONE, ...colsFor(w.dataset2, r.kind)]} onchange={(v) => dash.bindRole(w.id, r.key, v || null, true)} />
          {/each}
        {/if}
      </fieldset>
    {/if}
    {#if def.options?.length}
      <fieldset>
        <legend>Options</legend>
        {#each def.options as o (o.key)}
          {#if o.type === 'bool'}
            <Toggle label={o.label} checked={!!optVal(o)} onchange={(v) => dash.setOpt(w.id, o.key, v)} />
          {:else if o.type === 'number'}
            <NumberField label={o.label} value={optVal(o) as number} min={o.min} max={o.max} step={o.step ?? 'any'} onchange={(v) => dash.setOpt(w.id, o.key, v ?? o.default)} />
          {:else if o.type === 'select'}
            <Select label={o.label} value={String(optVal(o))} options={(o.options ?? []).map(([v, l]) => ({ value: v, label: l }))} onchange={(v) => dash.setOpt(w.id, o.key, v)} />
          {:else if o.type === 'column'}
            <Select label={o.label} value={String(optVal(o) ?? '')} options={[NONE, ...colsFor(w.dataset, 'cat')]} onchange={(v) => dash.setOpt(w.id, o.key, v || undefined)} />
          {:else if o.key === 'refs'}
            <RefsEditor value={optVal(o)} onchange={(v) => dash.setOpt(w.id, 'refs', v)} />
          {:else if o.type === 'json'}
            <label class="f"><span>{o.label}</span>
              <textarea class="json" rows="12" spellcheck="false" value={JSON.stringify(optVal(o) ?? {}, null, 1)} onchange={(e) => setJson(o, e.currentTarget.value)}></textarea>
            </label>
            {#if jsonErr}<p class="err">{jsonErr}</p>{/if}
          {:else}
            <label class="f"><span>{o.label}</span><input type="text" value={String(optVal(o) ?? '')} placeholder={o.key.endsWith('title') ? 'automatic · none hides it' : ''} onchange={(e) => dash.setOpt(w.id, o.key, e.currentTarget.value || undefined)} /></label>
          {/if}
        {/each}
      </fieldset>
    {/if}
  {:else if w.kind === 'kpi'}
    <fieldset>
      <legend>Data</legend>
      <Select label="Value" value={one(w.bind?.value)} options={[{ value: '', label: 'Row count' }, ...colsFor(w.dataset, 'any')]} onchange={(v) => dash.bindRole(w.id, 'value', v || null)} />
      <Select label="Over (optional)" value={one(w.bind?.x)} options={[NONE, ...colsFor(w.dataset, 'numdate')]} onchange={(v) => dash.bindRole(w.id, 'x', v || null)} />
      <Select label="Aggregate" value={String(w.opts?.agg ?? 'sum')} options={AGGS} onchange={(v) => dash.setOpt(w.id, 'agg', v)} />
      <Select label="Number format" value={String(w.opts?.format ?? 'auto')} options={KPI_FORMATS} onchange={(v) => dash.setOpt(w.id, 'format', v === 'auto' ? undefined : v)} />
      <label class="f"><span>Unit (blank: the column's)</span><input value={String(w.opts?.unit ?? '')} onchange={(e) => dash.setOpt(w.id, 'unit', e.currentTarget.value || undefined)} /></label>
      {#if w.bind?.x}
        <Toggle label="Change from the previous step" checked={w.opts?.delta !== 'off'} onchange={(v) => dash.setOpt(w.id, 'delta', v ? undefined : 'off')} />
      {/if}
      <label class="f"><span>Caption (blank: aggregate of column)</span><input value={String(w.opts?.caption ?? '')} onchange={(e) => dash.setOpt(w.id, 'caption', e.currentTarget.value || undefined)} /></label>
      {#if w.bind?.x}
        <Segmented label="Show" hideLabel={false} value={String(w.opts?.at ?? 'last')} options={[{ value: 'last', label: 'Latest step' }, { value: 'all', label: 'All rows' }]} onchange={(v) => dash.setOpt(w.id, 'at', v)} />
      {/if}
    </fieldset>
  {:else if w.kind === 'table' || w.kind === 'filter'}
    <div class="ms">
      <span>Columns</span>
      <MultiSelect label="Columns" noun="columns" width="100%" items={colsFor(w.dataset, 'any')} value={names(w.bind?.columns)} onchange={(v) => dash.bindRole(w.id, 'columns', v)} />
    </div>
  {:else if w.kind === 'crosstab'}
    <fieldset>
      <legend>Data</legend>
      <Select label="Rows" value={one(w.bind?.rows)} options={[NONE, ...colsFor(w.dataset, 'cat')]} onchange={(v) => dash.bindRole(w.id, 'rows', v || null)} />
      <Select label="Columns (optional)" value={one(w.bind?.cols)} options={[NONE, ...colsFor(w.dataset, 'cat')]} onchange={(v) => dash.bindRole(w.id, 'cols', v || null)} />
      <Select label="Value" value={one(w.bind?.value)} options={[{ value: '', label: 'Row count' }, ...colsFor(w.dataset, 'num')]} onchange={(v) => dash.bindRole(w.id, 'value', v || null)} />
      <Select label="Aggregate" value={String(w.opts?.agg ?? 'sum')} options={AGGS} onchange={(v) => dash.setOpt(w.id, 'agg', v)} />
    </fieldset>
  {:else if w.kind === 'text'}
    <label class="f">
      <span>Text (markdown)</span>
      <textarea rows="8" value={w.text ?? ''} onchange={(e) => dash.update(w.id, { text: e.currentTarget.value })}></textarea>
    </label>
    <fieldset>
      <legend>Text style</legend>
      <Segmented label="Size" hideLabel={false} size="sm" value={String(w.opts?.size ?? 'm')} options={[{ value: 's', label: 'S' }, { value: 'm', label: 'M' }, { value: 'l', label: 'L' }, { value: 'xl', label: 'XL' }]} onchange={(v) => dash.setOpt(w.id, 'size', v)} />
      <Segmented label="Align" hideLabel={false} size="sm" value={String(w.opts?.align ?? 'left')} options={[{ value: 'left', label: 'Left' }, { value: 'center', label: 'Centre' }, { value: 'right', label: 'Right' }]} onchange={(v) => dash.setOpt(w.id, 'align', v)} />
      <Segmented label="Vertical" hideLabel={false} size="sm" value={String(w.opts?.valign ?? 'top')} options={[{ value: 'top', label: 'Top' }, { value: 'middle', label: 'Middle' }, { value: 'bottom', label: 'Bottom' }]} onchange={(v) => dash.setOpt(w.id, 'valign', v)} />
    </fieldset>
    <fieldset>
      <legend>Live values</legend>
      <Select label="From dataset" value={w.dataset ?? ''} options={[NONE, ...dsOptions]} onchange={(v) => dash.update(w.id, { dataset: v || undefined })} />
      <p class="help">Write <code>{'{{sum(column)}}'}</code>, <code>{'{{mean(…)}}'}</code>, <code>{'{{max(…)}}'}</code>, <code>{'{{count()}}'}</code>, <code>{'{{distinct(…)}}'}</code> or <code>{'{{marked()}}'}</code>: they follow the filters.</p>
      {#if w.dataset}
        <div class="cols">
          {#each data.columns(w.dataset).slice(0, 40) as c (c.name)}
            <button class="col" title="Insert {c.kind === 'cat' ? 'distinct' : 'sum'}({c.name})" onclick={() => dash.update(w.id, { text: `${w.text ?? ''}${(w.text ?? '').endsWith(' ') || !(w.text ?? '') ? '' : ' '}{{${c.kind === 'cat' ? 'distinct' : c.kind === 'date' ? 'max' : 'sum'}(${c.name})}}` })}>{c.name}</button>
          {/each}
        </div>
      {/if}
    </fieldset>
  {:else if w.kind === 'image'}
    <fieldset>
      <legend>Image</legend>
      <div class="imgrow">
        <button class="btn" onclick={() => file?.click()}>{w.image ? 'Replace image' : 'Choose image'}</button>
        {#if w.image}<button class="btn" onclick={() => dash.update(w.id, { image: undefined })}>Remove</button>{/if}
      </div>
      <input bind:this={file} type="file" accept="image/*" hidden onchange={(e) => { const f = e.currentTarget.files?.[0]; if (f) readImage(f, (uri) => ((imgErr = null), dash.update(w.id, { image: uri })), (m) => (imgErr = m)); }} />
      {#if imgErr}<p class="err">{imgErr}</p>{/if}
      <label class="f"><span>Or a link</span><input type="text" placeholder="https://… or data:image/…" value={w.image?.startsWith('data:') ? '' : (w.image ?? '')} onchange={(e) => dash.update(w.id, { image: e.currentTarget.value.trim() || undefined })} /></label>
      <Segmented label="Fit" hideLabel={false} size="sm" value={String(w.opts?.fit ?? 'contain')} options={[{ value: 'contain', label: 'Whole image' }, { value: 'cover', label: 'Fill tile' }]} onchange={(v) => dash.setOpt(w.id, 'fit', v)} />
    </fieldset>
  {:else if w.kind === 'section'}
    <label class="f">
      <span>Note under the heading</span>
      <textarea rows="2" value={w.text ?? ''} onchange={(e) => dash.update(w.id, { text: e.currentTarget.value || undefined })}></textarea>
    </label>
    <p class="help">Tiles placed on a section move with it.</p>
  {/if}

  <fieldset>
    <legend>Appearance</legend>
    <Segmented label="Frame" hideLabel={false} size="sm" value={frame} options={[{ value: 'card', label: 'Card' }, { value: 'flat', label: 'Flat' }, { value: 'none', label: 'None' }]} onchange={(v) => dash.update(w.id, { frame: v })} />
    {#if w.kind !== 'section'}
      <Toggle label="Title bar" checked={!w.hideTitle} onchange={(v) => dash.update(w.id, { hideTitle: !v || undefined })} />
    {/if}
    <Toggle label="Locked in place" checked={!!w.locked} onchange={(v) => dash.update(w.id, { locked: v || undefined })} />
    {#if dash.layout === 'layered'}
      <div class="imgrow">
        <button class="btn" onclick={() => dash.order(w.id, 'front')}>Bring to front</button>
        <button class="btn" onclick={() => dash.order(w.id, 'back')}>Send to back</button>
      </div>
    {/if}
  </fieldset>

  {#if w.dataset && (w.kind === 'plot' || w.kind === 'table' || w.kind === 'kpi' || w.kind === 'crosstab' || w.kind === 'text')}
    <fieldset data-where>
      <legend>This tile only</legend>
      {#each w.where ?? [] as f, i (f.col)}
        {@const meta = data.columns(w.dataset).find((c) => c.name === f.col)}
        <div class="where">
          {#if f.kind === 'set'}
            <span class="wc">{data.title(f.col, w.dataset)}</span>
            <MultiSelect label={data.title(f.col, w.dataset)} noun="values" width="100%" items={(meta?.labels ?? f.values).map((l) => ({ value: l, label: l }))} value={f.values} onchange={(v) => setWhere(i, v.length ? { ...f, values: v } : null)} />
          {:else}
            <span class="wc">{data.title(f.col, w.dataset)}</span>
            <NumberField label="From" value={f.min <= -1e299 ? null : f.min} onchange={(v) => setWhere(i, { ...f, min: v ?? -1e300 })} />
            <NumberField label="To" value={f.max >= 1e299 ? null : f.max} onchange={(v) => setWhere(i, { ...f, max: v ?? 1e300 })} />
          {/if}
          <button class="btn icon" title="Remove this filter" onclick={() => setWhere(i, null)}>✕</button>
        </div>
      {/each}
      <Select label="Add a filter on" value="" options={[{ value: '', label: 'Filter this tile on…' }, ...colsFor(w.dataset, 'any').filter((c) => !(w.where ?? []).some((f) => f.col === c.value))]} onchange={(v) => v && addWhere(v)} />
    </fieldset>
  {/if}
  {#if w.kind === 'plot' || w.kind === 'table' || w.kind === 'kpi' || w.kind === 'crosstab'}
    <Toggle label="Only marked rows" checked={!!w.limit} onchange={(v) => dash.update(w.id, { limit: v })} />
  {/if}
</div>

<style>
  .where {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 4px 6px;
    align-items: center;
  }
  .where .wc {
    grid-column: 1 / -1;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .wp {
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
  .grid4 {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px 8px;
  }
  .f,
  .ms {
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
  textarea {
    resize: vertical;
    font-family: var(--font-mono);
  }
  textarea.json {
    font-size: var(--fs-xs);
    white-space: pre;
    tab-size: 2;
  }
  .help {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.5;
  }
  .help code {
    font-family: var(--font-mono);
    background: var(--surface-2);
    padding: 0 3px;
    border-radius: 3px;
  }
  .cols {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    max-height: 120px;
    overflow: auto;
  }
  .col,
  .btn {
    all: unset;
    cursor: pointer;
    font-size: var(--fs-xs);
    padding: 2px 7px;
    border: 1px solid var(--border);
    border-radius: 999px;
    color: var(--ink-2);
  }
  .btn {
    border-radius: var(--radius-sm);
    padding: 4px 10px;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .col:hover,
  .btn:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .imgrow {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }
  .err {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--status-critical);
  }
</style>
