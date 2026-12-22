<!--
  An open approval or question, pinned above the composer (visible however far the conversation
  is scrolled; rebuilt from `pending` after the panel is closed and reopened).

  Approval: nothing can approve by accident - no button has focus when the card appears, no key
  approves (the buttons are not in a form; Enter in the composer cannot send while a turn waits),
  and the buttons ignore clicks for the first moment after the card appears (a click aimed at
  something that was there before lands on nothing).
-->
<script lang="ts">
  import { onMount } from 'svelte';
  import type { Pending } from '$lib/api/types.assistant';
  import Icon from '$lib/ui/Icon.svelte';
  import { assistant } from './store.svelte';

  let { p }: { p: Pending } = $props();
  let armed = $state(false);
  let details = $state(false);
  let text = $state('');
  onMount(() => {
    const t = setTimeout(() => (armed = true), 450);
    return () => clearTimeout(t);
  });
  const decide = (d: 'once' | 'session' | 'deny') => armed && assistant.respond(p.id, d);
  const answer = (a: string | null) => armed && assistant.answer(p.id, a);
</script>

{#if p.kind === 'approval'}
  <div class="card appr" data-approval={p.id} data-tool={p.tool} role="group" aria-label="Approval">
    <div class="hd"><Icon name="pencil" size={14} /><span class="sentence" data-sentence>{p.sentence}</span></div>
    {#if details}<pre data-args>{JSON.stringify(p.args, null, 1)}</pre>{/if}
    <div class="btns">
      <button type="button" class="lnk" aria-expanded={details} onclick={() => (details = !details)}>{details ? 'Hide' : 'Details'}</button>
      <span class="sp"></span>
      <button type="button" class="b" data-decision="deny" disabled={!armed} onclick={() => decide('deny')}>Deny</button>
      {#if p.sessionAllowed}
        <button type="button" class="b" data-decision="session" disabled={!armed} onclick={() => decide('session')}>Allow for this conversation</button>
      {/if}
      <button type="button" class="b pri" data-decision="once" disabled={!armed} onclick={() => decide('once')}>Allow once</button>
    </div>
  </div>
{:else}
  <div class="card ques" data-question={p.id} role="group" aria-label="Question">
    <div class="hd"><Icon name="info" size={14} /><span class="sentence">{p.question}</span></div>
    <div class="btns wrap">
      {#each p.choices as c (c)}
        <button type="button" class="b" data-choice={c} disabled={!armed} onclick={() => answer(c)}>{c}</button>
      {/each}
    </div>
    {#if p.allowFreeform}
      <form class="free" onsubmit={(e) => (e.preventDefault(), text.trim() && answer(text.trim()))}>
        <input bind:value={text} aria-label="Your answer" placeholder="Answer" />
        <button type="submit" class="b" disabled={!armed || !text.trim()}>Send</button>
      </form>
    {/if}
  </div>
{/if}

<style>
  .card {
    border: 1px solid var(--border-strong);
    border-left: 3px solid var(--status-warning);
    border-radius: var(--radius-sm);
    background: var(--surface);
    padding: 8px 10px;
    box-shadow: var(--shadow-pop);
    font-size: var(--fs);
  }
  .ques {
    border-left-color: var(--accent);
  }
  .hd {
    display: flex;
    gap: 8px;
    align-items: flex-start;
  }
  .hd :global(svg) {
    margin-top: 2px;
    color: var(--ink-2);
  }
  .sentence {
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }
  .btns {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    align-items: center;
    gap: 6px;
    margin-top: 8px;
  }
  .btns.wrap {
    justify-content: flex-start;
  }
  .sp {
    flex: 1;
  }
  .b {
    height: 26px;
    padding: 0 10px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-sm);
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
  }
  .b:hover:not(:disabled) {
    background: var(--surface-hover);
  }
  .b.pri {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--on-accent);
  }
  .b:disabled {
    opacity: 0.55;
    cursor: default;
  }
  .lnk {
    border: 0;
    background: none;
    padding: 0;
    color: var(--ink-2);
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .lnk:hover {
    color: var(--ink);
  }
  pre {
    margin: 6px 0 0;
    max-height: 160px;
    overflow: auto;
    padding: 6px 8px;
    background: var(--surface-2);
    border-radius: var(--radius-xs);
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .free {
    display: flex;
    gap: 6px;
    margin-top: 6px;
  }
  .free input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
  }
</style>
