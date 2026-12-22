<!--
  Two-thumb range slider.  value = [lo, hi]
  <RangeSlider label="TVDSS" min={1500} max={3200} step={1} bind:value={range} format={fmt.depth} />
-->
<script lang="ts">
  interface Props {
    label: string;
    min: number;
    max: number;
    value: [number, number];
    step?: number;
    hideLabel?: boolean;
    /** one line for a bar: the track with its value beside it (the label is for screen readers) */
    inline?: boolean;
    format?: (v: number) => string;
    width?: string;
    onchange?: (value: [number, number]) => void;
  }
  let {
    label,
    min,
    max,
    value = $bindable(),
    step = 1,
    hideLabel = false,
    inline = false,
    format = (v: number) => String(v),
    width = '220px',
    onchange,
  }: Props = $props();

  // a value just outside the range (dates off the step grid) stays on the track
  const pct = (v: number) => (max > min ? Math.max(0, Math.min(100, ((v - min) / (max - min)) * 100)) : 0);
  function setLo(e: Event) {
    const v = Math.min(Number((e.currentTarget as HTMLInputElement).value), value[1]);
    value = [v, value[1]];
    onchange?.(value);
  }
  function setHi(e: Event) {
    const v = Math.max(Number((e.currentTarget as HTMLInputElement).value), value[0]);
    value = [value[0], v];
    onchange?.(value);
  }
</script>

<div class="rs" class:inline style:width={inline ? undefined : width}>
  <div class="head">
    <span class="lbl" class:sr-only={hideLabel || inline}>{label}</span>
    <span class="vals num">{format(value[0])} – {format(value[1])}</span>
  </div>
  <div class="track" style:width={inline ? width : undefined}>
    <div class="fill" style:left="{pct(value[0])}%" style:right="{100 - pct(value[1])}%"></div>
    <input type="range" {min} {max} {step} value={value[0]} oninput={setLo} aria-label="{label} minimum" />
    <input type="range" {min} {max} {step} value={value[1]} oninput={setHi} aria-label="{label} maximum" />
  </div>
</div>

<style>
  .rs {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  /* one line, for bars: the track, then its value */
  .rs.inline {
    flex-direction: row-reverse;
    align-items: center;
    gap: 10px;
    padding-left: 8px;
  }
  .inline .head {
    min-width: 58px;
  }
  .head {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: var(--fs-sm);
  }
  .lbl {
    color: var(--ink-2);
  }
  .vals {
    color: var(--ink);
  }
  .track {
    position: relative;
    height: 16px;
  }
  .track::before {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    top: 7px;
    height: 2px;
    border-radius: 1px;
    background: var(--grid);
  }
  .fill {
    position: absolute;
    top: 7px;
    height: 2px;
    background: var(--accent);
  }
  input {
    position: absolute;
    inset: 0;
    width: 100%;
    margin: 0;
    background: none;
    pointer-events: none;
    appearance: none;
    -webkit-appearance: none;
  }
  input::-webkit-slider-thumb {
    -webkit-appearance: none;
    pointer-events: auto;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: var(--surface);
    border: 2px solid var(--accent);
    cursor: grab;
  }
  input::-moz-range-thumb {
    pointer-events: auto;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--surface);
    border: 2px solid var(--accent);
    cursor: grab;
  }
  input:focus-visible::-webkit-slider-thumb {
    box-shadow: var(--focus-ring);
  }
  input:focus-visible {
    box-shadow: none;
  }
</style>
