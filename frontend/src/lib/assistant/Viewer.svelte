<!--
  A chart larger, or a report. The report is shown in an <iframe sandbox=""> fed with its HTML:
  no scripts, no same origin - never inserted into the page (docs/assistant.md section 9).
-->
<script lang="ts">
  import Icon from '$lib/ui/Icon.svelte';
  import { svgChart } from './svg';

  interface Props {
    title: string;
    svg?: string;
    html?: string | null;
    error?: string | null;
    onclose: () => void;
  }
  let { title, svg, html, error, onclose }: Props = $props();
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onclose()} />

<div class="veil" role="presentation" onpointerdown={(e) => e.target === e.currentTarget && onclose()}>
  <div class="box" class:wide={html !== undefined} role="dialog" aria-label={title} data-assistant-viewer>
    <header>
      <span class="t">{title}</span>
      <button type="button" class="x" aria-label="Close" title="Close" onclick={onclose}><Icon name="x" size={15} /></button>
    </header>
    {#if svg !== undefined}
      <div class="svg" use:svgChart={svg}></div>
    {:else if error}
      <p class="err">{error}</p>
    {:else if html != null}
      <iframe sandbox="" srcdoc={html} {title} data-report-frame></iframe>
    {:else}
      <div class="wait" aria-busy="true"></div>
    {/if}
  </div>
</div>

<style>
  .veil {
    position: fixed;
    inset: 0;
    z-index: 60;
    display: grid;
    place-items: center;
    background: var(--veil);
    padding: 24px;
  }
  .box {
    display: flex;
    flex-direction: column;
    width: min(980px, 100%);
    max-height: 100%;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: var(--shadow-pop);
    overflow: hidden;
  }
  .box.wide {
    height: 100%;
  }
  header {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 8px 6px 14px;
    border-bottom: 1px solid var(--border);
  }
  .t {
    flex: 1;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .x {
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    border: 0;
    border-radius: var(--radius-sm);
    background: none;
    color: var(--ink-2);
    cursor: pointer;
  }
  .x:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .svg {
    padding: 12px;
    overflow: auto;
  }
  .svg :global(svg) {
    display: block;
    width: 100%;
    height: auto;
  }
  iframe {
    flex: 1;
    width: 100%;
    border: 0;
    background: #fff;
  }
  .err {
    padding: 16px;
    color: var(--status-critical);
  }
  .wait {
    height: 200px;
  }
</style>
