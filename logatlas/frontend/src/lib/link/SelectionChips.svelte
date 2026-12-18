<!--
  Filter-bar chips for the markings the user made part of the filter ("Keep only" / "Exclude"
  in the marking bar): what each rule says, with a button that removes it.
-->
<script lang="ts">
  import { filter } from '$lib/state/filter.svelte';
  import { marking } from '$lib/state/marking.svelte';
  import Icon from '$lib/ui/Icon.svelte';

  function remove(i: number) {
    filter.selections = filter.selections.filter((_, k) => k !== i);
    marking.previewRule = null;
  }
</script>

{#each filter.selections as rule, i (i)}
  {@const text = rule.label || 'a selection'}
  <span class="rule" role="note" onmouseenter={() => (marking.previewRule = rule)} onmouseleave={() => (marking.previewRule = null)} title="{rule.mode === 'keep' ? 'Only the samples in' : 'Without the samples in'}: {text} (made from a marking)">
    <span class="pre">{rule.mode === 'keep' ? 'Only' : 'Without'}</span>
    <span class="txt">{text}</span>
    <button type="button" aria-label="Remove this rule: {rule.mode === 'keep' ? 'only' : 'without'} {text}" onclick={() => remove(i)}>
      <Icon name="x" size={12} />
    </button>
  </span>
{/each}

<style>
  .rule {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 4px 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    max-width: 340px;
    min-width: 0;
  }
  .pre {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    flex: none;
  }
  .txt {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--mark-wash);
    font-size: var(--fs-sm);
  }
  button {
    display: grid;
    place-items: center;
    width: 20px;
    height: 20px;
    border: 0;
    border-radius: var(--radius-xs);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    flex: none;
  }
  button:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
</style>
