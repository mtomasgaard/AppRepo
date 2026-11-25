<script lang="ts">
  import type { SimQueries } from "./queries.svelte";
  let { q }: { q: SimQueries } = $props();
  void q;
</script>
<div class="view-page">StepFunction</div>
