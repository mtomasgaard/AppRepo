<!--
  One entry of the conversation. Everything the model or a tool wrote is TEXT here (no {@html});
  the chart SVG goes through use:svgChart (svg.ts), the report into a sandboxed frame.
-->
<script lang="ts">
  import Icon, { type IconName } from '$lib/ui/Icon.svelte';
  import { assistant, type Item } from './store.svelte';
  import Md from './Md.svelte';
  import CallDetails from './CallDetails.svelte';
  import { svgChart } from './svg';
  import { actionText, DECISION, seconds } from './describe';

  interface Props {
    item: Item;
    onchart: (item: Extract<Item, { k: 'chart' }>) => void;
    onreport: (item: Extract<Item, { k: 'report' }>) => void;
  }
  let { item, onchart, onreport }: Props = $props();
  let open = $state(false);

  const total = (calls: { ms?: number | null }[]) => calls.reduce((s, c) => s + (c.ms ?? 0), 0);
  const failed = (calls: { status?: string }[]) => calls.some((c) => c.status === 'error');
  const running = (calls: { status?: string }[]) => calls.some((c) => !c.status);
  const names = (calls: { tool: string }[]) => [...new Set(calls.map((c) => c.tool))].join(', ');
</script>

{#snippet row(icon: IconName, text: string, extra: string, kind: string, bad = false, busy = false)}
  <button type="button" class="row {kind}" class:bad class:busy aria-expanded={open} onclick={() => (open = !open)}>
    <Icon name={icon} size={13} />
    <span class="rt">{text}</span>
    <span class="rx">{extra}</span>
    <Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} />
  </button>
{/snippet}

