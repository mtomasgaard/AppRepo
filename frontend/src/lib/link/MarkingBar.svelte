<!--
  The marking bar: the persistent, quiet status line at the bottom of every view that takes
  part in linked selection (and the header of the plot dock where there is one).

    [^ Plots]  Distribution  Crossplot  Depth   | 1,240 samples in 6 wells marked · 318 m (8.7 %)
               [PHIT 0.25 – 0.36 x] [3 wells x]            Invert  Keep only  Exclude v  Clear

  It says what is marked (state: marking.svelte.ts), lets each brush be removed, and holds the
  only actions that turn a marking into something the analyses use - each can be undone here.
-->
<script lang="ts">
  import { ui } from '$lib/state/ui.svelte';
  import { fmt } from '$lib/charts/fmt';
  import { describeGroup, marking, MAX_EXCLUDE_INTERVALS } from '$lib/state/marking.svelte';
  import { quality } from '$lib/state/quality.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Icon from '$lib/ui/Icon.svelte';
  import { dock, PANELS, type PanelId } from './dock.svelte';

  interface Props {
    /** the view can show the plot dock */
    dockable: boolean;
    /** how many plots fit side by side */
    fit: number;
    /** little room: shorter status text */
    narrow?: boolean;
  }
  let { dockable, fit, narrow = false }: Props = $props();

  const t = $derived(marking.totals);
  const shown = $derived(dock.open ? dock.visible(fit) : []);

  let menu = $state(false);
  let asIntervals = $state(false);
  let reason = $state('');
  let root = $state<HTMLDivElement>();
  function closeMenus() {
    menu = false;
    asIntervals = false;
  }
  function onWindowPointer(e: PointerEvent) {
    if ((menu || asIntervals) && root && !root.contains(e.target as Node)) closeMenus();
  }
  async function confirmIntervals() {
    const ok = await marking.excludeAsIntervals(reason.trim() || `Marked: ${marking.label}`);
    if (ok) {
      reason = '';
      closeMenus();
    }
  }
  /** Escape: closes a menu; else cancels a brush being dragged; else clears the marking (UX-14) */
  function onEscape(e: KeyboardEvent) {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    if (menu || asIntervals) return closeMenus();
    const t = e.target as HTMLElement | null;
    if (t?.closest('input, select, textarea, [role=dialog], [role=menu], [role=listbox]')) return;
    if (marking.cancelLive()) return;
    if (marking.active) marking.clear();
  }
  function pick(id: PanelId) {
    dock.toggle(id, fit);
  }
</script>

<svelte:window onpointerdown={onWindowPointer} onkeydown={onEscape} />

