<!--
  Single-value slider with its label and formatted value on one line (the kit only has a
  two-thumb RangeSlider). <Slider label="Vertical exaggeration" min={1} max={10} step={0.5} bind:value={ve} />
-->
<script lang="ts">
  interface Props {
    label: string;
    value: number;
    min: number;
    max: number;
    step?: number;
    format?: (v: number) => string;
    onchange?: (v: number) => void;
  }
  let { label, value = $bindable(), min, max, step = 1, format = String, onchange }: Props = $props();
  const id = `sl-${Math.random().toString(36).slice(2, 9)}`;
  const pct = $derived(max > min ? ((value - min) / (max - min)) * 100 : 0);
</script>

<div class="sl">
  <div class="row">
    <label for={id}>{label}</label>
    <span class="val num">{format(value)}</span>
  </div>
  <input
    {id}
    type="range"
    {min}
    {max}
    {step}
    {value}
    style:--p="{pct}%"
    oninput={(e) => {
      value = Number((e.currentTarget as HTMLInputElement).value);
      onchange?.(value);
    }}
  />
</div>

<style>
  .sl {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .row {
    display: flex;
    justify-content: space-between;
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .val {
    color: var(--ink);
  }
  input {
    width: 100%;
    margin: 0;
    height: 20px;
    background: transparent;
    appearance: none;
    -webkit-appearance: none;
    cursor: pointer;
  }
  input::-webkit-slider-runnable-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(to right, var(--accent) var(--p), var(--grid) var(--p));
  }
  input::-moz-range-track {
    height: 4px;
    border-radius: 2px;
    background: linear-gradient(to right, var(--accent) var(--p), var(--grid) var(--p));
  }
  input::-webkit-slider-thumb {
    -webkit-appearance: none;
    width: 14px;
    height: 14px;
    margin-top: -5px;
    border-radius: 50%;
    background: var(--surface);
    border: 1.5px solid var(--accent);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
  }
  input::-moz-range-thumb {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: var(--surface);
    border: 1.5px solid var(--accent);
  }
  input:focus-visible {
    outline: none;
  }
  input:focus-visible::-webkit-slider-thumb {
    box-shadow: var(--focus-ring);
  }
</style>
