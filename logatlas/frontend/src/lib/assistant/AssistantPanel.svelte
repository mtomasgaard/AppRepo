<!--
  The assistant panel (right-hand side of the shell). Quiet by design: the backend label, the
  conversation, one line per tool activity (details on click), cards only for what needs the
  user (approval, question), and the composer. docs/assistant.md section 9.
-->
<script lang="ts">
  import { tick } from 'svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Button from '$lib/ui/Button.svelte';
  import { ui } from '$lib/state/ui.svelte';
  import { project } from '$lib/state/project.svelte';
  import { assistant, DEFAULT_W, type Item } from './store.svelte';
  import ItemView from './ItemView.svelte';
  import PendingCard from './PendingCard.svelte';
  import SettingsPopover from './SettingsPopover.svelte';
  import Viewer from './Viewer.svelte';

  interface Props {
    /** lies over the view (narrow window) instead of beside it */
    overlay: boolean;
    width: number;
    onresize: (startWidth: number, e: PointerEvent) => void;
  }
  let { overlay, width, onresize }: Props = $props();

  let text = $state('');
  let input = $state<HTMLTextAreaElement>();
  let log = $state<HTMLElement>();
  let settingsOpen = $state(false);
  let viewer = $state<{ title: string; svg?: string; html?: string | null; error?: string | null } | null>(null);
  let errOpen = $state(false);

  /** at most three starting points that fit the view (the scripted model routes them too) */
  const STARTS: Record<string, string[]> = {
    overview: ['QC my data', 'Average porosity by zone', 'Write a report on porosity'],
    map: ['Explain this view', 'Average porosity by zone', 'QC my data'],
    logs: ['Explain this view', 'QC my data', 'Plot porosity against depth'],
    statistics: ['Explain this view', 'Plot porosity by zone', 'Average porosity by zone'],
    spatial: ['Explain this view', 'How do I fit a variogram?', 'Average porosity by zone'],
    view3d: ['Explain this view', 'Average porosity by zone', 'QC my data'],
    gridqc: ['Explain this view', 'Load the 3D grid', 'QC my data'],
    modeling: ['Explain this view', 'How do I build a porosity model?', 'Model porosity'],
    simready: ['Explain this view', 'How do I export for simulation?', 'Write a report on porosity'],
  };
  const starts = $derived(project.summary ? (STARTS[ui.view] ?? STARTS.overview) : ['What can you do?']);

  async function submit(t = text) {
    if (await assistant.send(t)) {
      text = '';
      if (input) input.style.height = '';
    }
  }
  function keydown(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!assistant.busy) void submit();
    }
  }
  function grow() {
    if (!input) return;
    input.style.height = '';
    input.style.height = Math.min(input.scrollHeight, 160) + 'px';
  }

  // follow the conversation while the user is at its end
  let atEnd = true;
  function onscroll() {
    if (log) atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  }
  $effect(() => {
    void assistant.items.length;
    const last = assistant.items[assistant.items.length - 1];
    if (last?.k === 'text') void last.text.length;
    if (atEnd) void tick().then(() => log && (log.scrollTop = log.scrollHeight));
  });
  $effect(() => {
    if (assistant.open && assistant.conversation) void tick().then(() => input?.focus());
  });

  async function openReport(it: Extract<Item, { k: 'report' }>) {
    viewer = { title: it.title, html: null };
    try {
      const html = await assistant.report(it.reportId);
      if (viewer?.title === it.title) viewer = { title: it.title, html };
    } catch (e) {
      viewer = { title: it.title, error: (e as Error).message };
    }
  }
</script>

