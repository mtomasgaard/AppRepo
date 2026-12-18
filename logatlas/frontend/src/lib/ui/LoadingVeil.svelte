<!--
  First-load indicator layered over a positioned container (no data yet).
  For REFETCHES do not use this - fade the previous render instead (Card `stale`).
  <div style="position: relative; height: 300px">
    <LoadingVeil show={q.loading && !q.data} label="Computing variogram" />
  </div>
-->
<script lang="ts">
  import Elapsed from './Elapsed.svelte';
  interface Props {
    show: boolean;
    label?: string;
  }
  let { show, label = 'Loading' }: Props = $props();
</script>

{#if show}
  <div class="veil" role="status" aria-live="polite">
    <span class="spinner" aria-hidden="true"></span>
    <span class="lbl">{label}…<Elapsed active={show} /></span>
  </div>
{/if}

<style>
  .veil {
    position: absolute;
    inset: 0;
    z-index: 5;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    background: var(--veil);
    color: var(--ink-2);
    font-size: var(--fs-sm);
    animation: fade 0.2s 0.15s both;
  }
  .spinner {
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 2px solid var(--grid);
    border-top-color: var(--accent);
    animation: spin 0.8s linear infinite;
  }
  @media (prefers-reduced-motion: reduce) {
    .spinner {
      animation: none;
    }
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  @keyframes fade {
    from {
      opacity: 0;
    }
  }
</style>
