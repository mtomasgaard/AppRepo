<!--
  A model parameter: label, optional source badge, number field and slider. The slider reports
  every movement (the preview follows the thumb, debounced by the query); the field commits on
  Enter / blur and may go beyond the slider's range.
-->
<script lang="ts">
  import NumberField from '$lib/ui/NumberField.svelte';

  interface Props {
    label: string;
    value: number;
    min: number;
    max: number;
    step: number;
    unit?: string;
    /** 'data' | 'default' | 'edited' badge */
    badge?: 'data' | 'default' | 'edited' | null;
    badgeTitle?: string;
    /** slider on a square-root scale (long ranges: fine control near 0) */
    sqrt?: boolean;
    disabled?: boolean;
    onchange: (v: number) => void;
  }
  let { label, value, min, max, step, unit, badge = null, badgeTitle, sqrt = false, disabled = false, onchange }: Props = $props();

  const span = $derived(max - min || 1);
  const toPos = (v: number) => (sqrt ? Math.sqrt(Math.max(0, (v - min) / span)) : (v - min) / span);
  const fromPos = (p: number) => min + (sqrt ? p * p : p) * span;
  const pos = $derived(Math.min(1, Math.max(0, toPos(value))));
  const shown = $derived(Number.isFinite(value) ? Number(value.toPrecision(5)) : null);

  function snap(v: number) {
    const s = Math.round(v / step) * step;
    return Number(s.toFixed(6));
  }
</script>

<div class="sl" class:disabled>
  <div class="top">
    <span class="name">{label}</span>
    {#if badge}<span class="badge {badge}" title={badgeTitle}>{badge}</span>{/if}
    <span class="field">
      <NumberField {label} hideLabel value={shown} {unit} width="86px" onchange={(v) => v != null && onchange(v)} />
    </span>
  </div>
  <input
    type="range"
    min="0"
    max="1000"
    step="1"
    value={Math.round(pos * 1000)}
    {disabled}
    aria-label="{label} slider"
    aria-valuetext="{shown}{unit ? ' ' + unit : ''}"
    style:--pct="{pos * 100}%"
    oninput={(e) => onchange(snap(fromPos(Number((e.currentTarget as HTMLInputElement).value) / 1000)))}
  />
</div>

<style>
  .sl {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }
  .disabled {
    opacity: 0.55;
  }
  .top {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .name {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .field {
    margin-left: auto;
  }
  .badge {
    font-size: 10px;
    line-height: 14px;
    padding: 0 5px;
    border-radius: 7px;
    border: 1px solid var(--border-strong);
    color: var(--ink-2);
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }
  .badge.data {
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .badge.edited {
    background: var(--surface-2);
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
