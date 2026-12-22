<!--
  Segmented control (single choice among 2-5 options).
  <Segmented label="Depth" bind:value={depthRef} options={[{ value: 'md', label: 'MD' }, { value: 'tvdss', label: 'TVDSS' }]} />
  Options may carry an `icon` instead of / in addition to the label.
-->
<script lang="ts" generics="T extends string | number">
  import Icon, { type IconName } from './Icon.svelte';

  type Opt = { value: T; label: string; icon?: IconName; iconOnly?: boolean; title?: string };
  interface Props {
    label: string;
    value: T;
    options: readonly Opt[];
    hideLabel?: boolean;
    size?: 'sm' | 'md';
    onchange?: (value: T) => void;
  }
  let { label, value = $bindable(), options, hideLabel = true, size = 'md', onchange }: Props = $props();

  function pick(v: T) {
    value = v;
    onchange?.(v);
  }
  function key(e: KeyboardEvent) {
    const i = options.findIndex((o) => o.value === value);
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = options[(i + step + options.length) % options.length];
    pick(next.value);
    ((e.currentTarget as HTMLElement).querySelector(`[data-v="${String(next.value)}"]`) as HTMLElement)?.focus();
  }
</script>

<div class="seg-field">
  {#if !hideLabel}<span class="lbl">{label}</span>{/if}
  <div class="seg {size}" role="radiogroup" aria-label={label} tabindex="-1" onkeydown={key}>
    {#each options as o (o.value)}
      <button
        type="button"
        role="radio"
        data-v={String(o.value)}
        aria-checked={o.value === value}
        tabindex={o.value === value ? 0 : -1}
        class:on={o.value === value}
        title={o.title ?? (o.iconOnly ? o.label : undefined)}
        aria-label={o.iconOnly ? o.label : undefined}
        onclick={() => pick(o.value)}
      >
        {#if o.icon}<Icon name={o.icon} size={14} />{/if}
        {#if !o.iconOnly}<span>{o.label}</span>{/if}
      </button>
    {/each}
  </div>
</div>

<style>
  .seg-field {
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }
  .lbl {
    color: var(--ink-2);
    font-size: var(--fs-sm);
  }
  .seg {
    display: inline-flex;
    padding: 2px;
    gap: 2px;
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
  }
  button {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: calc(var(--control-h) - 6px);
    padding: 0 10px;
    border: 0;
    border-radius: 4px;
    background: transparent;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
  }
  .sm button {
    height: 20px;
    padding: 0 8px;
  }
  button:hover:not(.on) {
    color: var(--ink);
  }
  button.on {
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 0 0 1px var(--border), 0 1px 2px rgba(0, 0, 0, 0.06);
  }
  button:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
