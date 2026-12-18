<!--
  A small "i" whose explanation shows on hover / focus: for the help sentences that used to sit
  under controls (the control keeps its label; the explanation is one hover away).

    <h4>Filter <Info text="Click toggles a zone; Alt-click keeps only that zone." /></h4>
-->
<script lang="ts">
  import Icon from './Icon.svelte';

  let { text, size = 12 }: { text: string; size?: number } = $props();
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
<span class="info" title={text} aria-label={text} role="note" tabindex="0"><Icon name="info" {size} /></span>

<style>
  .info {
    display: inline-flex;
    vertical-align: -2px;
    margin-left: 3px;
    color: var(--ink-3);
    cursor: help;
    border-radius: 50%;
  }
  .info:hover,
  .info:focus-visible {
    color: var(--ink-2);
    outline: none;
  }
  .info:focus-visible {
    box-shadow: var(--focus-ring);
  }
</style>
