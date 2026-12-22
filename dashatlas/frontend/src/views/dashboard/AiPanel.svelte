<!--
  Assistant panel: ask in plain words ("add the field oil rate by run next to the map"). The
  engine's AI provider edits a copy of the dashboard through validated canvas operations, in the
  order reuse an app's visual, else a library plot, else a custom plot; the result lands here as
  ONE undo step (Ctrl+Z takes the whole answer back). Each answer lists the operations it ran.
-->
<script lang="ts">
  import { data } from '$lib/data/store.svelte';
  import { call } from '$lib/api/client';
  import { dash, type DashDoc } from '$lib/dash/model.svelte';
  import IconButton from '$lib/ui/IconButton.svelte';
  import Icon from '$lib/ui/Icon.svelte';

  let { onclose }: { onclose: () => void } = $props();

  interface Op { op: string; summary: string }
  interface Msg { who: 'me' | 'ai' | 'err'; text: string; ops?: Op[] }
  interface Status { enabled: boolean; label: string | null; hint: string | null; error: string | null }

  let status = $state<Status | null>(null);
  let msgs = $state<Msg[]>([]);
  let text = $state('');
  let busy = $state(false);
  let list = $state<HTMLElement>();

  const SUGGEST = [
    'Add a heading and a KPI band for the wells',
    'Show oil rate per well over time',
    'Put the map next to the rates and tidy the page',
    'Use the ember theme',
  ];

  $effect(() => {
    call<Status>('ai_status', {}, { track: false }).then((s) => (status = s), (e) => (status = { enabled: false, label: null, hint: String(e?.message ?? e), error: null }));
  });

  async function ask(q: string) {
    q = q.trim();
    if (!q || busy) return;
    msgs = [...msgs, { who: 'me', text: q }];
    text = '';
    busy = true;
    scroll();
    try {
      const r = await call<{ doc: DashDoc; ops: Op[]; reply: string; page: number }>('ai_ask', { prompt: q, doc: dash.snapshot(), page: dash.page });
      const changes = r.ops.filter((o) => !READS.has(o.op));
      if (changes.length) {
        // sources the answer uses were opened by the engine: load their dataset list before the tiles draw
        if ((r.doc.sources?.length ?? 0) > (dash.doc.sources?.length ?? 0) || r.doc.sources?.some((s) => !dash.doc.sources?.some((o) => o.app === s.app && o.sample === s.sample && o.path === s.path))) await data.refresh();
        dash.replace(r.doc);
        if (r.page !== dash.page && r.page < dash.doc.pages.length) dash.page = r.page;
        dash.dirty = true;
      }
      msgs = [...msgs, { who: 'ai', text: r.reply || (changes.length ? 'Done.' : 'Nothing changed.'), ops: changes }];
    } catch (e) {
      msgs = [...msgs, { who: 'err', text: (e as Error).message }];
    } finally {
      busy = false;
      scroll();
    }
  }
  const READS = new Set(['find', 'list_app_visuals', 'list_app_sources', 'list_datasets', 'describe_dataset', 'list_plots', 'describe_plot', 'validate', 'spec_help', 'get_dashboard', 'summary']);

  function scroll() {
    queueMicrotask(() => list?.scrollTo({ top: list.scrollHeight }));
  }
  function reset() {
    msgs = [];
    void call('ai_reset', {}, { track: false });
  }
</script>

<aside class="ai" aria-label="Assistant" data-ai-panel>
  <div class="h">
    <b>Assistant</b>
    <span class="who">{status?.label ?? ''}</span>
    <IconButton icon="refresh" size="sm" label="New conversation" onclick={reset} />
    <IconButton icon="x" size="sm" label="Close" onclick={onclose} />
  </div>
  <div class="msgs" bind:this={list}>
    {#if status && !status.enabled}
      <p class="off">The assistant is off. {status.error ?? status.hint}</p>
    {:else if !msgs.length}
      <p class="intro">Ask for a change in plain words. Visuals from your apps come first, then library plots, then custom plots. Ctrl+Z undoes a whole answer.</p>
      <div class="sug">
        {#each SUGGEST as s (s)}<button onclick={() => ask(s)}>{s}</button>{/each}
      </div>
    {/if}
    {#each msgs as m, i (i)}
      <div class="m {m.who}" data-ai-msg={m.who}>
        <p>{m.text}</p>
        {#if m.ops?.length}
          <ul class="ops">
            {#each m.ops as o, k (k)}<li title={o.op}>{o.summary}</li>{/each}
          </ul>
        {/if}
      </div>
    {/each}
    {#if busy}<div class="m ai busy"><Icon name="sparkle" size={14} /> Working…</div>{/if}
  </div>
  <form class="ask" onsubmit={(e) => (e.preventDefault(), ask(text))}>
    <textarea rows="2" placeholder="Add the field water cut by run under the map" bind:value={text} disabled={busy || !status?.enabled}
      onkeydown={(e) => e.key === 'Enter' && !e.shiftKey && (e.preventDefault(), ask(text))} data-ai-input></textarea>
    <button type="submit" disabled={busy || !text.trim() || !status?.enabled} aria-label="Send"><Icon name="send" size={14} /></button>
  </form>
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
    gap: 6px;
    height: 38px;
    padding: 0 8px 0 14px;
    border-bottom: 1px solid var(--grid);
    font-size: var(--fs-sm);
  }
  .who {
    flex: 1;
    color: var(--ink-3);
    font-size: var(--fs-xs);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .msgs {
    flex: 1;
    overflow: auto;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    font-size: var(--fs-sm);
  }
  .intro,
  .off {
    margin: 0;
    color: var(--ink-2);
    line-height: 1.5;
  }
  .sug {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .sug button {
    text-align: left;
    border: 1px solid var(--border);
    background: var(--surface-2);
    border-radius: var(--radius-sm);
    padding: 6px 9px;
    color: var(--ink);
    font: inherit;
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .sug button:hover {
    border-color: var(--accent);
  }
  .m p {
    margin: 0;
    line-height: 1.45;
    white-space: pre-wrap;
  }
  .m.me {
    align-self: flex-end;
    background: var(--accent-soft, var(--surface-2));
    border-radius: 10px 10px 2px 10px;
    padding: 7px 10px;
    max-width: 88%;
  }
  .m.err p {
    color: var(--critical, #c0392b);
  }
  .m.busy {
    color: var(--ink-3);
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .ops {
    list-style: none;
    margin: 6px 0 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .ops li {
    font-size: var(--fs-xs);
    color: var(--ink-2);
    background: var(--surface-2);
    border: 1px solid var(--grid);
    border-radius: 999px;
    padding: 1px 8px;
  }
  .ask {
    display: flex;
    gap: 6px;
    padding: 10px;
    border-top: 1px solid var(--grid);
  }
  .ask textarea {
    flex: 1;
    resize: none;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    padding: 6px 8px;
    font: inherit;
    font-size: var(--fs-sm);
  }
  .ask button {
    width: 34px;
    border: 0;
    border-radius: var(--radius-sm);
    background: var(--accent);
    color: var(--on-accent);
    cursor: pointer;
    display: grid;
    place-items: center;
  }
  .ask button:disabled {
    opacity: 0.4;
    cursor: default;
  }
</style>