{#if item.k === 'user'}
  <div class="user" data-item="user">{item.text}</div>
{:else if item.k === 'text'}
  <div class="answer" class:live={item.live} data-item="text"><Md text={item.text} /></div>
{:else if item.k === 'reads'}
  <div class="act" data-item="reads">
    {@render row('search', names(item.calls), seconds(total(item.calls)), 'read', failed(item.calls), running(item.calls))}
    {#if open}<div class="det">{#each item.calls as c (c.callId)}<CallDetails call={c} />{/each}</div>{/if}
  </div>
{:else if item.k === 'view'}
  <div class="act" data-item="view">
    <div class="vline">
      {@render row('eye', item.actions.map(actionText).join(' · ') || names(item.calls), '', 'view', failed(item.calls))}
      {#if item.undone}
        <span class="undone">undone</span>
      {:else if assistant.canUndo(item)}
        <button type="button" class="undo" data-undo onclick={() => assistant.undo(item)}><Icon name="undo" size={12} />Undo</button>
      {/if}
    </div>
    {#if open}<div class="det">{#each item.calls as c (c.callId)}<CallDetails call={c} />{/each}</div>{/if}
  </div>
{:else if item.k === 'change'}
  {@const st = item.call.status}
  {@const dec = item.decision ?? (st === 'ok' ? 'granted' : null)}
  <div class="act" data-item="change" data-decision={dec ?? ''}>
    {@render row('pencil', item.sentence ?? item.call.summary ?? item.call.tool, dec ? DECISION[dec] : st ? '' : '…', 'change', st === 'error', !st)}
    {#if open}
      <div class="det">
        {#if item.sentence}<p class="sentence">{item.sentence}</p>{/if}
        <CallDetails call={item.call} />
      </div>
    {/if}
  </div>
{:else if item.k === 'question'}
  <div class="act q" data-item="question">
    <Icon name="info" size={13} />
    <span class="rt">{item.question}</span>
    {#if item.answer !== undefined}<span class="ans">{item.answer ?? 'no answer'}</span>{/if}
  </div>
{:else if item.k === 'chart'}
  <figure class="chart" data-item="chart">
    <div class="svg" use:svgChart={item.svg}></div>
    <figcaption>
      <span class="rt" title="{item.provenance.source} · {item.provenance.filter}">{item.title}{item.provenance.n != null ? ` · n = ${item.provenance.n.toLocaleString()}` : ''}</span>
      <button type="button" class="mini" aria-label="Larger" title="Larger" data-chart-expand onclick={() => onchart(item)}><Icon name="expand" size={13} /></button>
    </figcaption>
  </figure>
{:else if item.k === 'report'}
  <div class="report" data-item="report">
    <Icon name="file" size={16} />
    <span class="rt">{item.title}</span>
    <button type="button" class="mini txt" data-report-open onclick={() => onreport(item)}>Open</button>
    <button type="button" class="mini txt" data-report-save disabled={item.saving} onclick={() => assistant.saveReport(item)}><Icon name="download" size={12} />Save</button>
    {#if item.saved}<span class="saved mono" data-report-saved title={item.saved}>{item.saved}</span>{/if}
    {#if item.error}<span class="saved bad">{item.error}</span>{/if}
  </div>
{:else if item.k === 'error'}
  <div class="act" data-item="error">
    {@render row('warning', item.message.split('\n')[0], item.kind, 'err', true)}
    {#if open}
      <div class="det"><pre>{item.message}{item.missing?.length ? '\n\n' + item.missing.join('\n') : ''}</pre></div>
    {/if}
  </div>
{:else if item.k === 'end'}
  <div class="end" data-item="end">{item.status === 'cancelled' ? 'Stopped' : item.status === 'timeout' ? 'Timed out' : 'Ended with an error'}</div>
{/if}

<style>
  .user {
    align-self: flex-end;
    max-width: 88%;
    padding: 6px 10px;
    border-radius: var(--radius) var(--radius) 2px var(--radius);
    background: var(--accent-wash);
    color: var(--ink);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .answer {
    line-height: 1.45;
  }
  .answer.live :global(.md > :last-child)::after {
    content: '▍';
    color: var(--ink-3);
    margin-left: 1px;
  }
  .act {
    font-size: var(--fs-sm);
    color: var(--ink-2);
  }
  .row {
    display: flex;
    align-items: center;
    gap: 6px;
    width: 100%;
    min-width: 0;
    padding: 2px 4px;
    margin: 0 -4px;
    border: 0;
    border-radius: var(--radius-xs);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .row:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .row.bad {
    color: var(--status-critical);
  }
  .row.busy .rt::after {
    content: ' …';
  }
  .rt {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rx {
    flex: none;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .vline {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .vline .row {
    flex: 1;
  }
  .undo {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex: none;
    height: 20px;
    padding: 0 6px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-xs);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .undo:hover {
    background: var(--surface-hover);
  }
  .undone {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .det {
    margin: 2px 0 4px 19px;
  }
  .sentence {
    color: var(--ink);
    margin: 2px 0 4px;
  }
  .q {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .ans {
    flex: none;
    color: var(--ink);
    font-weight: 500;
  }
  .chart {
    margin: 0;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface);
    padding: 6px 6px 2px;
  }
  .svg :global(svg) {
    display: block;
    width: 100%;
    height: auto;
  }
  figcaption {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  .mini {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex: none;
    height: 22px;
    min-width: 22px;
    justify-content: center;
    padding: 0 4px;
    border: 1px solid transparent;
    border-radius: var(--radius-xs);
    background: none;
    color: var(--ink-2);
    font-size: var(--fs-sm);
    cursor: pointer;
  }
  .mini:hover:not(:disabled) {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .mini.txt {
    border-color: var(--border-strong);
    color: var(--ink);
    padding: 0 8px;
  }
  .report {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 8px;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface);
    font-size: var(--fs-sm);
  }
  .report .rt {
    font-weight: 500;
  }
  .saved {
    flex-basis: 100%;
    font-size: var(--fs-xs);
    color: var(--ink-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .saved.bad {
    color: var(--status-critical);
  }
  .end {
    font-size: var(--fs-xs);
    color: var(--ink-2);
  }
  pre {
    margin: 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-family: var(--font-mono);
    font-size: var(--fs-xs);
    color: var(--ink);
  }
</style>
