<!--
  The panel's small settings: the model (only when the backend offers a list), what the assistant
  can do (tools by kind, skills), and the scripted demo switch.
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import Toggle from '$lib/ui/Toggle.svelte';
  import Select from '$lib/ui/Select.svelte';
  import { keepInViewport } from '$lib/ui/popover';
  import { assistant } from './store.svelte';

  let { onclose }: { onclose: () => void } = $props();
  let el = $state<HTMLElement>();

  onMount(() => {
    void assistant.loadSettings();
  });
  const KINDS = [
    { kind: 'read', icon: 'search', label: 'Reads' },
    { kind: 'view', icon: 'eye', label: 'Changes the view' },
    { kind: 'change', icon: 'pencil', label: 'Changes data - asks first' },
  ] as const;
  const demo = $derived(assistant.status?.mode === 'simulated');
  const canList = $derived(assistant.conversation && assistant.status?.backend === 'copilot');
  const model = $derived(assistant.settings?.model ?? assistant.status?.model ?? '');

  function outside(e: PointerEvent) {
    if (el && !el.contains(e.target as Node) && !(e.target as HTMLElement)?.closest?.('[data-assistant-settings]')) onclose();
  }
</script>

<svelte:window onpointerdown={outside} onkeydown={(e) => e.key === 'Escape' && onclose()} />

<div class="pop" bind:this={el} use:keepInViewport role="dialog" aria-label="Assistant settings" data-assistant-settings-pop>
  <Toggle label="Scripted demo (no language model)" checked={demo} onchange={(on) => assistant.demo(on)} />

  {#if assistant.models && assistant.models.length > 1}
    <div class="sec">
      <Select
        label="Model"
        value={model}
        options={[{ value: '', label: 'Default' }, ...assistant.models.map((m) => ({ value: m.id, label: m.name || m.id }))]}
        onchange={(v) => assistant.patch({ model: v || null })}
      />
    </div>
  {:else if canList && !assistant.models}
    <button type="button" class="lnk" onclick={() => assistant.loadModels()}>Models…</button>
  {/if}

  {#if assistant.tools}
    <div class="sec tools">
      {#each KINDS as k (k.kind)}
        {@const list = assistant.tools.tools.filter((t) => t.kind === k.kind)}
        <div class="kind" title={k.label}>
          <Icon name={k.icon} size={13} />
          <span class="names">{#each list as t, i (t.name)}<span class="mono" title={t.description}>{t.name}</span>{i < list.length - 1 ? ' ' : ''}{/each}</span>
        </div>
      {/each}
      <div class="kind" title="Skills">
        <Icon name="file" size={13} />
        <span class="names">{assistant.tools.skills.length} skills</span>
      </div>
    </div>
  {/if}
</div>

<style>
  .pop {
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: 30;
    width: 300px;
    max-width: calc(100vw - 24px);
    overflow-y: auto;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: var(--shadow-pop);
    display: flex;
    flex-direction: column;
    gap: 10px;
    font-size: var(--fs-sm);
  }
  .sec {
    border-top: 1px solid var(--border);
    padding-top: 8px;
  }
  .tools {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .kind {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    color: var(--ink-2);
  }
  .kind :global(svg) {
    margin-top: 2px;
  }
  .names {
    color: var(--ink);
    font-size: var(--fs-xs);
    line-height: 1.6;
  }
  .lnk {
    align-self: flex-start;
    border: 0;
    background: none;
    padding: 0;
    color: var(--accent-ink);
    cursor: pointer;
    font-size: var(--fs-sm);
  }
</style>
