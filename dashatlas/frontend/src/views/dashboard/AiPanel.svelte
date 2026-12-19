<!--
  Assistant panel: ask in plain words ("add a decline curve for the B wells next to the map"),
  the engine's AI provider edits the dashboard through validated canvas operations and the
  result lands here as one undo step.
-->
<script lang="ts">
  import IconButton from '$lib/ui/IconButton.svelte';
  let { onclose }: { onclose: () => void } = $props();
</script>

<aside class="ai" aria-label="Assistant">
  <div class="h"><b>Assistant</b><IconButton icon="x" size="sm" label="Close" onclick={onclose} /></div>
</aside>

<style>
  .ai {
    border-left: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .h {
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 38px;
    padding: 0 8px 0 14px;
    border-bottom: 1px solid var(--grid);
    font-size: var(--fs-sm);
  }
</style>
