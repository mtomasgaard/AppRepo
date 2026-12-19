<!--
  Native select, styled. Options are strings or { value, label }.
  <Select label="Curve" bind:value={curve} options={['PHIT', 'VSH']} />
  <Select label="Colour by" hideLabel bind:value={by} options={[{ value: 'zone', label: 'Zone' }]} />
-->
<script lang="ts" generics="T extends string | number">
  import Icon from './Icon.svelte';

  type Opt = T | { value: T; label: string; disabled?: boolean };
  interface Props {
    label: string;
    value: T;
    options: readonly Opt[];
    /** keep the label for screen readers only */
    hideLabel?: boolean;
    disabled?: boolean;
    width?: string;
    onchange?: (value: T) => void;
  }
  let { label, value = $bindable(), options, hideLabel = false, disabled = false, width, onchange }: Props =
    $props();

  const norm = $derived(
    options.map((o) => (typeof o === 'object' ? o : { value: o, label: String(o), disabled: false })),
  );
  const id = `sel-${Math.random().toString(36).slice(2, 9)}`;

  function change(e: Event) {
    const idx = (e.currentTarget as HTMLSelectElement).selectedIndex;
    value = norm[idx].value;
    onchange?.(value);
  }
</script>

<div class="field" style:width>
  <label for={id} class:sr-only={hideLabel}>{label}</label>
  <div class="wrap">
    <select {id} {disabled} onchange={change}>
      {#each norm as o (o.value)}
        <option value={String(o.value)} selected={o.value === value} disabled={o.disabled}>{o.label}</option>
      {/each}
    </select>
    <span class="chev"><Icon name="chevronDown" size={14} /></span>
  </div>
</div>

<style>
  .field {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }
  label {
    color: var(--ink-2);
    font-size: var(--fs-sm);
    white-space: nowrap;
  }
  .wrap {
    position: relative;
    flex: 1;
    min-width: 0;
  }
  select {
    appearance: none;
    width: 100%;
    height: var(--control-h);
    padding: 0 28px 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    cursor: pointer;
    text-overflow: ellipsis;
  }
  select:hover:not(:disabled) {
    border-color: var(--axis);
  }
  select:focus-visible {
    box-shadow: var(--focus-ring);
  }
  select:disabled {
    opacity: 0.5;
  }
  .chev {
    position: absolute;
    right: 8px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--ink-2);
    pointer-events: none;
  }
</style>
