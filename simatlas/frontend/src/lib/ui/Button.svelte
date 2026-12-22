<!--
  <Button onclick={...}>Open</Button>
  <Button variant="primary" icon="folder">Open folder…</Button>
  variants: 'default' (hairline), 'primary' (accent fill), 'ghost' (no border)
-->
<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { HTMLButtonAttributes } from 'svelte/elements';
  import Icon, { type IconName } from './Icon.svelte';

  interface Props extends HTMLButtonAttributes {
    variant?: 'default' | 'primary' | 'ghost';
    size?: 'sm' | 'md';
    icon?: IconName;
    children?: Snippet;
  }
  let { variant = 'default', size = 'md', icon, children, type = 'button', class: cls = '', ...rest }: Props = $props();
</script>

<button {type} class="btn {variant} {size} {cls}" {...rest}>
  {#if icon}<Icon name={icon} size={size === 'sm' ? 14 : 15} />{/if}
  {#if children}<span>{@render children()}</span>{/if}
</button>

<style>
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    height: var(--control-h);
    padding: 0 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-strong);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs);
    font-weight: 500;
    white-space: nowrap;
    cursor: pointer;
    transition: background 0.12s, border-color 0.12s;
  }
  .btn.sm {
    height: 24px;
    padding: 0 8px;
    font-size: var(--fs-sm);
  }
  .btn:hover:not(:disabled) {
    background: var(--surface-hover);
  }
  .btn:active:not(:disabled) {
    background: var(--surface-active);
  }
  .btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }
  .btn.primary:hover:not(:disabled) {
    background: var(--accent);
    filter: brightness(1.08);
  }
  .btn.ghost {
    border-color: transparent;
    background: transparent;
    color: var(--ink-2);
  }
  .btn.ghost:hover:not(:disabled) {
    color: var(--ink);
    background: var(--surface-hover);
  }
  .btn:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .btn:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
