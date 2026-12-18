<!--
  Small form for creating / editing a manual exclude-interval of one well: MD from/to,
  scope (all curves or chosen curves), reason with one-click suggestions. Saving goes through
  `quality` (backend, saved beside the project), after which every analysis refetches.
-->
<script lang="ts">
  import type { Exclusion } from '$lib/api/types.quality';
  import { quality } from '$lib/state/quality.svelte';
  import Button from '$lib/ui/Button.svelte';
  import ErrorNotice from '$lib/ui/ErrorNotice.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import MultiSelect from '$lib/ui/MultiSelect.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import Segmented from '$lib/ui/Segmented.svelte';
  import { untrack } from 'svelte';

  interface Props {
    well: string;
    initial: Exclusion;
    /** index in quality.exclusions when editing an existing one */
    index: number | null;
    /** curves the well carries (scope choices) */
    curves: string[];
    onclose: () => void;
    /** the interval as typed, so the plot can draw it while the form is open (UX-15) */
    onpreview?: (mdMin: number | null, mdMax: number | null) => void;
  }
  let { well, initial, index, curves, onclose, onpreview }: Props = $props();

  const SUGGESTIONS = ['High-angle section', 'Bad hole', 'Tool failure', 'Uncertain position', 'Washout', 'Casing / cement'];

  let mdMin = $state<number | null>(untrack(() => round(initial.mdMin)));
  let mdMax = $state<number | null>(untrack(() => round(initial.mdMax)));
  let scope = $state<'all' | 'some'>(untrack(() => (initial.curves.length ? 'some' : 'all')));
  let chosen = $state<string[]>(untrack(() => [...initial.curves]));
  let reason = $state(untrack(() => initial.reason));

  $effect(() => {
    onpreview?.(mdMin, mdMax);
  });

  function round(v: number) {
    return Math.round(v * 10) / 10;
  }
  const valid = $derived(
    mdMin != null && mdMax != null && mdMax > mdMin && (scope === 'all' || chosen.length > 0),
  );

  async function apply() {
    if (!valid) return;
    const ex: Exclusion = {
      well,
      mdMin: mdMin!,
      mdMax: mdMax!,
      reason: reason.trim(),
      curves: scope === 'all' ? [] : [...chosen],
    };
    const list = [...quality.exclusions];
    if (index !== null) list[index] = ex;
    else list.push(ex);
    if (await quality.setExclusions(list)) onclose();
  }
  async function remove() {
    if (index === null) return;
    if (await quality.removeExclusion(index)) onclose();
  }
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onclose()} />

<div class="form" role="dialog" aria-label={index === null ? 'Exclude interval' : 'Edit exclusion'}>
  <div class="head">
    <strong>{index === null ? 'Exclude interval' : 'Edit exclusion'}</strong>
    <span class="muted">{well}</span>
    <IconButton icon="x" size="sm" label="Close" onclick={onclose} />
  </div>
  <div class="row">
    <NumberField label="MD from" bind:value={mdMin} unit="m" width="96px" />
    <NumberField label="to" bind:value={mdMax} unit="m" width="96px" />
  </div>
  <div class="row">
    <Segmented
      label="Scope"
      hideLabel={false}
      size="sm"
      bind:value={scope}
      options={[
        { value: 'all', label: 'All curves' },
        { value: 'some', label: 'Chosen curves' },
      ]}
    />
    {#if scope === 'some'}
      <MultiSelect
        label="Curves"
        noun="curves"
        items={curves.map((c) => ({ value: c }))}
        value={chosen}
        width="140px"
        onchange={(v) => (chosen = v)}
      />
    {/if}
  </div>
  <label class="reason">
    <span>Reason</span>
    <input type="text" bind:value={reason} placeholder="Why these samples should not be used" />
  </label>
  <div class="chips">
    {#each SUGGESTIONS as s (s)}
      <button type="button" class="chip" class:on={reason === s} onclick={() => (reason = s)}>{s}</button>
    {/each}
  </div>
  <p class="note muted">
    {scope === 'all'
      ? 'Every sample in the interval is left out of all analyses and maps.'
      : 'Only the chosen curves are blanked in the interval; other curves stay in use.'}
    Saved with the project.
  </p>
  {#if quality.error}<ErrorNotice error={quality.error} compact />{/if}
  <div class="foot">
    {#if index !== null}
      <Button size="sm" variant="ghost" icon="x" onclick={remove} disabled={quality.saving}>Remove exclusion</Button>
    {/if}
    <span class="grow"></span>
    <Button size="sm" onclick={onclose}>Cancel</Button>
    <Button size="sm" variant="primary" onclick={apply} disabled={!valid || quality.saving}>
      {quality.saving ? 'Saving…' : 'Apply'}
    </Button>
  </div>
</div>

<style>
  .form {
    width: 360px;
    padding: 12px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .head .muted {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-sm);
  }
  .row {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .reason {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .reason span {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .reason input {
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .chip {
    padding: 2px 8px;
    border: 1px solid var(--border-strong);
    border-radius: 999px;
    background: transparent;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .chip:hover {
    color: var(--ink);
  }
  .chip.on {
    border-color: var(--accent);
    background: var(--accent-wash);
    color: var(--accent-ink);
  }
  .note {
    font-size: var(--fs-xs);
  }
  .foot {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .grow {
    flex: 1;
  }
</style>