<div class="bar" role="toolbar" aria-label="Marking" bind:this={root}>
  {#if dockable}
    <button type="button" class="plots" class:on={dock.open} aria-expanded={dock.open} onclick={() => (dock.open = !dock.open)}
      title={dock.open ? 'Hide the plots' : 'Show plots under this view: brush them to mark samples here'}>
      <span class="chev" class:up={!dock.open}><Icon name="chevronDown" size={14} /></span>
      <span>Plots</span>
    </button>
    <div class="tabs" role="group" aria-label="Plots shown">
      {#each PANELS.filter((p) => p.id !== 'log' || ui.view !== 'logs') as p (p.id)}
        <button type="button" class="tab" class:on={shown.includes(p.id)} aria-pressed={shown.includes(p.id)} title={p.hint} onclick={() => pick(p.id)}>{p.label}</button>
      {/each}
    </div>
    <span class="vsep"></span>
  {/if}

  <div class="status" class:stale={marking.stale} aria-live="polite">
    {#if marking.active}
      <span class="sw" aria-hidden="true"></span>
      {#if t}
        <span class="count num" title="{fmt.int(t.nMarked)} samples in {fmt.plural(t.nWells, 'well')} marked · {fmt.metres(t.mdMarked)} of hole · {fmt.plural(t.nRuns, 'separate stretch', 'separate stretches')}">
          {#if narrow}
            <strong>{fmt.int(t.nMarked)}</strong> marked in {fmt.plural(t.nWells, 'well')}
          {:else}
            <strong>{fmt.int(t.nMarked)}</strong> {t.nMarked === 1 ? 'sample' : 'samples'} in {fmt.plural(t.nWells, 'well')} marked
            <span class="more">· {fmt.metres(t.mdMarked)} of hole</span>
          {/if}
        </span>
      {:else if marking.error}
        <span class="count">{marking.error.message}</span>
      {:else}
        <span class="count">marking…</span>
      {/if}
      <div class="chips">
        {#if marking.invert}<span class="chip inv">inverted</span>{/if}
        {#each marking.groups as g (g.key)}
          <span class="chip" title={describeGroup(g)}>
            <span class="txt">{describeGroup(g)}</span>
            <button type="button" class="x" aria-label="Remove this brush: {describeGroup(g)}" onclick={() => marking.clearGroup(g.key)}><Icon name="x" size={11} /></button>
          </span>
        {/each}
      </div>
    {:else if marking.lastAction}
      <span class="count done">{marking.lastAction.text}</span>
      <Button size="sm" variant="ghost" icon="refresh" onclick={() => marking.undo()} disabled={marking.busy}>Undo</Button>
    {:else}
      <span class="idle" title="Drag in a plot{dockable ? ', or Shift-click wells / Shift-drag a lasso in this view,' : ''} to mark samples: they are highlighted in every view, and nothing is removed from the analyses until you say so">Nothing marked{#if !narrow}<span class="more"> · drag in a plot{dockable ? ', or Shift-click wells here,' : ''} to mark samples in every view</span>{/if}</span>
    {/if}
  </div>

  {#if marking.notice}<span class="notice" role="alert">{marking.notice}</span>{/if}

  {#if marking.active}
    <div class="actions">
      <Button size="sm" variant="ghost" onclick={() => marking.toggleInvert()} title="Mark everything in the filter that is not marked now">Invert</Button>
      <Button size="sm" onclick={() => marking.keepOnly()} title="Narrow the global filter to the marked samples (can be undone)">Keep only</Button>
      <div class="drop">
        <Button size="sm" aria-haspopup="menu" aria-expanded={menu} onclick={() => { menu = !menu; asIntervals = false; }} title="Take the marked samples out of the analysis">
          Exclude <Icon name="chevronDown" size={12} />
        </Button>
        {#if menu}
          <div class="pop menu" role="menu">
            <button type="button" role="menuitem" onclick={() => { closeMenus(); marking.exclude(); }}>
              <strong>Exclude from the filter</strong>
              <span>A filter rule for this session: shown in the filter bar, removed with one click.</span>
            </button>
            <button type="button" role="menuitem" disabled={!quality.available} onclick={() => { menu = false; asIntervals = true; }}>
              <strong>Exclude as intervals…</strong>
              <span>Manual exclude-intervals with a reason, saved with the project (data quality).</span>
            </button>
          </div>
        {/if}
        {#if asIntervals}
          <div class="pop form" role="dialog" aria-label="Exclude the marked stretches as intervals">
            <p class="lead">
              {#if t}<strong>{fmt.plural(t.nRuns, 'interval')}</strong> in {fmt.plural(t.nWells, 'well')}, {fmt.metres(t.mdMarked)} of hole{/if}
              will be excluded from every analysis, for all curves.
            </p>
            {#if t && t.nRuns > MAX_EXCLUDE_INTERVALS}
              <p class="warn">That is more than {MAX_EXCLUDE_INTERVALS} separate stretches: use “Exclude from the filter” for scattered samples.</p>
            {/if}
            <label>
              <span>Reason (shown wherever the exclusion is drawn)</span>
              <!-- svelte-ignore a11y_autofocus -->
              <input type="text" bind:value={reason} placeholder="e.g. washout, bad hole" maxlength="120" autofocus
                onkeydown={(e) => e.key === 'Enter' && confirmIntervals()} />
            </label>
            <div class="row">
              <Button size="sm" variant="ghost" onclick={closeMenus}>Cancel</Button>
              <Button size="sm" variant="primary" onclick={confirmIntervals} disabled={marking.busy || marking.stale || !t || t.nRuns > MAX_EXCLUDE_INTERVALS}>Exclude</Button>
            </div>
          </div>
        {/if}
      </div>
      <Button size="sm" variant="ghost" icon="x" onclick={() => marking.clear()} title="Clear the marking (Esc does not: it only closes menus)">Clear</Button>
    </div>
  {/if}
</div>

<style>
  .bar {
    display: flex;
    align-items: center;
    gap: 8px;
    height: 34px;
    padding: 0 12px 0 8px;
    background: var(--surface);
    border-top: 1px solid var(--border);
    font-size: var(--fs-sm);
    min-width: 0;
    position: relative;
  }
  .plots {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    height: 24px;
    padding: 0 8px 0 5px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    color: var(--ink);
    font-weight: 500;
    cursor: pointer;
    flex: none;
  }
  .plots:hover {
    background: var(--surface-hover);
  }
  .plots.on {
    background: var(--accent-wash);
    border-color: transparent;
    color: var(--accent-ink);
  }
  .chev {
    display: grid;
    transition: transform 0.15s;
  }
  .chev.up {
    transform: rotate(180deg);
  }
  .tabs {
    display: flex;
    gap: 2px;
    flex: none;
  }
  .tab {
    height: 24px;
    padding: 0 8px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    white-space: nowrap;
  }
  .tab:hover {
    background: var(--surface-hover);
    color: var(--ink);
  }
  .tab.on {
    color: var(--ink);
    font-weight: 500;
    box-shadow: inset 0 -2px 0 var(--accent);
    border-radius: var(--radius-sm) var(--radius-sm) 0 0;
  }
  .vsep {
    width: 1px;
    height: 18px;
    background: var(--border);
    flex: none;
  }
  .status {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    flex: 1 1 auto;
    transition: opacity 0.2s;
  }
  .status.stale {
    opacity: 0.6;
  }
  .sw {
    width: 4px;
    height: 16px;
    border-radius: 2px;
    background: var(--mark);
    flex: none;
  }
  .count {
    white-space: nowrap;
    color: var(--ink);
    overflow: hidden;
    text-overflow: ellipsis;
    flex: 0 1 auto;
    min-width: 72px;
  }
  .count strong {
    font-weight: 600;
  }
  .more {
    color: var(--ink-2);
  }
  .idle {
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .done {
    color: var(--ink-2);
  }
  .chips {
    display: flex;
    gap: 4px;
    min-width: 0;
    flex: 1 1 0;
    overflow: hidden;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    height: 20px;
    padding: 0 2px 0 7px;
    border-radius: 10px;
    background: var(--mark-wash);
    color: var(--ink);
    white-space: nowrap;
    min-width: 44px;
    flex: 0 1 auto;
  }
  .chip.inv {
    padding: 0 7px;
    font-style: italic;
    flex: none;
  }
  .chip .txt {
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 220px;
    min-width: 0;
  }
  .x {
    display: grid;
    place-items: center;
    width: 16px;
    height: 16px;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: var(--ink-2);
    cursor: pointer;
    flex: none;
  }
  .x:hover {
    background: var(--surface-active);
    color: var(--ink);
  }
  .notice {
    color: var(--ink);
    background: color-mix(in srgb, var(--status-warning) 16%, var(--surface));
    border: 1px solid color-mix(in srgb, var(--status-warning) 60%, transparent);
    border-radius: var(--radius-sm);
    padding: 2px 8px;
    max-width: 420px;
    font-size: var(--fs-xs);
    line-height: 1.3;
    position: absolute;
    right: 12px;
    bottom: 38px;
    z-index: 40;
    box-shadow: var(--shadow-pop);
  }
  .actions {
    display: flex;
    align-items: center;
    gap: 4px;
    flex: none;
    margin-left: auto;
  }
  .drop {
    position: relative;
  }
  .drop :global(.btn span) {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .pop {
    position: absolute;
    right: 0;
    bottom: calc(100% + 6px);
    z-index: 60;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius);
    box-shadow: var(--shadow-pop);
    width: 300px;
  }
  .menu {
    display: flex;
    flex-direction: column;
    padding: 4px;
  }
  .menu button {
    display: flex;
    flex-direction: column;
    gap: 1px;
    text-align: left;
    padding: 7px 9px;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    cursor: pointer;
  }
  .menu button:hover:not(:disabled) {
    background: var(--surface-hover);
  }
  .menu button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .menu strong {
    font-weight: 600;
    font-size: var(--fs);
  }
  .menu span {
    color: var(--ink-2);
    font-size: var(--fs-xs);
    line-height: 1.35;
    white-space: normal;
  }
  .form {
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    white-space: normal;
  }
  .lead {
    line-height: 1.4;
  }
  .warn {
    color: var(--ink);
    font-size: var(--fs-xs);
    line-height: 1.35;
  }
  label {
    display: flex;
    flex-direction: column;
    gap: 3px;
    color: var(--ink-2);
    font-size: var(--fs-xs);
  }
  input {
    height: var(--control-h);
    padding: 0 8px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface);
    font-size: var(--fs);
    color: var(--ink);
  }
  .row {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }
</style>
