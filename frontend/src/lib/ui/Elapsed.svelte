<!--
  Seconds since `active` became true, shown once they pass PERF.elapsedAfterMs (a long job must
  not look frozen). One text change per second; nothing animates.
  <span>Updating…<Elapsed active={q.loading} /></span>
-->
<script lang="ts">
  import { PERF } from '$lib/perf';
  let { active }: { active: boolean } = $props();
  let elapsed = $state(0);
  $effect(() => {
    if (!active) return;
    const t0 = performance.now();
    elapsed = 0;
    const timer = setInterval(() => (elapsed = performance.now() - t0), 1000);
    return () => clearInterval(timer);
  });
</script>

{#if active && elapsed >= PERF.elapsedAfterMs}<span class="num"> {Math.round(elapsed / 1000)} s</span>{/if}