<aside class="panel" class:overlay style="width: {width}px" aria-label="Assistant" data-assistant-panel>
  <div
    class="grip"
    role="separator"
    aria-orientation="vertical"
    aria-label="Resize the assistant panel"
    title="Drag to resize · double-click: default width"
    onpointerdown={(e) => onresize(width, e)}
    ondblclick={() => assistant.setWidth(DEFAULT_W)}
  ></div>

  <header>
    <Icon name="assistant" size={15} />
    <span class="label" class:sim={assistant.simulated} data-assistant-label title={assistant.label}>{assistant.label}</span>
    {#if assistant.conversation}
      <IconButton icon="newChat" size="sm" label="New conversation" disabled={!assistant.items.length && !assistant.busy} onclick={() => assistant.reset()} data-assistant-new />
    {/if}
    <span class="anchor">
      <IconButton icon="settings" size="sm" label="Assistant settings" pressed={settingsOpen} onclick={() => (settingsOpen = !settingsOpen)} data-assistant-settings />
      {#if settingsOpen}<SettingsPopover onclose={() => (settingsOpen = false)} />{/if}
    </span>
    <IconButton icon="x" size="sm" label="Close (Ctrl+I)" onclick={() => assistant.toggle(false)} data-assistant-close />
  </header>

  {#if assistant.state === 'unavailable'}
    <div class="missing" data-assistant-missing>
      <ul>
        {#each assistant.status?.missing ?? [] as m (m)}<li>{m}</li>{/each}
        {#if assistant.status?.error}<li>{assistant.status.error}</li>{/if}
      </ul>
      <Button size="sm" icon="assistant" onclick={() => assistant.demo(true)} data-assistant-demo>Try the scripted demo</Button>
    </div>
  {:else}
    <div class="log" bind:this={log} {onscroll} data-assistant-log>
      {#if !assistant.items.length}
        <div class="starts">
          {#each starts as s (s)}
            <button type="button" class="chip" data-start onclick={() => submit(s)} disabled={assistant.busy || assistant.sending}>{s}</button>
          {/each}
        </div>
      {/if}
      {#each assistant.items as it (it.id)}
        <ItemView item={it} onchart={(c) => (viewer = { title: c.title, svg: c.svg })} onreport={openReport} />
      {/each}
      {#if assistant.busy && !assistant.pending.length}<div class="busy" aria-label="Working"><span></span><span></span><span></span></div>{/if}
    </div>

    {#if assistant.pending.length}
      <div class="pending" data-assistant-pending>
        {#each assistant.pending as p (p.id)}<PendingCard {p} />{/each}
      </div>
    {/if}

    {#if assistant.callError}
      <button type="button" class="callerr" onclick={() => (errOpen = !errOpen)} data-assistant-callerror>
        <Icon name="warning" size={12} /><span>{errOpen ? assistant.callError.message : assistant.callError.message.split('\n')[0]}</span>
      </button>
    {/if}

    <form class="composer" onsubmit={(e) => (e.preventDefault(), assistant.busy ? assistant.cancel() : submit())}>
      <textarea
        bind:this={input}
        bind:value={text}
        rows="1"
        placeholder="Ask about the data or the app"
        aria-label="Message to the assistant"
        oninput={grow}
        onkeydown={keydown}
        data-assistant-input
      ></textarea>
      {#if assistant.busy}
        <button type="submit" class="go stop" aria-label="Stop" title="Stop" data-assistant-stop><Icon name="stop" size={14} /></button>
      {:else}
        <button type="submit" class="go" aria-label="Send" title="Send (Enter)" disabled={!text.trim() || assistant.sending} data-assistant-send><Icon name="send" size={15} /></button>
      {/if}
    </form>
  {/if}
</aside>

{#if viewer}
  <Viewer {...viewer} onclose={() => (viewer = null)} />
{/if}

<style>
  .panel {
    position: relative;
    display: flex;
    flex-direction: column;
    min-height: 0;
    height: 100%;
    background: var(--surface);
    border-left: 1px solid var(--border);
    font-size: var(--fs);
  }
  .panel.overlay {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    z-index: 40;
    box-shadow: var(--shadow-pop);
  }
  .grip {
    position: absolute;
    left: -3px;
    top: 0;
    bottom: 0;
    width: 6px;
    cursor: col-resize;
    z-index: 2;
  }
  .grip:hover {
    background: var(--accent-wash);
  }
  header {
    display: flex;
    align-items: center;
    gap: 6px;
    height: 44px;
    flex: none;
    padding: 0 8px 0 12px;
    border-bottom: 1px solid var(--border);
    color: var(--ink-2);
  }
  .label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: var(--fs-sm);
    color: var(--ink);
  }
  .label.sim {
    color: var(--ink-2);
  }
  .anchor {
    position: relative;
  }
  .missing {
    padding: 14px 14px;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
  }
  .missing ul {
    margin: 0;
    padding-left: 16px;
    font-size: var(--fs-sm);
    color: var(--ink-2);
    overflow-wrap: anywhere;
  }
  .missing li + li {
    margin-top: 4px;
  }
  .log {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .starts {
    margin-top: auto;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .chip {
    height: 26px;
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: 13px;
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .chip:hover:not(:disabled) {
    background: var(--surface-hover);
  }
  .busy {
    display: flex;
    gap: 4px;
    padding: 4px 0;
  }
  .busy span {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--ink-2);
    animation: blink 1.2s infinite ease-in-out;
  }
  .busy span:nth-child(2) {
    animation-delay: 0.2s;
  }
  .busy span:nth-child(3) {
    animation-delay: 0.4s;
  }
  @keyframes blink {
    0%,
    80%,
    100% {
      opacity: 0.25;
    }
    40% {
      opacity: 1;
    }
  }
  .pending {
    flex: none;
    max-height: 50%;
    overflow-y: auto;
    padding: 8px 10px 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    border-top: 1px solid var(--border);
  }
  .callerr {
    display: flex;
    gap: 6px;
    align-items: flex-start;
    margin: 6px 12px 0;
    padding: 0;
    border: 0;
    background: none;
    color: var(--status-critical);
    font-size: var(--fs-xs);
    text-align: left;
    cursor: pointer;
    overflow-wrap: anywhere;
  }
  .callerr :global(svg) {
    margin-top: 1px;
  }
  .composer {
    flex: none;
    display: flex;
    align-items: flex-end;
    gap: 6px;
    margin: 8px 10px 10px;
    padding: 4px 4px 4px 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    background: var(--surface);
  }
  .composer:focus-within {
    border-color: var(--accent);
  }
  textarea {
    flex: 1;
    min-width: 0;
    resize: none;
    border: 0;
    outline: none;
    background: none;
    color: var(--ink);
    font: inherit;
    line-height: 20px;
    padding: 4px 0;
    max-height: 160px;
  }
  textarea:focus-visible {
    box-shadow: none; /* the composer's border shows the focus */
  }
  .go {
    display: grid;
    place-items: center;
    flex: none;
    width: 28px;
    height: 28px;
    border: 0;
    border-radius: var(--radius-sm);
    background: var(--accent);
    color: var(--on-accent);
    cursor: pointer;
  }
  .go:disabled {
    background: var(--surface-2);
    color: var(--ink-3);
    cursor: default;
  }
  .go.stop {
    background: var(--ink);
    color: var(--surface);
  }
</style>
