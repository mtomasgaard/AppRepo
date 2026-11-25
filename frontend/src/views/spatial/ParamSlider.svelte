<!--
  A model parameter: number field + slider (0..max). The slider reports every movement so the
  model curve follows the thumb; the field commits on Enter / blur.
-->
<script lang="ts">
  import NumberField from '$lib/ui/NumberField.svelte';
  import { roundTo } from './model';

  interface Props {
    label: string;
    value: number;
    max: number;
    step: number;
    unit?: string;
    detail?: string;
    onchange: (v: number) => void;
  }
  let { label, value, max, step, unit, detail, onchange }: Props = $props();

  // round to a hundredth of the slider step first so fit residue like 4e-17 reads as 0
  const shown = $derived(Number.isFinite(value) ? Number(roundTo(value, step / 100).toPrecision(4)) : null);
  const pct = $derived(max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0);
</script>

<div class="ps">
  <div class="top">
    <NumberField {label} value={shown} min={0} {unit} width="104px" onchange={(v) => v != null && onchange(v)} />
  </div>
  <input
    type="range"
    min="0"
    {max}
    {step}
    value={value}
    aria-label="{label} slider"
    style:--pct="{pct}%"
    oninput={(e) => onchange(roundTo(Number((e.currentTarget as HTMLInputElement).value), step))}
  />
  {#if detail}<div class="detail">{detail}</div>{/if}
</div>

<style>
  .ps {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .top :global(.nf) {
    width: 100%;
    justify-content: space-between;
  }
  .detail {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  input[type='range'] {
    -webkit-appearance: none;
    appearance: none;
    width: 100%;
    height: 18px;
    background: transparent;
    margin: 0;
    cursor: pointer;
  }
  input[type='range']::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(to right, var(--accent) 0 var(--pct), var(--surface-2) var(--pct) 100%);
    border: 1px solid var(--border);
  }
  input[type='range']::-webkit-slider-thumb {
    -webkit-appearance: none;
    appearance: none;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: var(--surface);
    border: 2px solid var(--accent);
    margin-top: -6px;
  }
  input[type='range']:focus-visible {
    outline: none;
  }
  input[type='range']:focus-visible::-webkit-slider-thumb {
    box-shadow: var(--focus-ring);
  }
</style>
