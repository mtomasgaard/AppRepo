<!--
  "Realisations…": a small popover to simulate a set of n realisations of the current job
  (summaries mean / std / P10 / P50 / P90, or facies probabilities; the first `keep` stored).
-->
<script lang="ts">
  import { keepInViewport } from '$lib/ui/popover';
  import Button from '$lib/ui/Button.svelte';
  import NumberField from '$lib/ui/NumberField.svelte';
  import { cleanName } from './store.svelte';

  interface Props {
    disabled: boolean;
    defaultName: string;
    kind: 'continuous' | 'facies';
    onrun: (o: { name: string; n: number; keep: number }) => void;
  }
  let { disabled, defaultName, kind, onrun }: Props = $props();

  let open = $state(false);
  let name = $state('');
  let n = $state<number | null>(20);
  let keep = $state<number | null>(0);
  let root = $state<HTMLElement>();

  function toggle() {
    open = !open;
    if (open && !name) name = defaultName;
  }
  function go(e: SubmitEvent) {
    e.preventDefault();
    const nm = cleanName(name);
    if (!nm || !n) return;
    open = false;
    onrun({ name: nm, n: Math.max(2, Math.round(n)), keep: Math.max(0, Math.round(keep ?? 0)) });
  }
  function outside(e: PointerEvent) {
    if (open && root && !root.contains(e.target as Node)) open = false;
  }
</script>

<svelte:window onpointerdown={outside} />

<div class="rm" bind:this={root}>
  <Button size="md" {disabled} onclick={toggle} aria-expanded={open}>Realisations…</Button>
  {#if open}
    <form class="pop" onsubmit={go} use:keepInViewport>
      <div class="t">Simulate a realisation set</div>
      <label class="f"><span>Set name</span><input class="text" bind:value={name} spellcheck="false" /></label>
      <div class="row">
        <NumberField label="Realisations" bind:value={n} min={2} max={500} step={1} width="64px" />
        <NumberField label="Store first" bind:value={keep} min={0} max={50} step={1} width="56px" />
      </div>
      <p class="hint">
        Realisation r uses the same seed with index r. Summaries are written as grid properties:
        {kind === 'facies' ? 'the probability of each facies and the most probable facies' : 'mean, std, P10, P50 and P90 (P10 = 10 % of realisations lower, the low case; cell-wise summaries, not realisations)'}.
        About 0.1 s per realisation on a 270 000-cell zone.
      </p>
      <div class="act">
        <Button size="sm" variant="ghost" onclick={() => (open = false)}>Cancel</Button>
        <Button size="sm" variant="primary" type="submit" disabled={!cleanName(name) || !n}>Simulate</Button>
      </div>
    </form>
  {/if}
</div>

<style>
  .rm {
    position: relative;
  }
  .pop {
    position: absolute;
    right: 0;
    top: calc(100% + 6px);
    z-index: 30;
    width: 300px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .t {
    font-weight: 600;
  }
  .f {
    display: flex;
    flex-direction: column;
    gap: 3px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .text {
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-xs);
    background: var(--surface);
    color: var(--ink);
    padding: 0 8px;
    font-family: var(--font-mono);
    font-size: var(--fs-sm);
  }
  .text:focus-visible {
    outline: none;
    box-shadow: var(--focus-ring);
  }
  .row {
    display: flex;
    gap: 12px;
  }
  .hint {
    margin: 0;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    line-height: 1.4;
  }
  .act {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }
</style>
