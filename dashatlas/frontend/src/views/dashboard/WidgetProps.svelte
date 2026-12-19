<!--
  Properties of the selected widget: title, size and position, data binding (dataset and the
  roles of the plot, filtered to columns of the right kind), options and colour map.
-->
<script lang="ts">
  import { COLS, dash, roleFits, type Widget } from '$lib/dash/model.svelte';
  import { data } from '$lib/data/store.svelte';
  import { PLOT_LIST, PLOTS } from '$lib/plots/registry';
  import { GROUPS, type OptDef, type RoleDef } from '$lib/plots/types';
  import { app } from '$lib/state/app.svelte';
  import Select from '$lib/ui/Select.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import { AGGS, names } from '$lib/widgets/common';
  import { APP_VIEWS } from '$lib/widgets/AppWidget.svelte';

  let { w }: { w: Widget } = $props();
  const def = $derived(w.kind === 'plot' && w.plot ? PLOTS[w.plot] : undefined);

  const plotOptions = $derived(
    GROUPS.flatMap(([g, gname]) => PLOT_LIST.filter((p) => p.group === g).map((p) => ({ value: p.id, label: `${p.name} · ${gname.split(' ')[0]}` }))),
  );
  const dsOptions = $derived(data.metas.map((m) => ({ value: m.id, label: m.name })));
  const NONE = { value: '', label: '—' };

  function colsFor(ds: string | undefined, kind: RoleDef['kind']) {
    return data.columns(ds).filter((c) => roleFits(kind, c.kind)).map((c) => ({ value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name }));
  }
  const one = (v: string | string[] | undefined) => (Array.isArray(v) ? (v[0] ?? '') : (v ?? ''));
  const optVal = (o: OptDef) => (w.opts && o.key in w.opts ? w.opts[o.key] : o.default);

  let title = $state('');
  $effect(() => {
    title = w.title ?? '';
  });
</script>

<div class="wp" data-props={w.id}>
  <label class="f">
    <span>Title</span>
    <input type="text" bind:value={title} onchange={() => dash.update(w.id, { title: title || undefined })} />
  </label>

  <fieldset class="grid4">
    <legend>Size and position</legend>
    <NumberField label="W" value={w.w} min={2} max={COLS} step={1} onchange={(v) => v && dash.place(w.id, w.x, w.y, v, w.h)} />
    <NumberField label="H" value={w.h} min={2} max={80} step={1} onchange={(v) => v && dash.place(w.id, w.x, w.y, w.w, v)} />
    <NumberField label="X" value={w.x} min={0} max={COLS - 2} step={1} onchange={(v) => v !== null && dash.place(w.id, v, w.y)} />
    <NumberField label="Y" value={w.y} min={0} step={1} onchange={(v) => v !== null && dash.place(w.id, w.x, v)} />
  </fieldset>

  {#if w.kind === 'plot'}
    <Select label="Plot type" value={w.plot ?? ''} options={plotOptions} onchange={(v) => dash.setPlot(w.id, v)} />
  {/if}

  {#if w.kind !== 'text' && w.kind !== 'app'}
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
          {:else}
            <label class="f"><span>{o.label}</span><input type="text" value={String(optVal(o) ?? '')} onchange={(e) => dash.setOpt(w.id, o.key, e.currentTarget.value)} /></label>
          {/if}
        {/each}
      </fieldset>
    {/if}
  {:else if w.kind === 'kpi'}
    <fieldset>
      <legend>Data</legend>
      <Select label="Value" value={one(w.bind?.value)} options={[{ value: '', label: 'Row count' }, ...colsFor(w.dataset, 'num')]} onchange={(v) => dash.bindRole(w.id, 'value', v || null)} />
      <Select label="Over (optional)" value={one(w.bind?.x)} options={[NONE, ...colsFor(w.dataset, 'numdate')]} onchange={(v) => dash.bindRole(w.id, 'x', v || null)} />
      <Select label="Aggregate" value={String(w.opts?.agg ?? 'sum')} options={AGGS} onchange={(v) => dash.setOpt(w.id, 'agg', v)} />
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
  {:else if w.kind === 'app'}
    {@const apps = app.info?.apps ?? []}
    {@const cur = apps.find((a) => a.id === w.app?.id)}
    <fieldset>
      <legend>Embedded app</legend>
      <Select label="App" value={w.app?.id ?? 'simatlas'} options={apps.map((a) => ({ value: a.id, label: a.name, disabled: !a.available }))} onchange={(v) => dash.update(w.id, { app: { id: v as 'simatlas' | 'logatlas', sample: apps.find((a) => a.id === v)?.samples[0]?.id, view: 'map' }, title: apps.find((a) => a.id === v)?.name })} />
      {#if cur?.samples.length}
        <Select label="Project" value={w.app?.sample ?? ''} options={cur.samples.map((s) => ({ value: s.id, label: s.name }))} onchange={(v) => dash.update(w.id, { app: { ...w.app!, sample: v } })} />
      {/if}
      <Select label="View" value={w.app?.view ?? 'map'} options={(APP_VIEWS[w.app?.id ?? 'simatlas'] ?? []).map(([v, l]) => ({ value: v, label: l }))} onchange={(v) => dash.update(w.id, { app: { ...w.app!, view: v } })} />
    </fieldset>
  {/if}

  {#if w.kind === 'plot' || w.kind === 'table' || w.kind === 'kpi' || w.kind === 'crosstab'}
    <Toggle label="Only marked rows" checked={!!w.limit} onchange={(v) => dash.update(w.id, { limit: v })} />
  {/if}
</div>

<style>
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
</style>
