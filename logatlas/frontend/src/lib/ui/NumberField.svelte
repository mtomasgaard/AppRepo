<!--
  Numeric input that commits on blur / Enter (not on every keystroke). Empty -> null.
  <NumberField label="Max" bind:value={cut.max} step={0.01} placeholder="none" unit="v/v" />
-->
<script lang="ts">
  interface Props {
    label: string;
    value: number | null | undefined;
    hideLabel?: boolean;
    min?: number;
    max?: number;
    step?: number | 'any';
    placeholder?: string;
    unit?: string;
    width?: string;
    onchange?: (value: number | null) => void;
  }
  let {
    label,
    value = $bindable(),
    hideLabel = false,
    min,
    max,
    step = 'any',
    placeholder = '',
    unit,
    width = '84px',
    onchange,
  }: Props = $props();

  const id = `num-${Math.random().toString(36).slice(2, 9)}`;
  let text = $state('');
  let editing = false;
  $effect(() => {
    const v = value;
    if (!editing) text = v == null || !Number.isFinite(v) ? '' : String(v);
  });

  function commit() {
    editing = false;
    const t = text.trim();
    let v: number | null = t === '' ? null : Number(t.replace(',', '.'));
    if (v !== null && !Number.isFinite(v)) v = value ?? null;
    if (v !== null && min !== undefined) v = Math.max(min, v);
    if (v !== null && max !== undefined) v = Math.min(max, v);
    text = v === null ? '' : String(v);
    if (v !== (value ?? null)) {
      value = v;
      onchange?.(v);
    }
  }
</script>

<div class="nf">
  <label for={id} class:sr-only={hideLabel}>{label}</label>
  <div class="box" style:width>
    <input
      {id}
      type="text"
      inputmode="decimal"
      {placeholder}
      bind:value={text}
      oninput={() => (editing = true)}
      onblur={commit}
      onkeydown={(e) => {
        if (e.key === 'Enter') commit();
        if (e.key === 'Escape') {
          editing = false;
          text = value == null ? '' : String(value);
        }
      }}
      data-step={step}
    />
    {#if unit}<span class="unit">{unit}</span>{/if}
  </div>
</div>

<style>
  .nf {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  label {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .box {
    display: flex;
    align-items: center;
    height: var(--control-h);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    padding: 0 8px;
    gap: 4px;
  }
  .box:focus-within {
    box-shadow: var(--focus-ring);
  }
  input {
    flex: 1;
    min-width: 0;
    border: 0;
    background: transparent;
    font-variant-numeric: tabular-nums;
    padding: 0;
  }
  input:focus-visible {
    box-shadow: none;
  }
  input::placeholder {
    color: var(--ink-3);
  }
  .unit {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    white-space: nowrap;
  }
</style>
