<!--
  Square icon-only button; `label` is required (used for aria-label and the title tooltip).
  <IconButton icon="table" label="Show as table" pressed={showTable} onclick={...} />
-->
<script lang="ts">
  import type { HTMLButtonAttributes } from 'svelte/elements';
  import Icon, { type IconName } from './Icon.svelte';

  interface Props extends HTMLButtonAttributes {
    icon: IconName;
    label: string;
    /** toggle state (sets aria-pressed and the active look) */
    pressed?: boolean;
    size?: 'sm' | 'md';
  }
  let { icon, label, pressed, size = 'md', type = 'button', class: cls = '', ...rest }: Props = $props();
</script>

<button
  {type}
  class="ibtn {size} {cls}"
  class:on={pressed}
  aria-label={label}
  title={label}
  aria-pressed={pressed === undefined ? undefined : pressed}
  {...rest}
>
  <Icon name={icon} size={size === 'sm' ? 14 : 16} />
</button>

<style>
  .ibtn {
    display: inline-grid;
    place-items: center;
    width: var(--control-h);
    height: var(--control-h);
    padding: 0;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    flex: none;
  }
  .ibtn.sm {
    width: 24px;
    height: 24px;
  }
  .ibtn:hover:not(:disabled) {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .ibtn.on {
    background: var(--accent-wash);
    color: var(--accent-ink);
  }
  .ibtn:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .ibtn:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
