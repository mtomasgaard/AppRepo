<!--
  Several tiles selected: align them, match sizes, set their frame, lock, move or delete them
  together. Arrow keys move the selection by one cell (Shift + arrows resize).
-->
<script lang="ts">
  import { dash, type TileFrame } from '$lib/dash/model.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';

  const ws = $derived(dash.selection.map((id) => dash.widget(id)).filter((w) => !!w));
  const frames = $derived(new Set(ws.map((w) => w!.frame ?? (w!.kind === 'section' ? 'flat' : 'card'))));
  const ALIGN: [Parameters<typeof dash.align>[0], string][] = [
    ['left', 'Left edges'], ['right', 'Right edges'], ['top', 'Top edges'], ['bottom', 'Bottom edges'],
    ['width', 'Same width'], ['height', 'Same height'], ['size', 'Same size'], ['hspread', 'Side by side'],
  ];
</script>

<div class="gp" data-group-props>
  <p class="n"><b>{ws.length}</b> tiles selected. The last one clicked is the reference for sizes.</p>
  <fieldset>
    <legend>Align</legend>
    <div class="grid">
      {#each ALIGN as [how, label] (how)}
        <button class="btn" onclick={() => dash.align(how)} data-align={how}>{label}</button>
      {/each}
    </div>
  </fieldset>
  <fieldset>
    <legend>Appearance</legend>
    <Segmented label="Frame" hideLabel={false} size="sm" value={(frames.size === 1 ? [...frames][0] : 'card') as TileFrame} options={[{ value: 'card', label: 'Card' }, { value: 'flat', label: 'Flat' }, { value: 'none', label: 'None' }]} onchange={(v) => dash.updateMany([...dash.selection], { frame: v })} />
    <div class="row">
      <button class="btn" onclick={() => dash.updateMany([...dash.selection], { hideTitle: true })}>Hide title bars</button>
      <button class="btn" onclick={() => dash.updateMany([...dash.selection], { hideTitle: undefined })}>Show title bars</button>
    </div>
    <div class="row">
      <button class="btn" onclick={() => dash.updateMany([...dash.selection], { locked: true })}>Lock</button>
      <button class="btn" onclick={() => dash.updateMany([...dash.selection], { locked: undefined })}>Unlock</button>
    </div>
  </fieldset>
  <fieldset>
    <legend>Tiles</legend>
    <div class="row">
      <button class="btn" onclick={() => dash.duplicate(dash.selection[0])}>Duplicate</button>
      <button class="btn danger" onclick={() => dash.removeMany([...dash.selection])}>Delete</button>
    </div>
    {#if dash.doc.pages.length > 1}
      <label class="f">
        <span>Move to page</span>
        <select onchange={(e) => { const i = Number(e.currentTarget.value); if (i >= 0) dash.moveToPage([...dash.selection], i); }}>
          <option value="-1">Choose a page</option>
          {#each dash.doc.pages as p, i (p.id)}{#if i !== dash.page}<option value={i}>{p.name}</option>{/if}{/each}
        </select>
      </label>
    {/if}
  </fieldset>
</div>

<style>
  .gp {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .n {
    margin: 0;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .n b {
    color: var(--ink);
  }
  fieldset {
    border: 0;
    border-top: 1px solid var(--grid);
    margin: 0;
    padding: 8px 0 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  legend {
    font-size: var(--fs-xs);
    font-weight: 600;
    color: var(--ink-2);
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 0 6px 0 0;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 4px;
  }
  .row {
    display: flex;
    gap: 4px;
  }
  .row .btn {
    flex: 1;
  }
  .btn {
    all: unset;
    cursor: pointer;
    text-align: center;
    font-size: var(--fs-sm);
    padding: 4px 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--ink);
  }
  .btn:hover {
    background: var(--surface-hover);
  }
  .btn.danger {
    color: var(--status-critical);
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  select {
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 4px 6px;
    font: inherit;
  }
</style>
